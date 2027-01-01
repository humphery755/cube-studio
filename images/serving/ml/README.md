# ml-server（sklearn / xgboost / PMML）

CubeStudio 轻量推理服务镜像配方，统一封装 sklearn / xgboost / R(pmml) 模型，对外保留
TFServing 风格（斜杠路径）的标准化 HTTP 接口。

## 开源选型

| 候选 OSS（许可证） | 能力 | 结论 |
| --- | --- | --- |
| **Seldon MLServer（Apache-2.0）** | 多模型 v2 推理服务，内置 sklearn / xgboost 运行时类 | **选定**：sklearn/xgboost 加载与推理委托其运行时 |
| MLflow（Apache-2.0） | `mlflow models serve` / pyfunc | 未选：面向 MLflow 模型目录格式，裸 `.pkl`/`.model` 仍需自适配 |
| KServe sklearnserver（Apache-2.0） | 单模型 sklearn 服务 | 未选：无 xgboost 统一运行时、非 Python 进程内薄封装 |
| BentoML（Apache-2.0） | 模型打包/服务框架 | 未选：需重新打包为 Bento，无法直接接平台多模型 config.json |
| **pypmml（Apache-2.0，封装 JPMML-Evaluator）** | PMML 模型评估 | **选定**：承载 R/pmml 模型格式 |

本目录 `server.py` 仅做配置解析、HTTP 路由与请求/响应格式适配，不自研推理框架。

## 镜像与构建

```bash
bash images/serving/ml/build.sh                    # 构建并推送
HUBHOST=my.registry/cube-studio PUSH=0 bash images/serving/ml/build.sh
```

- 镜像：`ccr.ccs.tencentyun.com/cube-studio/ml-server:20270101`
- 端口：`80`
- 启动：`python server.py --config_path /config/config.json`

## config.json

支持官方多模型数组形态（`framework`：`sklearn` / `xgb` / `r`），也支持单模型对象形态
（`model_name` / `model_path` / `model_type` / `port`）：

```json
[
  {
    "name": "my_model",
    "model_path": "https://example.com/model.pkl",
    "framework": "sklearn",
    "version": "20270101",
    "enable": true,
    "input": [
      {"name": "key1", "type": "int"},
      {"name": "key2", "type": "enum", "choices": [0, 1]},
      {"name": "key3", "type": "float"}
    ],
    "output": [{"name": "y", "type": "enum", "choices": [0, 1]}]
  }
]
```

- `model_path` 支持本地路径与 http/https 在线地址（自动下载到 `/tmp/ml-server-models`，可用
  `ML_SERVER_CACHE_DIR` 覆盖）。
- 模型格式：`sklearn` 为 `.pkl`/`.joblib`，`xgb`/`xgboost` 为 `.model`，`r`/`pmml` 为 `.pmml`。
- `enable` 默认 `true`；置 `false` 不加载该模型。
- `--port` / 配置 `port` / 环境变量 `PORT`，缺省 `80`；环境变量 `CONFIG_PATH` 可指定配置路径。

## 接口

- `GET /v1/models/<name>[/versions/<ver>]`：模型状态
- `GET /v1/models/<name>[/versions/<ver>]/metadata`：模型输入输出元数据
- `POST /v1/models/<name>[/versions/<ver>]/predict`：预测

预测响应：

```json
{
  "status": 0,
  "message": "success",
  "result": {"y": [0], "score": [[0.8, 0.2]]}
}
```

模型不存在返回 `{"status": -1, "result": {}, "message": "model not exist"}`。
