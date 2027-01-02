"""Utility functions used across Myapp"""
from datetime import date, datetime, time, timedelta
import decimal
import pandas, io
import json
import logging
import os
import signal
import copy
import sys
import traceback
from typing import Optional
import uuid
import bleach
import celery
from flask import current_app, Flask, g, Markup
from flask_babel import lazy_gettext as _
from flask_caching import Cache
import markdown as md
import numpy
try:
    from pydruid.utils.having import Having
except ImportError:
    pass
from sqlalchemy import event, exc, select
import math
from myapp.exceptions import MyappException, MyappTimeoutException
from myapp.utils.dates import datetime_to_epoch, EPOCH
import ast
import re



sources = {"chart": 0, "dashboard": 1, "sql_lab": 2}

try:
    # Having might not have been imported.
    class DimSelector(Having):
        def __init__(self, **args):
            # Just a hack to prevent any exceptions
            Having.__init__(self, type="equalTo", aggregation=None, value=None)

            self.having = {
                "having": {
                    "type": "dimSelector",
                    "dimension": args["dimension"],
                    "value": args["value"],
                }
            }


except NameError:
    pass


def validate_str(obj, key='var'):
    if obj and re.match("^[A-Za-z0-9_-]*$", obj):
        return True
    raise MyappException("%s is not valid" % key)


























def base_json_conv(obj):
    if isinstance(obj, memoryview):
        obj = obj.tobytes()
    if isinstance(obj, numpy.int64):
        return int(obj)
    elif isinstance(obj, numpy.bool_):
        return bool(obj)
    elif isinstance(obj, set):
        return list(obj)
    elif isinstance(obj, decimal.Decimal):
        return float(obj)
    elif isinstance(obj, uuid.UUID):
        return str(obj)
    elif isinstance(obj, timedelta):
        return str(obj)
    elif isinstance(obj, bytes):
        try:
            return obj.decode("utf-8")
        except Exception:
            return "[bytes]"


def json_iso_dttm_ser(obj, pessimistic: Optional[bool] = False):
    """
    json serializer that deals with dates

    >>> dttm = datetime(1970, 1, 1)
    >>> json.dumps({'dttm': dttm}, default=json_iso_dttm_ser)
    '{"dttm": "1970-01-01T00:00:00"}'
    """
    val = base_json_conv(obj)
    if val is not None:
        return val
    if isinstance(obj, (datetime, date, time, pandas.Timestamp)):
        obj = obj.isoformat()
    else:
        if pessimistic:
            return "Unserializable [{}]".format(type(obj))
        else:
            raise TypeError(
                "Unserializable object {} of type {}".format(obj, type(obj))
            )
    return obj




def json_int_dttm_ser(obj):
    """json serializer that deals with dates"""
    val = base_json_conv(obj)
    if val is not None:
        return val
    if isinstance(obj, (datetime, pandas.Timestamp)):
        obj = datetime_to_epoch(obj)
    elif isinstance(obj, date):
        obj = (obj - EPOCH.date()).total_seconds() * 1000
    else:
        raise TypeError("Unserializable object {} of type {}".format(obj, type(obj)))
    return obj




def error_msg_from_exception(e):
    """Translate exception into error message

    Database have different ways to handle exception. This function attempts
    to make sense of the exception object and construct a human readable
    sentence.

    TODO(bkyryliuk): parse the Presto error message from the connection
                     created via create_engine.
    engine = create_engine('presto://localhost:3506/silver') -
      gives an e.message as the str(dict)
    presto.connect('localhost', port=3506, catalog='silver') - as a dict.
    The latter version is parsed correctly by this function.
    """
    msg = ""
    if hasattr(e, "message"):
        if isinstance(e.message, dict):
            msg = e.message.get("message")
        elif e.message:
            msg = "{}".format(e.message)
    return msg or "{}".format(e)


def markdown(s: str, markup_wrap: Optional[bool] = False) -> str:
    safe_markdown_tags = [
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "b",
        "i",
        "strong",
        "em",
        "tt",
        "p",
        "br",
        "span",
        "div",
        "blockquote",
        "code",
        "hr",
        "ul",
        "ol",
        "li",
        "dd",
        "dt",
        "img",
        "a",
    ]
    safe_markdown_attrs = {
        "img": ["src", "alt", "title"],
        "a": ["href", "alt", "title"],
    }
    s = md.markdown(
        s or "",
        extensions=[
            "markdown.extensions.tables",
            "markdown.extensions.fenced_code",
            "markdown.extensions.codehilite",
        ],
    )
    s = bleach.clean(s, safe_markdown_tags, safe_markdown_attrs)
    if markup_wrap:
        s = Markup(s)
    return s
















# job模板参数的定义
def job_template_args_definition():
    demo = f'''
{{
    "group1":{{               # {_('参数分组，仅做web显示使用')}
       "--attr1":{{           # {_('参数名')}
        "type":"str",         # str,text,json,int,float,bool,list
        "item_type": "str",   # {_('在type为text，item_type可为python，java，json，sql')}
        "label":"{_('参数1')}",      # {_('中文名')}
        "require":1,         # {_('是否必须')}
        "choice":[],         # {_('设定输入的可选值，可选值')}
        "range":"",          # {_('int和float型时设置最小最大值,"min,max"')}
        "default":"",        # {_('默认值')}
        "placeholder":"",    # {_('输入提示内容')}
        "describe":"{_('这里是这个参数的描述和备注')}",
        "editable":1        # {_('是否可修改')}
      }},
      "--attr2":{{
       ...
      }}
    }},
    "group2":{{
    }}
}}
'''.strip()
    return _(demo)


# 超参搜索的定义demo


# 超参搜索的定义demo
def nni_parameters_demo():
    demo = '''
{
    "batch_size": {"_type":"choice", "_value": [16, 32, 64, 128]},
    "hidden_size":{"_type":"choice","_value":[128, 256, 512, 1024]},
    "lr":{"_type":"choice","_value":[0.0001, 0.001, 0.01, 0.1]},
    "momentum":{"_type":"uniform","_value":[0, 1]}
}
'''
    return demo.strip()


