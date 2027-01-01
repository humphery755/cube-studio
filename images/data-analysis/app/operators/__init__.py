"""数据分析算子注册表：key（= dag 节点 template）→ (ctx, upstream, **params) 函数。

分组：ingest / row_ops / col_ops / agg_join / window_ops / feature / ml /
control / platform / result / custom，共 47 个算子，与平台视图
myapp/views/view_etl_pipeline_data_analysis.py 的 UI 模板一一对应。
"""
from . import agg_join, col_ops, control, custom, feature, ingest, ml, platform, result, row_ops, window_ops

OPERATOR_REGISTRY = {
    # ingest（8）
    'csv_read': ingest.csv_read,
    'excel_read': ingest.excel_read,
    'json_read': ingest.json_read,
    'parquet_read': ingest.parquet_read,
    'mysql_query': ingest.mysql_query,
    'postgres_query': ingest.postgres_query,
    'hive_query': ingest.hive_query,
    'http_api_fetch': ingest.http_api_fetch,
    # row_ops（7）
    'filter_rows': row_ops.filter_rows,
    'sample_rows': row_ops.sample_rows,
    'drop_duplicates': row_ops.drop_duplicates,
    'sort_rows': row_ops.sort_rows,
    'limit_rows': row_ops.limit_rows,
    'drop_null_rows': row_ops.drop_null_rows,
    'explode_column': row_ops.explode_column,
    # col_ops（7）
    'select_columns': col_ops.select_columns,
    'drop_columns': col_ops.drop_columns,
    'rename_columns': col_ops.rename_columns,
    'add_column': col_ops.add_column,
    'cast_types': col_ops.cast_types,
    'fill_missing': col_ops.fill_missing,
    'string_transform': col_ops.string_transform,
    # agg_join（6）
    'group_aggregate': agg_join.group_aggregate,
    'pivot_table': agg_join.pivot_table,
    'join_tables': agg_join.join_tables,
    'union_tables': agg_join.union_tables,
    'melt_table': agg_join.melt_table,
    'crosstab_table': agg_join.crosstab_table,
    # window_ops（4）
    'window_rank': window_ops.window_rank,
    'window_cumsum': window_ops.window_cumsum,
    'window_lag_lead': window_ops.window_lag_lead,
    'window_rolling_mean': window_ops.window_rolling_mean,
    # feature（4）
    'one_hot_encode': feature.one_hot_encode,
    'label_encode': feature.label_encode,
    'discretize_bins': feature.discretize_bins,
    'standard_scale': feature.standard_scale,
    # ml（4）
    'train_test_split': ml.train_test_split,
    'linear_regression': ml.linear_regression,
    'random_forest_classifier': ml.random_forest_classifier,
    'kmeans_cluster': ml.kmeans_cluster,
    # control（3）
    'branch_filter': control.branch_filter,
    'assert_rows': control.assert_rows,
    'wait_delay': control.wait_delay,
    # platform（2）
    'platform_dataset_read': platform.platform_dataset_read,
    'platform_dataset_write': platform.platform_dataset_write,
    # result（1）
    'result_alert': result.result_alert,
    # custom（1）
    'custom_python': custom.custom_python,
}

OPERATOR_GROUPS = {
    'ingest': ['csv_read', 'excel_read', 'json_read', 'parquet_read',
               'mysql_query', 'postgres_query', 'hive_query', 'http_api_fetch'],
    'row_ops': ['filter_rows', 'sample_rows', 'drop_duplicates', 'sort_rows',
                'limit_rows', 'drop_null_rows', 'explode_column'],
    'col_ops': ['select_columns', 'drop_columns', 'rename_columns', 'add_column',
                'cast_types', 'fill_missing', 'string_transform'],
    'agg_join': ['group_aggregate', 'pivot_table', 'join_tables', 'union_tables',
                 'melt_table', 'crosstab_table'],
    'window_ops': ['window_rank', 'window_cumsum', 'window_lag_lead', 'window_rolling_mean'],
    'feature': ['one_hot_encode', 'label_encode', 'discretize_bins', 'standard_scale'],
    'ml': ['train_test_split', 'linear_regression', 'random_forest_classifier', 'kmeans_cluster'],
    'control': ['branch_filter', 'assert_rows', 'wait_delay'],
    'platform': ['platform_dataset_read', 'platform_dataset_write'],
    'result': ['result_alert'],
    'custom': ['custom_python'],
}


def get_operator(name):
    if name not in OPERATOR_REGISTRY:
        raise ValueError('未知算子: %s' % name)
    return OPERATOR_REGISTRY[name]
