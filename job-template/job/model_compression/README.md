# model_compression 模型压缩算子

基于 [PyTorch](https://pytorch.org/)（BSD-3）的模型压缩算子：`torch.nn.utils.prune` L1 幅度剪枝与
`torch.ao.quantization.quantize_dynamic` INT8 动态量化。

- 镜像：`ccr.ccs.tencentyun.com/cube-studio/model-compression:20270101`（在 `job-template/` 目录执行 `bash job/model_compression/build.sh`）
- 入口：`python3 launcher.py`（种子模板键 `model-compression`，补丁见 `docs/superpowers/plans/patches/2027-01-01-f2b.json`）
- 依赖：`torch==2.5.1`（CPU）、`pandas==2.2.3`、`numpy==1.26.4`、`joblib==1.4.2`（PyTorch 走 CPU 索引安装）
- 注意：模型文件须为 `torch.save(model, path)` 保存的 `nn.Module`；TorchScript 不支持参数化剪枝/动态量化，加载时显式报错

## 算法（`--algorithm`）

| 名称 | 实现 | 说明 |
| --- | --- | --- |
| `prune` | `prune.l1_unstructured` + `prune.remove` | 按层 L1 幅度剪枝，`--amount` 剪枝比例，`--layers` linear/all |
| `quantize` | `quantize_dynamic(nn.Linear -> qint8)` | INT8 动态量化 |

## 模式

| 模式 | 必填参数 | 产物 |
| --- | --- | --- |
| train | `--model_path --save_path` | 压缩后模型（`--save_path`）+ 可选指标 JSON |
| predict | `--model_path --test_data --output` | 带 `prediction` 列的 CSV（2 维输出取 argmax，1 维输出原值） |
| evaluate | `--model_path --save_path --test_data --metrics_path` | 压缩前后输出平均/最大绝对差、预测一致率（2 维）、剪枝后稀疏度 JSON |

## 参数

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `--algorithm` | `prune` | prune / quantize |
| `--mode` | `train` | train / predict / evaluate |
| `--model_path` | 空（必填） | 原始/待推理模型路径（train/evaluate 用原始模型；predict 用待推理模型） |
| `--save_path` | 空（必填） | 压缩后模型输出路径（train 输出；evaluate 输入） |
| `--test_data` / `--features` | 空 | predict/evaluate 输入特征 CSV / 特征列（留空为全部数值列） |
| `--output` / `--metrics_path` | 空 | predict 输出 CSV / 指标 JSON |
| `--amount` / `--layers` | `0.3` / `linear` | 剪枝比例（0<amount<1）/ 剪枝层范围 linear、all（Linear+Conv2d） |

## 示例

```bash
# 剪枝
python3 launcher.py --algorithm prune --mode train \
  --model_path /mnt/{{creator}}/pipeline/output/model.pt \
  --save_path /mnt/{{creator}}/pipeline/output/model_pruned.pt \
  --amount 0.3 --layers linear \
  --metrics_path /mnt/{{creator}}/pipeline/output/prune_metrics.json

# 动态量化
python3 launcher.py --algorithm quantize --mode train \
  --model_path /mnt/{{creator}}/pipeline/output/model.pt \
  --save_path /mnt/{{creator}}/pipeline/output/model_int8.pt

# 评估压缩前后差异
python3 launcher.py --algorithm prune --mode evaluate \
  --model_path /mnt/{{creator}}/pipeline/output/model.pt \
  --save_path /mnt/{{creator}}/pipeline/output/model_pruned.pt \
  --test_data /mnt/{{creator}}/pipeline/example/model_compression/test.csv \
  --metrics_path /mnt/{{creator}}/pipeline/output/compress_eval.json
```

## 测试

```bash
cd job-template && PYTHONPATH=job/model_compression ../.venv/bin/python -m unittest discover -s job/model_compression/tests
```
