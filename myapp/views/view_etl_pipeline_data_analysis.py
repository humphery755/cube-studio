"""CubeStudio 内置数据分析引擎（workflow=data_analysis）—— 47 个数据分析算子模板。

完整算子清单（key / 中文名 / 分组 / 依赖 OSS / 参数）：
分组 ingest（8）：
  csv_read / 读取CSV文件 / DuckDB / path, delimiter, header
  excel_read / 读取Excel文件 / pandas+openpyxl / path, sheet_name
  json_read / 读取JSON文件 / DuckDB / path
  parquet_read / 读取Parquet文件 / DuckDB / path
  mysql_query / MySQL查询 / SQLAlchemy+pymysql / host, port, user, password, database, sql
  postgres_query / PostgreSQL查询 / SQLAlchemy+psycopg2 / host, port, user, password, database, sql
  hive_query / Hive查询 / pyhive / host, port, username, database, sql
  http_api_fetch / HTTP接口取数 / requests / url, method, headers, params, body, timeout, data_path
分组 row_ops（7）：
  filter_rows / 条件过滤 / pandas / condition
  sample_rows / 随机采样 / pandas / n, frac, seed
  drop_duplicates / 去重 / pandas / subset, keep
  sort_rows / 排序 / pandas / by, ascending
  limit_rows / 取前N行 / pandas / n
  drop_null_rows / 删除空值行 / pandas / subset, how
  explode_column / 展开数组列 / pandas / column
分组 col_ops（7）：
  select_columns / 选择列 / pandas / columns
  drop_columns / 删除列 / pandas / columns
  rename_columns / 重命名列 / pandas / mapping
  add_column / 派生列 / pandas / name, expression
  cast_types / 类型转换 / pandas / column, dtype
  fill_missing / 缺失值填充 / pandas / columns, method, value
  string_transform / 字符串变换 / pandas / column, operation, arg1, arg2
分组 agg_join（6）：
  group_aggregate / 分组聚合 / DuckDB / group_cols, aggregations
  pivot_table / 透视表 / pandas / index, columns, values, aggfunc
  join_tables / 多表关联 / DuckDB / left_col, right_col, join_type, right_node
  union_tables / 纵向合并 / DuckDB / mode
  melt_table / 宽表转长表 / pandas / id_vars, value_vars, var_name, value_name
  crosstab_table / 交叉表 / pandas / index, columns, values, aggfunc
分组 window_ops（4）：
  window_rank / 窗口排名 / DuckDB / partition_by, order_by, method, output_col
  window_cumsum / 累计求和 / DuckDB / value_col, partition_by, order_by, output_col
  window_lag_lead / 前后偏移 / DuckDB / column, direction, offset, partition_by, order_by, output_col
  window_rolling_mean / 滑动平均 / DuckDB / column, window_size, partition_by, order_by, output_col
分组 feature（4）：
  one_hot_encode / 独热编码 / scikit-learn / columns, drop_first
  label_encode / 标签编码 / scikit-learn / columns
  discretize_bins / 连续值分箱 / scikit-learn / column, n_bins, strategy, output_col
  standard_scale / 标准化 / scikit-learn / columns
分组 ml（4）：
  train_test_split / 数据集切分 / scikit-learn / test_size, random_state
  linear_regression / 线性回归 / scikit-learn / target, features, fit_intercept
  random_forest_classifier / 随机森林分类 / scikit-learn / target, features, n_estimators, max_depth, random_state
  kmeans_cluster / KMeans聚类 / scikit-learn / columns, n_clusters, random_state, output_col
分组 control（3）：
  branch_filter / 条件分流 / pandas / condition, output
  assert_rows / 行数断言 / 标准库 / min_rows, max_rows
  wait_delay / 延迟等待 / 标准库 / seconds
分组 platform（2）：
  platform_dataset_read / 读取平台数据集 / DuckDB / path, format, delimiter
  platform_dataset_write / 写出平台数据集 / pandas / path, format
分组 result（1）：
  result_alert / 结果告警 / 标准库 / level, message, user, task_id
分组 custom（1）：
  custom_python / 自定义Python脚本 / 标准库 / code

合计 47 个算子。运行端实现位于 images/data-analysis/app/operators/（注册表 OPERATOR_REGISTRY）。
成熟开源选型：DuckDB（MIT）文件读取/分组聚合/关联/窗口 SQL；pandas（BSD）行/列/透视/变形；
scikit-learn（BSD）特征与机器学习；SQLAlchemy/pyhive 数据库连接；requests HTTP；openpyxl Excel。
"""
import urllib.parse

