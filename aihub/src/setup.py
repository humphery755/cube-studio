from setuptools import find_packages, setup

setup(
    name='cubestudio',
    version='2027.01.01',
    description='CubeStudio 平台 SDK（薄客户端）与 AIHub 应用运行时（FastAPI + Gradio + Celery）',
    packages=find_packages(include=['cubestudio', 'cubestudio.*']),
    python_requires='>=3.8',
    install_requires=[
        'requests>=2.25',
        'cryptography>=36.0',
        'fastapi>=0.100',
        'uvicorn>=0.23',
        'celery>=5.2',
        'redis>=4.5',
        'numpy>=1.17',
    ],
    extras_require={
        'web': ['gradio>=4.0'],
        'hub': ['huggingface_hub', 'modelscope'],
    },
)
