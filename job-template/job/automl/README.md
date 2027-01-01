# automl 任务模板（自动学习）

自动学习（AutoML）算子，镜像 `ccr.ccs.tencentyun.com/cube-studio/automl:20270101`。
训练/调参/选模全部由成熟开源库 **FLAML**（MIT）完成，本算子只做命令行与产物桥接；
平台侧（`myapp/utils/automl.py` + `view_automl.py`）只负责场景模板、数据上传、
提交「训练 → 部署」流水线与结果展示。

## 模板 `automl-train`（入口 `python3 launcher.py`）

| 参数 | 说明 |
| --- | --- |
| `--name` | 自动学习任务名（必填） |
| `--scene` | 场景：`tabular_classification` / `tabular_regression`（必填） |
| `--train_data` | 训练数据 CSV/TSV 路径（容器内路径，通常 `/mnt/<用户>/automl/<名称>/data/xxx.csv`） |
| `--label_column` | 标签列名（必填） |
| `--model_dir` | 模型输出目录（必填；产出 `automl.pkl` 与 `metrics.json`） |
| `--metric` | 优化指标（留空用 FLAML 场景默认：classification=accuracy，regression=r2） |
| `--time_budget` | 搜索时间预算（秒，默认 60） |
| `--estimator_list` | 候选学习器（逗号分隔，如 `lgbm,xgboost,rf,extra_tree,lrl1`；留空用 FLAML 默认） |
| `--seed` | 随机种子（默认 42） |

产物：

- `<model_dir>/automl.pkl`：训练完的 `flaml.AutoML` 实例（pickle）；
- `<model_dir>/metrics.json`：`best_estimator` / `best_config` / `best_loss` / 特征与样本数等，平台结果接口读取展示。

## 推理服务 `server.py`

```bash
python server.py --model_path /mnt/<用户>/automl/<名称>/model --port 80
```

- `GET /health`：健康检查；
- `POST /predict`，body `{"rows": [{列: 值}, ...]}`（或 `{"data": [...]}`），返回
  `{"status": 0, "result": [{"prediction": [...]}]}`。
  平台 `deploy-service` 模板以 `--command "python server.py --model_path $model_path --port 80"` 部署为 InferenceService。

## 构建与单测

```bash
cd job-template && bash job/automl/build.sh
cd job-template && PYTHONPATH=job/automl ../.venv/bin/python -m unittest discover -s job/automl/tests
```

> 环境受限说明：真实训练用例依赖 `flaml[automl]`（未安装时单测内 skip 并说明）；镜像构建与 k8s 部署需镜像仓库与集群。
