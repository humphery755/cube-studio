import datetime
import logging
import re
import shutil
import traceback
import zipfile, pandas
from flask_appbuilder import action
from flask_appbuilder.baseviews import expose_api

from myapp.views.baseSQLA import MyappSQLAInterface as SQLAInterface
from wtforms.validators import DataRequired, Regexp
from myapp import app, appbuilder, event_logger
from wtforms import StringField, SelectField
from flask_appbuilder.fieldwidgets import BS3TextFieldWidget, Select2Widget, Select2ManyWidget
from myapp.forms import MyBS3TextAreaFieldWidget, MySelect2Widget, MyCommaSeparatedListField, MySelect2ManyWidget, \
    MySelectMultipleField
from flask import jsonify, Markup, make_response, flash
from .baseApi import MyappModelRestApi
from flask import g, request, redirect
import json, os, sys
from werkzeug.utils import secure_filename
import pysnooper
from sqlalchemy import or_
from flask_babel import gettext as __
from flask_babel import lazy_gettext as _
import importlib
from .base import (
    MyappFilter
)
from myapp import app, appbuilder, db
from flask_appbuilder import expose
from myapp.views.view_team import Project_Join_Filter, filter_join_org_project
from myapp.models.model_dataset import Dataset
from myapp.utils import core
from myapp.utils import dataset_files
conf = app.config


