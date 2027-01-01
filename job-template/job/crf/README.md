# crf 条件随机场序列标注算子

基于 [sklearn-crfsuite](https://github.com/TeamHG-Memex/sklearn-crfsuite)（MIT，底层 python-crfsuite）的序列标注算子，做薄封装，不手写 CRF 训练器。

- 镜像：`ccr.ccs.tencentyun.com/cube-studio/crf:20270101`（在 `job-template/` 目录执行 `bash job/crf/build.sh`，可用 `HUBHOST` 覆盖仓库前缀）
- 入口：`python3 launcher.py`（种子模板键 `crf`，补丁见 `docs/superpowers/plans/patches/2027-01-01-f2b.json`）
- 依赖：`scikit-learn==1.5.2`、`sklearn-crfsuite==0.5.0`、`pandas==2.2.3`

## 模式

| 模式 | 必填参数 | 产物 |
| --- | --- | --- |
| train | `--train_data --label --model_path` | 模型 bundle（joblib）+ 可选 `--metrics_path` |
| predict | `--model_path --test_data --output` | 带 `prediction` 列的 CSV |
| evaluate | `--model_path --test_data --metrics_path` | 词级分类指标 JSON |

## 数据格式

CSV，包含：

- `--group_col`（默认 `sequence_id`）：序列分组列，同组行按出现顺序构成一条序列
- `--features`：观测特征列（逗号分隔；留空为除分组列与标签列外全部列），每行转成状态特征字典
- `--label`：标签列（train/evaluate 需要，predict 可无）

## 参数

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `--algorithm` | `crf` | 算法名（注册表） |
| `--mode` | `train` | train / predict / evaluate |
| `--train_data` / `--test_data` | 空 | 训练 / 预测评估数据 CSV |
| `--label` | 空 | 标签列名 |
| `--features` | 空 | 观测特征列，逗号分隔 |
| `--group_col` | `sequence_id` | 序列分组列名 |
| `--model_path` / `--output` / `--metrics_path` | 空 | 模型 / 预测结果 / 指标输出路径 |
| `--trainer` | `lbfgs` | CRF 训练算法：lbfgs/l2sgd/ap/pa |
| `--c1` / `--c2` | `0.1` | L1 / L2 正则系数 |
| `--max_iterations` | `100` | 最大迭代次数 |
| `--all_possible_transitions` | `false` | 是否纳入所有可能状态转移 |

## 示例

```bash
python3 launcher.py --algorithm crf --mode train \
  --train_data /mnt/{{creator}}/pipeline/example/crf/train.csv --label tag \
  --group_col sequence_id --model_path /mnt/{{creator}}/pipeline/output/crf.joblib \
  --metrics_path /mnt/{{creator}}/pipeline/output/crf_metrics.json

python3 launcher.py --algorithm crf --mode predict \
  --model_path /mnt/{{creator}}/pipeline/output/crf.joblib \
  --test_data /mnt/{{creator}}/pipeline/example/crf/test.csv \
  --output /mnt/{{creator}}/pipeline/output/crf_pred.csv
```

## 测试

```bash
cd job-template && PYTHONPATH=job/crf ../.venv/bin/python -m unittest discover -s job/crf/tests
```
