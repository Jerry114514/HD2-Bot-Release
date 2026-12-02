"""Planet command overview."""
import json
import os
import urllib.request

from astrbot_plugin_hd2_common import data as shared
from astrbot_plugin_hd2_common import tactical
from astrbot_plugin_hd2_common.sources import table_candidates as _table_candidates
from astrbot_plugin_hd2_common.ui.components import paste_contain, table
from astrbot_plugin_hd2_common.ui.layout import Canvas
from astrbot_plugin_hd2_common.ui.tokens import (
    BLUE,
    DIM,
    GOLD,
    GUTTER,
    LINE2,
    PANEL,
    RED,
    TEXT,
    F,
)
from astrbot_plugin_hd2_common.ui.tokens import CARD2 as PANEL2
from astrbot_plugin_hd2_war_report.card_data import (
    _REGION_STARS,
    _REGION_TYPE_ZH,
    CACHE_DIR,
    DATA_URL,
    FACTION_CN,
    FACTION_COLOR,
    FETCH_TIMEOUT,
    _get,
    _planet_display_name,
    _region_rate,
    _region_tables,
    _render_cached,
    _sector_maps,
    _site_get,
    _starmap_cn_map,
    fmt,
)
from astrbot_plugin_hd2_war_report.card_media import _crop_cover
from PIL import Image, ImageDraw


def _planet_icon_file(en_name):
    """主站星球徽标 assets/planet-icons/<EN>.png → 缓存路径；失败 None。"""
    if not en_name:
        return None
    import re as _re
    fn = _re.sub(r"[^A-Z0-9_]", "", str(en_name).upper().replace(" ", "_")) + ".png"
    cache_file = os.path.join(CACHE_DIR, "planet_icons", fn)
    if os.path.exists(cache_file) and os.path.getsize(cache_file) > 200:
        return cache_file
    try:
        os.makedirs(os.path.dirname(cache_file), exist_ok=True)
        url = "https://jerry114514.github.io/HD2-Galatic_war-Map/assets/planet-icons/" + fn
        req = urllib.request.Request(url, headers={"User-Agent": "HD2Bot/1.0"})
        with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT) as r:
            data = r.read()
        if len(data) < 200:
            return None
        open(cache_file, "wb").write(data)
        return cache_file
    except Exception:
        return None


def _biome_index():
    """主站 assets/biomes/index.json（生态名 → 图片文件名，如 Acidic Badlands → Sandy_acid_Landscape.png）；磁盘缓存优先。"""
    cache_file = os.path.join(CACHE_DIR, "biomes", "index.json")
    try:
        if os.path.exists(cache_file) and os.path.getsize(cache_file) > 100:
            v = json.load(open(cache_file, encoding="utf-8"))
            if isinstance(v, dict) and v:
                return v
    except Exception:
        pass
    try:
        v = _get("https://jerry114514.github.io/HD2-Galatic_war-Map/assets/biomes/index.json")
        if isinstance(v, dict) and v:
            os.makedirs(os.path.dirname(cache_file), exist_ok=True)
            json.dump(v, open(cache_file, "w", encoding="utf-8"), ensure_ascii=False)
            return v
    except Exception:
        pass
    return None


def _biome_landscape(biome_name):
    """主站环境图（index.json 映射为主，朴素命名兜底）→ 缓存路径；失败 None。"""
    if not biome_name:
        return None
    key = biome_name.strip()
    fn = None
    idx = _biome_index()
    if idx:
        v = idx.get(key)
        if v:
            fn = v if isinstance(v, str) else (v.get("file") or v.get("img") or v.get("image"))
    if not fn:
        fn = key.replace(" ", "_") + "_Landscape.png"
    cache_file = os.path.join(CACHE_DIR, "biomes", fn)
    if os.path.exists(cache_file) and os.path.getsize(cache_file) > 500:
        return cache_file
    try:
        os.makedirs(os.path.dirname(cache_file), exist_ok=True)
        url = "https://jerry114514.github.io/HD2-Galatic_war-Map/assets/biomes/" + fn
        req = urllib.request.Request(url, headers={"User-Agent": "HD2Bot/1.0"})
        with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT) as r:
            data = r.read()
        if len(data) < 500:
            return None
        open(cache_file, "wb").write(data)
        return cache_file
    except Exception:
        return None


