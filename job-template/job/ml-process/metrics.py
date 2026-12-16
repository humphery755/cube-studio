"""模型评估指标：分类 / 回归 / 聚类"""
import numpy as np
from sklearn import metrics as sk


def classification_metrics(y_true, y_pred, average='binary', pos_label=1):
    return {
        'accuracy': float(sk.accuracy_score(y_true, y_pred)),
        'precision': float(sk.precision_score(y_true, y_pred, average=average, pos_label=pos_label, zero_division=0)),
        'recall': float(sk.recall_score(y_true, y_pred, average=average, pos_label=pos_label, zero_division=0)),
        'f1': float(sk.f1_score(y_true, y_pred, average=average, pos_label=pos_label, zero_division=0)),
        'confusion_matrix': sk.confusion_matrix(y_true, y_pred).tolist(),
    }


def regression_metrics(y_true, y_pred):
    return {
        'mae': float(sk.mean_absolute_error(y_true, y_pred)),
        'rmse': float(np.sqrt(sk.mean_squared_error(y_true, y_pred))),
        'r2': float(sk.r2_score(y_true, y_pred)),
    }


def clustering_metrics(X, labels):
    """聚类指标：轮廓系数 + 簇内平方和（各点到所属簇中心的距离平方和）"""
    data = np.asarray(X, dtype=float)
    labels = np.asarray(labels)
    inertia = 0.0
    for label in set(labels):
        points = data[labels == label]
        inertia += float(((points - points.mean(axis=0)) ** 2).sum())
    return {
        'silhouette': float(sk.silhouette_score(data, labels)) if len(set(labels)) > 1 else None,
        'inertia': inertia,
    }
