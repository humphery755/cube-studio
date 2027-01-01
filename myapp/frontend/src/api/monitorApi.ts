import axios, { AxiosResFormat } from '.'

// 平台监控接口（/monitor/api）：Prometheus 查询结果（机器 / Pod / 推理服务），不可达时后端显式报错
export interface IMachineMetric {
    instance: string
    cpu_usage?: number
    memory_usage?: number
    net_rx_bytes?: number
    net_tx_bytes?: number
    disk_read_bytes?: number
    disk_write_bytes?: number
    ib_rx_bytes?: number
    ib_tx_bytes?: number
    gpu_util?: number
    gpu_memory_usage?: number
    npu_util?: number
    npu_memory_used_bytes?: number
}

export interface IPodMetric {
    namespace: string
    pod: string
    cpu_cores?: number
    memory_bytes?: number
    gpu_util?: number
    npu_util?: number
    net_rx_bytes?: number
    net_tx_bytes?: number
}

export interface IInferenceMetric {
    service: string
    qps?: number
    request_bytes_per_sec?: number
    response_bytes_per_sec?: number
    gpu_util?: number
    npu_util?: number
    npu_memory_used_bytes?: number
    vgpu_allocated_bytes?: number
    vgpu_memory_percent?: number
}

export const getMachineMetrics = (instance = ''): AxiosResFormat<{ nodes: IMachineMetric[]; queries: Record<string, string> }> => {
    return axios.get('/monitor/api/machine', { params: instance ? { instance } : {} })
}

export const getPodMetrics = (params: { namespace?: string; pod?: string } = {}): AxiosResFormat<{ pods: IPodMetric[]; queries: Record<string, string> }> => {
    return axios.get('/monitor/api/pod', { params })
}

export const getInferenceMetrics = (params: { namespace?: string; service?: string } = {}): AxiosResFormat<{ services: IInferenceMetric[]; queries: Record<string, string> }> => {
    return axios.get('/monitor/api/inference', { params })
}
