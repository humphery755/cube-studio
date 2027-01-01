import axios, { AxiosResFormat } from '.'

// 数据大屏接口（/dashboard/api）：布局描述 + 单组件 Superset 嵌入配置（guest token 含行级裁剪）
export interface IDashboardColumn {
    widget_id: string
    title: string
    url: string
    ratio: { width: number; height: number }
}

export interface IDashboardRow {
    height: number
    columns: IDashboardColumn[]
}

export interface IDashboardGroup {
    name: string
    rows: IDashboardRow[]
}

export interface IDashboardLayout {
    title: string
    subtitle: string
    scope: { is_admin: boolean; username: string; project_count: number | null }
    groups: IDashboardGroup[]
}

export interface IWidgetEmbed {
    widget_id: string
    title: string
    type: 'superset'
    superset_domain: string
    dashboard_uuid: string
    guest_token: string
    ui_config: Record<string, any>
    rls_count: number
}

export const getDashboardLayout = (): AxiosResFormat<IDashboardLayout> => {
    return axios.get('/dashboard/api/layout')
}

export const getDashboardWidget = (widgetId: string): AxiosResFormat<IWidgetEmbed> => {
    return axios.get(`/dashboard/api/widget/${encodeURIComponent(widgetId)}`)
}