from flask_babel import gettext as __

from myapp import app
from myapp.utils import k8s_data_analysis

conf = app.config

GROUP_ORDER = [
    'ingest', 'row_ops', 'col_ops', 'agg_join', 'window_ops',
    'feature', 'ml', 'control', 'platform', 'result', 'custom',
]

_ICON_RUN = ('<svg viewBox="0 0 1024 1024" xmlns="http://www.w3.org/2000/svg" width="200" height="200">'
             '<path d="M512 128l384 384-384 384V128z" fill="#225ed2"/></svg>')
_ICON_INSTANCE = ('<svg viewBox="0 0 1024 1024" xmlns="http://www.w3.org/2000/svg" width="200" height="200">'
                  '<path d="M128 128h768v768H128z m64 64v640h640V192z" fill="#225ed2"/></svg>')


def _p(name, label, ptype='str', default='', require=0, describe='', choices=None):
    return {
        'name': name,
        'type': ptype,
        'label': label,
        'default': default,
        'require': require,
        'describe': describe or label,
        'choices': list(choices or []),
    }


OPERATOR_SPECS = [
    # ---------------- ingest（8） ----------------
    {
        'key': 'csv_read', 'group': 'ingest', 'label': '读取CSV文件',
        'describe': '使用 DuckDB read_csv_auto 读取 CSV 文件',
        'params': [
            _p('path', '文件路径', require=1, describe='CSV 文件路径，支持 ${YYYYMMDD} 日期变量'),
            _p('delimiter', '分隔符', default=','),
            _p('header', '是否含表头', default='1', choices=['1', '0']),
        ],
    },
    {
        'key': 'excel_read', 'group': 'ingest', 'label': '读取Excel文件',
        'describe': '使用 pandas + openpyxl 读取 Excel 文件',
        'params': [
            _p('path', '文件路径', require=1, describe='Excel 文件路径'),
            _p('sheet_name', '工作表名称或序号', default='0'),
        ],
    },
    {
        'key': 'json_read', 'group': 'ingest', 'label': '读取JSON文件',
        'describe': '使用 DuckDB read_json_auto 读取 JSON/JSONL 文件',
        'params': [_p('path', '文件路径', require=1, describe='JSON 文件路径')],
    },
    {
        'key': 'parquet_read', 'group': 'ingest', 'label': '读取Parquet文件',
        'describe': '使用 DuckDB read_parquet 读取 Parquet 文件',
        'params': [_p('path', '文件路径', require=1, describe='Parquet 文件路径')],
    },
    {
        'key': 'mysql_query', 'group': 'ingest', 'label': 'MySQL查询',
        'describe': '通过 SQLAlchemy + pymysql 执行 MySQL 查询',
        'params': [
            _p('host', '主机', require=1),
            _p('port', '端口', default='3306'),
            _p('user', '用户名', require=1),
            _p('password', '密码'),
            _p('database', '数据库', require=1),
            _p('sql', '查询SQL', ptype='text', require=1, describe='SELECT 查询语句'),
        ],
    },
    {
        'key': 'postgres_query', 'group': 'ingest', 'label': 'PostgreSQL查询',
        'describe': '通过 SQLAlchemy + psycopg2 执行 PostgreSQL 查询',
        'params': [
            _p('host', '主机', require=1),
            _p('port', '端口', default='5432'),
            _p('user', '用户名', require=1),
            _p('password', '密码'),
            _p('database', '数据库', require=1),
            _p('sql', '查询SQL', ptype='text', require=1, describe='SELECT 查询语句'),
        ],
    },
    {
        'key': 'hive_query', 'group': 'ingest', 'label': 'Hive查询',
        'describe': '通过 pyhive 执行 Hive 查询',
        'params': [
            _p('host', 'HiveServer2主机', require=1),
            _p('port', '端口', default='10000'),
            _p('username', '用户名', default=''),
            _p('database', '数据库', default='default'),
            _p('sql', '查询SQL', ptype='text', require=1),
        ],
    },
    {
        'key': 'http_api_fetch', 'group': 'ingest', 'label': 'HTTP接口取数',
        'describe': '通过 requests 调用 HTTP 接口并把 JSON 转为表格',
        'params': [
            _p('url', '接口地址', require=1),
            _p('method', '请求方法', default='GET', choices=['GET', 'POST', 'PUT', 'PATCH', 'DELETE']),
            _p('headers', '请求头', ptype='text', default='{}'),
            _p('params', 'URL参数', ptype='text', default='{}'),
            _p('body', '请求体', ptype='text', default='{}'),
            _p('timeout', '超时秒数', default='30'),
            _p('data_path', '数据路径', default='', describe='点号分隔的 JSON 路径，如 data.items'),
        ],
    },
    # ---------------- row_ops（7） ----------------
    {
        'key': 'filter_rows', 'group': 'row_ops', 'label': '条件过滤',
        'describe': '使用 pandas query 表达式过滤行',
        'params': [_p('condition', '过滤条件', ptype='text', require=1, describe='pandas query 表达式，如 amount > 100')],
    },
    {
        'key': 'sample_rows', 'group': 'row_ops', 'label': '随机采样',
        'describe': '对行做随机采样（pandas sample）',
        'params': [
            _p('n', '采样行数', default='10'),
            _p('frac', '采样比例', default='', describe='填写后优先按比例采样，取值 (0,1]'),
            _p('seed', '随机种子', default=''),
        ],
    },
    {
        'key': 'drop_duplicates', 'group': 'row_ops', 'label': '去重',
        'describe': '按指定列去重（pandas drop_duplicates）',
        'params': [
            _p('subset', '判重列', default='', describe='逗号分隔，留空对全部列去重'),
            _p('keep', '保留策略', default='first', choices=['first', 'last']),
        ],
    },
    {
        'key': 'sort_rows', 'group': 'row_ops', 'label': '排序',
        'describe': '按指定列排序（pandas sort_values）',
        'params': [
            _p('by', '排序列', require=1, describe='逗号分隔'),
            _p('ascending', '是否升序', default='1', choices=['1', '0'], describe='多列用逗号分隔'),
        ],
    },
    {
        'key': 'limit_rows', 'group': 'row_ops', 'label': '取前N行',
        'describe': '取 DataFrame 前 N 行（pandas head）',
        'params': [_p('n', '行数', default='100')],
    },
    {
        'key': 'drop_null_rows', 'group': 'row_ops', 'label': '删除空值行',
        'describe': '删除含空值的行（pandas dropna）',
        'params': [
            _p('subset', '检查列', default='', describe='逗号分隔，留空检查全部列'),
            _p('how', '判定方式', default='any', choices=['any', 'all']),
        ],
    },
    {
        'key': 'explode_column', 'group': 'row_ops', 'label': '展开数组列',
        'describe': '把数组/列表列展开为多行（pandas explode）',
        'params': [_p('column', '列名', require=1)],
    },
    # ---------------- col_ops（7） ----------------
    {
        'key': 'select_columns', 'group': 'col_ops', 'label': '选择列',
        'describe': '保留指定列', 'params': [_p('columns', '列名', require=1, describe='逗号分隔')],
    },
    {
        'key': 'drop_columns', 'group': 'col_ops', 'label': '删除列',
        'describe': '删除指定列', 'params': [_p('columns', '列名', require=1, describe='逗号分隔')],
    },
    {
        'key': 'rename_columns', 'group': 'col_ops', 'label': '重命名列',
        'describe': '按 JSON 映射重命名列',
        'params': [_p('mapping', '映射关系', ptype='text', require=1, describe='JSON 对象，如 {"old":"new"}')],
    },
    {
        'key': 'add_column', 'group': 'col_ops', 'label': '派生列',
        'describe': '用 pandas eval 表达式新增列',
        'params': [
            _p('name', '新列名', require=1),
            _p('expression', '表达式', require=1, describe='pandas eval 表达式，如 price * qty'),
        ],
    },
    {
        'key': 'cast_types', 'group': 'col_ops', 'label': '类型转换',
        'describe': '转换指定列的数据类型',
        'params': [
            _p('column', '列名', require=1),
            _p('dtype', '目标类型', default='str', choices=['int', 'float', 'str', 'datetime', 'bool']),
        ],
    },
    {
        'key': 'fill_missing', 'group': 'col_ops', 'label': '缺失值填充',
        'describe': '按指定方式填充或删除缺失值',
        'params': [
            _p('columns', '列名', default='', describe='逗号分隔，留空处理全部列'),
            _p('method', '填充方式', default='value', choices=['value', 'ffill', 'bfill', 'mean', 'median', 'drop']),
            _p('value', '填充值', default=''),
        ],
    },
    {
        'key': 'string_transform', 'group': 'col_ops', 'label': '字符串变换',
        'describe': '对字符串列做大小写/去空格/替换/正则/切片等变换',
        'params': [
            _p('column', '列名', require=1),
            _p('operation', '操作', default='lower',
               choices=['lower', 'upper', 'strip', 'replace', 'regex_extract', 'len', 'substr']),
            _p('arg1', '参数1', default='', describe='replace:旧串 / regex_extract:正则 / substr:起始下标'),
            _p('arg2', '参数2', default='', describe='replace:新串 / substr:结束下标'),
        ],
    },
    # ---------------- agg_join（6） ----------------
    {
        'key': 'group_aggregate', 'group': 'agg_join', 'label': '分组聚合',
        'describe': '使用 DuckDB SQL 做分组聚合',
        'params': [
            _p('group_cols', '分组列', require=1, describe='逗号分隔'),
            _p('aggregations', '聚合规则', ptype='text', require=1,
               describe='col:func[:alias],... 或 JSON；func 支持 sum/avg/min/max/count/count_distinct/std/first'),
        ],
    },
    {
        'key': 'pivot_table', 'group': 'agg_join', 'label': '透视表',
        'describe': '使用 pandas pivot_table 生成透视表',
        'params': [
            _p('index', '行维度', require=1, describe='逗号分隔'),
            _p('columns', '列维度', require=1),
            _p('values', '取值列', require=1),
            _p('aggfunc', '聚合函数', default='sum', choices=['sum', 'mean', 'count', 'min', 'max']),
        ],
    },
    {
        'key': 'join_tables', 'group': 'agg_join', 'label': '多表关联',
        'describe': '使用 DuckDB SQL 关联两个上游 DataFrame',
        'params': [
            _p('left_col', '左表关联列', require=1),
            _p('right_col', '右表关联列', require=1),
            _p('join_type', '关联类型', default='inner', choices=['inner', 'left', 'right', 'full']),
            _p('right_node', '右表节点名', default='', describe='留空取除左表外的第一个上游 DataFrame'),
        ],
    },
    {
        'key': 'union_tables', 'group': 'agg_join', 'label': '纵向合并',
        'describe': '使用 DuckDB UNION 合并多个上游 DataFrame',
        'params': [_p('mode', '合并模式', default='all', choices=['all', 'distinct'])],
    },
    {
        'key': 'melt_table', 'group': 'agg_join', 'label': '宽表转长表',
        'describe': '使用 pandas melt 把宽表转成长表',
        'params': [
            _p('id_vars', '保留列', require=1, describe='逗号分隔'),
            _p('value_vars', '融化的值列', default='', describe='逗号分隔，留空为其余全部列'),
            _p('var_name', '变量列名', default='variable'),
            _p('value_name', '值列名', default='value'),
        ],
    },
    {
        'key': 'crosstab_table', 'group': 'agg_join', 'label': '交叉表',
        'describe': '使用 pandas crosstab 生成交叉表',
        'params': [
            _p('index', '行维度', require=1, describe='逗号分隔'),
            _p('columns', '列维度', require=1),
            _p('values', '取值列', default='', describe='留空计数'),
            _p('aggfunc', '聚合函数', default='sum', choices=['sum', 'mean', 'count', 'min', 'max']),
        ],
    },
    # ---------------- window_ops（4） ----------------
    {
        'key': 'window_rank', 'group': 'window_ops', 'label': '窗口排名',
        'describe': '使用 DuckDB 窗口函数生成排名列',
        'params': [
            _p('partition_by', '分区列', default='', describe='逗号分隔'),
            _p('order_by', '排序列', require=1, describe='逗号分隔，可加 asc/desc'),
            _p('method', '排名方式', default='row_number', choices=['row_number', 'rank', 'dense_rank']),
            _p('output_col', '输出列名', default='rn'),
        ],
    },
    {
        'key': 'window_cumsum', 'group': 'window_ops', 'label': '累计求和',
        'describe': '使用 DuckDB SUM OVER 计算累计值',
        'params': [
            _p('value_col', '数值列', require=1),
            _p('partition_by', '分区列', default=''),
            _p('order_by', '排序列', require=1),
            _p('output_col', '输出列名', default='cumsum'),
        ],
    },
    {
        'key': 'window_lag_lead', 'group': 'window_ops', 'label': '前后偏移',
        'describe': '使用 DuckDB LAG/LEAD 获取前后行值',
        'params': [
            _p('column', '取值列', require=1),
            _p('direction', '方向', default='lag', choices=['lag', 'lead']),
            _p('offset', '偏移行数', default='1'),
            _p('partition_by', '分区列', default=''),
            _p('order_by', '排序列', require=1),
            _p('output_col', '输出列名', default=''),
        ],
    },
    {
        'key': 'window_rolling_mean', 'group': 'window_ops', 'label': '滑动平均',
        'describe': '使用 DuckDB AVG OVER 计算滑动平均',
        'params': [
            _p('column', '数值列', require=1),
            _p('window_size', '窗口大小', default='3'),
            _p('partition_by', '分区列', default=''),
            _p('order_by', '排序列', require=1),
            _p('output_col', '输出列名', default='rolling_mean'),
        ],
    },
    # ---------------- feature（4） ----------------
    {
        'key': 'one_hot_encode', 'group': 'feature', 'label': '独热编码',
        'describe': '使用 scikit-learn OneHotEncoder 做独热编码',
        'params': [
            _p('columns', '列名', require=1, describe='逗号分隔'),
            _p('drop_first', '丢弃首列', default='0', choices=['0', '1']),
        ],
    },
    {
        'key': 'label_encode', 'group': 'feature', 'label': '标签编码',
        'describe': '使用 scikit-learn OrdinalEncoder 做标签编码',
        'params': [_p('columns', '列名', require=1, describe='逗号分隔')],
    },
    {
        'key': 'discretize_bins', 'group': 'feature', 'label': '连续值分箱',
        'describe': '使用 scikit-learn KBinsDiscretizer 做分箱',
        'params': [
            _p('column', '数值列', require=1),
            _p('n_bins', '分箱数', default='5'),
            _p('strategy', '分箱策略', default='quantile', choices=['uniform', 'quantile', 'kmeans']),
            _p('output_col', '输出列名', default='', describe='留空为 <column>_bin'),
        ],
    },
    {
        'key': 'standard_scale', 'group': 'feature', 'label': '标准化',
        'describe': '使用 scikit-learn StandardScaler 做标准化',
        'params': [_p('columns', '数值列', default='', describe='逗号分隔，留空为全部数值列')],
    },
    # ---------------- ml（4） ----------------
    {
        'key': 'train_test_split', 'group': 'ml', 'label': '数据集切分',
        'describe': '使用 scikit-learn train_test_split 切分训练/测试集',
        'params': [
            _p('test_size', '测试集比例', default='0.2'),
            _p('random_state', '随机种子', default='42'),
        ],
    },
    {
        'key': 'linear_regression', 'group': 'ml', 'label': '线性回归',
        'describe': '使用 scikit-learn LinearRegression 训练回归模型',
        'params': [
            _p('target', '目标列', require=1),
            _p('features', '特征列', default='', describe='逗号分隔，留空为除目标列外全部数值列'),
            _p('fit_intercept', '拟合截距', default='1', choices=['1', '0']),
        ],
    },
    {
        'key': 'random_forest_classifier', 'group': 'ml', 'label': '随机森林分类',
        'describe': '使用 scikit-learn RandomForestClassifier 训练分类模型',
        'params': [
            _p('target', '目标列', require=1),
            _p('features', '特征列', default='', describe='逗号分隔，留空为除目标列外全部数值列'),
            _p('n_estimators', '树数量', default='100'),
            _p('max_depth', '最大深度', default=''),
            _p('random_state', '随机种子', default='42'),
        ],
    },
    {
        'key': 'kmeans_cluster', 'group': 'ml', 'label': 'KMeans聚类',
        'describe': '使用 scikit-learn KMeans 做聚类并输出簇标签列',
        'params': [
            _p('columns', '聚类特征列', default='', describe='逗号分隔，留空为全部数值列'),
            _p('n_clusters', '簇数量', default='3'),
            _p('random_state', '随机种子', default='42'),
            _p('output_col', '输出列名', default='cluster'),
        ],
    },
    # ---------------- control（3） ----------------
    {
        'key': 'branch_filter', 'group': 'control', 'label': '条件分流',
        'describe': '按条件表达式分流：输出匹配或不匹配的行',
        'params': [
            _p('condition', '条件表达式', ptype='text', require=1, describe='pandas eval 表达式'),
            _p('output', '输出分支', default='matched', choices=['matched', 'unmatched']),
        ],
    },
    {
        'key': 'assert_rows', 'group': 'control', 'label': '行数断言',
        'describe': '校验上游行数范围，不满足时任务失败',
        'params': [
            _p('min_rows', '最小行数', default='1'),
            _p('max_rows', '最大行数', default='', describe='留空不限制'),
        ],
    },
    {
        'key': 'wait_delay', 'group': 'control', 'label': '延迟等待',
        'describe': '等待指定秒数后透传上游数据',
        'params': [_p('seconds', '等待秒数', default='1')],
    },
    # ---------------- platform（2） ----------------
    {
        'key': 'platform_dataset_read', 'group': 'platform', 'label': '读取平台数据集',
        'describe': '读取挂载目录中的数据集文件（csv/json/parquet）',
        'params': [
            _p('path', '文件路径', require=1),
            _p('format', '文件格式', default='csv', choices=['csv', 'parquet', 'json']),
            _p('delimiter', 'CSV分隔符', default=','),
        ],
    },
    {
        'key': 'platform_dataset_write', 'group': 'platform', 'label': '写出平台数据集',
        'describe': '把上游 DataFrame 写出到平台数据集目录',
        'params': [
            _p('path', '输出路径', require=1),
            _p('format', '文件格式', default='csv', choices=['csv', 'parquet', 'json']),
        ],
    },
    # ---------------- result（1） ----------------
    {
        'key': 'result_alert', 'group': 'result', 'label': '结果告警',
        'describe': '向运行目录 alerts.jsonl 写入告警记录',
        'params': [
            _p('level', '告警级别', default='info', choices=['info', 'warn', 'error']),
            _p('message', '告警内容', ptype='text', require=1),
            _p('user', '接收人', default='', describe='逗号分隔'),
            _p('task_id', '关联任务', default=''),
        ],
    },
    # ---------------- custom（1） ----------------
    {
        'key': 'custom_python', 'group': 'custom', 'label': '自定义Python脚本',
        'describe': '执行自定义 Python 代码，脚本通过 upstream/ctx 取值并给 result 赋值',
        'params': [_p('code', 'Python代码', ptype='text', require=1)],
    },
]


