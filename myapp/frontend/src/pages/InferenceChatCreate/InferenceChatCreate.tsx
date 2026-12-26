import { Alert, Button, Card, Input, Space, Typography } from 'antd';
import React, { useMemo, useState } from 'react';
import { useLocation } from 'react-router-dom';

const { Text, Paragraph } = Typography;

// M5 对话入口：从推理服务行操作「创建 chat 场景」进入（/inferenceChatCreate?name=..&namespace=..&ports=..）
// 为推理服务预填 service_config.llm_url=http://<服务名>.<namespace>:<端口>/v1/ 并创建 chat 场景，纯前端跳转+预填，无新后端。
export default function InferenceChatCreate() {
    const location = useLocation();
    const params = new URLSearchParams(location.search);
    const serviceName = params.get('name') || '';
    const namespace = params.get('namespace') || 'service';
    const ports = params.get('ports') || '';
    const serviceType = params.get('type') || '';
    const status = params.get('status') || '';
    const serviceLabel = params.get('label') || serviceName;

    const llmUrl = useMemo(() => {
        const port = ports.split(',')[0].split(':')[0] || '8000';
        return `http://${serviceName}.${namespace}:${port}/v1/`;
    }, [serviceName, namespace, ports]);

    const [sceneName, setSceneName] = useState(`${serviceName}-chat`);
    const [sceneLabel, setSceneLabel] = useState(`${serviceLabel}对话`);
    const [sending, setSending] = useState(false);
    const [errMsg, setErrMsg] = useState('');
    const [doneMsg, setDoneMsg] = useState('');

    const offline = !!status && status !== 'online';

    const handleCreate = async () => {
        setErrMsg('');
        setDoneMsg('');
        setSending(true);
        try {
            const serviceConfig = JSON.stringify({
                llm_url: llmUrl,
                llm_tokens: [],
                stream: 'true',
            });
            const resp = await fetch('/chat_modelview/api/', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    name: sceneName,
                    label: sceneLabel,
                    service_type: 'openai',
                    service_config: serviceConfig,
                }),
            });
            const data = await resp.json();
            if (resp.ok && data && data.status !== -1) {
                setDoneMsg(`chat 场景「${sceneLabel}」已创建，可前往 智能对话/聊天 开始对话`);
                setTimeout(() => {
                    window.location.href = '/ai_hub/other/chat/chat';
                }, 1200);
            } else {
                setErrMsg(data?.message || `创建失败（HTTP ${resp.status}）`);
            }
        } catch (e: any) {
            setErrMsg(e?.message || '创建请求失败');
        } finally {
            setSending(false);
        }
    };

    return (
        <div style={{ padding: 16 }}>
            <Card title="创建 chat 场景">
                {offline && (
                    <Alert
                        type="error"
                        showIcon
                        style={{ marginBottom: 12 }}
                        message="服务未上线（入口禁用）"
                        description={`推理服务 ${serviceName} 当前状态为 ${status}，请先部署后再创建 chat 场景`}
                    />
                )}
                {doneMsg && <Alert type="success" showIcon style={{ marginBottom: 12 }} message={doneMsg} />}
                {errMsg && <Alert type="error" showIcon style={{ marginBottom: 12 }} message={errMsg} />}
                <Paragraph>
                    为推理服务 <Text strong>{serviceName}</Text>（{serviceType}）生成多轮对话场景，自动预填
                    <Text code>service_config.llm_url</Text>：
                </Paragraph>
                <Paragraph>
                    <Text code>{llmUrl}</Text>
                </Paragraph>
                <Space direction="vertical" style={{ width: '100%' }} size="middle">
                    <div>
                        <Text strong>场景名称（英文唯一标识）</Text>
                        <Input value={sceneName} onChange={(e) => setSceneName(e.target.value)} disabled={offline} />
                    </div>
                    <div>
                        <Text strong>场景中文名</Text>
                        <Input value={sceneLabel} onChange={(e) => setSceneLabel(e.target.value)} disabled={offline} />
                    </div>
                    <Button type="primary" loading={sending} onClick={handleCreate} disabled={offline || !serviceName}>
                        创建并跳转对话
                    </Button>
                </Space>
            </Card>
        </div>
    );
}