def _planet_biome_name(pl):
    """biome 名：tables/planet_biomes.json 按英文名查，回退星球自带字段。"""
    if not pl:
        return None
    try:
        v = _site_get("https://jerry114514.github.io/HD2-Galatic_war-Map/tables/planet_biomes.json")
        if isinstance(v, dict):
            return v.get((pl.get("name") or "").upper()) or pl.get("biome")
    except Exception:
        pass
    return pl.get("biome")


def _planet_intel():
    """词条链：hd2_variables（cn+分组）→ effect_id_cn 兜底 → {id: (cn, 组名)}"""
    cn, grp = {}, {}

    def merge_variables(value, overwrite=False):
        if not isinstance(value, dict):
            return
        for cat in value.get("categories") or []:
            nm = cat.get("name") or cat.get("key") or ""
            for entry in cat.get("entries") or []:
                label = entry.get("cn") or entry.get("name") or ""
                for eid in entry.get("effect_ids") or []:
                    if eid is None:
                        continue
                    if overwrite or eid not in cn:
                        if label:
                            cn[eid] = label
                        grp[eid] = nm

    try:
        merge_variables(_site_get("https://jerry114514.github.io/HD2-Galatic_war-Map/tables/hd2_variables.json"))
    except Exception:
        pass
    try:
        path = next((p for p in _table_candidates("hd2_variables.json") if os.path.isfile(p)), "")
        if path:
            with open(path, encoding="utf-8") as stream:
                merge_variables(json.load(stream), overwrite=True)
    except (OSError, ValueError, TypeError):
        pass
    try:
        with open(os.path.join(CACHE_DIR, "effect_id_cn.json"), encoding="utf-8") as stream:
            fb = json.load(stream)
    except Exception:
        try:
            fb = _get("https://jerry114514.github.io/HD2-Galatic_war-Map/tables/effect_id_cn.json")
            try:
                with open(os.path.join(CACHE_DIR, "effect_id_cn.json"), "w", encoding="utf-8") as stream:
                    json.dump(fb, stream, ensure_ascii=False)
            except Exception:
                pass
        except Exception:
            fb = {}
    if isinstance(fb, dict):
        for k, val in fb.items():
            try:
                i = int(k)
            except Exception:
                continue
            if i not in cn and val:
                cn[i] = val
    try:
        path = next((p for p in _table_candidates("effect_id_cn.json") if os.path.isfile(p)), "")
        if path:
            with open(path, encoding="utf-8") as stream:
                local = json.load(stream)
            for key, label in local.items():
                try:
                    eid = int(key)
                except (TypeError, ValueError):
                    continue
                if eid not in cn and label:
                    cn[eid] = label
    except (OSError, ValueError, TypeError):
        pass
    return cn, grp


def _dedupe_effect_items(eids, cn_map, grp):
    """Collapse multiple effect IDs that share the same localized label."""
    seen, items = set(), []
    for eid in eids or ():
        if eid is None:
            continue
        label = cn_map.get(eid) or ("#" + str(eid))
        if label in seen:
            continue
        seen.add(label)
        items.append((label, grp.get(eid) or ""))
    return items


