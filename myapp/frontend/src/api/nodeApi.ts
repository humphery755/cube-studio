import { AxiosResponse } from 'axios'
import axios from './index'

// 节点行：/node/api/list 直接返回集群数组（无包裹层）
// cpu/mem 单位核/GB（k8s 数量折算），gpu 单位卡；kubeconfig 缺失或不可达时 reachable=false 且 nodes=[]
export interface INodeRow {
    name: string
    roles: string[]
    labels: Record<string, string>
    taints: { key: string; value: string; effect: string }[]
    status: 'Ready' | 'NotReady'
    cpu_capacity: string
    cpu_alloc: string
    mem_capacity: string
    mem_alloc: string
    gpu_capacity: string
    gpu_alloc: string
}

export interface INodeCluster {
    name: string
    reachable: boolean
    nodes: INodeRow[]
}

// label 编辑的返回：ok=false 时 message 为服务端拒绝原因，需原样展示
export interface INodeLabelResult {
    ok: boolean
    message: string
}

// label 编辑的请求体：只允许白名单标签（org/gpu-type/share/train/rdma/vgpu）
export interface INodeLabelFormValues {
    cluster: string
    name: string
    labels: Partial<Record<'org' | 'gpu-type' | 'share' | 'train' | 'rdma' | 'vgpu', string>>
}

// 节点列表，实时读取各集群 k8s 节点
export const getNodeList = (): Promise<AxiosResponse<INodeCluster[]>> => {
    return axios.get('/node/api/list')
}

// 节点 label 编辑，白名单标签写入节点
export const editNodeLabels = (data: INodeLabelFormValues): Promise<AxiosResponse<INodeLabelResult>> => {
    return axios.post('/node/api/labels', data)
}