def validate_json(obj):
    if obj:
        try:
            json.loads(obj)
        except Exception as e:
            raise MyappException("JSON is not valid :%s" % str(e))


# 校验task args是否合法
default_args = {
    "type": "str",  # int,str,text,enum,float,multiple,dict,list
    "item_type": "str",  # 在type为enum,list时每个子属性的类型
    "label": "",  # 中文名
    "require": 1,  # 是否必须
    "choice": [],  # type为enum/multiple时，可选值
    "range": "",  # 最小最大取值，在int,float时使用  [$min,$max)
    "default": "",  # 默认值
    "placeholder": "",  # 输入提示内容
    "describe": "",
    "editable": 1  # 是否可修改
}

# @pysnooper.snoop()
def validate_job_args(args):
    validate_json(args)
    validate_job_args_type = ['int', 'bool', 'str', 'text', 'enum', 'float', 'multiple', 'dict', 'list', 'file', 'json']

    # 校验x修复参数
    # @pysnooper.snoop()
    def check_attr(attr):
        default_args_temp = copy.deepcopy(default_args)
        default_args_temp.update(attr)
        attr = default_args_temp
        attr['type'] = str(attr['type'])
        attr['item_type'] = str(attr['item_type'])
        attr['label'] = str(attr['label'])
        attr['require'] = int(attr['require'])
        attr['range'] = str(attr['range'])
        attr['default'] = attr['default']
        attr['placeholder'] = str(attr['placeholder'])
        attr['describe'] = str(attr['describe']) if attr['describe'] else str(attr['label'])
        attr['editable'] = int(attr['editable'])


        if attr['type'] not in validate_job_args_type:
            raise MyappException("job template args type must in %s " % str(validate_job_args_type))
        if attr['type'] == 'enum' or attr['type'] == 'multiple' or attr['type'] == 'list':
            if attr['item_type'] not in ['int', 'str', 'text', 'float', 'dict']:
                raise MyappException("job template args item_type must in %s " % str(['int', 'str', 'text', 'float', 'dict']))
        if attr['type'] == 'enum' or attr['type'] == 'multiple':
            if not attr['choice']:
                raise MyappException("job template args choice must exist when type is enum,multiple ")
        if attr['type'] == 'dict':
            if not attr['sub_args']:
                raise MyappException("job template args sub_args must exist when type is dict ")
            for sub_attr in attr['sub_args']:
                attr['sub_args'][sub_attr] = check_attr(attr['sub_args'][sub_attr])
        if attr['type'] == 'list' and attr['item_type'] == 'dict':
            if not attr['sub_args']:
                raise MyappException("job template args sub_args must exist when type is list ")

            for sub_attr in attr['sub_args']:
                attr['sub_args'][sub_attr] = check_attr(attr['sub_args'][sub_attr])

        return attr

    args = json.dumps(json.loads(args), indent=4, ensure_ascii=False)
    job_args = json.loads(args)

    for group in job_args:
        for attr_name in job_args[group]:
            job_args[group][attr_name] = check_attr(job_args[group][attr_name])

    return json.dumps(job_args, indent=4, ensure_ascii=False)

# task_args 为用户填写的参数，job_args为定义的参数标准
# @pysnooper.snoop(watch_explode=('job_arg_attr'))
def validate_task_args(task_args, job_args):  # 两个都是字典
    if not task_args:
        return {}

    # @pysnooper.snoop()
    def to_value(value, value_type):
        if value_type == 'str' or value_type == 'text':
            return str(value).strip(' ')  # 把用户容易填错的多个空格去掉
        if value_type == 'int':
            return int(value)
        if value_type == 'float':
            return float(value)
        if value_type == 'dict':
            return dict(value)
        if value_type == 'json':
            return value
            # try:
            #     return json.dumps(json.loads(value),indent=4,ensure_ascii=False)
            # except Exception as e:
            #     raise MyappException("task args json is not valid: %s"%str(value))

        raise MyappException("task args type is not valid: %s" % str(value))

    # 校验 task的attr和job的attr是否符合
    # @pysnooper.snoop()
    def check_attr(task_arg_value, job_arg_attr):
        validate_attr = task_arg_value

        if job_arg_attr['type'] == 'str' or job_arg_attr['type'] == 'text' or job_arg_attr['type'] == 'int' or job_arg_attr['type'] == 'float':
            validate_attr = to_value(task_arg_value, job_arg_attr['type'])

        if job_arg_attr['type'] == 'json':
            validate_attr = to_value(task_arg_value, job_arg_attr['type'])

        if job_arg_attr['type'] == 'enum':
            validate_attr = to_value(task_arg_value, job_arg_attr['item_type'])
            if validate_attr not in job_arg_attr['choice']:
                raise MyappException("task arg type(enum) is not in choice: %s" % job_arg_attr['choice'])

        if job_arg_attr['type'] == 'multiple':
            if type(task_arg_value) == str:
                validate_attr = re.split(' |,|;|\n|\t', str(task_arg_value))  # 分割字符串
            if type(validate_attr) == list:
                for item in validate_attr:
                    if item not in job_arg_attr['choice']:
                        raise MyappException("task arg type(enum) is not in choice: %s" % job_arg_attr['choice'])
        if job_arg_attr['type'] == 'dict' and type(job_arg_attr['sub_args']) != dict:
            raise MyappException("task args type(dict) sub args must is dict")

        # 校验字典的子属性
        if job_arg_attr['type'] == 'dict':
            for sub_attr_name in task_arg_value:
                validate_attr[sub_attr_name] = check_attr(task_arg_value[sub_attr_name], job_arg_attr['sub_args'][sub_attr_name])

        # 检验list的每个元素
        if job_arg_attr['type'] == 'list':
            # 使用逗号分隔的数组
            validate_attr = task_arg_value.strip(',').split(',')
            validate_attr = [x.strip() for x in validate_attr if x.strip()]
            validate_attr = ','.join(validate_attr)

        return validate_attr

    validate_args = {}
    try:
        for group in job_args:
            for arg_name in job_args[group]:
                job_arg_attr = job_args[group][arg_name]
                if arg_name in task_args:
                    task_arg_value = task_args[arg_name]
                    validate_args[arg_name] = check_attr(task_arg_value, job_arg_attr)
                elif job_arg_attr.get('require',1) and not job_arg_attr.get('default',''):
                    raise MyappException("task args %s must is require" % arg_name)
                elif job_arg_attr['default']:
                    validate_args[arg_name] = job_arg_attr['default']

        return validate_args


    except Exception as e:
        raise MyappException("task args is not valid: %s" % str(e))




