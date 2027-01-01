## 推理接口

通过该接口将媒体内容发送给推理服务，获取检测结果。

- **URL**：`/v1/models/MODEL_NAME/versions/MODEL_VERSION/predict`
- **Method**：POST
- **Content-Type**：application/json
- **需要登录**：否

### 输入

```json
{
    "image": "<base64 编码的图片字节>"
}
```

### 输出

```json
{
    "labels": [],
    "scores": [],
    "xywhs": [],
    "orig_shape": [orig_width, orig_height]
}
```

- `labels`：类别名称列表（Ultralytics `names` 映射）
- `scores`：置信度列表
- `xywhs`：归一化中心框 `[cx, cy, w, h]`（相对原图宽高，0-1）
- `orig_shape`：`[原图宽度, 原图高度]`

## Demo 接口

- **URL**：`/demo/predict`
- **Method**：POST
- **输入**：同上
- **输出**：`{"results": [{"label": str, "confidence": float, "box": [x1, y1, x2, y2]}]}`（像素 xyxy）

## 自动化标注接口（Label Studio ML Backend）

- `POST /labelstudio/setup`：接收 `access_token` / `hostname` / `project`
- `GET /labelstudio/health`：健康检查
- `POST /labelstudio/predict`：接收 `tasks` / `label_config`，返回 rectanglelabels 预测结果

## RTSP 实时流接口（启用 `--rtsp` 或 `RTSP_URLS` 后）

- `GET /`：多路网格 HTML 页面
- `GET /rtsp/stream/{idx}`：`multipart/x-mixed-replace` MJPEG 流
- `GET /rtsp/health`：JSON 健康检查（每路 `has_frame` / `error`）

## Python 调用示例

```python
import base64, json, requests

url = "http://<host>:8080/v1/models/yolo26/versions/v20270101/predict"
with open("a.jpg", "rb") as f:
    data = {"image": base64.b64encode(f.read()).decode()}
resp = requests.post(url, headers={"Content-Type": "application/json"}, data=json.dumps(data))
print(resp.json())
```
