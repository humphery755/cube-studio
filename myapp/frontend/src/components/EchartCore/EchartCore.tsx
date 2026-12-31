import React, { useEffect, useRef } from 'react'
import * as echarts from 'echarts';
// import * as echarts from 'echarts/core';
// import {
//     BarChart,
//     // 系列类型的定义后缀都为 SeriesOption
//     BarSeriesOption,
//     PieChart,
//     PieSeriesOption,
//     LineChart,
//     LineSeriesOption,
//     HeatmapChart,
//     HeatmapSeriesOption
// } from 'echarts/charts';
// import {
//     TitleComponent,
//     // 组件类型的定义后缀都为 ComponentOption
//     TitleComponentOption,
//     TooltipComponent,
//     TooltipComponentOption,
//     GridComponent,
//     GridComponentOption,
//     // 数据集组件
//     DatasetComponent,
//     DatasetComponentOption,
//     LegendComponent,
//     // 内置数据转换器组件 (filter, sort)
//     TransformComponent,
//     CalendarComponentOption,
//     CalendarComponent,
//     VisualMapComponent,
//     VisualMapComponentOption,
//     ToolboxComponent
// } from 'echarts/components';
import { LabelLayout, UniversalTransition } from 'echarts/features';
import { CanvasRenderer } from 'echarts/renderers';
import './EchartCore.less';
import { Spin } from 'antd';
import { FieldNumberOutlined } from '@ant-design/icons';

export type ECOption = echarts.EChartsOption
// 通过 ComposeOption 来组合出一个只有必须组件和图表的 Option 类型
// export type ECOption = echarts.ComposeOption<
//     | BarSeriesOption
//     | LineSeriesOption
//     | TitleComponentOption
//     | TooltipComponentOption
//     | GridComponentOption
//     | DatasetComponentOption
//     | CalendarComponentOption
//     | HeatmapSeriesOption
//     | VisualMapComponentOption
//     | PieSeriesOption
// >;

// // 注册必须的组件
// echarts.use([
//     LegendComponent,
//     TitleComponent,
//     TooltipComponent,
//     GridComponent,
//     DatasetComponent,
//     TransformComponent,
//     CalendarComponent,
//     VisualMapComponent,
//     ToolboxComponent,
//     BarChart,
//     LineChart,
//     PieChart,
//     LabelLayout,
//     HeatmapChart,
//     UniversalTransition,
//     CanvasRenderer
// ]);

interface IProps {
    // option: ECOption
    option: echarts.EChartsOption
    loading?: boolean
    title?: string
    style?: React.CSSProperties
    unit?: string
    data?: {
        xData: any[]
        yData: any[]
    }
    isNoData?: boolean
}

const defaultChartStyle: React.CSSProperties = {
    height: 300
}

// https://echarts.apache.org/handbook/zh/how-to/data/dynamic-data
export default function EchartCore(props: IProps) {
    const chartDomRef = useRef<HTMLDivElement>(null)
    const chartRef = useRef<echarts.ECharts>()

    // 图表实例跟随组件生命周期：挂载初始化一次、卸载释放，option 变化仅重建配置
    useEffect(() => {
        if (!chartDomRef.current) return
        const chart = echarts.init(chartDomRef.current)
        chartRef.current = chart
        return () => {
            chart.dispose()
            chartRef.current = undefined
        }
    }, [])

    useEffect(() => {
        // notMerge：与原「重新 init 后整份 setOption」一致，避免旧 series 残留
        chartRef.current?.setOption(props.option, true)
    }, [props.option, props.data])

    return (
        <Spin spinning={props.loading}>
            <div className="chart-container">
                <div ref={chartDomRef} style={{ ...defaultChartStyle, ...props.style }}></div>
                {
                    props.isNoData ? <div className="chart-nodata">
                        <div>{'暂无数据'}</div>
                    </div> : null
                }
            </div>
        </Spin>
    )
}