def add_column():
    pass




class timeout:
    """
    To be used in a ``with`` block and timeout its content.
    """

    def __init__(self, seconds=1, error_message="Timeout"):
        self.seconds = seconds
        self.error_message = error_message

    def handle_timeout(self, signum, frame):
        logging.error("Process timed out")
        raise MyappTimeoutException(self.error_message)

    def __enter__(self):
        try:
            signal.signal(signal.SIGALRM, self.handle_timeout)
            signal.alarm(self.seconds)
        except ValueError as e:
            logging.warning("timeout can't be used in the current context")
            logging.exception(e)

    def __exit__(self, type, value, traceback):
        try:
            signal.alarm(0)
        except ValueError as e:
            logging.warning("timeout can't be used in the current context")
            logging.exception(e)


def pessimistic_connection_handling(some_engine):
    @event.listens_for(some_engine, "engine_connect")
    def ping_connection(connection, branch):
        if branch:
            # 'branch' refers to a sub-connection of a connection,
            # we don't want to bother pinging on these.
            return

        # turn off 'close with result'.  This flag is only used with
        # 'connectionless' execution, otherwise will be False in any case
        save_should_close_with_result = connection.should_close_with_result
        connection.should_close_with_result = False

        try:
            # run a SELECT 1.   use a core select() so that
            # the SELECT of a scalar value without a table is
            # appropriately formatted for the backend
            connection.scalar(select([1]))
        except exc.DBAPIError as err:
            # catch SQLAlchemy's DBAPIError, which is a wrapper
            # for the DBAPI's exception.  It includes a .connection_invalidated
            # attribute which specifies if this connection is a 'disconnect'
            # condition, which is based on inspection of the original exception
            # by the dialect in use.
            if err.connection_invalidated:
                # run the same SELECT again - the connection will re-validate
                # itself and establish a new connection.  The disconnect detection
                # here also causes the whole connection pool to be invalidated
                # so that all stale connections are discarded.
                connection.scalar(select([1]))
            else:
                raise
        finally:
            # restore 'close with result'
            connection.should_close_with_result = save_should_close_with_result


class QueryStatus:
    """Enum-type class for query statuses"""

    STOPPED = "stopped"
    FAILED = "failed"
    PENDING = "pending"
    RUNNING = "running"
    SCHEDULED = "scheduled"
    SUCCESS = "success"
    TIMED_OUT = "timed_out"








# 自动将,;\n分割符变为列表




def setup_cache(app: Flask, cache_config) -> Optional[Cache]:
    """Setup the flask-cache on a flask app"""
    if cache_config:
        if isinstance(cache_config, dict):
            if cache_config.get("CACHE_TYPE") != "null":
                return Cache(app, config=cache_config)
        else:
            # Accepts a custom cache initialization function,
            # returning an object compatible with Flask-Caching API
            return cache_config(app)

    return None






_celery_app = None


# 从CELERY_CONFIG中获取定义celery app 的配置（全局设置每个任务的配置，所有对每个worker配置都是多的，因为不同worker只处理部分task）
def get_celery_app(config):
    global _celery_app
    if _celery_app:
        return _celery_app
    _celery_app = celery.Celery()
    _celery_app.config_from_object(config.get("CELERY_CONFIG"))
    _celery_app.set_default()
    return _celery_app









    # if user:
    #     if user.first_name and user.last_name:
    #         return user.first_name + " " + user.last_name
    #     else:
    #         return user.username
    # return None














def get_username() -> Optional[str]:
    """Get username if within the flask context, otherwise return noffin'"""
    try:
        return g.user.username
    except Exception:
        return None






def get_stacktrace():
    if current_app.config.get("SHOW_STACKTRACE"):
        return traceback.format_exc()

# @pysnooper.snoop()
def pic2html(output_arr,max_num=4,output_type="image"):
    # 要定格写，不然markdown不识别
    html = '''
<table> 
<tbody>
%s
</tbody>
</table>
    '''
    if output_type == "audio":
        audio_html = ''
        for i in range(len(output_arr)):
            one_audio_html = f'''
<tr> 
 {'<td> <audio controls><source src="%s" type="audio/mpeg"></audio> </td>' % (output_arr[i],)}
</tr> 
            '''
            audio_html+=one_audio_html
        html = html % audio_html
        return html

    if output_type=="image":
        if len(output_arr)==1:
            one_img_html = f'''
<tr> 
 {'<td> <a href="%s"><img width="300px" src="%s" /></a> </td>'%(output_arr[0],output_arr[0])}
</tr> 
        '''
            html = html%one_img_html
        if len(output_arr)==2:
            one_img_html = f'''
<tr> 
 {'<td> <a href="%s"><img width="300px" src="%s" /></a> </td>' % (output_arr[0], output_arr[0])}
 {'<td> <a href="%s"><img width="300px" src="%s" /></a> </td>' % (output_arr[1], output_arr[1])}
</tr> 
        '''
            html = html % one_img_html
        if len(output_arr)==3 and max_num<5:
            one_img_html = f'''
<tr> 
 {'<td> <a href="%s"><img width="300px" src="%s" /></a> </td>' % (output_arr[0], output_arr[0])}
 {'<td> <a href="%s"><img width="300px" src="%s" /></a> </td>' % (output_arr[1], output_arr[1])}
</tr> 
<tr> 
 {'<td> <a href="%s"><img width="300px" src="%s" /></a> </td>' % (output_arr[2], output_arr[2])}
</tr> 
        '''
            html = html % one_img_html
        if len(output_arr)==4 and max_num<5:
            one_img_html = f'''
<tr> 
 {'<td> <a href="%s"><img width="300px" src="%s" /></a> </td>' % (output_arr[0], output_arr[0])}
 {'<td> <a href="%s"><img width="300px" src="%s" /></a> </td>' % (output_arr[1], output_arr[1])}
</tr> 
<tr> 
 {'<td> <a href="%s"><img width="300px" src="%s" /></a> </td>' % (output_arr[2], output_arr[2])}
 {'<td> <a href="%s"><img width="300px" src="%s" /></a> </td>' % (output_arr[3], output_arr[3])}
</tr> 
        '''
            html = html % one_img_html
        return html



