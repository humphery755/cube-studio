# -*- coding: utf-8 -*-
"""yolo26 目标检测评估入口：mAP / Precision / Recall / F1。

上游能力：Ultralytics YOLO 推理（AGPL-3.0），本脚本只做标注加载、IoU 匹配与 VOC 2010+ 插值 AP 统计。
参数契约对齐官方 05-任务模板/07-多媒体CV语音.md eval-yolo 节。
产出（--output 非空时）：evaluation_results.csv / evaluation_results.json / evaluation_charts.png，
并写平台指标 /metric.json（EVAL_METRIC_PATH 可覆盖）。
"""
import argparse
import csv
import json
import os
import sys

IMAGE_EXTS = ('.jpg', '.jpeg', '.png', '.bmp', '.webp')


def build_parser():
    parser = argparse.ArgumentParser('yolo26 目标检测评估')
    parser.add_argument('--model', type=str, default='/yolo26/yolo26n.pt', help='YOLO 模型文件路径')
    parser.add_argument('--root', type=str, default='', help='数据集根目录（自动发现 images/ 与 labels/），可逗号分隔多目录')
    parser.add_argument('--images_dir', type=str, default='', help='测试图片目录（与 --root 二选一）')
    parser.add_argument('--labels_dir', type=str, default='', help='YOLO 标注目录（与 --root 二选一）')
    parser.add_argument('--imgsz', type=int, default=640, help='推理短边尺寸')
    parser.add_argument('--conf_thres', type=float, default=0.25, help='置信度阈值(0-1)')
    parser.add_argument('--iou_thres', type=float, default=0.5, help='mAP 计算的 IoU 阈值(0-1)')
    parser.add_argument('--output', type=str, default='', help='输出目录（留空仅控制台显示）')
    return parser


def _list_images(directory):
    found = []
    for root, _dirs, files in os.walk(directory):
        for name in files:
            if name.lower().endswith(IMAGE_EXTS):
                found.append(os.path.join(root, name))
    return sorted(found)


def discover_dataset(root='', images_dir='', labels_dir=''):
    """解析数据集，返回 [(图片路径, 标注txt路径或None/不存在路径)]。

    --root 与 --images_dir/--labels_dir 二选一；--root 支持逗号分隔多目录，要求其下存在 images/ 与 labels/。
    """
    root = (root or '').strip()
    images_dir = (images_dir or '').strip()
    labels_dir = (labels_dir or '').strip()
    if root and (images_dir or labels_dir):
        raise ValueError('--root 与 --images_dir/--labels_dir 只能二选一')
    pairs = []
    if root:
        roots = [item.strip() for item in root.replace('，', ',').split(',') if item.strip()]
        for item in roots:
            if not os.path.isdir(item):
                raise FileNotFoundError('数据集根目录不存在: %s' % item)
            img_root = os.path.join(item, 'images')
            lbl_root = os.path.join(item, 'labels')
            if not (os.path.isdir(img_root) and os.path.isdir(lbl_root)):
                raise ValueError('--root=%s 下未同时找到 images/ 与 labels/ 目录' % item)
            for img_path in _list_images(img_root):
                rel = os.path.relpath(img_path, img_root)
                label_path = os.path.join(lbl_root, os.path.splitext(rel)[0] + '.txt')
                if not os.path.exists(label_path):
                    flat = os.path.join(lbl_root, os.path.splitext(os.path.basename(rel))[0] + '.txt')
                    label_path = flat if os.path.exists(flat) else ''
                pairs.append((img_path, label_path))
    else:
        if not images_dir or not labels_dir:
            raise ValueError('必须提供 --root，或同时提供 --images_dir 与 --labels_dir')
        if not os.path.isdir(images_dir):
            raise FileNotFoundError('图片目录不存在: %s' % images_dir)
        if not os.path.isdir(labels_dir):
            raise FileNotFoundError('标注目录不存在: %s' % labels_dir)
        for img_path in _list_images(images_dir):
            rel = os.path.relpath(img_path, images_dir)
            label_path = os.path.join(labels_dir, os.path.splitext(rel)[0] + '.txt')
            if not os.path.exists(label_path):
                flat = os.path.join(labels_dir, os.path.splitext(os.path.basename(rel))[0] + '.txt')
                label_path = flat if os.path.exists(flat) else ''
            pairs.append((img_path, label_path))
    if not pairs:
        raise ValueError('未发现任何待评估图片（支持 %s）' % ','.join(IMAGE_EXTS))
    return pairs


