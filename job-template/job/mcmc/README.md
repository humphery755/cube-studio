# mcmc 马尔可夫链蒙特卡洛推断算子

基于 [emcee](https://github.com/dfm/emcee)（MIT，仿射不变集合采样器）的贝叶斯线性回归算子。

- 镜像：`ccr.ccs.tencentyun.com/cube-studio/mcmc:20270101`（在 `job-template/` 目录执行 `bash job/mcmc/build.sh`）
- 入口：`python3 launcher.py`（种子模板键 `mcmc`，补丁见 `docs/superpowers/plans/patches/2027-01-01-f2b.json`）
- 依赖：`emcee==3.1.6`、`scipy==1.13.1`、`pandas==2.2.3`

## 模型

`y = X·coef + intercept + eps`，`eps ~ N(0, sigma^2)`；先验 `coef/intercept ~ N(0, prior_std^2)`，
`log_sigma` 在 [-10, 10] 上均匀。emcee 采样后保存后验均值/标准差；predict/evaluate 使用后验均值点估计。

## 模式

| 模式 | 必填参数 | 产物 |
| --- | --- | --- |
| train | `--train_data --label --model_path` | 后验均值/标准差 bundle（joblib）+ 可选指标 |
| predict | `--model_path --test_data --output` | 带 `prediction` 列的 CSV |
| evaluate | `--model_path --test_data --metrics_path` | mae/rmse/r2 指标 JSON |

## 参数

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `--algorithm` | `mcmc` | 算法名（注册表） |
| `--mode` | `train` | train / predict / evaluate |
| `--train_data` / `--test_data` | 空 | 输入数据 CSV |
| `--label` | 空 | 连续目标列名 |
| `--features` | 空 | 特征列，逗号分隔；留空为除 label 外全部数值列 |
| `--n_walkers` | `32` | walker 数，至少 `2*(特征数+2)` |
| `--n_steps` / `--n_burn_in` | `200` / `50` | 总步数 / burn-in 步数 |
| `--prior_std` | `10.0` | 系数/截距高斯先验标准差 |
| `--model_path` / `--output` / `--metrics_path` | 空 | 模型 / 预测 / 指标路径 |
| `--random_state` | `42` | 随机种子 |

## 示例

```bash
python3 launcher.py --algorithm mcmc --mode train \
  --train_data /mnt/{{creator}}/pipeline/example/sklearn/ml-label.csv \
  --label duration --features age,campaign,pdays \
  --n_walkers 64 --n_steps 500 --n_burn_in 100 \
  --model_path /mnt/{{creator}}/pipeline/output/mcmc.joblib \
  --metrics_path /mnt/{{creator}}/pipeline/output/mcmc_metrics.json

python3 launcher.py --algorithm mcmc --mode predict \
  --model_path /mnt/{{creator}}/pipeline/output/mcmc.joblib \
  --test_data /mnt/{{creator}}/pipeline/example/sklearn/ml-label.csv \
  --output /mnt/{{creator}}/pipeline/output/mcmc_pred.csv
```

## 测试

```bash
cd job-template && PYTHONPATH=job/mcmc ../.venv/bin/python -m unittest discover -s job/mcmc/tests
```
