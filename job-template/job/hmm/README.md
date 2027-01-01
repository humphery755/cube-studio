# hmm 隐马尔可夫模型算子

基于 [hmmlearn](https://github.com/hmmlearn/hmmlearn)（BSD-3）的隐马尔可夫模型算子，支持高斯、高斯混合与多项分布观测。

- 镜像：`ccr.ccs.tencentyun.com/cube-studio/hmm:20270101`（在 `job-template/` 目录执行 `bash job/hmm/build.sh`）
- 入口：`python3 launcher.py`（种子模板键 `hmm`，补丁见 `docs/superpowers/plans/patches/2027-01-01-f2b.json`）
- 依赖：`hmmlearn==0.3.2`、`scikit-learn==1.5.2`、`pandas==2.2.3`

## 算法（`--algorithm`）

| 名称 | hmmlearn 模型 | 数据要求 |
| --- | --- | --- |
| `gaussian` | GaussianHMM | 连续数值观测 |
| `gaussian_mixture` | GMMHMM | 连续数值观测，`--n_mix` 控制每状态混合数 |
| `multinomial` | MultinomialHMM | 非负整数计数观测 |

## 模式

| 模式 | 必填参数 | 产物 |
| --- | --- | --- |
| train | `--train_data --model_path` | 模型 bundle（joblib）+ 可选指标 |
| predict | `--model_path --test_data --output` | 带 `state`（Viterbi 隐状态）列的 CSV |
| evaluate | `--model_path --test_data --metrics_path` | 对数似然指标 JSON |

## 数据格式

CSV 数值观测列（`--features` 指定；留空为全部数值列，缺失/非有限值显式报错）。
`--group_col` 指定序列分组列（按首次出现顺序拼接各序列并向 hmmlearn 传 lengths）；留空表示整表一条序列。

## 参数

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `--algorithm` | `gaussian` | gaussian / gaussian_mixture / multinomial |
| `--mode` | `train` | train / predict / evaluate |
| `--train_data` / `--test_data` | 空 | 输入数据 CSV |
| `--features` | 空 | 观测特征列，逗号分隔 |
| `--group_col` | 空 | 序列分组列名 |
| `--n_components` | `3` | 隐状态数 |
| `--covariance_type` | `diag` | full / tied / diag / spherical |
| `--n_iter` / `--tol` | `100` / `0.01` | EM 迭代上限 / 收敛阈值 |
| `--n_mix` | `2` | GMMHMM 每状态混合高斯数 |
| `--model_path` / `--output` / `--metrics_path` | 空 | 模型 / 预测 / 指标路径 |
| `--random_state` | `42` | 随机种子 |

## 示例

```bash
python3 launcher.py --algorithm gaussian --mode train \
  --train_data /mnt/{{creator}}/pipeline/example/hmm/obs.csv \
  --features x1,x2 --group_col sequence_id --n_components 3 \
  --model_path /mnt/{{creator}}/pipeline/output/hmm.joblib \
  --metrics_path /mnt/{{creator}}/pipeline/output/hmm_metrics.json

python3 launcher.py --algorithm gaussian --mode predict \
  --model_path /mnt/{{creator}}/pipeline/output/hmm.joblib \
  --test_data /mnt/{{creator}}/pipeline/example/hmm/obs.csv \
  --group_col sequence_id --output /mnt/{{creator}}/pipeline/output/hmm_states.csv
```

## 测试

```bash
cd job-template && PYTHONPATH=job/hmm ../.venv/bin/python -m unittest discover -s job/hmm/tests
```
