# -*- coding: utf-8 -*-
"""HUD card for direct-hit and explosive demolition results."""
import hashlib
import json
import os

from astrbot_plugin_hd2_common.ui.components import table
from astrbot_plugin_hd2_common.ui.layout import Canvas
from astrbot_plugin_hd2_common.ui.pages import render_cached
from astrbot_plugin_hd2_common.ui.tokens import CYAN, DIM, F, GREEN, MUTE, RED, TEXT
from astrbot_plugin_hd2_common.paths import plugin_cache_dir

# 成品卡缓存落插件数据目录，不写插件安装目录。
CACHE_DIR = str(plugin_cache_dir("astrbot_plugin_hd2_demolition", create=False))


def _result_text(result):
    verdict = result.get("verdict") or {}
    if verdict.get("ok"):
        distance = float(verdict.get("maxDistance") or 0)
        result_text = "可拆毁（命中即可）" if distance <= 0 else f"可拆毁，最大距离 {distance:.2f} m"
        color = GREEN
    elif verdict.get("reason") == "badr":
        result_text = "不可：目标要求爆炸拆毁"
        color = RED
    elif verdict.get("reason") == "outside-demolition-range":
        result_text = f"该距离不可拆毁，最大距离 {verdict['maxDistance']:.2f} m"
        color = RED
    else:
        result_text = "不可：拆毁值不足"
        if verdict.get("hp"):
            result_text += "（可消耗本体 HP）"
        color = RED
    if result.get("distanceDf") is not None:
        result_text += f"｜距离处 DF {result['distanceDf']}"
    return result_text, color


def _comparison_path_text(path, mode):
    if not path.get("available"):
        return "未核实", MUTE
    verdict = path.get("verdict") or {}
    if verdict.get("ok"):
        distance = float(verdict.get("maxDistance") or 0)
        if mode == "direct":
            return "可直击", GREEN
        return f"可 ≤{distance:.2f} m", GREEN
    if verdict.get("reason") == "badr":
        return "需爆炸", RED
    if verdict.get("reason") == "demolition-insufficient-has-hp":
        return "不足 · 可打 HP", RED
    need = verdict.get("need")
    df = path.get("df")
    if need is not None and df is not None:
        return f"不足 · 差 {max(0, need - df)}", RED
    return "拆毁不足", RED


def _source(c, source, mode):
    c.paragraph(source["name"], F(28, True), TEXT)
    if mode != "explosion":
        direct = "、".join(f"{hit.get('label') or '直击'} DF {hit['df']}" for hit in source.get("direct") or [])
        c.paragraph("直击路径：" + (direct or "暂无已核实数据"), F(18), DIM)
    if mode != "direct":
        blasts = "、".join(f"{blast['name']} DF {blast['df']}" for blast in source.get("blasts") or [])
        c.paragraph("爆炸路径：" + (blasts or "无"), F(18), DIM)
    c.gap(16)


def _common(c, view):
    mode = view.get("mode")
    c.header("拆毁值常见目标", "DEMOLITION COMPARISON")
    _source(c, view["source"], mode)
    modes = [m for m in ("direct", "explosion") if mode not in ("direct", "explosion") or m == mode]
    headers = ["常见目标", "门槛"] + ["直击" if m == "direct" else "爆炸" for m in modes]
    rows = []
    for row in view["comparisons"]:
        need = f"DF {row['df']}" + (" · 需爆" if row.get("badr") else "")
        rows.append([row["label"] + "\n" + row["group"], need]
                    + [_comparison_path_text(row[m], m) for m in modes])
    table(c, headers, rows, [34, 20] + [23] * len(modes), row_h=62, aligns=["left"] * len(headers))
    c.paragraph("直击无距离衰减。爆炸按内圈全额与距离曲线计算，两条路径独立判定。", F(17), DIM)


def _target(c, view):
    c.header("拆毁值评估", "DEMOLITION FORCE")
    structure = view["structure"]
    ok = any((r.get("verdict") or {}).get("ok") for r in view["results"])
    c.banner("至少一种路径达到拆毁门槛" if ok else "当前列出的路径均不能拆毁目标",
             tone="green" if ok else "red", font_size=21)
    _source(c, view["source"], view.get("mode"))
    c.section("目标建筑")
    c.paragraph(structure["name"], F(24, True), TEXT)
    need = f"需求 DF {structure.get('df')}" + (" · 要求爆炸拆毁" if structure.get("badr") else " · 允许直击拆毁")
    if structure.get("hp"):
        need += f" · HP {structure['hp'][0]} / AV {structure['hp'][1]}"
    c.paragraph(need, F(18), DIM)
    if view.get("distance") is not None:
        c.paragraph(f"距离曲线：{view['distance']:g} m", F(18, True), CYAN)
    c.gap(14)
    rows = []
    for item in view["results"]:
        force = f"DF {item['df']}"
        if item.get("distanceDf") is not None:
            force += f" → {item['distanceDf']}"
        rows.append((item["mode"], force, _result_text(item)))
    table(c, ("路径", "拆毁值", "判定"), rows, (34, 20, 46), aligns=("left", "left", "left"))
    c.paragraph("直击无距离衰减。爆炸按内圈全额、普通 1−√x、巨型 1−x²，截尾取整。", F(17), DIM)


def _distance_curve(c, view):
    c.header("拆毁值距离曲线", "DEMOLITION FORCE")
    _source(c, view["source"], view.get("mode"))
    c.section(f"距离 {view['distance']:g} m")
    rows = [(item["mode"], str(item["df"]),
             str(item["distanceDf"] if item["distanceDf"] is not None else item["df"]))
            for item in view["results"]]
    table(c, ("路径", "基础 DF", "该距离 DF"), rows, (58, 21, 21))


def render_demolition_card(view, out_dir=None):
    out = os.path.join(out_dir or CACHE_DIR, "demolition.png")
    digest = hashlib.sha256(json.dumps(view, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

    def draw(_dr, img):
        c = Canvas()
        if view.get("view_mode") == "common_comparison":
            _common(c, view)
        elif view.get("view_mode") == "distance_curve":
            _distance_curve(c, view)
        else:
            _target(c, view)
        picture, height = c.done()
        img.paste(picture)
        return height

    return render_cached(out, out + ".meta", digest, draw, static=True,
                         caption="拆毁值评估 · 直击与爆炸分别判定")
