import React, { useMemo, useState } from 'react'
import { Button, Table } from 'antd'
import { DownloadOutlined } from '@ant-design/icons'

interface SpreadsheetViewProps {
    header: (string | number)[]
    data: (string | number)[][]
    onExport?: () => void
}

/**
 * 只读电子表格视图（D1）：分页 + 列排序 + 列宽拖拽 + 文本复制（天然）。
 * 零新依赖——antd Table 分页天然分段渲染千行级结果。
 */
export default function SpreadsheetView({ header, data, onExport }: SpreadsheetViewProps) {
    const [colWidths, setColWidths] = useState<Record<number, number>>({})

    const columns = useMemo(() => header.map((title, idx) => ({
        title: String(title ?? idx),
        dataIndex: String(idx),
        width: colWidths[idx] || 120,
        ellipsis: true,
        sorter: (a: any, b: any) => {
            const av = a[String(idx)]
            const bv = b[String(idx)]
            const an = typeof av === 'number' ? av : parseFloat(String(av))
            const bn = typeof bv === 'number' ? bv : parseFloat(String(bv))
            if (!isNaN(an) && !isNaN(bn)) return an - bn
            return String(av ?? '').localeCompare(String(bv ?? ''))
        },
        onHeaderCell: () => ({
            // 手写列宽拖拽：表头右侧 4px 热区，pointer 事件计算 delta
            onMouseDown: (e: React.MouseEvent) => {
                const target = e.currentTarget as HTMLElement
                const startX = e.clientX
                const startWidth = target.offsetWidth
                const move = (ev: MouseEvent) => {
                    const width = Math.max(60, startWidth + ev.clientX - startX)
                    setColWidths((prev) => ({ ...prev, [idx]: width }))
                }
                const up = () => {
                    document.removeEventListener('mousemove', move)
                    document.removeEventListener('mouseup', up)
                }
                document.addEventListener('mousemove', move)
                document.addEventListener('mouseup', up)
            },
            style: { position: 'relative' as const, cursor: 'col-resize' as const, userSelect: 'none' as const },
        }),
    })), [header, colWidths])

    const dataSource = useMemo(() => data.map((row, rIdx) => {
        const record: any = { __rowKey: rIdx }
        row.forEach((cell, cIdx) => { record[String(cIdx)] = cell })
        return record
    }), [data])

    return (
        <div>
            <div style={{ marginBottom: 8, display: 'flex', justifyContent: 'flex-end' }}>
                {onExport ? <Button size="small" icon={<DownloadOutlined />} onClick={onExport}>{'导出 CSV'}</Button> : null}
            </div>
            <Table
                size="small"
                rowKey="__rowKey"
                columns={columns}
                dataSource={dataSource}
                pagination={{ pageSize: 20, showSizeChanger: true, pageSizeOptions: [10, 20, 50, 100] }}
                scroll={{ x: 'auto', y: 420 }}
            />
        </div>
    )
}
