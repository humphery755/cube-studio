import { ReloadOutlined } from '@ant-design/icons';
import { Button, Card, Input, Space, Table, Tabs, Tag, message } from 'antd';
import { ColumnsType } from 'antd/es/table';
import React, { useCallback, useEffect, useState } from 'react';
import {
    getInferenceMetrics,
    getMachineMetrics,
    getPodMetrics,
    IInferenceMetric,
    IMachineMetric,
    IPodMetric,
} from '../../api/monitorApi';

// 平台监控页（L65-1~5、L65-8）：机器 GPU/CPU/内存/网络/磁盘/IB/NPU、Pod、推理服务 QPS/吞吐/vGPU。
// 数据源为 Prometheus（PromQL 查询由后端 /monitor/api/* 完成），Prometheus 不可达时后端显式报错。

const fmtNum = (v?: number, digits = 2) => (v === undefined || v === null ? '-' : Number(v).toFixed(digits));
const fmtBytes = (v?: number) => {
    if (v === undefined || v === null) return '-';
    const units = ['B', 'KB', 'MB', 'GB', 'TB'];
    let value = Number(v);
    let idx = 0;
    while (value >= 1024 && idx < units.length - 1) {
        value /= 1024;
        idx += 1;
    }
    return `${value.toFixed(2)} ${units[idx]}`;
};
const fmtPercent = (v?: number) => (v === undefined || v === null ? '-' : `${Number(v).toFixed(2)}%`);

function MachineTab() {
    const [instance, setInstance] = useState('');
    const [data, setData] = useState<IMachineMetric[]>([]);
    const [loading, setLoading] = useState(false);
    const load = useCallback(() => {
        setLoading(true);
        getMachineMetrics(instance.trim())
            .then((res) => {
                setLoading(false);
                setData(res.data?.result?.nodes || []);
            })
            .catch((e: any) => {
                setLoading(false);
                setData([]);
                message.error(e?.response?.data?.message || e?.message || '机器监控查询失败（Prometheus 不可达？）');
            });
    }, [instance]);
    useEffect(() => { load(); }, [load]);

    const columns: ColumnsType<IMachineMetric> = [
        { title: '节点', dataIndex: 'instance', key: 'instance', width: 190 },
        { title: 'CPU 使用率', key: 'cpu', render: (_: any, r) => fmtPercent(r.cpu_usage) },
        { title: '内存使用率', key: 'mem', render: (_: any, r) => fmtPercent(r.memory_usage) },
        { title: 'GPU 利用率', key: 'gpu', render: (_: any, r) => fmtPercent(r.gpu_util) },
        { title: 'GPU 显存', key: 'gpumem', render: (_: any, r) => fmtPercent(r.gpu_memory_usage) },
        { title: 'NPU 利用率', key: 'npu', render: (_: any, r) => fmtPercent(r.npu_util) },
        { title: 'NPU 显存', key: 'npumem', render: (_: any, r) => fmtBytes(r.npu_memory_used_bytes) },
        { title: '网络接收', key: 'netrx', render: (_: any, r) => `${fmtBytes(r.net_rx_bytes)}/s` },
        { title: '网络发送', key: 'nettx', render: (_: any, r) => `${fmtBytes(r.net_tx_bytes)}/s` },
        { title: '磁盘读', key: 'diskread', render: (_: any, r) => `${fmtBytes(r.disk_read_bytes)}/s` },
        { title: '磁盘写', key: 'diskwrite', render: (_: any, r) => `${fmtBytes(r.disk_write_bytes)}/s` },
        { title: 'IB 接收', key: 'ibrx', render: (_: any, r) => `${fmtBytes(r.ib_rx_bytes)}/s` },
        { title: 'IB 发送', key: 'ibtx', render: (_: any, r) => `${fmtBytes(r.ib_tx_bytes)}/s` },
    ];

    return (
        <div>
            <Space style={{ marginBottom: 12 }}>
                <Input.Search
                    allowClear
                    placeholder="按节点过滤（instance 关键字）"
                    enterButton="查询"
                    onSearch={(v) => setInstance(v)}
                    style={{ width: 280 }}
                />
                <Button icon={<ReloadOutlined />} onClick={load} loading={loading}>刷新</Button>
            </Space>
            <Table rowKey="instance" size="small" loading={loading} dataSource={data} columns={columns} pagination={{ pageSize: 20 }} scroll={{ x: 1400 }} />
        </div>
    );
}

