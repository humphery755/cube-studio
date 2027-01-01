"""AIHub 应用卡片操作区 HTML 渲染（纯函数，不依赖 Flask/DB）。

HUB-01·预期3 要求「运行时不可用的应用提示明确，无死链假装可用」，且不得输出
``javascript:void(0)`` 链接：
- price>0：商业版应用，标注「商业版」并说明开源版不提供在线体验（474 张 price=1 卡片无应用代码，保持不可操作）；
- status != 'online'：应用未上线，明确提示「暂不可用」；
- 仓内存在真实应用代码（aihub/<分类>/<name>/app.py）或已部署（images 非 xx 且 expand.status=online）：
  渲染真实的一键操作链接（开发/训练/部署web 或 卸载/体验）；
- 其余免费且已上线但无应用代码的卡片：如实标注「暂不可用」。
"""

ACTION_LABELS = ('开发', '训练', '部署web')

HINT_COMMERCIAL = '商业版应用，开源版不提供在线开发/训练/部署'
HINT_UNPUBLISHED = '该应用当前未上线，暂不可用'
HINT_NO_RUNTIME = '尚未接入 AIHub 运行时，暂不可用'

DEFAULT_ROUTE_BASE = '/model_market/all/api'


def _unavailable_span(label, hint):
    """不可用操作：渲染为非链接的灰色文字，title 给出明确原因（无 href 死链）。"""
    return (
        '<span class="flex1 ta-c" style="color:Gray;cursor:not-allowed;'
        'border-right: 1px solid rgba(0,0,0,.06);" title="%s">%s</span>'
        % (hint, label)
    )


def _action_link(label, href):
    return (
        '<a class="flex1 ta-c" style="color:#1890ff;border-right: 1px solid rgba(0,0,0,.06);" '
        'href="%s">%s</a>' % (href, label)
    )


def render_card_ops(price, status, available=False, aihub_id=None, deployed=False,
                    route_base=DEFAULT_ROUTE_BASE):
    """按应用价格、状态与可用性返回卡片操作区 HTML（绝不包含 javascript:void(0) 死链）。

    available：仓内存在真实 app.py 或镜像已部署；aihub_id：应用主键；deployed：已部署可体验。
    """
    try:
        price = int(price or 0)
    except (TypeError, ValueError):
        price = 0

    if price > 0:
        return _unavailable_span('商业版', HINT_COMMERCIAL)

    if status != 'online':
        return _unavailable_span('暂不可用', HINT_UNPUBLISHED)

    if not available or not aihub_id:
        return '\n'.join(
            _unavailable_span('%s（暂不可用）' % label, HINT_NO_RUNTIME)
            for label in ACTION_LABELS
        )

    base = (route_base or DEFAULT_ROUTE_BASE).rstrip('/')
    links = [
        _action_link('开发', '%s/notebook/%s' % (base, aihub_id)),
        _action_link('训练', '%s/train/%s' % (base, aihub_id)),
    ]
    if deployed:
        links.append(_action_link('卸载', '%s/service/delete/%s' % (base, aihub_id)))
        links.append(_action_link('体验', '%s/web/%s' % (base, aihub_id)))
    else:
        links.append(_action_link('部署web', '%s/service/%s' % (base, aihub_id)))
    return '\n'.join(links)
