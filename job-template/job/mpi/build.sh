#!/bin/bash

set -ex

# MPI 分布式训练算子镜像（提交 Kubeflow MPIJob，mpirun 拉起）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t $hubhost/mpi:20270101 -f job/mpi/Dockerfile .
docker push $hubhost/mpi:20270101
