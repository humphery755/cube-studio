import { InboxOutlined } from '@ant-design/icons';
import { Alert, Card, Table, Typography, Upload, message } from 'antd';
import React, { useState } from 'react';
import { uploadDatasetFile } from '../../api/datasetApi';
import './DatasetUpload.less';

interface IUploadedFile {
    name: string;
    size: number;
    path: string;
}

// 文件大小人类可读
const humanSize = (size: number) => {
    if (size >= 1024 * 1024) {
        return `${(size / 1024 / 1024).toFixed(2)} MB`;
    }
    return `${(size / 1024).toFixed(1)} KB`;
};

// 样本上传页：上传样本文件到个人工作目录，把返回的容器内路径填入数据集 path 字段
export default function DatasetUpload() {
    const [files, setFiles] = useState<IUploadedFile[]>([]);

    const customRequest = async (options: any) => {
        const { file, onSuccess, onError } = options;
        try {
            const res = await uploadDatasetFile(file as File);
            setFiles((prev) => [
                { name: file.name, size: res.data.result.size, path: res.data.result.path },
                ...prev,
            ]);
            message.success(`上传成功：${res.data.result.path}`);
            onSuccess?.(res);
        } catch (e: any) {
            const msg = e?.response?.data?.message || e?.message || '上传失败';
            message.error(msg);
            onError?.(e);
        }
    };

    const columns = [
        { title: '文件名', dataIndex: 'name', key: 'name', ellipsis: true, width: 220 },
        { title: '大小', dataIndex: 'size', key: 'size', width: 100, render: (v: number) => humanSize(v) },
        {
            title: '容器内路径（填入数据集的 path 字段）',
            dataIndex: 'path',
            key: 'path',
            ellipsis: true,
            render: (v: string) => <Typography.Text copyable style={{ fontSize: 12 }}>{v}</Typography.Text>,
        },
    ];

    return (
        <div className="dataset-upload-page">
            <Card title="样本上传" bordered={false}>
                <Alert
                    className="dataset-upload-tip"
                    type="info"
                    showIcon
                    message="上传样本文件（图片/音频/文本/表格/压缩包）到你的个人工作目录；上传后把返回的容器内路径填入数据集的「容器内路径」字段（每行一个文件地址）。"
                />
                <Upload.Dragger multiple showUploadList={false} customRequest={customRequest}>
                    <p className="ant-upload-drag-icon"><InboxOutlined /></p>
                    <p className="ant-upload-text">点击或拖拽文件到此处上传</p>
                    <p className="ant-upload-hint">支持 png/jpg/jpeg/txt/csv/tsv/json/jsonl/wav/mp3/mp4/zip/gz，单文件默认上限 500MB</p>
                </Upload.Dragger>
                {
                    files.length > 0 && (
                        <Table
                            className="dataset-upload-table"
                            rowKey="path"
                            size="small"
                            dataSource={files}
                            columns={columns}
                            pagination={false}
                        />
                    )
                }
            </Card>
        </div>
    );
}
