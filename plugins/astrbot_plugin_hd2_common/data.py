"""Shared, read-only site snapshots and pure war-state calculations.

The shape follows the site's forecast.js and the earlier HD2 datasource work.
Missing observations remain unknown; source time is never replaced with fetch time.
"""
import contextlib
import contextvars
from concurrent.futures import Future
from collections import OrderedDict
import copy
import hashlib
import heapq
import html
from html.parser import HTMLParser
import json
import math
import os
from pathlib import Path
import re
import tempfile
import threading
import time
from datetime import datetime, timezone
from urllib.request import Request, urlopen
from .paths import plugin_cache_dir

_root = os.environ.get("HD2_PROJECT_DIR")
if _root:
    import sys
    if _root not in sys.path:
        sys.path.insert(0, _root)
try:
    import hd2_config as config
except ImportError:
    config = None


def setting(*keys, default=None):
    return config.get(*keys, default=default) if config else default


DEFAULT_SITE = "https://jerry114514.github.io/HD2-Galatic_war-Map"
# 快照缓存落在插件数据目录（data/plugin_data/...），不写插件安装目录。
CACHE = plugin_cache_dir("astrbot_plugin_hd2_common", create=False)
MAJOR_ORDER_BANNER = "./assets/campaign/banner_eagle3.webp"
_memory = OrderedDict()
_lock = threading.RLock()
_inflight = {}
_snapshot = contextvars.ContextVar("hd2_snapshot", default=None)
_site_cache_lock = threading.Lock()
_site_records = OrderedDict()


def site_url(path="data.json"):
    base = setting("data", "site_base", default=DEFAULT_SITE).rstrip("/")
    if path == "data.json":
        configured = setting("data", "news_json_url", default=None)
        return configured if configured and configured != DEFAULT_SITE + "/data.json" else base + "/data.json"
    return base + "/" + path.lstrip("/")


def resource_url(url):
    if url.startswith(DEFAULT_SITE + "/"):
        return site_url(url[len(DEFAULT_SITE) + 1:])
    return url


def get_json(url, ttl=120, timeout=15, force=False, validate=None, stats=None):
    """Share concurrent requests. A nonpositive TTL never reads or retains a response."""
    url = resource_url(url)
    with _lock:
        hit = _memory.get(url) if ttl > 0 else None
        if not force and hit and time.monotonic() - hit[0] < ttl:
            try:
                if validate: validate(hit[1])
            except ValueError:
                _memory.pop(url, None)
            else:
                if stats is not None:
                    stats["cache_hits"] = stats.get("cache_hits", 0) + 1
                _memory.move_to_end(url)
                return copy.deepcopy(hit[1])
        pending = _inflight.get(url)
        owner = pending is None
        if owner:
            pending = _inflight[url] = Future()
    if not owner:
        if stats is not None:
            stats["coalesced"] = stats.get("coalesced", 0) + 1
        value = copy.deepcopy(pending.result(timeout=timeout))
        if validate:
            validate(value)
        return value
    try:
        if stats is not None:
            stats["requests"] = stats.get("requests", 0) + 1
        req = Request(url, headers={"User-Agent": "HD2-Bot/2.0", "Accept": "application/json"})
        with urlopen(req, timeout=timeout) as response:
            value = json.load(response)
        if validate:
            validate(value)
        if ttl > 0 and (not isinstance(value, dict) or not value.get("error")):
            with _lock:
                _memory[url] = (time.monotonic(), copy.deepcopy(value))
                _memory.move_to_end(url)
                while len(_memory) > 256:
                    _memory.popitem(last=False)
        pending.set_result(value)
        return value
    except BaseException as error:
        pending.set_exception(error)
        raise
    finally:
        with _lock:
            _inflight.pop(url, None)


def number(value):
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        value = float(value)
        return value if math.isfinite(value) else None
    except (ValueError, TypeError):
        return None


def timestamp(value):
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).timestamp()
    except (ValueError, TypeError):
        return None


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".write_", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


class _SnapshotOutOfDate(ValueError):
    pass


def _snapshot_epoch(document, max_age):
    if not isinstance(document, dict) or not isinstance(document.get("planets"), list):
        raise ValueError("战况快照格式不完整")
    observed = timestamp(document.get("fetchedAt"))
    if observed is None:
        raise ValueError("缺少战况采集时间")
    if not -300 <= time.time() - observed <= max_age:
        raise _SnapshotOutOfDate("战况数据已过期或采集时间异常")
    return observed


