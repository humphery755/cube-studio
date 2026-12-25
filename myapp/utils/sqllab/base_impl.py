import os, sys, re
import logging
import pandas as pd
from io import StringIO
from flask_babel import gettext as __
from flask_babel import lazy_gettext as _

import pysnooper, datetime, time, json
from myapp.utils.celery import session_scope
from myapp.tasks.celery_app import celery_app
from myapp.utils.sqllab.query_exec import run_query_with_ident, kill_query
from flask import g, request
import traceback, requests
from myapp.models.model_sqllab_query import Sqllab_Query
from myapp import app, db

BASE_LOGGING_CONF = '[%(levelname)s] [%(asctime)s] [%(filename)s:%(lineno)d] %(message)s\n'


def db_commit_helper(dbsession):
    try:
        dbsession.commit()
    except Exception as e:
        dbsession.rollback()
        raise e


def convert_to_dataframe(res_text, sep=chr(0x01)):
    data_steam = StringIO(res_text)
    try:
        df = pd.read_csv(data_steam, sep=sep)
    except pd.errors.EmptyDataError:
        return pd.DataFrame()
    df = df.fillna("")
    return df


def convert_to_str(res_text):
    return res_text


@celery_app.task(name="task.idex.handle_base_task", bind=False)
def handle_task(qid, username=""):
    logging.info("============= begin run sqllab_base_task start, id:" + str(qid))
    with session_scope(nullpool=True) as dbsession:
        try:
            # 获取数据库记录
            q = dbsession.query(Sqllab_Query).filter(Sqllab_Query.id == int(qid)).first()
            if not q:
                raise RuntimeError(__("任务异常，数据库记录不存在"))

            if not username:
                raise RuntimeError(__("无法识别账号"))
            if not re.search(r'\blimit\b', q.qsql, re.IGNORECASE):
                raise RuntimeError(__("查询sql必须包含limit"))

            # 排队期间被远程终止的任务不再执行（stop 已把状态标为终态；
            # 守卫必须在状态改写之前，否则终态被覆盖成 running）
            if q.status in ('success', 'failure'):
                return q.stage, q.status, q.err_msg

            q.start_time = str(datetime.datetime.now())

            # 校验参数
            q.status = 'running'
            # 提交任务
            q.stage = 'execute'
            dbsession.commit()

            # 发起远程sql查询：所有已注册引擎统一真实执行（run_query_with_ident 校验引擎与方言）
            save_path = f"/data/k8s/kubeflow/global/sqllab/result/{qid}.csv"
            logging.info(save_path)
            os.makedirs(os.path.dirname(save_path), exist_ok=True)

            def _persist_ident(ident):
                # mysql/pg 引擎侧连接标识在执行连接建立后才可知，经回调即时落
                # expand，供 stop 在查询执行期间定位（返回后再写对远程终止无用）
                expand = json.loads(q.expand or '{}')
                expand['engine_query_ident'] = ident
                q.expand = json.dumps(expand, ensure_ascii=False)
                db_commit_helper(dbsession)

            result = run_query_with_ident(q.engine_arg1, q.engine_arg2, q.qsql, on_ident=_persist_ident)
            result.to_csv(save_path, encoding='utf-8-sig', index=None, header=True)
            logging.info(result)

            q.stage = 'end'
            q.status = 'success'
            dbsession.commit()

        except Exception as e:
            logging.error(e)
            # 记录异常信息
            err_msg = traceback.format_exc()
            if q:
                # 先结束本 session 快照再重读：stop 可能已在执行期间把任务标为
                # 终止（stopped_by），此时保持终止文案，不覆盖成系统 failure
                dbsession.rollback()
                q = dbsession.query(Sqllab_Query).filter(Sqllab_Query.id == int(qid)).first()
                expand = json.loads(q.expand or '{}') if q.expand else {}
                if 'stopped_by' in expand:
                    q.status = 'failure'
                    q.err_msg = '查询被用户远程终止'
                else:
                    q.err_msg = err_msg
                    q.status = 'failure'
                dbsession.commit()
            else:
                # 任务记录不存在属系统错误，上抛给调度方，不允许静默吞掉
                raise
        finally:
            if q:
                q.end_time = str(datetime.datetime.now())
                dbsession.commit()

        return q.stage, q.status, q.err_msg


