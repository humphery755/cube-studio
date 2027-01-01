# aigc

AIGC 文生图算子（入口 `start.py`，平台任务模板 `aigc`）。

## 上游开源项目

- [huggingface/diffusers](https://github.com/huggingface/diffusers)（Apache-2.0）
- 入口：`AutoPipelineForText2Image.from_pretrained(model_path, torch_dtype=...).__call__(...)`
- 支持 SD/SDXL/Flux 等 diffusers 文本到图像管线；`--scheduler` 可切换
  `default`(模型默认) / `euler`(EulerDiscreteScheduler) / `dpmpp_2m`(DPMSolverMultistepScheduler) / `ddim`(DDIMScheduler)。
- 平台侧只做参数适配、批切分、种子管理与图片落盘，不实现扩散模型算法。

## 镜像与构建

- 镜像：`$HUBHOST/aigc:20270101`
- 构建：`bash job/aigc/build.sh`
- 工作目录：`/app`，命令：`python start.py`

## 启动参数（argparse 全集）

| 参数 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `--model_path` | str | 空（必填） | diffusers 模型路径或 HF 模型名 |
| `--prompt` | str | 空（必填） | 正向提示词 |
| `--negative_prompt` | str | 空 | 负向提示词 |
| `--output_dir` | str | `/mnt/output` | 图片输出目录 |
| `--num_images` | int | `4` | 生成图片总数 |
| `--width` | int | `1024` | 图片宽 |
| `--height` | int | `1024` | 图片高 |
| `--num_inference_steps` | int | `30` | 采样步数 |
| `--guidance_scale` | float | `7.5` | CFG 引导强度 |
| `--seed` | int | `-1` | 随机种子（<0 时随机生成并打印） |
| `--batch_size` | int | `1` | 单次 pipeline 批大小（按 `--num_images` 切批） |
| `--scheduler` | str | `default` | `default`/`euler`/`dpmpp_2m`/`ddim` |
| `--dtype` | str | `float16` | `float16`/`bfloat16`/`float32` |
| `--device` | str | `cuda` | `cuda`/`cpu` |
| `--image_format` | str | `png` | `png`/`jpg`/`webp` |

输出文件命名：`image_<seed>_<序号3位>.<格式>`。

## 测试

```bash
cd job-template && PYTHONPATH=job/aigc ../.venv/bin/python -m unittest discover -s job/aigc/tests
```