def _effect_descriptions():
    """效果 ID → {desc, group}：本地 tables/hd2_variables.json（离线可用，不联网）。"""
    table, path = {}, next((p for p in _table_candidates("hd2_variables.json") if os.path.isfile(p)), "")
    if not path:
        return table
    try:
        with open(path, encoding="utf-8") as stream:
            value = json.load(stream)
    except (OSError, ValueError, TypeError):
        return table
    if not isinstance(value, dict):
        return table
    for cat in value.get("categories") or []:
        group = cat.get("name") or cat.get("key") or ""
        for entry in cat.get("entries") or []:
            desc = str(entry.get("desc") or "").strip()
            if not desc:
                continue
            for eid in entry.get("effect_ids") or []:
                if isinstance(eid, int) and eid not in table:
                    table[eid] = {"desc": desc, "group": group}
    return table


def _effect_items(eids, cn_map=None, grp=None, desc_map=None):
    """activeEffects → [{label, group, desc}]；同一中文名只保留一条，缺描述时用同名项补齐。"""
    cn_map, grp = cn_map or {}, grp or {}
    if desc_map is None:
        desc_map = _effect_descriptions()
    items, index = [], {}
    for eid in eids or ():
        if eid is None:
            continue
        info = desc_map.get(eid) or {}
        label = cn_map.get(eid) or ("#" + str(eid))
        desc = info.get("desc") or ""
        if label in index:
            row = items[index[label]]
            if not row["desc"] and desc:
                row["desc"] = desc
            continue
        index[label] = len(items)
        items.append({"label": label,
                      "group": grp.get(eid) or info.get("group") or "",
                      "desc": desc})
    return items


PLANET_CARD_LAYOUT_VERSION = 4


def _eta_text(hours, progress=None):
    """预计完成文案：与主站 duration() 同粒度（天/小时/分钟，超过 30 天报不可完成）。"""
    if hours is None:
        return "无法完成", "nonpositive"
    left = max(0., 100. - (progress if progress is not None else 0.))
    if left <= 0:
        return "已完成", "complete"
    if hours > 720:
        return "超过 30 天", "too_long"
    minutes = max(1, int(round(hours * 60)))
    if minutes >= 1440:
        return f"{minutes // 1440} 天 {minutes % 1440 // 60} 时", "ok"
    if minutes >= 60:
        return f"{minutes // 60} 时 {minutes % 60} 分", "ok"
    return f"{minutes} 分钟", "ok"


def planet_rate_view(data, planet, state=None):
    """速率口径（任务 C）：优先共享层 planet_rate_state（实测优先），缺失时推演兜底。"""
    state = state or shared.campaign_state(data, planet)
    fn = getattr(shared, "planet_rate_state", None)
    if callable(fn):
        try:
            view = fn(data, planet)
            if isinstance(view, dict):
                return view
        except (OSError, ValueError, TypeError):
            pass
    maxhp = state.get("max_health") or 0
    net = state.get("rate")
    resistance = state.get("resistance")
    players = planet.get("players") or 0
    impact = data.get("impactMultiplier") or 0
    online = ((data.get("war") or {}).get("statistics") or {}).get("playerCount") or 0
    share = players / online * 100 if online else None
    measured = bool(state.get("measured"))
    eta_hours = ((100 - (state.get("progress") or 0)) / net) if net and net > .0005 else None
    eta_text, eta_reason = _eta_text(eta_hours, state.get("progress"))
    return {
        "net": net,
        "source": "measured_campaign" if measured else "estimated",
        "source_label": "实测 · 防守速率" if measured else "推演",
        "measured": measured,
        "current": (net + resistance) if net is not None and resistance is not None else None,
        "actual": net if measured else None,
        "res_eq": resistance * maxhp / 1_000_000 if resistance is not None and maxhp else None,
        "eta_hours": eta_hours, "eta_text": eta_text, "eta_reason": eta_reason,
        "threshold": None, "threshold_met": None, "threshold_state": "unknown",
        "threshold_text": None, "threshold_note": None,
        "player_share": share,
        "strength_label": (None if state.get("defending") else
                           ("低" if (resistance or 0) < 2 else
                            "中" if (resistance or 0) < 4 else "高")),
        "progress": state.get("progress"), "max_health": maxhp, "hours": None,
        "online_total": online, "why": None,
    }