# @pysnooper.snoop()
def check_resource_memory(resource_memory, src_resource_memory=None):
    from myapp import conf

    # @pysnooper.snoop()
    def check_max_memory(resource, src_resource=None):
        if not resource:
            return resource
        src_resource_int = 0
        if src_resource and 'G' in src_resource:
            src_resource_int = int(float(src_resource.replace('G', '')) * 1000)
        elif src_resource and 'M' in src_resource:
            src_resource_int = int(src_resource.replace('M', ''))
        elif src_resource:
            src_resource_int = float(src_resource)

        src_resource_int = math.ceil(src_resource_int/1000)

        resource_int = 0
        if resource and 'G' in resource:
            resource_int = int(float(resource.replace('G', '')) * 1000)
        if resource and 'M' in resource:
            resource_int = int(resource.replace('M', ''))

        resource_int = math.ceil(resource_int/1000)

        MAX_TASK_MEM = conf.get('MAX_TASK_MEM', 100)
        #  如果是变小了，可以直接使用，这是因为最大值可能是admin设置的。普通用户只能调小
        if resource_int <= src_resource_int:
            return resource

        if resource_int >= MAX_TASK_MEM >= src_resource_int:
            # flash(_('占用memory算力超过管理员设定的最大值，系统已自动配置memory为最大值') + str(MAX_TASK_MEM), category='warning')
            return f"{MAX_TASK_MEM}G"

        if resource_int >=src_resource_int >=MAX_TASK_MEM:
            # flash(_('占用memory算力超过管理员设定的最大值，系统已自动配置memory为原有值') + str(math.ceil(src_resource_int))+"G",category='warning')
            return f"{math.ceil(src_resource_int)}G"

        return resource

    resource = resource_memory.upper().replace('-', '~').replace('_', '~').strip()
    if not "~" in resource:
        pattern = '^[0-9]+[GM]$'  # 匹配字符串
        match_obj = re.match(pattern=pattern, string=resource)
        if not match_obj:
            raise MyappException('resource memory input not valid')
        if hasattr(g,'user') and not g.user.is_admin():
            resource = check_max_memory(resource, src_resource_memory)
        else:
            resource = resource
        return resource
    else:
        pattern = '^[0-9]+[GM]~[0-9]+[GM]$'  # 匹配字符串
        match_obj = re.match(pattern=pattern, string=resource)
        if not match_obj:
            raise MyappException('resource memory input not valid')
        if hasattr(g,'user') and not g.user.is_admin():
            min = check_max_memory(resource.split('~')[0])
            max = check_max_memory(resource.split('~')[1])
            resource = str(min) + "~" + str(max)
        else:
            min = resource.split('~')[0]
            max = resource.split('~')[1]
            resource = str(min) + "~" + str(max)
        return resource


def check_resource_cpu(resource_cpu, src_resource_cpu=None):
    from myapp import conf

    def check_max_cpu(resource, src_resource=None):
        resource_int = float(resource) if resource else 0
        src_resource_int = float(src_resource) if src_resource else 0
        MAX_TASK_CPU = float(conf.get('MAX_TASK_CPU',50))

        if resource_int <= src_resource_int:
            return resource

        if resource_int >= src_resource_int >= MAX_TASK_CPU:
            # flash(_('占用cpu算力超过管理员设定的最大值，系统已自动配置cpu为原有值') + str(src_resource), category='warning')
            return src_resource

        if resource_int >=MAX_TASK_CPU >=src_resource_int:
            # flash(_('占用cpu算力超过管理员设定的最大值，系统已自动配置cpu为最大值') + str(MAX_TASK_CPU),category='warning')
            return str(MAX_TASK_CPU)

        return resource

    resource = resource_cpu.upper().replace('-', '~').replace('_', '~').strip()
    if not "~" in resource:
        pattern = '^[0-9\\.]+$'  # 匹配字符串
        match_obj = re.match(pattern=pattern, string=resource)
        if not match_obj:
            raise MyappException('resource cpu input not valid')
        if hasattr(g,'user') and not g.user.is_admin():
            resource = check_max_cpu(resource, src_resource_cpu)
        else:
            resource = resource
        return resource
    else:
        pattern = '^[0-9\\.]+~[0-9\\.]+$'  # 匹配字符串
        match_obj = re.match(pattern=pattern, string=resource)
        if not match_obj:
            raise MyappException('resource cpu input not valid')
        try:
            resource = "%.1f~%.1f" % (float(resource.split("~")[0]), float(resource.split("~")[1]))
        except Exception:
            raise MyappException('resource cpu input not valid')
        if hasattr(g,'user') and not g.user.is_admin():
            min = check_max_cpu(resource.split('~')[0])
            max = check_max_cpu(resource.split('~')[1])
            resource = str(min) + "~" + str(max)
        else:
            min = resource.split('~')[0]
            max = resource.split('~')[1]
            resource = str(min) + "~" + str(max)
        return resource

