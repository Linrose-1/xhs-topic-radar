"""Evidence-gated, deterministic topic-card generation."""

from collections.abc import Iterable
import re
from typing import Protocol
import unicodedata

from .models import RadarConfig, TopicCard, TopicCluster


_STRING_LIMITS = {
    "idea": 180,
    "audience": 120,
    "core_tension": 300,
    "evidence_summary": 300,
    "conversion_path": 160,
}
_TUPLE_LIMITS = {
    "angles": (1, 5, 80),
    "title_variants": (3, 3, 120),
    "outline": (3, 6, 160),
    "risk_flags": (1, 6, 120),
}
_LOCAL_PROSE_FIELDS = (
    "audience",
    "core_tension",
    "evidence_summary",
    "conversion_path",
    "risk_flags",
)
_CREATIVE_FIELDS = ("idea", "angles", "title_variants", "outline")
_LATIN_SEPARATOR = r"[\W_]*"


def _separator_tolerant_word(value: str) -> str:
    return _LATIN_SEPARATOR.join(re.escape(character) for character in value)


def _compile_latin_words(
    words: tuple[str, ...],
    *,
    allow_derivations: bool = False,
) -> re.Pattern[str]:
    suffix = rf"(?:{_LATIN_SEPARATOR}[a-z])*" if allow_derivations else ""
    alternatives = "|".join(
        _separator_tolerant_word(word) + suffix for word in words
    )
    return re.compile(rf"(?<![a-z])(?:{alternatives})(?![a-z])")


_ENGLISH_CLAIM_PREFIXES = (
    # Cases and outcomes.
    "case",
    "outcome",
    "result",
    "success",
    "succeed",
    "achiev",
    # Income, guarantees, and performance.
    "earn",
    "income",
    "revenue",
    "profit",
    "salar",
    "monetiz",
    "monetis",
    "guarantee",
    "promis",
    "certain",
    "perform",
    "effect",
    "improv",
    "increas",
    "decreas",
    "boost",
    "growth",
    "conversion",
    # Unsupported research, evidence, and authority.
    "research",
    "stud",
    "eviden",
    "expert",
    "authorit",
    "authoriz",
    "certif",
    "proof",
    "prove",
    "data",
    "survey",
    "scien",
    "report",
    "statist",
    "sample",
    "percent",
    "fraction",
    "ratio",
    "proportion",
    "average",
    "median",
    "roi",
    # Consensus, popularity, superiority, causality, and benefits.
    "consensus",
    "popular",
    "prefer",
    "favorit",
    "favourit",
    "best",
    "lead",
    "superior",
    "caus",
    "benefi",
    "led",
)
_ENGLISH_CLAIM_FAMILIES = _compile_latin_words(
    _ENGLISH_CLAIM_PREFIXES,
    allow_derivations=True,
)

_CURRENCY_CODES = (
    "usd",
    "rmb",
    "cny",
    "cnh",
    "eur",
    "gbp",
    "jpy",
    "hkd",
    "aud",
    "cad",
    "chf",
    "sgd",
    "krw",
    "inr",
    "nzd",
    "twd",
    "mxn",
    "brl",
    "zar",
    "aed",
    "sar",
    "sek",
    "nok",
    "dkk",
    "pln",
    "rub",
    "try",
    "thb",
    "idr",
    "myr",
    "php",
    "vnd",
)
_CURRENCY_CODE_PATTERN = _compile_latin_words(_CURRENCY_CODES)
_ENGLISH_CURRENCY_NAMES = (
    "dollar",
    "dollars",
    "euro",
    "euros",
    "pound",
    "pounds",
    "yen",
    "yuan",
    "renminbi",
    "sterling",
    "franc",
    "francs",
    "rupee",
    "rupees",
    "won",
    "peso",
    "pesos",
    "baht",
    "lira",
    "ruble",
    "rubles",
    "rouble",
    "roubles",
    "real",
    "reais",
    "dirham",
    "dirhams",
    "riyal",
    "riyals",
    "krona",
    "kronor",
    "krone",
    "kroner",
    "zloty",
    "zlotys",
    "ringgit",
    "dong",
)
_ENGLISH_CURRENCY_FAMILIES = _compile_latin_words(
    _ENGLISH_CURRENCY_NAMES,
)

