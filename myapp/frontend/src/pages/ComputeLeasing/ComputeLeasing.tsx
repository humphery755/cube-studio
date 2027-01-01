import { PlayCircleOutlined, PoweroffOutlined, ReloadOutlined, DeleteOutlined, KeyOutlined, PlusOutlined } from '@ant-design/icons';
import { Button, Card, Form, Input, Modal, Popconfirm, Select, Switch, Table, Tag, message } from 'antd';
import { ColumnsType } from 'antd/es/table';
import React, { useCallback, useEffect, useState } from 'react';
import {
    IRentalInstance,
    IRentalInstanceFormValues,
    IRentalMarketCluster,
    IRentalMarketNode,
    IRentalSshInfo,
    createRentalInstance,
    getRentalMarket,
    getRentalSshInfo,
    listRentalInstances,
    releaseRentalInstance,
    startRentalInstance,
    stopRentalInstance,
} from '../../api/rentalApi';
import './ComputeLeasing.less';

const STATUS_COLOR: Record<string, string> = {
    created: 'default',
    running: 'green',
    stopped: 'orange',
    released: 'red',
};

const IMAGE_CATEGORIES = [
    { value: 'ide', label: '在线 IDE' },
    { value: 'dev', label: '开发环境' },
    { value: 'model_market', label: '模型市场应用' },
    { value: 'inference', label: '推理服务' },
    { value: 'custom', label: '自定义镜像' },
];