function PodTab() {
    const [namespace, setNamespace] = useState('');
    const [pod, setPod] = useState('');
    const [data, setData] = useState<IPodMetric[]>([]);
    const [loading, setLoading] = useState(false);
    const load = useCallback(() => {
        setLoading(true);
        getPodMetrics({ namespace: namespace.trim(), pod: pod.trim() })
            .then((res) => {
                setLoading(false);
                setData(res.data?.result?.pods || []);
            })
            .catch((e: any) => {
                setLoading(false);
                setData([]);
                message.error(e?.response?.data?.message || e?.message || 'Pod 监控查询失败（Prometheus 不可达？）');
            });
    }, [namespace, pod]);
    useEffect(() => { load(); }, [load]);

    const columns: ColumnsType<IPodMetric> = [
        { title: '命名空间', dataIndex: 'namespace', key: 'namespace', width: 140 },
        { title: 'Pod', dataIndex: 'pod', key: 'pod', width: 260, ellipsis: true },
        { title: 'CPU（核）', key: 'cpu', render: (_: any, r) => fmtNum(r.cpu_cores, 3) },
        { title: '内存', key: 'mem', render: (_: any, r) => fmtBytes(r.memory_bytes) },
        { title: 'GPU 利用率', key: 'gpu', render: (_: any, r) => fmtPercent(r.gpu_util) },
        { title: 'NPU 利用率', key: 'npu', render: (_: any, r) => fmtPercent(r.npu_util) },
        { title: '网络接收', key: 'netrx', render: (_: any, r) => `${fmtBytes(r.net_rx_bytes)}/s` },
        { title: '网络发送', key: 'nettx', render: (_: any, r) => `${fmtBytes(r.net_tx_bytes)}/s` },
    ];

    return (
        <div>
            <Space style={{ marginBottom: 12 }}>
                <Input placeholder="命名空间（如 pipeline）" value={namespace} onChange={(e) => setNamespace(e.target.value)} style={{ width: 200 }} />
                <Input placeholder="Pod 名关键字" value={pod} onChange={(e) => setPod(e.target.value)} style={{ width: 220 }} />
                <Button onClick={load} loading={loading}>查询</Button>
                <Button icon={<ReloadOutlined />} onClick={load}>刷新</Button>
            </Space>
            <Table
                rowKey={(r) => `${r.namespace}/${r.pod}`}
                size="small"
                loading={loading}
                dataSource={data}
                columns={columns}
                pagination={{ pageSize: 20 }}
            />
        </div>
    );
}

function InferenceTab() {
    const [namespace, setNamespace] = useState('service');
    const [service, setService] = useState('');
    const [data, setData] = useState<IInferenceMetric[]>([]);
    const [loading, setLoading] = useState(false);
    const load = useCallback(() => {
        setLoading(true);
        getInferenceMetrics({ namespace: namespace.trim() || 'service', service: service.trim() })
            .then((res) => {
                setLoading(false);
                setData(res.data?.result?.services || []);
            })
            .catch((e: any) => {
                setLoading(false);
                setData([]);
                message.error(e?.response?.data?.message || e?.message || '推理服务监控查询失败（Prometheus 不可达？）');
            });
    }, [namespace, service]);
    useEffect(() => { load(); }, [load]);

    const columns: ColumnsType<IInferenceMetric> = [
        { title: '推理服务', dataIndex: 'service', key: 'service', width: 220 },
        { title: 'QPS', key: 'qps', render: (_: any, r) => fmtNum(r.qps, 3) },
        { title: '请求吞吐', key: 'reqbytes', render: (_: any, r) => `${fmtBytes(r.request_bytes_per_sec)}/s` },
        { title: '响应吞吐', key: 'respbytes', render: (_: any, r) => `${fmtBytes(r.response_bytes_per_sec)}/s` },
        { title: 'GPU 利用率', key: 'gpu', render: (_: any, r) => fmtPercent(r.gpu_util) },
        { title: 'NPU 利用率', key: 'npu', render: (_: any, r) => fmtPercent(r.npu_util) },
        { title: 'NPU 显存', key: 'npumem', render: (_: any, r) => fmtBytes(r.npu_memory_used_bytes) },
        { title: 'vGPU 已分配', key: 'vgpualloc', render: (_: any, r) => fmtBytes(r.vgpu_allocated_bytes) },
        { title: 'vGPU 显存占比', key: 'vgpupct', render: (_: any, r) => fmtPercent(r.vgpu_memory_percent) },
    ];

    return (
        <div>
            <Space style={{ marginBottom: 12 }}>
                <Input placeholder="命名空间" value={namespace} onChange={(e) => setNamespace(e.target.value)} style={{ width: 180 }} />
                <Input placeholder="服务名关键字" value={service} onChange={(e) => setService(e.target.value)} style={{ width: 220 }} />
                <Button onClick={load} loading={loading}>查询</Button>
                <Button icon={<ReloadOutlined />} onClick={load}>刷新</Button>
            </Space>
            <Table
                rowKey="service"
                size="small"
                loading={loading}
                dataSource={data}
                columns={columns}
                pagination={{ pageSize: 20 }}
                scroll={{ x: 1200 }}
            />
        </div>
    );
}

export default function MonitorPage() {
    return (
        <div style={{ padding: 16 }}>
            <Card bordered={false} title={<Space>平台监控 <Tag color="blue">Prometheus</Tag></Space>}>
                <Tabs
                    defaultActiveKey="machine"
                    items={[
                        { key: 'machine', label: '机器', children: <MachineTab /> },
                        { key: 'pod', label: 'Pod', children: <PodTab /> },
                        { key: 'inference', label: '推理服务', children: <InferenceTab /> },
                    ]}
                />
            </Card>
        </div>
    );
}