_CHINESE_CLAIM_GROUPS = {
    "cases_outcomes": (
        "案例",
        "个案",
        "成功",
        "成果",
        "成效",
        "结果",
        "达成",
        "达到",
        "达标",
        "取得",
        "获得",
    ),
    "income": (
        "收入",
        "收益",
        "营收",
        "利润",
        "盈利",
        "赚钱",
        "变现",
        "月入",
        "年薪",
        "薪资",
        "回报",
    ),
    "guarantees_performance": (
        "保证",
        "确保",
        "承诺",
        "必然",
        "一定会",
        "稳赚",
        "无风险",
        "效果",
        "有效",
        "绩效",
        "提升",
        "增长",
        "降低",
        "翻倍",
        "倍增",
        "转化率",
        "回报率",
        "完成目标",
        "实现目标",
    ),
    "research_authority": (
        "专家",
        "权威",
        "认证",
        "研究",
        "证据",
        "数据",
        "调查",
        "科学",
        "实验",
        "报告",
        "统计",
        "样本",
        "比例",
        "平均",
        "中位数",
        "证明",
        "证实",
    ),
    "consensus_popularity_causality": (
        "公认",
        "共识",
        "大家",
        "人人",
        "多数",
        "大多数",
        "偏爱",
        "首选",
        "流行",
        "热门",
        "最好",
        "最佳",
        "领先",
        "优越",
        "导致",
        "造成",
        "引发",
        "带来",
        "好处",
        "受益",
        "获益",
    ),
}
_CHINESE_CLAIM_MARKERS = tuple(
    marker for markers in _CHINESE_CLAIM_GROUPS.values() for marker in markers
)
_CHINESE_CURRENCY_NAMES = (
    "人民币",
    "美元",
    "美金",
    "欧元",
    "英镑",
    "日元",
    "日币",
    "港币",
    "港元",
    "新西兰元",
    "新台币",
    "比索",
    "泰铢",
    "里拉",
    "卢布",
    "雷亚尔",
    "迪拉姆",
    "里亚尔",
    "克朗",
    "兹罗提",
    "林吉特",
    "越南盾",
    "元",
    "块钱",
)

_CHINESE_NUMBER = (
    r"[零〇一二两三四五六七八九十百千万亿"
    r"壹贰叁肆伍陆柒捌玖拾佰仟廿卅]+"
)
_CHINESE_CLAIM_CONTEXT = (
    r"(?:用户|记录|参与者|样本|案例|人数|次数|排名|排行|位次|数量|总数)"
)
_CHINESE_QUANTIFIED_CLAIM = re.compile(
    rf"(?:每[日天周月年])?{_CHINESE_NUMBER}"
    rf"(?:成|倍|条|组|次|人|名|位|例|户|个用户|元|块钱)"
    rf"|(?:排名|排行|位列)第?{_CHINESE_NUMBER}"
    rf"|第{_CHINESE_NUMBER}(?:名|位)?"
    rf"|(?:百分之|千分之|万分之){_CHINESE_NUMBER}"
    rf"|{_CHINESE_NUMBER}分之{_CHINESE_NUMBER}"
    rf"|(?:一半|半数|半成|(?:近|超过|约|不足)?半){_CHINESE_CLAIM_CONTEXT}"
    rf"|十有八九"
    rf"|(?:排名|排行|位列)?首位"
)

