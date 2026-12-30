"""AIHub 应用卡片操作区 HTML 渲染（纯函数，不依赖 Flask/DB）。

HUB-01·预期3 要求「运行时不可用的应用提示明确，无死链假装可用」：
原实现对所有卡片硬编码 ``<a href="javascript:void(0)">开发/训练/部署web</a>``
（price>0 时是「商业版」锚点），点击没有任何响应，属于死链假装可用。

现改为按应用状态如实告知，且不再输出任何 ``javascript:void(0)`` 链接：
- price>0：商业版应用，标注「商业版」并说明开源版不提供在线体验；
- status != 'online'：应用未上线，明确提示「暂不可用」；
- 其余免费且已上线：平台侧尚未接入 AIHub 运行时，把三个操作如实标注为暂不可用。
"""

# 免费已上线卡片的三个操作入口（原死链的三个锚点文案）
ACTION_LABELS = ('开发', '训练', '部署web')

HINT_COMMERCIAL = '商业版应用，开源版不提供在线开发/训练/部署'
HINT_UNPUBLISHED = '该应用当前未上线，暂不可用'
HINT_NO_RUNTIME = '尚未接入 AIHub 运行时，暂不可用'


def _unavailable_span(label, hint):
    """不可用操作：渲染为非链接的灰色文字，title 给出明确原因（无 href 死链）。"""
    return (
        '<span class="flex1 ta-c" style="color:Gray;cursor:not-allowed;'
        'border-right: 1px solid rgba(0,0,0,.06);" title="%s">%s</span>'
        % (hint, label)
    )


def render_card_ops(price, status):
    """按应用价格与状态返回卡片操作区 HTML（绝不包含 javascript:void(0) 死链）。"""
    try:
        price = int(price or 0)
    except (TypeError, ValueError):
        price = 0

    if price > 0:
        return _unavailable_span('商业版', HINT_COMMERCIAL)

    if status != 'online':
        return _unavailable_span('暂不可用', HINT_UNPUBLISHED)

    return '\n'.join(
        _unavailable_span('%s（暂不可用）' % label, HINT_NO_RUNTIME)
        for label in ACTION_LABELS
    )
