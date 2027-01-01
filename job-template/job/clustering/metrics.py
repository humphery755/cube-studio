"""模型评估指标（回归/分类用纯 numpy 计算；聚类指标复用 sklearn，按需延迟导入）"""
import numpy as np


def regression_metrics(y_true, y_pred):
    y_true = np.asarray(y_true, dtype=float)
    y_pred = np.asarray(y_pred, dtype=float)
    if y_true.shape != y_pred.shape:
        raise ValueError('y_true 与 y_pred 长度不一致: %s vs %s' % (y_true.shape, y_pred.shape))
    if y_true.size == 0:
        raise ValueError('评估数据为空')
    diff = y_true - y_pred
    ss_res = float(np.sum(diff ** 2))
    ss_tot = float(np.sum((y_true - y_true.mean()) ** 2))
    if ss_tot > 0:
        r2 = 1.0 - ss_res / ss_tot
    else:
        r2 = 1.0 if ss_res == 0 else 0.0
    return {'mae': float(np.mean(np.abs(diff))),
            'rmse': float(np.sqrt(np.mean(diff ** 2))),
            'r2': float(r2)}


def classification_metrics(y_true, y_pred):
    y_true = np.asarray(y_true)
    y_pred = np.asarray(y_pred)
    if y_true.shape != y_pred.shape:
        raise ValueError('y_true 与 y_pred 长度不一致: %s vs %s' % (y_true.shape, y_pred.shape))
    if y_true.size == 0:
        raise ValueError('评估数据为空')
    classes = sorted(set(y_true.tolist()) | set(y_pred.tolist()), key=str)
    index = {c: i for i, c in enumerate(classes)}
    cm = np.zeros((len(classes), len(classes)), dtype=int)
    for t, p in zip(y_true.tolist(), y_pred.tolist()):
        cm[index[t], index[p]] += 1
    precisions, recalls, f1s = [], [], []
    for i in range(len(classes)):
        tp = float(cm[i, i])
        fp = float(cm[:, i].sum() - cm[i, i])
        fn = float(cm[i, :].sum() - cm[i, i])
        precision = tp / (tp + fp) if tp + fp > 0 else 0.0
        recall = tp / (tp + fn) if tp + fn > 0 else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall > 0 else 0.0
        precisions.append(precision)
        recalls.append(recall)
        f1s.append(f1)
    return {
        'accuracy': float(np.trace(cm)) / float(cm.sum()),
        'precision': float(np.mean(precisions)),
        'recall': float(np.mean(recalls)),
        'f1': float(np.mean(f1s)),
        'labels': [str(c) for c in classes],
        'confusion_matrix': cm.tolist(),
    }


def clustering_metrics(X, labels, model=None):
    """聚类指标：簇数、噪声点数、轮廓系数/DB/CH（多于一个簇时），KMeans 附带 inertia"""
    from sklearn import metrics as sk
    data = np.asarray(X, dtype=float)
    labels = np.asarray(labels)
    clusters = set(labels.tolist()) - {-1}
    result = {'n_clusters': len(clusters), 'n_noise': int((labels == -1).sum()),
              'silhouette': None, 'davies_bouldin': None, 'calinski_harabasz': None}
    if len(clusters) > 1 and len(clusters) < len(labels):
        result['silhouette'] = float(sk.silhouette_score(data, labels))
        result['davies_bouldin'] = float(sk.davies_bouldin_score(data, labels))
        result['calinski_harabasz'] = float(sk.calinski_harabasz_score(data, labels))
    if model is not None and hasattr(model, 'inertia_'):
        result['inertia'] = float(model.inertia_)
    return result
