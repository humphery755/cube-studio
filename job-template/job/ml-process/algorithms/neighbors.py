"""近邻与聚类算法：KNN 分类 / KMeans 聚类"""
from sklearn.cluster import KMeans
from sklearn.neighbors import KNeighborsClassifier

from algorithms import register


@register('knn', 'classification')
def knn():
    return KNeighborsClassifier()


@register('kmeans', 'clustering')
def kmeans():
    # 簇数默认 8，与 sklearn 保持一致；需要指定簇数时经 search/自定义参数扩展
    return KMeans(n_clusters=8, n_init=10, random_state=42)