_ENGLISH_NUMBER_WORDS = (
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
    "twenty",
    "thirty",
    "forty",
    "fifty",
    "sixty",
    "seventy",
    "eighty",
    "ninety",
    "hundred",
    "thousand",
    "million",
    "billion",
)
_ENGLISH_MEASURES = (
    "record",
    "records",
    "group",
    "groups",
    "time",
    "times",
    "user",
    "users",
    "participant",
    "participants",
    "case",
    "cases",
    "percent",
    "percentage",
    "count",
    "counts",
    "rank",
    "ranks",
    "ranking",
    "rankings",
)
_ENGLISH_NUMBER_PATTERN = "(?:" + "|".join(
    _separator_tolerant_word(word) for word in _ENGLISH_NUMBER_WORDS
) + ")"
_ENGLISH_MEASURE_PATTERN = "(?:" + "|".join(
    _separator_tolerant_word(measure) for measure in _ENGLISH_MEASURES
) + ")"
_ENGLISH_QUANTIFIED_CLAIM = re.compile(
    rf"(?<![a-z]){_ENGLISH_NUMBER_PATTERN}"
    rf"(?:[\W_]+{_ENGLISH_NUMBER_PATTERN})*[\W_]+"
    rf"{_ENGLISH_MEASURE_PATTERN}(?![a-z])"
)
_ENGLISH_ORDINAL_WORDS = (
    "first",
    "second",
    "third",
    "fourth",
    "fifth",
    "sixth",
    "seventh",
    "eighth",
    "ninth",
    "tenth",
)
_ENGLISH_CLAIM_CONTEXTS = (
    "user",
    "users",
    "record",
    "records",
    "participant",
    "participants",
    "case",
    "cases",
    "count",
    "counts",
    "rank",
    "ranking",
    "place",
)
_ENGLISH_NUMBER_COMPACT = "(?:" + "|".join(_ENGLISH_NUMBER_WORDS) + ")"
_ENGLISH_ORDINAL_COMPACT = "(?:" + "|".join(_ENGLISH_ORDINAL_WORDS) + ")"
_ENGLISH_CONTEXT_COMPACT = "(?:" + "|".join(_ENGLISH_CLAIM_CONTEXTS) + ")"
_ENGLISH_PROPORTION_OR_ORDINAL = re.compile(
    rf"(?:half|(?:{_ENGLISH_NUMBER_COMPACT})?quarters?)(?:of)?"
    rf"{_ENGLISH_CONTEXT_COMPACT}"
    rf"|{_ENGLISH_NUMBER_COMPACT}{_ENGLISH_ORDINAL_COMPACT}(?:of)?"
    rf"{_ENGLISH_CONTEXT_COMPACT}"
    rf"|{_ENGLISH_NUMBER_COMPACT}outof{_ENGLISH_NUMBER_COMPACT}"
    rf"{_ENGLISH_CONTEXT_COMPACT}"
    rf"|(?:rank|ranked|ranking|top)(?:the)?"
    rf"(?:{_ENGLISH_NUMBER_COMPACT}|{_ENGLISH_ORDINAL_COMPACT})"
    rf"(?:(?:among|of|in)(?:the)?)?{_ENGLISH_CONTEXT_COMPACT}?"
    rf"|{_ENGLISH_ORDINAL_COMPACT}(?:in|among|of)(?:the)?"
    rf"{_ENGLISH_CONTEXT_COMPACT}(?:count|rank|ranking)?"
    rf"|{_ENGLISH_ORDINAL_COMPACT}{_ENGLISH_CONTEXT_COMPACT}"
)

_SAFE_CHINESE_CREATIVE_PREFIXES = (
    "从",
    "先",
    "列出",
    "把",
    "给",
    "如何",
    "复盘",
    "整理",
    "提出",
    "用场景",
    "说明",
    "拆解",
    "验证",
    "决策",
    "一份",
    "关于",
    "指出",
    "建立",
    "考虑",
    "观察",
    "准备",
    "设计",
)
_SAFE_ENGLISH_CREATIVE_START = re.compile(
    r"^\W*(?:(?:a|an)\s+(?:practical\s+)?(?:checklist|guide|framework|question)"
    r"|how|compare|learn|showcase|consider|explore|questions?"
    r"|describe|offer|review|frame|start|map|plan|reflect|set)\b"
)


class IdeaEnhancer(Protocol):
    """Optional adapter that may improve a deterministic card draft."""

    def enhance(self, cluster: TopicCluster, draft: TopicCard) -> TopicCard: ...


def _clip(value: str, maximum: int) -> str:
    return value[:maximum]


def _local_trend_wording(cluster: TopicCluster) -> str:
    if cluster.previous_weekly_average == 0 and cluster.records_7d > 0:
        return "公开讨论首次出现"
    if cluster.growth_rate > 0:
        return "公开讨论正在升温"
    if cluster.growth_rate < 0:
        return "公开讨论正在降温"
    return "公开讨论保持平稳"


def _draft(cluster: TopicCluster, config: RadarConfig) -> TopicCard:
    label = _clip(cluster.label, 120)
    audience = _clip(
        config.audiences[0] if config.audiences else "相关目标人群", 120
    )
    conversion = _clip(
        config.conversion_paths[0]
        if config.conversion_paths
        else "邀请读者分享经历",
        160,
    )
    return TopicCard(
        topic_id=cluster.topic_id,
        idea=_clip(f"{label}：真正需要先想清楚的问题", 180),
        audience=audience,
        core_tension=_clip(
            f"围绕“{label}”的{_local_trend_wording(cluster)}，"
            "但常见内容缺少可执行判断标准。",
            300,
        ),
        evidence_summary=_clip(
            f"最近7天记录 {cluster.records_7d} 条，公开关注度 "
            f"{cluster.attention_score}，置信度 {cluster.confidence}。",
            300,
        ),
        angles=("避坑清单", "决策对比", "真实过程复盘"),
        title_variants=(
            _clip(f"关于{label}，先别急着做决定", 120),
            _clip(f"{label}最容易忽略的3件事", 120),
            _clip(f"我会如何验证{label}是否值得做", 120),
        ),
        outline=(
            "用具体场景开头",
            "指出核心矛盾",
            "给出三条判断方法",
            "提出一个可回复的问题",
        ),
        conversion_path=conversion,
        risk_flags=(
            "不承诺收入或效果",
            "不虚构案例和数据",
            "不复刻来源内容",
        ),
        evidence_urls=cluster.evidence_urls[:5],
    )


