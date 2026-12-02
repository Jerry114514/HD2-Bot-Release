"""Command parsing and presentation models shared by bot and console."""
import difflib
import json
from pathlib import Path
import re
import unicodedata

from . import data
from .text_renderer import (
    briefing_text as briefing_text, campaigns_text as campaigns_text, clean as clean,
    dss_text as dss_text, news_text as news_text, order_text as order_text,
    planet_text as planet_text, snapshot_text, value as value,
)
from .view_model import (
    FACTIONS as FACTIONS, TASK_NAMES as TASK_NAMES, CardDocument as Result,
    campaign_rows as campaign_rows, mo_tasks as mo_tasks, names, planet_name,
)

ALIASES = {
    "战报": "report", "目前战况如何": "report", "现在在打哪里": "report",
    "重要指令是什么": "mo", "战况如何": "report", "重要指令": "mo",
    "打哪里": "report", "major order": "mo", "majororder": "mo",
    "战线": "campaigns", "dss": "dss", "战役": "briefing", "分析": "analysis",
    "api": "api", "银河星图": "map", "星图": "map",
    "roll": "roll", "随机战备": "roll", "roll战备": "roll",
    "wiki": "wiki", "wiki查询": "wiki", "查wiki": "wiki",
    "btk": "btk", "btk测伤": "btk",
    "拆毁值": "demolition", "拆毁": "demolition",
    "帮助": "help", "help": "help", "星球": "planet", "查询": "planet", "查": "planet",
    "变种": "variant", "查询变种": "variant", "查变种": "variant",
}
VARIANT_TERMS = json.loads((Path(__file__).parent / "variant_terms.json").read_text(encoding="utf-8"))

# ── 未知指令检测（guard 用）：把"像指令但没被解析"的消息转成可操作的提示 ──
COMMAND_CANONICAL = {
    "report": "/战报", "mo": "/重要指令", "campaigns": "/战线", "dss": "/dss",
    "briefing": "/战役", "analysis": "/分析", "api": "/api", "map": "/银河星图",
    "roll": "/roll", "wiki": "/wiki", "btk": "/btk", "help": "/帮助",
    "planet": "/星球", "variant": "/变种",
}
_HINT_MAX_LEN = 20      # 超过视为普通聊天
_HINT_CUTOFF = 0.72     # 相近指令相似度阈值

_HINT_STRIP_LEAD = "/！!？?~、."
_HINT_STRIP_TAIL = "。！？!?…~，, "


def _hint_normalize(event):
    """复用 parse_event 的归一化口径；返回 (candidate, had_slash, wake)"""
    original = getattr(getattr(event, "message_obj", None), "message_str", None)
    if not isinstance(original, str):
        original = getattr(event, "message_str", "")
    wake = False
    is_wake = getattr(event, "is_wake_up", None)
    if callable(is_wake):
        try:
            wake = bool(is_wake())
        except Exception:
            wake = False
    text = " ".join(unicodedata.normalize("NFKC", original or "").split())
    text = re.sub(r"^@[\w.\-]+\s+", "", text)
    had_slash = text.startswith("/")
    candidate = text.lstrip(_HINT_STRIP_LEAD).strip()
    candidate = re.sub(r"[。！？!?…~，,\s]+$", "", candidate).strip()
    return candidate, had_slash, wake


def command_suggestion(event) -> str | None:
    """关键词检测：识别"指令尝试"（@唤醒、前缀唤醒的短消息），输出对应/相近的
    指令提示；普通聊天返回 None（维持 allow_chat / 静默拦截的原行为）。

    判定（全部满足才提示）：唤醒消息 或 带 "/" 前缀；去标点后 ≤20 字符；
    整体或首词与已知指令别名完全相等 或 相似度 ≥0.72。
    """
    candidate, had_slash, wake = _hint_normalize(event)
    if not wake and not had_slash:
        return None
    if not candidate or len(candidate) > _HINT_MAX_LEN:
        return None
    aliases = {k.lower(): k for k in ALIASES}
    match = None
    if candidate.lower() in aliases:
        # 整句就是别名（如 "roll"、"目前战况如何"）
        match = (aliases[candidate.lower()], None)
    elif len(candidate) <= 10:
        # 短输入：首词/次词相近才算指令尝试，避免误伤以同词开头的普通聊天
        for probe in candidate.split()[:2]:
            pl = probe.lower()
            if pl in aliases:
                match = (aliases[pl], None)
                break
            close = difflib.get_close_matches(pl, list(aliases), n=2, cutoff=_HINT_CUTOFF)
            if close:
                match = (aliases[close[0]], aliases[close[1]] if len(close) > 1 else None)
                break
    if match is None:
        if had_slash:
            return "未知指令，请使用 /帮助 查看指令列表。"
        return None
    canon = COMMAND_CANONICAL.get(ALIASES.get(match[0], ""), match[0])
    second = COMMAND_CANONICAL.get(ALIASES.get(match[1], ""), match[1]) if match[1] else None
    if second and second != canon:
        return (f"未知指令「{candidate}」：您是想使用 {canon} 或 {second} 吗？"
                "发送 /帮助 查看完整指令列表。")
    return f"未知指令「{candidate}」：您是想使用 {canon} 吗？发送 /帮助 查看完整指令列表。"


def parse_event(event):
    """Parse the adapter's original text, before AstrBot removes wake prefixes.

    Do not prepend '/' to the processed text: an @ or private message also wakes
    the framework, but must not turn ordinary conversation into an HD2 command.
    """
    original = getattr(getattr(event, "message_obj", None), "message_str", None)
    return parse(original if isinstance(original, str) else getattr(event, "message_str", ""))


