# -*- coding: utf-8 -*-
"""MCMC 贝叶斯线性回归（emcee，MIT，薄封装）

模型：y = X·coef + intercept + eps, eps ~ N(0, sigma^2)；
先验：coef/intercept ~ N(0, prior_std^2)，log_sigma 在 [-10, 10] 上均匀。
emcee 仿射不变集合采样器采样后验，保存后验均值/标准差；预测用后验均值点估计。
"""
import math

from metrics import regression_metrics
from table_io import ensure_parent, read_table, resolve_columns, write_json, write_table


def _supervised(df, label, features):
    if not label:
        raise ValueError('必须提供 --label')
    if label not in df.columns:
        raise ValueError('标签列不存在: %s' % label)
    if features and str(features).strip():
        columns = [c for c in resolve_columns(df, features) if c != label]
        bad = [c for c in columns if df[c].dtype.kind not in 'iuf']
        if bad:
            raise ValueError('MCMC 需要数值特征列，以下列非数值: %s' % ','.join(map(str, bad)))
    else:
        columns = [c for c in resolve_columns(df, None, numeric_only=True) if c != label]
    if not columns:
        raise ValueError('没有可用的数值特征列')
    return columns, label


def _load_bundle(model_path):
    import joblib
    if not model_path:
        raise ValueError('必须提供 --model_path')
    bundle = joblib.load(model_path)
    for key in ('algorithm', 'features', 'label', 'posterior_mean', 'posterior_std'):
        if key not in bundle:
            raise ValueError('模型文件不是 mcmc 算子产出的 bundle（缺字段 %s）: %s' % (key, model_path))
    return bundle


def _predict_scores(bundle, df):
    import numpy as np
    missing = [c for c in bundle['features'] if c not in df.columns]
    if missing:
        raise ValueError('数据缺少模型特征列: %s' % ','.join(map(str, missing)))
    X = df[bundle['features']].to_numpy(dtype=float)
    if not np.all(np.isfinite(X)):
        raise ValueError('预测数据含缺失或非有限值')
    mean = np.asarray(bundle['posterior_mean'], dtype=float)
    coef = mean[:-2]
    intercept = mean[-2]
    return X @ coef + intercept


def train(args):
    import emcee
    import joblib
    import numpy as np
    if not args.train_data:
        raise ValueError('train 模式必须提供 --train_data')
    if not args.model_path:
        raise ValueError('train 模式必须提供 --model_path')
    df = read_table(args.train_data)
    features, label = _supervised(df, args.label, args.features)
    X = df[features].to_numpy(dtype=float)
    y = df[label].to_numpy(dtype=float)
    if not np.all(np.isfinite(X)) or not np.all(np.isfinite(y)):
        raise ValueError('训练数据含缺失或非有限值')
    ndim = len(features) + 2
    if args.n_walkers < 2 * ndim:
        raise ValueError('--n_walkers 至少为 2*ndim=%d（当前 %d）' % (2 * ndim, args.n_walkers))
    if args.n_steps <= args.n_burn_in or args.n_burn_in < 0:
        raise ValueError('--n_steps 必须大于 --n_burn_in（且 --n_burn_in >= 0）')
    if args.prior_std <= 0:
        raise ValueError('--prior_std 必须为正数')
    prior_std = float(args.prior_std)

    def log_prob(theta):
        coef = theta[:-2]
        intercept = theta[-2]
        log_sigma = theta[-1]
        if not (-10.0 < log_sigma < 10.0):
            return -np.inf
        sigma = math.exp(float(log_sigma))
        residual = y - (X @ coef + intercept)
        log_likelihood = -0.5 * float(np.sum((residual / sigma) ** 2)) - len(y) * float(log_sigma)
        log_prior = -0.5 * float(np.sum((coef / prior_std) ** 2)) - 0.5 * (intercept / prior_std) ** 2
        return log_likelihood + log_prior

    rng = np.random.RandomState(args.random_state)
    p0 = rng.normal(scale=0.1, size=(args.n_walkers, ndim))
    p0[:, -1] = 0.0
    sampler = emcee.EnsembleSampler(args.n_walkers, ndim, log_prob)
    sampler.run_mcmc(p0, args.n_steps, progress=False)
    chain = sampler.get_chain(discard=args.n_burn_in, flat=True)
    if chain.shape[0] == 0:
        raise ValueError('有效后验样本为空（--n_steps/--n_burn_in 配置）')
    posterior_mean = chain.mean(axis=0)
    posterior_std = chain.std(axis=0)
    metrics = {
        'n_samples': int(chain.shape[0]),
        'acceptance_fraction': float(np.mean(sampler.acceptance_fraction)),
        'noise_sigma': float(math.exp(float(posterior_mean[-1]))),
    }
    bundle = {
        'algorithm': 'mcmc', 'features': features, 'label': label,
        'posterior_mean': posterior_mean.tolist(), 'posterior_std': posterior_std.tolist(),
    }
    train_scores = _predict_scores(bundle, df)
    metrics.update(regression_metrics(y, train_scores))
    bundle['metrics'] = metrics
    ensure_parent(args.model_path)
    joblib.dump(bundle, args.model_path)
    if args.metrics_path:
        write_json(metrics, args.metrics_path)
    return bundle


def predict(args):
    if not args.test_data:
        raise ValueError('predict 模式必须提供 --test_data')
    if not args.output:
        raise ValueError('predict 模式必须提供 --output')
    bundle = _load_bundle(args.model_path)
    df = read_table(args.test_data)
    result = df.copy()
    result['prediction'] = _predict_scores(bundle, df).tolist()
    write_table(result, args.output)


def evaluate(args):
    if not args.test_data:
        raise ValueError('evaluate 模式必须提供 --test_data')
    if not args.metrics_path:
        raise ValueError('evaluate 模式必须提供 --metrics_path')
    bundle = _load_bundle(args.model_path)
    df = read_table(args.test_data)
    label = bundle.get('label') or args.label
    if not label or label not in df.columns:
        raise ValueError('evaluate 模式需要数据中包含标签列（--label）')
    y_true = df[label].to_numpy(dtype=float)
    if not (y_true == y_true).all():
        raise ValueError('标签列含缺失值（NaN）')
    metrics = regression_metrics(y_true, _predict_scores(bundle, df))
    write_json(metrics, args.metrics_path)
    return metrics
