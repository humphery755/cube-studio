"""ETL 内置引擎（workflow=etl）—— 四组内置模板（绑定任务 / 出库入库 / 数据计算 / 脚本执行）。

模板清单（与官方文档《数据ETL》/《数据ETL调度引擎对接》一致，共 10 个）：
- 绑定任务：已存在任务（etl_task_id）、xx平台任务流（pipeline_id）
- 出库入库：hdfs入库至hive（hive 库表/分区/源路径/字段映射等）、hive出库至hdfs（filterSQL 等）、
  hdfs导入cos（hdfsPath/cosPath/ifNeedZip）、cos导入hdfs（hdfsPath/cosPath/ifNeedZip）
- 数据计算：SparkScala（jar_path/className/spark 资源参数）、SQL（filterSQL/special_para）、
  pyspark（py_script_path/资源参数）
- 脚本执行：shell（command）

提交链路与 data_analysis 引擎共用 myapp/utils/k8s_data_analysis.py（ConfigMap + K8s Job），
容器启动命令为 python /app/etl_runner.py /etc/dag/dag.json。
"""
import urllib.parse

from flask_babel import gettext as __

from myapp import app
from myapp.utils import k8s_data_analysis

conf = app.config

ETL_COMMAND = ['python', '/app/etl_runner.py', '/etc/dag/dag.json']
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


def _spark_params():
    return [
        _p('files', '资源文件列表', default='', describe='暂未支持'),
        _p('programSpecificParams', '传递给程序的参数', ptype='text', default='', describe='空格分隔，不要换行'),
        _p('options', 'spark扩展参数', ptype='text', default='', describe='spark-submit --conf 参数，换行分隔'),
        _p('dynamicAllocation', '是否动态资源分配', default='1', choices=['1', '0']),
        _p('driver_memory', 'driver内存大小', default='2g'),
        _p('num_executors', 'executor数量', default='4'),
        _p('executor_memory', 'executor内存大小', default='2g'),
        _p('executor_cores', 'executor核心数', default='2'),
        _p('task.main.timeout', '超时时间，单位分钟', default='480'),
        _p('task.check.timeout', 'check超时时间，单位分钟', default='5', choices=['5', '10']),
    ]


