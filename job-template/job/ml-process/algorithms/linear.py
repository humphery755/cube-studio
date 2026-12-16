"""线性与朴素贝叶斯类算法"""
from sklearn.linear_model import LogisticRegression
from sklearn.naive_bayes import GaussianNB

from algorithms import register


@register('lr', 'classification')
def lr():
    return LogisticRegression(max_iter=1000)


@register('bayesian', 'classification')
def bayesian():
    return GaussianNB()