def _field(param):
    return {
        'type': param['type'],
        'item_type': 'str' if param['type'] == 'text' else param['type'],
        'label': param['label'],
        'require': param['require'],
        'choice': param['choices'],
        'range': '',
        'default': param['default'],
        'placeholder': '',
        'describe': param['describe'],
        'editable': 1,
    }


def _make_template(spec):
    return {
        'template_name': spec['key'],
        'templte_ui_config': {
            '参数': {param['name']: _field(param) for param in spec['params']},
        },
        'label': __(spec['label']),
        'describe': __(spec['describe']),
        'help_url': conf.get('HELP_URL', {}).get('etl_pipeline', ''),
        'pass_through': {},
    }


def _build_all_template():
    templates = {group: [] for group in GROUP_ORDER}
    for spec in OPERATOR_SPECS:
        templates[spec['group']].append(_make_template(spec))
    return {
        'message': 'success',
        'task_metadata_ui_config': {
            'metadata': {
                'label': {
                    'type': 'str', 'label': __('中文名称'), 'require': 1,
                    'choice': [], 'range': '', 'default': '', 'placeholder': '',
                    'describe': __('任务中文别名'), 'editable': 1, 'addable': 1,
                },
            },
        },
        'templte_common_ui_config': {
            __('任务元数据'): {
                'crontab': {
                    'type': 'str', 'item_type': 'str', 'label': __('调度周期'), 'require': 0,
                    'choice': [], 'range': '', 'default': '1 1 * * *', 'placeholder': '',
                    'describe': __('周期任务的时间设定 * * * * * 一次性任务可不填写'),
                    'editable': 1, 'addable': 0,
                },
                'selfDepend': {
                    'type': 'str', 'item_type': 'str', 'label': __('自依赖判断'), 'require': 1,
                    'choice': [__('自依赖'), __('单实例运行'), __('多实例运行')], 'range': '',
                    'default': __('单实例运行'), 'placeholder': '',
                    'describe': __('一个任务的多次调度实例之间是否要进行前后依赖'),
                    'editable': 1, 'addable': 0,
                },
                'ResourceGroup': {
                    'type': 'str', 'item_type': 'str', 'label': __('队列'), 'require': 1,
                    'choice': ['default', 'queue1', 'queue2'], 'range': '',
                    'default': 'default', 'placeholder': '', 'describe': __('队列'),
                    'editable': 1, 'addable': 0,
                },
            },
            __('监控配置'): {
                'alert_user': {
                    'type': 'str', 'item_type': 'str', 'label': __('报警用户'), 'require': 0,
                    'choice': [], 'range': '', 'default': 'admin,', 'placeholder': '',
                    'describe': __('报警用户，逗号分隔'), 'editable': 1, 'addable': 0,
                },
                'timeout': {
                    'type': 'str', 'item_type': 'str', 'label': __('超时中断'), 'require': 1,
                    'choice': [], 'range': '', 'default': '0', 'placeholder': '',
                    'describe': __('task运行时长限制，为0表示不限制(单位s)'),
                    'editable': 1, 'addable': 0,
                },
                'retry': {
                    'type': 'str', 'item_type': 'str', 'label': __('重试次数'), 'require': 1,
                    'choice': [], 'range': '', 'default': '0', 'placeholder': '',
                    'describe': __('重试次数'), 'editable': 1, 'addable': 0,
                },
            },
        },
        'template_group_order': list(GROUP_ORDER),
        'templte_list': templates,
        'status': 0,
    }


