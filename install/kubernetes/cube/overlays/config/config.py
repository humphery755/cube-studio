

import imp
import json
import os
import shutil
import sys

from dateutil import tz

from flask_appbuilder.security.manager import (
    AUTH_DB,
    AUTH_LDAP,
    AUTH_OAUTH,
    AUTH_REMOTE_USER,
    AUTH_OID,
)
from myapp.stats_logger import DummyStatsLogger


# Realtime stats logger, a StatsD implementation exists
STATS_LOGGER = DummyStatsLogger()

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
if "MYAPP_HOME" in os.environ:
    DATA_DIR = os.environ["MYAPP_HOME"]
else:
    DATA_DIR = os.path.join(os.path.expanduser("~"), ".myapp")

APP_THEME = "readable.css"

FAB_UPDATE_PERMS=True
FAB_STATIC_FOLDER = BASE_DIR + "/static/appbuilder/"

MYAPP_WORKERS = 2  # deprecated
MYAPP_CELERY_WORKERS = 32  # deprecated

MYAPP_WEBSERVER_ADDRESS = "0.0.0.0"
MYAPP_WEBSERVER_PORT = 80

# 前面页面静态文件的缓存超时时间，单位s
MYAPP_WEBSERVER_TIMEOUT = 300


# Your App secret key
# 设置才能正常使用session
SECRET_KEY = "\2\1thisismyscretkey\1\2\e\y\y\h"  # noqa

# csv导出文件编码
CSV_EXPORT = {"encoding": "utf_8_sig"}
# Flask-WTF flag for CSRF
# 跨域配置
WTF_CSRF_ENABLED = False

# 跨域访问允许通过的站点
WTF_CSRF_EXEMPT_LIST = ["myapp.views.core.log"]

# 是否debug模式运行
DEBUG = os.environ.get("FLASK_ENV") == "development"
FLASK_USE_RELOAD = True

# Myapp allows server-side python stacktraces to be surfaced to the
# user when this feature is on. This may has security implications
# and it's more secure to turn it off in production settings.
SHOW_STACKTRACE = True


# ------------------------------
# GLOBALS FOR APP Builder
# ------------------------------
# 应用名
APP_NAME = "CubeStudio"

# 图标
APP_ICON = "/static/assets/images/myapp-logo.png"
APP_ICON_WIDTH = 126

# 配置logo点击后的跳转链接，例如'/welcome'  会跳转到'/myapp/welcome'
LOGO_TARGET_PATH = None


# ----------------------------------------------------
# 认证相关的配置
# ----------------------------------------------------
# 认证类型
# 经环境变量 AUTH_TYPE 配置化（值取名称字符串，如 'AUTH_LDAP'，缺省 AUTH_DB）。
# OID/LDAP/OAUTH/REMOTE_USER 均为 FAB 内建类型，register_views 已放开（见 security.py）。
AUTH_TYPE_MAP = {
    'AUTH_DB': AUTH_DB,
    'AUTH_LDAP': AUTH_LDAP,
    'AUTH_OAUTH': AUTH_OAUTH,
    'AUTH_REMOTE_USER': AUTH_REMOTE_USER,
    'AUTH_OID': AUTH_OID,
}
AUTH_TYPE = AUTH_TYPE_MAP.get(os.getenv('AUTH_TYPE', 'AUTH_DB'), AUTH_DB)

# Authentik 统一认证（AUTH_OAUTH 分支）。AUTH_TYPE=AUTH_OAUTH 时 FAB 按 OAUTH_PROVIDERS 装配
# authlib remote_app（server_metadata_url 即 OIDC discovery）。凭据经环境变量注入（不入库）：
#   AUTHENTIK_OIDC_CLIENT_ID / AUTHENTIK_OIDC_CLIENT_SECRET / AUTHENTIK_OIDC_METADATA_URL
OAUTH_PROVIDERS = [
    {
        'name': 'authentik',
        'icon': 'fa-sign-in',
        'token_key': 'access_token',
        'remote_app': {
            'server_metadata_url': os.getenv('AUTHENTIK_OIDC_METADATA_URL', ''),
            'client_id': os.getenv('AUTHENTIK_OIDC_CLIENT_ID', ''),
            'client_secret': os.getenv('AUTHENTIK_OIDC_CLIENT_SECRET', ''),
            'scope': 'openid profile email groups',
            'client_kwargs': {'code_challenge_method': 'S256'},
        },
    }
]
# OIDC 登录的角色映射表：userinfo groups claim 的组名 → FAB 角色（仅新建行施加，复用行不自动变更）。
AUTH_ROLE_MAP = {'cube-admin': 'Admin'}
# Authentik 组同步（项目组→Authentik 组）连接信息；任一为空 = 未配置（hooks WARN 跳过，命令显式报错）。
AUTHENTIK_BASE_URL = os.getenv('AUTHENTIK_BASE_URL', '')
AUTHENTIK_API_TOKEN = os.getenv('AUTHENTIK_API_TOKEN', '')

# ----------------------------------------------------
# RBAC 权限体系总开关（G1-1 灰度）
# False=现状恒放行（回退路径，与旧行为逐字节一致）；True=按 role→permission 矩阵校验
# （admin 恒过，非 admin 按授权矩阵放行/403）。可经环境变量灰度放量。
ENABLE_RBAC = os.getenv('ENABLE_RBAC', 'false').lower() == 'true'

# 多租户隔离（L29-4）：租户 = MyUser.org；False=现状不隔离；True=按租户收窄可见范围（utils/tenant.py）
ENABLE_MULTI_TENANT = os.getenv('ENABLE_MULTI_TENANT', 'false').lower() == 'true'

# Uncomment to setup Full admin role name
# AUTH_ROLE_ADMIN = 'Admin'

# 是否允许用户注册
AUTH_USER_REGISTRATION = False
# 注册用户的默认角色
AUTH_USER_REGISTRATION_ROLE = "Gamma"

# RECAPTCHA_PUBLIC_KEY = 'GOOGLE PUBLIC KEY FOR RECAPTCHA'
# RECAPTCHA_PRIVATE_KEY = 'GOOGLE PRIVATE KEY FOR RECAPTCHA'

# ---------------------------------------------------
# 语言翻译上的配置
# ---------------------------------------------------
# 默认使用的语言
BABEL_DEFAULT_LOCALE = os.getenv('LOCALE','zh')
# Your application default translation path
BABEL_DEFAULT_FOLDER = "myapp/translations"
# The allowed translation for you app（8 国语言：L41-1/L45-5）
LANGUAGES = {
    "en": {"flag": "us", "name": "English"},
    "zh": {"flag": "cn", "name": "Chinese"},
    "ja": {"flag": "jp", "name": "Japanese"},
    "ko": {"flag": "kr", "name": "Korean"},
    "fr": {"flag": "fr", "name": "French"},
    "de": {"flag": "de", "name": "German"},
    "es": {"flag": "es", "name": "Spanish"},
    "ru": {"flag": "ru", "name": "Russian"},
}

# WP-J3 IM 机器人接入配置（缺失时对应端点显式 503 报错）
WECHAT_TOKEN = os.getenv('WECHAT_TOKEN', '')
WECHAT_ENCODING_AES_KEY = os.getenv('WECHAT_ENCODING_AES_KEY', '')
WECHAT_APPID = os.getenv('WECHAT_APPID', '')
WECHAT_APPSECRET = os.getenv('WECHAT_APPSECRET', '')
WEWORK_TOKEN = os.getenv('WEWORK_TOKEN', '')
WEWORK_ENCODING_AES_KEY = os.getenv('WEWORK_ENCODING_AES_KEY', '')
WEWORK_CORPID = os.getenv('WEWORK_CORPID', '')
DINGTALK_APP_SECRET = os.getenv('DINGTALK_APP_SECRET', '')

# ---------------------------------------------------
# Feature flags
# ---------------------------------------------------
# Feature flags that are set by default go here. Their values can be
# For example, DEFAULT_FEATURE_FLAGS = { 'FOO': True, 'BAR': False } here
# and FEATURE_FLAGS = { 'BAR': True, 'BAZ': True } in myapp_config.py
# will result in combined feature flags of { 'FOO': True, 'BAR': True, 'BAZ': True }
DEFAULT_FEATURE_FLAGS = {
    # Experimental feature introducing a client (browser) cache
    "CLIENT_CACHE": False,
    "ENABLE_EXPLORE_JSON_CSRF_PROTECTION": False,
}

