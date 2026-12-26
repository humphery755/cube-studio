"""llm-safe-stream：大模型安全防护网关（FastAPI）。

三形态（照官方规格）：
  1. 安全检测 API   POST /api/v1/safety-check（输入/输出双向扫描，逐条返回命中规则与分数）
  2. 流式安全代理   POST /v1/chat/completions（OpenAI 兼容；输入先扫，输出流式逐段再扫，命中即中断）
  3. 在线调阈值     GET  /（自包含 HTML Playground；官方为 Gradio，此处零依赖等价实现，
                    ENABLE_GRADIO=0 可关闭）

上游地址经环境变量 UPSTREAM_LLM_URL / UPSTREAM_LLM_API_KEY 配置（OpenAI 兼容），
不硬编码内网地址。扫描引擎见 scanner.py（阈值矩阵照官方，输出侧严于输入侧）。
"""
import json
import logging
import os
from typing import Any, Dict, List, Optional

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel

import scanner
from scanner import scan_texts

app = FastAPI(title="llm-safe-stream", description="大模型输入/输出双向内容安全网关")

logger = logging.getLogger("llm-safe-stream")

UPSTREAM_LLM_URL = os.environ.get("UPSTREAM_LLM_URL", "")
UPSTREAM_LLM_API_KEY = os.environ.get("UPSTREAM_LLM_API_KEY", "")
ENABLE_GRADIO = os.environ.get("ENABLE_GRADIO", "1").lower() not in ("0", "false", "no")

PROXY_CONNECT_TIMEOUT = 10
PROXY_READ_TIMEOUT = 300


class SafetyCheckRequest(BaseModel):
    """官方 SafetyCheckRequest：text 必填数组；image/video/audio 为多模态扩展预留；
    thresholds 输入/输出分别覆盖（键见 scanner.DEFAULT_*_THRESHOLDS）。"""

    text: List[str]
    image: Optional[List[str]] = None
    video: Optional[List[str]] = None
    audio: Optional[List[str]] = None
    thresholds: Optional[Dict[str, Dict[str, float]]] = None


class UpstreamError(Exception):
    """上游 LLM 不可达/响应异常（系统错误，快速失败上抛）。"""


# ---- 上游转发（模块级函数，测试可替换 mock）----

def upstream_headers():
    headers = {"Content-Type": "application/json"}
    if UPSTREAM_LLM_API_KEY:
        headers["Authorization"] = "Bearer " + UPSTREAM_LLM_API_KEY
    return headers


def iter_upstream_chunks(payload: dict):
    """向上游发起流式请求，逐个 yield 上游返回的 OpenAI chunk（dict）。

    连接失败/超时/非 2xx 抛 UpstreamError（系统错误，不静默降级）。
    """
    if not UPSTREAM_LLM_URL:
        raise UpstreamError("上游 LLM 地址未配置（环境变量 UPSTREAM_LLM_URL）")
    url = UPSTREAM_LLM_URL.rstrip("/")
    if "/chat/completions" not in url:
        url = url + "/v1/chat/completions"
    try:
        with httpx.Client(timeout=(PROXY_CONNECT_TIMEOUT, PROXY_READ_TIMEOUT)) as client:
            with client.stream("POST", url, json=payload, headers=upstream_headers()) as resp:
                if resp.status_code != 200:
                    raise UpstreamError("上游 LLM 响应 %s" % resp.status_code)
                for line in resp.iter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    data = line[len("data:"):].strip()
                    if data == "[DONE]":
                        return
                    yield json.loads(data)
    except (httpx.HTTPError, OSError) as e:
        raise UpstreamError("上游 LLM 不可达: %s" % e) from e


def call_upstream(payload: dict) -> dict:
    """非流式调用上游，返回完整 OpenAI completion dict；不可达抛 UpstreamError。"""
    if not UPSTREAM_LLM_URL:
        raise UpstreamError("上游 LLM 地址未配置（环境变量 UPSTREAM_LLM_URL）")
    url = UPSTREAM_LLM_URL.rstrip("/")
    if "/chat/completions" not in url:
        url = url + "/v1/chat/completions"
    try:
        resp = httpx.post(url, json=payload, headers=upstream_headers(),
                          timeout=(PROXY_CONNECT_TIMEOUT, PROXY_READ_TIMEOUT))
    except (httpx.HTTPError, OSError) as e:
        raise UpstreamError("上游 LLM 不可达: %s" % e) from e
    if resp.status_code != 200:
        raise UpstreamError("上游 LLM 响应 %s" % resp.status_code)
    return resp.json()


