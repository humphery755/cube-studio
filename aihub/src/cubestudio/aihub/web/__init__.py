"""AIHub 应用 Web 运行时：FastAPI（同步推理 + 异步接口 + 自动化标注 + 结果文件）+ Gradio 界面。

异步任务由 Celery + Redis 执行（celery_app.py，需配置 REDIS_URL 才启用）。
"""
