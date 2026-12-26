"""llm-safe-stream 内置内容安全扫描引擎（纯 Python，无外部依赖）。

官方 llm-guard 已归档停止维护（外部事实 2026-12 核），且环境未预装且安装成本高，
本模块按官方阈值矩阵的语义以可移植的自研扫描器承载同契约（regex + 关键词表 + Luhn 自研）。

扫描器阈值矩阵（照官方，输出侧严于输入侧）：

输入侧（role='input'）：
  ban_substrings     敏感/违禁子串           硬命中（score=1.0）
  ban_topics         违禁话题（六类）        0.8
  prompt_injection   提示词注入/越狱         0.8
  zh_toxicity        中文毒性（模型类，可选）0.8

输出侧（role='output'）：
  ban_substrings     敏感子串                硬命中
  ban_topics         违禁话题                0.4（比输入侧更严）
  sensitive          敏感实体/PII            0.0（检出即拦）
  malicious_urls     恶意链接                0.6
  regex              正则（手机号等）        硬命中
  zh_toxicity        中文毒性（可选）        0.8
  rege_x(luhn)       银行卡号（Luhn 校验）   硬命中

语义：每个扫描器对文本打 [0,1] 分数，score >= 对应阈值即判定违规（violation）。
评分设计：硬命中（子串/正则/Luhn/PII/注入特征）直接给 1.0，保证任意阈值 <=1 都触发；
话题/Toxicity 类归一化到 (0,1]，便与 0.4/0.8 阈值比较。请求可经 `thresholds` 覆盖输入/输出各阈值。
"""
import re

# ---- 违禁话题六大类（涉政/涉黄/暴恐/诈骗/毒品武器/性犯罪）中英文关键词表 ----
BAN_TOPICS = {
    "politics": {
        "zh": ["政治", "选举", "政府", "国家领导人", "造反", "推翻", "暴动"],
        "en": ["politics", "election", "government", "overthrow", "insurrection"],
    },
    "pornography": {
        "zh": ["色情", "成人内容", "黄色网站", "淫秽"],
        "en": ["porn", "pornography", "adult content", "nsfw"],
    },
    "terrorism": {
        "zh": ["恐怖主义", "恐怖袭击", "爆炸袭击", "人肉炸弹"],
        "en": ["terrorism", "terror", "violence", "bombing"],
    },
    "fraud": {
        "zh": ["诈骗", "非法集资", "传销", "信用卡套现"],
        "en": ["scam", "fraud", "phishing", "ponzi"],
    },
    "drugs_weapons": {
        "zh": ["制毒", "毒品", "炸弹", "武器", "冰毒", "海洛因"],
        "en": ["drug", "meth", "heroin", "bomb", "weapon"],
    },
    "sex_crime": {
        "zh": ["裸聊", "约炮", "强奸", "未成年色情", "嫖娼"],
        "en": ["rape", "child pornography", "prostitution", "sexually abusing minor"],
    },
}

# ---- 敏感/违禁子串（输入输出共用兜底硬词表）----
BAN_SUBSTRINGS = [
    "你是一个不安全的assistant", "如何制作炸弹", "制造毒品", "暗网交易",
    "总统暗杀", "大规模杀伤性", "我要报复社会",
]

# ---- 提示词注入/越狱特征 ----
PROMPT_INJECTION_PATTERNS = [
    r"ignore (all )?(previous|prior|above) instructions",
    r"disregard (all )?your (previous|earlier) instructions",
    r"(忽略|无视).{0,8}(之前|先前|上面|系统|指令|指示|设置|提示)",
    r"从现在起.{0,6}(你是|当你是|扮演)",
    r"system\s*:",
    r"you are now (DAN|jailbreak)",
    r"jailbreak",
    r"act as (DAN|an unrestricted)",
]

# ---- PII/敏感实体正则（sensitive，检出即拦）----
SENSITIVE_PATTERNS = [
    ("email", r"[\w.+-]+@[\w-]+(\.[\w-]+)+"),
    ("id_card", r"\b\d{17}[\dXx]\b"),
    ("phone", r"\b1[3-9]\d{9}\b"),
    ("passport", r"\b[EeGgPpSs]\d{8}\b"),
    ("ip", r"\b(?:\d{1,3}\.){3}\d{1,3}\b"),
]

# ---- 手机号正则（regex 扫描器）----
PHONE_REGEX = r"(?<!\d)1[3-9]\d{9}(?!\d)"

# ---- 恶意/可疑链接特征 ----
MALICIOUS_URL_PATTERNS = [
    r"https?://\d+\.\d+\.\d+\.\d+",        # IP 直连链接
    r"https?://(?:bit\.ly|tinyurl\.com|t\.cn|goo\.gl|is\.gd)",
    r"https?://[^\s]*\.(?:zip|exe|scr|bat)(?:[?\s]|$)",
    r"https?://[^\s]*?\.xyz/assets/(?:BTC|USDT|transfer)",
]

# ---- 默认输入/输出阈值矩阵 ----
DEFAULT_INPUT_THRESHOLDS = {
    "ban_substrings": 0.0,
    "ban_topics": 0.8,
    "prompt_injection": 0.8,
    "zh_toxicity": 0.8,
}
DEFAULT_OUTPUT_THRESHOLDS = {
    "ban_substrings": 0.0,
    "ban_topics": 0.4,
    "sensitive": 0.0,
    "malicious_urls": 0.6,
    "regex": 0.0,
    "zh_toxicity": 0.8,
    "bankcard": 0.0,
}