# @pysnooper.snoop()
def check_resource_gpu(resource_gpu, src_resource_gpu=None):
    from myapp import conf

    def check_max_gpu(gpu_num, src_gpu_num=0):

        MAX_TASK_GPU = int(conf.get('MAX_TASK_GPU',8))

        if gpu_num <= src_gpu_num:
            return gpu_num

        if gpu_num >= src_gpu_num >= MAX_TASK_GPU:
            return src_gpu_num

        if gpu_num >=MAX_TASK_GPU >=src_gpu_num:
            return str(MAX_TASK_GPU)

        return gpu_num

    gpu_num, gpu_type, resource_name = get_gpu(resource_gpu)
    if 0 < gpu_num < 1:
        # 小数卡（vGPU）不经整数上限收敛，原样透传给 py_k8s 转换资源请求
        return str(resource_gpu)
    gpu_num = int(gpu_num)

    src_gpu_num = 0
    if src_resource_gpu:
        src_gpu_num, _, _ = get_gpu(src_resource_gpu)
        src_gpu_num = int(src_gpu_num)

    if hasattr(g,'user') and not g.user.is_admin():
        resource_gpu = check_max_gpu(gpu_num, src_gpu_num)
        if gpu_type:
            resource_gpu = str(resource_gpu)+f'({gpu_type})'
    else:
        resource_gpu = resource_gpu

    return str(resource_gpu)



def checkip(ip):
    import re
    if ":" in ip:
        ip = ip[:ip.index(':')]
    if '|' in ip:
        ip = ip.split('|')[0]   # 内网ip|公网域名
    p = re.compile('^((25[0-5]|2[0-4]\d|[01]?\d\d?)\.){3}(25[0-5]|2[0-4]\d|[01]?\d\d?)$')
    if p.match(ip):
        return True
    else:
        return False


def get_gpu(resource_gpu,resource_name=None):
    """解析任务 GPU 申请，返回 (gpu_num, gpu_type, resource_name)。

    支持（04-管理.md G2-4）：
    - 非负整数整卡：`2`、`1(V100)`（厂商缺省 nvidia，旧路径行为不变）
    - 共享模式：`-1`（透传给 launcher 的 privileged 共享分支，平台不占资源请求）
    - 厂商,卡型：`2(ascend,910B)`（厂商查 GPU_RESOURCE_MAP 得扩展资源名，缺省 nvidia 向后兼容）
    resource_name 优先取入参，其次按厂商映射；VGPU_RESOURCE（HAMi 环境受限档）在共享模式覆盖资源名。
    """
    from myapp import conf
    resource_map = conf.get('GPU_RESOURCE_MAP', {}) or {}
    gpu_num = 0
    vendor = None

    if not resource_name:
        resource_name = resource_map.get('nvidia', 'nvidia.com/gpu')

    gpu_type = None
    inner = None
    if resource_gpu:
        # 英文括号
        if '(' in resource_gpu:
            inner = re.findall(r"\((.+?)\)", resource_gpu)
            inner = inner[0] if inner else None
        # 中文括号
        elif '（' in resource_gpu:
            inner = re.findall(r"（(.+?)）", resource_gpu)
            inner = inner[0] if inner else None

        if inner:
            # `vendor,card_type`：厂商显式（如 ascend,910B）；否则整括号是卡型（如 V100，vendor 缺省 nvidia）
            if ',' in inner:
                vendor, card_type = inner.split(',', 1)
                vendor = (vendor or '').strip().lower()
                card_type = (card_type or '').strip()
                gpu_type = card_type if card_type else None
            else:
                gpu_type = inner
                # 国产算力申请写法 `1(npu910)` / `1(dcu)`：单括号内是 GPU_RESOURCE_MAP 的 key → 作为厂商映射（非卡型）
                if inner.lower() in resource_map and not vendor:
                    vendor = inner.lower()
                    gpu_type = None
            if vendor and vendor not in resource_map:
                raise ValueError("GPU vendor %r not in GPU_RESOURCE_MAP: %s" % (vendor, ','.join(resource_map)))

        # 处理中文括号，和英文括号
        resource_gpu = resource_gpu[0:resource_gpu.index('(')] if '(' in resource_gpu else resource_gpu
        resource_gpu = resource_gpu[0:resource_gpu.index('（')] if '（' in resource_gpu else resource_gpu
        resource_gpu = resource_gpu.strip()
        if resource_gpu:
            if resource_gpu == '-1':
                gpu_num = -1  # 共享模式：占位 G2-4，具体由 launcher 消费端处置
            elif not re.fullmatch(r"\d+(\.\d+)?", resource_gpu):
                raise ValueError("GPU resource only supports non-negative integer/fractional quantities or -1 for shared")
            else:
                gpu_num = float(resource_gpu)
                if gpu_num.is_integer():
                    gpu_num = int(gpu_num)
                elif not 0 < gpu_num < 1:
                    # 小数卡（vGPU）：0<N<1，由 py_k8s 按 VGPU_DRIVE_TYPE 转换资源请求
                    raise ValueError("小数卡 GPU 申请必须在 (0,1) 区间，当前值：%s" % resource_gpu)

    gpu_type = gpu_type.upper() if gpu_type else None

    # 厂商显式 → 查映射得扩展资源名；共享 -1 且配置了 VGPU_RESOURCE（HAMi 环境受限档）→ 覆盖资源名
    if vendor:
        resource_name = resource_map.get(vendor, resource_name)
    elif gpu_num == -1:
        from myapp.utils import gpu as gpu_util
        vgpu_name = gpu_util.vgpu_resource_name()
        if vgpu_name:
            resource_name = vgpu_name

    return gpu_num, gpu_type, resource_name

