# -*- coding: utf-8 -*-
"""paddleocr-vl：PDF/图片/DOCX/HTML → Markdown（PaddleOCR-VL 文档/图片转 Markdown）。

官方 05-任务模板/07-多媒体CV语音.md paddleocr-vl 节：
- 图片（png/jpg/jpeg）：PaddleOCRVL.predict，防 OOM 自动缩放重试；
- PDF：直接 predict，多页拼接为一份 Markdown；
- DOCX：先 LibreOffice 转 PDF 再走 PDF 流程；HTML：先 WeasyPrint 转 PDF 再走 PDF 流程；
- 输出到 {output_path}/paddleocr-vl-result/ 下，单文件 {原文件名}.md，
  多输入/目录保持相对结构到 {输入目录名}/ 下。

paddleocr 依赖惰性导入（仅供生产），测试注入桩 predictor，不依赖真实模型。
"""
import argparse
import os
import re
import shutil
import subprocess
import sys

APP_NAME = 'paddleocr-vl-result'
IMAGE_EXTS = ('.png', '.jpg', '.jpeg')
SUPPORTED_EXTS = IMAGE_EXTS + ('.pdf', '.docx', '.html', '.htm')
MAX_OOM_RETRY = 10
OOM_SCALE = 0.9


def _is_oom(exc):
    """按异常类型/消息识别显存溢出（不掩盖其它系统错误）。"""
    msg = str(exc).lower()
    return any(token in msg for token in ('out of memory', 'oom', 'cuda error',
                                          'cuda out of memory', 'vram'))


def _item_markdown_text(item):
    """从单个 predict 结果取 Markdown 文本。

    兼容 PaddleOCR 3.x（paddlex Result：dict 子类，且 `.markdown` 属性返回
    {'markdown_texts': str, ...}）、纯 str 及旧 dict 键。
    """
    md = getattr(item, 'markdown', None)
    if isinstance(md, dict):
        text = md.get('markdown_texts')
        if isinstance(text, str):
            return text
    if isinstance(item, str):
        return item
    if isinstance(item, dict):
        for key in ('markdown_texts', 'markdown', 'page', 'result', 'text'):
            if isinstance(item.get(key), str):
                return item[key]
    return str(item)


def _to_markdown(result):
    """把 predictor 返回结果规整为 Markdown 文本列表（每元素一页）。"""
    if isinstance(result, str):
        return [result]
    if not isinstance(result, list):
        result = [result]
    pages = []
    for item in result:
        text = _item_markdown_text(item)
        if text and text.strip():
            pages.append(text)
    return pages


def _stitch_pages(pages, source_name):
    """多页拼接为一份 Markdown（分页分隔符）。"""
    sections = []
    for idx, page in enumerate(pages, 1):
        body = page.strip()
        if not body:
            continue
        if len(pages) > 1:
            sections.append('<!-- page %d of %s -->\n%s' % (idx, source_name, body))
        else:
            sections.append(body)
    return '\n\n'.join(sections) + '\n'


def collect_inputs(input_spec):
    """展开输入：单文件/多文件（英文逗号分隔，中文逗号自动替换）/目录递归。

    返回 [(相对路径, 绝对路径)]。忽略隐藏文件与名为 paddleocr-vl-result 的目录。
    """
    spec = input_spec.replace('，', ',')
    candidates = [c.strip() for c in spec.split(',') if c.strip()]
    if not candidates:
        raise ValueError('--input_file_or_path 为空')
    results = []
    for cand in candidates:
        if os.path.isdir(cand):
            for root, dirs, files in os.walk(cand):
                dirs[:] = [d for d in dirs if not d.startswith('.')
                           and d != APP_NAME]
                for name in sorted(files):
                    if name.startswith('.') or not name.lower().endswith(SUPPORTED_EXTS):
                        continue
                    full = os.path.join(root, name)
                    rel = os.path.relpath(full, cand)
                    results.append((rel, full))
        elif os.path.isfile(cand):
            results.append((os.path.basename(cand), cand))
        else:
            raise ValueError('输入路径不存在: %s' % cand)
    if not results:
        raise ValueError('输入 %s 未展开出任何支持文件（%s）'
                         % (input_spec, ','.join(SUPPORTED_EXTS)))
    return results