def find_readable_table(path_text):
    """定位数据集路径里的可读表格文件

    返回 (虚拟路径, 本地路径)；找不到返回 None；超过探索上限抛 ValueError（含给用户的中文说明）。
    """
    static_root = os.path.join(app.root_path, 'static')
    found = dataset_files.find_table_file(path_text, static_root)
    if not found:
        return None
    virtual_path, local_path = found
    max_bytes = int(conf.get('DATASET_EXPLORE_MAX_MB', 200)) * 1024 * 1024
    if os.path.getsize(local_path) > max_bytes:
        raise ValueError('表格文件 %s 超过探索上限 %d MB，请先抽样或拆分后再探索' % (
            virtual_path, max_bytes // 1024 // 1024))
    return found


def can_read_dataset(dataset):
    """数据集读取权限：公开数据集、责任人、管理员可读"""
    owner = dataset.owner or ''
    return '*' in owner or g.user.username in owner or g.user.is_admin()


class Dataset_Filter(MyappFilter):
    # @pysnooper.snoop()
    def apply(self, query, func):
        if g.user.is_admin():
            return query

        return query.filter(
            or_(
                self.model.owner.contains(g.user.username),
                self.model.owner.contains('*')
            )
        )


class Dataset_ModelView_base():
    label_title = _('数据集')
    datamodel = SQLAInterface(Dataset)
    base_permissions = ['can_add', 'can_show', 'can_edit', 'can_list', 'can_delete']

    base_order = ("id", "desc")
    order_columns = ['id']
    base_filters = [["id", Dataset_Filter, lambda: []]]  # 设置权限过滤器

    add_columns = ['name', 'version', 'label', 'describe', 'url', 'download_url', 'path', 'icon', 'owner', 'features']
    show_columns = ['id', 'name', 'version', 'label', 'describe', 'segment', 'source_type', 'source',
                    'industry', 'field', 'usage', 'storage_class', 'file_type', 'status', 'url',
                    'path', 'download_url', 'storage_size', 'entries_num', 'duration', 'price', 'status', 'icon',
                    'owner', 'features']
    search_columns = ['name', 'version', 'label', 'describe', 'source_type', 'source', 'field', 'usage','storage_class', 'file_type', 'status', 'url', 'path', 'download_url']
    spec_label_columns = {
        "subdataset": _("子数据集名称"),
        "source_type": _("来源类型"),
        "source": _("数据来源"),
        "usage": _("数据用途"),
        "research": _("研究方向"),
        "storage_class": _("存储类型"),
        "years": _("数据年份"),
        "url": _("相关网址"),
        "url_html": _("相关网址"),
        "label_html": _("中文名"),
        "path": _("容器内路径"),
        "path_html": _("容器内路径"),
        "entries_num": _("条目数量"),
        "duration": _("文件时长"),
        "price": _("价格"),
        "icon": _("预览图"),
        "icon_html": _("预览图"),
        "ops_html": _("操作"),
        "features": _("特征列"),
        "segment": _("分区")
    }

    edit_columns = add_columns
    list_columns = ['icon_html', 'name', 'version', 'label_html', 'describe','owner', 'path_html', 'download_url_html']

    cols_width = {
        "name": {"type": "ellip1", "width": 150},
        "label": {"type": "ellip2", "width": 200},
        "label_html": {"type": "ellip2", "width": 200},
        "version": {"type": "ellip2", "width": 100},
        "describe": {"type": "ellip2", "width": 300},
        "field": {"type": "ellip1", "width": 100},
        "source_type": {"type": "ellip1", "width": 100},
        "source": {"type": "ellip1", "width": 100},
        "industry": {"type": "ellip1", "width": 100},
        "url_html": {"type": "ellip1", "width": 200},
        "download_url_html": {"type": "ellip1", "width": 200},
        "path_html": {"type": "ellip1", "width": 200},
        "storage_class": {"type": "ellip1", "width": 100},
        "storage_size": {"type": "ellip1", "width": 100},
        "file_type": {"type": "ellip1", "width": 100},
        "owner": {"type": "ellip1", "width": 200},
        "status": {"type": "ellip1", "width": 100},
        "entries_num": {"type": "ellip1", "width": 200},
        "duration": {"type": "ellip1", "width": 100},
        "price": {"type": "ellip1", "width": 100},
        "years": {"type": "ellip2", "width": 100},
        "usage": {"type": "ellip1", "width": 200},
        "research": {"type": "ellip2", "width": 100},
        "icon_html": {"type": "ellip1", "width": 100},
        "ops_html": {"type": "ellip1", "width": 100},
    }
    features_demo = '''
rules：
{
  "column1": {
    # feature type
    "_type": "dict,list,tuple,Value,Sequence,Array2D,Array3D,Array4D,Array5D,Translation,TranslationVariableLanguages,Audio,Image,Video",

    # data type in dict,list,tuple,Value,Sequence,Array2D,Array3D,Array4D,Array5D
    "dtype": "null,bool,int8,int16,int32,int64,uint8,uint16,uint32,uint64,float16,float32,float64,time32[(s|ms)],time64[(us|ns)],timestamp[(s|ms|us|ns)],timestamp[(s|ms|us|ns),tz=(tzstring)],date32,date64,duration[(s|ms|us|ns)],decimal128(precision,scale),decimal256(precision,scale),binary,large_binary,string,large_string"

  }
}

example：
{
    "id": {
        "_type": "Value",
        "dtype": "string"
    },
    "image": {
        "_type": "Image"
    },
    "box": {
        "_type": "Value",
        "dtype": "string"
    }
}
    '''
    add_form_extra_fields = {
        "name": StringField(
            label= _('名称'),
            description= _('数据集英文名，(小写字母、数字、- 组成)，最长50个字符'),
            default='',
            widget=BS3TextFieldWidget(),
            validators=[DataRequired(), Regexp("^[a-z][a-z0-9\-]*[a-z0-9]$")]
        ),
        "version": StringField(
            label= _('版本'),
            description= _('数据集版本'),
            default='latest',
            widget=BS3TextFieldWidget(),
            validators=[DataRequired(), Regexp("[a-z0-9_\-\.]*")]
        ),
        "subdataset": StringField(
            label= _('子数据集'),
            description= _('子数据集名称，不存在子数据集，与name同值'),
            default='',
            widget=BS3TextFieldWidget(),
            validators=[]
        ),
        "label": StringField(
            label= _('标签'),
            default='',
            description='',
            widget=BS3TextFieldWidget(),
            validators=[DataRequired()]
        ),
        "describe": StringField(
            label= _('描述'),
            default='',
            description= _('数据集描述'),
            widget=MyBS3TextAreaFieldWidget(),
            validators=[DataRequired()]
        ),
        "industry": SelectField(
            label= _('行业'),
            description= _('行业分类'),
            widget=MySelect2Widget(can_input=True),
            default='',
            choices=[[_(x), _(x)] for x in
                     ['农业', '生物学', '气候+天气', '复杂网络', '计算机网络', '网络安全', '数据挑战', '地球科学', '经济学', '教育', '能源', '娱乐', '金融',
                      'GIS', '政府', '医疗', '图像处理', '机器学习', '博物馆', '自然语言', '神经科学', '物理', '前列腺癌', '心理学+认知', '公共领域', '搜索引擎',
                      '社交网络', '社会科学', '软件', '运动', '时间序列', '交通', '电子竞技']],
            validators=[]
        ),
        "field": SelectField(
            label= _('领域'),
            description='',
            widget=MySelect2Widget(can_input=True),
            choices=[[_(x), _(x)] for x in ['视觉', "语音", "自然语言",'多模态', "风控", "搜索", '推荐','广告']],
            validators=[]
        ),
        "source_type": SelectField(
            label= _('数据源类型'),
            description='',
            widget=Select2Widget(),
            default= _('开源'),
            choices=[[_(x), _(x)] for x in ["开源", "自产", "购买"]],
            validators=[]
        ),
        "source": SelectField(
            label= _('数据来源'),
            description= _('数据来源，可自己填写'),
            widget=MySelect2Widget(can_input=True),
            choices=[[_(x), _(x)] for x in
                     ['github', "kaggle", "ali", 'uci', 'aws', 'google', "company1", "label-team1", "web1"]],
            validators=[]
        ),
        "file_type": MySelectMultipleField(
            label= _('文件类型'),
            description='',
            widget=Select2ManyWidget(),
            choices=[[x, x] for x in ["png", "jpg", 'txt', 'csv', 'wav', 'mp3', 'mp4', 'nv4', 'zip', 'gz']],
        ),
        "storage_class": SelectField(
            label= _('存储类型'),
            description='',
            widget=MySelect2Widget(can_input=True),
            choices=[[_(x), _(x)] for x in ["压缩", "未压缩"]],
        ),
        "storage_size": StringField(
            label= _('存储大小'),
            description='',
            widget=BS3TextFieldWidget(),
        ),
        "owner": StringField(
            label= _('责任人'),
            default='*',
            description= _('责任人,逗号分隔的多个用户,*表示公开'),
            widget=BS3TextFieldWidget(),
            validators=[DataRequired()]
        ),
        "status": SelectField(
            label= _('状态'),
            description= _('数据集状态'),
            widget=MySelect2Widget(can_input=True),
            choices=[[_(x), _(x)] for x in ["损坏", "正常", '未购买', '已购买', '未标注', '已标注', '未校验', '已校验']],
        ),
        "url": StringField(
            label= _('相关网址'),
            description=_('关于数据集介绍或者手动下载的网址，每行一个网址'),
            widget=MyBS3TextAreaFieldWidget(rows=3),
            default=''
        ),
        "path": StringField(
            label= _('容器内路径'),
            description=_('本地文件在「样本上传」页上传，或通过 notebook 上传后压缩成单个压缩文件，每行一个文件地址。<a target="_blank" href="/frontend/datasetUpload">上传文件</a>'),
            widget=MyBS3TextAreaFieldWidget(rows=3),
            default=''
        ),
        "download_url": StringField(
            label= _('下载地址'),
            description=_('如何数据集存储在外部，此处提供可以直接下载的链接地址，每行一个url'),
            widget=MyBS3TextAreaFieldWidget(rows=3),
            default=''
        ),
        "icon": StringField(
            label=_('预览图'),
            default='',
            description=_('可以为图片地址，svg源码，或者帮助文档链接'),
            widget=BS3TextFieldWidget(),
            validators=[]
        ),
        "features": StringField(
            label= _('特征列'),
            description= _('数据集中的列信息，要求数据集中要有data.csv文件用于表示数据集中的全部数据'),
            widget=MyBS3TextAreaFieldWidget(rows=3, tips=Markup('<pre><code>' + features_demo + "</code></pre>")),
            default=''
        )
    }
    edit_form_extra_fields = add_form_extra_fields

    import_data = True
    download_data = True

    # @pysnooper.snoop()
    def _assert_dataset_unique(self, name, version, exclude_id=None):
        """同名同版本唯一校验：供 pre_add(pre) 与 pre_add_req/pre_update_req 共用。

        pre_add 内 raise 会被 baseApi.post/put 的通用 except 兜成 HTTP 500（无用户反馈），
        故请求级 hook 先行校验（其异常经 baseApi 首段 try 转为 422 业务错误）；此处保持
        pre_add 兜底（防直接调用与 CSV 上传路径漏检）。
        """
        if not name:
            return
        dup_q = db.session.query(Dataset).filter(
            Dataset.name == name,
            Dataset.version == (version or 'latest'),
        )
        if exclude_id:
            dup_q = dup_q.filter(Dataset.id != exclude_id)
        if dup_q.first():
            raise RuntimeError(__('同名同版本数据集已存在：%s / %s') % (name, version or 'latest'))

    def pre_add_req(self, req_json, *args, **kwargs):
        # BUG-005：重复登记是业务拒绝（HTTP 4xx），不是服务器 500——前置校验转到
        # 请求级 hook（异常映射为 422）而非留在 pre_add（映射为 500）
        self._assert_dataset_unique((req_json or {}).get('name'), (req_json or {}).get('version'))
        return req_json

    def pre_update_req(self, req_json, src_item=None, *args, **kwargs):
        exclude_id = getattr(src_item, 'id', None)
        self._assert_dataset_unique((req_json or {}).get('name'), (req_json or {}).get('version'), exclude_id)
        return req_json

    # @pysnooper.snoop()
    def pre_add(self, item):
        if not item.owner or item.owner == '*':
            item.owner = g.user.username + ",*"
        if item.icon and '</svg>' in item.icon:
            item.icon = re.sub(r'width="\d+(\.\d+)?(px)?"', f'width="50px"', item.icon)
            item.icon = re.sub(r'height="\d+(\.\d+)?(px)?"', f'height="50px"', item.icon)
        if not item.version:
            item.version = 'latest'
        if not item.subdataset:
            item.subdataset = item.name
        item.features = json.dumps(json.loads(item.features),indent=4,ensure_ascii=False) if item.features else "{}"
        # 同名同版本必须唯一：已存在即拒绝，避免重复登记被列表折叠隐藏
        self._assert_dataset_unique(item.name, item.version, item.id)
        # 判断文件是否存在：与样本上传共用一个 static 根解析容器内路径，
        # 宿主/容器内外一致（避免 dev 宿主机把合法 /mnt、/data/k8s/... 路径误剔）
        if item.path:
            static_root = os.path.join(app.root_path, 'static')
            new_paths = []
            for path in item.path.split("\n"):
                path = path.strip()
                if not path:
                    continue
                try:
                    local_path = dataset_files.resolve_local_path(path, static_root)
                except dataset_files.DatasetFileError as e:
                    flash(str(e), "error")
                    continue
                if os.path.exists(local_path):
                    new_paths.append(path)
                else:
                    flash(path+"，文件不存在，保存时已去除", "error")
            item.path = '\n'.join(new_paths)


    def pre_update(self, item):
        self.pre_add(item)


    def check_edit_permission(self, item):
        if not g.user.is_admin() and g.user.username != item.created_by.username and g.user.username not in item.owner:
            return False
        return True
    check_delete_permission = check_edit_permission

    # 将外部存储保存到本地存储中心
    @action("save_store", "备份", "备份数据到当前集群?", "fa-trash", single=True, multiple=False)
    # @pysnooper.snoop()
    def save_store(self, dataset):
        if not self.check_edit_permission(dataset):
            flash('no permission','warning')
            return
        from myapp.tasks.async_task import update_dataset
        kwargs = {
            "dataset_id": dataset.id,
        }
        update_dataset.apply_async(kwargs=kwargs)
        # update_dataset(task=None,dataset_id=item.id)


    # 将外部存储保存到本地存储中心
    @expose_api(description="下载指定数据集",url="/download/<dataset_id>", methods=["GET", "POST"])
    @expose_api(description="下载指定数据集指定分片",url="/download/<dataset_id>/<partition>", methods=["GET", "POST"])
    def download_dataset(self, dataset_id, partition=''):

        # 生成下载链接
        def path2url(path):
            if 'http://' in path or "https://" in path:
                return path
            if re.match('^/mnt/', path):
                return f'{request.host_url.strip("/")}/static{path}'
            if re.match('^/data/k8s/kubeflow/dataset', path):
                return f'{request.host_url.strip("/")}/static{path.replace("/data/k8s/kubeflow", "")}'

        dataset = db.session.query(Dataset).filter_by(id=int(dataset_id)).first()
        # 查询是否有下载权限
        if '*' not in dataset.owner and g.user.username not in dataset.owner and not g.user.is_admin():
            return make_response(("Not authorized to download dataset", 401))
        try:

            download_url = []
            if dataset.path and dataset.path.strip():
                # 如果存储在集群数据集中心
                # 如果存储在个人目录
                paths = dataset.path.split('\n')
                for path in paths:
                    download_url.append(path2url(path))

            # 如果存储在外部链接
            elif dataset.download_url and dataset.download_url.strip():
                download_url = dataset.download_url.split('\n')
            else:
                # 如果存储在对象存储中
                store_type = conf.get('STORE_TYPE', 'minio')
                params = importlib.import_module(f'myapp.utils.store.{store_type}')
                store_client = getattr(params, store_type.upper() + '_client')(**conf.get('STORE_CONFIG', {}))
                remote_file_path = f'/dataset/{dataset.name}/{dataset.version}'
                download_url = store_client.get_download_url(remote_file_path)

            if partition:
                segment = json.loads(dataset.segment) if dataset.segment else {}
                if partition in segment:
                    download_url = segment[partition]
                    download_url = [path2url(url) for url in download_url]

            return jsonify({
                "status": 0,
                "result": {
                    "store_type": conf.get('STORE_TYPE', 'minio'),
                    "download_urls": download_url
                },
                "message": "success"
            })
        except Exception as e:
            logging.exception('生成数据集下载地址失败: %s', e)
            return jsonify({
                "status": 1,
                "result": '',
                "message": str(e)
            })

    # 上传样本文件到个人工作目录，返回可直接填入数据集 path 字段的容器内路径
    @expose_api(description="上传样本文件", url="/upload_file/", methods=["POST"])
    def upload_file(self):
        file = request.files.get('file')
        if not file or not file.filename:
            return make_response(jsonify({"status": 1, "message": "缺少文件字段 file"}), 400)
        static_root = os.path.join(app.root_path, 'static')
        max_bytes = int(conf.get('DATASET_UPLOAD_MAX_MB', 500)) * 1024 * 1024
        try:
            filename = dataset_files.clean_upload_filename(file.filename)
            virtual_path, local_path = dataset_files.build_upload_target(
                g.user.username, filename, static_root, datetime.datetime.now())
            size = dataset_files.save_upload_stream(file.stream, local_path, max_bytes)
        except dataset_files.DatasetFileError as e:
            return make_response(jsonify({"status": 1, "message": str(e)}), 400)
        except dataset_files.DatasetFileTooLarge as e:
            return make_response(jsonify({"status": 1, "message": str(e)}), 413)
        return jsonify({
            "status": 0,
            "message": "success",
            "result": {"path": virtual_path, "size": size}
        })

    # 表格数据一键探索：列统计 + 数据预览
    @expose_api(description="一键探索表格数据集", url="/explore/<dataset_id>", methods=["GET"])
    def explore(self, dataset_id):
        try:
            dataset = db.session.query(Dataset).filter_by(id=int(dataset_id)).first()
        except ValueError:
            dataset = None
        if not dataset:
            return make_response(jsonify({"status": 1, "message": "数据集不存在"}), 404)
        if not can_read_dataset(dataset):
            return make_response(jsonify({"status": 1, "message": "无权访问该数据集"}), 401)

        try:
            found = find_readable_table(dataset.path)
            if not found:
                return jsonify({
                    "status": 1,
                    "message": "未找到可读表格文件（表格数据集需含 data.csv 或 csv/tsv/json/jsonl 文件），无法一键探索"
                })
            virtual_path, local_path = found
            df = dataset_files.read_table(local_path)
        except (ValueError, UnicodeDecodeError) as e:
            return jsonify({"status": 1, "message": "表格文件解析失败: %s" % e})

        max_rows = int(conf.get('DATASET_EXPLORE_MAX_ROWS', 500))
        rows = request.args.get('rows', 50, type=int)
        rows_clamped = rows > max_rows
        rows = max(1, min(rows, max_rows))
        return jsonify({
            "status": 0,
            "message": "success",
            "result": {
                "dataset": {
                    "id": dataset.id,
                    "name": dataset.name,
                    "label": dataset.label,
                    "version": dataset.version,
                    "path": dataset.path,
                },
                "file": virtual_path,
                "size": os.path.getsize(local_path),
                "shape": {"rows": int(df.shape[0]), "columns": int(df.shape[1])},
                "columns": dataset_files.profile_dataframe(df),
                "head": dataset_files.preview_rows(df, rows)["rows"],
                "rows_clamped": rows_clamped,
            }
        })

    @expose_api(description="预览指定数据集",url="/preview/<dataset_name>", methods=["GET", "POST"])
    @expose_api(description="预览指定数据集指定版本",url="/preview/<dataset_name>/<dataset_version>", methods=["GET", 'POST'])
    @expose_api(description="预览指定数据集指定版本指定分片",url="/preview/<dataset_name>/<dataset_version>/<dataset_segment>", methods=["GET", 'POST'])
    def preview(self):
        # 返回结构与历史占位实现保持一致（rows/row_idx/row/truncated_cells），内容改为真实数据
        view_args = request.view_args or {}
        dataset_name = view_args.get('dataset_name', '')
        dataset_version = view_args.get('dataset_version', '')
        dataset_segment = view_args.get('dataset_segment', '')

        query = db.session.query(Dataset).filter_by(name=dataset_name)
        if dataset_version:
            query = query.filter_by(version=dataset_version)
        dataset = query.order_by(Dataset.id.desc()).first()
        if not dataset:
            return jsonify({"rows": [], "message": "数据集不存在"})
        if not can_read_dataset(dataset):
            return make_response(jsonify({"rows": [], "message": "无权访问该数据集"}), 401)

        path_text = dataset.path
        if dataset_segment:
            segments = json.loads(dataset.segment) if dataset.segment else {}
            if dataset_segment in segments:
                segment_value = segments[dataset_segment]
                path_text = '\n'.join(segment_value) if isinstance(segment_value, list) else str(segment_value)

        try:
            found = find_readable_table(path_text)
            if not found:
                return jsonify({"rows": [], "message": "未找到可读表格文件"})
            df = dataset_files.read_table(found[1], nrows=50)
        except (ValueError, UnicodeDecodeError) as e:
            return jsonify({"rows": [], "message": "表格文件解析失败: %s" % e})
        return jsonify(dataset_files.preview_rows(df, 50))



    # 划分数据历史版本
    def pre_list_res(self,res):
        data=res['data']
        import itertools
        all_data={item['id']:item for item in data}
        all_last_data_id=[]
        # 按name分组，最新数据下包含其他更老的数据作为历史集合
        data = sorted(data, key=lambda x: x['name'])
        for name, group in itertools.groupby(data, key=lambda x: x['name']):
            group=list(group)
            max_id = max([x['id'] for x in group])
            all_last_data_id.append(max_id)
            for item in group:
                if item['id']!=max_id:
                    if 'children' not in all_data[max_id]:
                        all_data[max_id]['children']=[all_data[item['id']]]
                    else:
                        all_data[max_id]['children'].append(all_data[item['id']])
        # 顶层只保留最新的数据
        res['data'] = [all_data[id] for id in all_data if id in all_last_data_id]
        return res

    # 删除，把备份的数据也删除了
    def post_delete(self,dataset):
        remote_dir = f'dataset/{dataset.name}/{dataset.version if dataset.version else "latest"}/'
        remote_dir = os.path.join('/data/k8s/kubeflow/global/', remote_dir)
        if os.path.exists(remote_dir):
            # 先清理干净，因为有可能存在旧的不对的数据
            shutil.rmtree(remote_dir, ignore_errors=True)


class Dataset_ModelView_Api(Dataset_ModelView_base, MyappModelRestApi):
    datamodel = SQLAInterface(Dataset)
    route_base = '/dataset_modelview/api'


appbuilder.add_api(Dataset_ModelView_Api)