def load_yolo_labels(label_path, img_w=None, img_h=None):
    """读取 YOLO 标注（cls cx cy w h 归一化）。给出宽高时返回像素 xyxy，否则返回归一化 xyxy。"""
    if not label_path or not os.path.exists(label_path):
        return []
    labels = []
    with open(label_path, encoding='utf-8') as f:
        for line_no, line in enumerate(f, 1):
            text = line.strip()
            if not text or text.startswith('#'):
                continue
            parts = text.split()
            if len(parts) < 5:
                raise ValueError('%s 第 %d 行标注列数不足 5: %r' % (label_path, line_no, text))
            cls_id = int(float(parts[0]))
            cx, cy, bw, bh = (float(v) for v in parts[1:5])
            if img_w and img_h:
                x1 = (cx - bw / 2.0) * img_w
                y1 = (cy - bh / 2.0) * img_h
                x2 = (cx + bw / 2.0) * img_w
                y2 = (cy + bh / 2.0) * img_h
            else:
                x1, y1, x2, y2 = cx - bw / 2.0, cy - bh / 2.0, cx + bw / 2.0, cy + bh / 2.0
            labels.append({'cls': cls_id, 'xyxy': [x1, y1, x2, y2]})
    return labels


def box_iou(box_a, box_b):
    """两个 xyxy 框的 IoU。"""
    ax1, ay1, ax2, ay2 = box_a
    bx1, by1, bx2, by2 = box_b
    inter_w = max(0.0, min(ax2, bx2) - max(ax1, bx1))
    inter_h = max(0.0, min(ay2, by2) - max(ay1, by1))
    inter = inter_w * inter_h
    area_a = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    area_b = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
    union = area_a + area_b - inter
    if union <= 0:
        return 0.0
    return inter / union


def match_image(preds, gts, iou_thres):
    """单图贪心匹配：按置信度降序，同类且未占用 GT 中 IoU 最大者判 TP。"""
    matched_gt = [False] * len(gts)
    results = []
    for pred in sorted(preds, key=lambda p: p['conf'], reverse=True):
        best_iou, best_idx = 0.0, -1
        for idx, gt in enumerate(gts):
            if matched_gt[idx] or gt['cls'] != pred['cls']:
                continue
            iou = box_iou(pred['xyxy'], gt['xyxy'])
            if iou > best_iou:
                best_iou, best_idx = iou, idx
        if best_idx >= 0 and best_iou >= iou_thres:
            matched_gt[best_idx] = True
            is_tp = 1
        else:
            is_tp = 0
        results.append({'cls': pred['cls'], 'conf': pred['conf'], 'tp': is_tp})
    return results


def compute_ap(recall, precision):
    """VOC 2010+ all-point 插值 AP。recall/precision 为按置信度排序的累计序列。"""
    if not recall:
        return 0.0
    mrec = [0.0] + list(recall) + [1.0]
    mpre = [0.0] + list(precision) + [0.0]
    for i in range(len(mpre) - 2, -1, -1):
        if mpre[i + 1] > mpre[i]:
            mpre[i] = mpre[i + 1]
    ap = 0.0
    for i in range(len(mrec) - 1):
        if mrec[i + 1] != mrec[i]:
            ap += (mrec[i + 1] - mrec[i]) * mpre[i + 1]
    return ap


def image_size(image_path):
    """读取图片宽高（PIL 惰性导入）。"""
    from PIL import Image
    with Image.open(image_path) as img:
        return img.size


