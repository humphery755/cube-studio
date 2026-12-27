import { ReloadOutlined, TagOutlined } from '@ant-design/icons';
import { Button, Card, Form, Input, Modal, Select, Switch, Table, Tag, message } from 'antd';
import { ColumnsType } from 'antd/es/table';
import React, { useCallback, useEffect, useState } from 'react';
import {
    INodeCluster,
    INodeLabelFormValues,
    INodeRow,
    editNodeLabels,
    getNodeList,
} from '../../api/nodeApi';
import './NodeManage.less';

// 机器管理页：管理员实时查看各集群节点资源与标签，编辑调度标签（org/gpu-type/share/train/rdma/vgpu）
// 数据源为 k8s 节点（唯一真源），不建本地表；taint 管理记后续档
export default function NodeManage() {
    const [clusters, setClusters] = useState<INodeCluster[]>([]);
    const [loading, setLoading] = useState(true);
    const [modalOpen, setModalOpen] = useState(false);
    const [editing, setEditing] = useState<{ cluster: string; node: INodeRow } | null>(null);
    const [submitting, setSubmitting] = useState(false);
    const [form] = Form.useForm();

    const load = useCallback(() => {
        setLoading(true);
        getNodeList()
            .then((res) => {
                setClusters(res.data || []);
                setLoading(false);
            })
            .catch((e: any) => {
                setLoading(false);
                message.error(e?.response?.data?.message || e?.message || '节点列表加载失败');
            });
    }, []);

    useEffect(() => {
        load();
    }, [load]);

    const openEdit = (cluster: string, node: INodeRow) => {
        setEditing({ cluster, node });
        setModalOpen(true);
        form.setFieldsValue({
            org: node.labels.org || '',
            'gpu-type': node.labels['gpu-type'] || '',
            share: node.labels.share === 'true',
            train: node.labels.train === 'true',
            rdma: node.labels.rdma === 'true',
            vgpu: node.labels.vgpu === 'true',
        });
    };

    const closeModal = () => {
        setModalOpen(false);
        setEditing(null);
        form.resetFields();
    };

    const handleSubmit = () => {
        form.validateFields().then((values) => {
            if (!editing) return;
            setSubmitting(true);
            const labels: INodeLabelFormValues['labels'] = {
                org: values.org,
                'gpu-type': values['gpu-type'],
                share: values.share ? 'true' : 'false',
                train: values.train ? 'true' : 'false',
                rdma: values.rdma ? 'true' : 'false',
                vgpu: values.vgpu ? 'true' : 'false',
            };
            editNodeLabels({ cluster: editing.cluster, name: editing.node.name, labels })
                .then((res) => {
                    setSubmitting(false);
                    if (res.data && res.data.ok === false) {
                        Modal.error({
                            title: '标签写入被拒绝',
                            content: <div style={{ whiteSpace: 'pre-wrap' }}>{res.data.message}</div>,
                        });
                        return;
                    }
                    closeModal();
                    load();
                    message.success(`节点 ${editing.node.name} 标签已更新`);
                })
                .catch((e: any) => {
                    setSubmitting(false);
                    message.error(e?.response?.data?.message || e?.message || '请求失败');
                });
        }).catch(() => {
            // 表单校验未通过，antd 已标错
        });
    };

    // 扁平化所有集群节点并带上所属集群名，用于表格与行操作回填
    const rows: Array<INodeRow & { _cluster: string }> = clusters.flatMap((c) =>
        c.nodes.map((n) => ({ ...n, _cluster: c.name }))
    );

    const columns: ColumnsType<INodeRow & { _cluster: string }> = [
        { title: '集群', dataIndex: '_cluster', key: '_cluster', width: 100, ellipsis: true },
        { title: '节点', dataIndex: 'name', key: 'name', width: 180, ellipsis: true },
        {
            title: '状态', dataIndex: 'status', key: 'status', width: 90,
            render: (v: string) => (v === 'Ready' ? <Tag color="green">就绪</Tag> : <Tag color="red">未就绪</Tag>),
        },
        {
            title: '角色', dataIndex: 'roles', key: 'roles', width: 120,
            render: (roles: string[]) => (roles || []).map((r) => <Tag key={r}>{r}</Tag>),
        },
        {
            title: 'CPU（alloc/容量）', key: 'cpu', width: 140,
            render: (_: any, r: INodeRow) => `${r.cpu_alloc}/${r.cpu_capacity} 核`,
        },
        {
            title: '内存（alloc/容量）', key: 'mem', width: 150,
            render: (_: any, r: INodeRow) => `${r.mem_alloc}/${r.mem_capacity} GB`,
        },
        {
            title: 'GPU（alloc/容量）', key: 'gpu', width: 140,
            render: (_: any, r: INodeRow) => `${r.gpu_alloc}/${r.gpu_capacity} 卡`,
        },
        {
            title: '调度标签', key: 'labels', ellipsis: true,
            render: (_: any, r: INodeRow) => {
                const shown = ['org', 'gpu-type', 'share', 'train', 'rdma', 'vgpu']
                    .filter((k) => (r.labels[k] !== undefined && r.labels[k] !== ''))
                    .map((k) => `${k}=${r.labels[k]}`);
                return shown.length ? shown.join('  ') : '—';
            },
        },
        {
            title: '污点', key: 'taints', width: 160, ellipsis: true,
            render: (_: any, r: INodeRow) => (r.taints.length ? r.taints.map((t) => `${t.key}=${t.effect}`).join(' ') : '—'),
        },
        {
            title: '操作', key: 'actions', width: 110,
            render: (_: any, r: INodeRow & { _cluster: string }) => (
                <div className="d-f ac">
                    <Button type="link" size="small" className="p0" icon={<TagOutlined />}
                        onClick={() => openEdit(r._cluster, r)}>编辑标签</Button>
                </div>
            ),
        },
    ];

    return (
        <div className="node-manage-page">
            <Card title="机器管理" bordered={false}
                extra={<Button icon={<ReloadOutlined />} onClick={load}>刷新</Button>}>
                {!loading && !clusters.length && <div style={{ color: '#999', marginBottom: 8 }}>暂无可达集群或节点</div>}
                <Table
                    rowKey={(r) => `${r._cluster}:${r.name}`}
                    size="small"
                    loading={loading}
                    dataSource={rows}
                    columns={columns}
                    pagination={false}
                />
                <Modal
                    visible={modalOpen}
                    title={editing ? `编辑节点标签：${editing.node.name}` : '编辑节点标签'}
                    width={560}
                    confirmLoading={submitting}
                    okText="保存"
                    cancelText="取消"
                    onOk={handleSubmit}
                    onCancel={closeModal}
                >
                    <Form form={form} layout="vertical">
                        <Form.Item name="org" label="资源组 org" extra="写入 org 标签，调度走 nodeAffinity `org in (...)`">
                            <Input placeholder="如 ai" />
                        </Form.Item>
                        <Form.Item name="gpu-type" label="卡型 gpu-type" extra="如 V100 / A100">
                            <Input placeholder="如 V100" />
                        </Form.Item>
                        <Form.Item name="share" label="允许共享 share" valuePropName="checked">
                            <Switch checkedChildren="true" unCheckedChildren="false" />
                        </Form.Item>
                        <Form.Item name="train" label="训练场景 train" valuePropName="checked">
                            <Switch checkedChildren="true" unCheckedChildren="false" />
                        </Form.Item>
                        <Form.Item name="rdma" label="RDMA 开关 rdma" valuePropName="checked" extra="分布式训练通信网卡">
                            <Switch checkedChildren="true" unCheckedChildren="false" />
                        </Form.Item>
                        <Form.Item name="vgpu" label="vGPU 开关 vgpu" valuePropName="checked">
                            <Switch checkedChildren="true" unCheckedChildren="false" />
                        </Form.Item>
                    </Form>
                </Modal>
            </Card>
        </div>
    );
}