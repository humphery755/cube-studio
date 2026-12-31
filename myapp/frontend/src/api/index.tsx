import Axios, { AxiosResponse } from 'axios';
import { notification } from 'antd';
import cookies from 'js-cookie';
import { errorTipContent, sanitizeTipHtml } from './tipContent';
const baseApi = process.env.REACT_APP_BASE_URL || 'http://localhost/'

export type AxiosResFormat<T> = Promise<AxiosResponse<ResponseFormat<T>>>;
export interface ResponseFormat<T = any> {
    message: string;
    result: T;
    data: T;
    status: number
}

// 判断响应体是否为业务错误形态：error_code+message / err_msg / FAB status!=0
const looksLikeBusinessError = (body: any): boolean => {
    if (!body || typeof body !== 'object' || Array.isArray(body)) {
        return false;
    }
    if (body.error_code && body.message) {
        return true;
    }
    if (typeof body.err_msg === 'string' && body.err_msg) {
        return true;
    }
    if (typeof body.status === 'number' && body.status !== 0) {
        return true;
    }
    return false;
};

// 从业务错误响应体提取用户可读的错误消息；非错误形态返回空串
export const extractResponseMessage = (body: any): string => {
    if (!looksLikeBusinessError(body)) {
        return '';
    }
    const msg = body.message ?? body.msg ?? body.err_msg ?? body.errMsg ?? body.error;
    if (msg === undefined || msg === null || msg === '') {
        return `${body.status}`;
    }
    return typeof msg === 'object' ? JSON.stringify(msg) : `${msg}`;
};

// HTTP 错误体（4xx/5xx）消息提取：错误响应里的 message/msg/err_msg 均视为错误消息（纯 FAB 形态仅含 message 也适用）
const extractHttpErrorMessage = (body: any): string => {
    if (!body || typeof body !== 'object' || Array.isArray(body)) {
        return '';
    }
    const msg = body.message ?? body.msg ?? body.err_msg ?? body.errMsg ?? body.error;
    if (msg === undefined || msg === null || msg === '') {
        return '';
    }
    return typeof msg === 'object' ? JSON.stringify(msg) : `${msg}`;
};

// HTTP 错误响应体解析：后端 response_error 走 json.dumps 时若响应类型未按 JSON 解析，data 可能是 JSON 字符串，先还原再提取
export const parseErrorBody = (data: any): string => {
    if (data === undefined || data === null || data === '') {
        return '';
    }
    if (typeof data === 'string') {
        const trimmed = data.trim();
        if (trimmed[0] === '{' || trimmed[0] === '[') {
            try {
                return extractHttpErrorMessage(JSON.parse(trimmed));
            } catch (e) {
                return data;
            }
        }
        return data;
    }
    return extractHttpErrorMessage(data);
};


const axios = Axios.create({
    timeout: 600000,
    responseType: 'json',
});


class HandleTips {
    private errorQuene: string[] = [];
    private tipsTimer: NodeJS.Timeout | undefined;
    private errorFlag = true;
    private lock = true;
    trigger(content: string, type?: 'success' | 'info' | 'warning' | 'error') {
        if (this.errorQuene.indexOf(content) === -1) {
            this.errorQuene.push(content);
        }
        if (this.errorFlag) {
            this.errorFlag = false;
            this.tipsTimer = setInterval(() => {
                if (this.errorQuene.length) {
                    const contentMsg = this.errorQuene.shift();
                    notification[type || 'info']({
                        message: type,
                        // 通知内容经白名单净化后再注入：整页 HTML 错误体/脚本不得进 DOM（BUG-017）
                        description: <div dangerouslySetInnerHTML={{ __html: sanitizeTipHtml(contentMsg || '') }}></div>,
                    });
                } else {
                    this.tipsTimer && clearInterval(this.tipsTimer);
                    this.errorFlag = true;
                }
            }, 500);
        }
    }

    gotoLogin() {
        if (this.lock) {
            this.lock = false;
            const authUrl = `//${window.location.host}/login/?login_url=${window.location.href}`
            setTimeout(() => {
                window.location.href = authUrl;
            }, 800);
        }
    }

    userlogout() {
        const logoutUrl = `//${window.location.host}/logout`
        setTimeout(() => {
            window.location.href = logoutUrl;
        }, 800);
    }

}

export const handleTips = new HandleTips();

// 请求拦截器
axios.interceptors.request.use(
    (config) => {
        if (!!cookies.get('myapp_username')) {
            let logConfig = config
            return logConfig;
        } else {
            handleTips.gotoLogin();
            return Promise.reject('');
        }
    },
    (error) => {
        return Promise.reject(error);
    }
);

// 响应拦截器
axios.interceptors.response.use(
    (response) => {
        const { data } = response;
        const tipMessage = JSON.parse(response.headers['api_flashes'] || '[]')
        if (tipMessage && Array.isArray(tipMessage) && tipMessage.length) {
            tipMessage.forEach((tip: any) => {
                if (Array.isArray(tip)) {
                    const [type, content] = tip
                    handleTips.trigger(content, type);
                }
            });
        }
        if (data) {
            if (data.error_code === 0 || data.ret === 0) {
                return response;
            } else if (data.error_code && data.message) {
                let errMsg = ''
                if (Object.prototype.toString.call(data.message) === '[object Object]') {
                    errMsg = JSON.stringify(data.message)
                } else {
                    errMsg = `${data.message}`;
                }
                handleTips.trigger(errMsg);
                throw new Error(errMsg);
            } else {
                // 2xx 但带业务错误形态（FAB {status!=0,message} / err_msg）：统一 toast + reject，避免被当作成功静默通过
                const errMsg = extractResponseMessage(data);
                if (errMsg) {
                    handleTips.trigger(errMsg);
                    throw new Error(errMsg);
                }
                return response;
            }
        } else {
            return response;
        }
    },
    (error) => {
        // Any status codes that falls outside the range of 2xx cause this function to trigger
        if (error.response) {
            const tipMessage = JSON.parse(error.response.headers['api_flashes'] || '[]')
            // console.log('tipMessage', tipMessage)
            if (tipMessage && Array.isArray(tipMessage) && tipMessage.length) {
                tipMessage.forEach((tip: any) => {
                    if (Array.isArray(tip)) {
                        const [type, content] = tip
                        handleTips.trigger(content, type);
                    }
                    if (Object.prototype.toString.call(tip) === '[object Object]') {
                        handleTips.trigger(tip.content, tip.type);
                    }
                });
            }

            const { data } = error.response;

            // 先解析响应体（含 FAB json.dumps 双编码字符串形态），提取真实业务消息；
            // HTML 错误页/片段净化后无可读文本时回退 HTTP 状态码，与既有行为一致
            const errMsg = errorTipContent(parseErrorBody(data), error.response.status);

            if (error.response.status === 401) {
                handleTips.trigger('登录超时，需要重新登录');
                handleTips.gotoLogin();
            } else if (error.response.status === 502) {
                handleTips.trigger('网络连接中...');
            } else {
                // 检查是否配置了静默模式（用于特定组件）
                const silentMode = error.config?.headers?.['X-Silent-Error'];
                if (silentMode) {
                    // 静默模式：只在控制台输出，不显示弹窗
                    console.error('请求错误:', error.response.status, errMsg);
                } else {
                    // 正常模式：显示错误弹窗
                    handleTips.trigger(errMsg);
                }
            }
            // throw new Error(`${data ? data.msg : error.response.status}`);
        }
        return Promise.reject(error);
    }
);

export default axios;
