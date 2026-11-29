"""Zero-dependency A-share calendar/seasonal theme & event catalyst matcher."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True)
class ThemeRule:
    """A seasonal theme or event catalyst rule with matching keywords."""

    name: str
    keywords: tuple[str, ...]


# Monthly A-share seasonal rotation rules (1..12)
SEASONAL_MONTH_RULES: dict[int, tuple[ThemeRule, ...]] = {
    1: (
        ThemeRule(
            name="年报预增",
            keywords=("年报", "预增", "业绩预增", "扭亏", "业绩暴增", "净利增长", "业绩快报", "业绩预告"),
        ),
        ThemeRule(
            name="春节消费",
            keywords=("春节", "白酒", "食品", "零食", "预制菜", "旅游", "酒店", "餐饮", "影视", "免税", "黄金", "年货"),
        ),
        ThemeRule(
            name="生肖年概念",
            keywords=("生肖", "蛇年", "马年", "龙年", "跨年", "贺岁", "吉祥物"),
        ),
    ),
    2: (
        ThemeRule(
            name="春晚AI/机器人",
            keywords=("春晚", "机器人", "人形机器人", "具身智能", "宇树", "ai", "人工智能", "大模型", "aigc"),
        ),
        ThemeRule(
            name="一号文件(农业/种业)",
            keywords=("一号文件", "农业", "种业", "转基因", "粮食", "化肥", "农药", "农机", "乡村振兴", "生猪"),
        ),
        ThemeRule(
            name="两会前瞻(新质生产力/低空经济)",
            keywords=("两会", "新质生产力", "低空经济", "低空", "无人机", "evtol", "飞行汽车", "通航"),
        ),
    ),
    3: (
        ThemeRule(
            name="两会政策(算力/数字经济/国产替代)",
            keywords=("两会", "算力", "数字经济", "国产替代", "信创", "半导体", "芯片", "数据要素", "人工智能"),
        ),
        ThemeRule(
            name="银发经济",
            keywords=("银发", "养老", "适老化", "康养", "养老医疗", "老年"),
        ),
        ThemeRule(
            name="消费升级",
            keywords=("消费升级", "以旧换新", "家电", "汽车", "智能家居", "消费电子", "美妆", "医美"),
        ),
    ),
    4: (
        ThemeRule(
            name="一季报/年报绩优",
            keywords=("一季报", "年报", "绩优", "业绩超预期", "高股息", "红利", "分红", "预增", "净利增长", "现金流"),
        ),
        ThemeRule(
            name="高股息防御",
            keywords=("高股息", "红利", "银行", "煤炭", "电力", "公用事业", "高速公路", "防御"),
        ),
    ),
    5: (
        ThemeRule(
            name="电力/煤炭(迎峰度夏)",
            keywords=("电力", "煤炭", "迎峰度夏", "火电", "水电", "绿电", "电网", "特高压", "虚拟电厂", "空调"),
        ),
        ThemeRule(
            name="消费电子/半导体",
            keywords=("消费电子", "半导体", "芯片", "存储", "面板", "果链", "华为链", "pcb", "封测"),
        ),
        ThemeRule(
            name="中报预增",
            keywords=("中报", "半年报", "预增", "业绩预告", "业绩超预期", "扭亏"),
        ),
    ),
    6: (
        ThemeRule(
            name="电力/煤炭(迎峰度夏)",
            keywords=("电力", "煤炭", "迎峰度夏", "火电", "水电", "绿电", "电网", "特高压", "虚拟电厂", "空调"),
        ),
        ThemeRule(
            name="消费电子/半导体",
            keywords=("消费电子", "半导体", "芯片", "存储", "面板", "果链", "华为链", "pcb", "封测"),
        ),
        ThemeRule(
            name="中报预增",
            keywords=("中报", "半年报", "预增", "业绩预告", "业绩超预期", "扭亏"),
        ),
    ),
    7: (
        ThemeRule(
            name="军工/商业航天",
            keywords=("军工", "商业航天", "建军节", "卫星", "火箭", "航天", "航空", "导弹", "雷达", "国防"),
        ),
        ThemeRule(
            name="中报披露",
            keywords=("中报", "半年报", "业绩披露", "绩优", "业绩增长", "高分红"),
        ),
        ThemeRule(
            name="水利基建",
            keywords=("水利", "基建", "管网", "防洪", "水泥", "工程机械", "水电基建"),
        ),
    ),
    8: (
        ThemeRule(
            name="军工/商业航天",
            keywords=("军工", "商业航天", "建军节", "卫星", "火箭", "航天", "航空", "导弹", "雷达", "国防"),
        ),
        ThemeRule(
            name="中报披露",
            keywords=("中报", "半年报", "业绩披露", "绩优", "业绩增长", "高分红"),
        ),
        ThemeRule(
            name="水利基建",
            keywords=("水利", "基建", "管网", "防洪", "水泥", "工程机械", "水电基建"),
        ),
    ),
    9: (
        ThemeRule(
            name="双节消费(旅游/免税/影视)",
            keywords=("双节", "国庆", "中秋", "旅游", "景区", "免税", "酒店", "影视", "院线", "航空", "餐饮"),
        ),
        ThemeRule(
            name="消费电子新品链(华为/苹果)",
            keywords=("华为", "苹果", "iphone", "mate", "新品", "消费电子", "折叠屏", "光学", "声学", "射频"),
        ),
    ),
    10: (
        ThemeRule(
            name="三季报验证",
            keywords=("三季报", "业绩验证", "绩优", "预增", "业绩超预期", "净利增长"),
        ),
        ThemeRule(
            name="电商物流",
            keywords=("电商", "物流", "快递", "跨境电商", "双十一", "仓储", "供应链", "无人配送"),
        ),
        ThemeRule(
            name="能源供暖",
            keywords=("供暖", "天然气", "燃气", "煤炭", "热电", "供热", "冬季保供", "油气"),
        ),
    ),
    11: (
        ThemeRule(
            name="冰雪经济",
            keywords=("冰雪", "滑雪", "冰雪旅游", "冬季旅游", "亚冬会", "冰雪运动", "温泉", "东北旅游"),
        ),
        ThemeRule(
            name="银发经济",
            keywords=("银发", "养老", "养老医疗", "康养", "适老化", "医疗器械", "老年"),
        ),
        ThemeRule(
            name="商业航天",
            keywords=("商业航天", "火箭", "发射", "卫星", "航天", "运载火箭", "星网"),
        ),
        ThemeRule(
            name="生肖年/跨年题材",
            keywords=("生肖", "跨年", "蛇年", "马年", "龙年", "贺岁", "跨年妖股"),
        ),
        ThemeRule(
            name="中央经济工作会议预期",
            keywords=("中央经济工作会议", "化债", "amc", "基建", "内需", "促消费", "稳增长", "顺周期"),
        ),
    ),
    12: (
        ThemeRule(
            name="冰雪经济",
            keywords=("冰雪", "滑雪", "冰雪旅游", "冬季旅游", "亚冬会", "冰雪运动", "温泉", "东北旅游"),
        ),
        ThemeRule(
            name="银发经济",
            keywords=("银发", "养老", "养老医疗", "康养", "适老化", "医疗器械", "老年"),
        ),
        ThemeRule(
            name="商业航天",
            keywords=("商业航天", "火箭", "发射", "卫星", "航天", "运载火箭", "星网"),
        ),
        ThemeRule(
            name="生肖年/跨年题材",
            keywords=("生肖", "跨年", "蛇年", "马年", "龙年", "贺岁", "跨年妖股"),
        ),
        ThemeRule(
            name="中央经济工作会议预期",
            keywords=("中央经济工作会议", "化债", "amc", "基建", "内需", "促消费", "稳增长", "顺周期"),
        ),
    ),
}

# Cross-month event catalysts matched from stock/sector/news
EVENT_CATALYST_RULES: tuple[ThemeRule, ...] = (
    ThemeRule(
        name="商业航天",
        keywords=("火箭", "商业航天", "卫星", "运载火箭", "卫星互联网", "发射", "可回收火箭", "星网"),
    ),
    ThemeRule(
        name="AI算力",
        keywords=("ai算力", "算力", "人工智能", "大模型", "gpu", "智算", "数据中心", "光模块", "cpo", "液冷"),
    ),
    ThemeRule(
        name="机器人",
        keywords=("机器人", "人形机器人", "具身智能", "减速器", "灵巧手", "伺服电机"),
    ),
    ThemeRule(
        name="低空经济",
        keywords=("低空经济", "低空", "无人机", "evtol", "飞行汽车", "通航", "适航"),
    ),
    ThemeRule(
        name="冰雪经济",
        keywords=("冰雪", "滑雪", "冰雪旅游", "冬季旅游", "亚冬会", "冰雪运动"),
    ),
    ThemeRule(
        name="银发经济",
        keywords=("银发", "养老", "养老医疗", "适老化", "康养"),
    ),
    ThemeRule(
        name="生肖年概念",
        keywords=("生肖", "蛇年", "马年", "龙年", "跨年", "贺岁"),
    ),
)

# Canonicalize aliases between monthly theme names and catalyst names
_THEME_ALIAS_MAP: dict[str, str] = {
    "生肖年/跨年题材": "生肖年概念",
    "军工/商业航天": "商业航天",
    "春晚AI/机器人": "机器人",
    "两会前瞻(新质生产力/低空经济)": "低空经济",
    "两会政策(算力/数字经济/国产替代)": "AI算力",
}

# Generic index/style board names to ignore when extracting live concept themes
_NOISE_CONCEPTS: frozenset[str] = frozenset({
    "昨日涨停", "昨日连板", "昨日触板", "昨日涨停_含一字", "昨日连板_含一字",
    "融资融券", "深股通", "沪股通", "富时罗素", "MSCI中国", "标准普尔",
    "HS300_", "上证50_", "中证500", "创业板综", "科创50",
    "机构重仓", "基金重仓", "QFII重仓", "社保重仓", "证金持股", "国家队",
    "百元股", "高价股", "低价股", "破净股", "ST股", "转债标的",
    "AB股", "AH股", "B股", "次新股", "新股与次新股", "注册制次新股",
    "参股券商", "参股银行", "参股新三板", "举牌", "股权激励",
    "送转预期", "高送转", "微盘股", "专精特新", "小盘股",
})

# News keyword -> canonical theme mapping for live news theme discovery
_NEWS_THEME_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("AI算力", ("ai算力", "算力", "人工智能", "大模型", "gpu", "智算", "数据中心", "光模块", "cpo", "液冷", "deepseek")),
    ("机器人", ("机器人", "人形机器人", "具身智能", "减速器", "灵巧手", "伺服电机", "宇树")),
    ("低空经济", ("低空经济", "低空", "无人机", "evtol", "飞行汽车", "通航", "适航")),
    ("商业航天", ("商业航天", "火箭", "运载火箭", "卫星互联网", "可回收火箭", "星网", "卫星")),
    ("半导体", ("半导体", "芯片", "存储芯片", "晶圆", "光刻机", "封测", "eda")),
    ("消费电子", ("消费电子", "果链", "华为链", "折叠屏", "ai手机", "ai眼镜", "pcb")),
    ("固态电池", ("固态电池", "半固态", "硫化物", "锂电池", "动力电池")),
    ("新能源", ("新能源", "光伏", "风电", "储能", "特高压", "虚拟电厂", "充电桩")),
    ("信创", ("信创", "国产替代", "鸿蒙", "操作系统", "数据库", "数字经济", "数据要素")),
    ("创新药", ("创新药", "医药", "生物医药", "减肥药", "glp-1", "医疗器械", "cxo")),
    ("并购重组", ("并购重组", "资产重组", "借壳", "并购", "央国企改革", "国企改革")),
    ("量子科技", ("量子科技", "量子计算", "量子通信")),
    ("可控核聚变", ("可控核聚变", "核聚变", "人造太阳", "核电")),
    ("自动驾驶", ("自动驾驶", "智能驾驶", "无人驾驶", "车路云", "智驾")),
    ("冰雪经济", ("冰雪", "滑雪", "冰雪旅游", "冰雪运动", "亚冬会")),
    ("银发经济", ("银发", "养老", "适老化", "康养")),
    ("谷子经济", ("谷子经济", "ip经济", "潮玩", "二次元")),
    ("首发经济", ("首发经济", "首发", "首店经济")),
    ("化债", ("化债", "amc", "地方化债", "城投")),
    ("黄金有色", ("黄金", "贵金属", "有色金属", "稀土", "铜", "铝")),
    ("军工", ("军工", "国防军工", "导弹", "雷达", "航空发动机")),
    ("跨境电商", ("跨境电商", "电商", "双十一", "快递", "物流")),
    ("白酒消费", ("白酒", "促消费", "以旧换新", "免税", "旅游", "食品饮料")),
)

_THEME_KEYWORD_LOOKUP: dict[str, tuple[str, ...]] = {
    name.lower(): kws for name, kws in _NEWS_THEME_KEYWORDS
}
for _rules in SEASONAL_MONTH_RULES.values():
    for _r in _rules:
        _THEME_KEYWORD_LOOKUP.setdefault(_r.name.lower(), _r.keywords)
for _r in EVENT_CATALYST_RULES:
    _THEME_KEYWORD_LOOKUP.setdefault(_r.name.lower(), _r.keywords)


def _normalize_month(month: int) -> int:
    """Clamp month to [1, 12], falling back to 1 on invalid non-int inputs."""
    if isinstance(month, bool):
        return 1
    try:
        m = int(month)
    except (TypeError, ValueError):
        return 1
    if m < 1:
        return 1
    if m > 12:
        return 12
    return m


def _normalize_text(value: str | None) -> str:
    if not isinstance(value, str):
        return ""
    return value.strip().lower()


def _normalize_news_texts(news_texts: Iterable[str] | None) -> list[str]:
    if not news_texts:
        return []
    result: list[str] = []
    for item in news_texts:
        if isinstance(item, str):
            cleaned = item.strip().lower()
            if cleaned:
                result.append(cleaned)
    return result


def _rule_matches(rule: ThemeRule, entity_text: str, news_blob: str) -> tuple[bool, bool]:
    """Return (matched_entity, matched_news) for a ThemeRule."""
    matched_entity = any(kw in entity_text for kw in rule.keywords) if entity_text else False
    matched_news = any(kw in news_blob for kw in rule.keywords) if news_blob else False
    return matched_entity, matched_news


def _is_noise_concept(name: str) -> bool:
    if not name or name in _NOISE_CONCEPTS:
        return True
    if name.startswith(("昨日", "HS300", "上证", "中证", "深证", "创业板")):
        return True
    return False


def _extract_news_text(item: object) -> str:
    if isinstance(item, str):
        return item.strip().lower()
    if isinstance(item, dict):
        parts = []
        for key in ("title", "digest", "summary", "content"):
            val = item.get(key)
            if isinstance(val, str) and val.strip():
                parts.append(val.strip().lower())
        return " ".join(parts)
    return ""


def extract_dynamic_themes(
    zt_pool: Iterable[dict] | None,
    concept_sectors: Iterable[dict | str] | None,
    news_items: Iterable[dict | str] | None,
    max_themes: int = 10,
) -> list[str]:
    """Discover live hot market themes from limit-up industries, top concepts, and news."""
    scores: dict[str, float] = {}

    def _add_score(theme: str, delta: float) -> None:
        cleaned = theme.strip()
        if not cleaned:
            return
        scores[cleaned] = scores.get(cleaned, 0.0) + delta

    # 1. Limit-up pool industries (hybk) weighted by count and连板 height
    if zt_pool:
        hy_counts: dict[str, int] = {}
        hy_bonus: dict[str, float] = {}
        for row in zt_pool:
            if not isinstance(row, dict):
                continue
            hy = str(row.get("hybk") or row.get("industry") or "").strip()
            if not hy or _is_noise_concept(hy):
                continue
            hy_counts[hy] = hy_counts.get(hy, 0) + 1
            try:
                lbc = int(row.get("lbc") or 1)
            except (TypeError, ValueError):
                lbc = 1
            if lbc >= 2:
                hy_bonus[hy] = hy_bonus.get(hy, 0.0) + min(2.0, 0.5 * (lbc - 1))

        for hy, cnt in hy_counts.items():
            if cnt >= 2 or hy_bonus.get(hy, 0.0) > 0:
                _add_score(hy, cnt * 2.0 + hy_bonus.get(hy, 0.0))

    # 2. Top concept sectors (ranked and weighted by pct / net_in_yi)
    if concept_sectors:
        for idx, sec in enumerate(concept_sectors):
            if idx >= 15:
                break
            if isinstance(sec, str):
                name = sec.strip()
                pct = 0.0
                net_in = 0.0
            elif isinstance(sec, dict):
                name = str(sec.get("name") or "").strip()
                try:
                    pct = float(sec.get("pct") or 0.0)
                except (TypeError, ValueError):
                    pct = 0.0
                try:
                    net_in = float(sec.get("net_in_yi") or 0.0)
                except (TypeError, ValueError):
                    net_in = 0.0
            else:
                continue

            if _is_noise_concept(name):
                continue
            # Rank bonus decays from 4.0 down to 1.0
            rank_weight = max(1.0, 4.0 - idx * 0.25)
            perf_bonus = 1.5 if pct >= 2.0 else (0.5 if pct > 0 else 0.0)
            flow_bonus = 1.0 if net_in > 0 else 0.0
            _add_score(name, rank_weight + perf_bonus + flow_bonus)

    # 3. Frequent theme keywords in live news items
    if news_items:
        theme_mentions: dict[str, int] = {}
        for item in news_items:
            text = _extract_news_text(item)
            if not text:
                continue
            for theme_name, keywords in _NEWS_THEME_KEYWORDS:
                if any(kw in text for kw in keywords):
                    theme_mentions[theme_name] = theme_mentions.get(theme_name, 0) + 1

        for theme_name, mentions in theme_mentions.items():
            # Require >= 2 mentions in news, or 1 mention if already backed by zt_pool/concepts
            if mentions >= 2 or theme_name in scores:
                _add_score(theme_name, mentions * 1.8)

    ranked = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
    return [name for name, _ in ranked[:max(1, max_themes)]]


def _dynamic_theme_matches(theme: str, entity_text: str, news_blob: str) -> tuple[bool, bool]:
    """Check whether a dynamic theme name (or its known keywords) matches entity or news."""
    t_norm = theme.strip().lower()
    if not t_norm:
        return False, False
    kws = _THEME_KEYWORD_LOOKUP.get(t_norm)
    if kws:
        hit_entity = (t_norm in entity_text or any(kw in entity_text for kw in kws)) if entity_text else False
        hit_news = (t_norm in news_blob or any(kw in news_blob for kw in kws)) if news_blob else False
        return hit_entity, hit_news

    tokens = [tok.strip() for tok in t_norm.replace("(", "/").replace(")", "").split("/") if len(tok.strip()) >= 2]
    if not tokens:
        tokens = [t_norm]
    hit_entity = any(tok in entity_text for tok in tokens) if entity_text else False
    hit_news = any(tok in news_blob for tok in tokens) if news_blob else False
    return hit_entity, hit_news


def match_seasonal_themes(
    month: int,
    stock_name: str,
    sector_name: str = "",
    news_texts: list[str] | None = None,
    dynamic_themes: Iterable[str] | None = None,
) -> dict:
    """Match a stock/sector/news against dynamic market themes, monthly themes, and event catalysts.

    Args:
        month: Calendar month (1..12). Out-of-range integers are clamped to 1..12.
        stock_name: Stock name (e.g. '长白山').
        sector_name: Sector or concept name (e.g. '旅游及景区').
        news_texts: Optional list of recent news titles/snippets.
        dynamic_themes: Optional live hot themes (from extract_dynamic_themes), prioritized alongside seasonal rules.

    Returns:
        Dict with keys:
        - month_themes: list[str]
        - dynamic_themes: list[str]
        - matched_themes: list[str]
        - score_delta: int (0..6)
        - summary: str
    """
    m = _normalize_month(month)
    month_rules = SEASONAL_MONTH_RULES[m]
    month_themes = [rule.name for rule in month_rules]

    cleaned_dynamic: list[str] = []
    if dynamic_themes:
        seen_dyn: set[str] = set()
        for dt in dynamic_themes:
            if isinstance(dt, str):
                c = dt.strip()
                if c and c not in seen_dyn:
                    seen_dyn.add(c)
                    cleaned_dynamic.append(c)

    stock_norm = _normalize_text(stock_name)
    sector_norm = _normalize_text(sector_name)
    entity_text = f"{stock_norm} {sector_norm}".strip()
    news_list = _normalize_news_texts(news_texts)
    news_blob = "\n".join(news_list)

    matched_dynamic: list[str] = []
    matched_monthly: list[str] = []
    matched_catalysts: list[str] = []
    seen_canonical: set[str] = set()
    score = 0

    for dt in cleaned_dynamic:
        hit_entity, hit_news = _dynamic_theme_matches(dt, entity_text, news_blob)
        if hit_entity or hit_news:
            matched_dynamic.append(dt)
            seen_canonical.add(dt)
            alias = _THEME_ALIAS_MAP.get(dt)
            if alias:
                seen_canonical.add(alias)
            score += 3 if (hit_entity and hit_news) else 2

    for rule in month_rules:
        if rule.name in seen_canonical:
            continue
        hit_entity, hit_news = _rule_matches(rule, entity_text, news_blob)
        if hit_entity or hit_news:
            matched_monthly.append(rule.name)
            seen_canonical.add(rule.name)
            alias = _THEME_ALIAS_MAP.get(rule.name)
            if alias:
                seen_canonical.add(alias)
            # Monthly alignment: +2 base, +1 extra if confirmed by both entity & news
            score += 3 if (hit_entity and hit_news) else 2

    for rule in EVENT_CATALYST_RULES:
        if rule.name in seen_canonical:
            continue
        hit_entity, hit_news = _rule_matches(rule, entity_text, news_blob)
        if hit_entity or hit_news:
            matched_catalysts.append(rule.name)
            seen_canonical.add(rule.name)
            # Event catalyst outside current month's main list: +1 or +2 if both entity & news
            score += 2 if (hit_entity and hit_news) else 1

    matched_themes = matched_dynamic + matched_monthly + matched_catalysts
    score_delta = min(6, max(0, score))

    summary_parts: list[str] = []
    if matched_dynamic:
        summary_parts.append(f"契合当前市场主线：{'、'.join(matched_dynamic)}")
    if matched_monthly:
        summary_parts.append(f"契合{m}月主线：{'、'.join(matched_monthly)}")
    if matched_catalysts:
        if matched_dynamic or matched_monthly:
            summary_parts.append(f"叠加事件催化：{'、'.join(matched_catalysts)}")
        else:
            summary_parts.append(
                f"触发事件催化：{'、'.join(matched_catalysts)}"
                f"（{m}月常规主线：{'、'.join(month_themes[:3])}）"
            )

    if summary_parts:
        summary = "；".join(summary_parts)
    else:
        summary = f"未明显契合{m}月主线（当月关注：{'、'.join(month_themes[:3])}）"

    return {
        "month_themes": month_themes,
        "dynamic_themes": cleaned_dynamic,
        "matched_themes": matched_themes,
        "score_delta": score_delta,
        "summary": summary,
    }
