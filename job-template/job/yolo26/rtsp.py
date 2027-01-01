# -*- coding: utf-8 -*-
"""yolo26 RTSP/RTMP 多路实时流推理。

关键设计（对齐官方 07-多媒体CV语音.md yolo26 节）：
- 每路流独立子进程各自加载 YOLO（规避 GIL/CUDA 冲突），启动前由 server.py 设置 spawn；
- 子进程 reader 循环丢弃旧帧，JPEG 只编码一次，经队列送回父进程共享缓存；
- 父进程 /rtsp/stream/{idx} 以 multipart/x-mixed-replace MJPEG 输出，/rtsp/health 暴露状态；
- --rtsp demo 展开为内置两路示例流，并自动拉起 MediaMTX + ffmpeg 推流。
"""
import multiprocessing as mp
import os
import queue
import shutil
import subprocess
import threading
import time

DEMO_URLS = [
    'rtsp://127.0.0.1:8554/live1',
    'rtsp://127.0.0.1:8554/live2',
]


def parse_rtsp_urls(raw):
    """展开 --rtsp / RTSP_URLS 值：逗号分隔，demo（大小写不敏感）展开内置两路并去重。"""
    if raw is None:
        return []
    text = str(raw).strip()
    if not text:
        return []
    urls = []
    for token in text.replace('，', ',').split(','):
        token = token.strip()
        if not token:
            continue
        if token.lower() == 'demo':
            candidates = list(DEMO_URLS)
        else:
            if '://' not in token:
                raise ValueError('RTSP 地址非法（期望含协议前缀，如 rtsp:// 或 rtmp://）: %r' % token)
            candidates = [token]
        for url in candidates:
            if url not in urls:
                urls.append(url)
    return urls


def resolve_rtsp_setting(cli_value, env):
    """命令行 --rtsp 优先，否则读取环境变量 RTSP_URLS；均空返回 []。"""
    raw = cli_value if cli_value else env.get('RTSP_URLS', '')
    return parse_rtsp_urls(raw)


def _put_latest(q, item):
    """队列只保留最新帧：先丢弃未消费的旧值再写入（避免解码/编码缓冲堆积）。"""
    while True:
        try:
            q.get_nowait()
        except queue.Empty:
            break
    q.put(item)


