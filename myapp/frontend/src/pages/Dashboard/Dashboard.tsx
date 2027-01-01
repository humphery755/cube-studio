import { ReloadOutlined } from '@ant-design/icons';
import { Button, Card, Empty, Spin, Tag, Typography, message } from 'antd';
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { embedDashboard } from '@superset-ui/embedded-sdk';
import {
    getDashboardLayout,
    getDashboardWidget,
    IDashboardColumn,
    IDashboardLayout,
    IWidgetEmbed,
} from '../../api/dashboardApi';

// 数据大屏页（DOC-27）：布局由 /dashboard/api/layout 给出，每个组件由 /dashboard/api/widget/<id>
// 返回 Superset 嵌入配置（guest token 含按当前用户的行级裁剪），用官方 @superset-ui/embedded-sdk 挂 iframe。

function WidgetFrame({ column }: { column: IDashboardColumn }) {
    const mountRef = useRef<HTMLDivElement>(null);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState('');

    useEffect(() => {
        let unmounted = false;
        let handle: { unmount: () => void } | null = null;
        setLoading(true);
        setError('');
        const load = async () => {
            try {
                const res = await getDashboardWidget(column.widget_id);
                const widget: IWidgetEmbed = res.data.result;
                if (unmounted || !mountRef.current) return;
                handle = (await embedDashboard({
                    id: widget.dashboard_uuid,
                    supersetDomain: widget.superset_domain,
                    mountPoint: mountRef.current,
                    // 后端已按当前用户签发 guest token（rls 规则在令牌内）
                    fetchGuestToken: () => Promise.resolve(widget.guest_token),
                    dashboardUiConfig: widget.ui_config || {},
                })) as any;
                if (!unmounted) setLoading(false);
            } catch (e: any) {
                if (unmounted) return;
                const msg = e?.response?.data?.message || e?.message || '大屏组件加载失败';
                setError(msg);
                setLoading(false);
                message.error(msg);
            }
        };
        load();
        return () => {
            unmounted = true;
            if (handle && typeof handle.unmount === 'function') {
                handle.unmount();
            }
        };
    }, [column.widget_id]);

    return (
        <div
            style={{
                flex: `0 0 calc(${Math.round(column.ratio.width * 100)}% - 12px)`,
                maxWidth: `calc(${Math.round(column.ratio.width * 100)}% - 12px)`,
                display: 'flex',
                flexDirection: 'column',
            }}
        >
            <Card size="small" title={column.title} bordered style={{ flex: 1, display: 'flex', flexDirection: 'column' }}>
                <Spin spinning={loading}>
                    {error ? (
                        <Empty description={error} />
                    ) : (
                        <div ref={mountRef} style={{ minHeight: 260, width: '100%' }} />
                    )}
                </Spin>
            </Card>
        </div>
    );
}

export default function DashboardPage() {
    const [layout, setLayout] = useState<IDashboardLayout | null>(null);
    const [loading, setLoading] = useState(false);

    const load = useCallback(() => {
        setLoading(true);
        getDashboardLayout()
            .then((res) => {
                setLoading(false);
                setLayout(res.data?.result || null);
            })
            .catch((e: any) => {
                setLoading(false);
                message.error(e?.response?.data?.message || e?.message || '大屏布局加载失败');
            });
    }, []);

    useEffect(() => {
        load();
    }, [load]);

    if (!layout) {
        return (
            <div style={{ padding: 24 }}>
                <Spin spinning={loading}>
                    <Empty description="暂无可展示的大屏布局" />
                </Spin>
            </div>
        );
    }

    return (
        <div style={{ padding: 16, background: '#f0f2f5', minHeight: '100%' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
                <div>
                    <Typography.Title level={3} style={{ margin: 0 }}>{layout.title}</Typography.Title>
                    <Typography.Text type="secondary">{layout.subtitle}</Typography.Text>
                </div>
                <div>
                    <Tag color={layout.scope?.is_admin ? 'gold' : 'blue'}>
                        {layout.scope?.is_admin ? '全量视图' : `我的数据（${layout.scope?.username}，${layout.scope?.project_count ?? 0} 个项目组）`}
                    </Tag>
                    <Button icon={<ReloadOutlined />} onClick={load} loading={loading}>刷新</Button>
                </div>
            </div>
            {(layout.groups || []).map((group) => (
                <div key={group.name} style={{ marginBottom: 16 }}>
                    <Typography.Title level={5} style={{ marginBottom: 8 }}>{group.name}</Typography.Title>
                    {(group.rows || []).map((row, rowIndex) => (
                        <div
                            key={`${group.name}-row-${rowIndex}`}
                            style={{
                                display: 'flex',
                                flexWrap: 'wrap',
                                gap: 12,
                                marginBottom: 12,
                                minHeight: 280,
                                height: `${Math.round((row.height || 0.3) * 100)}vh`,
                            }}
                        >
                            {(row.columns || []).map((column) => (
                                <WidgetFrame key={column.widget_id} column={column} />
                            ))}
                        </div>
                    ))}
                </div>
            ))}
        </div>
    );
}
