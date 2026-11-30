"""War reports and major orders."""
import hashlib
import json
import os

from astrbot_plugin_hd2_common import data as shared
from astrbot_plugin_hd2_common import orders
from astrbot_plugin_hd2_common.view_model import mo_tasks
from astrbot_plugin_hd2_common.ui import tokens as _ui
from astrbot_plugin_hd2_common.ui.layout import Canvas
from astrbot_plugin_hd2_common.ui.tokens import (
    DIM,
    GOLD,
    GOLD2,
    GREEN,
    LINE,
    LINE2,
    MUTE,
    PAD,
    TEXT,
    F,
    W,
)
from astrbot_plugin_hd2_common.ui.typography import measure, wrap_runs
from astrbot_plugin_hd2_war_report.card_data import (
    CACHE_DIR,
    DATA_URL,
    OUT_NAME,
    _render_cached,
    _site_get,
    fmt,
)
from astrbot_plugin_hd2_war_report.card_media import (
    _banner_file,
)
from PIL import Image, ImageDraw


def _rich_font(font, tone):
    """Same-size bold face for highlighted runs (``F`` adds 2pt below 25)."""
    if tone not in ("yellow", "blue"):
        return font
    size = font.size
    return F(size - 2 if size <= 24 else size, True)


def _wrap_rich_runs(runs, max_width, font, dr):
    return wrap_runs(dr, runs or (), font, max_width, font_for=lambda tone: _rich_font(font, tone))


def _draw_rich_line(dr, x, y, line, font, color=DIM):
    for text, tone in line:
        run_font = _rich_font(font, tone)
        dr.text((x, y), text, font=run_font, fill=RICH_COLORS.get(tone, color))
        x += dr.textlength(text, font=run_font)
    return x


def _draw_rich_lines(dr, x, y, lines, font, line_height, color=DIM):
    for line in lines:
        _draw_rich_line(dr, x, y, line, font, color)
        y += line_height
    return y


def _rich_paragraph(c, runs, size=19):
    font = F(size)
    c.paragraph(runs, font, DIM, font_for=lambda tone: _rich_font(font, tone),
                color_for=lambda tone: RICH_COLORS.get(tone, DIM))


def _draw_special_orders(c, document):
    models = orders.special_orders(document)
    c.section("独立指令通道", "STRATEGIC ORDERS")
    for kind, color in (("directive", GOLD), ("opportunity", BLUE), ("minor", GREEN)):
        model = models.get(kind) or {}
        meta = orders.CHANNEL_META[kind]
        label_w = 176
        left = Canvas(label_w, pad=0, tall=140)
        left.paragraph(meta["cn"], F(21, True), color)
        left.paragraph(model.get("status_cn") or "无记录", F(16), DIM)
        right = Canvas(c.width - c.pad * 2 - label_w - _ui.GUTTER, pad=0, tall=180)
        if model.get("empty") or not model:
            right.paragraph("当前无" + meta["cn"], F(18), DIM)
            right.paragraph("发布满 7 天后自动退场。", F(15), MUTE)
        else:
            if model.get("title") and model["title"] != meta["cn"]:
                right.paragraph(model["title"], F(20, True), TEXT)
                right.gap(4)
            if model.get("deadline_text"):
                right.paragraph(model["deadline_text"], F(16), color)
            _rich_paragraph(right, model.get("rich_text") or [], 18)
            for task in model.get("tasks") or []:
                target = task.get("planet_name") or task.get("type_cn") or "目标"
                right.gap(4)
                right.paragraph(" · ".join(filter(None, (task.get("type_cn"), target, task.get("state_cn")))), F(17), TEXT)
                if task.get("planet_index") is not None:
                    right.paragraph(f"planet.html?idx={task['planet_index']}", F(15), BLUE)
            if model.get("fallback"):
                right.gap(4)
                right.paragraph("来源：重要指令附加目标 · 非官方独立 MINOR ORDER", F(15), DIM)
        c._ensure(12)
        c.dr.line((c.pad, c.y, c.width - c.pad, c.y), fill=LINE)
        c.gap(10)
        c.columns(left, right)


