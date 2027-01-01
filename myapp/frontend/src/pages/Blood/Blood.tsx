import { ReloadOutlined, SearchOutlined } from '@ant-design/icons';
import { AutoComplete, Button, Card, Descriptions, InputNumber, Space, Spin, Tag, Typography, message } from 'antd';
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
    IBloodDetailResult,
    IBloodNameOption,
    IBloodNode,
    IBloodSubgraph,
    searchBloodName,
    searchBloodNode,
    showBloodNode,
} from '../../api/bloodApi';

// 数据血缘页（DOC-15）：血缘子图展示（文档 B 节 /blood 三接口）+ 节点详情 + 图例
const NODE_W = 176;
const NODE_H = 54;
const GAP_X = 90;
const GAP_Y = 22;

interface IPosition {
    x: number;
    y: number;
}

function layoutGraph(nodes: IBloodNode[], focusId: string): { positions: Record<string, IPosition>; width: number; height: number } {
    const byId = new Map<string, IBloodNode>(nodes.map((n) => [n.node_id, n]));
    const level = new Map<string, number>();
    const queue: string[] = [];
    if (byId.has(focusId)) {
        level.set(focusId, 0);
        queue.push(focusId);
    }
    while (queue.length) {
        const id = queue.shift() as string;
        const current = level.get(id) as number;
        const node = byId.get(id);
        if (!node) continue;
        for (const down of node.downstream || []) {
            if (byId.has(down) && !level.has(down)) {
                level.set(down, current + 1);
                queue.push(down);
            }
        }
        for (const up of node.upstream || []) {
            if (byId.has(up) && !level.has(up)) {
                level.set(up, current - 1);
                queue.push(up);
            }
        }
    }
    for (const node of nodes) {
        if (!level.has(node.node_id)) level.set(node.node_id, 0);
    }
    const columns = new Map<number, string[]>();
    level.forEach((lvl, id) => {
        const list = columns.get(lvl) || [];
        list.push(id);
        columns.set(lvl, list);
    });
    const levels = Array.from(columns.keys()).sort((a, b) => a - b);
    const positions: Record<string, IPosition> = {};
    let maxRows = 0;
    levels.forEach((lvl, colIndex) => {
        const ids = (columns.get(lvl) || []).sort();
        maxRows = Math.max(maxRows, ids.length);
        ids.forEach((id, rowIndex) => {
            positions[id] = {
                x: colIndex * (NODE_W + GAP_X),
                y: rowIndex * (NODE_H + GAP_Y),
            };
        });
    });
    const width = Math.max(levels.length, 1) * (NODE_W + GAP_X) - GAP_X;
    const height = Math.max(maxRows, 1) * (NODE_H + GAP_Y) - GAP_Y;
    return { positions, width, height };
}

function renderGroupValue(type: string, value: any) {
    if (type === 'map' && value && typeof value === 'object') {
        return (
            <Descriptions size="small" column={1} bordered>
                {Object.keys(value).map((key) => (
                    <Descriptions.Item key={key} label={key}>{String(value[key])}</Descriptions.Item>
                ))}
            </Descriptions>
        );
    }
    return <Typography.Text style={{ whiteSpace: 'pre-wrap' }}>{String(value ?? '')}</Typography.Text>;
}

