"""War snapshot, static tables and render cache inputs."""
import json
import os
from datetime import datetime

from astrbot_plugin_hd2_common import data as shared
from astrbot_plugin_hd2_common.commands import names as _bundled_planet_names
from astrbot_plugin_hd2_common.paths import plugin_cache_dir
from astrbot_plugin_hd2_common.ui import tokens as _ui
from astrbot_plugin_hd2_common.ui.pages import render_cached

FETCH_TIMEOUT = 20


DATA_URL = "https://jerry114514.github.io/HD2-Galatic_war-Map/data.json"


DIST_URL = "https://jerry114514.github.io/HD2-Galatic_war-Map/data/history/player_distribution.json"


CACHE_DIR = str(plugin_cache_dir("astrbot_plugin_hd2_war_report", create=False))


OUT_NAME = "report_card.png"


def _get(url):
    return shared.get_json(url, ttl=300, timeout=FETCH_TIMEOUT)


_site_cache = {}


def _site_get(url, ttl=240):
    return shared.site_doc() if url == DATA_URL else shared.get_json(url, ttl=ttl)


FACTION_CN = {"Humans": "超级地球", "Terminid": "终结族", "Terminids": "终结族",
              "Automaton": "机器人", "Automatons": "机器人", "Illuminate": "光能者"}


FACTION_COLOR = dict(_ui.FACTION)


def _static_map_json(url, cache_name, build):
    """静态表抓取：成功写盘，网络失败读磁盘副本（静态表永不失效）。"""
    cache_file = os.path.join(CACHE_DIR, cache_name)
    try:
        obj = _site_get(url)
        m = build(obj)
        if m:
            try:
                with open(cache_file, "w", encoding="utf-8") as stream:
                    json.dump(m, stream, ensure_ascii=False)
            except Exception:
                pass
            return m
    except Exception:
        pass
    try:
        return json.load(open(cache_file, encoding="utf-8"))
    except Exception:
        return {}


def _effect_cn_map_source():
    """hd2_variables.json 原始对象（被动增益分类查找用）"""
    return _site_get("https://jerry114514.github.io/HD2-Galatic_war-Map/tables/hd2_variables.json")


def _effect_cn_map():
    """hd2_variables.json → {effect_id: 中文词条名}"""
    def build(v):
        m = {}
        for cat in v.get("categories") or []:
            for e in cat.get("entries") or []:
                cn = e.get("cn") or e.get("name") or ""
                for eid in e.get("effect_ids") or []:
                    if eid is not None and cn:
                        m[eid] = cn
        return m
    return _static_map_json(
        "https://jerry114514.github.io/HD2-Galatic_war-Map/tables/hd2_variables.json",
        "effect_cn.json", build)


def _starmap_cn_map():
    """starmap.json → {shared.planet_key(EN_NAME): 中文名}"""
    def build(sm):
        pls = sm.get("planets") or {}
        return {
            shared.planet_key(k): str(v.get("cn") or "").strip()
            for k, v in pls.items()
            if isinstance(v, dict) and str(v.get("cn") or "").strip()
        }
    remote = _static_map_json(
        "https://jerry114514.github.io/HD2-Galatic_war-Map/tables/starmap.json",
        "starmap_cn_v2.json", build)
    local = {
        shared.planet_key(k): str(v or "").strip()
        for k, v in _bundled_planet_names().items()
        if str(v or "").strip()
    }
    return {**local, **remote}


def _planet_display_name(slug, title_cn="", starmap_names=None, fallback=""):
    """Resolve a planet title with the same key normalization used by search."""
    return ((starmap_names or {}).get(shared.planet_key(slug)) or title_cn
            or fallback or str(slug or "未知星球"))


def _sector_maps():
    """starmap.json → {"pl_sec": 星球→游戏星区中文名, "sec_cn": hd2dev英文星区→中文名}
    主站口径（planet.html secCn）：官方 API 的 sector 字段不可靠（273 颗里 152 空、
    有值的仅 8 颗与游戏分区一致），星区一律以 starmap 的 system 优先，API sector 仅兜底。"""
    def build(sm):
        pl_sec = {}
        for k, v in (sm.get("planets") or {}).items():
            if isinstance(v, dict) and v.get("system"):
                pl_sec[str(k).upper()] = str(v["system"])
        sec_cn = {}
        for s in sm.get("systems") or []:
            if isinstance(s, dict) and s.get("name") and s.get("name_en"):
                sec_cn[str(s["name_en"]).upper()] = str(s["name"])
        return {"pl_sec": pl_sec, "sec_cn": sec_cn}
    return _static_map_json(
        "https://jerry114514.github.io/HD2-Galatic_war-Map/tables/starmap.json",
        "starmap_sector.json", build)


_REGION_BASE_HP = {"Settlement": 100000, "Town": 200000, "City": 400000, "MegaCity": 600000}


_REGION_TYPE_ZH = {"Settlement": "定居点", "Town": "城镇", "City": "城市", "MegaCity": "大城市"}


_REGION_STARS = {"Settlement": 1, "Town": 2, "City": 3, "MegaCity": 4}


_REGION_OWNER_NUM_CN = {1: "超级地球", 2: "终结族", 3: "机器人", 4: "光能者"}


def _region_tables():
    """主站区域静态表（84 星 / 211 区域）+ 官方简中名表（各自磁盘缓存，静态表永不失效）"""
    regions = _static_map_json(
        "https://jerry114514.github.io/HD2-Galatic_war-Map/tables/planet_regions.json",
        "planet_regions_static.json", lambda o: o.get("planets") or {})
    zh = _static_map_json(
        "https://jerry114514.github.io/HD2-Galatic_war-Map/tables/planet_regions_zh.json",
        "planet_regions_zh_static.json", lambda o: o.get("planets") or {})
    return regions, zh


def _iso_ts(s):
    """ISO 时间串 → datetime（失败 None；空串/缺字段容错）"""
    try:
        return datetime.fromisoformat(str(s or "").replace("Z", "+00:00"))
    except Exception:
        return None


def _region_recent_frames(pidx, ridx):
    return shared.region_frames(pidx, ridx)


def _region_rate(pl, lv, impact):
    return shared.region_rate(pl, lv, impact)


def fmt(n):
    return f"{int(n or 0):,}"


def pct(p, g):
    try:
        return max(0.0, min(100.0, (p / g * 100.0) if g else 0.0))
    except Exception:
        return 0.0


def _money_amount(reward):
    if not reward:
        return "无"
    return (
        str(reward.get("name_cn") or reward.get("name") or "奖励")
        + (f" ×{reward.get('amount')}" if reward.get("amount") else "")
    )


_ASSET_BASE = "https://jerry114514.github.io/HD2-Galatic_war-Map/assets/"


def _render_cached(out_path, meta_path, rev, draw_fn, page_info=None, column_height=2100, caption=None, document=None):
    return render_cached(out_path, meta_path, rev, draw_fn, page_info, column_height,
                         caption=caption, document=shared._snapshot.get() if document is None else document)