def preprocess_image(path, max_height, max_width, out_dir):
    """按上限缩放（0=不限制）；超限按比例缩小，未超限原样返回。返回处理后的图片路径。"""
    from PIL import Image
    img = Image.open(path)
    if max_height or max_width:
        w, h = img.size
        scale = 1.0
        if max_height and h > max_height:
            scale = min(scale, max_height / h)
        if max_width and w > max_width:
            scale = min(scale, max_width / w)
        if scale < 1.0:
            img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))))
    os.makedirs(out_dir, exist_ok=True)
    tmp_path = os.path.join(out_dir, 'preproc_%s.png' % os.path.splitext(os.path.basename(path))[0])
    img.save(tmp_path)
    return tmp_path


def _clear_memory():
    """清显存不重建模型（防 OOM 重试前置）；无对应后端时静默跳过。"""
    for mod_name in ('torch', 'paddle'):
        try:
            mod = sys.modules.get(mod_name)
            if mod is None:
                continue
            if hasattr(mod, 'cuda') and hasattr(mod.cuda, 'empty_cache'):
                mod.cuda.empty_cache()
        except Exception:
            # 清显存失败不阻断重试主流程；显存仍未释放则下一次迭代自然再失败
            continue


def _predict_image_with_auto_resize(predictor, image_path, max_height, max_width, work_dir):
    """图片推理 + 防 OOM：预缩放→如果仍 OOM 只清显存不重建模型、按 90% 缩小重试（最多 10 次）。"""
    from PIL import Image
    attempt = 0
    cur_max_h, cur_max_w = max_height, max_width
    result = None
    while attempt <= MAX_OOM_RETRY:
        preprocessed = preprocess_image(image_path, cur_max_h, cur_max_w, work_dir)
        try:
            result = predictor.predict(preprocessed)
            return _to_markdown(result)
        except Exception as exc:
            if not _is_oom(exc):
                raise
            attempt += 1
            if attempt > MAX_OOM_RETRY:
                raise RuntimeError('图片 %s 在 %d 次缩小重试后仍显存溢出: %s'
                                   % (image_path, MAX_OOM_RETRY, exc))
            _clear_memory()
            w, h = Image.open(image_path).size
            cur_max_h = int(h * (OOM_SCALE ** attempt)) if cur_max_h == 0 else int(
                cur_max_h * OOM_SCALE)
            cur_max_w = int(w * OOM_SCALE) if cur_max_w == 0 else int(cur_max_w * OOM_SCALE)
            print('显存溢出，按 %.0f%% 缩小重试 (%d/%d)……'
                  % (OOM_SCALE * 100, attempt, MAX_OOM_RETRY), file=sys.stderr)
    return result


def check_convert_tool(tool, kind):
    found = shutil.which(tool)
    if not found:
        raise RuntimeError('%s 转 PDF 依赖 %s，镜像内未安装 %s' % (kind, tool, tool))
    return found


def docx_to_pdf(path):
    """LibreOffice 转 PDF。"""
    soffice = check_convert_tool('soffice', 'DOCX')
    out_dir = os.path.dirname(path)
    subprocess.run([soffice, '--headless', '--convert-to', 'pdf', '--outdir', out_dir, path],
                   check=True, capture_output=True)
    pdf = os.path.splitext(path)[0] + '.pdf'
    if not os.path.exists(pdf):
        raise RuntimeError('LibreOffice 未产出 PDF: %s' % pdf)
    return pdf


