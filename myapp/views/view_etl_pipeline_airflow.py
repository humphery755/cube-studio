import copy

from flask_babel import gettext as __
from flask_babel import lazy_gettext as _
from myapp import app
from myapp.utils import etl_airflow_client as airflow_client
from myapp.views.etl_pipeline_scheduler_base import SCHEDULER_ETL_PIPELINE_BASE

conf = app.config


class AIRFLOW_ETL_PIPELINE(SCHEDULER_ETL_PIPELINE_BASE):
    # 提交/删除经 REST 客户端真实对接（配置 AIRFLOW_HOST 后生效）；DAG 结构由 Airflow 侧工厂文件拉取平台 /airflow/configs 生成

    # AIRFLOW_HOST 未配置=Airflow 后端不存在，不渲染提交按钮（防假成功入口）
    require_host_for_run_button = True
    jump_button_label = _("调度实例")

    # 保持 Airflow 既有模板文案/字段差异
    all_template = copy.deepcopy(SCHEDULER_ETL_PIPELINE_BASE.all_template)
    all_template['task_metadata_ui_config']['metadata']['label'].pop('item_type', None)
    all_template['templte_list'][__('绑定任务')][0]['templte_ui_config'][__('参数')]['etl_task_id'].update(
        label=__('已存在任务的us task id'),
        describe=__('已存在任务的us task id'),
    )
    pipeline_config_ui = copy.deepcopy(SCHEDULER_ETL_PIPELINE_BASE.pipeline_config_ui)
    pipeline_config_ui['alert']['alert_user']['placeholder'] = __('任务流负责人，逗号分隔')

    def __init__(self, pipeline, host=None):
        self.pipeline = pipeline
        self.host = host or (conf.get('AIRFLOW_HOST') or '').strip().rstrip('/')

    def submit_pipeline(self):
        # 触发根 DAG 首跑（DAG 结构由 Airflow 侧工厂拉取生成）；返回 (dag_json, redirect) 供调用方落库与跳转
        return airflow_client.submit(self.pipeline)

    def delete_pipeline(self):
        # 逐任务删除远程 DAG（404=已删；失败上抛以中断本地删除，避免半删态）
        airflow_client.delete(self.pipeline)
