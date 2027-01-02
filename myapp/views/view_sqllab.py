import os
import copy
import traceback

from flask_appbuilder.baseviews import expose_api

# 将model添加成视图，并控制在前端的显示
from myapp import app, appbuilder, db, event_logger, cache
from flask import jsonify, g, request
from .base import BaseMyappView
import pysnooper, datetime, time, json
from myapp.utils.celery import session_scope
import logging
from flask_babel import gettext as __
from flask_babel import lazy_gettext as _
from myapp.models.model_sqllab_query import Sqllab_Query

conf = app.config


def db_commit_helper(dbsession):
    try:
        dbsession.commit()
    except Exception as e:
        dbsession.rollback()
        raise e


# 新引擎在此添加
from myapp.utils.sqllab.base_impl import Base_Impl

# dm/gauss 为国产库引擎（环境受限档，无真实测试库）：dm 需按需安装 dmPython+sqlalchemy-dm，
# gauss 复用 postgresql 方言（psycopg2 驱动已在依赖里）
engine_impls = {
    'mysql': Base_Impl(),
    'presto': Base_Impl(),
    'clickhouse': Base_Impl(),
    'postgres': Base_Impl(),
    "impala": Base_Impl(),
    "hive": Base_Impl(),
    'dm': Base_Impl(),
    'gauss': Base_Impl(),
}
# 引擎清单只增不减：无驱动的引擎补驱动做成真执行（impala 走 impyla 方言），而不是从 UI 摘除
db_uri_demo = {
    'mysql': ['mysql+pymysql://$username:$password@$host:3306/$database'],
    'postgres': ['postgresql+psycopg2://$username:$password@$host:5432/$database'],
    'presto': ['presto://$username:$password@$host:8080/$catalog/$schema'],   # presto://presto-coordinator-service.default:8080/hive/default
    'clickhouse': ['clickhouse+native://$username:$password@$host:9000/$database'],
    # "hive":['hive://username:passwd@host:10000/default?auth=LDAP'],
    "hive":['hive://$host:10000/default?auth=NOSASL'],
    "impala": ['impala://$host:21050/$database'],
    # 达梦官方协议：dm+dmPython://$username:$password@$host:5236/$schema
    'dm': ['dm+dmPython://$username:$password@$host:5236/$schema'],
    # gauss 高斯复用 postgresql 方言
    'gauss': ['postgresql+psycopg2://$username:$password@$host:5432/$database'],
}

# @pysnooper.snoop()
def add_task(req_data):
    try:
        engine_arg1 = req_data['engine_arg1']
        engine_arg2 = req_data['engine_arg2']
        qsql = req_data['sql']
    except Exception as e:
        raise KeyError(__("添加任务参数缺失"))

    try:
        engine_impl = engine_impls[engine_arg1]
    except Exception as e:
        raise KeyError(engine_arg1+__("引擎未实现"))

    q = Sqllab_Query(
        submit_time=datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        engine_arg1=engine_arg1,
        engine_arg2=engine_arg2,
        qsql=qsql,
        username=g.user.username
    )
    db.session.add(q)
    db.session.commit()
    qid = q.id
    return qid, engine_impl


def check_task_engine(qid):
    with session_scope(nullpool=True) as dbsession:
        q = dbsession.query(Sqllab_Query).filter(Sqllab_Query.id == int(qid)).first()
        if not q:
            raise RuntimeError(__("任务数据库记录不存在，id:") + str(qid))
        eng = q.engine_arg1
    try:
        engine_impl = engine_impls[eng]
    except Exception as e:
        raise KeyError(eng+__("引擎未实现"))
    return qid, engine_impl


def check_process_res(res_keys, res):
    try:
        res = {key: res[key] for key in res_keys}
    except Exception as e:
        raise KeyError(__("返回值异常，检查引擎实现，需包含：") + str(res_keys))
    return res


