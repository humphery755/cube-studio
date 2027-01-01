import axios, { AxiosResFormat } from '.'

// 可视化模型定义接口（/model_define_modelview/api）：CRUD + 画布配置/层模板/构建导出
export interface IModelDefineRow {
    id: number
    name: string
    describe: string
    workflow: string
    project: any
    dag_json?: string
    config?: string
    expand?: string
    creator?: string
    modified?: string
}

export interface IModelDefineConfig {
    id: number
    name: string
    label: string
    project: string
    workflow: string
    dag_json: Record<string, any>
    config: Record<string, any>
    pipeline_run_button: { name: string; action_url: string }[]
    status: number
}

export const MODEL_DEFINE_WORKFLOWS = ['CNN', 'DNN', 'RNN', 'LSTM', 'GRU', 'Autoencoder', 'Transformer', 'GNN']

export const listModelDefines = (): AxiosResFormat<any> => {
    return axios.get('/model_define_modelview/api/')
}

export const createModelDefine = (data: Record<string, any>): AxiosResFormat<any> => {
    return axios.post('/model_define_modelview/api/', data)
}

export const deleteModelDefine = (id: number): AxiosResFormat<any> => {
    return axios.delete(`/model_define_modelview/api/${id}`)
}

export const getModelDefineConfig = (id: number): AxiosResFormat<IModelDefineConfig> => {
    return axios.get(`/model_define_modelview/api/config/${id}`)
}

export const saveModelDefineConfig = (id: number, data: {
    dag_json: Record<string, any>
    config: Record<string, any>
}): AxiosResFormat<any> => {
    return axios.post(`/model_define_modelview/api/config/${id}`, data)
}

export const getModelDefineTemplates = (id: number): AxiosResFormat<any> => {
    return axios.get(`/model_define_modelview/api/template/list/${id}`)
}

export const submitModelDefine = (id: number): AxiosResFormat<any> => {
    return axios.get(`/model_define_modelview/api/submit_model_define/${id}`, { params: { format: 'json' } })
}

export const getModelDefineWebUrl = (id: number): string => {
    return `/model_define_modelview/api/web/${id}`
}
