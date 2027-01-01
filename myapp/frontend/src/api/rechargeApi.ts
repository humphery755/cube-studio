import { AxiosResponse } from 'axios'
import axios from './index'

// 充值接口（/recharge_modelview/api）：账户信息、创建充值订单、订单状态查询
// 返回体为后端统一形态 { status, message, result }；status !== 0 时 axios 拦截器已 toast 并 reject

export interface IBankAccount {
    account_name?: string
    bank_name?: string
    account_no?: string
}

export interface IAccountInfo {
    balance: number
    remark_code: string
    bank_account: IBankAccount
    bank_account_configured: boolean
    lago_enabled: boolean
}

export type RechargeChannel = 'wechat' | 'alipay' | 'offline'

export interface IPayInfo {
    channel: RechargeChannel
    code_url?: string
    qr_code?: string
    remark_code?: string
    bank_account?: IBankAccount
    message?: string
}

export interface IRechargeOrder {
    order_id: string
    status: string
    amount: number
    date?: string
    channel: RechargeChannel
    pay_info?: IPayInfo
    settled_at?: string
}

export interface IRechargeCreateParams {
    amount: number
    channel: RechargeChannel
}

export interface IApiResp<T> {
    status: number
    message: string
    result: T
}

export const getAccount = (): Promise<AxiosResponse<IApiResp<IAccountInfo>>> => {
    return axios.get('/recharge_modelview/api/account')
}

export const createOrder = (data: IRechargeCreateParams): Promise<AxiosResponse<IApiResp<IRechargeOrder>>> => {
    return axios.post('/recharge_modelview/api/order/create', data)
}

export const getOrderStatus = (orderId: string): Promise<AxiosResponse<IApiResp<IRechargeOrder>>> => {
    return axios.get(`/recharge_modelview/api/order/status/${encodeURIComponent(orderId)}`)
}
