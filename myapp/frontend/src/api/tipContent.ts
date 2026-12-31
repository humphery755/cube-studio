// 错误提示 HTML 净化：HandleTips 用 dangerouslySetInnerHTML 渲染提示，
// 后端 flash 可能带内联标签（如 <a href> 链接），HTTP 错误体可能是网关/调试器整页 HTML。
// 整页 HTML 提取可读文本；内联片段按白名单保留标签与属性，其余标签剥离、文本转义。
const FULL_DOCUMENT_RE = /<\s*(!doctype|html|head|body)\b/i;
const DROP_WITH_CONTENT = new Set(['script', 'style', 'iframe', 'object', 'embed', 'template', 'noscript']);
const ALLOWED_TAGS = new Set(['a', 'br', 'b', 'strong', 'i', 'em', 'span', 'code']);
const BLOCK_TAGS = new Set([
    'div', 'p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'li', 'ul', 'ol', 'table', 'thead', 'tbody', 'tr', 'td', 'th',
    'section', 'article', 'header', 'footer', 'main', 'pre', 'blockquote', 'dl', 'dt', 'dd', 'form', 'fieldset', 'br', 'hr',
]);
const MAX_TEXT_LENGTH = 300;

interface TextBudget {
    remaining: number;
}

const collapse = (text: string) => text.replace(/\s+/g, ' ').trim();

const truncate = (text: string) =>
    text.length > MAX_TEXT_LENGTH ? text.slice(0, MAX_TEXT_LENGTH) + '…' : text;

const collectText = (node: Node, out: string[]): void => {
    if (node.nodeType === Node.TEXT_NODE) {
        out.push(node.textContent || '');
        return;
    }
    if (node.nodeType !== Node.ELEMENT_NODE) {
        return;
    }
    const el = node as HTMLElement;
    const tag = el.tagName.toLowerCase();
    if (DROP_WITH_CONTENT.has(tag)) {
        return;
    }
    const isBlock = BLOCK_TAGS.has(tag);
    if (isBlock) {
        out.push(' ');
    }
    el.childNodes.forEach(child => collectText(child, out));
    if (isBlock) {
        out.push(' ');
    }
};

const extractDocumentText = (doc: Document): string => {
    const title = collapse(doc.title || '').replace(/\s*\/\/\s*Werkzeug Debugger$/i, '');
    if (title) {
        return truncate(title);
    }
    const out: string[] = [];
    if (doc.body) {
        collectText(doc.body, out);
    }
    return truncate(collapse(out.join('')));
};

// 只放行 http(s)/站内绝对/锚点链接，javascript: 等协议丢弃
const safeHref = (href: string | null): string => {
    const value = (href || '').trim();
    return /^(https?:\/\/|\/|#)/i.test(value) ? value : '';
};

const cleanNode = (node: Node, target: HTMLElement, budget: TextBudget): void => {
    if (node.nodeType === Node.TEXT_NODE) {
        const text = node.textContent || '';
        if (budget.remaining <= 0 || !text) {
            return;
        }
        if (text.length > budget.remaining) {
            target.appendChild(document.createTextNode(text.slice(0, budget.remaining) + '…'));
            budget.remaining = 0;
            return;
        }
        target.appendChild(document.createTextNode(text));
        budget.remaining -= text.length;
        return;
    }
    if (node.nodeType !== Node.ELEMENT_NODE) {
        return;
    }
    const el = node as HTMLElement;
    const tag = el.tagName.toLowerCase();
    if (DROP_WITH_CONTENT.has(tag)) {
        return;
    }
    if (ALLOWED_TAGS.has(tag)) {
        const clone = document.createElement(tag);
        if (tag === 'a') {
            const href = safeHref(el.getAttribute('href'));
            if (href) {
                clone.setAttribute('href', href);
            }
        }
        el.childNodes.forEach(child => cleanNode(child, clone, budget));
        target.appendChild(clone);
        return;
    }
    // 非白名单标签只保留其中的文本与白名单内联标签
    el.childNodes.forEach(child => cleanNode(child, target, budget));
};

export const sanitizeTipHtml = (content: string): string => {
    if (!content) {
        return '';
    }
    const doc = new DOMParser().parseFromString(content, 'text/html');
    if (FULL_DOCUMENT_RE.test(content)) {
        return extractDocumentText(doc);
    }
    const container = document.createElement('div');
    const budget: TextBudget = { remaining: MAX_TEXT_LENGTH };
    if (doc.body) {
        doc.body.childNodes.forEach(child => cleanNode(child, container, budget));
    }
    return container.innerHTML;
};

// HTTP 错误提示内容：响应体净化后没有可读文本（如仅含布局/图片的 404 页）时回退 HTTP 状态码
export const errorTipContent = (raw: string, status: number): string => {
    const html = sanitizeTipHtml(raw || '');
    return html.trim() ? html : `${status}`;
};