export default function BloodPage() {
    const [keyword, setKeyword] = useState('');
    const [options, setOptions] = useState<IBloodNameOption[]>([]);
    const [depthUp, setDepthUp] = useState(3);
    const [depthDown, setDepthDown] = useState(3);
    const [subgraph, setSubgraph] = useState<IBloodSubgraph | null>(null);
    const [detail, setDetail] = useState<IBloodDetailResult | null>(null);
    const [selectedId, setSelectedId] = useState('');
    const [loading, setLoading] = useState(false);
    const [detailLoading, setDetailLoading] = useState(false);
    const requestSeq = useRef(0);

    const loadGraph = useCallback((params: { keyword?: string; node_id?: string; depth_up?: number; depth_down?: number }) => {
        setLoading(true);
        const seq = ++requestSeq.current;
        searchBloodNode(params)
            .then((res) => {
                if (seq !== requestSeq.current) return;
                setLoading(false);
                const result = res.data?.result;
                if (!result) {
                    message.error('血缘查询返回为空');
                    return;
                }
                setSubgraph(result);
                setSelectedId(result.control?.focus_node_id || '');
            })
            .catch((e: any) => {
                if (seq !== requestSeq.current) return;
                setLoading(false);
                message.error(e?.response?.data?.message || e?.message || '血缘查询失败');
            });
    }, []);

    useEffect(() => {
        loadGraph({ depth_up: depthUp, depth_down: depthDown });
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []);

    const onSearchOptions = (value: string) => {
        setKeyword(value);
        if (!value.trim()) {
            setOptions([]);
            return;
        }
        searchBloodName(value, 20)
            .then((res) => setOptions(res.data?.result?.options || []))
            .catch((e: any) => message.error(e?.response?.data?.message || e?.message || '节点补全失败'));
    };

    const onSearch = (value: string) => {
        const text = (value || '').trim();
        if (!text) {
            loadGraph({ depth_up: depthUp, depth_down: depthDown });
            return;
        }
        loadGraph({ keyword: text, depth_up: depthUp, depth_down: depthDown });
    };

    const loadDetail = (nodeId: string) => {
        if (!nodeId) return;
        setSelectedId(nodeId);
        setDetailLoading(true);
        showBloodNode(nodeId)
            .then((res) => {
                setDetailLoading(false);
                if (res.data?.status !== 0) {
                    setDetail(null);
                    message.error(res.data?.message || '节点暂无详情');
                    return;
                }
                setDetail(res.data.result || null);
            })
            .catch((e: any) => {
                setDetailLoading(false);
                message.error(e?.response?.data?.message || e?.message || '节点详情加载失败');
            });
    };

    const layout = useMemo(() => {
        if (!subgraph) return { positions: {}, width: 0, height: 0 };
        return layoutGraph(subgraph.blood || [], subgraph.control?.focus_node_id || '');
    }, [subgraph]);

    const edges = useMemo(() => {
        if (!subgraph) return [];
        const pairs: { from: string; to: string }[] = [];
        for (const node of subgraph.blood || []) {
            for (const down of node.downstream || []) {
                if (layout.positions[node.node_id] && layout.positions[down]) {
                    pairs.push({ from: node.node_id, to: down });
                }
            }
        }
        return pairs;
    }, [subgraph, layout]);

    const renderDetail = () => {
        if (!detail) return <div style={{ color: '#999' }}>点击节点查看详情</div>;
        const meta = detail._meta || {};
        const tabs = Object.keys(detail).filter((key) => key !== '_meta' && detail[key] && typeof detail[key] === 'object' && 'detail' in (detail[key] as any));
        return (
            <div>
                <Descriptions size="small" column={1} bordered style={{ marginBottom: 12 }}>
                    <Descriptions.Item label="节点">{meta.name || selectedId}</Descriptions.Item>
                    <Descriptions.Item label="类型">{meta.node_type_zh || meta.node_type}</Descriptions.Item>
                    <Descriptions.Item label="平台">{meta.platform}</Descriptions.Item>
                    <Descriptions.Item label="node_id">{meta.node_id}</Descriptions.Item>
                </Descriptions>
                {tabs.length === 0 && <div style={{ color: '#999' }}>暂无详情</div>}
                {tabs.map((tabKey) => {
                    const tab = detail[tabKey] as any;
                    return (
                        <div key={tabKey} style={{ marginBottom: 12 }}>
                            {(tab.detail || []).map((group: any) => (
                                <div key={group.groupName} style={{ marginBottom: 8 }}>
                                    <Typography.Text strong>{group.groupName}</Typography.Text>
                                    <div style={{ marginTop: 4 }}>
                                        {renderGroupValue(group.groupContent?.type, group.groupContent?.value)}
                                    </div>
                                </div>
                            ))}
                            {(tab.link || []).length > 0 && (
                                <Space>
                                    {(tab.link || []).map((link: any) => (
                                        <a key={link.url} href={link.url} target="_blank" rel="noreferrer">{link.text}</a>
                                    ))}
                                </Space>
                            )}
                        </div>
                    );
                })}
            </div>
        );
    };

    const control = subgraph?.control;
    const nodes = subgraph?.blood || [];

    return (
        <div style={{ padding: 16 }}>
            <Card
                bordered={false}
                title="数据血缘"
                extra={
                    <Space wrap>
                        <AutoComplete
                            style={{ width: 280 }}
                            value={keyword}
                            options={options.map((opt) => ({ value: opt.node_id, label: opt.label }))}
                            onSearch={onSearchOptions}
                            onChange={(value) => setKeyword(value)}
                            onSelect={(value: string) => {
                                setKeyword(value);
                                loadGraph({ node_id: value, depth_up: depthUp, depth_down: depthDown });
                            }}
                            placeholder="输入节点名/node_id 搜索"
                        />
                        <span>上游</span>
                        <InputNumber min={0} max={20} value={depthUp} onChange={(v) => setDepthUp(Number(v ?? 3))} />
                        <span>下游</span>
                        <InputNumber min={0} max={20} value={depthDown} onChange={(v) => setDepthDown(Number(v ?? 3))} />
                        <Button type="primary" icon={<SearchOutlined />} onClick={() => onSearch(keyword)}>
                            查询
                        </Button>
                        <Button icon={<ReloadOutlined />} onClick={() => loadGraph({ depth_up: depthUp, depth_down: depthDown })}>
                            重置
                        </Button>
                    </Space>
                }
            >
                {control && (
                    <div style={{ marginBottom: 12 }}>
                        <Space wrap size={12}>
                            <Tag>焦点: {control.focus_node_id || '-'}</Tag>
                            <Tag>节点数: {control.total}</Tag>
                            {Object.keys(control.platform_color || {}).map((platform) => (
                                <Tag key={platform} color={control.platform_color[platform]} style={{ color: '#fff' }}>
                                    {platform}
                                </Tag>
                            ))}
                        </Space>
                    </div>
                )}
                <div style={{ display: 'flex', gap: 16, alignItems: 'flex-start' }}>
                    <div style={{ flex: 1, overflow: 'auto', border: '1px solid #f0f0f0', borderRadius: 4, minHeight: 360, maxHeight: 640 }}>
                        <Spin spinning={loading}>
                            {nodes.length === 0 && !loading ? (
                                <div style={{ padding: 40, color: '#999' }}>
                                    暂无血缘数据（请确认已同步血缘事件或后端 Marquez 可用）
                                </div>
                            ) : (
                                <svg width={Math.max(layout.width + 16, 300)} height={Math.max(layout.height + 16, 120)} style={{ minWidth: '100%' }}>
                                    <defs>
                                        <marker id="blood-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
                                            <path d="M 0 0 L 10 5 L 0 10 z" fill="#8c8c8c" />
                                        </marker>
                                    </defs>
                                    <g transform="translate(8, 8)">
                                        {edges.map((edge) => {
                                            const from = layout.positions[edge.from];
                                            const to = layout.positions[edge.to];
                                            const x1 = from.x + (to.x >= from.x ? NODE_W : 0);
                                            const x2 = to.x + (to.x >= from.x ? 0 : NODE_W);
                                            const y1 = from.y + NODE_H / 2;
                                            const y2 = to.y + NODE_H / 2;
                                            return (
                                                <line
                                                    key={`${edge.from}->${edge.to}`}
                                                    x1={x1}
                                                    y1={y1}
                                                    x2={x2}
                                                    y2={y2}
                                                    stroke="#bfbfbf"
                                                    strokeWidth={1.2}
                                                    markerEnd="url(#blood-arrow)"
                                                />
                                            );
                                        })}
                                        {nodes.map((node) => {
                                            const pos = layout.positions[node.node_id];
                                            if (!pos) return null;
                                            const isFocus = node.node_id === control?.focus_node_id;
                                            const isSelected = node.node_id === selectedId;
                                            return (
                                                <g
                                                    key={node.node_id}
                                                    transform={`translate(${pos.x}, ${pos.y})`}
                                                    style={{ cursor: 'pointer' }}
                                                    onClick={() => loadDetail(node.node_id)}
                                                >
                                                    <rect
                                                        width={NODE_W}
                                                        height={NODE_H}
                                                        rx={8}
                                                        fill="#ffffff"
                                                        stroke={node.color || '#595959'}
                                                        strokeWidth={isFocus || isSelected ? 3 : 1.5}
                                                    />
                                                    <rect width={8} height={NODE_H} rx={2} fill={node.color || '#595959'} />
                                                    <text x={16} y={22} fontSize={12} fontWeight={600} fill="#262626">
                                                        {(node.name || node.node_id).slice(0, 22)}
                                                    </text>
                                                    <text x={16} y={40} fontSize={11} fill="#8c8c8c">
                                                        {node.node_type_zh || node.node_type} · {node.platform}
                                                    </text>
                                                </g>
                                            );
                                        })}
                                    </g>
                                </svg>
                            )}
                        </Spin>
                    </div>
                    <Card size="small" title="节点详情" style={{ width: 420, flex: '0 0 420px' }}>
                        <Spin spinning={detailLoading}>{renderDetail()}</Spin>
                    </Card>
                </div>
            </Card>
        </div>
    );
}