def generate_cards(
    clusters: Iterable[TopicCluster],
    config: RadarConfig,
    enhancer: IdeaEnhancer | None = None,
) -> list[TopicCard]:
    """Build cards only for clusters with evidence and sufficient confidence."""

    cards: list[TopicCard] = []
    for cluster in clusters:
        if cluster.confidence == "low" or not cluster.evidence_urls:
            continue

        draft = _draft(cluster, config)
        card = draft
        if enhancer is not None:
            try:
                enhanced = enhancer.enhance(cluster, draft)
                if _valid_enhancement(enhanced, draft):
                    card = enhanced
            except Exception:
                card = draft

        if card.evidence_urls:
            cards.append(card)
    return cards


def _valid_enhancement(value: object, draft: TopicCard) -> bool:
    if not isinstance(value, TopicCard):
        return False
    if (
        value.topic_id != draft.topic_id
        or value.evidence_urls != draft.evidence_urls
        or any(
            getattr(value, field) != getattr(draft, field)
            for field in _LOCAL_PROSE_FIELDS
        )
    ):
        return False
    for field, maximum in _STRING_LIMITS.items():
        item = getattr(value, field)
        if not isinstance(item, str) or len(item) > maximum:
            return False
    for field, (minimum, maximum, item_maximum) in _TUPLE_LIMITS.items():
        items = getattr(value, field)
        if not isinstance(items, tuple) or not minimum <= len(items) <= maximum:
            return False
        if any(not isinstance(item, str) or len(item) > item_maximum for item in items):
            return False
    if any(
        not _is_safe_creative_text(text)
        for field in _CREATIVE_FIELDS
        for text in _field_strings(value, field)
    ):
        return False
    return True


def _field_strings(card: TopicCard, field: str) -> tuple[str, ...]:
    value = getattr(card, field)
    return (value,) if isinstance(value, str) else value


def _contains_unsupported_claim(value: str) -> bool:
    """Fail closed on deterministic unsupported-claim signals in AI prose."""

    normalized = unicodedata.normalize("NFKC", value).casefold()
    compact = re.sub(r"[\W_]+", "", normalized)
    latin_compact = re.sub(r"[^a-z0-9]+", "", normalized)
    if any(character.isdigit() for character in normalized):
        return True
    if any(
        _is_percentage_or_currency_symbol(character)
        for character in normalized
    ):
        return True
    if any(marker in compact for marker in _CHINESE_CLAIM_MARKERS):
        return True
    if any(currency in compact for currency in _CHINESE_CURRENCY_NAMES):
        return True
    if _CHINESE_QUANTIFIED_CLAIM.search(compact) is not None:
        return True
    if _ENGLISH_PROPORTION_OR_ORDINAL.search(latin_compact) is not None:
        return True
    return any(
        pattern.search(normalized) is not None
        for pattern in (
            _CURRENCY_CODE_PATTERN,
            _ENGLISH_CURRENCY_FAMILIES,
            _ENGLISH_CLAIM_FAMILIES,
            _ENGLISH_QUANTIFIED_CLAIM,
        )
    )


def _is_safe_creative_text(value: str) -> bool:
    """Accept only bounded, non-factual creative framing understood locally."""

    if _contains_unsupported_claim(value):
        return False
    normalized = unicodedata.normalize("NFKC", value).casefold()
    compact = re.sub(r"[\W_]+", "", normalized)
    return compact.startswith(
        _SAFE_CHINESE_CREATIVE_PREFIXES
    ) or _SAFE_ENGLISH_CREATIVE_START.search(normalized) is not None


def _is_percentage_or_currency_symbol(character: str) -> bool:
    if unicodedata.category(character) == "Sc":
        return True
    unicode_name = unicodedata.name(character, "")
    return "PERCENT" in unicode_name or "PER MILLE" in unicode_name
