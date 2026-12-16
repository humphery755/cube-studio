import { AxiosResponse } from 'axios'
import axios from './index'

export interface IDatasetUploadResult {
    path: string
    size: number
}

export interface IDatasetExploreColumnStats {
    min: number | null
    max: number | null
    mean: number | null
    median: number | null
    q25: number | null
    q75: number | null
    std: number | null
}

export interface IDatasetExploreColumn {
    name: string
    dtype: string
    non_null: number
    missing: number
    missing_rate: number
    nunique: number
    stats: IDatasetExploreColumnStats | null
    top_values: { value: string; count: number }[] | null
}

export interface IDatasetExploreResult {
    dataset: { id: number; name: string; label: string; version: string; path: string }
    file: string
    size: number
    shape: { rows: number; columns: number }
    columns: IDatasetExploreColumn[]
    head: { row_idx: number; row: Record<string, any>; truncated_cells: string[] }[]
    rows_clamped?: boolean
}

// 上传样本文件，成功后返回可直接填入数据集 path 字段的容器内路径
export const uploadDatasetFile = (file: File): Promise<AxiosResponse<{ status: number; message: string; result: IDatasetUploadResult }>> => {
    const formData = new FormData()
    formData.append('file', file)
    return axios.post('/dataset_modelview/api/upload_file/', formData, {
        headers: { 'Content-Type': 'multipart/form-data' },
    })
}

// 表格数据集一键探索：列统计 + 数据预览
export const getDatasetExplore = (
    dataset_id: number | string,
    rows = 50,
): Promise<AxiosResponse<{ status: number; message: string; result: IDatasetExploreResult }>> => {
    return axios.get(`/dataset_modelview/api/explore/${dataset_id}`, { params: { rows } })
}
