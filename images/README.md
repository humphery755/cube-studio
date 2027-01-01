# 在线构建镜像

# 修改默认python版本

	rm /usr/bin/python
	ln -s /usr/bin/python3.6 /usr/bin/python
	rm /usr/bin/pip
	ln -s /usr/bin/pip3 /usr/bin/pip
	pip install pip --upgrade
	
# ubuntu 容器基础工具的封装

	RUN apt update

	# 安装运维工具
	RUN apt install -y --force-yes --no-install-recommends vim apt-transport-https gnupg2 ca-certificates-java rsync jq  wget git dnsutils iputils-ping net-tools curl mysql-client locales zip

	# 安装python
	RUN apt install -y python3.6-dev python3-pip libsasl2-dev libpq-dev \
		&& ln -s /usr/bin/python3 /usr/bin/python \
		&& ln -s /usr/bin/pip3 /usr/bin/pip


	# 安装中文
	RUN apt install -y --force-yes --no-install-recommends locales ttf-wqy-microhei ttf-wqy-zenhei xfonts-wqy && locale-gen zh_CN && locale-gen zh_CN.utf8
	ENV LANG=zh_CN.UTF-8
	ENV LC_ALL=zh_CN.UTF-8
	ENV LANGUAGE=zh_CN.UTF-8

	# 便捷操作
	RUN echo "alias ll='ls -alF'" >> ~/.bashrc && \
		echo "alias la='ls -A'" >> ~/.bashrc && \
		echo "alias vi='vim'" >> ~/.bashrc

	# 安装其他工具
	### 安装kubectl
	RUN curl -LO https://dl.k8s.io/release/v1.16.0/bin/linux/amd64/kubectl && chmod +x kubectl && mv kubectl /usr/local/bin/
	### 安装mysql客户端
	RUN apt install -y mysql-client-5.7
	### 安装java
	RUN apt install -y openjdk-8-jdk
	### 安装最新版的nodejs
	RUN curl -sL https://deb.nodesource.com/setup_13.x | bash -
	RUN apt-get install -y nodejs && npm config set unicode false


# 常用GPU基础镜像