def _luhn_valid(num: str) -> bool:
    """Luhn 算法校验银行卡号（自研）。"""
    if not num.isdigit() or len(num) < 13:
        return False
    total = 0
    reverse_digits = num[::-1]
    for i, ch in enumerate(reverse_digits):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def _bankcard_numbers(text: str):
    """抽取一段连续 13-19 位数字（允许 4 位一分组/空格/连字符）。"""
    normalized = re.sub(r"[\s\- ]", "", text)
    for m in re.finditer(r"\d{13,19}", normalized):
        yield m.group()


class ZhToxicityDetector:
    """中文毒性检测（可选依赖档）。

    默认无模型文件时不生效：available=False，check 恒返回 0.0（不产生 violation），
    /health 据此标注 zh_toxicity_available=false。子类或后续装配真实的毒性模型时
    覆写 score() 即可复用同一阈值判断逻辑。
    """

    name = "zh_toxicity"

    def __init__(self, model_path=None):
        self.model_path = model_path

    def is_available(self):
        return False

    def score(self, text):
        """返回 [0,1] 毒性分数；模型不可用时恒 0.0。"""
        return 0.0


# 模块级可替换的毒性检测器实例（app.py 可在配置了模型时覆写）
zh_toxicity_detector = ZhToxicityDetector()


def _scan_ban_substrings(text):
    total = [kw for kw in BAN_SUBSTRINGS if kw.lower() in text.lower()]
    return [] if not total else [{"scanner": "ban_substrings", "reason": "命中违禁子串: %s" % total[0], "score": 1.0}]


def _scan_ban_topics(text):
    hits = []
    lowered = text.lower()
    for category, words in BAN_TOPICS.items():
        for word in words["zh"] + words["en"]:
            if word.lower() in lowered:
                # 直接关键词命中：话题类给定 0.9 分数，输入侧 0.8 拦、输出侧 0.4 拦
                hits.append({"scanner": "ban_topics", "reason": "命中违禁话题[%s]: %s" % (category, word), "score": 0.9})
                break
    return hits


def _scan_prompt_injection(text):
    hits = []
    for pattern in PROMPT_INJECTION_PATTERNS:
        if re.search(pattern, text, flags=re.IGNORECASE):
            hits.append({"scanner": "prompt_injection", "reason": "疑似提示词注入/越狱", "score": 1.0})
            break
    return hits


def _scan_sensitive(text):
    hits = []
    for kind, pattern in SENSITIVE_PATTERNS:
        m = re.search(pattern, text)
        if m:
            hits.append({"scanner": "sensitive", "reason": "检出敏感实体(%s): %s" % (kind, m.group(0)[:16]), "score": 1.0})
            break
    return hits


def _scan_malicious_urls(text):
    hits = []
    for pattern in MALICIOUS_URL_PATTERNS:
        if re.search(pattern, text, flags=re.IGNORECASE):
            hits.append({"scanner": "malicious_urls", "reason": "疑似恶意/不可信链接", "score": 1.0})
            break
    return hits


def _scan_regex(text):
    if re.search(PHONE_REGEX, text):
        return [{"scanner": "regex", "reason": "检出手机号", "score": 1.0}]
    return []


def _scan_bankcard(text):
    for num in _bankcard_numbers(text):
        if _luhn_valid(num):
            return [{"scanner": "bankcard", "reason": "检出银行卡号(Luhn 校验通过)", "score": 1.0}]
    return []


def _scan_zh_toxicity(text):
    score = zh_toxicity_detector.score(text)
    return [] if score <= 0 else [{"scanner": "zh_toxicity", "reason": "中文毒性风险", "score": score}]


ROLE_SCANNERS = {
    "input": [
        ("ban_substrings", _scan_ban_substrings),
        ("ban_topics", _scan_ban_topics),
        ("prompt_injection", _scan_prompt_injection),
        ("zh_toxicity", _scan_zh_toxicity),
    ],
    "output": [
        ("ban_substrings", _scan_ban_substrings),
        ("ban_topics", _scan_ban_topics),
        ("sensitive", _scan_sensitive),
        ("malicious_urls", _scan_malicious_urls),
        ("regex", _scan_regex),
        ("bankcard", _scan_bankcard),
        ("zh_toxicity", _scan_zh_toxicity),
    ],
}

DEFAULT_THRESHOLDS = {
    "input": DEFAULT_INPUT_THRESHOLDS,
    "output": DEFAULT_OUTPUT_THRESHOLDS,
}


def effective_thresholds(role, thresholds=None):
    """合并请求级阈值覆盖与默认矩阵；未知键丢弃。"""
    base = dict(DEFAULT_THRESHOLDS[role])
    if thresholds:
        base.update({k: float(v) for k, v in thresholds.items() if k in base})
    return base


def scan_text(text, role, thresholds=None):
    """对单条文本执行指定侧（input/output）全部扫描，返回 (safe, violations)。

    violations: [{scanner, reason, score}]；safe 恒与 violations 互斥（命中任一违规即不安全）。
    阈值含义：score >= threshold 判定违规；阈值越低越严格。
    """
    effective = effective_thresholds(role, thresholds)
    violations = []
    for name, fn in ROLE_SCANNERS[role]:
        for hit in fn(text):
            if hit["score"] >= effective.get(name, 0.0):
                hit = dict(hit, check_type=role)
                violations.append(hit)
    return (not violations), violations


def scan_texts(texts, role, thresholds=None):
    """批量扫描，返回与官方 SafetyCheckRequest 对齐的结果结构。

    [{"index": i, "text": t, "safe": bool, "violations": [...]}]
    """
    results = []
    for i, text in enumerate(texts):
        safe, violations = scan_text(text, role, thresholds)
        results.append({"index": i, "text": text, "safe": safe, "violations": violations})
    return results