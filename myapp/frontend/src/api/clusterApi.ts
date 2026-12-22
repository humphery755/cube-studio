import { AxiosResponse } from 'axios'
import axios from './index'

// 集群列表行：/cluster/api/list 直接返回数组（无包裹层）
// cpu_total 单位核、mem_total 单位 GB、gpu_total 单位卡；kubeconfig 缺失或不可达时 reachable=false 且资源数字全为 0
export interface IClusterSummary {
    name: string
    host: string
    reachable: boolean
    ready: number
    node_count: number
    cpu_total: number
    mem_total: number
    gpu_total: number
}

// 探活节点明细
export interface IClusterProbeNode {
    ip: string
    ready: boolean
    cpu: number
    gpu: number
}

// 探活结果：/cluster/api/probe/<name> 直接返回对象；查无此集群时 reachable=false、nodes=[]
export interface IClusterProbe {
    name: string
    reachable: boolean
    nodes: IClusterProbeNode[]
}

// 登记/编辑/删除的返回：ok=false 时 message 为服务端拒绝原因，需原样展示
export interface IClusterMutationResult {
    ok: boolean
    message: string
    config_manual_steps?: string
}

// 登记与编辑的请求体：编辑时 name 定位目标，kubeconfig 整体覆盖
export interface IClusterFormValues {
    name: string
    host: string
    kubeconfig: string
}

// 集群列表，含节点/资源总量与探活标注
export const getClusterList = (): Promise<AxiosResponse<IClusterSummary[]>> => {
    return axios.get('/cluster/api/list')
}

// 集群探活，返回节点明细
export const getClusterProbe = (name: string): Promise<AxiosResponse<IClusterProbe>> => {
    return axios.get(`/cluster/api/probe/${encodeURIComponent(name)}`)
}

// 登记新集群：落盘 kubeconfig 并探活，失败自动回滚删除
export const addCluster = (data: IClusterFormValues): Promise<AxiosResponse<IClusterMutationResult>> => {
    return axios.post('/cluster/api/add', data)
}

// 编辑集群：覆盖 kubeconfig 并探活，失败恢复编辑前文件
export const editCluster = (data: IClusterFormValues): Promise<AxiosResponse<IClusterMutationResult>> => {
    return axios.post('/cluster/api/edit', data)
}

// 删除集群：被项目组引用/运行环境在用/路径不受控时拒绝（ok=false + message）
export const deleteCluster = (name: string): Promise<AxiosResponse<IClusterMutationResult>> => {
    return axios.post('/cluster/api/delete', { name })
}
