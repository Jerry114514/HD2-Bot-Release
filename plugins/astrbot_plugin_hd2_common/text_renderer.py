"""Plain text for the same snapshot consumed by the Pillow card renderers."""
import html
import re

from . import data, effects, orders, tactical
from .sources import load_effect_id_cn
from .view_model import FACTIONS, TASK_NAMES, campaign_rows, mo_tasks, planet_name


def clean(value):
    return html.unescape(re.sub(r"<[^>]*>", "", str(value or ""))).strip()


def value(value, digits=1):
    return "未知" if value is None else f"{value:.{digits}f}"


def order_text(doc):
    mo, assignment = doc.get("major_order") or {}, doc.get("assignments") or {}
    content = data.major_order_content(doc)
    if not assignment and not mo:
        return "🎖️ 当前没有进行中的重要指令。\n\n" + orders.special_orders_text(doc)
    lines = ["🎖️ " + (content.get("title") or "重要指令"), content.get("text") or "暂缺正文"]
    if lines[1] and not re.search(r"[\u4e00-\u9fff]", lines[1]):
        lines.insert(1, "暂缺中文正文，以下为来源原文：")
    for row in mo_tasks(doc):
        current, goal = row.get("progress"), row.get("goal")
        lines.append(f"• {clean(row.get('name') or row.get('label') or TASK_NAMES.get(row.get('type'), '任务'))}："
                     f"{value(data.percent(current, goal))}%（{data.fmt_big_num(current)}/{data.fmt_big_num(goal)}）")
    if assignment.get("deadline"):
        lines.append("截止：" + assignment["deadline"])
        if data.timestamp(assignment["deadline"]) is not None and data.timestamp(doc.get("fetchedAt")) is not None and data.timestamp(assignment["deadline"]) <= data.timestamp(doc["fetchedAt"]):
            lines.append("该指令截止时间已过，等待新指令。")
    lines.extend(["", orders.special_orders_text(doc)])
    return "\n".join(line for line in lines if line)


def campaigns_text(doc):
    lines = ["🌌 战线总览"]
    for planet, state in campaign_rows(doc):
        lines.append(f"• {planet_name(planet)}｜{FACTIONS.get(state['faction'], state['faction'])} {state['status']}｜"
                     f"{value(state['progress'])}%｜在线 {data.fmt_big_num(planet.get('players'))}｜"
                     f"净速率 {value(state['rate'], 3)}%/h（{'实测' if state['measured'] else '推演' if state['rate'] is not None else '未知'}）"
                     + (f"｜防御截止 {state['deadline']}" if state['defending'] and state['deadline'] else ""))
    return "\n".join(lines) if len(lines) > 1 else "🌌 当前没有进行中的战线。"


def planet_text(doc, planet, rate=None):
    state = data.campaign_state(doc, planet)
    if rate is None:
        with data.snapshot_scope(doc):
            rate = data.planet_rate_state(doc, planet)
    lines = ["🪐 " + planet_name(planet), f"状态：{state['status']}", f"阵营：{FACTIONS.get(state['faction'], state['faction'])}",
             f"{'防御' if state['defending'] else '解放'}进度：{value(state['progress'])}%",
             f"在线：{data.fmt_big_num(planet.get('players'))}",
             f"净速率：{value(rate['net'], 3)}%/h（{rate['source_label']}）"]
    if state['deadline']:
        lines.append("防御截止：" + str(state['deadline']))
    for key, label in (("biome", "生态"), ("environmentals", "环境"), ("hazards", "环境风险")):
        items = planet.get(key)
        if items:
            if not isinstance(items, list):
                items = [items]
            lines.append(label + "：" + "；".join(clean(x.get("description") or x.get("name")) if isinstance(x, dict) else clean(x) for x in items))
    active = planet.get("activeEffects")
    if active:
        rows = effects.items(active, load_effect_id_cn(), {}, effects.catalog(doc, active))
        if rows:
            lines.append("行动效果：")
            for row in rows:
                label, desc = clean(row["label"]), clean(row["desc"])
                if desc and not desc.startswith(label + "："):
                    desc = label + "：" + desc
                lines.append("• " + (desc or label))
    objectives = tactical.compute_for(doc, planet.get("index"))
    lines.append("🎯 战术目标：")
    if not objectives:
        lines.append("当前无战术目标。")
    else:
        for objective in objectives:
            lines.append(f"• {objective['title']}：{objective['text']}")
            for target in objective.get("target_links") or []:
                lines.append(f"  目标星球：{target['name']}｜{target['url']}")
    return "\n".join(lines)


