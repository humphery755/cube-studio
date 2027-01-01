"""cubestudio SDK：CubeStudio 平台 REST 的薄客户端与 AIHub 应用运行时。

- cubestudio.request：通用资源模型与 REST 客户端（requests）
- cubestudio.dataset：数据集压缩/加解密/上传下载（cryptography Fernet）
- cubestudio.train：训练任务/流水线/Notebook/推理服务对象
- cubestudio.aihub：AIHub 应用基类（Model/Field/Validator）与 Web 运行时（FastAPI + Gradio + Celery）
"""
__version__ = '2027.01.01'

from cubestudio.request.model import Model
from cubestudio.request.model_client import Client, Model_Client, ApiError, init

__all__ = ['Model', 'Client', 'Model_Client', 'ApiError', 'init', '__version__']
