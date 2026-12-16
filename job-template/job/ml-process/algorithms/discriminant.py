"""判别分析类算法：LDA"""
from sklearn.discriminant_analysis import LinearDiscriminantAnalysis

from algorithms import register


@register('lda', 'classification')
def lda():
    return LinearDiscriminantAnalysis()