def _draw_report_hero(dr, img, data, distribution, dist_hist):
    """战报 v2：KPI 横条 + 重要指令行级排布 + 战区分布横条 + 要闻，去框套框。"""
    c = Canvas(width=W, pad=PAD)
    c.header("银河战争速报", "GALACTIC WAR REPORT")
    a = data.get("assignments") or {}
    tasks = mo_tasks(data)
    content = shared.major_order_content(data)
    campaigns = data.get("campaigns") or []
    online = distribution["total"]
    kpis = [("在线指挥官", fmt(online) if online is not None else "未知", "全服同时在线"),
            ("进行中战役", str(len(campaigns)) if campaigns else "—", "活动战役")]
    if tasks:
        done = sum(1 for t in tasks if shared.percent(t.get("progress"), t.get("goal")) == 100)
        kpis += [("指令任务", f"{len(tasks)} 项", "当期主要指令"),
                 ("已完成任务", f"{done} 项", "按目标判定")]
    else:
        kpis += [("指令", "当前无", "当期无主要指令"), ("状态", "待命中", "等待指挥部下发")]
    c.kpi(kpis, cols=4, h=88, accents=[_ui.CYAN, GOLD, GOLD, GREEN])
    if tasks:
        c.section("重要指令", "MAJOR ORDER", hint=orders._deadline_text(data, a))
        rich = content.get("rich_text") or shared.rich_text_runs(content.get("text") or "")
        if rich:
            _rich_paragraph(c, rich)
            c.gap(12)
        for i, t in enumerate(tasks):
            name = t.get("name") or t.get("action") or ""
            label = f"任务 {i + 1} · {name}" if name else f"任务 {i + 1}"
            pct = shared.percent(t.get("progress"), t.get("goal"))
            done = pct == 100
            value = "已完成" if done else ("未知" if pct is None else f"{pct:.1f}%")
            sub = (f"{shared.fmt_big_num(t.get('progress'))} / "
                   f"{shared.fmt_big_num(t.get('goal'))}")
            req = t.get("requirement") or {}
            if req.get("type") == "equipment" and (req.get("name") or req.get("en")):
                sub = "限定：" + str(req.get("name") or req.get("en")) + " · " + sub
            c.progress(label, (pct or 0) / 100, value, color=GREEN if done else GOLD, sub=sub)
            c.gap(6)
    _draw_special_orders(c, data)
    news = [n for n in orders.filtered_news(data) if n.get("translated") or n.get("original") or n.get("message")][:3]
    width = c.width - 2 * c.pad
    left_w = (width - _ui.GUTTER) // 2 if news and dist_hist else width
    distribution_col = Canvas(left_w, pad=0, tall=300)
    if dist_hist:
        latest = dist_hist[-1]
        total = latest.get("totalPlayers") or 0
        factions = latest.get("factions") or {}
        distribution_col.section("战区玩家分布")
        for label, key, color in (("超级地球", "Humans", BLUE), ("终结族", "Terminids", GOLD),
                                  ("机器人", "Automatons", _ui.ORANGE), ("光能者", "Illuminate", _ui.VIOLET)):
            count = factions.get(key)
            percent = shared.percent(count, total)
            value = f"{fmt(count)}（{percent:.1f}%）" if percent is not None else "未知"
            distribution_col.progress(label, (percent or 0) / 100, value, color=color, h=7)
        stamp = str(latest.get("timestamp") or "")[:16].replace("T", " ")
        distribution_col.paragraph(f"总计 {fmt(total)} 人" + (f" · 采样 {stamp}" if stamp else ""), F(15), DIM)
    news_col = Canvas(width - left_w - _ui.GUTTER if news and dist_hist else width, pad=0, tall=300)
    if news:
        news_col.section("最新要闻", "DISPATCHES")
        for item in news:
            runs = shared.rich_text_runs(item.get("translated") or item.get("original") or item["message"])
            top = news_col.y
            news_col.pad = 16
            _rich_paragraph(news_col, runs, 18)
            news_col.pad = 0
            news_col.dr.line((3, top + 10, 3, news_col.y - 6), fill=LINE2, width=2)
            news_col.dr.ellipse((0, top + 8, 7, top + 15), fill=BLUE)
            news_col.gap(12)
    if news and dist_hist:
        c.columns(distribution_col, news_col)
    elif news or dist_hist:
        picture, height = (news_col if news else distribution_col).done()
        c._ensure(height)
        c.img.paste(picture, (c.pad, c.y))
        c.gap(height + 12)
    c.paragraph("数据来源：主站战况快照 · 源时间见页脚　发送 /帮助 /dss /战役 /星球 查看更多",
                font=F(12), color=MUTE)
    picture, height = c.done()
    img.paste(picture)
    return height


REPORT_REV = "report-v5:"


REPORT_CAPTION = "数据快照来自主站战况接口；与 Arrowhead Game Studios 无隶属关系。"


def render_report_card(out_dir=None):
    out_dir = out_dir or CACHE_DIR
    data = _site_get(DATA_URL)
    distribution = shared.player_distribution(data)
    dist_hist = [{"totalPlayers":distribution["total"], "timestamp":distribution["updatedAt"],
                  "factions":dict(zip(("Humans","Terminids","Automatons","Illuminate"),
                                      (distribution[k] for k in ("humans","terminids","automatons","illuminate"))))}] if distribution["total"] is not None else []
    def draw(dr, img):
        return _draw_report_hero(dr, img, data, distribution, dist_hist)

    return _render_cached(os.path.join(out_dir, OUT_NAME), "", REPORT_REV + str(data.get("fetchedAt")), draw, caption=REPORT_CAPTION, document=data)