# A function that receives a dict of all feature flags
# (DEFAULT_FEATURE_FLAGS merged with FEATURE_FLAGS)
# can alter it, and returns a similar dict. Note the dict of feature
# flags passed to the function is a deepcopy of the dict in the config,
# and can therefore be mutated without side-effect
#
# GET_FEATURE_FLAGS_FUNC can be used to implement progressive rollouts,
# role-based features, or a full on A/B testing framework.
#
# from flask import g, request
# def GET_FEATURE_FLAGS_FUNC(feature_flags_dict):
#     feature_flags_dict['some_feature'] = g.user and g.user.id == 5
#     return feature_flags_dict
GET_FEATURE_FLAGS_FUNC = None

# ---------------------------------------------------
# 图片和文件相关的配置
# ---------------------------------------------------
# The file upload folder, when using models with files
UPLOAD_FOLDER = BASE_DIR + "/static/file/uploads/"
DOWNLOAD_FOLDER = BASE_DIR + "/static/file/download/"
DOWNLOAD_URL = "/static/file/download/"
# The image upload folder, when using models with images
IMG_UPLOAD_FOLDER = BASE_DIR + "/static/file/uploads/"

# The image upload url, when using models with images
IMG_UPLOAD_URL = "/static/file/uploads/"

# Setup image size default is (300, 200, True)
# IMG_SIZE = (300, 200, True)

# CORS Options
ENABLE_CORS = True
CORS_OPTIONS = {"supports_credentials":True}

# Chrome allows up to 6 open connections per domain at a time. When there are more
# than 6 slices in dashboard, a lot of time fetch requests are queued up and wait for
# next available socket. PR #5039 is trying to allow domain sharding for Myapp,
# and this feature will be enabled by configuration only (by default Myapp
# doesn't allow cross-domain request).
MYAPP_WEBSERVER_DOMAINS = None

# ---------------------------------------------------
# Time grain configurations
# ---------------------------------------------------
# List of time grains to disable in the application (see list of builtin
# time grains in myapp/db_engine_specs.builtin_time_grains).
# For example: to disable 1 second time grain:
# TIME_GRAIN_BLACKLIST = ['PT1S']
TIME_GRAIN_BLACKLIST = []

# Additional time grains to be supported using similar definitions as in
# myapp/db_engine_specs.builtin_time_grains.
# For example: To add a new 2 second time grain:
# TIME_GRAIN_ADDONS = {'PT2S': '2 second'}
TIME_GRAIN_ADDONS = {}

# Implementation of additional time grains per engine.
# For example: To implement 2 second time grain on clickhouse engine:
# TIME_GRAIN_ADDON_FUNCTIONS = {
#     'clickhouse': {
#         'PT2S': 'toDateTime(intDiv(toUInt32(toDateTime({col})), 2)*2)'
#     }
# }
TIME_GRAIN_ADDON_FUNCTIONS = {}

# Console Log Settings
ADDITIONAL_MODULE_DS_MAP = {}
ADDITIONAL_MIDDLEWARE = []

LOG_FORMAT = "%(asctime)s:%(levelname)s:%(name)s:%(message)s"
LOG_LEVEL = "INFO"

# ---------------------------------------------------
# Enable Time Rotate Log Handler
# ---------------------------------------------------
# LOG_LEVEL = DEBUG, INFO, WARNING, ERROR, CRITICAL
# 控制日志是否输出到文件
ENABLE_TIME_ROTATE = False
# 输出到文件的日志级别
TIME_ROTATE_LOG_LEVEL = "DEBUG"
# 日志地址
FILENAME = os.path.join(DATA_DIR, "myapp.log")
# 这意味着每天午夜时分，日志文件都会自动轮换
ROLLOVER = "midnight"
# 这意味着每天都会轮换一次日志文件
INTERVAL = 1
# 这意味着系统将保留最近 30 天的日志文件
BACKUP_COUNT = 30

# If defined, shows this text in an alert-warning box in the navbar
# one example use case may be "STAGING" to make it clear that this is
# not the production version of the site.
WARNING_MSG = None

# 自动添加到响应头的配置
HTTP_HEADERS = {
    "Access-Control-Allow-Origin":"*",
    "Access-Control-Allow-Methods":"*",
    "Access-Control-Allow-Headers":"*",
}


# A dictionary of items that gets merged into the Jinja context for
# SQL Lab. The existing context gets updated with this dictionary,
# meaning values for existing keys get overwritten by the content of this
# dictionary.
JINJA_CONTEXT_ADDONS = {}

# Roles that are controlled by the API / Myapp and should not be changes
# by humans.
ROBOT_PERMISSION_ROLES = ["Gamma", "Admin"]

CONFIG_PATH_ENV_VAR = "MYAPP_CONFIG_PATH"

# If a callable is specified, it will be called at app startup while passing
# a reference to the Flask app. This can be used to alter the Flask app
# in whatever way.
# example: FLASK_APP_MUTATOR = lambda x: x.before_request = f
FLASK_APP_MUTATOR = None

# Set this to false if you don't want users to be able to request/grant
ENABLE_ACCESS_REQUEST = True

# smtp server configuration
EMAIL_NOTIFICATIONS = False  # all the emails are sent using dryrun
SMTP_HOST = "localhost"
SMTP_STARTTLS = True
SMTP_SSL = False
SMTP_USER = ""
SMTP_PORT = 25
SMTP_PASSWORD = ""
SMTP_MAIL_FROM = ""


# Whether to bump the logging level to ERROR on the flask_appbuilder package
# Set to False if/when debugging FAB related issues like
# permission management
SILENCE_FAB = True

# The link to a page containing common errors and their resolutions
# It will be appended at the bottom of sql_lab errors.
TROUBLESHOOTING_LINK = ""

# CSRF token timeout, set to None for a token that never expires
WTF_CSRF_TIME_LIMIT = 60 * 60 * 24 * 7

# This link should lead to a page with instructions on how to gain access to a
PERMISSION_INSTRUCTIONS_LINK = ""

# Integrate external Blueprints to the app by passing them to your
# configuration. These blueprints will get integrated in the app
BLUEPRINTS = []

# When not using gunicorn, (nginx for instance), you may want to disable
# using flask-compress
ENABLE_FLASK_COMPRESS = True

# 任务的最小执行间隔min
PIPELINE_TASK_CRON_RESOLUTION = 10



EMAIL_REPORTS_USER = "admin"
EMAIL_REPORTS_SUBJECT_PREFIX = "[Report] "

# The webdriver to use for generating reports. Use one of the following
# firefox
#   Requires: geckodriver and firefox installations
#   Limitations: can be buggy at times
# chrome:
#   Requires: headless chrome
#   Limitations: unable to generate screenshots of elements
EMAIL_REPORTS_WEBDRIVER = "chrome"

# Any config options to be passed as-is to the webdriver
WEBDRIVER_CONFIGURATION = {}

# The base URL to query for accessing the user interface

# Send user to a link where they can report bugs
BUG_REPORT_URL = None
# Send user to a link where they can read more about Myapp
DOCUMENTATION_URL = None

# 前端静态文件的默认缓存时间
SEND_FILE_MAX_AGE_DEFAULT=300

try:
    if CONFIG_PATH_ENV_VAR in os.environ:
        # Explicitly import config module that is not in pythonpath; useful
        # for case where app is being executed via pex.
        print(
            "Loaded your LOCAL configuration at [{}]".format(
                os.environ[CONFIG_PATH_ENV_VAR]
            )
        )
        module = sys.modules[__name__]
        override_conf = imp.load_source(
            "myapp_config", os.environ[CONFIG_PATH_ENV_VAR]
        )
        for key in dir(override_conf):
            if key.isupper():
                setattr(module, key, getattr(override_conf, key))

    else:
        from myapp_config import *  # noqa
        import myapp_config

        print(
            "Loaded your LOCAL configuration at [{}]".format(myapp_config.__file__)
        )
except ImportError:
    pass


def get_env_variable(var_name, default=None):
    """Get the environment variable or raise exception."""
    try:
        return os.environ[var_name]
    except KeyError:
        if default is not None:
            return default
        else:
            error_msg = 'The environment variable {} was missing, abort...'.format(var_name)
            raise EnvironmentError(error_msg)

# 当前控制器所在的集群
ENVIRONMENT=get_env_variable('ENVIRONMENT','DEV').lower()

