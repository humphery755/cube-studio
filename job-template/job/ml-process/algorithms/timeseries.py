"""时间序列算法：ARIMA / AR（statsmodels）

工厂返回模型类，由 launcher 的时序路径按 --order/--lags 构造拟合
（statsmodels 的构造签名与 sklearn estimator 不同，不走统一 pipeline）。
"""
from statsmodels.tsa.ar_model import AutoReg
from statsmodels.tsa.arima.model import ARIMA

from algorithms import register


@register('arima', 'timeseries')
def arima():
    return ARIMA


@register('ar', 'timeseries')
def ar():
    return AutoReg