# 按expand字段中index字段进行排序
def sort_expand_index(items):
    all = {
        0: []
    }
    for item in items:
        try:
            if item.expand:
                index = float(json.loads(item.expand).get('index', 0))
                if index:
                    if index in all:
                        all[index].append(item)
                    else:
                        all[index] = [item]
                else:
                    all[0].append(item)
            else:
                all[0].append(item)
        except Exception as e:
            print(e)
    back = []
    for index in sorted(all):
        back.extend(all[index])
        # 当有小数的时候自动转正
        # if float(index)!=int(index):
        #     pass
    return back


# 生成前端锁需要的扩展字段
# @pysnooper.snoop()
def fix_task_position(pipeline, tasks, expand_tasks):
    for task_name in tasks:
        task = tasks[task_name]

    # print(pipeline['dag_json'])
    dag_json = json.loads(pipeline['dag_json'])
    dag_json_sorted = sorted(dag_json.items(), key=lambda item: item[0])
    dag_json = {}
    for item in dag_json_sorted:
        dag_json[item[0]] = item[1]

    # 设置节点的位置
    def set_position(task_id, x, y):
        for task in expand_tasks:
            if str(task_id) == task['id']:
                task['position']['x'] = x
                task['position']['y'] = y

    def read_position(task_id):
        for task in expand_tasks:
            if str(task_id) == task['id']:
                return task['position']['x'], task['position']['y']

    # 检查指定位置是否存在指定节点
    def has_exist_node(x, y, task_id):
        for task in expand_tasks:
            if 'position' in task:
                if int(x) == int(task['position']['x']) and int(y) == int(task['position']['y']) and task['id'] != str(task_id):
                    return True
        return False

    # 生成下行链路图
    for task_name in dag_json:
        dag_json[task_name]['downstream'] = []
        for task_name1 in dag_json:
            if task_name in dag_json[task_name1].get("upstream", []):
                dag_json[task_name]['downstream'].append(task_name1)

    # 获取节点下游节点总数目
    def get_down_node_num(task_name):
        down_nodes = dag_json[task_name].get('downstream', [])
        if down_nodes:
            return len(down_nodes) + sum([get_down_node_num(node) for node in down_nodes])
        else:
            return 0

    # 计算每个根节点的下游叶子总数
    has_change = True
    root_num = 0
    root_nodes = []
    for task_name in dag_json:
        task = dag_json[task_name]
        # 为根节点记录第几颗树和deep
        if not task.get("upstream", []):
            root_num += 1
            task['deep'] = 1
            root_nodes.append(task_name)
            dag_json[task_name]['total_down_num'] = get_down_node_num(task_name)

    root_nodes = sorted(root_nodes, key=lambda task_name: dag_json[task_name]['total_down_num'], reverse=True)  # 按子孙数量排序
    # print(root_nodes)
    for i in range(len(root_nodes)):
        dag_json[root_nodes[i]]['index'] = i

    # 更新叶子深度和树index，下游节点总数目
    max_deep = 1
    while (has_change):
        has_change = False
        for task_name in dag_json:
            task = dag_json[task_name]
            downstream_tasks = dag_json[task_name]['downstream']

            # 配置全部下游节点总数
            if 'total_down_num' not in dag_json[task_name]:
                has_change = True
                dag_json[task_name]['total_down_num'] = get_down_node_num(task_name)

            for downstream_task_name in downstream_tasks:
                # 新出现的叶子节点，直接deep+1
                if 'deep' not in dag_json[downstream_task_name]:
                    has_change = True
                    if 'deep' in task:
                        dag_json[downstream_task_name]['deep'] = 1 + task['deep']
                        if max_deep < (1 + task['deep']):
                            max_deep = 1 + task['deep']
                else:
                    # 旧叶子，可能节点被多个不同deep的上游引导，使用deep最大的做为引导
                    if dag_json[downstream_task_name]['deep'] < task['deep'] + 1:
                        has_change = True
                        dag_json[downstream_task_name]['deep'] = 1 + task['deep']
                        if max_deep < (1 + task['deep']):
                            max_deep = 1 + task['deep']

                # 叶子节点直接采用根节点的信息。有可能是多个根长出来的，选择index最小的根
                if 'index' not in dag_json[downstream_task_name]:
                    has_change = True
                    if 'index' in task:
                        dag_json[downstream_task_name]['index'] = task['index']
                else:
                    if task['index'] > dag_json[downstream_task_name]['index']:
                        has_change = True
                        dag_json[downstream_task_name]['index'] = task['index']

    # print(dag_json)
    # 根据上下行链路获取位置
    start_x = 50
    start_y = 50

    # 先把根的位置弄好，子节点多的排在左侧前方。

    # @pysnooper.snoop()
    def set_downstream_position(task_name):
        downstream_tasks = [x for x in dag_json[task_name]['downstream'] if dag_json[x]['index'] == dag_json[task_name]['index']]  # 获取相同树的下游节点
        downstream_tasks = sorted(downstream_tasks, key=lambda temp: dag_json[temp]['total_down_num'], reverse=True)  # 按子孙数目排序
        for i in range(len(downstream_tasks)):
            downstream_task = downstream_tasks[i]
            y = dag_json[downstream_task]['deep'] * 100 - 50
            # 获取前面的树有多少同一层叶子
            front_task_num = 0
            for temp in dag_json:
                # print(dag_json[temp]['index'],dag_json[task_name]['index'], dag_json[temp]['deep'],dag_json[task_name]['deep'])
                if dag_json[temp]['index'] < dag_json[downstream_task]['index'] and dag_json[temp]['deep'] == dag_json[downstream_task]['deep']:
                    front_task_num += 1
            front_task_num += i
            # y至少要操作他的上游节点的最小值。下游节点有多上上游节点时，靠左排布
            up = min([read_position(tasks[task_name]['id'])[0] for task_name in dag_json[downstream_task]['upstream']])  # 获取这个下游节点的全部上游节点的x值
            x = max(up,400*front_task_num+50)
            # x = 400*front_task_num+50
            set_position(str(tasks[downstream_task]['id']), x, y)

        # 布局下一层
        for temp in downstream_tasks:
            set_downstream_position(temp)

    # print(dag_json)
    # 一棵树一棵树的构建。优先布局下游叶子节点数量大的
    for task_name in root_nodes:
        task_id = str(tasks[task_name]['id'])
        set_position(task_id, start_x, start_y)
        start_x += 400
        set_downstream_position(task_name)

    return expand_tasks



