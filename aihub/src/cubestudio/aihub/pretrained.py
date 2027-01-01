"""预训练模型权重：对接 ModelScope / HuggingFace Hub 的成熟目录与下载能力，不自建模型仓库。

- 下载：`modelscope.hub.snapshot_download.snapshot_download(model_id, ...)` 或
  `huggingface_hub.snapshot_download(repo_id, ...)`（均为官方 snapshot 下载接口）。
- 目录查询：HuggingFace Hub 通过 `huggingface_hub.HfApi().list_models(search=...)`。
环境受限说明：需外网（或内网镜像）可达且安装 modelscope / huggingface_hub；缺库或缺网显式报错。
"""
import os


def download_snapshot(model_id, source='modelscope', revision=None, cache_dir=None, local_dir=None):
    """下载模型仓库快照到本地目录，返回本地目录路径。"""
    if not model_id:
        raise ValueError('缺少预训练模型 id（如 modelscope 的 qwen/Qwen2-7B 或 HF 的 runwayml/stable-diffusion）')
    if source == 'modelscope':
        try:
            from modelscope.hub.snapshot_download import snapshot_download
        except ImportError as e:
            raise RuntimeError('未安装 modelscope，无法从 ModelScope 下载模型（pip install modelscope）') from e
        return snapshot_download(model_id, revision=revision, cache_dir=cache_dir, local_dir=local_dir)
    if source in ('huggingface', 'hf'):
        try:
            from huggingface_hub import snapshot_download
        except ImportError as e:
            raise RuntimeError('未安装 huggingface_hub，无法从 HuggingFace 下载模型（pip install huggingface_hub）') from e
        return snapshot_download(repo_id=model_id, revision=revision, cache_dir=cache_dir, local_dir=local_dir)
    raise ValueError('不支持的模型来源: %s（支持 modelscope / huggingface）' % source)


def list_models(search='', limit=20, source='huggingface'):
    """查询预训练模型目录（薄封装 HfApi.list_models），返回 [{id, pipeline_tag, downloads}]。"""
    if source not in ('huggingface', 'hf'):
        raise ValueError('目录查询仅接入 HuggingFace Hub（source=%s 不支持；ModelScope 请直接在 modelscope.cn 检索）'
                         % source)
    try:
        from huggingface_hub import HfApi
    except ImportError as e:
        raise RuntimeError('未安装 huggingface_hub，无法查询模型目录（pip install huggingface_hub）') from e
    models = HfApi().list_models(search=search or None, limit=limit)
    return [
        {'id': getattr(item, 'id', ''),
         'pipeline_tag': getattr(item, 'pipeline_tag', '') or '',
         'downloads': getattr(item, 'downloads', None)}
        for item in models
    ]
