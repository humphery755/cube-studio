import axios, { AxiosResFormat } from '.'

// 数据血缘接口（/blood，文档 B 节）：节点搜索/自动补全/详情（适配 Marquez 后端或 BLOOD_JSON_PATH 静态 JSON）
export interface IBloodNode {
    node_id: string
    name: string
    platform: string
    node_type: string
    node_type_zh: string
    label: string[]
    upstream: string[]
    downstream: string[]
    color?: string
    shape?: string
}

export interface IBloodControl {
    node_ops: string[]
    direction: string
    platform_color: Record<string, string>
    node_type_zh: Record<string, string>
    focus_node_id: string
    total: number
}

export interface IBloodSubgraph {
    blood: IBloodNode[]
    control: IBloodControl
}

export interface IBloodNameOption {
    node_id: string
    name: string
    platform: string
    node_type: string
    node_type_zh: string
    value: string
    label: string
}

export interface IBloodDetailGroup {
    groupName: string
    groupContent: { label: string; type: string; value: any }
}

export interface IBloodDetailTab {
    detail: IBloodDetailGroup[]
    link: { text: string; url: string }[]
}

export interface IBloodDetailResult {
    _meta?: Record<string, any>
    [tab: string]: IBloodDetailTab | Record<string, any> | undefined
}

export const searchBloodNode = (params: {
    keyword?: string
    node_id?: string
    depth_up?: number
    depth_down?: number
}): AxiosResFormat<IBloodSubgraph> => {
    return axios.get('/blood/search/node', { params })
}

export const searchBloodName = (keyword: string, limit = 20): AxiosResFormat<{ options: IBloodNameOption[]; total: number }> => {
    return axios.get('/blood/search/name', { params: { keyword, limit } })
}

export const showBloodNode = (nodeId: string): AxiosResFormat<IBloodDetailResult> => {
    return axios.get(`/blood/show/${encodeURIComponent(nodeId)}`)
}