[构建脚本](https://github.com/data-infra/cube-studio/blob/main/images/ubuntu-gpu/build.sh)

## ubuntu

### cuda12.1.0-cudnn8

- ccr.ccs.tencentyun.com/cube-studio/ubuntu-gpu:cuda12.1.0-cudnn8-amd64

python3.11
 - ccr.ccs.tencentyun.com/cube-studio/ubuntu-gpu:cuda12.1.0-cudnn8-python3.11-amd64

python3.10
 - ccr.ccs.tencentyun.com/cube-studio/ubuntu-gpu:cuda12.1.0-cudnn8-python3.10-amd64

python3.9
 - ccr.ccs.tencentyun.com/cube-studio/ubuntu-gpu:cuda12.1.0-cudnn8-python3.9-amd64

### cuda11.8.0-cudnn8

- ccr.ccs.tencentyun.com/cube-studio/ubuntu-gpu:cuda11.8.0-cudnn8-amd64

python3.11
 - ccr.ccs.tencentyun.com/cube-studio/ubuntu-gpu:cuda11.8.0-cudnn8-python3.11-amd64

python3.10
 - ccr.ccs.tencentyun.com/cube-studio/ubuntu-gpu:cuda11.8.0-cudnn8-python3.10-amd64

python3.9
 - ccr.ccs.tencentyun.com/cube-studio/ubuntu-gpu:cuda11.8.0-cudnn8-python3.9

python3.8
 - ccr.ccs.tencentyun.com/cube-studio/ubuntu-gpu:cuda11.8.0-cudnn8-python3.8

python3.7
 - ccr.ccs.tencentyun.com/cube-studio/ubuntu-gpu:cuda11.8.0-cudnn8-python3.7

### cuda11.0.3-cudnn8
- ccr.ccs.tencentyun.com/cube-studio/ubuntu-gpu:cuda11.0.3-cudnn8

python3.8
 - ccr.ccs.tencentyun.com/cube-studio/ubuntu-gpu:cuda11.0.3-cudnn8-python3.8
	
python3.7
 - ccr.ccs.tencentyun.com/cube-studio/ubuntu-gpu:cuda11.0.3-cudnn8-python3.7

### cuda10.2-cudnn7
- ccr.ccs.tencentyun.com/cube-studio/ubuntu-gpu:cuda10.2-cudnn7

python3.8
 - ccr.ccs.tencentyun.com/cube-studio/ubuntu-gpu:cuda10.2-cudnn7-python3.8
	
python3.7
 - ccr.ccs.tencentyun.com/cube-studio/ubuntu-gpu:cuda10.2-cudnn7-python3.7
	
### cuda10.1-cudnn7
- ccr.ccs.tencentyun.com/cube-studio/ubuntu-gpu:cuda10.1-cudnn7

python3.8
 - ccr.ccs.tencentyun.com/cube-studio/ubuntu-gpu:cuda10.1-cudnn7-python3.8

python3.7
 - ccr.ccs.tencentyun.com/cube-studio/ubuntu-gpu:cuda10.1-cudnn7-python3.7
	
python3.6
 - ccr.ccs.tencentyun.com/cube-studio/ubuntu-gpu:cuda10.1-cudnn7-python3.6

### cuda10.0-cudnn7
 - ccr.ccs.tencentyun.com/cube-studio/ubuntu-gpu:cuda10.0-cudnn7

python3.8
 - ccr.ccs.tencentyun.com/cube-studio/ubuntu-gpu:cuda10.0-cudnn7-python3.8

python3.7
 - ccr.ccs.tencentyun.com/cube-studio/ubuntu-gpu:cuda10.0-cudnn7-python3.7
	
python3.6
 - ccr.ccs.tencentyun.com/cube-studio/ubuntu-gpu:cuda10.0-cudnn7-python3.6

### cuda9.1-cudnn7
 - ccr.ccs.tencentyun.com/cube-studio/ubuntu-gpu:cuda9.1-cudnn7

python3.8
 - ccr.ccs.tencentyun.com/cube-studio/ubuntu-gpu:cuda9.1-cudnn7-python3.8

python3.7
 - ccr.ccs.tencentyun.com/cube-studio/ubuntu-gpu:cuda9.1-cudnn7-python3.7
	
python3.6
 - ccr.ccs.tencentyun.com/cube-studio/ubuntu-gpu:cuda9.1-cudnn7-python3.6

### cuda9.0-cudnn7
 - ccr.ccs.tencentyun.com/cube-studio/ubuntu-gpu:cuda9.0-cudnn7

python3.8
 - ccr.ccs.tencentyun.com/cube-studio/ubuntu-gpu:cuda9.0-cudnn7-python3.8

python3.7
 - ccr.ccs.tencentyun.com/cube-studio/ubuntu-gpu:cuda9.0-cudnn7-python3.7
	
python3.6
 - ccr.ccs.tencentyun.com/cube-studio/ubuntu-gpu:cuda9.0-cudnn7-python3.6

# 国产算力（G4-8）

## 昇腾 NPU

平台侧资源下发链路已支持：任务/notebook 的 gpu 字段填「厂商,卡型」组合（如 `2(ascend,910B)`），
经 `config.py` 的 `GPU_RESOURCE_MAP` 映射为 k8s 扩展资源名（`ascend: huawei.com/Ascend910`）下发，
launcher 消费端在库。镜像与设备插件依赖 NPU 集群环境（**环境受限档**：无 NPU 集群不可验，
映射与配置面先行；昇腾基础镜像按昇腾官方 CANN 镜像构建后接入 NOTEBOOK_IMAGES/任务镜像即可）。

## 海光 DCU / 沐曦 MXU

**记占位**（零实现零环境，同 D3 口径记档）：资源名映射可在 `GPU_RESOURCE_MAP` 按同口径追加
（如 `dcu: hygon.com/dcu`），但无对应集群环境与镜像验证，不提供默认映射行；需求出现时按
G2-4 同链路扩展，不重复立项。


# 镜像族配方（2027-01-01 WP-G）

## ml-server（sklearn / xgboost / PMML）

- 目录：`images/serving/ml/`（`Dockerfile`、`server.py`、`requirements.txt`、`build.sh`、`README.md`）
- 开源选型：Seldon MLServer（Apache-2.0）运行时类承载 sklearn / xgboost，pypmml（Apache-2.0）承载 PMML；
  `server.py` 为薄封装，不自研推理框架。
- 镜像：`ccr.ccs.tencentyun.com/cube-studio/ml-server:20270101`
- 构建：`bash images/serving/ml/build.sh`（`HUBHOST` / `PUSH` / `TAG` 约定同 serving 族）
- 启动：`python server.py --config_path /config/config.json`，端口 `80`

## 多环境 Notebook 镜像（L48-9）

配方均在 `images/jupyter-notebook/`，镜像基于成熟官方基础镜像（不自装语言运行时），
构建入口 `images/jupyter-notebook/build-matrix.sh`（默认 buildx 多架构 `linux/amd64,linux/arm64`）：

| 配方 | Dockerfile | 基础镜像 | 镜像 tag |
| --- | --- | --- | --- |
| R 内核 | `Dockerfile-r` | `quay.io/jupyter/r-notebook:2024-10-07` | `notebook:jupyter-r-20270101` |
| Julia 内核 | `Dockerfile-julia` | `julia:1.10.5`（+ IJulia） | `notebook:jupyter-julia-20270101` |
| Python 2.7 | `Dockerfile-py27` | `python:2.7-slim` | `notebook:jupyter-py27-20270101` |
| Python 3.6 | `Dockerfile-py36` | `python:3.6-slim` | `notebook:jupyter-py36-20270101` |
| Python 3.7 | `Dockerfile-py37` | `python:3.7-slim` | `notebook:jupyter-py37-20270101` |
| Python 3.8 | `Dockerfile-py38` | `python:3.8-slim` | `notebook:jupyter-py38-20270101` |
| Python 3.9 | `Dockerfile-py39` | `python:3.9-slim` | `notebook:jupyter-py39-20270101` |
| Python 3.10 | `Dockerfile-py310` | `python:3.10-slim` | `notebook:jupyter-py310-20270101` |
| CubeStudio 专有多内核 | `Dockerfile-cubestudio-env` | `quay.io/jupyter/minimal-notebook:2024-10-07` | `notebook:jupyter-cubestudio-env-20270101` |

用法：`bash images/jupyter-notebook/build-matrix.sh`（全部）、`--list`（tag 清单）、
`PUSH=0 MULTI_ARCH=0`（本地单架构，tag 带 `-amd64` 后缀）。

## python × cuda 基础镜像矩阵（L68-1）

- 构建入口：`images/ubuntu-gpu/build-matrix.sh`，复用既有 `cuda/Dockerfile` 与 `cuda/python/Dockerfile`
  （`CUDA_MATRIX` 按 `CUDA 版本 × Python 版本` 循环，`PYTHON_VERSION=python3.x`）。
- 默认 buildx 多架构（`linux/amd64,linux/arm64`），统一 tag 为 manifest；`MULTI_ARCH=0` 时单架构 tag 带 `-amd64`/`-arm64` 后缀。
- tag 清单（前缀 `ccr.ccs.tencentyun.com/cube-studio/ubuntu-gpu:`）：
  - `cuda11.8.0-cudnn8`、`cuda11.8.0-cudnn8-python3.7` ~ `python3.11`
  - `cuda12.1.0-cudnn8`、`cuda12.1.0-cudnn8-python3.9` ~ `python3.11`
  - `cuda12.6.3-cudnn9`、`cuda12.6.3-cudnn9-python3.9` ~ `python3.11`
- `bash images/ubuntu-gpu/build-matrix.sh --list` 可查看完整 tag。

## ARM64 多架构（L33-1）

- arm64 系统源：`images/sources.list-ubuntu20.04.arm64`（focal）、`images/sources.list-ubuntu22.04.arm64`（jammy），
  内容为 `ubuntu-ports` 源（arm64 不能用 x86 archive 源）。
- NVIDIA device-plugin arm64 构建：`install/kubernetes/gpu/Dockerfile-arm64`
  （`docker buildx build --platform linux/arm64 -f install/kubernetes/gpu/Dockerfile-arm64 . --push`）。
- notebook / nni / theia 的 `build.sh` 支持 `MULTI_ARCH=1`：走 `docker buildx build --platform linux/amd64,linux/arm64`
  并推送统一 tag（manifest list）；默认 `MULTI_ARCH=0` 保留 amd64 单架构构建。
- 双架构 tag 约定：单架构成员镜像 tag 带 `-amd64` / `-arm64` 后缀（如 `notebook:jupyter-ubuntu-cpu-conda-amd64`、
  `notebook:jupyter-ubuntu-cpu-conda-arm64`），统一 tag（如 `notebook:jupyter-ubuntu-cpu-conda`）为 manifest：
  可用 `docker manifest create <统一tag> <tag-amd64> <tag-arm64> && docker manifest push <统一tag>` 合并，
  或由 `docker buildx build --platform linux/amd64,linux/arm64` 自动产出 manifest。

## 品牌化前端镜像（DOC-10）

- 一键构建脚本：`dev/common/build.sh`，调用 `dev/common/Dockerfile`（基于 `BASE_IMAGE` 做 Logo/文案替换）。
- 约定与其它 build.sh 一致：`HUBHOST`（目标仓库）、`PUSH=1/0`、`BASE_IMAGE`（未品牌化前端镜像）、
  `TARGET_IMAGE`（默认 `kubeflow-dashboard-frontend-enterprise:common`）；默认 buildx `linux/amd64,linux/arm64` 推送。
- 替换 `dev/common/logo.png`、`logo.svg` 后执行 `bash dev/common/build.sh`，再更新 k8s frontend Deployment 镜像。