# 数据库链接相关配置
SQLALCHEMY_POOL_SIZE = 300
SQLALCHEMY_POOL_RECYCLE = 300  # 超时重连， 必须小于数据库的超时终端时间
SQLALCHEMY_MAX_OVERFLOW = 800
SQLALCHEMY_TRACK_MODIFICATIONS=False


# redis的配置
REDIS_PASSWORD = os.getenv('REDIS_PASSWORD', 'admin')   # default must set None
REDIS_HOST = os.getenv('REDIS_HOST', '127.0.0.1')
REDIS_PORT = os.getenv('REDIS_PORT', '6379')
SOCKETIO_MESSAGE_QUEUE = 'redis://:%s@%s:%s/2'%(REDIS_PASSWORD,REDIS_HOST,str(REDIS_PORT)) if REDIS_PASSWORD else 'redis://%s:%s/2'%(REDIS_HOST,str(REDIS_PORT))

# 数据库配置地址
SQLALCHEMY_DATABASE_URI = os.getenv('MYSQL_SERVICE','')

SQLALCHEMY_BINDS = {}
from celery.schedules import crontab

# 缓存配置
CACHE_DEFAULT_TIMEOUT = 60 * 60 * 24  # cache默认超时是24小时，一天才过期

CACHE_CONFIG = {
    'CACHE_TYPE': 'redis', # 使用 Redis
    'CACHE_REDIS_HOST': REDIS_HOST, # 配置域名
    'CACHE_REDIS_PORT': int(REDIS_PORT), # 配置端口号
    'CACHE_REDIS_URL':'redis://:%s@%s:%s/1'%(REDIS_PASSWORD,REDIS_HOST,str(REDIS_PORT)) if REDIS_PASSWORD else 'redis://%s:%s/1'%(REDIS_HOST,str(REDIS_PORT))   # 0，1为数据库编号（redis有0-16个数据库）
}
# 异步任务和定时任务配置
class CeleryConfig(object):
    # 任务队列
    broker_url = 'redis://:%s@%s:%s/0'%(REDIS_PASSWORD,REDIS_HOST,str(REDIS_PORT)) if REDIS_PASSWORD else 'redis://%s:%s/0'%(REDIS_HOST,str(REDIS_PORT))
    # celery_task的定义模块
    imports = (
        'myapp.tasks',
    )
    # 结果存储
    result_backend = 'redis://:%s@%s:%s/0'%(REDIS_PASSWORD,REDIS_HOST,str(REDIS_PORT)) if REDIS_PASSWORD else 'redis://%s:%s/0'%(REDIS_HOST,str(REDIS_PORT))
    worker_redirect_stdouts = True
    worker_redirect_stdouts_level = 'DEBUG'
    # celery worker每次去redis取任务的数量
    worker_prefetch_multiplier = 10
    # 每个worker执行了多少次任务后就会死掉，建议数量大一些
    worker_max_tasks_per_child = 12000
    # celery任务执行结果的超时时间
    result_expires = 3600
    # 单个任务的运行时间限制，否则会被杀死
    # task_time_limit = 600
    # 单个任务的运行时间限制，会报错，可以捕获。
    # task_soft_time_limit=3600
    # 任务完成前还是完成后进行确认
    task_acks_late = True
    task_send_sent_event = True
    # celery worker的并发数，默认是服务器的内核数目, 也是命令行 - c参数指定的数目
    # worker_concurrency = 4
    timezone = 'Asia/Shanghai'
    enable_utc = False
    # 任务失败或者超时也确认
    task_acks_on_failure_or_timeout = True
    broker_connection_retry_on_startup = True
    # worker 将不会存储任务状态并返回此任务的值
    task_ignore_result = True
    # celery是否拦截系统根日志
    # worker_hijack_root_logger = False
    # worker_log_format = "[%(asctime)s: %(levelname)s/%(processName)s] %(message)s"
    # worker_task_log_format="[%(asctime)s: %(levelname)s/%(processName)s]%(task_name)s: %(message)s"


    # 任务的限制，key是celery_task的name，值是限制配置
    task_annotations = {
        # 删除历史workflow，以及相关任务
        'task.delete_workflow': {
            'rate_limit': '1/h',
            'soft_time_limit': 600,  # 运行时长限制soft_time_limit 可以内catch
            "expires": 3600,   # 上一次的直接跳过
            'max_retries': 0,
            "reject_on_worker_lost": False
        },
        # 检查运行定时pipeline
        'task.make_timerun_config': {
            'rate_limit': '1/m',
            'soft_time_limit': 300,
            "expires": 300,
            'max_retries': 0,
            "reject_on_worker_lost": False
        },
        # 异步任务，检查在线构建镜像的docker pod
        'task.check_docker_commit': {
            'rate_limit': '1/s',
            'soft_time_limit': 600,
            "expires": 600,
            'max_retries': 0,
            "reject_on_worker_lost": False
        },
        # 异步任务，检查notebook在线构建pod
        'task.check_notebook_commit': {
            'rate_limit': '1/s',
            'soft_time_limit': 600,
            "expires": 600,
            'max_retries': 0,
            "reject_on_worker_lost": False
        },
        # 异步升级服务
        'task.upgrade_service': {
            'rate_limit': '1/s',
            'soft_time_limit': 3600,
            "expires": 3600,
            'max_retries': 0,
            "reject_on_worker_lost": False
        },
        # 异步查询k8s资源
        'task.get_k8s_resource': {
            'rate_limit': '1/s',
            'soft_time_limit': 300,
            "expires": 300,
            'max_retries': 0,
            "reject_on_worker_lost": False
        },
        # 上传workflow信息
        'task.upload_workflow': {
            'rate_limit': '10/s',
            'soft_time_limit': 600,
            "expires": 600,
            'max_retries': 0,
            "reject_on_worker_lost": False
        },
        'task.check_pod_terminating':{
            'rate_limit': '1/s',
            'soft_time_limit': 600,
            "expires": 600,
            'max_retries': 0,
            "reject_on_worker_lost": False
        },
        'task.exec_command': {
            'rate_limit': '1/s',
            'soft_time_limit': 600,
            "expires": 600,
            'max_retries': 0,
            "reject_on_worker_lost": False
        }
    }

    # 定时任务的配置项，key为celery_task的name，值是调度配置
    beat_schedule = {
        'task_delete_workflow': {
            'task': 'task.delete_workflow',   # 定时删除旧的workflow
            'schedule': crontab(minute='1'),
        },
        'task_make_timerun_config': {
            'task': 'task.make_timerun_config',  # 定时产生定时任务的yaml信息
            'schedule': crontab(minute='*/5'),
        },
        'task_delete_old_data': {
            'task': 'task.delete_old_data',   # 定时删除旧数据
            'schedule': crontab(minute='1', hour='1'),
        },
        'task_delete_notebook': {
            'task': 'task.delete_notebook',  # 定时停止notebook
            # 'schedule': 10.0,
            'schedule': crontab(minute='1', hour='4'),
        },
        'task_push_workspace_size': {
            'task': 'task.push_workspace_size',   # 定时推送用户文件大小
            # 'schedule': 10.0,
            'schedule': crontab(minute='10', hour='10'),
        },
        'task_check_pipeline_run':{
            'task':"task.check_pipeline_run",   # 定时检查pipeline的运行时长
            'schedule': crontab(minute='10', hour='11'),
        },
        'task_delete_debug_docker': {
            'task': 'task.delete_debug_docker',   # 定时删除debug的pod
            # 'schedule': 10.0,
            'schedule': crontab(minute='30', hour='23'),
        },
        'task_watch_gpu': {
            'task': 'task.watch_gpu',   # 定时推送gpu的使用情况
            'schedule': crontab(minute='10',hour='8-23/2'),
        },
        'task_adjust_node_resource': {
            'task': 'task.adjust_node_resource',  # 定时在多项目组间进行资源均衡
            'schedule': crontab(minute='*/10'),
        },
        'task_watch_pod_utilization': {
            'task': 'task.watch_pod_utilization',   # 定时推送低负载利用率的pod
            'schedule': crontab(minute='10',hour='11'),
        },
        "task_check_pod_terminating": {
            "task": "task.check_pod_terminating",
            'schedule': crontab(minute='*/10'),
        },
        "task_cronhpa": {
            "task": "task.cronhpa",   # 定时伸缩容：扫描 cronhpa 非空的推理服务按区间调副本
            'schedule': crontab(minute='*/5'),
        },
        "task_reconcile_workflow_status": {
            "task": "task.reconcile_workflow_status",   # BUG-008: 卡死/镜像异常态 workflow 状态校正
            'schedule': crontab(minute='*/2'),
        },
        "task_rental_auto_renew": {
            "task": "task.rental_auto_renew",   # WP-B2 租赁实例自动续费（ENABLE_RENTAL 开启时生效）
            'schedule': crontab(minute='*/10'),
        },
        "task_rental_arrears_release": {
            "task": "task.rental_arrears_release",   # WP-B2 租赁欠费释放
            'schedule': crontab(minute='5'),
        },
        "task_day_bill": {
            "task": "task.day_bill",   # WP-B1 日结账单（DOC-29：每天 03:10，金额取 OpenCost）
            'schedule': crontab(minute='10', hour='3'),
        },
    }