def _draw_major_order_hero(dr, img, document, order, assignment, tasks):
    """重要指令 v3：头图 Hero（标题叠在图上）+ 流式正文 + 任务进度条，不再框套框。"""
    from PIL import ImageOps
    c = Canvas(width=W, pad=PAD)
    c.header("重要指令", "MAJOR ORDER")
    bw = c.width - c.pad * 2
    title = order.get("title") or "当期主要指令"
    if title == "重要指令":
        title = "当期主要指令"
    headline = measure(c.dr, title, F(32, True), bw - 48)
    bh = max(180, headline.height + 100)
    c._ensure(bh)
    banner_file = next((path for source in order.get("banner_sources") or ()
                        if (path := _banner_file(source))), None)
    if banner_file:
        try:
            c.img.paste(ImageOps.fit(Image.open(banner_file).convert("RGB"), (bw, bh)), (c.pad, c.y))
        except Exception:
            banner_file = None
    if not banner_file:
        for row in range(bh):
            shade = 20 + int(20 * row / max(1, bh - 1))
            c.dr.line([(c.pad, c.y + row), (c.pad + bw, c.y + row)], fill=(shade, shade + 2, shade + 5))
    overlay = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay, "RGBA")
    for i in range(96):
        od.rectangle([0, bh - 96 + i, bw, bh - 95 + i], fill=(0, 0, 0, 6 + int(i * 2.2)))
    od.rectangle([0, 0, 8, bh], fill=(*GOLD, 235))
    c.img.paste(overlay, (c.pad, c.y), overlay)
    deadline = str(assignment.get("deadline") or "")[:16].replace("T", " ")
    meta = " · ".join(part for part in (str(order.get("revision") or ""),
                                           ("截止 " + deadline[11:]) if len(deadline) > 10 else "") if part)
    title_y = c.y + bh - headline.height - 42
    c.dr.text((c.pad + 24, title_y - 26), "INCOMING MESSAGE FROM SUPER EARTH", font=F(13, True), fill=GOLD2)
    headline.draw(c.dr, c.pad + 24, title_y, TEXT)
    if meta:
        c.dr.text((c.pad + 24, c.y + bh - 30), meta, font=F(15), fill=DIM)
    c.gap(bh + 16)
    status = ("进行中" if orders._assignment_active(document, assignment) else "已结束") if assignment else "未知"
    complete = sum(shared.percent(task.get("progress"), task.get("goal")) == 100 for task in tasks)
    c.kpi([("指令状态", status, ""), ("任务目标", f"{len(tasks)} 项", ""),
           ("已达成", f"{complete} 项", ""), ("截止日期", deadline[:10] or "未知", "")],
          cols=4, h=80, accents=[GOLD, _ui.CYAN, GREEN, _ui.LINE2])
    runs = order.get("rich_text") or shared.rich_text_runs(order.get("text") or "")
    if runs:
        _rich_paragraph(c, runs, 21)
        c.gap(20)
    if tasks:
        c.section("任务进度", "TASKS")
        for index, task in enumerate(tasks):
            name = task.get("name") or task.get("action") or f"任务 {index + 1}"
            pct = shared.percent(task.get("progress"), task.get("goal"))
            done = pct == 100
            value = "已完成" if done else ("未知" if pct is None else f"{pct:.1f}%")
            sub = (f"{shared.fmt_big_num(task.get('progress'))} / "
                   f"{shared.fmt_big_num(task.get('goal'))}")
            c.progress(f"任务 {index + 1} · {name}", (pct or 0) / 100, value,
                       color=GREEN if done else GOLD, sub=sub)
            c.gap(8)
    if orders.special_orders(document):
        _draw_special_orders(c, document)
    picture, height = c.done()
    img.paste(picture)
    return height


MO_CAPTION = "正文来源：当期 NEW MAJOR ORDER 官方中文公告；HTML 已净化。"


def render_major_order_card(out_dir=None):
    """/重要指令：当期 MO 独立通知卡，不借用活动战役阶段头图。"""
    out_dir = out_dir or CACHE_DIR
    try:
        os.makedirs(out_dir, exist_ok=True)
        document = _site_get(DATA_URL)
        order = shared.major_order_content(document)
        assignment = document.get("assignments") or {}
        tasks = mo_tasks(document)
        if not order.get("text") and not tasks:
            return None
        out_path = os.path.join(out_dir, "major_order_card.png")
        special_models = orders.special_orders(document)
        revision = "mo-card-v6:" + hashlib.sha256(json.dumps({
            "revision": order.get("revision"),
            "text": order.get("text"),
            "tasks": tasks,
            "deadline": assignment.get("deadline"),
            "special_orders": special_models,
        }, ensure_ascii=False, sort_keys=True).encode()).hexdigest()

        def draw(dr, img):
            return _draw_major_order_hero(dr, img, document, order, assignment, tasks)

        return _render_cached(out_path, "", revision, draw, caption=MO_CAPTION, document=document)
    except Exception:
        if os.environ.get("HD2_CARD_DEBUG"):
            import traceback
            traceback.print_exc()
        return None


BLUE = (91, 163, 208)


RICH_YELLOW = GOLD


RICH_COLORS = {"yellow": RICH_YELLOW, "blue": BLUE}