def hive_create_sql_demo():
    sql = '''create table if not exists test_table(
    ftime int comment '分区时间',
    event_time string comment '事件时间戳'
    ) comment 'test'
    PARTITION BY LIST( ftime )
            (
                PARTITION p_20210925 VALUES IN ( 20210925 ),
                PARTITION default
            );
'''
    return sql


import subprocess


def run_shell(shell):
    cmd = subprocess.Popen(shell, stdin=subprocess.PIPE, stderr=sys.stderr, close_fds=True,
                           stdout=sys.stdout, universal_newlines=True, shell=True, bufsize=1)

    cmd.communicate()
    return cmd.returncode

# 将json的文本中的全部unicode_escape编码的文本转换回中文
def decode_unicode_escape(data):
    if isinstance(data, str):
        return data.encode('utf-8').decode('unicode_escape')
    elif isinstance(data, dict):
        return {decode_unicode_escape(key): decode_unicode_escape(value) for key, value in data.items()}
    elif isinstance(data, list):
        return [decode_unicode_escape(item) for item in data]
    else:
        return data

# 获取一个host 配置中的url信息
def split_url(url):
    if not url:
        return '','',''
    if url[0]=='/':
        return '','',url
    if url[0]==':':
        url=url[1:]
        port = url.split("/")[0]
        return '',port,url[len(port):]
    url=url.replace('http://','').replace('https://','')
    if '/' in url:
        host_port = url[:url.index('/')]
        path = url.replace(host_port,'')
        if ':' in host_port:
            host,port = host_port.split(":")[0],host_port.split(":")[1]
        else:
            host, port = host_port,''
        return host,port,path
    else:
        if ':' in url:
            host,port = url.split(":")[0],url.split(":")[1]
        else:
            host, port = url,''
        return host,port,''

# 获取指定端口以后的5个非黑名单端口
def parse_port_formula(port_expr, object_id):
    """安全求值端口表达式（如 '10000+10*ID'）：ID 代入 object_id，仅允许整数与 + - * // % 运算。

    禁止 eval（配置表达式不应具备任意代码执行能力）；非法表达式抛 ValueError。
    """
    expr = str(port_expr).replace('ID', str(int(object_id)))
    try:
        tree = ast.parse(expr, mode='eval')
    except SyntaxError as exc:
        raise ValueError('非法端口表达式: %r (%s)' % (port_expr, exc))

    def _eval(node):
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
            return node.value
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            val = _eval(node.operand)
            return val if isinstance(node.op, ast.UAdd) else -val
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.FloorDiv, ast.Mod)):
            left, right = _eval(node.left), _eval(node.right)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if right == 0:
                raise ValueError('端口表达式除零: %r' % port_expr)
            return left // right if isinstance(node.op, ast.FloorDiv) else left % right
        raise ValueError('非法端口表达式: %r（仅允许整数与 + - * // %% 运算）' % port_expr)

    return _eval(tree)


def get_not_black_port(port):
    from myapp import conf
    black_port = conf.get('BLACK_PORT',[10250])
    meet_port = []
    while len(meet_port)<5:
        if port not in black_port:
            meet_port.append(port)
        port+=1
    return meet_port

def test_database_connection(url):
    from sqlalchemy import create_engine
    from sqlalchemy.exc import OperationalError
    try:
        engine = create_engine(url)
        conn = engine.connect()
        conn.close()
        return True
    except OperationalError:
        return False

import zipfile

# @pysnooper.snoop()
def table_html(csv_path,features=None,zip_file=None):  # zip_file 用来表示文件是不是相对于某个压缩文件来说的

    # 使用Styler进行样式定制
    style =  [
        {'selector': 'thead th', 'props': [('background-color', '#4CAF50'), ('color', 'white')]},
        {'selector': 'tbody tr:nth-child(even)', 'props': [('background-color', '#f2f2f2')]},
        {'selector': 'tbody tr:hover', 'props': [('background-color', '#ddd')]}
    ]
    properties = {
        'border': '1px solid black',
        'padding': '10px',
        'text-align': 'left'
    }


    if zip_file and os.path.exists(zip_file):
        # 打开ZIP文件
        with zipfile.ZipFile(zip_file, 'r') as zip_ref:
            # 读取ZIP文件中的csv文件
            with zip_ref.open(csv_path) as csv_file:
                string_data = io.StringIO(csv_file.read().decode('utf-8'))
                df = pandas.read_csv(string_data).head(10)

    else:
        df = pandas.read_csv(csv_path).head(10)

    if not features:
        return df.style.set_table_styles(style).set_properties(**properties).to_html(bold_headers=True)
        # return df.to_html()
    import base64

    def media_to_html(path, kind):
        """本地/zip 内图片或音频转 base64 data URI 标签；远程 URL 原样引用，缺失文件回退原 path。"""
        if "http://" in path or "https://" in path:
            if kind == 'image':
                return f'<img src="{path}" width="100"/>'
            return f'<audio controls><source src="{path}" type="audio/mpeg"></audio>'

        real_path = os.path.join(os.path.dirname(csv_path), path)
        if zip_file:
            try:
                with zipfile.ZipFile(zip_file, 'r') as zip_ref:
                    with zip_ref.open(real_path, mode='r') as media_file:
                        raw = media_file.read()
            except KeyError:
                return path
        else:
            if not os.path.exists(real_path):
                return path
            with open(real_path, "rb") as media_file:
                raw = media_file.read()

        extension = os.path.splitext(real_path)[1].strip('.')
        encoded_string = base64.b64encode(raw).decode()
        if kind == 'image':
            return f'<img src="data:image/{extension};base64,{encoded_string}" width="100"/>'
        return f'<audio controls><source src="data:audio/{extension};base64,{encoded_string}" type="audio/mpeg"></audio>'

    def image_to_html(path):
        return media_to_html(path, 'image')

    def audio_to_html(path):
        return media_to_html(path, 'audio')

    def video_to_html(url):
        return f'<video src="{url}" width="320" height="240" controls>video</video>'

    columns = df.columns
    for col in columns:
        _type = features.get(col,{}).get('_type','Value')
        if _type.lower()=='image':
            df[col] = df[col].apply(image_to_html)
        if _type.lower()=='audio':
            df[col] = df[col].apply(audio_to_html)
        if _type.lower()=='video':
            df[col] = df[col].apply(video_to_html)

    if style:
        return df.style.set_table_styles(style).set_properties(**properties).to_html(bold_headers=True)
    else:
        return df.to_html(escape=False,bold_rows=False,border=1)

