import { AxiosResponse } from 'axios'
import axios from './index'

// 算力租赁 / 存储租赁接口（WP-B2）
// 后端统一返回 { status, message, result }；业务拒绝走 400/403，由 axios 拦截器统一弹窗并 reject

export interface IApiEnvelope<T> {
    status: number
    message: string
    result: T
}

export interface IRentalMarketNode {
    node: string
    status: string
    schedulable: boolean
    gpu_type: string
    labels: Record<string, string>
    cpu_total: number
    cpu_used: number
    cpu_free: number
    memory_total: number
    memory_used: number
    memory_free: number
    gpu_total: number
    gpu_used: number
    gpu_free: number
    price_per_gpu_hour: number | null
    whole_machine_price_per_hour: number | null
}

export interface IRentalMarketCluster {
    name: string
    nodes: IRentalMarketNode[]
}

export interface IRentalMarketResult {
    prices: Record<string, number>
    clusters: IRentalMarketCluster[]
}

export interface IRentalInstance {
    id: number
    rental_type: string
    charge_mode: string
    price_per_hour: number
    price_text: string
    auto_renew: boolean
    image_category: string
    image_config: string
    resource_cpu: string
    resource_memory: string
    resource_gpu: string
    status: string
    pod_name: string
    namespace: string
    host: string
    url: string
    ssh_host: string
    ssh_port: number
    ssh_user: string
    storage_lease_id: string
    start_time: string
    stop_time: string
    release_time: string
    expand?: string
    created_on?: string
}

export interface IRentalInstanceFormValues {
    rental_type: string
    charge_mode: string
    auto_renew: boolean
    image_category: string
    image_config: string
    resource_cpu: string
    resource_memory: string
    resource_gpu: string
}

export interface IRentalSshInfo {
    ssh_host: string
    ssh_port: number
    ssh_user: string
    ssh_password: string
    command: string
}

export interface IStorageLease {
    id: number
    name: string
    user_id: number
    cluster: string
    is_workspace: boolean
    size: number
    mount_path: string
    pvc_name: string
    status: string
    expand?: string
    chargeable_gb: number
    created_on?: string
}

export interface IStorageLeaseResult {
    lease: IStorageLease
    bill_id: string
}

// 算力市场：各集群节点空闲 GPU/CPU/内存与单价
export const getRentalMarket = (): Promise<AxiosResponse<IApiEnvelope<IRentalMarketResult>>> => {
    return axios.get('/rental_instance_modelview/api/market')
}

// 我的租赁实例列表（FAB 分页格式：result = { data, count }）
export const listRentalInstances = (): Promise<AxiosResponse<IApiEnvelope<{ data: IRentalInstance[]; count: number }>>> => {
    return axios.get('/rental_instance_modelview/api/')
}

// 创建租赁实例（status=created，需再调用开机）
export const createRentalInstance = (
    data: IRentalInstanceFormValues
): Promise<AxiosResponse<IApiEnvelope<IRentalInstance>>> => {
    return axios.post('/rental_instance_modelview/api/', data)
}

export const startRentalInstance = (id: number): Promise<AxiosResponse<IApiEnvelope<IRentalInstance>>> => {
    return axios.post(`/rental_instance_modelview/api/start/${id}`)
}

export const stopRentalInstance = (id: number): Promise<AxiosResponse<IApiEnvelope<IRentalInstance>>> => {
    return axios.post(`/rental_instance_modelview/api/stop/${id}`)
}

export const releaseRentalInstance = (id: number): Promise<AxiosResponse<IApiEnvelope<IRentalInstance>>> => {
    return axios.post(`/rental_instance_modelview/api/release/${id}`)
}

export const getRentalSshInfo = (id: number): Promise<AxiosResponse<IApiEnvelope<IRentalSshInfo>>> => {
    return axios.get(`/rental_instance_modelview/api/ssh/${id}`)
}

// 存储租赁：列表（只含本人 workspace/共享盘，admin 全量）
export const listStorageLeases = (): Promise<AxiosResponse<IApiEnvelope<{ data: IStorageLease[]; count: number }>>> => {
    return axios.get('/storage_lease_modelview/api/')
}

// 创建存储盘（普通共享盘 v1 不开放，页面固定 is_workspace=true）
export const createStorageLease = (data: {
    name?: string
    cluster: string
    size?: number
}): Promise<AxiosResponse<IApiEnvelope<IStorageLease>>> => {
    return axios.post('/storage_lease_modelview/api/', { ...data, is_workspace: true })
}

// 惰性获取/创建用户 workspace（每 用户+集群 唯一）
export const ensureWorkspace = (cluster: string): Promise<AxiosResponse<IApiEnvelope<IStorageLease>>> => {
    return axios.post('/storage_lease_modelview/api/workspace', { cluster })
}

// 扩容（仅可扩容，超出免费额度按 GB·小时计费）
export const resizeStorageLease = (id: number, size: number): Promise<AxiosResponse<IApiEnvelope<IStorageLeaseResult>>> => {
    return axios.post(`/storage_lease_modelview/api/resize/${id}`, { size })
}

// 释放（删数据逃生口）
export const releaseStorageLease = (id: number): Promise<AxiosResponse<IApiEnvelope<IStorageLeaseResult>>> => {
    return axios.post(`/storage_lease_modelview/api/release/${id}`)
}
