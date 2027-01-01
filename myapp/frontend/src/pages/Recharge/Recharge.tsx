import { ReloadOutlined } from '@ant-design/icons';
import {
    Alert,
    Button,
    Card,
    Descriptions,
    Divider,
    InputNumber,
    Radio,
    Space,
    Tag,
    Typography,
    message,
} from 'antd';
import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
    IAccountInfo,
    IRechargeOrder,
    RechargeChannel,
    createOrder,
    getAccount,
    getOrderStatus,
} from '../../api/rechargeApi';

const { Text, Paragraph } = Typography;

// 充值页（菜单 recharge）：展示余额与对公账户，创建充值订单（微信/支付宝扫码/对公汇款），轮询订单状态
// 充值档位由前端提供（后端不依赖档位配置）；对公汇款需管理员确认到账（/order/confirm）
const AMOUNT_TIERS = [50, 100, 500, 1000, 2000, 5000];
const POLL_INTERVAL_MS = 3000;

const CHANNEL_LABELS: Record<RechargeChannel, string> = {
    wechat: '微信支付',
    alipay: '支付宝',
    offline: '对公汇款',
};

export default function Recharge() {
    const [account, setAccount] = useState<IAccountInfo | null>(null);
    const [accountLoading, setAccountLoading] = useState(true);
    const [amount, setAmount] = useState<number>(100);
    const [channel, setChannel] = useState<RechargeChannel>('wechat');
    const [submitting, setSubmitting] = useState(false);
    const [order, setOrder] = useState<IRechargeOrder | null>(null);
    const pollTimer = useRef<number | null>(null);

    const loadAccount = useCallback(() => {
        setAccountLoading(true);
        getAccount()
            .then((res) => {
                setAccount(res.data.result || null);
                setAccountLoading(false);
            })
            .catch((e: any) => {
                setAccountLoading(false);
                message.error(e?.response?.data?.message || e?.message || '账户信息加载失败');
            });
    }, []);

    useEffect(() => {
        loadAccount();
    }, [loadAccount]);

    const stopPolling = useCallback(() => {
        if (pollTimer.current !== null) {
            window.clearInterval(pollTimer.current);
            pollTimer.current = null;
        }
    }, []);

    useEffect(() => {
        return () => stopPolling();
    }, [stopPolling]);

    const refreshStatus = useCallback(
        (orderId: string) => {
            getOrderStatus(orderId)
                .then((res) => {
                    const latest = res.data.result;
                    setOrder((prev) => ({ ...(prev || {}), ...latest }));
                    if (latest.status === 'paid') {
                        stopPolling();
                        message.success('充值已到账，余额已更新');
                        loadAccount();
                    }
                })
                .catch((e: any) => {
                    stopPolling();
                    message.error(e?.response?.data?.message || e?.message || '订单状态查询失败');
                });
        },
        [loadAccount, stopPolling]
    );

    const startPolling = useCallback(
        (orderId: string) => {
            stopPolling();
            pollTimer.current = window.setInterval(() => refreshStatus(orderId), POLL_INTERVAL_MS);
        },
        [refreshStatus, stopPolling]
    );

    const handleSubmit = () => {
        if (!amount || amount <= 0) {
            message.error('请输入大于 0 的充值金额');
            return;
        }
        setSubmitting(true);
        createOrder({ amount, channel })
            .then((res) => {
                setSubmitting(false);
                const created = res.data.result;
                setOrder(created);
                if (created.status !== 'paid') {
                    startPolling(created.order_id);
                }
            })
            .catch((e: any) => {
                setSubmitting(false);
                message.error(e?.response?.data?.message || e?.message || '创建充值订单失败');
            });
    };

    const payInfo = order?.pay_info;
    const paid = order?.status === 'paid';

    return (
        <div style={{ padding: 16 }}>
            <Card title="账户余额" loading={accountLoading} extra={<Button icon={<ReloadOutlined />} onClick={loadAccount}>刷新</Button>}>
                <Descriptions column={2} size="small">
                    <Descriptions.Item label="可用余额">
                        <Text strong style={{ fontSize: 18 }}>¥ {account ? Number(account.balance).toFixed(2) : '0.00'}</Text>
                    </Descriptions.Item>
                    <Descriptions.Item label="汇款识别码">
                        {account ? <Text code copyable>{account.remark_code}</Text> : '-'}
                    </Descriptions.Item>
                    <Descriptions.Item label="对公账户">
                        {account && account.bank_account_configured ? (
                            <Space direction="vertical" size={0}>
                                <Text>{account.bank_account.account_name || '-'}</Text>
                                <Text>{account.bank_account.bank_name || '-'}</Text>
                                <Text copyable>{account.bank_account.account_no}</Text>
                            </Space>
                        ) : (
                            <Text type="secondary">未配置对公账户</Text>
                        )}
                    </Descriptions.Item>
                    <Descriptions.Item label="计费平台">
                        {account?.lago_enabled ? <Tag color="green">Lago 已接入</Tag> : <Tag>本地账本</Tag>}
                    </Descriptions.Item>
                </Descriptions>
            </Card>

            <Card title="账户充值" style={{ marginTop: 16 }}>
                <Space direction="vertical" size="middle" style={{ width: '100%' }}>
                    <Space wrap>
                        {AMOUNT_TIERS.map((tier) => (
                            <Button
                                key={tier}
                                type={amount === tier ? 'primary' : 'default'}
                                onClick={() => setAmount(tier)}
                            >
                                ¥ {tier}
                            </Button>
                        ))}
                    </Space>
                    <Space>
                        <Text>自定义金额：</Text>
                        <InputNumber
                            min={1}
                            precision={2}
                            value={amount}
                            onChange={(v) => setAmount(Number(v) || 0)}
                            addonBefore="¥"
                            style={{ width: 200 }}
                        />
                    </Space>
                    <Space>
                        <Text>支付方式：</Text>
                        <Radio.Group
                            value={channel}
                            onChange={(e) => setChannel(e.target.value as RechargeChannel)}
                            optionType="button"
                            buttonStyle="solid"
                        >
                            <Radio.Button value="wechat">{CHANNEL_LABELS.wechat}</Radio.Button>
                            <Radio.Button value="alipay">{CHANNEL_LABELS.alipay}</Radio.Button>
                            <Radio.Button value="offline">{CHANNEL_LABELS.offline}</Radio.Button>
                        </Radio.Group>
                    </Space>
                    <Button type="primary" loading={submitting} onClick={handleSubmit}>
                        创建充值订单
                    </Button>
                </Space>
                <Divider />
                {order && (
                    <Space direction="vertical" size="small" style={{ width: '100%' }}>
                        <Descriptions column={2} size="small" title="当前订单">
                            <Descriptions.Item label="订单号">
                                <Text code copyable>{order.order_id}</Text>
                            </Descriptions.Item>
                            <Descriptions.Item label="金额">¥ {Number(order.amount).toFixed(2)}</Descriptions.Item>
                            <Descriptions.Item label="渠道">{CHANNEL_LABELS[order.channel] || order.channel}</Descriptions.Item>
                            <Descriptions.Item label="状态">
                                {paid ? <Tag color="green">已到账</Tag> : <Tag color="orange">待支付</Tag>}
                            </Descriptions.Item>
                        </Descriptions>
                        {!paid && payInfo && (payInfo.channel === 'wechat' || payInfo.channel === 'alipay') && (
                            <Alert
                                type="info"
                                showIcon
                                message={payInfo.channel === 'wechat' ? '请使用微信扫码支付' : '请使用支付宝扫码支付'}
                                description={
                                    <Space direction="vertical" size={4}>
                                        <Text>支付完成后本页会自动刷新到账状态。</Text>
                                        {payInfo.code_url && (
                                            <Paragraph copyable style={{ marginBottom: 0 }}>
                                                支付链接：{payInfo.code_url}
                                            </Paragraph>
                                        )}
                                        {payInfo.qr_code && (
                                            <Paragraph copyable style={{ marginBottom: 0 }}>
                                                支付二维码内容：{payInfo.qr_code}
                                            </Paragraph>
                                        )}
                                    </Space>
                                }
                            />
                        )}
                        {!paid && payInfo && payInfo.channel === 'offline' && (
                            <Alert
                                type="warning"
                                showIcon
                                message="请按对公账户汇款并在备注中填写汇款识别码"
                                description={
                                    <Space direction="vertical" size={4}>
                                        <Text>汇款识别码：{payInfo.remark_code || account?.remark_code || '-'}</Text>
                                        <Text>
                                            收款账户：{payInfo.bank_account?.account_name || '-'} /{' '}
                                            {payInfo.bank_account?.bank_name || '-'} /{' '}
                                            {payInfo.bank_account?.account_no || '-'}
                                        </Text>
                                        <Text type="secondary">管理员确认到账后余额自动入账（本页自动刷新状态）</Text>
                                    </Space>
                                }
                            />
                        )}
                        {paid && <Alert type="success" showIcon message="充值成功，余额已入账" />}
                    </Space>
                )}
            </Card>
        </div>
    );
}
