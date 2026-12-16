"""提升类算法：LightGBM / CatBoost（xgboost 已有独立算子目录，此处不重复实现）"""
from catboost import CatBoostClassifier
from lightgbm import LGBMClassifier

from algorithms import register


@register('lightgbm', 'classification')
def lightgbm():
    return LGBMClassifier(verbosity=-1, random_state=42)


@register('catboost', 'classification')
def catboost():
    return CatBoostClassifier(verbose=0, random_seed=42)