def worker_main(index, url, model_path, imgsz, conf_thres, frame_queue, health_queue, max_side=720):
    """子进程入口：打开视频流、逐帧推理并输出最新标注 JPEG。异常直接上抛由父进程标记。"""
    import cv2
    from ultralytics import YOLO

    model = YOLO(model_path)
    capture = cv2.VideoCapture(url)
    if not capture.isOpened():
        health_queue.put({'index': index, 'url': url, 'has_frame': False,
                          'error': '无法打开视频流: %s' % url})
        raise RuntimeError('无法打开视频流: %s' % url)
    last_health = 0.0
    while True:
        ok, frame = capture.read()
        if not ok:
            # 流临时断开：上报健康状态后按采集端重连节奏重开
            health_queue.put({'index': index, 'url': url, 'has_frame': False,
                              'error': '读取帧失败，准备重连'})
            capture.release()
            time.sleep(2.0)
            capture = cv2.VideoCapture(url)
            continue
        height, width = frame.shape[:2]
        scale = min(1.0, max_side / float(max(height, width))) if max_side else 1.0
        if scale < 1.0:
            frame = cv2.resize(frame, (max(1, int(width * scale)), max(1, int(height * scale))))
        results = model.predict(source=frame, imgsz=imgsz, conf=conf_thres, verbose=False)
        annotated = results[0].plot() if results else frame
        ok_jpg, buffer = cv2.imencode('.jpg', annotated, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
        if not ok_jpg:
            raise RuntimeError('JPEG 编码失败: %s' % url)
        _put_latest(frame_queue, buffer.tobytes())
        now = time.time()
        if now - last_health >= 1.0:
            health_queue.put({'index': index, 'url': url, 'has_frame': True,
                              'error': '', 'updated': now})
            last_health = now


def start_demo_media(workdir):
    """demo 模式拉起 MediaMTX（8554/1935/8888/8889）+ 两路 ffmpeg 循环推流。"""
    mediamtx = shutil.which('mediamtx')
    ffmpeg = shutil.which('ffmpeg')
    if not mediamtx:
        raise RuntimeError('demo 模式需要容器内安装 mediamtx（见 Dockerfile）')
    if not ffmpeg:
        raise RuntimeError('demo 模式需要容器内安装 ffmpeg（见 Dockerfile）')
    os.makedirs(workdir, exist_ok=True)
    processes = []
    media_proc = subprocess.Popen([mediamtx], cwd=workdir, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL)
    processes.append(media_proc)
    time.sleep(1.5)
    if media_proc.poll() is not None:
        raise RuntimeError('mediamtx 启动失败，退出码 %s' % media_proc.returncode)
    for idx, url in enumerate(DEMO_URLS, 1):
        cmd = [
            ffmpeg, '-re', '-f', 'lavfi', '-i',
            'testsrc=size=640x480:rate=15:test_size=4',
            '-c:v', 'libx264', '-preset', 'ultrafast', '-tune', 'zerolatency',
            '-f', 'rtsp', '-rtsp_transport', 'tcp', url,
        ]
        processes.append(subprocess.Popen(cmd, stdout=subprocess.DEVNULL,
                                          stderr=subprocess.DEVNULL))
    return processes


class StreamManager:
    """管理多路流子进程与父进程帧缓存/健康状态。"""

    def __init__(self, urls, model_path, imgsz=640, conf_thres=0.25, max_side=720):
        self.urls = list(urls)
        self.model_path = model_path
        self.imgsz = imgsz
        self.conf_thres = conf_thres
        self.max_side = max_side
        self.frames = [None] * len(self.urls)
        self.health = [{'index': i, 'url': u, 'has_frame': False, 'error': ''}
                       for i, u in enumerate(self.urls)]
        self.health_queues = []
        self.frame_queues = []
        self.processes = []
        self.demo_processes = []
        self._stop = threading.Event()
        self._thread = None

    def start(self, demo=False):
        if demo:
            self.demo_processes = start_demo_media('/tmp/yolo26-rtsp-demo')
        for index, url in enumerate(self.urls):
            frame_q = mp.Queue(maxsize=1)
            health_q = mp.Queue()
            proc = mp.Process(
                target=worker_main,
                args=(index, url, self.model_path, self.imgsz, self.conf_thres,
                      frame_q, health_q, self.max_side),
                daemon=True,
            )
            proc.start()
            self.frame_queues.append(frame_q)
            self.health_queues.append(health_q)
            self.processes.append(proc)
        self._thread = threading.Thread(target=self._drain_loop, daemon=True)
        self._thread.start()

    def _drain_loop(self):
        while not self._stop.is_set():
            for index in range(len(self.urls)):
                frame_q = self.frame_queues[index]
                try:
                    self.frames[index] = frame_q.get_nowait()
                except queue.Empty:
                    pass
                health_q = self.health_queues[index]
                try:
                    while True:
                        update = health_q.get_nowait()
                        self.health[index] = update
                except queue.Empty:
                    pass
                proc = self.processes[index]
                if not proc.is_alive() and not self.health[index].get('error'):
                    self.health[index]['error'] = 'worker 进程已退出（exitcode=%s）' % proc.exitcode
                    self.health[index]['has_frame'] = False
            time.sleep(0.02)

    def snapshot_health(self):
        return {
            'streams': [dict(item) for item in self.health],
            'demo_processes_alive': [p.poll() is None for p in self.demo_processes],
        }

    def mjpeg_generator(self, index):
        """按 multipart/x-mixed-replace 持续输出指定路最新的 JPEG 帧。"""
        if index < 0 or index >= len(self.urls):
            raise IndexError('流下标越界: %s' % index)
        while not self._stop.is_set():
            frame = self.frames[index]
            if frame:
                yield (b'--frame\r\nContent-Type: image/jpeg\r\nContent-Length: '
                       + str(len(frame)).encode() + b'\r\n\r\n' + frame + b'\r\n')
            time.sleep(0.05)

    def stop(self):
        self._stop.set()
        for proc in self.processes:
            if proc.is_alive():
                proc.terminate()
        for proc in self.demo_processes:
            if proc.poll() is None:
                proc.terminate()
