# fm 因子分解机推荐算子

基于 [LightFM](https://github.com/lyst/lightfm)（Apache-2.0）的因子分解机算子，做薄封装，不手写矩阵分解训练。

- 镜像：`ccr.ccs.tencentyun.com/cube-studio/fm:20270101`（在 `job-template/` 目录执行 `bash job/fm/build.sh`）
- 入口：`python3 launcher.py`（种子模板键 `fm`，补丁见 `docs/superpowers/plans/patches/2027-01-01-f2b.json`）
- 依赖：`lightfm==1.17`、`scikit-learn==1.5.2`、`scipy==1.13.1`、`pandas==2.2.3`

## 模式

| 模式 | 必填参数 | 产物 |
| --- | --- | --- |
| train | `--train_data --model_path` | 模型 bundle（隐向量/偏置/映射，joblib）+ 可选指标 |
| predict | `--model_path --test_data --output` | 带 `prediction`（打分）列的 CSV |
| evaluate | `--model_path --test_data --metrics_path` | rmse/mae/r2 指标 JSON（需评分列） |

## 数据格式

- 训练/预测 CSV：`--user_col`（默认 `user`）、`--item_col`（默认 `item`），评分/权重列由 `--rating_col`（默认 `rating`）指定；`--rating_col` 留空表示隐式反馈（权重 1）
- 可选 `--item_features`：item 侧特征 CSV（含 item 列与特征列 `--features`），用于 LightFM 物品特征
- 训练后保存嵌入矩阵，预测按 `user_emb·item_emb + user_bias + item_bias` 打分；测试集出现训练未见过的 user/item 时显式报错

## 参数

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `--algorithm` | `fm` | 算法名（注册表） |
| `--mode` | `train` | train / predict / evaluate |
| `--train_data` / `--test_data` | 空 | 训练 / 预测评估数据 CSV |
| `--features` | 空 | item 特征列，逗号分隔 |
| `--user_col` / `--item_col` / `--rating_col` | `user` / `item` / `rating` | 列名 |
| `--item_features` | 空 | item 特征 CSV |
| `--loss` | `warp` | warp / bpr / logistic / bbox |
| `--no_components` / `--epochs` / `--learning_rate` | `10` / `10` / `0.05` | 隐向量维度 / 轮数 / 学习率 |
| `--user_alpha` / `--item_alpha` | `1e-6` | L2 正则 |
| `--model_path` / `--output` / `--metrics_path` | 空 | 模型 / 预测 / 指标输出路径 |
| `--random_state` | `42` | 随机种子 |

## 示例

```bash
python3 launcher.py --algorithm fm --mode train \
  --train_data /mnt/{{creator}}/pipeline/example/fm/train.csv \
  --user_col user --item_col item --rating_col rating \
  --no_components 16 --epochs 20 \
  --model_path /mnt/{{creator}}/pipeline/output/fm.joblib \
  --metrics_path /mnt/{{creator}}/pipeline/output/fm_metrics.json

python3 launcher.py --algorithm fm --mode predict \
  --model_path /mnt/{{creator}}/pipeline/output/fm.joblib \
  --test_data /mnt/{{creator}}/pipeline/example/fm/test.csv \
  --output /mnt/{{creator}}/pipeline/output/fm_pred.csv
```

## 测试

```bash
cd job-template && PYTHONPATH=job/fm ../.venv/bin/python -m unittest discover -s job/fm/tests
```
