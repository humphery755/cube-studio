import { DeleteOutlined, PlusOutlined, ReloadOutlined, SaveOutlined } from '@ant-design/icons';
import { Button, Card, Col, Form, Input, InputNumber, Modal, Row, Select, Space, Table, Tag, Typography, message } from 'antd';
import { ColumnsType } from 'antd/es/table';
import React, { useCallback, useEffect, useMemo, useState } from 'react';
import ReactFlow, {
    addEdge,
    Background,
    Connection,
    Controls,
    Edge,
    Node,
    useEdgesState,
    useNodesState,
} from 'reactflow';
import 'reactflow/dist/style.css';
import {
    MODEL_DEFINE_WORKFLOWS,
    createModelDefine,
    deleteModelDefine,
    getModelDefineConfig,
    getModelDefineTemplates,
    getModelDefineWebUrl,
    IModelDefineRow,
    listModelDefines,
    saveModelDefineConfig,
    submitModelDefine,
} from '../../api/modelDefineApi';
import axios from '../../api';

// 可视化模型定义页（DOC-23）：列表 + 层画布编排（React Flow，MIT）+ 层模板（按引擎，后端给）+ ONNX 构建导出

interface ILayerNodeData {
    template: string
    params: Record<string, any>
    label?: string
}

interface ITemplateParam {
    type: string
    label: string
    default: any
    describe?: string
    choice?: string[]
}

interface ILayerTemplate {
    template_name: string
    label: string
    describe?: string
    templte_ui_config?: { 参数?: Record<string, ITemplateParam> }
}

interface IProjectOption {
    id: number
    name: string
    describe?: string
}

function extractList(payload: any): any[] {
    if (!payload) return [];
    if (Array.isArray(payload)) return payload;
    if (Array.isArray(payload.data)) return payload.data;
    if (Array.isArray(payload.result)) return payload.result;
    if (payload.result && Array.isArray(payload.result.data)) return payload.result.data;
    return [];
}

function dagToFlow(dag: Record<string, any>): { nodes: Node<ILayerNodeData>[]; edges: Edge[] } {
    const names = Object.keys(dag || {});
    const levels: Record<string, number> = {};
    const levelOf = (name: string, trail: Set<string>): number => {
        if (levels[name] !== undefined) return levels[name];
        if (trail.has(name)) return 0;
        trail.add(name);
        const upstream: string[] = dag[name]?.upstream || [];
        const level = upstream.length === 0 ? 0 : Math.max(...upstream.map((up) => levelOf(up, trail))) + 1;
        levels[name] = level;
        return level;
    };
    names.forEach((name) => levelOf(name, new Set()));
    const rowsByLevel: Record<number, number> = {};
    const nodes: Node<ILayerNodeData>[] = names.map((name) => {
        const level = levels[name] || 0;
        const row = rowsByLevel[level] || 0;
        rowsByLevel[level] = row + 1;
        const item = dag[name] || {};
        return {
            id: name,
            position: item.position && typeof item.position.x === 'number'
                ? { x: item.position.x, y: item.position.y }
                : { x: level * 220, y: row * 110 },
            data: {
                template: item.template || '',
                params: item['task-config'] || item.params || {},
                label: item.label || name,
            },
        };
    });
    const edges: Edge[] = [];
    names.forEach((name) => {
        for (const up of dag[name]?.upstream || []) {
            if (dag[up]) {
                edges.push({ id: `${up}->${name}`, source: up, target: name, markerEnd: { type: 'arrowclosed' as any } });
            }
        }
    });
    return { nodes, edges };
}

function flowToDag(nodes: Node<ILayerNodeData>[], edges: Edge[]): Record<string, any> {
    const upstream: Record<string, string[]> = {};
    nodes.forEach((n) => { upstream[n.id] = []; });
    edges.forEach((e) => {
        if (upstream[e.target] && upstream[e.source] !== undefined) {
            upstream[e.target].push(e.source);
        }
    });
    const dag: Record<string, any> = {};
    nodes.forEach((n) => {
        dag[n.id] = {
            template: n.data.template,
            upstream: upstream[n.id] || [],
            'task-config': n.data.params || {},
            label: n.data.label || n.id,
            position: { x: Math.round(n.position.x), y: Math.round(n.position.y) },
        };
    });
    return dag;
}

