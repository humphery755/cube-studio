"""特征变换算子：数据变换、标准化/归一化、离散化、特征组合、降维、hadamard 乘积"""
import numpy as np
import pandas as pd
from scipy import fft, stats
from sklearn.cluster import KMeans
from sklearn.decomposition import PCA
from sklearn.feature_selection import SelectKBest, chi2
from sklearn.preprocessing import MaxAbsScaler, MinMaxScaler, PolynomialFeatures, StandardScaler

from processors import register, single_input
from table_io import resolve_columns

# function 变换允许的 numpy 函数白名单（算子面向表格数据，不接受任意表达式）
_NUMPY_FUNCTIONS = {'log': np.log, 'sqrt': np.sqrt, 'abs': np.abs, 'exp': np.exp}


@register('data_tranform')
def data_tranform(args, dfs):
    """数据变换：boxcox/binarize/dtype/function/ma/polynomial/dct"""
    df = single_input(dfs, 'data_tranform').copy()
    method = args.method
    if not method:
        raise ValueError('data_tranform 必须提供 --method')
    columns = resolve_columns(df, args.columns, numeric_only=True)
    if not columns:
        raise ValueError('没有可变换的数值列')

    if method == 'boxcox':
        for col in columns:
            if (df[col] <= 0).any():
                raise ValueError('boxcox 要求列 %s 的取值全部为正数' % col)
            df[col] = stats.boxcox(df[col])[0]
    elif method == 'binarize':
        threshold = 0.0 if args.threshold is None else args.threshold
        for col in columns:
            df[col] = (df[col] > threshold).astype(int)
    elif method == 'dtype':
        if not args.dtype:
            raise ValueError('dtype 变换必须提供 --dtype')
        # 未指定列时 dtype 变换作用于全部列（类型转换是列级语义，不限数值列）
        targets = columns if args.columns else list(df.columns)
        for col in targets:
            df[col] = df[col].astype(args.dtype)
    elif method == 'function':
        if not args.func or args.func not in _NUMPY_FUNCTIONS:
            raise ValueError('--func 只支持 %s，当前: %s' % (','.join(_NUMPY_FUNCTIONS), args.func))
        for col in columns:
            df[col] = _NUMPY_FUNCTIONS[args.func](df[col].astype(float))
    elif method == 'ma':
        window = 3 if args.window is None else args.window
        if window < 1:
            raise ValueError('--window 必须 >= 1')
        for col in columns:
            df[col] = df[col].rolling(window=window).mean()
    elif method == 'polynomial':
        degree = 2 if args.degree is None else args.degree
        poly = PolynomialFeatures(degree=degree, include_bias=False)
        values = poly.fit_transform(df[columns])
        names = poly.get_feature_names_out(columns)
        df = pd.concat([df.drop(columns=columns).reset_index(drop=True),
                        pd.DataFrame(values, columns=names)], axis=1)
    elif method == 'dct':
        # DCT 变换（scipy.fft）：type 1-4，正/逆变换；norm 正逆一致才可往返还原
        dct_type = 2 if args.dct_type is None else args.dct_type
        if dct_type not in (1, 2, 3, 4):
            raise ValueError('--dct_type 只支持 1-4，当前: %s' % dct_type)
        norm = None if args.norm == 'none' else 'ortho'
        op = fft.idct if args.inverse else fft.dct
        for col in columns:
            df[col] = op(df[col].astype(float), type=dct_type, norm=norm)
    else:
        raise ValueError('--method 只支持 boxcox/binarize/dtype/function/ma/polynomial/dct，当前: %s' % method)
    return {'output.csv': df}


@register('standardize_normalize')
def standardize_normalize(args, dfs):
    df = single_input(dfs, 'standardize_normalize').copy()
    method = args.method or 'z_score'
    columns = resolve_columns(df, args.columns, numeric_only=True)
    if not columns:
        raise ValueError('没有可标准化的数值列')
    scalers = {
        'z_score': StandardScaler,
        'min_max': MinMaxScaler,
        'max_abs': MaxAbsScaler,
    }
    if method not in scalers:
        raise ValueError('--method 只支持 z_score/min_max/max_abs，当前: %s' % method)
    df[columns] = scalers[method]().fit_transform(df[columns])
    return {'output.csv': df}


