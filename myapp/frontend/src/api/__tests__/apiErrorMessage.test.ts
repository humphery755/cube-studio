import {
    extractResponseMessage,
    parseErrorBody,
} from '../index';

describe('extractResponseMessage 业务错误消息提取', () => {
    it('FAB 业务错误形态 status!=0+message：提取真实 message（BUG-005 主形态）', () => {
        const body = { result: {}, status: 1, message: '同名同版本数据集已存在：ds / v1' };
        expect(extractResponseMessage(body)).toBe('同名同版本数据集已存在：ds / v1');
    });

    it('FAB 成功形态 status=0+message=success：不视为错误', () => {
        const body = { result: { id: 1 }, status: 0, message: 'success' };
        expect(extractResponseMessage(body)).toBe('');
    });

    it('err_msg 形态：提取 err_msg 文本', () => {
        expect(extractResponseMessage({ err_msg: '查询sql必须包含limit' })).toBe('查询sql必须包含limit');
        expect(extractResponseMessage({ status: -1, err_msg: '重复登记' })).toBe('重复登记');
    });

    it('error_code+message 形态：提取 message', () => {
        expect(extractResponseMessage({ error_code: 1001, message: '参数不合法' })).toBe('参数不合法');
    });

    it('message 为对象时序列化为 JSON 字符串', () => {
        expect(extractResponseMessage({ status: 1, message: { name: '已存在' } })).toBe('{"name":"已存在"}');
    });

    it('status!=0 但无 message 字段：回退到状态码文本', () => {
        expect(extractResponseMessage({ status: 1, result: {} })).toBe('1');
    });

    it('正常数据负载（无 status/err_msg/error_code）：不视为错误', () => {
        expect(extractResponseMessage({ rows: [1, 2], count: 2 })).toBe('');
        expect(extractResponseMessage([1, 2, 3])).toBe('');
        expect(extractResponseMessage(null)).toBe('');
        expect(extractResponseMessage('plain text')).toBe('');
    });
});

describe('parseErrorBody HTTP 错误响应体解析（后端双编码 JSON 字符串）', () => {
    it('JSON 字符串形态（FAB response() 的 json.dumps 分支）：解析后提取 message', () => {
        // 后端 response_error 返回 HTTP 500 + json.dumps(kwargs) 双编码字符串体
        const raw = JSON.stringify({ result: {}, status: 1, message: '同名同版本数据集已存在：ds / v1' });
        expect(parseErrorBody(raw)).toBe('同名同版本数据集已存在：ds / v1');
    });

    it('对象形态：直接提取 message', () => {
        expect(parseErrorBody({ message: 'Fatal error', status: 1 })).toBe('Fatal error');
    });

    it('纯 FAB 错误形态仅 message（无 status 字段）：仍提取 message，不退化到状态码', () => {
        // flask_appbuilder 原生 response_500/400 返回 {message: "..."} 无 status 字段
        expect(parseErrorBody({ message: 'Invalid rison argument' })).toBe('Invalid rison argument');
    });

    it('对象含 err_msg：提取 err_msg', () => {
        expect(parseErrorBody({ err_msg: '查询sql必须包含limit' })).toBe('查询sql必须包含limit');
    });

    it('非 JSON 字符串（如 HTML 错误页）：原文返回', () => {
        expect(parseErrorBody('<html>500</html>')).toBe('<html>500</html>');
    });

    it('空体：返回空字符串（由调用方回退到 HTTP 状态码）', () => {
        expect(parseErrorBody('')).toBe('');
        expect(parseErrorBody(undefined)).toBe('');
    });
});
