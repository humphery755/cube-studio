import { DeleteOutlined, ExportOutlined, PlusOutlined, ReloadOutlined } from '@ant-design/icons';
import { Button, Card, Form, Input, InputNumber, Modal, Popconfirm, Table, Tag, message } from 'antd';
import { ColumnsType } from 'antd/es/table';
import React, { useCallback, useEffect, useState } from 'react';
import {
    IStorageLease,
    createStorageLease,
    ensureWorkspace,
    listStorageLeases,
    releaseStorageLease,
    resizeStorageLease,
} from '../../api/rentalApi';
import './StorageLease.less';

// 存储资源页：用户 workspace（每 用户+集群 唯一、惰性自动创建、仅可扩容），PVC 后端按 GB·小时分段计费
export default function StorageLease() {
    const [leases, setLeases] = useState<IStorageLease[]>([]);
    const [loading, setLoading] = useState(true);
    const [createOpen, setCreateOpen] = useState(false);
    const [submitting, setSubmitting] = useState(false);
    const [resizeTarget, setResizeTarget] = useState<IStorageLease | null>(null);
    const [createForm] = Form.useForm();
    const [resizeForm] = Form.useForm();

    const load = useCallback(() => {
        setLoading(true);
        listStorageLeases()
            .then((res) => {
                const result: any = res.data.result || {};
                setLeases(result.data || []);
                setLoading(false);
            })
            .catch((e: any) => {
                setLoading(false);
                message.error(e?.response?.data?.message || e?.message || '存储盘列表加载失败');
            });
    }, []);

    useEffect(() => {
        load();
    }, [load]);

    const openCreate = () => {
        createForm.setFieldsValue({ name: '', cluster: 'dev', size: undefined });
        setCreateOpen(true);
    };

    const handleCreate = () => {
        createForm.validateFields()
            .then((values) => {
                setSubmitting(true);
                createStorageLease({
                    name: values.name || undefined,
                    cluster: values.cluster,
                    size: values.size || undefined,
                })
                    .then(() => {
                        setSubmitting(false);
                        setCreateOpen(false);
                        message.success('存储盘已创建');
                        load();
                    })
                    .catch((e: any) => {
                        setSubmitting(false);
                        message.error(e?.response?.data?.message || e?.message || '创建失败');
                    });
            })
            .catch(() => {
                // 表单校验未通过，antd 已标错
            });
    };

    const handleEnsureWorkspace = (cluster: string) => {
        ensureWorkspace(cluster)
            .then(() => {
                message.success('workspace 已就绪');
                load();
            })
            .catch((e: any) => message.error(e?.response?.data?.message || e?.message || 'workspace 初始化失败'));
    };

    const openResize = (lease: IStorageLease) => {
        resizeForm.setFieldsValue({ size: lease.size + 10 });
        setResizeTarget(lease);
    };

    const handleResize = () => {
        if (!resizeTarget) return;
        resizeForm.validateFields()
            .then((values) => {
                setSubmitting(true);
                resizeStorageLease(resizeTarget.id, values.size)
                    .then(() => {
                        setSubmitting(false);
                        setResizeTarget(null);
                        message.success('扩容成功');
                        load();
                    })
                    .catch((e: any) => {
                        setSubmitting(false);
                        message.error(e?.response?.data?.message || e?.message || '扩容失败');
                    });
            })
            .catch(() => {
                // 表单校验未通过，antd 已标错
            });
    };

    const handleRelease = (id: number) => {
        releaseStorageLease(id)
            .then(() => {
                message.success('存储盘已释放');
                load();
            })
            .catch((e: any) => message.error(e?.response?.data?.message || e?.message || '释放失败'));
    };

    const columns: ColumnsType<IStorageLease> = [
        { title: 'ID', dataIndex: 'id', key: 'id', width: 60 },
        { title: '名称', dataIndex: 'name', key: 'name', width: 180, ellipsis: true },
        { title: '集群', dataIndex: 'cluster', key: 'cluster', width: 100 },
        {
            title: '类型', dataIndex: 'is_workspace', key: 'is_workspace', width: 110,
            render: (v: boolean) => (v ? <Tag color="blue">workspace</Tag> : <Tag>共享盘</Tag>),
        },
        { title: '容量（GB）', dataIndex: 'size', key: 'size', width: 110 },
        { title: '应计容量（GB）', dataIndex: 'chargeable_gb', key: 'chargeable_gb', width: 130 },
        { title: '挂载点', dataIndex: 'mount_path', key: 'mount_path', width: 180, ellipsis: true },
        { title: 'PVC', dataIndex: 'pvc_name', key: 'pvc_name', width: 180, ellipsis: true },
        {
            title: '状态', dataIndex: 'status', key: 'status', width: 100,
            render: (v: string) => (v === 'active' ? <Tag color="green">使用中</Tag> : <Tag color="red">{v}</Tag>),
        },
        {
            title: '操作', key: 'actions', width: 200,
            render: (_: any, r) => (
                <div className="d-f ac storage-lease-actions">
                    {r.status === 'active' && (
                        <Button type="link" size="small" className="p0" icon={<ExportOutlined />}
                            onClick={() => openResize(r)}>扩容</Button>
                    )}
                    {r.status === 'active' && (
                        <Popconfirm title="释放会删除盘内数据，确认释放？" onConfirm={() => handleRelease(r.id)}>
                            <Button type="link" size="small" danger className="p0" icon={<DeleteOutlined />}>释放</Button>
                        </Popconfirm>
                    )}
                </div>
            ),
        },
    ];

    return (
        <div className="storage-lease-page">
            <Card
                title="存储资源"
                bordered={false}
                extra={
                    <div className="d-f ac storage-lease-toolbar">
                        <Button icon={<ReloadOutlined />} onClick={load}>刷新</Button>
                        <Button onClick={() => handleEnsureWorkspace('dev')}>初始化 workspace</Button>
                        <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>创建 workspace</Button>
                    </div>
                }
            >
                <div className="storage-lease-tip">
                    用户 workspace 每「用户 + 集群」唯一、默认容量为免费额度，仅可扩容；超出免费额度的容量按 GB·小时计费，释放才会删除数据。
                </div>
                <Table
                    rowKey="id"
                    size="small"
                    loading={loading}
                    columns={columns}
                    dataSource={leases}
                    pagination={false}
                    scroll={{ x: 1300 }}
                />
            </Card>
            <Modal
                title="创建 workspace"
                visible={createOpen}
                onOk={handleCreate}
                confirmLoading={submitting}
                onCancel={() => setCreateOpen(false)}
                width={520}
            >
                <Form form={createForm} labelCol={{ span: 6 }} wrapperCol={{ span: 17 }}>
                    <Form.Item name="cluster" label="集群" rules={[{ required: true, message: '请填写集群名' }]}>
                        <Input placeholder="如 dev" />
                    </Form.Item>
                    <Form.Item name="name" label="名称">
                        <Input placeholder="留空默认 <用户名>-workspace" />
                    </Form.Item>
                    <Form.Item name="size" label="容量（GB）" extra="留空默认免费额度；仅可扩容，不能超过平台上限">
                        <InputNumber min={1} style={{ width: '100%' }} />
                    </Form.Item>
                </Form>
            </Modal>
            <Modal
                title={resizeTarget ? `扩容 ${resizeTarget.name}（当前 ${resizeTarget.size} GB）` : '扩容'}
                visible={!!resizeTarget}
                onOk={handleResize}
                confirmLoading={submitting}
                onCancel={() => setResizeTarget(null)}
                width={460}
            >
                <Form form={resizeForm} labelCol={{ span: 7 }} wrapperCol={{ span: 16 }}>
                    <Form.Item
                        name="size"
                        label="新容量（GB）"
                        rules={[{ required: true, message: '请填写新容量' }]}
                        extra="仅支持扩容；扩容时按事件分段结算旧容量费用"
                    >
                        <InputNumber min={1} style={{ width: '100%' }} />
                    </Form.Item>
                </Form>
            </Modal>
        </div>
    );
}