def dss_text(doc):
    dss = doc.get("dss") or {}
    if not dss:
        return "🛰️ 暂无民主空间站数据。"
    planet = next((p for p in doc.get("planets", []) if p.get("index") == dss.get("planetIndex")), {})
    lines = ["🛰️ 民主空间站", "停靠：" + planet_name(planet)]
    models = data.dss_action_models(dss)
    if not models:
        lines.append("当前无进行中的战术行动。")
    for model in models:
        lines.append(f"• {model['name']}｜{model['phase']}")
        lines.append(model["description"])
        lines.append(
            f"  捐献进度：{value(model.get('progress'))}%（"
            f"{data.fmt_big_num(model.get('current'))}/{data.fmt_big_num(model.get('target'))}）"
        )
        for resource_line in model.get("resource_lines") or []:
            lines.append("  " + resource_line)
    return "\n".join(lines)


def briefing_text(doc):
    active = data.campaign_view(doc)
    if not active or active.get("available") is False:
        return "🎬 当前没有可用的战役简报。"
    title = clean(active.get("title_cn") or active.get("title"))
    title_en = clean(active.get("title")) if active.get("title_cn") else ""
    lines = ["🎬 " + title + (f" / {title_en}" if title_en else ""),
             clean(active.get("description_cn") or active.get("description"))]
    overall = {
        "in_progress": "进行中 / IN PROGRESS",
        "victory": "战役获胜 / VICTORY",
        "defeat": "战役失败 / DEFEAT",
    }.get(active.get("overall_status"), "进行中")
    lines.append("战役状态：" + overall)
    reward = active.get("reward") or {}
    if reward:
        amount = f" ×{reward.get('amount')}" if reward.get("amount") else ""
        lines.append("战役奖励：" + clean(reward.get("name_cn") or reward.get("name")) + amount)
    for index, phase in enumerate(active.get("phases") or []):
        phase_title = clean(phase.get("title_cn") or phase.get("title"))
        phase_en = clean(phase.get("title")) if phase.get("title_cn") else ""
        phase_reward = phase.get("reward") or {}
        phase_amount = f" ×{phase_reward.get('amount')}" if phase_reward.get("amount") else ""
        lines.extend([
            f"━━ 阶段 {index + 1:02d}"
            + (f" · {phase_title}" if phase_title else "")
            + (f" / {phase_en}" if phase_en else ""),
            "状态：" + clean(phase.get("status_cn") or "未知")
            + (f" / {phase.get('status_en')}" if phase.get("status_en") else ""),
            "阶段奖励："
            + (clean(phase_reward.get("name_cn") or phase_reward.get("name")) + phase_amount
               if phase_reward else "无"),
            "简报：" + clean(phase.get("briefing_cn") or phase.get("briefing") or "（暂无简报）"),
            "战报：" + clean(phase.get("outcome") or "暂无可用战报。"),
        ])
    return "\n\n".join(line for line in lines if line)


def news_text(doc):
    return "\n\n".join(
        item["text"] for item in orders.news_entries(doc, limit=3)
    )


def snapshot_text(kind, doc, planet=None, planet_rate=None):
    if kind == "planet":
        body = planet_text(doc, planet, planet_rate)
    elif kind == "report":
        dist = data.player_distribution(doc)
        factions = (("humans", "超级地球"), ("terminids", "终结族"), ("automatons", "机器人"), ("illuminate", "光能族"))
        summary = "在线总数：" + data.fmt_big_num(dist["total"]) + "\n" + "｜".join(
            label + " " + data.fmt_big_num(dist[key]) for key, label in factions)
        body = "\n\n".join([order_text(doc), summary, campaigns_text(doc), news_text(doc)])
    else:
        formatters = {"mo": order_text, "campaigns": campaigns_text, "dss": dss_text, "briefing": briefing_text}
        if kind not in formatters:
            raise ValueError("未知战况命令")
        body = formatters[kind](doc)
    footer = "数据时间：" + str(doc.get("fetchedAt", "未知"))
    if (doc.get("_hd2") or {}).get("stale"):
        footer += "｜缓存/数据陈旧"
    return body.strip() + "\n\n" + footer
