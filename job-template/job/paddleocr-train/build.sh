#!/bin/bash

set -ex

# paddleocr 训练与评估算子镜像（PaddleOCR PP-OCRv5 rec/det）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t ${hubhost}/paddleocr-train:20270101 -f job/paddleocr-train/Dockerfile .
docker push ${hubhost}/paddleocr-train:20270101
