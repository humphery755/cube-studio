"""树类算法：决策树 / 随机森林 / 随机森林回归 / GBDT / AdaBoost"""
from sklearn.ensemble import AdaBoostClassifier, GradientBoostingClassifier, RandomForestClassifier, RandomForestRegressor
from sklearn.tree import DecisionTreeClassifier

from algorithms import register


@register('decision_tree', 'classification')
def decision_tree():
    return DecisionTreeClassifier(random_state=42)


@register('random_forest', 'classification')
def random_forest():
    return RandomForestClassifier(n_estimators=100, random_state=42)


@register('random_forest_regression', 'regression')
def random_forest_regression():
    return RandomForestRegressor(n_estimators=100, random_state=42)


@register('gbdt', 'classification')
def gbdt():
    return GradientBoostingClassifier(random_state=42)


@register('adaboost', 'classification')
def adaboost():
    return AdaBoostClassifier(random_state=42)