TEMPLATE_SPECS = {
    __('绑定任务'): [
        {
            'key': '已存在任务', 'label': '绑定任务', 'describe': '绑定已存在任务，类似于创建软链接',
            'params': [_p('etl_task_id', '已存在任务的us task id', require=1)],
        },
        {
            'key': 'xx平台任务流', 'label': 'xx平台任务流',
            'describe': '绑定xx平台任务流，类似于创建软链接，用于创建依赖',
            'params': [_p('pipeline_id', 'xx平台任务流id', require=1, describe='可以在任务流详情处查看')],
        },
    ],
    __('出库入库'): [
        {
            'key': 'hdfs入库至hive', 'label': 'hdfs入库至hive任务', 'describe': 'hdfs入库至hive任务',
            'params': [
                _p('charSet', '源文件字符集', default='UTF-8'),
                _p('databaseName', 'hive数据库名称', require=1),
                _p('tableName', 'hive表名', require=1),
                _p('delimiter', '源文件分隔符, 填ascii码', default='9', describe='默认TAB，ascii码：9'),
                _p('failedOnZeroWrited', '入库为空时任务处理', default='1', choices=['1', '0'],
                   describe='无源文件或入库记录为0时，指定成功(0)或失败(1)，默认失败(1)'),
                _p('partitionType', '分区格式', default='P_${YYYYMMDDHH}',
                   choices=['P_${YYYYMM}', 'P_${YYYYMMDD}', 'P_${YYYYMMDDHH}', 'NULL']),
                _p('sourceFilePath', '数据文件hdfs路径', require=1,
                   describe='支持 ${YYYYMM} / ${YYYYMMDD} / ${YYYYMMDDHH} 日期变量'),
                _p('sourceFileNames', '源文件名', default='*', describe='支持通配符 * 和日期变量'),
                _p('sourceColumnNames', '源文件的栏位名称', require=1, describe='逗号分隔，列数与文件内容一致'),
                _p('targetColumnNames', '字段映射关系，即hive表的列名', require=1),
                _p('loadMode', '数据入库模式', default='TRUNCATE', choices=['TRUNCATE', 'APPEND']),
            ],
        },
        {
            'key': 'hive出库至hdfs', 'label': 'hive出库至hdfs任务', 'describe': 'hive出库至hdfs任务',
            'params': [
                _p('databaseName', 'hive表所在的database', require=1),
                _p('destCheckFileName', '对账文件名', default=''),
                _p('destCheckFilePath', '对账文件路径', default=''),
                _p('destFileDelimiter', '出库文件分隔符', default='9', describe='填ascii字符对应的数字，默认TAB：9'),
                _p('destFilePath', '出库文件路径', require=1),
                _p('filterSQL', '源SQL', ptype='text', require=1,
                   default='select t1,t2,t3 from your_table where imp_date=${YYYYMMDD}'),
            ],
        },
        {
            'key': 'hdfs导入cos', 'label': 'hdfs导入cos/oss/obs',
            'describe': 'hdfs导入cos/oss/obs，基于shell脚本任务类型实现',
            'params': [
                _p('hdfsPath', 'hdfs文件路径', require=1, default='hdfs://xx/xxx',
                   describe='源hdfs文件路径，支持通配符*与日期变量'),
                _p('cosPath', '目标cos文件路径', require=1, default='/xx/xx/${YYYYMMDD}.tar.gz',
                   describe='目标cos文件路径，支持日期变量'),
                _p('ifNeedZip', '是否需要压缩', default='1',
                   describe='{0:不需要,1:需要}，压缩为单个 .tar.gz 文件'),
            ],
        },
        {
            'key': 'cos导入hdfs', 'label': 'cos/oss/obs导入hdfs',
            'describe': 'cos/oss/obs导入hdfs，基于shell脚本任务类型实现',
            'params': [
                _p('hdfsPath', 'hdfs文件路径', require=1, default='hdfs://xx/xxx',
                   describe='目标hdfs文件路径，不包括文件名，支持日期变量'),
                _p('cosPath', '源cos文件路径', require=1, default='/xx/${YYYYMMDD}.tar.gz',
                   describe='源cos文件路径，支持日期变量'),
                _p('ifNeedZip', '是否需要解压缩', default='1', describe='{0:不需要,1:需要}，解压方式 tar'),
            ],
        },
    ],
    __('数据计算'): [
        {
            'key': 'SparkScala', 'label': 'SparkScala', 'describe': 'SparkScala计算',
            'params': [
                _p('jar_path', 'jar包路径', ptype='text', require=1,
                   describe='填写jar包在notebook里的路径，示例/mnt/admin/pipeline_test.py'),
                _p('className', 'jar包中主类的名字', require=1),
            ] + _spark_params(),
        },
        {
            'key': 'SQL', 'label': 'sql执行', 'describe': 'sql执行',
            'params': [
                _p('filterSQL', '计算加工逻辑', ptype='text', require=1,
                   describe='从hive导出数据的sql，末尾不要用分号结尾'),
                _p('special_para', 'hive特殊参数', default='set hive.exec.parallel = true;'),
            ],
        },
        {
            'key': 'pyspark', 'label': 'pyspark', 'describe': 'pyspark脚本执行',
            'params': [
                _p('py_script_path', 'pyspark脚本路径', require=1,
                   describe='填写pyspark脚本在notebook里的路径'),
                _p('pyFiles', '执行脚本依赖文件列表', default='', describe='spark-submit --py-files'),
            ] + _spark_params(),
        },
    ],
    __('脚本执行'): [
        {
            'key': 'shell', 'label': 'shell', 'describe': 'shell脚本执行',
            'params': [_p('command', '执行命令', ptype='text', require=1, describe='执行的命令')],
        },
    ],
}

GROUP_ORDER = ['绑定任务', '出库入库', '数据计算', '脚本执行']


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
    templates = {}
    for group in GROUP_ORDER:
        templates[__(group)] = [_make_template(spec) for spec in TEMPLATE_SPECS[__(group)]]
    return {
        'message': 'success',
        'task_metadata_ui_config': {
            'metadata': {
                'label': {
                    'type': 'str', 'item_type': 'str', 'label': __('中文名称'), 'require': 1,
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
        'template_group_order': [__(group) for group in GROUP_ORDER],
        'templte_list': templates,
        'status': 0,
    }


class ETL_ETL_PIPELINE:
    """内置 ETL 引擎：四组模板，提交与 data_analysis 共用 k8s_data_analysis（Job 跑 etl_runner）。"""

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
        k8s_data_analysis.submit(self.pipeline, pod_type='etl', command=ETL_COMMAND)
        return self.pipeline.dag_json or '{}', ''

    def delete_pipeline(self):
        k8s_data_analysis.delete(self.pipeline, pod_type='etl')