export default function ModelDefinePage() {
    const [rows, setRows] = useState<IModelDefineRow[]>([]);
    const [loading, setLoading] = useState(false);
    const [projects, setProjects] = useState<IProjectOption[]>([]);
    const [createOpen, setCreateOpen] = useState(false);
    const [creating, setCreating] = useState(false);
    const [form] = Form.useForm();

    const [current, setCurrent] = useState<IModelDefineRow | null>(null);
    const [templates, setTemplates] = useState<Record<string, ILayerTemplate[]>>({});
    const [templateGroups, setTemplateGroups] = useState<string[]>([]);
    const [inputShape, setInputShape] = useState('1,3,32,32');
    const [opset, setOpset] = useState(17);
    const [saving, setSaving] = useState(false);
    const [selectedNode, setSelectedNode] = useState<Node<ILayerNodeData> | null>(null);
    const [paramDraft, setParamDraft] = useState<Record<string, any>>({});

    const [nodes, setNodes, onNodesChange] = useNodesState<ILayerNodeData>([]);
    const [edges, setEdges, onEdgesChange] = useEdgesState([]);

    const loadList = useCallback(() => {
        setLoading(true);
        listModelDefines()
            .then((res) => {
                setLoading(false);
                setRows(extractList(res.data?.result ?? res.data));
            })
            .catch((e: any) => {
                setLoading(false);
                message.error(e?.response?.data?.message || e?.message || '模型定义列表加载失败');
            });
    }, []);

    useEffect(() => {
        loadList();
        axios.get('/project_modelview/api/').then((res) => {
            setProjects(extractList(res.data?.result ?? res.data));
        }).catch((e: any) => {
            message.error(e?.response?.data?.message || e?.message || '项目组列表加载失败');
        });
    }, [loadList]);

    const openCanvas = useCallback((row: IModelDefineRow) => {
        setCurrent(row);
        setSelectedNode(null);
        getModelDefineTemplates(row.id)
            .then((res) => {
                const data: any = res.data || {};
                setTemplates(data.templte_list || {});
                setTemplateGroups(data.template_group_order || Object.keys(data.templte_list || {}));
            })
            .catch((e: any) => message.error(e?.response?.data?.message || e?.message || '层模板加载失败'));
        getModelDefineConfig(row.id)
            .then((res) => {
                const data = res.data?.result;
                if (!data) return;
                const flow = dagToFlow(data.dag_json || {});
                setNodes(flow.nodes);
                setEdges(flow.edges);
                const shape = data.config?.input_shape;
                setInputShape(Array.isArray(shape) ? shape.join(',') : (shape || '1,3,32,32'));
                setOpset(Number(data.config?.opset || 17));
            })
            .catch((e: any) => message.error(e?.response?.data?.message || e?.message || '模型定义配置加载失败'));
    }, [setNodes, setEdges]);

    const onConnect = useCallback((connection: Connection) => {
        setEdges((eds) => addEdge({ ...connection, markerEnd: { type: 'arrowclosed' as any } }, eds));
    }, [setEdges]);

    const templateByName = useMemo(() => {
        const map: Record<string, ILayerTemplate> = {};
        Object.values(templates).forEach((list) => {
            (list || []).forEach((tpl) => { map[tpl.template_name] = tpl; });
        });
        return map;
    }, [templates]);

    const addLayer = (templateName: string) => {
        const tpl = templateByName[templateName];
        const params: Record<string, any> = {};
        Object.entries(tpl?.templte_ui_config?.参数 || {}).forEach(([key, schema]) => {
            params[key] = schema.default;
        });
        const index = nodes.filter((n) => n.data.template === templateName).length + 1;
        let id = `${templateName}_${index}`;
        let seq = index;
        while (nodes.some((n) => n.id === id)) {
            seq += 1;
            id = `${templateName}_${seq}`;
        }
        const newNode: Node<ILayerNodeData> = {
            id,
            position: { x: 40 + (nodes.length % 4) * 220, y: 40 + Math.floor(nodes.length / 4) * 110 },
            data: { template: templateName, params, label: id },
        };
        setNodes((prev) => [...prev, newNode]);
    };

    const deleteSelectedNode = () => {
        if (!selectedNode) {
            message.warning('请先点击选中要删除的层');
            return;
        }
        setNodes((prev) => prev.filter((n) => n.id !== selectedNode.id));
        setEdges((prev) => prev.filter((e) => e.source !== selectedNode.id && e.target !== selectedNode.id));
        setSelectedNode(null);
    };

    const onNodeClick = (_: any, node: Node<ILayerNodeData>) => {
        setSelectedNode(node);
        setParamDraft({ ...(node.data.params || {}) });
    };

    const applyParams = () => {
        if (!selectedNode) return;
        const params = { ...paramDraft };
        setNodes((prev) => prev.map((n) => (n.id === selectedNode.id ? { ...n, data: { ...n.data, params } } : n)));
        setSelectedNode({ ...selectedNode, data: { ...selectedNode.data, params } });
        message.success(`已更新层 ${selectedNode.id} 参数（记得保存编排）`);
    };

    const saveCanvas = () => {
        if (!current) return;
        if (nodes.length === 0) {
            message.warning('画布为空，请先添加层节点');
            return;
        }
        setSaving(true);
        const dagJson = flowToDag(nodes, edges);
        saveModelDefineConfig(current.id, {
            dag_json: dagJson,
            config: { input_shape: inputShape.split(',').map((v) => Number(v.trim())).filter((v) => !Number.isNaN(v)), opset },
        })
            .then((res) => {
                setSaving(false);
                if (res.data?.status !== 0) {
                    message.error(res.data?.message || '保存失败');
                    return;
                }
                message.success('模型结构已保存');
            })
            .catch((e: any) => {
                setSaving(false);
                message.error(e?.response?.data?.message || e?.message || '保存失败');
            });
    };

    const exportModel = () => {
        if (!current) return;
        submitModelDefine(current.id)
            .then((res) => {
                const result = res.data?.result;
                if (res.data?.status !== 0) {
                    message.error(res.data?.message || '构建模型失败');
                    return;
                }
                Modal.success({
                    title: 'ONNX 模型已生成',
                    content: (
                        <div>
                            <div>产物路径：{result?.artifact_path}</div>
                            <div>输出形状：{JSON.stringify(result?.output_shape)}</div>
                            <div>大小：{result?.onnx_bytes} 字节（opset {result?.opset}）</div>
                            <div>sha256：{result?.sha256}</div>
                        </div>
                    ),
                });
            })
            .catch((e: any) => message.error(e?.response?.data?.message || e?.message || '构建模型失败'));
    };

    const handleCreate = () => {
        form.validateFields().then((values) => {
            setCreating(true);
            createModelDefine({
                name: values.name,
                describe: values.describe || '',
                workflow: values.workflow,
                project: values.project,
                dag_json: '{}',
                config: '{}',
            })
                .then((res) => {
                    setCreating(false);
                    if (res.data?.status !== 0 && res.data?.message && !(res.data as any)?.id) {
                        message.error(res.data.message);
                        return;
                    }
                    setCreateOpen(false);
                    form.resetFields();
                    message.success('模型定义已创建');
                    loadList();
                })
                .catch((e: any) => {
                    setCreating(false);
                    message.error(e?.response?.data?.message || e?.message || '创建失败');
                });
        }).catch(() => undefined);
    };

    const handleDelete = (row: IModelDefineRow) => {
        Modal.confirm({
            title: `确认删除模型定义 ${row.name}?`,
            onOk: () => {
                deleteModelDefine(row.id)
                    .then(() => {
                        message.success('已删除');
                        if (current && current.id === row.id) setCurrent(null);
                        loadList();
                    })
                    .catch((e: any) => message.error(e?.response?.data?.message || e?.message || '删除失败'));
            },
        });
    };

    const columns: ColumnsType<IModelDefineRow> = [
        { title: '名称', dataIndex: 'name', key: 'name', width: 180 },
        { title: '网络模型引擎', dataIndex: 'workflow', key: 'workflow', width: 140, render: (v: string) => <Tag color="blue">{v}</Tag> },
        { title: '描述', dataIndex: 'describe', key: 'describe', ellipsis: true },
        {
            title: '项目组', key: 'project', width: 150,
            render: (_: any, r: IModelDefineRow) => (r.project && typeof r.project === 'object' ? (r.project.describe || r.project.name) : String(r.project ?? '')),
        },
        {
            title: '操作', key: 'actions', width: 300,
            render: (_: any, row: IModelDefineRow) => (
                <Space size={4}>
                    <Button type="link" size="small" onClick={() => openCanvas(row)}>画布编排</Button>
                    <Button type="link" size="small" onClick={() => window.open(getModelDefineWebUrl(row.id))}>可视化编排器</Button>
                    <Button type="link" size="small" danger icon={<DeleteOutlined />} onClick={() => handleDelete(row)}>删除</Button>
                </Space>
            ),
        },
    ];

    const selectedSchema: Record<string, ITemplateParam> =
        (selectedNode && templateByName[selectedNode.data.template]?.templte_ui_config?.参数) || {};

    return (
        <div style={{ padding: 16 }}>
            <Card
                bordered={false}
                title="可视化模型定义"
                extra={
                    <Space>
                        <Button icon={<ReloadOutlined />} onClick={loadList}>刷新</Button>
                        <Button type="primary" icon={<PlusOutlined />} onClick={() => setCreateOpen(true)}>新建模型定义</Button>
                    </Space>
                }
            >
                <Table rowKey="id" size="small" loading={loading} dataSource={rows} columns={columns} pagination={{ pageSize: 20 }} />
            </Card>

            {current && (
                <Card
                    bordered={false}
                    style={{ marginTop: 16 }}
                    title={`画布编排：${current.name}（${current.workflow}）`}
                    extra={
                        <Space>
                            <span>输入形状</span>
                            <Input style={{ width: 140 }} value={inputShape} onChange={(e) => setInputShape(e.target.value)} />
                            <span>opset</span>
                            <InputNumber min={11} max={21} value={opset} onChange={(v) => setOpset(Number(v ?? 17))} />
                            <Button icon={<SaveOutlined />} loading={saving} onClick={saveCanvas}>保存编排</Button>
                            <Button type="primary" onClick={exportModel}>生成模型代码</Button>
                        </Space>
                    }
                >
                    <Row gutter={12}>
                        <Col span={5}>
                            <Card size="small" title="层模板" style={{ maxHeight: 560, overflow: 'auto' }}>
                                {templateGroups.map((group) => (
                                    <div key={group} style={{ marginBottom: 10 }}>
                                        <Typography.Text strong>{group}</Typography.Text>
                                        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 6 }}>
                                            {(templates[group] || []).map((tpl) => (
                                                <Button
                                                    key={tpl.template_name}
                                                    size="small"
                                                    title={tpl.describe}
                                                    onClick={() => addLayer(tpl.template_name)}
                                                >
                                                    {tpl.label || tpl.template_name}
                                                </Button>
                                            ))}
                                        </div>
                                    </div>
                                ))}
                            </Card>
                        </Col>
                        <Col span={11}>
                            <div style={{ height: 520, border: '1px solid #f0f0f0', borderRadius: 4 }}>
                                <ReactFlow
                                    nodes={nodes}
                                    edges={edges}
                                    onNodesChange={onNodesChange}
                                    onEdgesChange={onEdgesChange}
                                    onConnect={onConnect}
                                    onNodeClick={onNodeClick}
                                    fitView
                                >
                                    <Background />
                                    <Controls />
                                </ReactFlow>
                            </div>
                            <div style={{ marginTop: 8, color: '#8c8c8c' }}>
                                从左侧点击层模板添加节点；拖动节点右/下侧圆点连线建立上下游（单输入/单输出）。
                            </div>
                        </Col>
                        <Col span={8}>
                            <Card
                                size="small"
                                title={selectedNode ? `层参数：${selectedNode.id}（${selectedNode.data.template}）` : '层参数'}
                                extra={<Button size="small" danger icon={<DeleteOutlined />} onClick={deleteSelectedNode}>删除选中层</Button>}
                            >
                                {!selectedNode && <div style={{ color: '#999' }}>点击画布中的节点编辑参数</div>}
                                {selectedNode && (
                                    <Form layout="vertical" size="small">
                                        {Object.keys(selectedSchema).length === 0 && (
                                            <div style={{ color: '#999' }}>该层模板无需参数</div>
                                        )}
                                        {Object.keys(selectedSchema).map((paramName) => {
                                            const schema = selectedSchema[paramName];
                                            const value = paramDraft[paramName] ?? schema.default ?? '';
                                            if (schema.choice && schema.choice.length) {
                                                return (
                                                    <Form.Item key={paramName} label={schema.label || paramName} tooltip={schema.describe}>
                                                        <Select
                                                            value={value}
                                                            options={schema.choice.map((c) => ({ value: c, label: c }))}
                                                            onChange={(v) => setParamDraft({ ...paramDraft, [paramName]: v })}
                                                        />
                                                    </Form.Item>
                                                );
                                            }
                                            if (schema.type === 'bool') {
                                                return (
                                                    <Form.Item key={paramName} label={schema.label || paramName} tooltip={schema.describe}>
                                                        <Select
                                                            value={String(value) === 'true' || value === true}
                                                            options={[{ value: true, label: 'true' }, { value: false, label: 'false' }]}
                                                            onChange={(v) => setParamDraft({ ...paramDraft, [paramName]: v })}
                                                        />
                                                    </Form.Item>
                                                );
                                            }
                                            return (
                                                <Form.Item key={paramName} label={schema.label || paramName} tooltip={schema.describe}>
                                                    <Input
                                                        value={value}
                                                        onChange={(e) => setParamDraft({ ...paramDraft, [paramName]: e.target.value })}
                                                    />
                                                </Form.Item>
                                            );
                                        })}
                                        <Button type="primary" size="small" onClick={applyParams}>应用参数</Button>
                                    </Form>
                                )}
                            </Card>
                        </Col>
                    </Row>
                </Card>
            )}

            <Modal
                open={createOpen}
                title="新建模型定义"
                confirmLoading={creating}
                onOk={handleCreate}
                onCancel={() => setCreateOpen(false)}
                destroyOnClose
            >
                <Form form={form} layout="vertical" initialValues={{ workflow: 'CNN' }}>
                    <Form.Item name="name" label="名称（唯一英文名）" rules={[{ required: true, message: '请输入英文名' }, { pattern: /^[a-z][a-z0-9\-_]*$/, message: '小写字母开头，仅含小写字母/数字/-/_' }]}>
                        <Input placeholder="如 mnist-cnn" />
                    </Form.Item>
                    <Form.Item name="describe" label="描述">
                        <Input />
                    </Form.Item>
                    <Form.Item name="workflow" label="网络模型引擎" rules={[{ required: true }]}>
                        <Select options={MODEL_DEFINE_WORKFLOWS.map((w) => ({ value: w, label: w }))} />
                    </Form.Item>
                    <Form.Item name="project" label="项目组" rules={[{ required: true, message: '请选择项目组' }]}>
                        <Select
                            showSearch
                            optionFilterProp="label"
                            options={projects.map((p) => ({ value: p.id, label: `${p.describe || p.name}（${p.name}）` }))}
                            placeholder="选择项目组"
                        />
                    </Form.Item>
                </Form>
            </Modal>
        </div>
    );
}