def _region_rows(planet, impact):
    """下属区域行：A 区摘要与 E 区表格共用这一份口径（不在绘图里另算一套）。"""
    rt_map, rzh_map = _region_tables()
    rst = rt_map.get(str(planet.get("index"))) or {}
    regions = rst.get("regions") or []
    if not regions:
        return []
    rzh = rzh_map.get(str(planet.get("index"))) or {}
    live_regions = planet.get("regions") or []

    def _live(ridx):
        for row in live_regions:
            if row.get("regionIndex") == ridx:
                return row
        if ridx < len(live_regions) and live_regions[ridx].get("regionIndex") is None:
            return live_regions[ridx]
        return None

    ours_pl = str(planet.get("currentOwner") or "").lower() == "humans"
    rows = []
    for k, rg in enumerate(regions):
        lv = _live(k) or {}
        flags = lv.get("flags") or 0
        factory = str(rg.get("region_type") or "").lower() == "megafactory" or bool(flags & 1)
        size = rg.get("size") or ""
        if factory:
            type_cn, stars = "超大型工厂", 4
        else:
            type_cn = _REGION_TYPE_ZH.get(size, size or "区域")
            stars = _REGION_STARS.get(size, 0)
        progress = None
        if lv.get("maxHealth"):
            progress = max(0.0, min(100.0, (1 - (lv.get("health") or 0) / lv["maxHealth"]) * 100))
        if progress is None and ours_pl:
            progress = 100.0                    # 己方星球官方不下发 regions → 按已解放（主站口径）
        if lv.get("owner"):
            owner_cn = FACTION_CN.get(lv["owner"], lv["owner"])
        elif ours_pl:
            owner_cn = "超级地球"                # 静态表 owner 是抓取当时的阵营，己方一律记超级地球
        else:
            owner_cn = FACTION_CN.get(rg.get("owner") or "", rg.get("owner") or "—")
        rate_txt = "—"
        rate = _region_rate(planet, lv, impact)
        if rate:
            net, _res, _measured = rate
            if progress is not None and net is not None:
                left = max(0.0, 100.0 - progress)
                if net > 0.0005:
                    h = left / net
                    eta = ("%d 小时" % round(h)) if h <= 24 else (
                        "%d 天 %d 时" % (int(h // 24), int(h % 24)) if h <= 720 else "超过 30 天")
                else:
                    eta = "不会解放"
                rate_txt = ("+" if net >= 0 else "−") + "%.2f%%/h · %s" % (abs(net), eta)
        en_name = rg.get("name") or ""
        rows.append({
            "name_cn": rzh.get(en_name) or en_name or "区域",
            "en_name": en_name,
            "owner_cn": owner_cn,
            "type_cn": type_cn,
            "stars": stars,
            "factory": factory,
            "players": lv.get("players"),
            "progress": progress,
            "rate_txt": rate_txt,
        })
    return rows


def _stats_block(dr, data, planet, state, width):
    """星球统计（D 区）：返回 (rows, present, height)。行 = (标签, 数值, 副标签)。"""
    stats = None
    for row in ((data.get("war_stats") or {}).get("planets_stats")) or []:
        if isinstance(row, dict) and row.get("planetIndex") == planet.get("index"):
            stats = row
            break
    if not stats:
        return [], False, 114
    won, lost = stats.get("missionsWon") or 0, stats.get("missionsLost") or 0
    total = won + lost
    rate = (won / total * 100) if total else 0
    shots, hits = stats.get("bulletsFired") or 0, stats.get("bulletsHit") or 0
    kills = [("终结族", stats.get("bugKills") or 0), ("机器人", stats.get("automatonKills") or 0),
             ("光能者", stats.get("illuminateKills") or 0)]
    owner_key = str(planet.get("currentOwner") or "").lower()
    key_map = {"terminids": "终结族", "automaton": "机器人", "illuminate": "光能者"}
    main_kill = next((k for k in kills if key_map.get(owner_key) == k[0]), None) \
        or max(kills, key=lambda k: k[1])
    others = [k for k in kills if k is not main_kill and k[1] > 0]
    rows = [
        ("任务完成", fmt(won), f"成功率 {rate:.1f}%" if total else "—"),
        ("任务失败", fmt(lost), f"占 {100 - rate:.1f}%" if total else "—"),
        ("开火", fmt(shots), "累计发数"),
        ("命中", fmt(hits), (f"命中/开火 {hits / shots * 100:.1f}%" if shots else "—")),
        (main_kill[0] + "击杀", fmt(main_kill[1]),
         "当前控制方" if owner_key else "历史主要交战阵营"),
        ("阵亡绝地潜兵", fmt(stats.get("deaths") or 0),
         "其他历史 " + " · ".join(k[0] + " " + fmt(k[1]) for k in others) if others else ""),
    ]
    row_h = 46 if (width - 36) // 2 < 320 else 40   # 单列太窄时副标签另起一行，行高加一档
    return rows, True, 50 + row_h * 3 + 10


def _number(value, suffix="", digits=2, *, signed=False):
    if value is None:
        return "未知"
    return format(value, f"{'+' if signed else ''}.{digits}f") + suffix


def draw_planet_card(planet, width, data=None, state=None, rate=None, min_height=0, title_cn=None):
    """Draw the planet identity and the active campaign's progress at the requested width."""
    width = max(260, int(width))
    data = _site_get(DATA_URL) if data is None else data
    state = state or shared.campaign_state(data, planet)
    rate = planet_rate_view(data, planet, state) if rate is None else rate
    owner = FACTION_CN.get(planet.get("currentOwner"), planet.get("currentOwner") or "未知阵营")
    accent = FACTION_COLOR.get(owner, BLUE)
    wide = width >= 620
    inner = width - 36
    left_width = (inner - 28) // 2 if wide else inner
    art_w, art_h = left_width, 116
    identity = Canvas(width=left_width, pad=0, tall=300, bg=PANEL)
    metrics = Canvas(width=inner - left_width - 28 if wide else inner, pad=0, tall=300, bg=PANEL)
    cn = title_cn or _planet_display_name(planet.get("name"), "", _starmap_cn_map(), planet.get("name"))
    sectors = _sector_maps()
    sector = ((sectors.get("pl_sec") or {}).get((planet.get("name") or "").upper())
              or (sectors.get("sec_cn") or {}).get((planet.get("sector") or "").upper())
              or planet.get("sector") or "未知星区")
    biome = _planet_biome_name(planet)
    identity.paragraph(str(cn or "未知星球"), F(30, True), TEXT)
    identity.paragraph(" · ".join(dict.fromkeys(filter(None, (planet.get("name"), sector, biome)))), F(15), DIM)
    identity.gap(8)
    identity.chips([(owner, accent, PANEL2), (state["status"], TEXT, PANEL2)])
    label = "防御进度" if state.get("defending") else "解放进度"
    progress = state.get("progress")
    metrics.paragraph(_number(progress, "%"), F(42, True), GOLD)
    net = rate.get("net")
    metrics.progress(label, (progress or 0) / 100, _number(net, "%/h", signed=True),
                     color=RED if net is not None and net < 0 else accent,
                     sub=" · ".join(filter(None, (rate.get("source_label"),
                                                "预计完成 " + (rate.get("eta_text") or "未知")))))
    identity_y = 16 + art_h + 10
    metrics_y = 0 if wide else identity_y + identity.y + 10
    h = max(identity_y + identity.y + 12, metrics_y + metrics.y + 20, min_height)
    if wide:
        metrics_y = (h - metrics.y) // 2
    image = Image.new("RGB", (width, h), PANEL)
    dr = ImageDraw.Draw(image)
    dr.rectangle((0, 0, 4, h), fill=accent)
    art_y = 14
    art_box = (16, art_y, 16 + art_w, art_y + art_h)
    dr.rounded_rectangle(art_box, radius=8, fill=PANEL2)
    landscape = _biome_landscape(biome) if biome else None
    art = _crop_cover(landscape, (art_w, art_h))
    if art is not None:
        image.paste(art, art_box[:2])
    else:
        icon = _planet_icon_file(planet.get("name"))
        if icon:
            with Image.open(icon) as source:
                paste_contain(image, source, (16, art_y, art_w, art_h))
        else:
            cx, cy = 16 + art_w // 2, art_y + art_h // 2
            radius = min(art_w, art_h) // 3
            dr.ellipse((cx-radius, cy-radius, cx+radius, cy+radius), outline=accent, width=2)
            dr.ellipse((cx-radius//2, cy-radius, cx+radius//2, cy+radius), outline=LINE2)
            dr.ellipse((cx-radius, cy-radius//3, cx+radius, cy+radius//3), outline=LINE2)
    image.paste(identity.done()[0], (18, identity_y))
    image.paste(metrics.done()[0], (18 + left_width + 28 if wide else 18, metrics_y))
    return image


def _tactical_column(column, objectives):
    column.section("战术目标", "OBJECTIVES")
    for obj in objectives:
        column.paragraph(obj.get("title") or "目标", F(20, True), TEXT)
        column.gap(3)
        column.paragraph(obj.get("text") or "", F(18), DIM)
        links = obj.get("target_links") or []
        if links:
            column.gap(6)
            column.paragraph("目标星球：" + "、".join(link.get("name") or f"#{link.get('index')}"
                                                 for link in links), F(16, True), TEXT)
            for link in links:
                # Show a short, identifiable target locator rather than the host name.
                column.paragraph(str(link.get("url") or "").split("/")[-1], F(15), BLUE)
        column.gap(12)
    if not objectives:
        column.paragraph("当前无战术目标", F(20, True), TEXT)
        column.paragraph("该星球暂未形成可执行的包围、对弈或星域解放条件。", F(17), DIM)


def _draw_planet(c, data, planet, name, rate):
    state = shared.campaign_state(data, planet)
    c.header("星球指挥台", "PLANET COMMAND")
    width = c.width - c.pad * 2
    hero = draw_planet_card(planet, width, data=data, state=state, rate=rate, title_cn=name)
    c._ensure(hero.height)
    c.img.paste(hero, (c.pad, c.y))
    c.gap(hero.height + 20)
    threshold = rate.get("threshold_text")
    if threshold:
        c.banner(threshold, "推进门槛", "green" if rate.get("threshold_met") else "amber")
    note = rate.get("threshold_note")
    if note and note != threshold:
        c.paragraph(str(note), F(16), DIM)
        c.gap(12)
    half = (width - GUTTER) // 2
    left = Canvas(width=half, pad=0, tall=280)
    _tactical_column(left, tactical.compute_for(data, planet.get("index")))
    right = Canvas(width=width - half - GUTTER, pad=0, tall=280)
    right.section("核心战况")
    players = planet.get("players")
    share = rate.get("player_share")
    max_hp = state.get("max_health")
    hp_mult = max_hp / 1_000_000 if max_hp is not None else None
    resistance = state.get("resistance")
    right.kpi([("在线潜兵", fmt(players), "占全服 " + _number(share, "%")),
               ("星球血量", fmt(state.get("health")), "上限 " + fmt(max_hp)),
               ("当前推进速率", _number(rate.get("current"), "%/h", signed=True), "含敌方抵抗"),
               ("敌方抵抗", _number(resistance, "%/h"), rate.get("strength_label") or "强度未知")],
              cols=2, h=90, accents=[BLUE, BLUE, GOLD, RED])
    c.columns(left, right)
    c.section("战况明细")
    eq = rate.get("net")
    details = [("实际推进速率", _number(rate.get("actual"), "%/h", signed=True), rate.get("source_label") or "未知"),
               ("等效推进（基准球）", _number(eq * hp_mult if eq is not None and hp_mult is not None else None, "%/h", signed=True), "100 万血基准"),
               ("等效抵抗度", _number(rate.get("res_eq"), "%/h"), "血量倍数 " + _number(hp_mult, "×")),
               ("每小时回血", _number(resistance * max_hp / 100 if resistance is not None and max_hp is not None else None, " HP/h", 0), "按当前抵抗速率")]
    stats, present, _ = _stats_block(c.dr, data, planet, state, width)
    table(c, ("项目", "数值", "说明"), details, (32, 30, 38), row_h=40, aligns=("left", "right", "left"))
    c.section("星球统计", "WAR TOTALS")
    if present:
        table(c, ("项目", "累计数值", "说明"), stats, (32, 30, 38), row_h=40, aligns=("left", "right", "left"))
    else:
        c.paragraph("该星球暂无累计统计。", F(17), DIM)
    regions = _region_rows(planet, data.get("impactMultiplier") or 0)
    if regions:
        c.gap(14)
        c.section("下属区域", "REGIONS")
        rows = []
        for row in regions:
            region_name = row["name_cn"]
            if row["en_name"] and row["en_name"] != region_name:
                region_name += "\n" + row["en_name"]
            rows.append((region_name, row["owner_cn"] + " · " + row["type_cn"] + "★" * row["stars"],
                         fmt(row["players"]), _number(row["progress"], "%"), row["rate_txt"]))
        table(c, ("区域", "归属 · 类型", "玩家", "已解放", "推进 · 预计"), rows, (25, 23, 13, 15, 24))
    c.gap(14)
    c.section("环境与作战词条")
    cn_map, groups = _planet_intel()
    items = _effect_items(planet.get("activeEffects") or [], cn_map, groups)
    pending = []
    previous_group = None
    for item in items:
        if item["group"] != previous_group:
            if pending:
                c.chips(pending)
                pending = []
            if item["group"]:
                c.paragraph(item["group"], F(16, True), BLUE)
            previous_group = item["group"]
        if item["desc"] and pending:
            c.chips(pending)
            pending = []
        pending.append((item["label"], TEXT, PANEL2))
        if item["desc"]:
            c.chips(pending)
            pending = []
            c.paragraph(item["desc"], F(18), DIM)
            c.gap(10)
    if pending:
        c.chips(pending)
    if not items:
        c.paragraph("当前无环境词条", F(18), DIM)


def render_planet_card(slug, title_cn=None, out_dir=None, *, rate=None):
    try:
        data = _site_get(DATA_URL)
        key = shared.planet_key(slug)
        planet = next((pl for pl in data.get("planets") or [] if shared.planet_key(pl.get("name")) == key), None)
        if planet is None:
            return None
        if rate is None:
            with shared.snapshot_scope(data):
                rate = planet_rate_view(data, planet)
        rev = f"planet-tactical-v2:layout{PLANET_CARD_LAYOUT_VERSION}:{data.get('fetchedAt')}:{key}:{title_cn or ''}"
        rev += json.dumps(rate, sort_keys=True)
        out = os.path.join(out_dir or CACHE_DIR, "planet_" + key.replace(" ", "_") + ".png")

        def draw(_dr, img):
            name = _planet_display_name(slug, title_cn, _starmap_cn_map(), planet.get("name"))
            c = Canvas()
            _draw_planet(c, data, planet, name, rate)
            picture, height = c.done()
            img.paste(picture)
            return height
        return _render_cached(out, out + ".meta", rev, draw, document=data)
    except Exception:
        if os.environ.get("HD2_CARD_DEBUG"):
            import traceback
            traceback.print_exc()
        return None