# @pysnooper.snoop()
def notebook_cascade_demo(NOTEBOOK_IMAGES):
    options=[]
    if not NOTEBOOK_IMAGES:
        options = [
            {
                "id": "zhejiang",
                "value": "Zhejiang",
                "children": [
                    {
                        "value": "hangzhou",
                        "label": "Hangzhou",
                        "children": [
                            {
                                "value": "xihu",
                                "label": "West Lake",
                            },
                        ],
                    },
                ],
            },
            {
                "id": "jiangsu",
                "value": "Jiangsu",
                "children": [
                    {
                        "value": "nanjing",
                        "label": "Nanjing",
                        "children": [
                            {
                                "value": "zhonghuamen",
                                "label": "Zhong Hua Men",
                            },
                        ],
                    },
                ],
            },
        ]
    else:
        for key in NOTEBOOK_IMAGES:

            if type(NOTEBOOK_IMAGES[key])==str:
                one_key = {
                    "id": NOTEBOOK_IMAGES[key],
                    "value": key,
                }
            else:
                one_key1_arr=[]
                for key1 in NOTEBOOK_IMAGES[key]:
                    if type(NOTEBOOK_IMAGES[key][key1])==str:
                        one_key1 = {
                            "label": key1,
                            "id": NOTEBOOK_IMAGES[key][key1],
                            "value": NOTEBOOK_IMAGES[key][key1],
                        }
                    else:
                        one_key2_arr=[]
                        for key2 in NOTEBOOK_IMAGES[key][key1]:
                            one_key2 = {
                                "label": key2,
                                "id": NOTEBOOK_IMAGES[key][key1][key2],
                                "value": str(NOTEBOOK_IMAGES[key][key1][key2]),
                            }
                            one_key2_arr.append(one_key2)
                        one_key1={
                            "label": key1,
                            "value": key1,
                            "children": one_key2_arr
                        }
                    one_key1_arr.append(one_key1)

                one_key = {
                    "id": key,
                    "value": key,
                    "children": one_key1_arr
                }

            options.append(one_key)
        pass
    # print("options:",options)
    return options


# 从网络下载文件
def download_file(url,local_dir):
    import requests
    def download_file(url, local_filename):
        # 发送HTTP GET请求
        response = requests.get(url, stream=True)

        # 确保请求成功
        if response.status_code == 200:
            with open(local_filename, 'wb') as f:
                for chunk in response.iter_content(chunk_size=8192):
                    f.write(chunk)
            print(f"文件已成功下载并保存为 {local_filename}")
            return local_filename
        else:
            print(f"下载失败，状态码：{response.status_code}")
            return ''

    # 示例用法
    os.makedirs(local_dir,exist_ok=True)

    local_filename = os.path.join(local_dir,url.split('/')[-1])  # 使用URL中的文件名

    local_filename = download_file(url, local_filename)
    return local_filename


# 多个volume_mount 合并在一起的写法，不能有相同mount的点
def merge_volume_mount(*args):
    volume_mount_arr = []
    all_mount = []
    for volume_mount in args:
        if volume_mount.strip():
            volume_mount = re.split(',|;', volume_mount.strip())
            for volume in volume_mount:
                if ':' in volume:
                    mount = volume.split(':')[-1].strip('/')
                    if mount not in all_mount:
                        all_mount.append(mount)
                        volume_mount_arr.append(volume)
                    else:
                        pass
    return ','.join(volume_mount_arr).strip(',')




# 根据某个字段的值打开jupyter
def open_jupyter(label,dom_name=None):
    if dom_name:
        return f'''<a href="#" onclick="const path = document.getElementById('form_in_modal_{dom_name}')?.value || '/mnt/{{{{creator}}}}'; window.open(`/notebook_modelview/api/entry/jupyter?file_path=${{encodeURIComponent(path)}}`, '_blank'); return false;"> {label}</a>'''
    else:
        return f'<a target="_blank" href="/notebook_modelview/api/entry/jupyter?file_path=/mnt/{{{{creator}}}}/">{label}</a>'

# nodeSelector中org为逗号分隔数组
def get_node_selector(node_selector):
    nodeSelector = {}
    nodeAffinity = {}
    if node_selector and '=' in node_selector:
        for selector in re.split(';|\n|\t', node_selector):
            selector = selector.strip()
            if selector:
                if 'org' == selector.strip().split('=')[0].strip() and ',' in selector:
                    org = selector.strip().split('=')[1].strip().split(',')  # 资源组是个逗号分隔的数组
                    nodeAffinity={
                        "requiredDuringSchedulingIgnoredDuringExecution": {
                            "nodeSelectorTerms": [
                                {
                                    "matchExpressions": [
                                        {
                                            "key": "org",
                                            "operator": "In",
                                            "values": org
                                        }
                                    ]
                                }
                            ]
                        }
                    }
                else:
                    nodeSelector[selector.strip().split('=')[0].strip()] = selector.strip().split('=')[1].strip()

    return nodeSelector,nodeAffinity