class Base_Impl():
    # 提交任务
    # @pysnooper.snoop()
    def submit_task(self, qid, enable_async=True):
        err_msg = ""
        result = ""
        try:
            if enable_async:
                async_task = handle_task.delay(qid, username=g.user.username)
            else:
                stage, status, _err_msg = handle_task(qid, username=g.user.username)
                if _err_msg:
                    raise RuntimeError(_err_msg)

                res = self.get_result(qid)
                if res['err_msg'] != "":
                    raise RuntimeError(res['err_msg'])
                result = res['result']
        except Exception as e:
            err_msg = traceback.format_exc()

        if enable_async:
            return {"err_msg": err_msg, "task_id": qid}
        return {"err_msg": err_msg, "task_id": qid, "result": result}

    # 检查任务运行状态和结果
    def check_task_status(self, qid):
        stage = 'unknow'
        status = 'unknow'
        err_msg = ""
        result = []
        ui_url = ""
        log_url = ""
        try:
            with session_scope(nullpool=True) as dbsession:
                # 获取数据库记录
                q = dbsession.query(Sqllab_Query).filter(Sqllab_Query.id == int(qid)).first()
                if not q:
                    raise RuntimeError(__("任务异常，数据库记录不存在"))
                status = q.status
                stage = q.stage
                err_msg = q.err_msg
                ui_url = q.ui_url
                log_url = q.log_url

        except:
            status = 'failure'
            err_msg = traceback.format_exc()

        return {'stage': stage, 'state': status, 'err_msg': err_msg, "spark_log_url": ui_url, "spark_ui_url": log_url}

    # 同步或者异步的任务
    # @pysnooper.snoop()
    def get_result(self, task_id):
        err_msg = ""
        qid = task_id
        try:
            csv_path = f"/data/k8s/kubeflow/global/sqllab/result/{qid}.csv"
            df = pd.read_csv(csv_path, encoding='utf-8-sig', header=0)
            df = df.fillna('')

            res = [df.columns.values.tolist()] + df.values.tolist()
        except:
            err_msg = traceback.format_exc()
            raise RuntimeError(__("下载失败，desc: ") + err_msg)
        return {"err_msg": err_msg, "result": res}

    # 根据分隔符生成下载文件地址
    def download_url(self, task_id):
        err_msg = ""
        qid = task_id
        deli = '<@>'
        separator = request.args.get('separator')
        result_route = '/data/k8s/kubeflow/global/sqllab/result/'
        result_line_num = 0
        name_map = {
            ",": "comma",
            "|": "vertical",
            "TAB": "tab"
        }
        result_path = result_route + str(qid) + '.csv'
        back_path = result_route + f'{qid}.{name_map[separator]}.csv'
        os.makedirs(os.path.dirname(back_path), exist_ok=True)

        if not os.path.exists(back_path):
            with open(result_path, 'r') as f:
                data = f.read()
            result_line_num = data.count('\n') - 1
            with open(back_path, 'w') as f:
                f.write(data.replace(deli, separator))
                f.close()

        url = f'{request.host_url.rstrip("/")}/static/global/sqllab/result/{qid}.{name_map[separator]}.csv'

        # 获取数据库记录
        q = db.session.query(Sqllab_Query).filter(Sqllab_Query.id == int(qid)).first()
        if not q:
            raise RuntimeError(__("任务异常，数据库记录不存在"))
        q.result_line_num = str(result_line_num)
        db.session.commit()

        return {"err_msg": "", "download_url": url}

    def stop(self, task_id):
        """终止 sqllab 任务：本人或 admin；INIT 排队态直接取消，running 态经
        引擎侧 kill；kill_query 的系统错误原样上抛（连接失败/缺标识），
        不支持引擎的降级文案经 err_msg 返回（业务降级非假成功）。"""
        with session_scope(nullpool=True) as dbsession:
            q = dbsession.query(Sqllab_Query).filter(Sqllab_Query.id == int(task_id)).first()
            if not q:
                raise RuntimeError(__("任务异常，数据库记录不存在"))
            # 只有创建者和管理员可以（对齐 workflow stop 先例）
            if q.username != g.user.username and not g.user.is_admin():
                return {"err_msg": "no permission"}
            expand = json.loads(q.expand) if q.expand else {}
            if q.status == 'INIT':
                # 排队中（celery 尚未执行）：直接标终态，handle_task 执行前守卫保证不再执行
                expand['stopped_by'] = g.user.username
                q.expand = json.dumps(expand, ensure_ascii=False)
                q.status = 'failure'
                q.err_msg = '任务在排队中被用户终止'
                q.end_time = str(datetime.datetime.now())
                db_commit_helper(dbsession)
                return {"err_msg": ""}
            if q.status != 'running':
                return {"err_msg": "任务已结束，无需终止"}
            task_ctx = {
                'ident': expand.get('engine_query_ident'),
                'qsql': q.qsql,
                'username': q.username,
                'start_time': q.start_time,
            }
            # 系统错误（连接失败/引擎缺标识）直接上抛，不吞不降级
            res = kill_query(q.engine_arg1, q.engine_arg2, task_ctx)
            if res['err_msg']:
                return {"err_msg": res['err_msg']}
            expand['stopped_by'] = g.user.username
            q.expand = json.dumps(expand, ensure_ascii=False)
            q.status = 'failure'
            q.err_msg = '查询被用户远程终止'
            q.end_time = str(datetime.datetime.now())
            db_commit_helper(dbsession)
            return {"err_msg": ""}
