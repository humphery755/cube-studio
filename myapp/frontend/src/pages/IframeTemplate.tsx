import React, { useEffect, useState } from 'react'
import { Alert, Spin } from 'antd'
import { IAppMenuItem, IIframeMenuStatus } from '../api/interface/kubeflowInterface'
import { getIframeStatus } from '../api/kubeflowApi'
import { getParam } from '../util'

export default function IframeTemplate(props?: IAppMenuItem) {
    const [url] = useState(getParam('url') || props?.url)
    const [checked, setChecked] = useState(!props?.check_api)
    const [status, setStatus] = useState<IIframeMenuStatus | null>(null)

    useEffect(() => {
        if (!props?.check_api) {
            return
        }
        // 菜单声明了接入状态端点：入口不可用/未接入时给出可读原因，不给空白 iframe（BUG-015）
        getIframeStatus(props.check_api).then(res => {
            setStatus(res.data)
            setChecked(true)
        }).catch((err: any) => {
            setStatus({
                available: false,
                reason: '标注平台接入状态获取失败：' + (err?.message || err),
            })
            setChecked(true)
        })
    }, [props?.check_api])

    if (!checked) {
        return <div className="w100 h100 d-f ac jc-c"><Spin tip="加载中..." /></div>
    }
    if (status && !status.available) {
        return (
            <div className="p24">
                <Alert
                    type="warning"
                    showIcon
                    message="标注平台暂不可用"
                    description={
                        <div>
                            <div>{status.reason || '未说明原因'}</div>
                            {status.entry_url ? <div>入口地址：{status.entry_url}</div> : null}
                        </div>
                    }
                />
            </div>
        )
    }
    return (
        <>
            <iframe id="_frontendAppCustomFrame_"
                title={props?.title || ''}
                src={(status && status.available && status.entry_url) || url}
                allowFullScreen
                allow="microphone;camera;midi;encrypted-media;"
                className="w100 h100 fade-in"
                style={{ border: 0, display: 'block'}}>
            </iframe>
        </>
    )
}