# @pysnooper.snoop()
class Sqllab_Query_View(BaseMyappView):
    route_base = '/idex'

    @expose_api(description="sqllab的引擎参数配置",url='/config', methods=(["GET", "POST"]))
    def sqllab_config(self):
        all_uri = copy.deepcopy(db_uri_demo)
        try:
            success_uris = db.session.query(Sqllab_Query.engine_arg1,Sqllab_Query.engine_arg2).filter(Sqllab_Query.username==g.user.username).filter(Sqllab_Query.status=='success').filter(Sqllab_Query.submit_time>(datetime.datetime.now()-datetime.timedelta(days=30)).strftime("%Y-%m-%d")).group_by(Sqllab_Query.engine_arg1,Sqllab_Query.engine_arg2).all()
            for success_uri in success_uris:
                # 引擎清单收敛后，历史记录里已移除的引擎（如 impala）不再回填下拉，防止 KeyError 被吞
                if success_uri[0] in all_uri:
                    all_uri[success_uri[0]].append(success_uri[1])
            # cache_uri = cache.get('sqllab_uri')
            # if cache_uri:
            #     cache_uri = json.loads()
            #     cache_uri = cache_uri.get(g.user.username)
            #     for enginer in db_uri_demo:
            #         all_uri[enginer] = all_uri[enginer]+cache_uri[enginer]
        except Exception as e:
            logging.exception('查询 sqllab 历史引擎失败: %s', e)
            raise

        # print(all_uri)
        config = {
            "status": 0,
            "message": "",
            "result": [
                {
                    "type": 'select',
                    "label": __('引擎'),
                    "id": 'engine_arg1',
                    "value": [
                        {
                            "label": enginer,
                            "value": enginer,
                            "relate": {
                                "relateId": 'engine_arg2',
                                "value": [
                                    {
                                        "label": x,
                                        "value": x,
                                    } for x in all_uri[enginer]
                                ]
                            }
                        } for enginer in all_uri
                    ]
                },
                {
                    "type": 'input-select',
                    "label": __('数据库'),
                    "id": 'engine_arg2',
                    "value": [],
                }
            ]
        }
        if 'SQLLAB' in conf:
            config['result']=conf.get('SQLLAB')
        # print(config)
        return jsonify(config)

    # 提交异步查询（必须）
    @expose_api(description="提交sql查询任务",url='/submit_task', methods=(["POST"]))
    def submit_task(self, args_in=None):
        if args_in:
            req_data = args_in
        else:
            req_data = request.get_json(silent=True)
        if conf.get('SQLLAB_ARGS',{}):
            req_data.update(conf.get('SQLLAB_ARGS',{}))

        qid, engine_impl = add_task(req_data)
        res = engine_impl.submit_task(qid)
        res_keys = ["err_msg", "task_id"]
        return check_process_res(res_keys, res)

    # 获取任务状态（必须）
    @expose_api(description="获取sqllab任务状态",url='/look/<task_id>', methods=(["GET"]))
    def check_task(self, task_id):
        task_id = int(task_id)
        qid, engine_impl = check_task_engine(task_id)
        res = engine_impl.check_task_status(qid)
        res_keys = ['stage', 'state', 'err_msg', "spark_log_url", "spark_ui_url"]
        return check_process_res(res_keys, res)

    # 获取结果（必须）
    @expose_api(description="获取sqllab结果",url='/result/<task_id>', methods=(["GET"]))
    def get_result(self, task_id):
        qid, engine_impl = check_task_engine(task_id)
        try:
            res = engine_impl.get_result(qid)
        except FileNotFoundError as e:
            # 结果文件缺失属预期外状态：明确告知且不回传堆栈；其它读取/解析异常按系统错误上抛
            return self.json_response({"err_msg": str(e)}, status=404)
        res_keys = ["err_msg", "result"]
        return check_process_res(res_keys, res)

    # 下载结果（必须）
    @expose_api(description="下载sqllab结果",url='/download_url/<task_id>', methods=(["GET"]))
    def download_url(self, task_id):
        qid, engine_impl = check_task_engine(task_id)
        res = engine_impl.download_url(qid)
        res_keys = ["err_msg", "download_url"]
        return check_process_res(res_keys, res)

    # 查询结果保存为数据集（D1）
    @expose_api(description="查询结果保存为数据集",url='/save_dataset/<task_id>', methods=(["POST"]))
    def save_dataset(self, task_id):
        """success 任务的结果 CSV 登记为 dataset 行（path 走 /static dataset 语义，
        打通 explore 探索与数据集导入算子消费）。权限/状态/文件三重显式校验。"""
        from myapp.models.model_dataset import Dataset
        q = db.session.query(Sqllab_Query).filter(Sqllab_Query.id == int(task_id)).first()
        if not q:
            raise RuntimeError(__("任务异常，数据库记录不存在"))
        if q.username != g.user.username and not g.user.is_admin():
            return {'err_msg': 'no permission'}
        if q.status != 'success':
            return {'err_msg': '仅查询成功的任务可保存为数据集（当前状态: %s）' % q.status}
        local_path = '/data/k8s/kubeflow/global/sqllab/result/%s.csv' % q.id
        if not os.path.exists(local_path):
            return {'err_msg': '结果文件不存在（%s），可能已被清理' % local_path}
        req = request.get_json(silent=True) or {}
        name = (req.get('name') or 'sqllab_%s' % q.id).strip()
        label = (req.get('label') or name).strip()
        if db.session.query(Dataset).filter_by(name=name).first():
            return {'err_msg': '数据集名称「%s」已存在，请换名' % name}
        row = Dataset(
            name=name, label=label,
            describe='sqllab 查询结果: %s' % (q.qsql or '')[:100],
            version='latest', subdataset=name,
            path='/data/k8s/kubeflow/global/sqllab/result/%s.csv' % q.id,
            source_type='sqllab', source='sqllab',
            owner='%s,*' % g.user.username,
        )
        row.created_by_fk = g.user.id
        row.changed_by_fk = g.user.id
        db.session.add(row)
        db.session.commit()
        return {'err_msg': '', 'dataset_id': row.id, 'message': '已保存为数据集（%s），可在数据集列表查看并探索' % name}

    # 终止任务（必须）
    @expose_api(description="终止sqllab任务",url='/stop/<task_id>', methods=(["GET"]))
    def stop(self, task_id):
        qid, engine_impl = check_task_engine(task_id)
        res = engine_impl.stop(qid)
        res_keys = ["err_msg"]
        return check_process_res(res_keys, res)


appbuilder.add_api(Sqllab_Query_View)
