# voice-process

音频数据集清洗 / 增强 / 质量评估算子集合：单镜像 + 3 个运行文件，分别对应平台任务模板
`audio-clean` / `audio-augment` / `audio-quality-assessment`。

## 上游开源软件

| 能力 | 上游项目 | 许可证 | 集成方式 |
| --- | --- | --- | --- |
| 重采样 / VAD / 静音裁剪 / 特征提取 / 时间拉伸 / 音高 | [librosa](https://github.com/librosa/librosa) | ISC | 直接调用 |
| 频谱减法降噪 | [noisereduce](https://github.com/timsainb/noisereduce) | MIT | `reduce_noise` |
| 音频读写（16-bit PCM WAV） | [soundfile](https://github.com/bastibe/python-soundfile) | BSD-3-Clause | `sf.read` / `sf.write` |
| 响度 LUFS | [pyloudnorm](https://github.com/csteinmetz1/pyloudnorm) | MIT | `Meter.integrated_loudness` |
| 带通/动态 DSP | [SciPy](https://github.com/scipy/scipy) | BSD-3-Clause | `butter` / `sosfilt` / `fftconvolve` |

镜像：`$HUBHOST/voice-process:20270101`（默认 `ccr.ccs.tencentyun.com/cube-studio/voice-process:20270101`），
工作目录 `/app`。

## 1. 音频清洗（`audio-clean` → `python clean-audio-dataset.py`）

处理链：转单声道 → 重采样 → 频谱减法降噪 → VAD 去非语音 → 去直流偏移 → 带通滤波 →
静音裁剪 → RMS 响度归一化（防削波）→ 质量门禁（时长/削波率/静音比例/信噪比）→
输出 16-bit PCM WAV（保持原目录结构）+ `output_dir/metadata_clean.csv`（UTF-8 带 BOM）。

| 参数 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `--input_dir` | str | `/mnt/{{creator}}/pipeline/example/voice-process/LibriSpeech` | 输入目录（递归） |
| `--output_dir` | str | `/mnt/{{creator}}/pipeline/example/voice-process/cleaned` | 输出目录 |
| `--sr` | int | `16000` | 目标采样率（16000/22050/44100/48000） |
| `--trim_top_db` | float | `35.0` | 静音裁剪阈值 dB（越大越激进，推荐 30-40） |
| `--target_dbfs` | float | `-20.0` | RMS 归一化目标响度 dBFS（-20~-16） |
| `--bp_low_hz` | float | `50.0` | 带通低截止 Hz |
| `--bp_high_hz` | float | `7800.0` | 带通高截止 Hz（须小于 `sr/2`） |
| `--min_dur` | float | `0.4` | 最短时长(秒)，超界跳过 |
| `--max_dur` | float | `30.0` | 最长时长(秒)，超界跳过 |
| `--max_clipping_ratio` | float | `0.01` | 最大削波率(0-1) |
| `--max_silence_ratio` | float | `0.98` | 最大静音比例(0-1) |

`metadata_clean.csv` 字段：`rel_path,out_path,sr,duration,peak,rms,clipping_ratio,silence_ratio,snr_db,status,message`
（质量门禁不通过的音频 `status=skipped`、`message` 记录原因、不写 WAV）。

## 2. 音频增强（`audio-augment` → `python augment-audio-dataset.py`）

11 种随机增强：随机增益±6dB、时间平移±0.2s、高斯噪声 SNR10-25dB、混响 RT60 0.15-0.6s、
时间拉伸 0.9-1.1x、音高±2 半音、动态压缩、频谱遮蔽 SpecAugment、带宽限制、背景噪声、随机削波。
输出 16-bit PCM WAV（扁平化到输出目录），命名 `{原始路径去扩展名、分隔符转下划线}_aug{序号}.wav`，
写 `output_dir/metadata_aug.csv`。

| 参数 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `--input_dir` | str | `/mnt/{{creator}}/pipeline/example/voice-process/LibriSpeech` | 输入目录（递归） |
| `--output_dir` | str | `/mnt/{{creator}}/pipeline/example/voice-process/augmented` | 输出目录（扁平化） |
| `--num_aug` | int | `2` | 每条音频生成的增强样本数（推荐 2-5） |
| `--seed` | int | `0` | 随机种子（0=用系统时间） |

`metadata_aug.csv` 字段：`rel_path,out_path,sr,duration,aug_id,status,message`（`message` 记录本次增强类型）。

## 3. 音频质量评估（`audio-quality-assessment` → `python audio-dataset-eval.py`）

递归扫描目录评估音频质量，生成 `output_dir/audio_eval_report.json`（按分组统计：`duration_stats`、
`audio_quality_stats`、`snr_dynamics_stats`、`spectral_stats`、`audio_features_stats`）、
`audio_eval_metrics.csv`（逐文件明细）与 `plots/` 直方图。注意参数为连字符风格。

| 参数 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `--scan-dir` | str | `/mnt/{{creator}}/pipeline/example/voice-process/LibriSpeech` | 音频目录（递归扫描，必需） |
| `--sr` | str | `16000` | 重采样采样率；`none` 保持原采样率 |
| `--output-dir` | str | `/mnt/{{creator}}/pipeline/example/voice-process/result` | 输出目录（已存在会先清空） |
| `--audio-ext` | str | `flac,wav,mp3,m4a` | 支持后缀，逗号分隔，不含点 |
| `--clip-threshold` | float | `0.999` | 削波判定振幅阈值(0-1) |

## 构建

```bash
cd job-template && bash job/voice-process/build.sh
```

音频依赖安装需联网；网络不可达时构建失败属预期（不静默跳过）。

## 测试

```bash
cd job-template && PYTHONPATH=job/voice-process ../.venv/bin/python -m unittest discover -s job/voice-process/tests
```
