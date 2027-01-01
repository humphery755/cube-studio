# mem 最大熵分类算子

基于 [scikit-learn](https://scikit-learn.org/)（BSD-3）的最大熵文本分类算子：CountVectorizer 词袋特征模板（1..N 阶 ngram）+ LogisticRegression（多项最大熵分类）。

- 镜像：`ccr.ccs.tencentyun.com/cube-studio/mem:20270101`（在 `job-template/` 目录执行 `bash job/mem/build.sh`）
- 入口：`python3 launcher.py`（种子模板键 `mem`，补丁见 `docs/superpowers/plans/patches/2027-01-01-f2b.json`）
- 依赖：`scikit-learn==1.5.2`、`pandas==2.2.3`

## 模式

| 模式 | 必填参数 | 产物 |
| --- | --- | --- |
| train | `--train_data --label --model_path` | 模型 bundle（joblib）+ 可选指标 |
| predict | `--model_path --test_data --output` | 带 `prediction`（原始标签）列的 CSV |
| evaluate | `--model_path --test_data --metrics_path` | 准确率/宏平均 P/R/F1/混淆矩阵 JSON |

## 数据格式

CSV，`--text_col`（默认 `text`）为文本列，`--label` 为类别标签列（支持字符串标签，预测会还原原始标签）。

## 参数

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `--algorithm` | `mem` | 算法名（注册表） |
| `--mode` | `train` | train / predict / evaluate |
| `--train_data` / `--test_data` | 空 | 输入数据 CSV |
| `--label` / `--text_col` | 空 / `text` | 标签列 / 文本列 |
| `--max_features` | `50000` | 词表上限，0 表示不限制 |
| `--ngram_max` | `2` | ngram 最大阶数 |
| `--C` / `--max_iter` | `1.0` / `1000` | L2 正则系数倒数 / 迭代上限 |
| `--test_size` | `0.2` | 留出评估比例，0 表示在训练集上评估 |
| `--model_path` / `--output` / `--metrics_path` | 空 | 模型 / 预测 / 指标路径 |
| `--random_state` | `42` | 随机种子 |

## 示例

```bash
python3 launcher.py --algorithm mem --mode train \
  --train_data /mnt/{{creator}}/pipeline/example/mem/train.csv \
  --text_col text --label label --ngram_max 2 \
  --model_path /mnt/{{creator}}/pipeline/output/mem.joblib \
  --metrics_path /mnt/{{creator}}/pipeline/output/mem_metrics.json

python3 launcher.py --algorithm mem --mode predict \
  --model_path /mnt/{{creator}}/pipeline/output/mem.joblib \
  --test_data /mnt/{{creator}}/pipeline/example/mem/test.csv \
  --output /mnt/{{creator}}/pipeline/output/mem_pred.csv
```

## 测试

```bash
cd job-template && PYTHONPATH=job/mem ../.venv/bin/python -m unittest discover -s job/mem/tests
```
