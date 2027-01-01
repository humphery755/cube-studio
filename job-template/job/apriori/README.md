# apriori 关联规则挖掘算子

基于 [mlxtend](https://github.com/rasbt/mlxtend)（BSD-3）`apriori` + `association_rules` 的关联规则挖掘算子。

- 镜像：`ccr.ccs.tencentyun.com/cube-studio/apriori:20270101`（在 `job-template/` 目录执行 `bash job/apriori/build.sh`）
- 入口：`python3 launcher.py`（种子模板键 `apriori`，补丁见 `docs/superpowers/plans/patches/2027-01-01-f2b.json`）
- 依赖：`mlxtend==0.23.1`、`scikit-learn==1.5.2`、`scipy==1.13.1`、`pandas==2.2.3`

## 模式

| 模式 | 必填参数 | 产物 |
| --- | --- | --- |
| train | `--train_data --model_path` | 规则 bundle（joblib）+ 可选规则 CSV / 指标 |
| predict | `--model_path --test_data --output` | 带 `recommendation`（`\|` 连接的推荐物品）列的 CSV |
| evaluate | `--model_path --test_data --metrics_path` | 规则在测试集上的平均 support/confidence/lift JSON |

## 数据格式

CSV，每行一条交易，`--items_col`（默认 `items`）列保存 `--sep`（默认 `,`）分隔的物品清单，例如：

```csv
items
面包,牛奶
面包,牛奶,鸡蛋
面包,啤酒
```

train 输出规则表时 `antecedents` / `consequents` 列为 JSON 数组字符串。

## 参数

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `--algorithm` | `apriori` | 算法名（注册表） |
| `--mode` | `train` | train / predict / evaluate |
| `--train_data` / `--test_data` | 空 | 交易数据 CSV |
| `--items_col` / `--sep` | `items` / `,` | 物品列 / 分隔符 |
| `--min_support` / `--min_confidence` / `--min_lift` | `0.1` / `0.6` / `1.0` | 阈值 |
| `--max_len` | `0` | 频繁项集最大长度，0 不限制 |
| `--model_path` / `--output` / `--metrics_path` | 空 | 模型 / 规则或推荐 / 指标路径 |

## 示例

```bash
python3 launcher.py --algorithm apriori --mode train \
  --train_data /mnt/{{creator}}/pipeline/example/apriori/train.csv \
  --min_support 0.1 --min_confidence 0.6 --min_lift 1.0 \
  --model_path /mnt/{{creator}}/pipeline/output/apriori.joblib \
  --output /mnt/{{creator}}/pipeline/output/rules.csv \
  --metrics_path /mnt/{{creator}}/pipeline/output/apriori_metrics.json

python3 launcher.py --algorithm apriori --mode predict \
  --model_path /mnt/{{creator}}/pipeline/output/apriori.joblib \
  --test_data /mnt/{{creator}}/pipeline/example/apriori/test.csv \
  --output /mnt/{{creator}}/pipeline/output/recommend.csv
```

## 测试

```bash
cd job-template && PYTHONPATH=job/apriori ../.venv/bin/python -m unittest discover -s job/apriori/tests
```
