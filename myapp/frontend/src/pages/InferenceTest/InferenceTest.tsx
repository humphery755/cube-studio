import { Alert, Button, Card, Col, Input, InputNumber, Row, Select, Space, Switch, Tag, Typography } from 'antd';
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { useLocation } from 'react-router-dom';

const { TextArea } = Input;
const { Text, Paragraph } = Typography;

// OpenAI 兼容 chat 类推理框架（与后端 inference_serving_mixin.CHAT_SERVICE_TYPES 一致）
const CHAT_SERVICE_TYPES = ['vllm', 'vllm-distributed', 'ollama', 'triton-llm', 'mindie', 'mindie-distributed'];

interface ChatMessage {
    role: string;
    content: string;
}

interface ProxyResult {
    http_status: number;
    elapsed_ms: number;
    text: string;
}

// 推理服务在线测试面板（M1）：chat 类参数表单 + 流式渲染；非 chat 类通用 JSON 请求；
// 请求经后端透传代理转发，规避浏览器 CORS。
export default function InferenceTest() {
    const location = useLocation();
    const params = new URLSearchParams(location.search);
    const serviceId = params.get('id') || '';
    const serviceType = params.get('type') || '';
    const modelName = params.get('model') || '';
    const status = params.get('status') || '';

    const isChat = useMemo(() => CHAT_SERVICE_TYPES.includes(serviceType), [serviceType]);

    // chat 表单状态
    const [chatModel, setChatModel] = useState(modelName);
    const [prompt, setPrompt] = useState('你好，请介绍一下你自己');
    const [temperature, setTemperature] = useState<number>(0.7);
    const [maxTokens, setMaxTokens] = useState<number>(1024);
    const [stream, setStream] = useState<boolean>(true);

    // 非 chat 通用请求状态
    const [method, setMethod] = useState('POST');
    const [path, setPath] = useState('');
    const [bodyText, setBodyText] = useState('{}');

    // 响应状态
    const [sending, setSending] = useState(false);
    const [httpStatus, setHttpStatus] = useState<number | null>(null);
    const [elapsedMs, setElapsedMs] = useState<number | null>(null);
    const [output, setOutput] = useState('');
    const [errMsg, setErrMsg] = useState('');

    const abortRef = useRef<AbortController | null>(null);

    useEffect(() => {
        // 非 chat 类默认请求路径按框架类型给出（与 model_serving.INFERRENCE_HOST 一致）
        if (!isChat && !path) {
            const defaultPath: Record<string, string> = {
                tfserving: '/v1/models/$model_name/metadata',
                'torch-server': '/models',
                'triton-server': '/v2/models/$model_name',
                'ml-server': '/v1/models/$model_name/metadata',
            };
            setPath(defaultPath[serviceType] || '/');
        }
    }, [isChat, serviceType, path]);

    useEffect(() => () => abortRef.current?.abort(), []);

    const offline = status && status !== 'online';

    const prettyText = (raw: string) => {
        try {
            return JSON.stringify(JSON.parse(raw), null, 2);
        } catch (e) {
            return raw;
        }
    };

    const sendStream = async (body: object, pathUsed: string) => {
        const controller = new AbortController();
        abortRef.current = controller;
        const begin = Date.now();
        const resp = await fetch('/inferenceservice_modelview/api/test/proxy', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ service_id: serviceId, method: 'POST', path: pathUsed, body, stream: true }),
            signal: controller.signal,
        });
        setHttpStatus(resp.status);
        if (!resp.ok || !resp.body) {
            const text = await resp.text();
            setErrMsg(text || `上游响应 ${resp.status}`);
            setSending(false);
            return;
        }
        const reader = resp.body.getReader();
        const decoder = new TextDecoder('utf-8');
        let buffer = '';
        let content = '';
        for (;;) {
            const { done, value } = await reader.read();
            if (done) {
                break;
            }
            buffer += decoder.decode(value, { stream: true });
            const lines = buffer.split('\n');
            buffer = lines.pop() || '';
            for (const line of lines) {
                const trimmed = line.trim();
                if (!trimmed.startsWith('data:')) {
                    continue;
                }
                const payload = trimmed.slice(5).trim();
                if (!payload || payload === '[DONE]') {
                    continue;
                }
                try {
                    const chunk = JSON.parse(payload);
                    const delta = chunk?.choices?.[0]?.delta?.content || chunk?.choices?.[0]?.text || '';
                    if (delta) {
                        content += delta;
                        setOutput(content);
                    }
                } catch (e) {
                    // 非 JSON 行原样追加（流式透传的纯文本）
                    content += payload;
                    setOutput(content);
                }
            }
        }
        setElapsedMs(Date.now() - begin);
        setSending(false);
    };

    const sendOnce = async (body: object, pathUsed: string, methodUsed: string) => {
        const controller = new AbortController();
        abortRef.current = controller;
        const begin = Date.now();
        const resp = await fetch('/inferenceservice_modelview/api/test/proxy', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ service_id: serviceId, method: methodUsed, path: pathUsed, body, stream: false }),
            signal: controller.signal,
        });
        const data = await resp.json();
        if (data.status !== 0) {
            setErrMsg(data.message || '请求失败');
            setSending(false);
            return;
        }
        const result = data.result as ProxyResult;
        setHttpStatus(result.http_status);
        setElapsedMs(result.elapsed_ms || Date.now() - begin);
        setOutput(prettyText(result.text));
        setSending(false);
    };

    const handleSend = async () => {
        setErrMsg('');
        setOutput('');
        setHttpStatus(null);
        setElapsedMs(null);
        setSending(true);
        try {
            if (isChat) {
                const messages: ChatMessage[] = [{ role: 'user', content: prompt }];
                const body = {
                    model: chatModel || modelName,
                    messages,
                    temperature,
                    max_tokens: maxTokens,
                    stream,
                };
                if (stream) {
                    await sendStream(body, '/v1/chat/completions');
                } else {
                    await sendOnce(body, '/v1/chat/completions', 'POST');
                }
            } else {
                let body: object = {};
                if (bodyText.trim()) {
                    try {
                        body = JSON.parse(bodyText);
                    } catch (e) {
                        setErrMsg('请求体不是合法 JSON');
                        setSending(false);
                        return;
                    }
                }
                await sendOnce(body, path || '/', method);
            }
        } catch (e: any) {
            if (e?.name !== 'AbortError') {
                setErrMsg(e?.message || '请求失败');
            }
            setSending(false);
        }
    };

    if (!serviceId) {
        return <Alert type="warning" showIcon message="缺少 id 参数：请从推理服务列表行操作「在线测试」进入" />;
    }

    if (offline) {
        return (
            <Alert
                type="error"
                showIcon
                message="服务未上线"
                description={`当前服务状态为 ${status}，请先部署后再进行在线测试`}
            />
        );
    }

    return (
        <div style={{ padding: 16 }}>
            <Card
                title={`在线测试 ${modelName || ''}`}
                extra={
                    <Space>
                        <Tag color="blue">{serviceType}</Tag>
                        {httpStatus !== null && (
                            <Tag color={httpStatus < 400 ? 'green' : 'red'}>状态码 {httpStatus}</Tag>
                        )}
                        {elapsedMs !== null && <Tag>耗时 {elapsedMs} ms</Tag>}
                    </Space>
                }
            >
                <Row gutter={24}>
                    <Col span={10}>
                        {isChat ? (
                            <>
                                <Space direction="vertical" style={{ width: '100%' }} size="middle">
                                    <div>
                                        <Text strong>model</Text>
                                        <Input value={chatModel} onChange={(e) => setChatModel(e.target.value)} placeholder="模型名" />
                                    </div>
                                    <div>
                                        <Text strong>messages（用户输入）</Text>
                                        <TextArea rows={4} value={prompt} onChange={(e) => setPrompt(e.target.value)} />
                                    </div>
                                    <Space>
                                        <div>
                                            <Text strong>temperature</Text>
                                            <InputNumber min={0} max={2} step={0.1} value={temperature} onChange={(v) => setTemperature(v || 0)} />
                                        </div>
                                        <div>
                                            <Text strong>max_tokens</Text>
                                            <InputNumber min={1} value={maxTokens} onChange={(v) => setMaxTokens(v || 1)} />
                                        </div>
                                    </Space>
                                    <Space>
                                        <Text strong>stream</Text>
                                        <Switch checked={stream} onChange={(v) => setStream(v)} />
                                    </Space>
                                    <Button type="primary" loading={sending} onClick={handleSend}>
                                        发送请求
                                    </Button>
                                </Space>
                            </>
                        ) : (
                            <>
                                <Space direction="vertical" style={{ width: '100%' }} size="middle">
                                    <Space>
                                        <Select value={method} onChange={(v) => setMethod(v)} style={{ width: 110 }}>
                                            <Select.Option value="GET">GET</Select.Option>
                                            <Select.Option value="POST">POST</Select.Option>
                                            <Select.Option value="PUT">PUT</Select.Option>
                                            <Select.Option value="DELETE">DELETE</Select.Option>
                                        </Select>
                                        <Input
                                            style={{ width: 320 }}
                                            value={path}
                                            onChange={(e) => setPath(e.target.value)}
                                            placeholder="请求路径，如 /v1/models/xx/metadata"
                                        />
                                    </Space>
                                    <div>
                                        <Text strong>请求体 JSON</Text>
                                        <TextArea rows={6} value={bodyText} onChange={(e) => setBodyText(e.target.value)} />
                                    </div>
                                    <Button type="primary" loading={sending} onClick={handleSend}>
                                        发送请求
                                    </Button>
                                </Space>
                            </>
                        )}
                    </Col>
                    <Col span={14}>
                        {errMsg && <Alert type="error" showIcon message={errMsg} style={{ marginBottom: 12 }} />}
                        <div>
                            <Text strong>响应{stream && isChat ? '（流式）' : ''}</Text>
                            <Paragraph>
                                <pre
                                    style={{
                                        maxHeight: 480,
                                        overflow: 'auto',
                                        background: '#fafafa',
                                        padding: 12,
                                        whiteSpace: 'pre-wrap',
                                        wordBreak: 'break-all',
                                    }}
                                >
                                    {output || '（暂无响应）'}
                                </pre>
                            </Paragraph>
                        </div>
                    </Col>
                </Row>
            </Card>
        </div>
    );
}