def format_ultralytics_result(result):
    """Ultralytics Results → [{'cls','conf','xyxy'}] 列表。"""
    preds = []
    if result is None or getattr(result, 'boxes', None) is None:
        return preds
    boxes = result.boxes
    cls_list = boxes.cls.tolist() if boxes.cls is not None else []
    conf_list = boxes.conf.tolist() if boxes.conf is not None else []
    xyxy = boxes.xyxy.tolist() if boxes.xyxy is not None else []
    for cls_id, conf, box in zip(cls_list, conf_list, xyxy):
        preds.append({'cls': int(cls_id), 'conf': float(conf), 'xyxy': [float(v) for v in box]})
    return preds


def evaluate_pairs(pairs, predict_fn, conf_thres=0.25, iou_thres=0.5, size_fn=None):
    """对 (图片, 标注) 列表逐图评估。predict_fn(image_path) 返回 [{'cls','conf','xyxy'}]。"""
    size_fn = size_fn or image_size
    det_by_class = {}
    gt_by_class = {}
    tp_total = fp_total = total_gt = total_pred = 0
    for img_path, label_path in pairs:
        width, height = size_fn(img_path)
        gts = load_yolo_labels(label_path, width, height)
        preds = [p for p in predict_fn(img_path) if p['conf'] >= conf_thres]
        for gt in gts:
            gt_by_class[gt['cls']] = gt_by_class.get(gt['cls'], 0) + 1
        total_gt += len(gts)
        total_pred += len(preds)
        for row in match_image(preds, gts, iou_thres):
            det_by_class.setdefault(row['cls'], []).append(row)
            if row['tp']:
                tp_total += 1
            else:
                fp_total += 1

    classes = sorted(set(gt_by_class) | set(det_by_class))
    per_class = {}
    aps = []
    for cls_id in classes:
        rows = sorted(det_by_class.get(cls_id, []), key=lambda r: r['conf'], reverse=True)
        num_gt = gt_by_class.get(cls_id, 0)
        tp_cum = fp_cum = 0
        recalls, precisions = [], []
        for row in rows:
            if row['tp']:
                tp_cum += 1
            else:
                fp_cum += 1
            if num_gt > 0:
                recalls.append(tp_cum / float(num_gt))
                precisions.append(tp_cum / float(tp_cum + fp_cum))
        ap = compute_ap(recalls, precisions) if num_gt > 0 else 0.0
        if num_gt > 0:
            aps.append(ap)
        cls_tp = sum(1 for r in rows if r['tp'])
        cls_pred = len(rows)
        precision = cls_tp / float(cls_pred) if cls_pred else 0.0
        recall = cls_tp / float(num_gt) if num_gt else 0.0
        f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
        per_class[str(cls_id)] = {
            'ap': round(ap, 6), 'num_gt': num_gt, 'num_pred': cls_pred,
            'tp': cls_tp, 'fp': cls_pred - cls_tp,
            'precision': round(precision, 6), 'recall': round(recall, 6), 'f1': round(f1, 6),
        }

    precision_total = tp_total / float(total_pred) if total_pred else 0.0
    recall_total = tp_total / float(total_gt) if total_gt else 0.0
    f1_total = (2 * precision_total * recall_total / (precision_total + recall_total)
                if (precision_total + recall_total) else 0.0)
    return {
        'mAP@IoU': round(sum(aps) / len(aps), 6) if aps else 0.0,
        'iou_thres': iou_thres,
        'conf_thres': conf_thres,
        'precision': round(precision_total, 6),
        'recall': round(recall_total, 6),
        'f1': round(f1_total, 6),
        'num_images': len(pairs),
        'num_gt': total_gt,
        'num_pred': total_pred,
        'per_class': per_class,
    }