class DATA_ANALYSIS_ETL_PIPELINE:
    """内置数据分析引擎：模板来自 47 个算子，提交经 k8s_data_analysis 创建 ConfigMap + Job。"""

    def __init__(self, pipeline, host=None):
        self.pipeline = pipeline
        self.host = host or ''

    all_template = _build_all_template()

    pipeline_config_ui = {
        'alert': {
            'alert_user': {
                'type': 'str',
                'item_type': 'str',
                'label': __('任务流负责人'),
                'require': 1,
                'choice': [],
                'range': '',
                'default': '',
                'placeholder': __('任务流负责人，逗号分隔'),
                'describe': __('任务流负责人，逗号分隔，会添加到每个任务的负责人。'),
                'editable': 1,
            },
        },
    }

    def pipeline_jump_button(self):
        namespace = k8s_data_analysis.namespace()
        query = urllib.parse.quote(str(self.pipeline.name or ''))
        dashboard = conf.get('K8S_DASHBOARD_CLUSTER', '/k8s/dashboard/cluster/')
        return [{
            'name': __('任务实例'),
            'action_url': '%s#/search?namespace=%s&q=%s' % (dashboard, namespace, query),
            'icon_svg': _ICON_INSTANCE,
        }]

    def pipeline_run_button(self):
        return [{
            'name': __('提交'),
            'action_url': '/etl_pipeline_modelview/api/submit_etl_pipeline/%s' % self.pipeline.id,
            'icon_svg': _ICON_RUN,
        }]

    def submit_pipeline(self):
        k8s_data_analysis.submit(self.pipeline, pod_type=k8s_data_analysis.DEFAULT_POD_TYPE)
        return self.pipeline.dag_json or '{}', ''

    def delete_pipeline(self):
        k8s_data_analysis.delete(self.pipeline, pod_type=k8s_data_analysis.DEFAULT_POD_TYPE)