# WP-B1 计量计费（OpenCost 计量 + Lago 发票/钱包镜像 + 官方支付 SDK）
OPENCOST_API_URL = os.getenv('OPENCOST_API_URL', '')     # 空=未接入（/pod_modelview/api 显式报错）
OPENCOST_API_TOKEN = os.getenv('OPENCOST_API_TOKEN', '')
LAGO_API_URL = os.getenv('LAGO_API_URL', '')             # 空=未接入（发票开具显式报错）
LAGO_API_KEY = os.getenv('LAGO_API_KEY', '')
BILLING_CURRENCY = 'CNY'
OFFLINE_PAYMENT_PREFIX = 'CS'                            # 对公汇款识别码前缀（前缀+用户名+用户id）
OFFLINE_PAYMENT_ACCOUNT = {
    'account_name': os.getenv('OFFLINE_BANK_ACCOUNT_NAME', ''),
    'bank_name': os.getenv('OFFLINE_BANK_NAME', ''),
    'account_no': os.getenv('OFFLINE_BANK_ACCOUNT_NO', ''),
}
WECHATPAY_MCHID = os.getenv('WECHATPAY_MCHID', '')
WECHATPAY_APPID = os.getenv('WECHATPAY_APPID', '')
WECHATPAY_CERT_SERIAL_NO = os.getenv('WECHATPAY_CERT_SERIAL_NO', '')
WECHATPAY_APIV3_KEY = os.getenv('WECHATPAY_APIV3_KEY', '')
WECHATPAY_PRIVATE_KEY_PATH = os.getenv('WECHATPAY_PRIVATE_KEY_PATH', '')
WECHATPAY_CERT_DIR = os.getenv('WECHATPAY_CERT_DIR', '')
WECHATPAY_NOTIFY_URL = os.getenv('WECHATPAY_NOTIFY_URL', '')
ALIPAY_APP_ID = os.getenv('ALIPAY_APP_ID', '')
ALIPAY_PRIVATE_KEY_PATH = os.getenv('ALIPAY_PRIVATE_KEY_PATH', '')
ALIPAY_PUBLIC_KEY_PATH = os.getenv('ALIPAY_PUBLIC_KEY_PATH', '')
ALIPAY_GATEWAY = os.getenv('ALIPAY_GATEWAY', 'https://openapi.alipay.com/gateway.do')
ALIPAY_NOTIFY_URL = os.getenv('ALIPAY_NOTIFY_URL', '')
# 历史任务总和配额（资源小时/自然月，0=不限；配额行 max_history_* 优先）
MAX_HISTORY_TASK_CPU = 0
MAX_HISTORY_TASK_MEM = 0
MAX_HISTORY_TASK_GPU = 0

# WP-H 推理服务增强（均有缺省值）
OPEN_WEBUI_IMAGE = os.getenv('OPEN_WEBUI_IMAGE', 'ghcr.io/open-webui/open-webui:main')
OPEN_WEBUI_OPENAI_API_KEY = os.getenv('OPEN_WEBUI_OPENAI_API_KEY', 'sk-none')
TENSORBOARD_IMAGE = os.getenv('TENSORBOARD_IMAGE', 'tensorflow/tensorboard:latest')
TENSORBOARD_GATEWAY = os.getenv('TENSORBOARD_GATEWAY', 'kubeflow/kubeflow-gateway')
INFERENCE_GATEWAY = os.getenv('INFERENCE_GATEWAY', 'kubeflow/kubeflow-gateway')
# HPA 指标名（需与集群 Prometheus Adapter 指标对齐，可经环境覆盖）
INFERENCE_GPU_HPA_METRIC = os.getenv('INFERENCE_GPU_HPA_METRIC', 'container_gpu_usage')
INFERENCE_QPS_HPA_METRIC = os.getenv('INFERENCE_QPS_HPA_METRIC', 'istio_requests_per_second')
INFERENCE_METRIC_QUERIES = {}          # 自定义监控查询覆盖：{key: promql}
NOTEBOOK_TARGET_IMAGES = []            # 镜像保存后回写目标的镜像列表（空=沿用既有默认）

# WP-D 血缘（OpenLineage+Marquez）/ 大屏（Superset）/ 模型定义（ONNX）/ 监控（Prometheus）
BLOOD_JSON_PATH = os.getenv('BLOOD_JSON_PATH', '')      # 空=实时经 Marquez 查询；非空=读静态血缘 JSON
BLOOD_DEFAULT_NODE = os.getenv('BLOOD_DEFAULT_NODE', 'table_ods_user_log')
BLOOD_NAMESPACE = os.getenv('BLOOD_NAMESPACE', 'cube-studio')
MARQUEZ_URL = os.getenv('MARQUEZ_URL', 'http://marquez.marquez.svc:5000')
MARQUEZ_TIMEOUT = 10
SUPERSET_URL = os.getenv('SUPERSET_URL', 'http://superset.superset.svc:8088')
SUPERSET_USERNAME = os.getenv('SUPERSET_USERNAME', '')
SUPERSET_PASSWORD = os.getenv('SUPERSET_PASSWORD', '')
SUPERSET_TIMEOUT = 10
SUPERSET_DASHBOARDS = {}      # widget_id -> Superset 嵌入仪表盘 uuid
SUPERSET_DATASET_IDS = {}     # 平台行级裁剪用的数据集 id 映射
DASHBOARD_TITLE = 'CubeStudio 运营大屏'
DASHBOARD_SUBTITLE = '平台资源与任务总览'
MODEL_DEFINE_EXPORT_DIR = os.getenv('MODEL_DEFINE_EXPORT_DIR', '/data/k8s/kubeflow/global/model_define')
PROMETHEUS_TIMEOUT = 10

# WP-B2 算力租赁 / 存储租赁（L34-1/L35-1/L35-2/DOC-6）配置
ENABLE_RENTAL = os.getenv('ENABLE_RENTAL', 'false').lower() == 'true'
RENTAL_WORKSPACE_FREE_GB = 20                 # workspace 免费额度（G），额度内不出账
RENTAL_DATADISK_PRICE_PER_GB_HOUR = 0         # 数据盘单价（元/GB/小时）
RENTAL_STORAGE_MAX = 10000                    # 单盘容量上限（G）
RENTAL_NAMESPACE = 'rental'                   # 租赁实例/存储所在命名空间
RENTAL_PRICES = {}                            # 按 gpu-type 的每小时单价，如 {'V100': 16, 'T4': 9}
RENTAL_BILLING_PROVIDER = 'platform'          # platform（平台账本 Bill/余额）| external（开源计费客户端）
RENTAL_BILLING_CLIENT = ''                    # external 时必填 'module:attr'（WP-B1 选定计费系统的适配器）

 # 帮助文档地址，显示在web导航栏
DOCUMENTATION_URL='https://github.com/data-infra/cube-studio/wiki'
BUG_REPORT_URL = 'https://github.com/data-infra/cube-studio/issues/new'
GIT_URL = 'https://github.com/data-infra/cube-studio/tree/main'
AI_ASSISTANT_URL=''

