import { notification } from 'antd';
import { handleTips } from '../index';
import { errorTipContent, sanitizeTipHtml } from '../tipContent';

jest.mock('antd', () => ({
    notification: {
        info: jest.fn(),
        success: jest.fn(),
        warning: jest.fn(),
        error: jest.fn(),
    },
}));

describe('sanitizeTipHtml 错误提示 HTML 净化（BUG-017）', () => {
    it('整页 HTML（网关/调试器错误页）提取为可读文本，不注入页面结构', () => {
        const html = '<!DOCTYPE html><html><head><title>502 Bad Gateway</title>'
            + '<style>body{color:red}</style></head><body><h1>502 Bad Gateway</h1><p>nginx</p></body></html>';
        const out = sanitizeTipHtml(html);
        expect(out).toBe('502 Bad Gateway');
        expect(out).not.toContain('<');
    });

    it('无 title 的整页 HTML 取正文纯文本（去掉脚本样式）', () => {
        const html = '<html><body><script>window.x=1</script><h1>Internal Server Error</h1><p>详情</p>'
            + '<style>p{color:red}</style></body></html>';
        const out = sanitizeTipHtml(html);
        expect(out).toBe('Internal Server Error 详情');
    });

    it('保留白名单内联链接（view_docker 的查看pod信息）', () => {
        const html = '拉取镜像时间过长，或者打开链接：<a href="/k8s/web/search/dev/default/pod1">查看pod信息</a>';
        expect(sanitizeTipHtml(html)).toBe(
            '拉取镜像时间过长，或者打开链接：<a href="/k8s/web/search/dev/default/pod1">查看pod信息</a>');
    });

    it('移除 script 标签与内容', () => {
        expect(sanitizeTipHtml('before<script>alert(1)</script>after')).toBe('beforeafter');
    });

    it('链接只保留安全协议 href，去掉事件属性', () => {
        expect(sanitizeTipHtml('<a href="javascript:alert(1)" onclick="alert(2)">点击</a>')).toBe('<a>点击</a>');
        expect(sanitizeTipHtml('<a href="https://example.com/x">外链</a>')).toBe(
            '<a href="https://example.com/x">外链</a>');
    });

    it('非白名单标签仅保留文本内容', () => {
        expect(sanitizeTipHtml('<div>hello <b>world</b></div>')).toBe('hello <b>world</b>');
    });

    it('普通文本里的 < 按文本转义，不被当标签吞掉', () => {
        expect(sanitizeTipHtml('SQL 语法错误 near a < 5')).toBe('SQL 语法错误 near a &lt; 5');
    });

    it('超长文本截断', () => {
        const out = sanitizeTipHtml('x'.repeat(500));
        expect(out.length).toBeLessThanOrEqual(301);
    });

    it('空内容返回空串', () => {
        expect(sanitizeTipHtml('')).toBe('');
    });
});

describe('errorTipContent HTTP 错误提示内容（BUG-017）', () => {
    it('仅含布局/图片的 HTML 片段（平台 404 页）净化后为空时回退 HTTP 状态码', () => {
        const html = '<div style="width: 100%; height: calc( 100vh - 224px ); display: flex;"><img src="/static/assets/images/404.jpg" alt="404" /></div>';
        expect(errorTipContent(html, 404)).toBe('404');
    });

    it('整页 HTML 错误页提取可读标题', () => {
        expect(errorTipContent('<html><head><title>502 Bad Gateway</title></head><body><h1>502</h1></body></html>', 502))
            .toBe('502 Bad Gateway');
    });

    it('空响应体回退 HTTP 状态码', () => {
        expect(errorTipContent('', 500)).toBe('500');
    });

    it('正常业务消息原样保留', () => {
        expect(errorTipContent('结果文件不存在，可能已被清理：/data/x.csv', 404))
            .toBe('结果文件不存在，可能已被清理：/data/x.csv');
    });
});

describe('HandleTips.trigger 通知渲染走净化（BUG-017）', () => {
    beforeEach(() => {
        jest.useFakeTimers();
        (notification.error as jest.Mock).mockClear();
    });

    afterEach(() => {
        jest.useRealTimers();
    });

    it('整页 HTML 错误体不再原样注入通知框', () => {
        handleTips.trigger('<html><head><title>500 Internal Server Error</title></head><body><h1>500</h1></body></html>', 'error');
        jest.advanceTimersByTime(600);
        const config = (notification.error as jest.Mock).mock.calls[0][0];
        expect(config.description.props.dangerouslySetInnerHTML.__html).toBe('500 Internal Server Error');
    });
});
