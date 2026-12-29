set -ex
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
cd "$(dirname "$0")"

arr=("tritonserver:24.01-py3" "tritonserver:23.12-py3" "tritonserver:22.12-py3" "tritonserver:21.12-py3" "tritonserver:20.12-py3")

for value in "${arr[@]}"
do
    echo $value
    docker build --network=host -t $hubhost/$value --build-arg FROM_IMAGES=nvcr.io/nvidia/$value .
if [ "${PUSH:-1}" = 1 ]; then
    docker push $hubhost/$value
fi
done