# 标注平台（Label Studio）接入（myapp/utils/label_platform.py 消费）：URL=浏览器入口，空=未接入（菜单页给出可读提示）；
# HOST=后端可达的服务地址，配置后探测 /health 确认服务在线。生产由 Istio /labelstudio/ 转发，入口为同源路径；
# dev 可直连宿主机实例（http://localhost:8090/，跨源 iframe，需 LS 侧放行 frame-ancestors 与 CSRF 可信源）
# [overlay-only:LABEL_STUDIO] 生产默认入口（Istio 同源路径 + 集群内服务地址；sync_config.py 同步时整块保留）
LABEL_STUDIO_URL = os.getenv('LABEL_STUDIO_URL', '/labelstudio/')
LABEL_STUDIO_HOST = os.getenv('LABEL_STUDIO_HOST', 'http://labelstudio.kubeflow.svc.cluster.local:8080')
# [/overlay-only:LABEL_STUDIO]
# WP-K 标注管理：LS REST API Token（服务端代理调用，缺失时接口显式报错）与 webhook 回调校验令牌
LABEL_STUDIO_API_TOKEN = os.getenv('LABEL_STUDIO_API_TOKEN', os.getenv('LABEL_STUDIO_TOKEN', ''))
LABEL_STUDIO_WEBHOOK_TOKEN = os.getenv('LABEL_STUDIO_WEBHOOK_TOKEN', '')
# WP-J2 ETL 内置引擎（data_analysis / etl）：运行镜像与 K8s Job 资源（镜像由 images/data-analysis/build.sh 构建）
DATA_ANALYSIS_IMAGE = os.getenv('DATA_ANALYSIS_IMAGE', 'ccr.ccs.tencentyun.com/cube-studio/data-analysis-runner:20270101')
DATA_ANALYSIS_NAMESPACE = os.getenv('DATA_ANALYSIS_NAMESPACE', 'pipeline')
DATA_ANALYSIS_RESULTS_HOST_PATH = os.getenv('DATA_ANALYSIS_RESULTS_HOST_PATH', '/data/k8s/kubeflow/pipeline/pipeline_results')
DATA_ANALYSIS_CPU = os.getenv('DATA_ANALYSIS_CPU', '1')
DATA_ANALYSIS_MEMORY = os.getenv('DATA_ANALYSIS_MEMORY', '2Gi')
DATA_ANALYSIS_BACKOFF_LIMIT = 0

# WP-E AIHub / 自动学习（L57-1/L66-1/L71-1 等）配置（均有默认值）
AIHUB_CODE_DIR = os.getenv('AIHUB_CODE_DIR', '')          # 空=仓内 aihub/ 目录
AIHUB_DEFAULT_PROJECT = os.getenv('AIHUB_DEFAULT_PROJECT', 'public')
AIHUB_GATEWAY = os.getenv('AIHUB_GATEWAY', 'kubeflow/kubeflow-gateway')
AIHUB_GATEWAY_HOSTS = os.getenv('AIHUB_GATEWAY_HOSTS', '*')
AIHUB_ROUTE_TIMEOUT = os.getenv('AIHUB_ROUTE_TIMEOUT', '3000s')
AIHUB_REDIS_URL = os.getenv('AIHUB_REDIS_URL', '')        # 空=异步推理关闭（AIHub 运行时返回 503 明确文案）
AIHUB_JOB_TEMPLATE_PROJECT = os.getenv('AIHUB_JOB_TEMPLATE_PROJECT', '模型服务化')
AIHUB_MODEL_REGISTER_TEMPLATE = os.getenv('AIHUB_MODEL_REGISTER_TEMPLATE', 'model-register')
AIHUB_DEPLOY_TEMPLATE = os.getenv('AIHUB_DEPLOY_TEMPLATE', 'deploy-service')
AUTOML_TRAIN_TEMPLATE = os.getenv('AUTOML_TRAIN_TEMPLATE', 'automl-train')
AUTOML_DEPLOY_TEMPLATE = os.getenv('AUTOML_DEPLOY_TEMPLATE', 'deploy-service')
AUTOML_IMAGE = os.getenv('AUTOML_IMAGE', 'ccr.ccs.tencentyun.com/cube-studio/automl:20270101')
AUTOML_UPLOAD_MAX_MB = 200

# ETL 调度引擎 Airflow 对接（myapp/utils/etl_airflow_client.py 消费）：空 HOST=未接入，ETL 提交按钮不渲染；
# dev 在 .env.local 加 AIRFLOW_HOST/AIRFLOW_USER/AIRFLOW_PASSWD 即透传（run.sh load_env_file）
AIRFLOW_HOST=''
AIRFLOW_USER='admin'
AIRFLOW_PASSWD=''

ROBOT_PERMISSION_ROLES=[]   # 角色黑名单

FAB_API_MAX_PAGE_SIZE=2000    # 最大翻页数目，不设置的话就会是20
MAX_TASK_CPU=50  # 最大任务cpu申请值
MAX_TASK_MEM=100  # 最大任务内存申请值
MAX_TASK_GPU=8  # 平台单任务 GPU 申请上限，非 admin 超限自动收敛（消费方 utils/core.py check_resource_gpu）

# G2-3 并行任务资源配额：全局默认上限（0=不限制），项目组可用 expand.max_parallel_resources 按资源类型覆盖。
# 提交任务时聚合在跑 pod 的 CPU/内存/GPU 求和校验，超限显式拒绝（utils/resource_quota.check_parallel_quota 消费）。
# PARALLEL_TASK_QUOTA_BY：user=按提交用户聚合在跑任务（默认）| project=按资源组 org 聚合项目组在跑任务。
# 历史任务总和记 Phase 4 计费族联动；审批放行钩子由 G3-3 ENABLE_TASK_APPROVE 接入。
MAX_PARALLEL_TASK_CPU=0
MAX_PARALLEL_TASK_MEM=0
MAX_PARALLEL_TASK_GPU=0
PARALLEL_TASK_QUOTA_BY='user'

# G2-4 GPU/异构资源下发链路：
# 厂商→kubernetes 扩展资源名映射（core.get_gpu 消费；任务 GPU 申请 `2(厂商,卡型)` 查此表；厂商缺省 nvidia 向后兼容）
# 国产算力资源名按官方文档「国产GPU与ARM64适配总览」14 项预置（key 必须小写，节点 gpu-type 标签大写）
GPU_RESOURCE_MAP={
    'nvidia': 'nvidia.com/gpu',
    'gpu': 'nvidia.com/gpu',
    'mig': 'nvidia.com/mig-1g.5gb',
    'ascend': 'huawei.com/Ascend910',
    'npu910': 'huawei.com/Ascend910',
    'npu310': 'huawei.com/Ascend310',
    'npu310p': 'huawei.com/Ascend310P',
    'vnpu': 'huawei.com/Ascend910-5c.1cpu.16g',
    'dcu': 'hygon.com/dcu',
    'vdcu': 'hygon.com/dcunum',
    'vdcu1': 'hygon.com/dcu-share-30c-16g',
    'cambricon': 'cambricon.com/mlu',
    'mlu370': 'cambricon.com/mlu370',
    'mx': 'metax-tech.com/gpu',
    'xpu': 'kunlunxin.com/xpu',
    'mthread': 'mthreads.com/gpu',
    'gcu': 'enrigin.com.cn/gcu',
}
# RDMA 资源名：任务/notebook 填了 resource_rdma 后下发环境变量 KFJ_TASK_RESOURCE_RDMA 与 RDMA_RESOURCE_NAME；
# 默认空=未启用 RDMA（launcher 消费端在库，见 job-template）
RDMA_RESOURCE_NAME=''
# HAMi vGPU（环境受限档：无 HAMi 集群不可验，配置面先行）。共享 -1 模式且配置时覆盖扩展资源名
VGPU_RESOURCE=''              # HAMi vGPU 资源名，字符串或 {'vgpu': 'nvidia.com/vgpu'} 字典
VGPU_DRIVE_TYPE=''            # 驱动类型：vgpu（HAMi 百分比切分）/mgpu（腾讯 vcuda）/其他（按 VGPU_RESOURCE 申请 N×10）
# 集群模式（L31-1 边缘集群 / DOC-4 Serverless）：边缘模式下 notebook 代理 IP 走 SERVICE_EXTERNAL_IP 分支
ENABLE_EDGE_K8S = os.getenv('ENABLE_EDGE_K8S', 'false').lower() == 'true'
ENABLE_ALIYUN_SERVERLESS = os.getenv('ENABLE_ALIYUN_SERVERLESS', 'false').lower() == 'true'
ENABLE_TKE_SERVERLESS = os.getenv('ENABLE_TKE_SERVERLESS', 'false').lower() == 'true'
# serverless 集群 pod 适配（CLUSTERS[<name>]['CLUSTER_TYPE']='serverless' 时生效）：污点容忍与平台注解
SERVERLESS_TOLERATIONS = [
    {'key': 'virtual-kubelet.io/provider', 'operator': 'Exists', 'effect': 'NoSchedule'},
    {'key': 'eks.tke.cloud.tencent.com/node', 'operator': 'Exists', 'effect': 'NoSchedule'},
]
SERVERLESS_ANNOTATIONS = {}
ENABLE_TASK_APPROVE=False   # 是否启动任务申请授权，需要重写推送通知，由推送通知进行对接授权接口
# G3-3 任务资源审批：超配额提交生成待审批单时的审批人（逗号分隔用户名；空='admin' 平台管理员）
TASK_APPROVE_RECEIVERS=os.environ.get('TASK_APPROVE_RECEIVERS', '')