// 算力市场 + 我的租赁实例：按集群看节点空闲 GPU/CPU/内存与单价；创建/开机/关机/释放/SSH
export default function ComputeLeasing() {
    const [clusters, setClusters] = useState<IRentalMarketCluster[]>([]);
    const [marketLoading, setMarketLoading] = useState(true);
    const [instances, setInstances] = useState<IRentalInstance[]>([]);
    const [instanceLoading, setInstanceLoading] = useState(true);
    const [createOpen, setCreateOpen] = useState(false);
    const [submitting, setSubmitting] = useState(false);
    const [sshInfo, setSshInfo] = useState<IRentalSshInfo | null>(null);
    const [form] = Form.useForm();

    const loadMarket = useCallback(() => {
        setMarketLoading(true);
        getRentalMarket()
            .then((res) => {
                setClusters(res.data.result.clusters || []);
                setMarketLoading(false);
            })
            .catch((e: any) => {
                setMarketLoading(false);
                message.error(e?.response?.data?.message || e?.message || '算力市场加载失败');
            });
    }, []);

    const loadInstances = useCallback(() => {
        setInstanceLoading(true);
        listRentalInstances()
            .then((res) => {
                const result: any = res.data.result || {};
                setInstances(result.data || []);
                setInstanceLoading(false);
            })
            .catch((e: any) => {
                setInstanceLoading(false);
                message.error(e?.response?.data?.message || e?.message || '租赁实例加载失败');
            });
    }, []);

    useEffect(() => {
        loadMarket();
        loadInstances();
    }, [loadMarket, loadInstances]);

    const runAction = useCallback(
        (action: (id: number) => Promise<any>, okText: string) => (id: number) => {
            action(id)
                .then(() => {
                    message.success(okText);
                    loadInstances();
                })
                .catch((e: any) => message.error(e?.response?.data?.message || e?.message || `${okText}失败`));
        },
        [loadInstances]
    );

    const handleStart = runAction(startRentalInstance, '开机成功');
    const handleStop = runAction(stopRentalInstance, '关机成功');
    const handleRelease = runAction(releaseRentalInstance, '释放成功');

    const openSsh = (id: number) => {
        getRentalSshInfo(id)
            .then((res) => setSshInfo(res.data.result))
            .catch((e: any) => message.error(e?.response?.data?.message || e?.message || 'SSH 信息获取失败'));
    };

    const openCreate = () => {
        form.setFieldsValue({
            rental_type: 'single_gpu',
            charge_mode: 'on_demand',
            auto_renew: false,
            image_category: 'ide',
            image_config: '{"image": "", "ports": [8080]}',
            resource_cpu: '2',
            resource_memory: '4G',
            resource_gpu: '1(V100)',
        });
        setCreateOpen(true);
    };

    const handleCreate = () => {
        form.validateFields()
            .then((values: IRentalInstanceFormValues) => {
                try {
                    JSON.parse(values.image_config);
                } catch (e) {
                    message.error('image_config 必须是合法 JSON');
                    return;
                }
                setSubmitting(true);
                createRentalInstance(values)
                    .then(() => {
                        setSubmitting(false);
                        setCreateOpen(false);
                        message.success('租赁实例已创建，请点击开机');
                        loadInstances();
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

    const marketRows: Array<IRentalMarketNode & { _cluster: string }> = clusters.flatMap((c) =>
        c.nodes.map((n) => ({ ...n, _cluster: c.name }))
    );

    const marketColumns: ColumnsType<IRentalMarketNode & { _cluster: string }> = [
        { title: '集群', dataIndex: '_cluster', key: '_cluster', width: 90, ellipsis: true },
        { title: '节点', dataIndex: 'node', key: 'node', width: 160, ellipsis: true },
        {
            title: '状态', dataIndex: 'status', key: 'status', width: 100,
            render: (v: string, r) => (v === 'Ready' && r.schedulable ? <Tag color="green">可租</Tag> : <Tag color="red">{v}</Tag>),
        },
        { title: '卡型', dataIndex: 'gpu_type', key: 'gpu_type', width: 90, render: (v: string) => v || '—' },
        {
            title: 'GPU（空闲/总量）', key: 'gpu', width: 150,
            render: (_: any, r) => `${r.gpu_free}/${r.gpu_total} 卡`,
        },
        {
            title: 'CPU（空闲/总量）', key: 'cpu', width: 160,
            render: (_: any, r) => `${r.cpu_free}/${r.cpu_total} 核`,
        },
        {
            title: '内存（空闲/总量）', key: 'mem', width: 170,
            render: (_: any, r) => `${r.memory_free}/${r.memory_total} GB`,
        },
        {
            title: '单卡单价', key: 'price', width: 120,
            render: (_: any, r) => (r.price_per_gpu_hour === null ? '未定价' : `¥${r.price_per_gpu_hour}/小时`),
        },
        {
            title: '整机单价', key: 'whole_price', width: 130,
            render: (_: any, r) => (r.whole_machine_price_per_hour === null ? '—' : `¥${r.whole_machine_price_per_hour}/小时`),
        },
    ];

    const instanceColumns: ColumnsType<IRentalInstance> = [
        { title: 'ID', dataIndex: 'id', key: 'id', width: 60 },
        {
            title: '类型', dataIndex: 'rental_type', key: 'rental_type', width: 110,
            render: (v: string) => (v === 'whole_machine' ? '整机' : '单卡'),
        },
        {
            title: '计费', dataIndex: 'charge_mode', key: 'charge_mode', width: 110,
            render: (v: string, r) => (v === 'daily' ? `按天${r.auto_renew ? '（自动续费）' : ''}` : `按量 ¥${r.price_per_hour}/h`),
        },
        { title: '镜像类目', dataIndex: 'image_category', key: 'image_category', width: 120 },
        {
            title: '资源', key: 'resource', width: 160,
            render: (_: any, r) => `${r.resource_cpu}C / ${r.resource_memory} / ${r.resource_gpu}`,
        },
        {
            title: '状态', dataIndex: 'status', key: 'status', width: 100,
            render: (v: string) => <Tag color={STATUS_COLOR[v] || 'default'}>{v}</Tag>,
        },
        {
            title: '访问地址', dataIndex: 'url', key: 'url', width: 220, ellipsis: true,
            render: (v: string) => (v ? <a href={v} target="_blank" rel="noreferrer">{v}</a> : '—'),
        },
        { title: '开机时间', dataIndex: 'start_time', key: 'start_time', width: 170 },
        {
            title: '操作', key: 'actions', width: 260,
            render: (_: any, r) => (
                <div className="d-f ac compute-leasing-actions">
                    {(r.status === 'created' || r.status === 'stopped') && (
                        <Button type="link" size="small" className="p0" icon={<PlayCircleOutlined />}
                            onClick={() => handleStart(r.id)}>开机</Button>
                    )}
                    {r.status === 'running' && (
                        <>
                            <Button type="link" size="small" className="p0" icon={<PoweroffOutlined />}
                                onClick={() => handleStop(r.id)}>关机</Button>
                            <Button type="link" size="small" className="p0" icon={<KeyOutlined />}
                                onClick={() => openSsh(r.id)}>SSH</Button>
                        </>
                    )}
                    {r.status !== 'released' && (
                        <Popconfirm title="释放后不可恢复，确认释放？" onConfirm={() => handleRelease(r.id)}>
                            <Button type="link" size="small" danger className="p0" icon={<DeleteOutlined />}>释放</Button>
                        </Popconfirm>
                    )}
                </div>
            ),
        },
    ];

    return (
        <div className="compute-leasing-page">
            <Card
                title="算力市场"
                bordered={false}
                extra={<Button icon={<ReloadOutlined />} onClick={loadMarket}>刷新</Button>}
                className="compute-leasing-card"
            >
                <Table
                    rowKey={(r) => `${r._cluster}-${r.node}`}
                    size="small"
                    loading={marketLoading}
                    columns={marketColumns}
                    dataSource={marketRows}
                    pagination={false}
                    scroll={{ x: 1200 }}
                />
            </Card>
            <Card
                title="我的租赁实例"
                bordered={false}
                className="compute-leasing-card"
                extra={
                    <div className="d-f ac compute-leasing-toolbar">
                        <Button icon={<ReloadOutlined />} onClick={loadInstances}>刷新</Button>
                        <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>创建实例</Button>
                    </div>
                }
            >
                <Table
                    rowKey="id"
                    size="small"
                    loading={instanceLoading}
                    columns={instanceColumns}
                    dataSource={instances}
                    pagination={false}
                    scroll={{ x: 1200 }}
                />
            </Card>
            <Modal
                title="创建租赁实例"
                visible={createOpen}
                onOk={handleCreate}
                confirmLoading={submitting}
                onCancel={() => setCreateOpen(false)}
                width={640}
            >
                <Form form={form} labelCol={{ span: 6 }} wrapperCol={{ span: 17 }}>
                    <Form.Item name="rental_type" label="租赁类型" rules={[{ required: true, message: '请选择租赁类型' }]}>
                        <Select options={[
                            { value: 'single_gpu', label: '单卡' },
                            { value: 'whole_machine', label: '整机' },
                        ]} />
                    </Form.Item>
                    <Form.Item name="charge_mode" label="计费方式" rules={[{ required: true, message: '请选择计费方式' }]}>
                        <Select options={[
                            { value: 'on_demand', label: '按量计费' },
                            { value: 'daily', label: '按天计费' },
                        ]} />
                    </Form.Item>
                    <Form.Item name="auto_renew" label="自动续费" valuePropName="checked">
                        <Switch />
                    </Form.Item>
                    <Form.Item name="image_category" label="镜像类目" rules={[{ required: true, message: '请选择镜像类目' }]}>
                        <Select options={IMAGE_CATEGORIES} />
                    </Form.Item>
                    <Form.Item
                        name="image_config"
                        label="镜像配置"
                        rules={[{ required: true, message: '请填写镜像配置 JSON' }]}
                        extra='JSON：包含 image、ports、command、args、env、node_selector 等'
                    >
                        <Input.TextArea rows={4} />
                    </Form.Item>
                    <Form.Item name="resource_cpu" label="CPU（核）" rules={[{ required: true }]}>
                        <Input />
                    </Form.Item>
                    <Form.Item name="resource_memory" label="内存" rules={[{ required: true }]}>
                        <Input placeholder="如 4G" />
                    </Form.Item>
                    <Form.Item name="resource_gpu" label="GPU" rules={[{ required: true }]}>
                        <Input placeholder="如 1(V100)" />
                    </Form.Item>
                </Form>
            </Modal>
            <Modal
                title="SSH 登录信息"
                visible={!!sshInfo}
                footer={null}
                onCancel={() => setSshInfo(null)}
            >
                {sshInfo && (
                    <div className="compute-leasing-ssh">
                        <p>主机：{sshInfo.ssh_host}</p>
                        <p>端口：{sshInfo.ssh_port}</p>
                        <p>用户：{sshInfo.ssh_user}</p>
                        <p>密码：{sshInfo.ssh_password}</p>
                        <p>命令：<code>{sshInfo.command}</code></p>
                    </div>
                )}
            </Modal>
        </div>
    );
}
