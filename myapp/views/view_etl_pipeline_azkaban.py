from myapp.views.etl_pipeline_scheduler_base import SCHEDULER_ETL_PIPELINE_BASE


# todo： azkaban的运行，删除，日志查询
class AZKABAN_ETL_PIPELINE(SCHEDULER_ETL_PIPELINE_BASE):
    default_host = 'http://azkaban.oa.com'
