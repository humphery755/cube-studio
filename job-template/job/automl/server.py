"""automl 推理服务（FastAPI）：加载 FLAML 训练产物 automl.pkl，对外提供 /predict。

平台由 deploy-service 将其部署为 InferenceService（容器端口 80）。
"""
import argparse
import json
import os
import pickle

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


def load_model(model_dir):
    """加载 <model_dir>/automl.pkl（FLAML AutoML 实例，pickle 保存）。"""
    model_file = os.path.join(model_dir, 'automl.pkl')
    if not os.path.isfile(model_file):
        raise FileNotFoundError('自动学习模型文件不存在: %s' % model_file)
    with open(model_file, 'rb') as f:
        return pickle.load(f)


def create_app(model_dir):
    import pandas as pd

    automl = load_model(model_dir)
    app = FastAPI(title='automl-serving')

    @app.get('/health')
    def health():
        return {'status': 0, 'service': 'automl-serving'}

    @app.post('/predict')
    async def predict(request: Request):
        try:
            body = await request.json()
        except Exception:
            return JSONResponse(status_code=400, content={'status': 1, 'message': '请求体不是合法 JSON'})
        if not isinstance(body, dict):
            return JSONResponse(status_code=400, content={'status': 1, 'message': '请求体必须是 JSON 对象'})
        rows = body.get('rows')
        if rows is None and isinstance(body.get('data'), list):
            rows = body.get('data')
        if not isinstance(rows, list) or not rows:
            return JSONResponse(status_code=400, content={'status': 1, 'message': '缺少非空 rows 数组'})
        try:
            predictions = automl.predict(pd.DataFrame(rows))
            predictions = predictions.tolist() if hasattr(predictions, 'tolist') else list(predictions)
        except Exception as e:
            return JSONResponse(status_code=500, content={'status': 1, 'message': '预测失败: %s' % e})
        return {'status': 0, 'result': [{'prediction': predictions}], 'message': 'success'}

    app.state.model_dir = model_dir
    return app


def main(argv=None):
    parser = argparse.ArgumentParser('automl-serving')
    parser.add_argument('--model_path', required=True, help='模型目录（含 automl.pkl）')
    parser.add_argument('--host', default='0.0.0.0')
    parser.add_argument('--port', type=int, default=80)
    args = parser.parse_args(argv)
    app = create_app(args.model_path)
    import uvicorn
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == '__main__':
    main()