@register('discretization')
def discretization(args, dfs):
    df = single_input(dfs, 'discretization').copy()
    method = args.method or 'equal_width'
    n_bins = 5 if args.n_bins is None else args.n_bins
    if n_bins < 2:
        raise ValueError('--n_bins 必须 >= 2')
    columns = resolve_columns(df, args.columns, numeric_only=True)
    if not columns:
        raise ValueError('没有可离散化的数值列')

    if method == 'equal_width':
        for col in columns:
            df[col] = pd.cut(df[col], bins=n_bins, labels=False, duplicates='drop')
    elif method == 'equal_freq':
        for col in columns:
            df[col] = pd.qcut(df[col].rank(method='first'), q=n_bins, labels=False, duplicates='drop')
    elif method == 'cluster':
        kmeans = KMeans(n_clusters=n_bins, n_init=10, random_state=args.random_state or 42)
        for col in columns:
            df[col] = kmeans.fit_predict(df[[col]])
    else:
        raise ValueError('--method 只支持 equal_width/equal_freq/cluster，当前: %s' % method)
    return {'output.csv': df}


@register('feature_combine')
def feature_combine(args, dfs):
    """特征组合：--expressions 形如 `新列=A*B,新列2=C-D`（pandas eval 求值）"""
    df = single_input(dfs, 'feature_combine').copy()
    if not args.expressions or not str(args.expressions).strip():
        raise ValueError('feature_combine 必须提供 --expressions')
    for pair in str(args.expressions).split(','):
        pair = pair.strip()
        if '=' not in pair:
            raise ValueError('表达式必须形如 新列=计算式，当前: %s' % pair)
        try:
            df.eval(pair, inplace=True)
        except Exception as e:
            raise ValueError('表达式无法执行: %s（%s）' % (pair, e)) from e
    return {'output.csv': df}


@register('pca')
def pca(args, dfs):
    df = single_input(dfs, 'pca')
    columns = resolve_columns(df, args.columns, numeric_only=True)
    if not columns:
        raise ValueError('没有可用于降维的数值列')
    n_components = 2 if args.n_components is None else args.n_components
    reducer = PCA(n_components=n_components, whiten=bool(args.whiten))
    values = reducer.fit_transform(df[columns].fillna(0))
    result = pd.DataFrame(values, columns=['PC%d' % (i + 1) for i in range(values.shape[1])])
    return {'output.csv': result}


@register('dimension_reduction')
def dimension_reduction(args, dfs):
    df = single_input(dfs, 'dimension_reduction')
    method = args.method or 'pca'
    n_components = 2 if args.n_components is None else args.n_components
    # 特征集必须排除标签列（否则有监督选择会把标签自身选出来）
    columns = [c for c in resolve_columns(df, args.columns, numeric_only=True)
               if c != args.label]
    if not columns:
        raise ValueError('没有可用于降维的数值列')

    if method == 'pca':
        # 不复用 pca(args)：那里按 args.columns 重解析会带上标签列（目标泄漏）
        reducer = PCA(n_components=n_components, whiten=bool(args.whiten))
        values = reducer.fit_transform(df[columns].fillna(0))
        result = pd.DataFrame(values, columns=['PC%d' % (i + 1) for i in range(values.shape[1])])
    elif method == 'chi2':
        if not args.label:
            raise ValueError('chi2 降维必须提供 --label（卡方检验需要有监督标签）')
        if args.label not in df.columns:
            raise ValueError('标签列不存在: %s' % args.label)
        features = df[columns].fillna(0)
        if (features < 0).any().any():
            negative = [c for c in columns if (features[c] < 0).any()]
            raise ValueError('chi2 要求特征取值非负，含负值的列: %s' % ','.join(map(str, negative)))
        selector = SelectKBest(chi2, k=min(n_components, len(columns)))
        selector.fit(features, df[args.label])
        selected = [c for c, kept in zip(columns, selector.get_support()) if kept]
        result = df[selected].reset_index(drop=True)
    else:
        raise ValueError('--method 只支持 pca/chi2，当前: %s' % method)
    return {'output.csv': result}


@register('hadamard_multiply')
def hadamard_multiply(args, dfs):
    """两个输入文件数值列的逐元素（hadamard）乘积，按位置对齐"""
    if len(dfs) != 2:
        raise ValueError('hadamard_multiply 需要恰好两个输入文件，当前收到 %d 个' % len(dfs))
    left, right = dfs
    left_numeric = left.select_dtypes(include='number').reset_index(drop=True)
    right_numeric = right.select_dtypes(include='number').reset_index(drop=True)
    if left_numeric.shape != right_numeric.shape:
        raise ValueError('两个输入的数值列形状不一致: %s vs %s（hadamard 乘积要求同形状）' % (
            left_numeric.shape, right_numeric.shape))
    # 按位置对齐相乘（两表列名可以不同），结果沿用左表列名
    product = pd.DataFrame(
        left_numeric.values * right_numeric.values,
        columns=left_numeric.columns,
    )
    return {'output.csv': product}