def site_doc(force=False):
    active = _snapshot.get()
    if active is not None:
        return active
    primary = site_url()
    mirror = setting("data", "backup_json_url", default="")
    sources = [primary] + ([mirror] if mirror and mirror != primary else [])
    cache = CACHE / ("site_" + hashlib.sha256(primary.encode()).hexdigest()[:16] + ".json")
    max_age = setting("data", "max_stale_seconds", default=3600)
    ttl = setting("data", "news_cache_ttl", default=120)
    best = None
    out_of_date = False

    def validate(document):
        return _snapshot_epoch(document, max_age)

    def consider(document, source, cached):
        nonlocal best, out_of_date
        try:
            observed = validate(document)
        except _SnapshotOutOfDate:
            out_of_date = True
            return
        except ValueError:
            return
        if best is None or observed > best[0]:
            best = observed, document, source, cached

    for url in sources:
        try:
            document = get_json(url, ttl=ttl, force=force, validate=validate)
            consider(document, url, False)
            if best and time.time() - best[0] <= 600:
                break
        except _SnapshotOutOfDate:
            out_of_date = True
        except (OSError, ValueError):
            continue

    # Console and bot may save concurrently. Compare the generation while holding
    # the disk lock so a delayed response cannot replace a newer cached snapshot.
    from .diagnostics import _process_lock

    def read_record():
        try:
            record = json.loads(cache.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if isinstance(record, dict):
            consider(record.get("document", record), record.get("source") or primary, True)
        return record

    with _site_cache_lock:
        if cache in _site_records:
            consider(*_site_records[cache], cached=True)
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            with _process_lock(cache):
                record = read_record()
                if best is not None:
                    latest = {"document": best[1], "source": best[2]}
                    if latest != record:
                        atomic_json(cache, latest)
        except OSError:
            read_record()
        if best is None:
            if out_of_date:
                raise RuntimeError("战况数据已过期，暂不提供实时结论")
            raise RuntimeError("暂时无法获取战况数据")
        observed, document, source, cached = best
        _site_records[cache] = document, source
        _site_records.move_to_end(cache)
        while len(_site_records) > 4:
            _site_records.popitem(last=False)
    doc = copy.deepcopy(document)
    doc["_hd2"] = {"source": source, "observed_at": doc["fetchedAt"],
                   "stale": cached or time.time() - observed > 600,
                   "fallback_source": source != primary, "version": doc["fetchedAt"]}
    return doc


@contextlib.contextmanager
def snapshot_scope(doc):
    token = _snapshot.set(doc)
    try:
        yield
    finally:
        _snapshot.reset(token)


def fmt_big_num(value):
    n = number(value)
    if n is None:
        return "未知"
    if abs(n) >= 100_000_000:
        return f"{n / 100_000_000:.2f}".rstrip("0").rstrip(".") + "亿"
    if abs(n) >= 10_000:
        return f"{n / 10_000:.1f}".rstrip("0").rstrip(".") + "万"
    return f"{n:g}"


def percent(current, goal):
    current, goal = number(current), number(goal)
    return max(0., min(100., current / goal * 100)) if current is not None and goal and goal > 0 else None


def planet_key(value):
    from .search import planet_key as key
    return key(str(value or "").replace("_", " "))


def _campaign_context(doc, planet, campaign=None):
    """Resolve the campaign/event facts shared by campaign_state and planet_rate_state."""
    idx = planet.get("index")
    camp = campaign if isinstance(campaign, dict) and campaign else next(
        (c for c in doc.get("campaigns", [])
         if str((c.get("planet") or {}).get("index", c.get("planetIndex"))) == str(idx)), {})
    event = next((e for e in doc.get("planet_events", [])
                  if str(e.get("planetIndex")) == str(idx) and e.get("eventType") == 1), None)
    event = event or planet.get("event") or {}
    defending = bool(event) or str(camp.get("campaignType", "")).lower() == "defense" or str(camp.get("type")) in ("1", "2", "4", "defense")
    hp = number(event.get("health") if defending else planet.get("health"))
    maxhp = number(event.get("maxHealth") if defending else planet.get("maxHealth"))
    progress = number(camp.get("defendersProgress")) if defending else None
    if progress is None and hp is not None and maxhp and maxhp > 0:
        progress = max(0., min(100., (1 - hp / maxhp) * 100))
    if not defending and planet.get("currentOwner") in ("Humans", 1):
        progress = 100.
    deadline = event.get("endTime") or camp.get("endTime")
    remaining = number(camp.get("remainingTime"))
    if not deadline and remaining is not None and timestamp(doc.get("fetchedAt")) is not None:
        deadline = datetime.fromtimestamp(timestamp(doc["fetchedAt"]) + remaining, timezone.utc).isoformat()
    owner = planet.get("currentOwner")
    return {"camp": camp, "event": event, "defending": defending, "progress": progress,
            "health": hp, "max_health": maxhp, "deadline": deadline,
            "resistance": 0. if defending else number(planet.get("resistance")), "owner": owner,
            "faction": camp.get("faction") or event.get("faction") or owner,
            "status": "防御战役中" if defending else "已解放" if owner in ("Humans", 1) else "解放战役中" if camp else "敌方控制"}


def campaign_state(doc, planet):
    ctx = _campaign_context(doc, planet)
    defending, maxhp = ctx["defending"], ctx["max_health"]
    rate = number(ctx["camp"].get("defendersRate")) if defending else None
    measured = rate is not None
    players, impact = number(planet.get("players")), number(doc.get("impactMultiplier"))
    if rate is None and None not in (players, impact, ctx["resistance"]) and maxhp and maxhp > 0:
        rate = players * impact * 90 / maxhp * 100 - ctx["resistance"]
    return {"defending": defending, "progress": ctx["progress"], "health": ctx["health"],
            "max_health": maxhp, "deadline": ctx["deadline"], "rate": rate, "measured": measured,
            "resistance": ctx["resistance"], "faction": ctx["faction"], "status": ctx["status"]}


def dss_phase(dss, action):
    active = bool(set(action.get("effectIds") or []) & set(dss.get("activeEffectIds") or []))
    return "已激活" if active else "冷却中" if action.get("status") == 3 else "募捐中"


DSS_RESOURCE_NAMES = {
    3992382197: "普通样本",
    2985106497: "稀有样本",
    3608481516: "申购点",
}
DSS_HERO_IMAGES = {
    "飞鹰风暴": "eagle_storm.webp",
    "飞鹰毒气风暴": "eagle_storm.webp",
    "飞鹰封锁": "eagle_storm.webp",
    "轨道封锁": "orbital_blockade.webp",
    "重型军械分发": "heavy_ordnance.webp",
    "星球轰炸": "heavy_ordnance.webp",
}
DSS_HERO_FALLBACK = "eagle_storm.webp"


def _dss_catalog_entries(variables=None):
    if variables is None:
        from .sources import table_candidates
        for path in table_candidates("hd2_variables.json"):
            try:
                with open(path, encoding="utf-8") as stream:
                    variables = json.load(stream)
                break
            except (OSError, ValueError, TypeError):
                continue
    if not isinstance(variables, dict):
        return []
    for category in variables.get("categories") or []:
        if isinstance(category, dict) and category.get("key") == "tactical_action":
            return [
                entry for entry in category.get("entries") or []
                if isinstance(entry, dict) and not (1238 in (entry.get("effect_ids") or []))
            ]
    return []


def _dss_matching_entry(action, entries):
    effect_ids = {
        number(value) for value in action.get("effectIds") or []
        if number(value) is not None
    }
    candidates = []
    for entry in entries or ():
        wanted = {
            number(value) for value in entry.get("effect_ids") or []
            if number(value) is not None
        }
        if wanted and wanted.issubset(effect_ids):
            candidates.append(entry)
    if candidates:
        candidates.sort(key=lambda entry: len(entry.get("effect_ids") or []), reverse=True)
        return candidates[0]
    action_id = number(action.get("id32"))
    if action_id is not None:
        for entry in entries or ():
            if number(entry.get("action_id32")) == action_id:
                return entry
    return {
        "cn": action.get("name") or "未知战术行动",
        "desc": "暂无本地中文说明。",
        "effect_ids": sorted(effect_ids),
    }


def _dss_display_name(value):
    text = str(value or "未知战术行动")
    return re.sub(
        r"^[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D\s]+",
        "",
        text,
    ).strip() or text


def _dss_resource_lines(action):
    lines = []
    for cost in action.get("cost") or []:
        if not isinstance(cost, dict):
            continue
        resource = DSS_RESOURCE_NAMES.get(number(cost.get("itemMixId")))
        if not resource:
            lines.append("捐赠资源待确认")
            continue
        amount = number(cost.get("maxDonation"))
        period = number(cost.get("maxDonationPeriodSec"))
        if amount is None or amount <= 0 or period is None or period <= 0:
            lines.append("捐赠资源：" + resource)
            continue
        hours = period / 3600
        cycle = f"{hours:g} 小时" if hours.is_integer() else f"{period:g} 秒"
        lines.append(
            f"每人每 {cycle}最多捐赠 {fmt_big_num(amount)} {resource}"
        )
    return lines


def dss_action_models(dss, variables=None):
    """Map runtime DSS actions to the site's catalog, images and donation fields."""
    actions = [
        action for action in (dss or {}).get("tacticalActions") or []
        if isinstance(action, dict) and number(action.get("status")) in (1, 2, 3)
    ]
    entries = _dss_catalog_entries(variables)
    models = []
    for action in actions:
        entry = _dss_matching_entry(action, entries)
        name = _dss_display_name(entry.get("cn") or action.get("name"))
        status = int(number(action.get("status")) or 1)
        phase = "已激活" if status == 2 else "冷却中" if status == 3 else "募捐中"
        cost = next((row for row in action.get("cost") or [] if isinstance(row, dict)), {})
        current = number(cost.get("current"))
        target = number(cost.get("target"))
        progress = percent(current, target)
        models.append({
            "action": action,
            "entry": entry,
            "id32": action.get("id32"),
            "name": name,
            "description": entry.get("desc") or "暂无本地中文说明。",
            "status": status,
            "phase": phase,
            "is_active": status == 2,
            "is_cooldown": status == 3,
            "current": current,
            "target": target,
            "progress": progress,
            "resource": DSS_RESOURCE_NAMES.get(number(cost.get("itemMixId"))) or "资源",
            "resource_lines": _dss_resource_lines(action),
            "image": DSS_HERO_IMAGES.get(name, DSS_HERO_FALLBACK),
            "effect_ids": [number(value) for value in action.get("effectIds") or []
                           if number(value) is not None],
        })
    return models


def player_distribution(doc):
    dist = doc.get("player_distribution") or {}
    return {"total": number(dist.get("total", ((doc.get("war") or {}).get("statistics") or {}).get("playerCount"))),
            **{key:number(dist.get(key)) for key in ("humans","terminids","automatons","illuminate")},
            "updatedAt": dist.get("updatedAt") or doc.get("fetchedAt")}


def current_phase(campaign):
    phases = campaign.get("phases") or []
    return next((p for p in phases if p.get("id") is not None and p.get("id")==campaign.get("current_phase_id")), None) or next((p for p in phases if p.get("status")==0), None) or (phases[0] if phases else {})


# Arrowhead dispatch markup: <i=1>/<ci=3>; a bare <i>/<ci> means "1" (site parity).
_RICH_OPEN_RE = re.compile(r"<(i|ci)(?:=([0-9]+))?>", re.I)
_BREAK_RE = re.compile(r"<br\s*/?>", re.I)
_RICH_TONES = {"1": "yellow", "3": "blue"}
_TONE_MARK = {"yellow": "\x01Y\x01", "blue": "\x01B\x01", None: "\x01E\x01"}


class _DispatchMarkupParser(HTMLParser):
    """Parse only the controlled ``i``/``ci`` pairs; every tag is consumed as markup.

    HTMLParser supplies the HTML tokenisation rules (quoted attributes, comments and
    entities) without converting our result into HTML.  Tone intervals are recorded
    only after their matching end tag arrives, so an unclosed opening tag is stripped
    without colouring the rest of the message.
    """

    _TAG_LIKE_RE = re.compile(r"<\s*/?\s*(?=[A-Za-z!?])[^>]*(?:>|$)", re.S)

    def __init__(self):
        # convert_charrefs=False keeps user text distinct from raw markup.  Entity
        # results are appended as literal text and are never parsed as a second tag.
        super().__init__(convert_charrefs=False)
        self.chars = []
        self.intervals = []
        self._raw = []
        self._stack = []
        self._sequence = 0

    def _append(self, value):
        if value:
            self.chars.extend(value)

    def _flush_raw(self):
        if not self._raw:
            return
        value = "".join(self._raw)
        self._raw.clear()
        # A truncated raw tag is still markup to the sender.  Encoded '<' reaches
        # handle_entityref/handle_charref and therefore never passes through here.
        value = self._TAG_LIKE_RE.sub("", value)
        self._append(html.unescape(value))

    def _flush_before_markup(self):
        # ``<<tag>`` makes HTMLParser return the extra '<' as data before the
        # start tag.  It is a truncated prefix, not literal content.
        value = "".join(self._raw)
        if value.endswith("<"):
            self._raw[:] = [value[:-1]] if value[:-1] else []
        self._flush_raw()

    def handle_data(self, value):
        self._raw.append(value)

    def handle_entityref(self, name):
        self._flush_raw()
        self._append(html.unescape(f"&{name};"))

    def handle_charref(self, name):
        self._flush_raw()
        self._append(html.unescape(f"&#{name};"))

    def handle_starttag(self, tag, attrs):
        self._flush_before_markup()
        if tag == "br":
            self._append("\n")
            return
        match = _RICH_OPEN_RE.fullmatch(self.get_starttag_text() or "")
        if not match:
            # An attribute or malformed suffix disqualifies the tag.  Keep its
            # contents, but never turn it into an emphasis directive.
            return
        tag = match.group(1).lower()
        tone = _RICH_TONES.get(match.group(2) or "1")
        self._stack.append((tag, tone, len(self.chars), self._sequence))
        self._sequence += 1

    def handle_endtag(self, tag):
        self._flush_before_markup()
        if tag not in ("i", "ci"):
            return
        index = next(
            (position for position in range(len(self._stack) - 1, -1, -1)
             if self._stack[position][0] == tag),
            None,
        )
        if index is None:
            return
        _tag, tone, start, sequence = self._stack[index]
        # Tags left open inside a mismatched close are unclosed and lose emphasis.
        del self._stack[index:]
        if tone and len(self.chars) > start:
            self.intervals.append((start, len(self.chars), tone, sequence))

    def handle_comment(self, value):
        self._flush_before_markup()

    def handle_decl(self, value):
        self._flush_before_markup()

    def handle_pi(self, value):
        self._flush_before_markup()

    def unknown_decl(self, value):
        self._flush_before_markup()

    def finish(self):
        self.close()
        self._flush_raw()
        tones = [None] * len(self.chars)
        if self.intervals:
            # Later openings are inner spans.  A max heap picks the innermost
            # active interval while expired intervals are discarded lazily.
            intervals = sorted(self.intervals, key=lambda row: row[0])
            active = []
            cursor = 0
            for position in range(len(self.chars)):
                while cursor < len(intervals) and intervals[cursor][0] <= position:
                    start, end, tone, sequence = intervals[cursor]
                    heapq.heappush(active, (-sequence, end, tone))
                    cursor += 1
                while active and active[0][1] <= position:
                    heapq.heappop(active)
                if active:
                    tones[position] = active[0][2]
        runs = []
        start = 0
        while start < len(self.chars):
            end = start + 1
            while end < len(self.chars) and tones[end] == tones[start]:
                end += 1
            text = "".join(self.chars[start:end])
            if text:
                runs.append((text, tones[start]))
            start = end
        return runs


def _rich_runs(value):
    text = str(value or "")
    for marker in _TONE_MARK.values():
        text = text.replace(marker, "")
    text = text.replace("\x01", "").replace("\x02", "")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if not text:
        return []
    parser = _DispatchMarkupParser()
    try:
        parser.feed(text)
        return parser.finish()
    except Exception:
        # HTMLParser is deliberately tolerant, but malformed declarations have
        # changed exception behaviour between Python versions.  The fallback is
        # conservative: remove every tag-like span and assign no emphasis.
        plain = _BREAK_RE.sub("\n", text)
        plain = re.sub(
            r"<\s*/?\s*(?=[A-Za-z!?])[^>]*(?:>|$)", "", plain, flags=re.S
        )
        plain = html.unescape(plain)
        return [(plain, None)] if plain else []


def _rich_text(value, tones=False):
    """Return safe plain text, optionally with internal tone marks for parity."""
    runs = _rich_runs(value)
    if not tones:
        return "".join(text for text, _tone in runs)
    return "".join(
        (_TONE_MARK[tone] + text + _TONE_MARK[None]) if tone else text
        for text, tone in runs
    )


def _plain_rich_text(value):
    return _rich_text(value).strip()


def rich_text_runs(value):
    """Return ``[(text, "yellow"|"blue"|None), ...]`` with adjacent runs merged."""
    return _rich_runs(value)


def split_rich_text(value):
    """Split a dispatch headline from its body, keeping the body's emphasis runs."""
    title, body = _split_text(value)
    raw = _BREAK_RE.sub("\n", str(value or ""))
    kept, dropped = [], False
    for line in raw.splitlines():
        if not dropped and _plain_rich_text(line):
            dropped = True
            continue
        if dropped:
            kept.append(line)
    return title, body, rich_text_runs("\n".join(kept).strip())


_CJK_RE = re.compile(r"[\u3400-\u9fff]")

# The same intent as the public site's HD2Rich.pickLocalized: machine-translated
# rich text wins only when it is really Chinese, then official Chinese, then old
# plain translations.  English-bearing fields belong to the fallback tier.
NEWS_LOCALIZED_FIELDS = (
    "translated_rich",
    "official_message",
    "translated",
    "message_zh",
    "raw_message",
    "message",
)
NEWS_FALLBACK_FIELDS = (
    "official_message",
    "raw_message",
    "message",
    "original",
    "translated",
    "message_zh",
)


def _dispatch_candidate(source, value):
    if value is None:
        return None
    runs = rich_text_runs(value)
    text = "".join(part for part, _tone in runs).strip()
    if not text:
        return None
    return {
        "source": source,
        "title": text.splitlines()[0].strip(),
        "text": text,
        "rich_text": runs,
    }


def pick_localized_content(candidates, fallback=()):
    """Pick the first truly Chinese candidate, then the supplied source fallback.

    ``candidates`` and ``fallback`` are ordered ``(source_name, value)`` pairs.
    Candidate text is projected through the rich-text safety parser before the
    public site's CJK test, so an English official body cannot win merely because
    it carries emphasis tags.
    """
    for source, value in candidates:
        content = _dispatch_candidate(source, value)
        if content and _CJK_RE.search(content["text"]):
            return content
    for source, value in fallback:
        content = _dispatch_candidate(source, value)
        if content:
            return content
    return {"source": "", "title": "", "text": "", "rich_text": []}


def dispatch_content(item):
    """Resolve one news/dispatch object by localization rather than tag presence."""
    if not isinstance(item, dict):
        return {"source": "", "title": "", "text": "", "rich_text": []}
    return pick_localized_content(
        [(source, item.get(source)) for source in NEWS_LOCALIZED_FIELDS],
        [(source, item.get(source)) for source in NEWS_FALLBACK_FIELDS],
    )


def _split_text(value):
    plain = _plain_rich_text(value)
    lines = [line.strip() for line in plain.splitlines()]
    first = next((line for line in lines if line), "")
    body = plain
    if first:
        body = re.sub(r"^\s*" + re.escape(first) + r"\s*", "", plain, count=1).strip()
    return first, body


def _stable_major_order_revision(doc, assignment):
    assignment_id = assignment.get("id")
    if assignment_id not in (None, "", 0, -1, "0", "-1"):
        return str(assignment_id)
    tasks = []
    for task in assignment.get("tasks") or []:
        if isinstance(task, dict):
            tasks.append({
                "index": task.get("index"),
                "type": task.get("type"),
                "values": task.get("values"),
                "goal": task.get("goal"),
            })
    war = doc.get("war") or {}
    key = "|".join(str(value or "") for value in (
        war.get("warId", war.get("id")),
        assignment.get("startTime", assignment.get("startedAt")),
        assignment.get("deadline"),
        json.dumps(tasks, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
    ))
    return "h:" + hashlib.sha256(key.encode()).hexdigest()[:12] if key.strip("|") else ""


def current_major_order(doc):
    """Only attach enriched data if its identity is compatible with the assignment."""
    assignment_id = (doc.get("assignments") or {}).get("id")
    major = doc.get("major_order") or {}
    translated_id = major.get("id32")
    if (assignment_id not in (None, "") and translated_id not in (None, "")
            and str(assignment_id) != str(translated_id)):
        return {}
    return major


def major_order_content(doc):
    """Resolve the current MO without borrowing old dispatches or campaign text."""
    assignment = doc.get("assignments") or {}
    major_order = current_major_order(doc)
    # The site's startTime is normally a war-clock counter; startedAt is UTC.
    started = timestamp(assignment.get("startedAt")) or timestamp(assignment.get("startTime"))
    # Official dispatches can arrive a minute before the order starts. During a
    # confirmed rollover, an earlier announcement can still refer to the old ID.
    rollover = assignment.get("id") is not None and not major_order
    frontier = started - (300 if rollover else 48 * 3600) if started is not None else None
    dispatches = []
    for dispatch in doc.get("dispatches") or []:
        if not isinstance(dispatch, dict):
            continue
        title = str(dispatch.get("message") or dispatch.get("title") or "")
        if not re.search(r"NEW\s+MAJOR\s+ORDER", title, re.I):
            continue
        published = timestamp(dispatch.get("published") or dispatch.get("publishedAt"))
        if frontier is not None and (published is None or published < frontier):
            continue
        if rollover and frontier is None:
            continue
        dispatches.append((published or 0, number(dispatch.get("id")) or 0, dispatch))
    dispatches.sort(key=lambda row: (row[0], row[1]), reverse=True)

    dispatch = dispatches[0][2] if dispatches else None
    dispatch_id = dispatch.get("id") if dispatch else None
    news_item = {}
    if dispatch_id is not None:
        news_item = next(
            (
                item for item in doc.get("news") or []
                if isinstance(item, dict) and str(item.get("id")) == str(dispatch_id)
            ),
            {},
        )
    localized = [
        ("translated_rich", news_item.get("translated_rich")),
        ("major_order.translated_rich", major_order.get("translated_rich")),
        ("official_message", news_item.get("official_message")),
        ("major_order.official_message", major_order.get("official_message")),
        ("translated", news_item.get("translated")),
        ("message_zh", news_item.get("message_zh")),
        ("major_order.translated", major_order.get("translated")),
        ("raw_message", news_item.get("raw_message")),
        ("major_order.raw_message", major_order.get("raw_message")),
        ("message", news_item.get("message")),
        ("major_order.translated_brief", major_order.get("translated_brief")),
        ("assignment.briefing", assignment.get("briefing")),
        ("dispatch.message", (dispatch or {}).get("message")),
    ]
    fallback = [
        # Unlocalized older snapshots still preserve tagged English if no Chinese
        # candidate exists, then plain original/briefing text.
        ("official_message", news_item.get("official_message")),
        ("major_order.official_message", major_order.get("official_message")),
        ("raw_message", news_item.get("raw_message")),
        ("major_order.raw_message", major_order.get("raw_message")),
        ("message", news_item.get("message")),
        ("translated", news_item.get("translated")),
        ("message_zh", news_item.get("message_zh")),
        ("major_order.translated", major_order.get("translated")),
        ("major_order.translated_brief", major_order.get("translated_brief")),
        ("assignment.briefing", assignment.get("briefing")),
        ("dispatch.message", (dispatch or {}).get("message")),
    ]
    picked = pick_localized_content(localized, fallback)
    raw_text, text_source = "", picked["source"]
    if text_source:
        # Keep the original source string so split_rich_text can retain markup.
        source_values = dict(localized + fallback)
        raw_text = str(source_values.get(text_source) or "")

    banners = []
    for source in (
        major_order.get("banner_image_local"),
        major_order.get("banner_image"),
        MAJOR_ORDER_BANNER,
    ):
        if source and source not in banners:
            banners.append(source)
    return {
        "title": _plain_rich_text(major_order.get("title") or assignment.get("title")) or "重要指令",
        "text": _plain_rich_text(raw_text),
        "rich_text": rich_text_runs(raw_text),
        "source": text_source,
        "dispatch_id": dispatch_id,
        "published": dispatch.get("published") if dispatch else None,
        "banner_sources": banners,
        "revision": _stable_major_order_revision(doc, assignment),
    }


PHASE_STATUS = {
    0: ("in_progress", "进行中", "IN PROGRESS"),
    2: ("success", "成功", "SUCCESS"),
    3: ("failure", "失败", "FAILURE"),
}


def campaign_zh_document(force=False):
    return get_json(
        site_url("data/campaign_zh.json"),
        ttl=setting("data", "campaign_zh_cache_ttl", default=300),
        force=force,
    )


def official_texts_document(force=False):
    return get_json(
        site_url("data/translated/official_texts.json"),
        ttl=setting("data", "official_texts_cache_ttl", default=300),
        force=force,
    )


def enrich_official_texts(doc, force=False):
    if isinstance(doc.get("official_texts"), dict):
        return doc
    try:
        doc["official_texts"] = official_texts_document(force=force)
    except (OSError, ValueError, TypeError):
        doc["official_texts"] = {}
    return doc


def campaign_image_sources(campaign, phase=None):
    phase = phase or {}
    sources = []
    for source in (
        phase.get("intro_image_local"),
        phase.get("intro_image"),
        campaign.get("banner_image_local"),
        campaign.get("banner_image"),
    ):
        if source and source not in sources:
            sources.append(source)
    return sources


def campaign_view(doc, translations=None):
    """Normalize every active campaign phase and apply campaign_zh by stable IDs."""
    campaign = copy.deepcopy(doc.get("active_campaign") or {})
    if campaign.get("available") is False or not campaign:
        return campaign
    phases = [dict(phase) for phase in campaign.get("phases") or [] if isinstance(phase, dict)]
    needs_translation = (
        not _plain_rich_text(campaign.get("title_cn"))
        or not _plain_rich_text(campaign.get("description_cn"))
        or any(
            not _plain_rich_text(phase.get("title_cn"))
            or not _plain_rich_text(phase.get("briefing_cn"))
            for phase in phases
        )
    )
    if needs_translation and translations is None:
        try:
            translations = campaign_zh_document()
        except (OSError, ValueError, TypeError):
            translations = {}
    if not isinstance(translations, dict):
        translations = {}
    episodes = (translations or {}).get("episodes") or {}
    episode = episodes.get(str(campaign.get("id"))) or episodes.get(
        "title:" + str(campaign.get("title") or "").strip().upper()
    ) or {}
    translated_phases = episode.get("phases") or {}
    campaign["title_cn"] = (
        _plain_rich_text(campaign.get("title_cn"))
        or _plain_rich_text(episode.get("title"))
    )
    campaign["description_cn"] = (
        _plain_rich_text(campaign.get("description_cn"))
        or _plain_rich_text(episode.get("description"))
    )

    normalized = []
    for index, phase in enumerate(phases):
        phase_zh = translated_phases.get(str(phase.get("id"))) or {}
        status_key, status_cn, status_en = PHASE_STATUS.get(
            phase.get("status"),
            (
                str(phase.get("status_key") or "unknown"),
                str(phase.get("status_cn") or "未知"),
                "",
            ),
        )
        if phase.get("status_key"):
            status_key = str(phase["status_key"])
        if phase.get("status_cn"):
            status_cn = str(phase["status_cn"])
        status_en = {
            "in_progress": "IN PROGRESS",
            "success": "SUCCESS",
            "failure": "FAILURE",
        }.get(status_key, status_en)
        outcome = _plain_rich_text(phase.get("outcome"))
        if not outcome:
            outcome = {
                "in_progress": "进行中，尚未发布最终战报",
                "success": "该阶段已完成，战术目标达成。",
                "failure": "该阶段未能达成全部目标。",
            }.get(status_key, "暂无可用战报。")
        reward = phase.get("reward")
        if isinstance(reward, list):
            reward = reward[0] if reward else None
        normalized.append({
            **phase,
            "index": index,
            "title": _plain_rich_text(phase.get("title")),
            "title_cn": (
                _plain_rich_text(phase.get("title_cn"))
                or _plain_rich_text(phase_zh.get("title"))
            ),
            "briefing": _plain_rich_text(phase.get("briefing")),
            "briefing_cn": (
                _plain_rich_text(phase.get("briefing_cn"))
                or _plain_rich_text(phase_zh.get("briefing"))
            ),
            "outcome": outcome,
            "status_key": status_key,
            "status_cn": status_cn,
            "status_en": status_en,
            "reward": reward,
            "image_sources": campaign_image_sources(campaign, phase),
        })
    campaign["phases"] = normalized
    current_index = next(
        (index for index, phase in enumerate(normalized)
         if phase.get("id") is not None
         and str(phase.get("id")) == str(campaign.get("current_phase_id"))),
        None,
    )
    if current_index is None and isinstance(campaign.get("current_phase_index"), int):
        candidate = campaign["current_phase_index"]
        if 0 <= candidate < len(normalized):
            current_index = candidate
    if current_index is None:
        current_index = next(
            (index for index, phase in enumerate(normalized) if phase.get("status") == 0),
            len(normalized) - 1 if normalized else None,
        )
    campaign["current_phase_index"] = current_index
    campaign["phase_count"] = len(normalized)
    wins = sum(1 for phase in normalized if phase.get("status_key") == "success")
    losses = sum(1 for phase in normalized if phase.get("status_key") == "failure")
    running = any(phase.get("status_key") == "in_progress" for phase in normalized)
    episode_running = number(campaign.get("episodes_running")) or 1
    campaign["overall_status"] = (
        "in_progress" if episode_running <= 3 and running
        else "victory" if wins > losses
        else "defeat" if losses > wins
        else "in_progress"
    )
    return campaign


def region_frames(planet_index, region_index):
    doc = get_json(site_url("data/recent/planet_regions.json"), ttl=300)
    hits = []
    for frame in doc.get("data") or []:
        active = _snapshot.get()
        observed = timestamp(active.get("fetchedAt")) if active else None
        frame_time = timestamp(frame.get("timestampUtc"))
        if observed is not None and (frame_time is None or frame_time > observed):
            continue
        for region in frame.get("planetRegions") or []:
            if region.get("planetIndex") == planet_index and region.get("regionIndex") == region_index and timestamp(frame.get("timestampUtc")) is not None:
                hits.append({**region, "timestampUtc": frame["timestampUtc"]})
    hits.sort(key=lambda row: timestamp(row["timestampUtc"]))
    if not hits:
        return None
    regen = next((r.get("regerPerSecond", r.get("regenPerSecond")) for r in reversed(hits)
                  if r.get("regerPerSecond", r.get("regenPerSecond")) is not None), None)
    return hits[0], hits[-1], number(regen)


def region_rate(planet, region, impact):
    """Regional rate (net %/h, resistance %/h, measured).

    ``resistance`` divides by this region's maxHealth (the region health
    pool), NOT the 1M-health baseline used by the site's ``resEq``; that
    equivalent is ``regenPerSecond * 3600 / 1e6 * 100``. Do not mix the two.
    """
    maxhp = number(region.get("maxHealth"))
    if not maxhp or maxhp <= 0 or str(region.get("owner")).lower() in ("humans", "1"):
        return None
    try:
        frames = region_frames(planet.get("index"), region.get("regionIndex"))
    except (OSError, ValueError):
        frames = None
    regen, net, measured = frames[2] if frames else None, None, False
    if frames:
        first, last, _ = frames
        t0, t1 = timestamp(first["timestampUtc"]), timestamp(last["timestampUtc"])
        age = time.time() - t1
        if not -300 <= age <= 10800:
            frames, regen = None, None
        elif (t1 - t0 >= 1800 and first.get("owner") == last.get("owner")
              and all(number(f.get("health")) is not None for f in (first, last))
              and not all(f["health"] >= maxhp * .9995 for f in (first, last))):
            net = -(last["health"] - first["health"]) / maxhp * 100 / ((t1 - t0) / 3600)
            measured = True
    resistance = regen * 3600 / maxhp * 100 if regen is not None else None
    players, impact = number(region.get("players")), number(impact)
    if net is None and None not in (players, impact, resistance):
        net = players * impact * 90 / maxhp * 100 - resistance
    return net, resistance, measured


# ── 星球级速率：实测帧优先，推演兜底 ──────────────────────────────────────────
# 口径对齐主站 js/rate-source.js + planet.html：
#   实测净速率 = −(末帧血量 − 首帧血量) / 满血 * 100 / 帧间隔小时
#   推演净速率 = 在线玩家 * 影响系数 * 90 / 满血 * 100 − 抵抗度
#   当前推进（gross） = 净速率 + 抵抗度；等效抵抗度 = 抵抗度 * 满血 / 100 万
RATE_DEFAULT_WINDOW_HOURS = 1.0   # 主站 data/recent/index.json 的 windowHours（当前值）
RATE_FRESH_MAX_HOURS = 3.0        # 主站 FRESH_MAX_H：末帧超过 3h 视为过期
RATE_MIN_SPAN_HOURS = 0.24        # 主站 spanOf：窗口至少约 14 分钟
RATE_CAP_TOL = 0.0005             # 主站 CAP_TOL：满血顶格容差
RATE_LIB_K = 90.0                 # 主站 LIB_RATE_K（2026-09-29 标定）
RATE_MAX_ETA_HOURS = 720.0        # 主站 ETA_MAX_H：30 天
BASE_MAX_HEALTH = 1_000_000.0     # 主站等效抵抗度基准
RATE_STRENGTH_MID = 2.0           # 抵抗强度分档：< 2 低，2~4 中
RATE_STRENGTH_HIGH = 4.0          # ≥ 4 高


def planet_frames(planet_index):
    """Return the site's recent CDN frames for one planet, oldest first, or None.

    Reads data/recent/planet_<index>.json, the same file the site's
    rate-source.js uses. Frames newer than the enclosing snapshot are dropped
    so a snapshot render never consumes future observations.
    """
    index = number(planet_index)
    if index is None or not math.isfinite(index) or index != int(index):
        return None
    try:
        doc = get_json(site_url("data/recent/planet_%d.json" % int(index)), ttl=300)
        rows = doc.get("data") or []
        frames = [frame for frame in rows
                  if isinstance(frame, dict) and timestamp(frame.get("timestampUtc")) is not None]
    except (AttributeError, OSError, TypeError, ValueError):
        return None
    active = _snapshot.get()
    observed = timestamp(active.get("fetchedAt")) if active else None
    if observed is not None:
        frames = [frame for frame in frames if timestamp(frame["timestampUtc"]) <= observed]
    frames.sort(key=lambda frame: timestamp(frame["timestampUtc"]))
    return frames or None


def _rate_measure(frames, maxhp, window_hours, now):
    """Measure a net rate from frames; return (net, hours, frame_count, reason)."""
    if not frames:
        return None, None, 0, "noframes"
    if maxhp is None or not maxhp > 0:
        return None, None, 0, "bad"
    rows = []
    for frame in frames:
        frame_time = timestamp(frame.get("timestampUtc"))
        if frame_time is not None:
            rows.append((frame_time, frame))
    rows.sort(key=lambda row: row[0])
    if len(rows) < 2:
        return None, None, len(rows), "noframes"
    last_time, last = rows[-1]
    if not -300 <= now - last_time <= RATE_FRESH_MAX_HOURS * 3600:
        return None, None, len(rows), "stale"
    if window_hours is None:
        first_time, first = rows[0]
    else:
        earliest = last_time - window_hours * 3600
        first_time, first = rows[0]
        for candidate_time, candidate in rows:
            if candidate_time >= earliest:
                first_time, first = candidate_time, candidate
                break
    hours = (last_time - first_time) / 3600
    if hours < RATE_MIN_SPAN_HOURS:
        return None, None, len(rows), "short"
    if first.get("owner") != last.get("owner"):
        return None, None, len(rows), "owner"
    first_hp, last_hp = number(first.get("health")), number(last.get("health"))
    if first_hp is None or last_hp is None:
        return None, None, len(rows), "bad"
    if first_hp >= maxhp * (1 - RATE_CAP_TOL) and last_hp >= maxhp * (1 - RATE_CAP_TOL):
        return None, None, len(rows), "capped"
    net = -(last_hp - first_hp) / maxhp * 100 / hours
    return net, hours, len(rows), None


def _rate_duration(hours):
    minutes = max(1, int(round((hours or 0.) * 60)))
    if minutes >= 1440:
        days, rest = divmod(minutes, 1440)
        return f"{days} 天 {rest // 60} 小时"
    if minutes >= 60:
        return f"{minutes // 60} 小时 {minutes % 60} 分钟"
    return f"{minutes} 分钟"


def _rate_eta(progress, net, noun="净速率"):
    """Return (eta_hours, eta_reason, eta_text); reasons: ok/complete/nonpositive/too_long/unknown."""
    if progress is None:
        return None, "unknown", "无法推算"
    left = max(0., 100. - progress)
    if left <= 0:
        return 0., "complete", "已完成"
    if net is None:
        return None, "unknown", "无法推算"
    if net <= 0.0005:
        return None, "nonpositive", f"无法完成（{noun} ≤ 0）"
    hours = left / net
    if hours > RATE_MAX_ETA_HOURS:
        return None, "too_long", "无法完成（超出 30 天）"
    return hours, "ok", _rate_duration(hours)


def _rate_strength(resistance):
    if resistance is None:
        return None
    return "低" if resistance < RATE_STRENGTH_MID else "中" if resistance < RATE_STRENGTH_HIGH else "高"


def _rate_ceil(value):
    return math.ceil((value - 1e-9) * 100) / 100


_RATE_FALLBACK_LABELS = {
    "capped": "推演 · 满血顶格（实测看不到变化）",
    "owner": "推演 · 窗口内易主",
    "stale": "推演 · 实测帧过期",
    "short": "推演 · 实测跨度过短",
    "noframes": "推演 · 无实测帧",
    "bad": "推演 · 实测帧无效",
}


def _rate_online_total(doc):
    """Online-player total with the site's preference: player_distribution.total first."""
    dist = doc.get("player_distribution")
    total = number(dist.get("total")) if isinstance(dist, dict) else None
    if total and total > 0:
        return total, "player_distribution"
    war = doc.get("war")
    stats = war.get("statistics") if isinstance(war, dict) else None
    total = number(stats.get("playerCount")) if isinstance(stats, dict) else None
    return (total, "war_statistics") if total and total > 0 else (None, None)


def planet_rate_state(doc, planet, campaign=None, frames=None,
                      window_hours=RATE_DEFAULT_WINDOW_HOURS, now=None):
    """Unified per-planet rate: measured frames first, estimate fallback.

    ``frames`` may be injected (tests/offline); when None the site's
    data/recent/planet_<index>.json is read through planet_frames().
    ``window_hours=None`` means the full frame span; ``now`` accepts epoch
    seconds or an ISO timestamp and only controls the 3h freshness guard.

    Returned fields:
      net           adopted net rate (%/h; positive = progress; may be negative)
      source        measured_recent | measured_all | measured_campaign |
                    estimated_defense | estimated | unknown
      source_label  display label (实测 · 近 1 小时 / 推演 · ...)
      current       net + resistance (gross output, %/h)
      actual        measured net when frames were usable, else None
      res_eq        equivalent resistance on a 1M-health baseline
      eta_hours / eta_text / eta_reason
      threshold     required online share (%) for liberation; None for defense
      threshold_met / threshold_state / threshold_text / threshold_note
      player_share  current share of online players (%)
      strength_label  低/中/高 (resistance band; liberation only)
      progress, max_health, deadline, why, hours, frame_count, model_net
    """
    if isinstance(now, str):
        now = timestamp(now)
    if now is None:
        now = time.time()
    ctx = _campaign_context(doc, planet, campaign)
    defending = ctx["defending"]
    progress, maxhp, resistance = ctx["progress"], ctx["max_health"], ctx["resistance"]
    players, impact = number(planet.get("players")), number(doc.get("impactMultiplier"))
    total, online_source = _rate_online_total(doc)
    share = players / total * 100 if players is not None and total and 0 <= players <= total else None

    net = None
    source, source_label = "unknown", "未知"
    actual, measured, why, hours, frame_count = None, False, None, None, 0

    if defending:
        rate = number(ctx["camp"].get("defendersRate"))
        if rate is not None:
            net = actual = max(0., rate)
            measured = True
            source, source_label = "measured_campaign", "实测 · 防守速率"
        else:
            def_progress = number(ctx["camp"].get("defendersProgress"))
            atk = number(ctx["camp"].get("attackersProgress"))
            atk_rate = number(ctx["camp"].get("attackersRate"))
            elapsed_hours = atk / atk_rate if atk is not None and atk_rate and atk_rate > 0 else None
            if def_progress is not None and elapsed_hours and elapsed_hours > 0:
                net = def_progress / elapsed_hours
                source, source_label = "estimated_defense", "推演 · 开战以来均速"
            else:
                why = "no_defenders_rate"
    else:
        if frames is None and maxhp and maxhp > 0:
            try:
                frames = planet_frames(planet.get("index"))
            except (OSError, ValueError):
                frames = None
        if frames:
            measured_net, hours, frame_count, reason = _rate_measure(frames, maxhp, window_hours, now)
            if measured_net is not None:
                net = actual = measured_net
                measured = True
                source, source_label = "measured_recent", "实测 · 近 1 小时"
            elif reason == "short":
                measured_net, hours, frame_count, reason = _rate_measure(frames, maxhp, None, now)
                if measured_net is not None:
                    net = actual = measured_net
                    measured = True
                    source, source_label = "measured_all", "实测 · 全程均速"
            if not measured:
                why = reason or "noframes"
        else:
            why = "noframes"
        if not measured:
            if players is not None and impact is not None and resistance is not None and maxhp and maxhp > 0:
                net = players * impact * RATE_LIB_K / maxhp * 100 - resistance
                source, source_label = "estimated", _RATE_FALLBACK_LABELS.get(why, "推演")
            else:
                source, source_label = "unknown", "未知"

    current = net + resistance if net is not None and resistance is not None else None
    res_eq = resistance * maxhp / BASE_MAX_HEALTH if resistance is not None and maxhp is not None else None
    model_net = None
    if not defending and players is not None and impact is not None and resistance is not None and maxhp and maxhp > 0:
        model_net = players * impact * RATE_LIB_K / maxhp * 100 - resistance
    rate_per_share = None
    if not defending and total and impact is not None and maxhp and maxhp > 0:
        rate_per_share = total * impact * RATE_LIB_K / maxhp

    threshold = threshold_met = None
    threshold_state = "unknown"
    threshold_text = threshold_note = None
    if not defending and rate_per_share and rate_per_share > 0 and resistance is not None:
        threshold = resistance / rate_per_share
        if threshold >= 100:
            threshold_state, threshold_met = "impossible", False
        elif share is not None:
            threshold_met = share > threshold
            threshold_state = "met" if threshold_met else "short"
        if threshold_state == "impossible":
            result = "当前效率下无法达成"
        elif threshold_state == "met":
            result = ("按当前在线兵力可持续推进（实测仍在倒退）"
                      if actual is not None and actual <= 0.0005 else "已达门槛")
        elif share is not None:
            result = f"还差约 {_rate_ceil(threshold - share):.2f} 个百分点" if threshold > share else "需再提高占比"
            if actual is not None and actual > 0.0005:
                result += "（实测仍在推进）"
        else:
            result = "当前占比未知"
        required = _rate_ceil(threshold)
        threshold_text = (f"持续推进需 >{required:.2f}% 在线兵力"
                          + (f" · 当前 {share:.2f}%" if share is not None else "")
                          + f" · {result}")
        if threshold_state == "impossible":
            threshold_note = ("实测仍在推进 · 但按当前参数推演，门槛已超出全服在线兵力"
                              if actual is not None and actual > 0.0005
                              else "当前效率下无法达成（即使全服在线也不足以抵消抵抗）")
        elif threshold_met:
            threshold_note = ("按当前在线兵力可持续推进 · 实测仍在倒退（反扑或数据滞后）"
                              if actual is not None and actual <= 0.0005
                              else "按当前在线兵力可持续推进")
        elif share is not None:
            if actual is not None and actual > 0.0005:
                threshold_note = "实测仍在推进 · 但按当前在线兵力推演不足以抵消抵抗"
            elif actual is not None:
                threshold_note = "按当前在线兵力无法抵消抵抗 · 实测同样倒退"
            else:
                threshold_note = "按当前在线兵力无法抵消抵抗"

    eta_hours, eta_reason, eta_text = _rate_eta(progress, net, "防守速率" if defending else "净速率")
    return {
        "mode": "defense" if defending else "liberation",
        "defending": defending,
        "net": net,
        "source": source,
        "source_label": source_label,
        "measured": measured,
        "current": current,
        "actual": actual,
        "resistance": resistance,
        "res_eq": res_eq,
        "eta_hours": eta_hours,
        "eta_text": eta_text,
        "eta_reason": eta_reason,
        "threshold": threshold,
        "threshold_met": threshold_met,
        "threshold_state": threshold_state,
        "threshold_text": threshold_text,
        "threshold_note": threshold_note,
        "player_share": share,
        "online_total": total,
        "online_source": online_source,
        "rate_per_share": rate_per_share,
        "model_net": model_net,
        "strength_label": None if defending else _rate_strength(resistance),
        "progress": progress,
        "max_health": maxhp,
        "deadline": ctx["deadline"],
        "why": why,
        "hours": hours,
        "frame_count": frame_count,
    }