CELERY_CONFIG = CeleryConfig

REMEMBER_COOKIE_NAME="remember_token"   # 使用cookie认证用户的方式
# api方式访问认证header头
AUTH_HEADER_NAME = 'Authorization'   # header方式认证的header 头

# k8s中用到的各种自动自定义资源
# timeout为自定义资源需要定期删除时，设置的过期时长。创建timeout秒的实例会被认为是太久远的实例，方便及时清理过期任务
CRD_INFO={
    "workflow":{
        "group":"argoproj.io",
        "version":"v1alpha1",
        "plural":"workflows",
        'kind':'Workflow',
        "timeout": 60*60*24*2
    },
    "mpijob": {
        "group": "kubeflow.org",
        "version": "v1",
        "plural": "mpijobs",
        'kind': 'MPIJob',
        "timeout": 60 * 60 * 24 * 2
    },
    "tfjob": {
        "group": "kubeflow.org",
        "version": "v1",
        "plural": "tfjobs",
        'kind':'TFJob',
        "timeout": 60*60*24*2
    },
    "xgbjob": {
        "group": "kubeflow.org",
        "version": "v1",
        "plural": "xgboostjobs",
        'kind': 'XGBoostJob',
        "timeout": 60*60*24*2
    },
    "pytorchjob": {
        "group": "kubeflow.org",
        "version": "v1",
        'kind':'PyTorchJob',
        "plural": "pytorchjobs",
        "timeout": 60 * 60 * 24 * 2
    },
    "virtualservice": {
        "group": "networking.istio.io",
        "version": "v1alpha3",
        "plural": "virtualservices",
        'kind': 'VirtualService',
        "timeout": 60 * 60 * 24 * 1
    },
    "vcjob": {
        "group": "batch.volcano.sh",
        "version": "v1alpha1",
        'kind': 'Job',
        "plural": "jobs",
        "timeout": 60 * 60 * 24 * 2
    },
    "sparkjob": {
        "group": "sparkoperator.k8s.io",
        "version": "v1beta2",
        'kind': 'SparkApplication',
        "plural": "sparkapplications",
        "timeout": 60 * 60 * 24 * 2
    },
    "paddlejob":{
        "group": "kubeflow.org",
        "version": "v1",
        'kind': 'PaddleJob',
        "plural": "paddlejobs",
        "timeout": 60 * 60 * 24 * 2
    },
    "mxjob":{
        "group": "kubeflow.org",
        "version": "v1",
        'kind': 'MXJob',
        "plural": "mxjobs",
        "timeout": 60 * 60 * 24 * 2
    }
}

# 每个task都会携带的任务环境变量，{{}}模板变量会在插入前进行渲染
GLOBAL_ENV={
    "KFJ_PIPELINE_ID":"{{pipeline_id}}",
    "KFJ_RUN_ID":"{{uuid.uuid4().hex}}",
    "KFJ_CREATOR":"{{creator}}",
    "KFJ_RUNNER":"{{runner}}",
    "KFJ_MODEL_REPO_API_URL":"http://kubeflow-dashboard.infra",
    "KFJ_ARCHIVE_BASE_PATH":"/archives",
    "KFJ_PIPELINE_NAME":"{{pipeline_name}}",
    "KFJ_NAMESPACE":"pipeline",
    "KFJ_ENVIRONMENT":"{{cluster_name}}",
}

DEFAULT_POD_RESOURCES={}

ENABEL_ALERT_HOMEPAGE=True  # 报警消息是否在首页显示
# G3-1 消息推送渠道（JSON：渠道名→{type, webhook_url, receivers, secret, body_template}），
# 环境变量 PUSH_CHANNELS 注入。type: wechat(企业微信)/dingtalk(钉钉, secret=加签密钥)/
# feishu(飞书)/webhook(通用); receivers: 接收用户名列表，空=广播所有推送;
# body_template: 通用 webhook 的消息体模板($title/$content 占位)。
PUSH_CHANNELS = json.loads(os.environ.get('PUSH_CHANNELS', ) or '{}')
# G3-2 报警转发入口鉴权令牌（pushgateway/alertmanager POST /message_modelview/api/alert）。
# 为空=不鉴权（保持上游白名单开放语义）；配置后需带 X-Alert-Token 或 ?token= 一致才写入。
PUSH_ALERT_TOKEN = os.environ.get('PUSH_ALERT_TOKEN', '')
# 各类model list界面的帮助文档
HELP_URL={}

# 不使用模板中定义的镜像而直接使用用户镜像的模板名称
CUSTOMIZE_JOB='自定义镜像' if BABEL_DEFAULT_LOCALE=='zh' else 'customize'
LOGICAL_JOB = 'logical'
PYTHON_JOB = 'python'
USER_CUSTOMIZE_IMAGES=[CUSTOMIZE_JOB,'hyperparameter-search-nni']  # 使用用户自定义的镜像而不使用模板的镜像，工作目录和启动命令，需要这些模板有images，command，workdir参数

# admin管理员用户
ADMIN_USER='admin'
# pipeline任务的运行空间，目前必填pipeline
PIPELINE_NAMESPACE = 'pipeline'
# 服务pipeline运行的空间，必填service
SERVICE_PIPELINE_NAMESPACE='service'
# 超参搜索命名空间，必填automl
AUTOML_NAMESPACE = 'automl'
# notebook必填空间，必填jupyter
NOTEBOOK_NAMESPACE = 'jupyter'
# 内部服务命名空间，必填service
SERVICE_NAMESPACE = 'service'
# aihub的命令空间
AIHUB_NAMESPACE = 'aihub'
# 服务链路追踪地址
SERVICE_PIPELINE_ZIPKIN='http://xx.xx.xx.xx:9401'
SERVICE_PIPELINE_JAEGER='tracing.service'
# 拉取私有仓库镜像默认携带的k8s hubsecret名称
HUBSECRET = ['hubsecret']

# 私有仓库的组织名（IMAGE_REGISTRY 环境变量统一管理仓库地址，种子 JSON 保持上游名，
# replace_git 装载时替换为本地仓库；默认上游名仅供开源形态）
REPOSITORY_ORG = (os.getenv('IMAGE_REGISTRY', '') or 'ccr.ccs.tencentyun.com/cube-studio').rstrip('/') + '/'
# 私有仓库的组织名，用户在线构建的镜像自动推送这个组织下面
PUSH_REPOSITORY_ORG = (os.getenv('IMAGE_REGISTRY', '') or 'ccr.ccs.tencentyun.com/cube-studio').rstrip('/') + '/'

# 用户常用默认镜像
USER_IMAGE = 'ccr.ccs.tencentyun.com/cube-studio/ubuntu-gpu:cuda12.6-cudnn9-python3.9'
# notebook每个pod使用的用户账号
JUPYTER_ACCOUNTS=''
HUBSECRET_NAMESPACE=[PIPELINE_NAMESPACE,AUTOML_NAMESPACE,NOTEBOOK_NAMESPACE,SERVICE_NAMESPACE,AIHUB_NAMESPACE]