def parse(message):
    text = " ".join(unicodedata.normalize("NFKC", message or "").split())
    text = re.sub(r"^@[\w.\-]+\s+", "", text)
    if not text.startswith("/"):
        return None
    text = text[1:].strip()
    for alias in sorted(ALIASES, key=len, reverse=True):
        if text.lower() == alias:
            return ALIASES[alias], "", False
        if text.lower() in (alias + "t", alias + "文字"):
            return ALIASES[alias], "", True
        if text.lower().startswith(alias + " "):
            args = text[len(alias):].strip()
            plain = args in ("t", "文字") or args.endswith((" t", " 文字"))
            if plain:
                args = args.rsplit(" ",1)[0] if " " in args else ""
            return ALIASES[alias], args, plain
    for english, chinese in VARIANT_TERMS.items():
        if text.upper() == english or text in (chinese, chinese + "信息"):
            return "variant", chinese, False
    # Keep the established /<planet>信息 spelling without substring-routing other commands.
    for suffix in ("信息", "情报", "详情", "info"):
        if text.lower().endswith(suffix) and len(text) > len(suffix):
            return "planet", text[:-len(suffix)].strip(), False
    return None


def _planet_exact(doc, query):
    query = data.planet_key(query)
    name_map = names()
    matches = {}
    for planet in doc.get("planets") or []:
        if query in (str(planet.get("index")), data.planet_key(planet.get("name")), data.planet_key(name_map.get(str(planet.get("name")).upper()))):
            matches[str(planet.get("index"))] = planet
    return matches


def _planet_fuzzy(doc, query):
    """按字段打分（精确失败后才调用）：返回 (tier, distance, 英文名, 显示名, planet) 由好到差。"""
    from .search import match_name
    name_map = names()
    rows = []
    for planet in doc.get("planets") or []:
        english = str(planet.get("name") or "")
        chinese = name_map.get(english.upper(), "")
        best = None
        for candidate in (english, chinese):
            if not candidate:
                continue
            score = match_name(query, candidate)
            if score is None:
                continue
            if best is None or score[:2] < best[:2]:
                best = score
        if best is not None:
            rows.append((best[0], best[1], english, chinese or english, planet))
    rows.sort(key=lambda row: (row[0], row[1], len(row[3]), row[3]))
    return rows


def resolve_planet(doc, query):
    """解析星球名：精确（含型号归一、中英文名、ID）优先，其次近似匹配。

    返回 (planet, note)；note 非空表示走了近似匹配，调用方应在正文里告知用户。
    精确匹配出现多个候选时仍按原有口径报歧义，避免近似匹配掩盖真实冲突。
    """
    matches = _planet_exact(doc, query)
    if len(matches) == 1:
        return next(iter(matches.values())), ""
    if matches:
        raise ValueError("星球名称有歧义，请使用星球 ID：" + "、".join(matches))
    ranked = _planet_fuzzy(doc, query)
    if not ranked:
        raise ValueError(f"未找到星球「{query}」，请使用完整中文名、英文名或星球 ID（/查表 星区 可浏览星区列表）")
    tier, distance = ranked[0][0], ranked[0][1]
    best = [row for row in ranked if (row[0], row[1]) == (tier, distance)]
    if len(best) == 1:
        _, _, english, label, planet = best[0]
        note = f"🔎 已按近似匹配：{label}"
        if english and english != label:
            note += f"（{english}）"
        return planet, note
    labels = []
    for row in best:
        if row[3] and row[3] not in labels:
            labels.append(row[3])
        if len(labels) >= 5:
            break
    raise ValueError("未找到精确匹配，可能是：" + "、".join(labels) + "。请使用完整名称或星球 ID。")


def find_planet(doc, query):
    """兼容旧入口：返回解析到的星球（含近似匹配）。"""
    return resolve_planet(doc, query)[0]


def result(kind, query="", doc=None):
    if kind == "api":
        from . import api_watch
        issue = api_watch.fetch_issue60() if doc is None else doc
        body = str(issue.get("body") or "暂无变更记录")
        revision = str(issue.get("revision") or api_watch.issue_revision(issue))
        return Result(
            kind,
            api_watch.issue_text(issue),
            {
                "fetchedAt": issue.get("updated_at") or "未知",
                "_issue_body": body,
                "_issue_payload": issue,
                "_issue_revision": revision,
            },
        )
    doc = data.site_doc() if doc is None else doc
    if kind in ("report", "mo") and (doc.get("assignments_all") or doc.get("strategic")):
        data.enrich_official_texts(doc)
    planet, note, title_cn = None, "", ""
    planet_rate = None
    if kind == "planet":
        planet, note = resolve_planet(doc, query)
        query = planet["name"]
        title_cn = planet_name(planet)
        if note:
            doc = {**doc, "_hd2": {**(doc.get("_hd2") or {}), "planet_match": note}}
        with data.snapshot_scope(doc):
            planet_rate = data.planet_rate_state(doc, planet)
    text = snapshot_text(kind, doc, planet, planet_rate)
    if note:
        text = note + "\n\n" + text
    return Result(kind, text, doc, query, title_cn, planet_rate)


def render_result(view):
    from astrbot_plugin_hd2_war_report import api_card, campaign_cards, order_cards, planet_card, station_card
    functions = {"report": order_cards.render_report_card, "mo": order_cards.render_major_order_card,
                 "campaigns": campaign_cards.render_campaigns_card, "dss": station_card.render_dss_card,
                 "briefing": campaign_cards.render_briefing_card, "api": api_card.render_api_card}
    with data.snapshot_scope(view.document):
        if view.kind == "planet":
            return planet_card.render_planet_card(view.query, title_cn=view.title_cn or None, rate=view.planet_rate)
        return functions[view.kind]()