def _write_chart(results, chart_path):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    per_class = results['per_class']
    names = sorted(per_class, key=lambda k: int(k))
    values = [per_class[k]['ap'] for k in names]
    fig, ax = plt.subplots(figsize=(max(6, len(names)), 4))
    ax.bar([str(n) for n in names], values)
    ax.set_xlabel('class id')
    ax.set_ylabel('AP')
    ax.set_title('mAP@%.2f = %.4f' % (results['iou_thres'], results['mAP@IoU']))
    fig.tight_layout()
    fig.savefig(chart_path)
    plt.close(fig)


def write_outputs(results, output_dir):
    """写 evaluation_results.csv/json + 图表；返回图表路径（可能为空）。"""
    os.makedirs(output_dir, exist_ok=True)
    csv_path = os.path.join(output_dir, 'evaluation_results.csv')
    with open(csv_path, 'w', encoding='utf-8', newline='') as f:
        writer = csv.DictWriter(
            f, fieldnames=['class', 'ap', 'num_gt', 'num_pred', 'precision', 'recall', 'f1'])
        writer.writeheader()
        for cls_id in sorted(results['per_class'], key=lambda k: int(k)):
            item = results['per_class'][cls_id]
            writer.writerow({
                'class': cls_id, 'ap': item['ap'], 'num_gt': item['num_gt'],
                'num_pred': item['num_pred'], 'precision': item['precision'],
                'recall': item['recall'], 'f1': item['f1'],
            })
    json_path = os.path.join(output_dir, 'evaluation_results.json')
    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    chart_path = os.path.join(output_dir, 'evaluation_charts.png')
    _write_chart(results, chart_path)
    return chart_path


def write_metric(results, chart_path='', metric_path=None):
    target = metric_path or os.environ.get('EVAL_METRIC_PATH', '/metric.json')
    parent = os.path.dirname(target)
    if parent:
        os.makedirs(parent, exist_ok=True)
    metric = {
        'metric_type': 'image' if chart_path else 'json',
        'describe': 'yolo26 评估指标',
        'image': chart_path,
        'mAP@IoU': results['mAP@IoU'],
        'precision': results['precision'],
        'recall': results['recall'],
        'f1': results['f1'],
    }
    with open(target, 'w', encoding='utf-8') as f:
        json.dump(metric, f, ensure_ascii=False, indent=2)
    return metric


def make_predictor(model, imgsz, conf_thres):
    """用 Ultralytics 模型构造 predict_fn。"""
    def predict_fn(image_path):
        outputs = model.predict(source=image_path, imgsz=imgsz, conf=conf_thres, verbose=False)
        if not outputs:
            return []
        return format_ultralytics_result(outputs[0])
    return predict_fn


def main(argv=None, model_loader=None, metric_path=None, size_fn=None):
    args = build_parser().parse_args(argv)
    if not (0 < args.conf_thres <= 1):
        raise ValueError('--conf_thres 必须在 (0,1] 内，当前: %s' % args.conf_thres)
    if not (0 < args.iou_thres <= 1):
        raise ValueError('--iou_thres 必须在 (0,1] 内，当前: %s' % args.iou_thres)
    pairs = discover_dataset(args.root, args.images_dir, args.labels_dir)
    if model_loader is None:
        if not os.path.exists(args.model):
            raise FileNotFoundError('模型文件不存在: %s' % args.model)
        from ultralytics import YOLO
        model = YOLO(args.model)
    else:
        model = model_loader(args.model)
    results = evaluate_pairs(pairs, make_predictor(model, args.imgsz, args.conf_thres),
                             conf_thres=args.conf_thres, iou_thres=args.iou_thres,
                             size_fn=size_fn)
    chart_path = ''
    if args.output:
        chart_path = write_outputs(results, args.output)
    write_metric(results, chart_path, metric_path)
    print('mAP@IoU=%.4f precision=%.4f recall=%.4f f1=%.4f'
          % (results['mAP@IoU'], results['precision'], results['recall'], results['f1']))
    return 0


if __name__ == '__main__':
    sys.exit(main())