# notebook使用的镜像
NOTEBOOK_IMAGES=[
    ['ccr.ccs.tencentyun.com/cube-studio/notebook:vscode-ubuntu22.04-cpu-conda', 'vscode（cpu）'],
    ['ccr.ccs.tencentyun.com/cube-studio/notebook:vscode-ubuntu22.04-gpu-conda', 'vscode（gpu）'],
    ['ccr.ccs.tencentyun.com/cube-studio/notebook:jupyter-ubuntu22.04-cpu-conda', 'jupyter（cpu）'],
    ['ccr.ccs.tencentyun.com/cube-studio/notebook:jupyter-ubuntu22.04-gpu-conda','jupyter（gpu）'],
    ['ccr.ccs.tencentyun.com/cube-studio/notebook:jupyter-ubuntu-bigdata', 'jupyter（bigdata）'],
    ['ccr.ccs.tencentyun.com/cube-studio/notebook:jupyter-ubuntu-machinelearning', 'jupyter（machinelearning）'],
    ['ccr.ccs.tencentyun.com/cube-studio/notebook:jupyter-ubuntu-deeplearning', 'jupyter（deeplearning）'],
    ['ccr.ccs.tencentyun.com/cube-studio/notebook:enterprise-jupyter-ubuntu-cpu-pro', 'jupyter-conda-pro（商业版）'],
    ['ccr.ccs.tencentyun.com/cube-studio/notebook:enterprise-matlab-ubuntu-deeplearning', 'matlab（商业版）'],
    ['ccr.ccs.tencentyun.com/cube-studio/notebook:enterprise-rstudio-ubuntu-bigdata', 'rstudio（商业版）'],
    # WP-G 多环境 notebook（L48-9）：基于 Jupyter Docker Stacks / Julia / Python 官方镜像做薄配方，tag 统一 20270101
    ['ccr.ccs.tencentyun.com/cube-studio/notebook:jupyter-r-20270101', 'jupyter（R）'],
    ['ccr.ccs.tencentyun.com/cube-studio/notebook:jupyter-julia-20270101', 'jupyter（Julia）'],
    ['ccr.ccs.tencentyun.com/cube-studio/notebook:jupyter-py27-20270101', 'jupyter（Python 2.7）'],
    ['ccr.ccs.tencentyun.com/cube-studio/notebook:jupyter-py36-20270101', 'jupyter（Python 3.6）'],
    ['ccr.ccs.tencentyun.com/cube-studio/notebook:jupyter-py37-20270101', 'jupyter（Python 3.7）'],
    ['ccr.ccs.tencentyun.com/cube-studio/notebook:jupyter-py38-20270101', 'jupyter（Python 3.8）'],
    ['ccr.ccs.tencentyun.com/cube-studio/notebook:jupyter-py39-20270101', 'jupyter（Python 3.9）'],
    ['ccr.ccs.tencentyun.com/cube-studio/notebook:jupyter-py310-20270101', 'jupyter（Python 3.10）'],
    ['ccr.ccs.tencentyun.com/cube-studio/notebook:jupyter-cubestudio-env-20270101', 'jupyter（CubeStudio 专有环境）'],
]

# 用户工作目录，下面会自动创建每个用户的个人目录（宿主机路径；后端与集群节点共用，由 .env.local 的 WORKSPACE_HOST_PATH 配置）
WORKSPACE_HOST_PATH = os.getenv('WORKSPACE_HOST_PATH', '/data/k8s/kubeflow/pipeline/workspace')
# 每个用户的归档目录，可以用来存储训练模型
ARCHIVES_HOST_PATH = "/data/k8s/kubeflow/pipeline/archives"
# 定时检查大小的目录列表。需要再celery中启动检查任务
CHECK_WORKSPACE_SIZE = [
    WORKSPACE_HOST_PATH,
    ARCHIVES_HOST_PATH,
]
# 定时定时检查清理旧数据的目录（产物存于外部 s3，清理由对象存储桶策略负责）
DELETE_OLD_DATA = []
# prometheus地址
PROMETHEUS = 'prometheus-k8s.monitoring:9090'
# nni默认镜像
NNI_IMAGES='ccr.ccs.tencentyun.com/cube-studio/nni:20250601'

# 数据集的存储地址
DATASET_SAVEPATH = '/dataset/'
STORE_TYPE=""   # 目前不支持备份到云上
STORE_CONFIG = {
    "appid": "xx",
    "secret_id": "xx",
    "secret_key": "xx",
    "region": "ap-nanjing",
    "bucket_name": "xx",
    "root": "/dataset",
    "download_host":"https://xx.cos.ap-nanjing.myqcloud.com/"
}

K8S_DASHBOARD_CLUSTER = '/k8s/dashboard/cluster/'  #
K8S_DASHBOARD_USER = '/k8s/dashboard/user1/'  #
BLACK_PORT = [10250]   # 黑名单端口，CubeStudio将不会占用这些端口，10250是kubelet的端口。

K8S_NETWORK_MODE = 'iptables'   # iptables ipvs
NOTEBOOK_EXCLUSIVE = False   # notebook 启动是否独占资源
SERVICE_EXCLUSIVE = False   # 内部服务 启动是否独占资源

# G4-2 notebook 自动清理与续期：过期前 N 天推送提醒；续期 action 默认延长天数
NOTEBOOK_EXPIRE_REMIND_DAYS = 7     # 过期前 N 天向归属用户推送续期提醒
NOTEBOOK_RENEW_DAYS = 30            # 续期 action 默认延长 expire 的天数

# 平台对象存储（s3 协议）：Argo Workflow 产物/日志归档与平台读取共用；连接信息由环境变量注入（dev 取 .env.local）
S3_ENDPOINT = os.getenv('S3_ENDPOINT', '')
S3_ACCESS_KEY = os.getenv('S3_ACCESS_KEY', '')
S3_SECRET_KEY = os.getenv('S3_SECRET_KEY', '')
S3_REGION = os.getenv('S3_REGION', '')
S3_BUCKET = os.getenv('S3_BUCKET', '')

# 多行分割内网特定host
HOSTALIASES='''
127.0.0.1 localhost
'''
# 默认服务代理的ip
SERVICE_EXTERNAL_IP=[]    # ['内网ip']或者['内网ip|公网ip']

# 链接菜单
ALL_LINKS=[
    {
        "label": "K8s Dashboard",
        "name": "kubernetes_dashboard",
        "url": "/k8s/dashboard/cluster/#/pod?namespace=infra"
    },
    {
        "label":"Grafana",
        "name":"grafana",
        "url": '/grafana/d/pod-info/pod-info?orgId=1&refresh=5s&from=now-15m&to=now'  # 访问grafana的域名地址
    }
]

# 推理服务的各种配置
INFERNENCE_IMAGES={
    "tfserving":['ccr.ccs.tencentyun.com/cube-studio/tfserving:2.14.1-gpu','ccr.ccs.tencentyun.com/cube-studio/tfserving:2.14.1','ccr.ccs.tencentyun.com/cube-studio/tfserving:2.13.1-gpu','ccr.ccs.tencentyun.com/cube-studio/tfserving:2.13.1','ccr.ccs.tencentyun.com/cube-studio/tfserving:2.12.2-gpu','ccr.ccs.tencentyun.com/cube-studio/tfserving:2.12.2','ccr.ccs.tencentyun.com/cube-studio/tfserving:2.11.1-gpu','ccr.ccs.tencentyun.com/cube-studio/tfserving:2.11.1','ccr.ccs.tencentyun.com/cube-studio/tfserving:2.10.1-gpu','ccr.ccs.tencentyun.com/cube-studio/tfserving:2.10.1','ccr.ccs.tencentyun.com/cube-studio/tfserving:2.9.3-gpu','ccr.ccs.tencentyun.com/cube-studio/tfserving:2.9.3','ccr.ccs.tencentyun.com/cube-studio/tfserving:2.8.4-gpu','ccr.ccs.tencentyun.com/cube-studio/tfserving:2.8.4','ccr.ccs.tencentyun.com/cube-studio/tfserving:2.7.4-gpu','ccr.ccs.tencentyun.com/cube-studio/tfserving:2.7.4','ccr.ccs.tencentyun.com/cube-studio/tfserving:2.6.5-gpu','ccr.ccs.tencentyun.com/cube-studio/tfserving:2.6.5','ccr.ccs.tencentyun.com/cube-studio/tfserving:2.5.4-gpu','ccr.ccs.tencentyun.com/cube-studio/tfserving:2.5.4'],
    'torch-server':['ccr.ccs.tencentyun.com/cube-studio/torchserve:0.9.0-gpu','ccr.ccs.tencentyun.com/cube-studio/torchserve:0.9.0-cpu','ccr.ccs.tencentyun.com/cube-studio/torchserve:0.8.2-gpu','ccr.ccs.tencentyun.com/cube-studio/torchserve:0.8.2-cpu','ccr.ccs.tencentyun.com/cube-studio/torchserve:0.7.1-gpu','ccr.ccs.tencentyun.com/cube-studio/torchserve:0.7.1-cpu'],
    'onnxruntime':['ccr.ccs.tencentyun.com/cube-studio/onnxruntime:latest','ccr.ccs.tencentyun.com/cube-studio/onnxruntime:latest-cuda'],
    'triton-server':['ccr.ccs.tencentyun.com/cube-studio/tritonserver:24.01-py3','ccr.ccs.tencentyun.com/cube-studio/tritonserver:23.12-py3','ccr.ccs.tencentyun.com/cube-studio/tritonserver:22.12-py3','ccr.ccs.tencentyun.com/cube-studio/tritonserver:21.12-py3','ccr.ccs.tencentyun.com/cube-studio/tritonserver:20.12-py3'],
    # 大模型 LLM 推理镜像（官方文档：推理服务-大模型LLM.md；vllm/ollama/triton-llm 为开源镜像）
    'vllm':['vllm/vllm-openai:v0.8.5.post1'],
    'vllm-distributed':['vllm/vllm-openai:v0.8.5.post1'],
    'ollama':['ollama/ollama:latest'],
    'triton-llm':['nvcr.io/nvidia/tensorrt-llm/release:1.3.0rc1'],
    # mindie：华为昇腾 NPU 推理，镜像区分 800I-A2/800I-A3/300I-Duo 机型（环境受限档：需昇腾 NPU 设备）
    'mindie':['swr.cn-south-1.myhuaweicloud.com/ascendhub/mindie:2.3.0-800I-A2-arm64','swr.cn-south-1.myhuaweicloud.com/ascendhub/mindie:2.3.0-800I-A3-arm64','swr.cn-south-1.myhuaweicloud.com/ascendhub/mindie:2.3.0-300I-Duo-aarch64'],
    'mindie-distributed':['swr.cn-south-1.myhuaweicloud.com/ascendhub/mindie:2.3.0-800I-A2-arm64','swr.cn-south-1.myhuaweicloud.com/ascendhub/mindie:2.3.0-800I-A3-arm64','swr.cn-south-1.myhuaweicloud.com/ascendhub/mindie:2.3.0-300I-Duo-aarch64'],
    # ml-server（WP-G）：常规模型推理服务镜像（Seldon MLServer + pypmml 薄封装，sklearn/xgboost/PMML）；自建镜像（无上游源镜像），走 REPOSITORY_ORG（IMAGE_REGISTRY）
    'ml-server':[REPOSITORY_ORG + 'ml-server:20270101']
}

