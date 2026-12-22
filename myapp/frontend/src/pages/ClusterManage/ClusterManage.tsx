import { PlusOutlined, ReloadOutlined } from '@ant-design/icons';
import { Alert, Button, Card, Form, Input, Modal, Popconfirm, Table, Tag, Typography, message } from 'antd';
import { ColumnsType } from 'antd/es/table';
import React, { useCallback, useEffect, useState } from 'react';
import {
    IClusterFormValues,
    IClusterProbe,
    IClusterProbeNode,
    IClusterSummary,
    addCluster,
    deleteCluster,
    editCluster,
    getClusterList,
    getClusterProbe,
} from '../../api/clusterApi';
import './ClusterManage.less';

// 集群管理页：管理员维护多集群登记（列表、探活、登记、编辑、删除）
export default function ClusterManage() {
    const [clusters, setClusters] = useState<IClusterSummary[]>([]);
    const [loading, setLoading] = useState(true);
    const [modalOpen, setModalOpen] = useState(false);
    const [editing, setEditing] = useState<IClusterSummary | null>(null);
    const [submitting, setSubmitting] = useState(false);
    const [probeState, setProbeState] = useState<{ open: boolean; loading: boolean; probe?: IClusterProbe }>({ open: false, loading: false });
    const [form] = Form.useForm<IClusterFormValues>();

    const loadClusters = useCallback(() => {
        setLoading(true);
        getClusterList()
            .then((res) => {
                setClusters(res.data);
                setLoading(false);
            })
            .catch((e: any) => {
                setLoading(false);
                message.error(e?.response?.data?.message || e?.message || '集群列表加载失败');
            });
    }, []);

    useEffect(() => {
        loadClusters();
    }, [loadClusters]);

    const openAdd = () => {
        setEditing(null);
        setModalOpen(true);
        form.resetFields();
    };

    const openEdit = (record: IClusterSummary) => {
        setEditing(record);
        setModalOpen(true);
        // 编辑不预填 kubeconfig（接口不提供读取），需重新粘贴
        form.setFieldsValue({ name: record.name, host: record.host, kubeconfig: '' });
    };

    // 关闭即清空表单，kubeconfig 只存在于表单，不留存在任何状态里
    const closeModal = () => {
        setModalOpen(false);
        setEditing(null);
        form.resetFields();
    };

    const handleSubmit = () => {
        form.validateFields().then((values: IClusterFormValues) => {
            const isEdit = !!editing;
            setSubmitting(true);
            (isEdit ? editCluster(values) : addCluster(values))
                .then((res) => {
                    setSubmitting(false);
                    if (!res.data.ok) {
                        Modal.error({
                            title: isEdit ? '编辑被拒绝' : '登记被拒绝',
                            width: 580,
                            content: <div style={{ whiteSpace: 'pre-wrap' }}>{res.data.message}</div>,
                        });
                        return;
                    }
                    closeModal();
                    loadClusters();
                    Modal.success({
                        title: isEdit ? '集群已更新' : '集群已登记',
                        width: 680,
                        content: res.data.config_manual_steps ? (
                            <div>
                                <div>运行时配置已生效，重启后需手动持久化（可复制）：</div>
                                <Typography.Paragraph copyable={{ text: res.data.config_manual_steps }} style={{ whiteSpace: 'pre-wrap' }}>
                                    {res.data.config_manual_steps}
                                </Typography.Paragraph>
                            </div>
                        ) : (
                            <div style={{ whiteSpace: 'pre-wrap' }}>{res.data.message}</div>
                        ),
                    });
                })
                .catch((e: any) => {
                    setSubmitting(false);
                    message.error(e?.response?.data?.message || e?.message || '请求失败');
                });
        }).catch(() => {
            // 字段校验未通过，antd 已在表单项上标错
        });
    };

    const handleDelete = (name: string) => {
        deleteCluster(name)
            .then((res) => {
                if (!res.data.ok) {
                    Modal.error({
                        title: '删除被拒绝',
                        width: 580,
                        content: <div style={{ whiteSpace: 'pre-wrap' }}>{res.data.message}</div>,
                    });
                    return;
                }
                loadClusters();
                Modal.success({
                    title: '删除完成',
                    width: 680,
                    content: <div style={{ whiteSpace: 'pre-wrap' }}>{res.data.message}</div>,
                });
            })
            .catch((e: any) => {
                message.error(e?.response?.data?.message || e?.message || '删除请求失败');
            });
    };

    const openProbe = (name: string) => {
        setProbeState({ open: true, loading: true });
        getClusterProbe(name)
            .then((res) => {
                setProbeState({ open: true, loading: false, probe: res.data });
            })
            .catch((e: any) => {
                setProbeState({ open: true, loading: false });
                message.error(e?.response?.data?.message || e?.message || '探活请求失败');
            });
    };

    const columns: ColumnsType<IClusterSummary> = [
        { title: '名称', dataIndex: 'name', key: 'name', width: 140, ellipsis: true },
        { title: 'HOST', dataIndex: 'host', key: 'host', width: 180, ellipsis: true },
        {
            title: '健康状态',
            key: 'health',
            width: 90,
            render: (_: any, record: IClusterSummary) => (
                record.reachable ? <Tag color="green">可达</Tag> : <Tag color="red">不可达</Tag>
            ),
        },
        {
            title: '节点数（就绪/总数）',
            key: 'nodes',
            width: 140,
            render: (_: any, record: IClusterSummary) => (
                record.reachable ? `${record.ready}/${record.node_count}` : `${record.node_count}`
            ),
        },
        {
            title: '算力汇总',
            key: 'resource',
            render: (_: any, record: IClusterSummary) => (
                <span className="cluster-manage-summary">
                    {`CPU ${record.cpu_total} 核 · 内存 ${record.mem_total} GB · GPU ${record.gpu_total} 卡`}
                </span>
            ),
        },
        {
            title: '操作',
            key: 'actions',
            width: 170,
            render: (_: any, record: IClusterSummary) => (
                <div className="d-f ac">
                    <Button type="link" size="small" className="p0 mr8" onClick={() => openEdit(record)}>编辑</Button>
                    <Button type="link" size="small" className="p0 mr8" onClick={() => openProbe(record.name)}>探活</Button>
                    <Popconfirm
                        title={`确定删除集群 ${record.name} 吗？`}
                        okText="删除"
                        cancelText="取消"
                        okButtonProps={{ danger: true }}
                        onConfirm={() => handleDelete(record.name)}
                    >
                        <Button type="link" size="small" danger className="p0">删除</Button>
                    </Popconfirm>
                </div>
            ),
        },
    ];

    const nodeColumns: ColumnsType<IClusterProbeNode> = [
        { title: 'IP', dataIndex: 'ip', key: 'ip', ellipsis: true },
        {
            title: 'Ready',
            dataIndex: 'ready',
            key: 'ready',
            width: 90,
            render: (v: boolean) => (v ? <Tag color="green">就绪</Tag> : <Tag color="red">未就绪</Tag>),
        },
        { title: 'CPU（核）', dataIndex: 'cpu', key: 'cpu', width: 100 },
        { title: 'GPU（卡）', dataIndex: 'gpu', key: 'gpu', width: 100 },
    ];

    return (
        <div className="cluster-manage-page">
            <Card
                title="集群管理"
                bordered={false}
                extra={
                    <div className="d-f ac">
                        <Button className="mr8" icon={<ReloadOutlined />} onClick={loadClusters}>刷新</Button>
                        <Button type="primary" icon={<PlusOutlined />} onClick={openAdd}>新增集群</Button>
                    </div>
                }
            >
                <Alert
                    className="cluster-manage-tip"
                    type="info"
                    showIcon
                    message="登记/编辑/删除只更新运行时配置与平台受控目录下的 kubeconfig；重启后持久化需按操作结果里的提示手动更新 config.py 与 configmap。"
                />
                <Table
                    rowKey="name"
                    size="small"
                    loading={loading}
                    dataSource={clusters}
                    columns={columns}
                    pagination={false}
                />
                {/* forceRender 让表单常挂载，保证打开弹窗时 setFieldsValue 能写入编辑的集群名与 HOST */}
                <Modal
                    visible={modalOpen}
                    forceRender
                    title={editing ? `编辑集群 ${editing.name}` : '新增集群'}
                    width={640}
                    confirmLoading={submitting}
                    okText={editing ? '保存并探活' : '登记并探活'}
                    cancelText="取消"
                    onOk={handleSubmit}
                    onCancel={closeModal}
                >
                    <Form form={form} layout="vertical">
                        <Form.Item
                            name="name"
                            label="集群名"
                            rules={editing ? [] : [{ required: true, message: '请输入集群名' }]}
                            extra="字母、数字、中划线组成，以字母或数字开头结尾；同时是 kubeconfig 文件名与配置键"
                        >
                            <Input placeholder="如 gpu-cluster-01" disabled={!!editing} />
                        </Form.Item>
                        <Form.Item
                            name="host"
                            label="HOST"
                            rules={[{ required: true, message: '请输入集群 HOST' }]}
                        >
                            <Input placeholder="如 https://10.0.0.1:6443" />
                        </Form.Item>
                        <Form.Item
                            name="kubeconfig"
                            label="kubeconfig 内容"
                            rules={[{ required: true, message: '请粘贴集群 kubeconfig 内容' }]}
                            extra={editing ? '整体覆盖原 kubeconfig；探活失败会自动恢复原文件' : '保存后平台先探活校验，失败自动回滚删除'}
                        >
                            <Input.TextArea rows={8} placeholder="粘贴完整的 kubeconfig（YAML）" autoComplete="off" />
                        </Form.Item>
                    </Form>
                </Modal>
                <Modal
                    visible={probeState.open}
                    title={probeState.probe ? `探活结果：${probeState.probe.name}` : '探活中'}
                    width={640}
                    footer={null}
                    onCancel={() => setProbeState({ open: false, loading: false })}
                >
                    {
                        probeState.probe && (
                            probeState.probe.reachable
                                ? <Tag color="green">{`可达，共 ${probeState.probe.nodes.length} 个节点`}</Tag>
                                : <Tag color="red">不可达</Tag>
                        )
                    }
                    <Table
                        className="cluster-manage-node-table"
                        rowKey="ip"
                        size="small"
                        loading={probeState.loading}
                        dataSource={probeState.probe?.nodes || []}
                        columns={nodeColumns}
                        pagination={false}
                    />
                </Modal>
            </Card>
        </div>
    );
}