def html_to_pdf(path):
    """WeasyPrint 转 PDF。"""
    try:
        from weasyprint import HTML
    except ImportError as e:
        raise RuntimeError('HTML 转 PDF 依赖 weasyprint，镜像内未安装: %s' % e)
    out_dir = os.path.dirname(path)
    pdf = os.path.splitext(path)[0] + '.pdf'
    HTML(filename=path).write_pdf(pdf)
    if not os.path.exists(pdf):
        raise RuntimeError('WeasyPrint 未产出 PDF: %s' % pdf)
    return pdf


def predict_pdf(predictor, pdf_path):
    """PDF 推理：多页拼接为一份 Markdown。"""
    result = predictor.predict(pdf_path)
    return _stitch_pages(_to_markdown(result), os.path.basename(pdf_path))


def convert_file(predictor, full_path, source_name, max_height, max_width, work_dir):
    """按扩展名分发处理，返回该文件 Markdown 文本。"""
    ext = os.path.splitext(full_path)[1].lower()
    if ext in IMAGE_EXTS:
        pages = _predict_image_with_auto_resize(predictor, full_path, max_height, max_width, work_dir)
        return _stitch_pages(pages, source_name)
    if ext == '.pdf':
        return predict_pdf(predictor, full_path)
    if ext in ('.docx',):
        pdf_path = docx_to_pdf(full_path)
        return predict_pdf(predictor, pdf_path)
    if ext in ('.html', '.htm'):
        pdf_path = html_to_pdf(full_path)
        return predict_pdf(predictor, pdf_path)
    raise ValueError('不支持的文件类型: %s' % ext)


def build_predictor():
    """生产环境懒加载 PaddleOCR-VL；不可用时显式报错。"""
    try:
        from paddleocr import PaddleOCRVL
    except ImportError as e:
        raise RuntimeError('未安装 paddleocr（生产镜像必需，要求 paddleocr[doc-parser]>=3.8.0）: %s' % e)
    try:
        return PaddleOCRVL()
    except Exception as e:
        raise RuntimeError('PaddleOCR-VL 初始化失败: %s' % e)


def main(argv=None):
    parser = argparse.ArgumentParser(description='paddleocr-vl 文档/图片转 Markdown')
    parser.add_argument('--input_file_or_path', default='./paddleocr',
                        help='待识别文件/目录，多个用英文逗号分隔（中文逗号自动替换）')
    parser.add_argument('--output_path', default='./paddleocr',
                        help='结果保存目录（实际在其下 paddleocr-vl-result/）')
    parser.add_argument('--max_image_height', type=int, default=0,
                        help='图片最大高度(px)，0=不限制')
    parser.add_argument('--max_image_width', type=int, default=0,
                        help='图片最大宽度(px)，0=不限制')
    args = parser.parse_args(argv)

    if args.max_image_height < 0 or args.max_image_width < 0:
        raise ValueError('--max_image_height/--max_image_width 需 >= 0')
    out_root = os.path.join(args.output_path, APP_NAME)
    os.makedirs(out_root, exist_ok=True)
    work_dir = os.path.join(args.output_path, '.paddleocr_work')
    os.makedirs(work_dir, exist_ok=True)

    inputs = collect_inputs(args.input_file_or_path)
    predictor = build_predictor()
    written = []
    for rel, full in inputs:
        source_name = os.path.basename(full)
        # 多输入/目录时保持相对目录结构；单文件直接落根目录
        out_dir = os.path.join(out_root, os.path.dirname(rel) if rel != source_name else '')
        os.makedirs(out_dir, exist_ok=True)
        try:
            markdown = convert_file(predictor, full, source_name,
                                    args.max_image_height, args.max_image_width, work_dir)
        except Exception:
            print('处理失败 %s: ' % full, file=sys.stderr)
            raise
        target = os.path.join(out_dir, os.path.splitext(source_name)[0] + '.md')
        with open(target, 'w', encoding='utf-8') as f:
            f.write(markdown)
        written.append(target)
    print('转换完成: %d 文件 → %s' % (len(written), out_root))
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception as e:
        import traceback
        traceback.print_exc()
        print('算子执行失败: %s' % e, file=sys.stderr)
        sys.exit(1)