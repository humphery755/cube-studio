import { Alert, Card, Descriptions, Table, Tabs, Typography } from 'antd';
import React, { useEffect, useState } from 'react';
import { useLocation } from 'react-router-dom';
import { getDatasetExplore, IDatasetExploreResult } from '../../api/datasetApi';
import LoadingStar from '../../components/LoadingStar/LoadingStar';
import './DatasetExplore.less';

const humanSize = (size: number) => {
    if (size >= 1024 * 1024) {
        return `${(size / 1024 / 1024).toFixed(2)} MB`;
    }
    return `${(size / 1024).toFixed(1)} KB`;
};

// 数值列统计与类别列高频取值渲染成一段紧凑文本
const renderStatsOrTopValues = (column: any) => {
    if (column.stats) {
        const s = column.stats;
        return (
            <span className="dataset-explore-stats">
                min {s.min} · max {s.max} · 均值 {s.mean} · 中位数 {s.median} · 标准差 {s.std}
            </span>
        );
    }
    if (column.top_values) {
        return (
            <span className="dataset-explore-stats">
                {column.top_values.map((tv: any) => `${tv.value}×${tv.count}`).join('，')}
            </span>
        );
    }
    return '-';
};

// 数据探索页：表格数据集的一键探索结果（列统计 + 数据预览）
export default function DatasetExplore() {
    const location = useLocation();
    const datasetId = new URLSearchParams(location.search).get('dataset_id') || '';

    const [loading, setLoading] = useState(true);
    const [errMsg, setErrMsg] = useState('');
    const [result, setResult] = useState<IDatasetExploreResult>();

    useEffect(() => {
        if (!datasetId) {
            setLoading(false);
            setErrMsg('缺少 dataset_id 参数：请从数据集列表点击预览图进入');
            return;
        }
        setLoading(true);
        getDatasetExplore(datasetId)
            .then((res) => {
                if (res.data.status === 0) {
                    setResult(res.data.result);
                    setErrMsg('');
                } else {
                    setErrMsg(res.data.message || '探索失败');
                }
            })
            .catch((e: any) => {
                setErrMsg(e?.response?.data?.message || e?.message || '探索请求失败');
            })
            .finally(() => {
                setLoading(false);
            });
    }, [datasetId]);

    if (loading) {
        return (
            <div className="dataset-explore-page">
                <LoadingStar />
            </div>
        );
    }

    if (errMsg) {
        return (
            <div className="dataset-explore-page">
                <Alert type="warning" showIcon message="无法一键探索" description={errMsg} />
            </div>
        );
    }

    if (!result) {
        return <div className="dataset-explore-page" />;
    }

    const profileColumns = [
        { title: '列名', dataIndex: 'name', key: 'name', width: 160, ellipsis: true },
        { title: '类型', dataIndex: 'dtype', key: 'dtype', width: 90 },
        { title: '非空', dataIndex: 'non_null', key: 'non_null', width: 80 },
        {
            title: '缺失率',
            dataIndex: 'missing_rate',
            key: 'missing_rate',
            width: 90,
            render: (v: number) => `${(v * 100).toFixed(1)}%`,
        },
        { title: '唯一值数', dataIndex: 'nunique', key: 'nunique', width: 90 },
        {
            title: '统计/高频值',
            key: 'stats',
            render: (_: any, record: any) => renderStatsOrTopValues(record),
        },
    ];

    const headColumns = Object.keys(result.head[0]?.row || {}).map((col) => ({
        title: col,
        dataIndex: ['row', col],
        key: col,
        ellipsis: true,
        render: (v: any) => (v === null || v === undefined || v === '' ? '-' : String(v)),
    }));

    return (
        <div className="dataset-explore-page">
            <Card title="数据探索" bordered={false}>
                <Descriptions size="small" column={2} bordered>
                    <Descriptions.Item label="数据集">
                        <Typography.Text strong>{result.dataset.label || result.dataset.name}</Typography.Text>
                        （{result.dataset.name} / {result.dataset.version}）
                    </Descriptions.Item>
                    <Descriptions.Item label="规模">
                        {result.shape.rows} 行 × {result.shape.columns} 列 · {humanSize(result.size)}
                    </Descriptions.Item>
                    <Descriptions.Item label="容器内路径" span={2}>
                        <Typography.Text copyable style={{ fontSize: 12 }}>{result.dataset.path || result.file}</Typography.Text>
                    </Descriptions.Item>
                </Descriptions>
                {
                    result.rows_clamped && (
                        <Alert
                            className="dataset-explore-tip"
                            type="warning"
                            showIcon
                            message="预览行数超过平台上限，已按上限截断显示"
                        />
                    )
                }
                <Tabs className="dataset-explore-tabs" defaultActiveKey="columns" items={[
                    {
                        key: 'columns',
                        label: '列统计',
                        children: (
                            <Table
                                rowKey="name"
                                size="small"
                                dataSource={result.columns}
                                columns={profileColumns}
                                pagination={false}
                            />
                        ),
                    },
                    {
                        key: 'head',
                        label: '数据预览',
                        children: (
                            <Table
                                rowKey="row_idx"
                                size="small"
                                dataSource={result.head}
                                columns={headColumns}
                                pagination={{ pageSize: 10, hideOnSinglePage: true }}
                                scroll={{ x: 'max-content' }}
                            />
                        ),
                    },
                ]} />
            </Card>
        </div>
    );
}