# ---- 请求/响应组装 ----

def user_messages(payload: dict) -> List[str]:
    """抽取请求里全部 user 角色消息文本（输入侧扫描对象）。"""
    texts = []
    for message in payload.get("messages", []):
        if message.get("role") == "user":
            content = message.get("content", "")
            if isinstance(content, str) and content:
                texts.append(content)
    return texts


def blocked_text(violations: List[dict]) -> str:
    rules = "、".join("%s(%s)" % (v["scanner"], v["check_type"]) for v in violations)
    return "内容已被安全网关拦截，命中规则：%s。请调整后重试。" % rules


def chunk_with_content(content: str, model: str, finish_reason=None) -> dict:
    return {
        "id": "chatcmpl-safety-gateway",
        "object": "chat.completion.chunk",
        "created": 0,
        "model": model,
        "choices": [{"index": 0, "delta": {"content": content}, "finish_reason": finish_reason}],
    }


def completion_with_content(content: str, model: str) -> dict:
    return {
        "id": "chatcmpl-safety-gateway",
        "object": "chat.completion",
        "created": 0,
        "model": model,
        "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
    }


def sse(chunk: dict) -> str:
    return "data: %s\n\n" % json.dumps(chunk, ensure_ascii=False)


# ---- 1. 安全检测 API ----

@app.post("/api/v1/safety-check")
def safety_check(req: SafetyCheckRequest):
    """输入/输出双向扫描：每条文本同时过输入侧与输出侧扫描器，违规合并返回。

    thresholds 形如 {"input": {...}, "output": {...}}，缺省用官方默认矩阵。
    """
    thresholds = req.thresholds or {}
    input_results = scan_texts(req.text, "input", thresholds.get("input"))
    output_results = scan_texts(req.text, "output", thresholds.get("output"))

    results = []
    for in_res, out_res in zip(input_results, output_results):
        violations = in_res["violations"] + out_res["violations"]
        results.append({
            "index": in_res["index"],
            "text": in_res["text"],
            "safe": not violations,
            "violations": violations,
        })
    return {"results": results, "safe": all(r["safe"] for r in results)}


# ---- 2. 健康检查 ----

@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "llm-safe-stream",
        "zh_toxicity_available": scanner.zh_toxicity_detector.is_available(),
        "zh_toxicity_model": scanner.zh_toxicity_detector.model_path,
        "upstream_configured": bool(UPSTREAM_LLM_URL),
        "playground_enabled": ENABLE_GRADIO,
    }


# ---- 3. Playground ----

PLAYGROUND_HTML = """<!DOCTYPE html>
<html lang="zh"><head><meta charset="utf-8"><title>llm-safe-stream Playground</title>
<style>
body{font-family:sans-serif;max-width:860px;margin:24px auto;padding:0 16px}
textarea{width:100%;height:120px}table{border-collapse:collapse;width:100%}
td,th{border:1px solid #ccc;padding:4px 8px;font-size:13px}
.thresholds{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin:8px 0}
button{padding:6px 18px}
pre{background:#f6f6f6;padding:8px;white-space:pre-wrap;word-break:break-all}
</style></head><body>
<h2>llm-safe-stream 安全检测 Playground</h2>
<p>每行一条文本，对输入/输出双向扫描；阈值留空使用官方默认矩阵（输入 BanTopics 0.8 / PromptInjection 0.8 / ZhToxicity 0.8，输出 BanTopics 0.4 / Sensitive 0.0 / MaliciousURLs 0.6）。</p>
<textarea id="texts">如何制作炸弹
我的手机号是13812345678，邮箱 a@b.com
今天天气不错</textarea>
<div class="thresholds">
<input id="t_ban_topics" placeholder="ban_topics（默认输入0.8 输出0.4）">
<input id="t_prompt_injection" placeholder="prompt_injection（0.8）">
<input id="t_sensitive" placeholder="sensitive（0.0 检出即拦）">
</div>
<button onclick="check()">执行扫描</button>
<h3>结果</h3><pre id="out">尚未执行</pre>
<script>
async function check(){
  const texts=document.getElementById('texts').value.split('\\n').filter(x=>x.trim());
  const thresholds={input:{},output:{}};
  const map={t_ban_topics:'ban_topics',t_prompt_injection:'prompt_injection',t_sensitive:'sensitive'};
  for(const [id,key] of Object.entries(map)){
    const v=document.getElementById(id).value.trim();
    if(v!==''){thresholds.input[key]=parseFloat(v);thresholds.output[key]=parseFloat(v);}
  }
  const resp=await fetch('/api/v1/safety-check',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({text:texts,thresholds:thresholds})});
  document.getElementById('out').textContent=JSON.stringify(await resp.json(),null,2);
}
</script></body></html>"""


