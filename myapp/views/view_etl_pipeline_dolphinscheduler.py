from myapp.views.etl_pipeline_scheduler_base import SCHEDULER_ETL_PIPELINE_BASE


# todo： dolphinscheduler的运行，删除，日志查询
class DOLPHINSCHEDULER_ETL_PIPELINE(SCHEDULER_ETL_PIPELINE_BASE):
    default_host = 'http://dolphinscheduler.oa.com'