# 大模型 LLM 推理服务的默认环境变量（每行一个 env，格式 key=value，支持 $model_path/$model_name 变量）
INFERNENCE_ENV={
    'vllm':['HF_ENDPOINT=https://hf-mirror.com'],
    # vllm-distributed：RoCE/IB 通信相关变量（官方文档：多机分布式部署）
    'vllm-distributed':['HF_ENDPOINT=https://hf-mirror.com','NCCL_IB_HCA=mlx5','NCCL_DEBUG=INFO'],
    'ollama':['OLLAMA_HOST=0.0.0.0','OLLAMA_MODELS=$model_path'],
    'triton-llm':[],
    'mindie':[],
    'mindie-distributed':[]
}

# 大模型 LLM 推理服务的默认端口（逗号分隔）
INFERNENCE_PORTS={
    'vllm':'8000',
    'vllm-distributed':'8000',
    'ollama':'11434',
    'triton-llm':'8000',
    'mindie':'1025,1026',
    'mindie-distributed':'1025,1026'
}

# 大模型 LLM 推理服务的默认指标端口（端口:/metrics 路径；各框架指标端口无统一约定，默认留空）
INFERNENCE_METRICS={
    'vllm':'',
    'vllm-distributed':'',
    'ollama':'',
    'triton-llm':'',
    'mindie':'',
    'mindie-distributed':''
}

# 大模型 LLM 推理服务的健康检查（均为 OpenAI 兼容接口，/v1/models 即模型列表）
INFERNENCE_HEALTH={
    'vllm':'8000:/v1/models',
    'vllm-distributed':'8000:/v1/models',
    'ollama':'11434:/v1/models',
    'triton-llm':'8000:/v1/models',
    'mindie':'1025:/v1/models',
    'mindie-distributed':'1025:/v1/models'
}

# 推理服务开放的 service_type 白名单，空列表=全开放，非空=仅允许列表内类型
ENABLE_INFERENCE=[]

CONTAINER_CLI='docker'   # 或者 docker nerdctl

DOCKER_IMAGES='docker:23.0.4'
NERDCTL_IMAGES='ccr.ccs.tencentyun.com/cube-studio/nerdctl:1.7.2'
DOCKER_SOCKET = '/var/run/docker.sock(hostpath):/var/run/docker.sock'
CONTAINERD_SOCKET = '/etc/containerd/(hostpath):/etc/containerd/,/run/containerd/containerd.sock(hostpath):/run/containerd/containerd.sock'
# CONTAINERD_SOCKET = '/var/lib/rancher/rke2/agent/etc/containerd/(hostpath):/etc/containerd/,/run/k3s/containerd/containerd.sock(hostpath):/run/containerd/containerd.sock'

WAIT_POD_IMAGES='ccr.ccs.tencentyun.com/cube-studio/wait-pod:v1'
# notebook，pipeline镜像拉取策略
IMAGE_PULL_POLICY='Always'    # IfNotPresent   Always

# 任务资源使用情况地址
GRAFANA_TASK_PATH='/grafana/d/pod-info/pod-info?var-pod='
# 推理服务监控地址
GRAFANA_SERVICE_PATH="/grafana/d/istio-service/istio-service?var-namespace=service&var-service="
# 集群资源监控地址
GRAFANA_CLUSTER_PATH="/grafana/d/all-node/all-node?var-org="
# 节点资源监控地址
GRAFANA_NODE_PATH="/grafana/d/node/node?var-node="
# GPU资源监控地址
GRAFANA_GPU_PATH="/grafana/d/dcgm/gpu"

MODEL_URLS = {
    "sqllab":"/frontend/data/datasearch/data_search",
    "metadata_table":"/frontend/data/metadata/metadata_table",
    "data_blood":"/frontend/data/metadata/data_blood",
    "metadata_metric":"/frontend/data/metadata/metadata_metric",
    "dimension": "/frontend/data/metadata/metadata_dimension",
    "dataset":"/frontend/data/media_data/dataset",
    "label_platform":"/frontend/data/media_data/label_platform",

    "repository": "/frontend/dev/images/docker_repository",
    "docker": "/frontend/dev/images/docker",
    "template_images": "/frontend/dev/images/template_images",
    "notebook": "/frontend/dev/dev_online/notebook",
    "etl_pipeline":"/frontend/dev/data_pipeline/etl_pipeline",
    "etl_task":"/frontend/dev/data_pipeline/task_manager",
    "etl_task_instance":"/frontend/dev/data_pipeline/instance_manager",

    "job_template": "/frontend/train/train_template/job_template",
    "pipeline": "/frontend/train/train_task/pipeline",
    "runhistory": "/frontend/train/train_task/runhistory",
    "workflow": "/frontend/train/train_task/workflow",
    "nni": "/frontend/train/automl/hyperparameter_search",

    "total_resource": "/frontend/service/total_resource",
    "service": "/frontend/service/k8s_service",
    "train_model": "/frontend/service/inferenceservice/model_manager",
    "inferenceservice": "/frontend/service/inferenceservice/inferenceservice_manager",

    "model_market_visual": "/frontend/ai_hub/model_market/model_visual",
    "model_market_voice": "/frontend/ai_hub/model_market/model_voice",
    "model_market_language": "/frontend/ai_hub/model_market/model_language",
}
 # 可以跨域分享cookie的子域名，例如.svc.local.com
COOKIE_DOMAIN = ''
SERVICE_DOMAIN='service.svc.cluster.local'

# 所有训练集群的信息
# [overlay-only:CLUSTERS] 运维编辑块：集群列表与入口 IP（按部署环境填写；sync_config.py 同步时整块保留）
CLUSTERS={
    # 和project expand里面的名称一致
    "dev":{
        "NAME":"dev",
        "KUBECONFIG":'/home/myapp/kubeconfig/dev-kubeconfig',
        "SERVICE_DOMAIN": 'service.local.com',
        # "HOST": "192.168.0.100"   # 本地调试的时候这里更换为k8s的istio ingressgateway的ip并解开注释
    }
}



HOST = CLUSTERS[ENVIRONMENT].get('HOST',None)
# [/overlay-only:CLUSTERS]