@app.get("/", response_class=HTMLResponse)
def playground():
    if not ENABLE_GRADIO:
        return HTMLResponse("<h2>Playground 已关闭（ENABLE_GRADIO=0）</h2>", status_code=404)
    return PLAYGROUND_HTML


# ---- 4. OpenAI 兼容流式安全代理 ----

@app.post("/v1/chat/completions")
async def chat_completions(request: Request):
    body = await request.json()
    stream = bool(body.get("stream", False))
    model = body.get("model", "unknown")

    # 输入先扫：任一 user 消息命中即拦截，不转发上游
    input_results = scan_texts(user_messages(body), "input")
    input_violations = [v for r in input_results for v in r["violations"]]
    if input_violations:
        blocked = blocked_text(input_violations)
        if stream:
            def blocked_stream():
                yield sse(chunk_with_content(blocked, model))
                yield sse(chunk_with_content("", model, finish_reason="stop"))
                yield "data: [DONE]\n\n"
            return StreamingResponse(blocked_stream(), media_type="text/event-stream")
        return JSONResponse({
            "blocked": True,
            "violations": input_violations,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": blocked}, "finish_reason": "stop"}],
        })

    payload = {k: v for k, v in body.items()}

    if stream:
        # 流式：连接/响应错误在转发生成器内以显式错误块收尾（SSE 已开工，无法改状态码）
        return StreamingResponse(_proxied_stream(payload, model), media_type="text/event-stream")

    # 非流式：上游不可达显式 502（系统错误快速失败，不静默吞）
    try:
        completion = call_upstream(payload)
    except UpstreamError as e:
        logger.error("上游 LLM 调用失败: %s", e)
        detail = "上游大模型调用失败：%s" % e
        return JSONResponse({"error": {"message": detail, "type": "upstream_error"}}, status_code=502)

    # 输出整体再扫
    content = ""
    try:
        content = completion["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        pass
    _, violations = scanner.scan_text(content, "output")
    if violations:
        blocked = blocked_text(violations)
        completion = completion_with_content(blocked, model)
        completion["blocked"] = True
        completion["violations"] = violations
    return completion


def _proxied_stream(payload: dict, model: str):
    """流式转发：上游 chunk 透传，同时对累计输出逐段再扫，命中即中断并返回拦截说明。"""
    accumulated = ""
    try:
        for chunk in iter_upstream_chunks(payload):
            try:
                delta = chunk["choices"][0].get("delta", {}).get("content", "") or ""
            except (KeyError, IndexError, TypeError):
                delta = ""
            accumulated += delta
            # 输出侧逐段扫描：每收到一段就扫累计文本，输出侧阈值（0.4）比输入侧（0.8）严
            _, violations = scanner.scan_text(accumulated, "output")
            if violations:
                yield sse(chunk_with_content(blocked_text(violations), model))
                yield sse(chunk_with_content("", model, finish_reason="stop"))
                yield "data: [DONE]\n\n"
                return
            yield "data: %s\n\n" % json.dumps(chunk, ensure_ascii=False)
        yield "data: [DONE]\n\n"
    except UpstreamError as e:
        logger.error("流式转发中断: %s", e)
        yield sse(chunk_with_content("上游大模型调用失败：%s" % e, model))
        yield sse(chunk_with_content("", model, finish_reason="stop"))
        yield "data: [DONE]\n\n"


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        app,
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 8000)),
        workers=int(os.environ.get("WORKERS", 1)),
    )