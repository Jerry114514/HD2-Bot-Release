"""DSS station and tactical action cards."""
import hashlib
import json
import os
from datetime import datetime

from astrbot_plugin_hd2_common import data as shared
from astrbot_plugin_hd2_common.sources import table_candidates as _table_candidates
from astrbot_plugin_hd2_common.ui.frame import (
    _hud_head,
    section_label,
)
from astrbot_plugin_hd2_common.ui.tokens import (
    BG,
    BLUE,
    BRASS,
    DIM,
    GOLD,
    GOLD2,
    GREEN,
    LINE,
    LINE2,
    MUTE,
    PAD,
    PANEL,
    RED,
    TEXT,
    F,
    W,
)
from astrbot_plugin_hd2_common.ui.typography import measure
from astrbot_plugin_hd2_war_report.card_data import (
    CACHE_DIR,
    DATA_URL,
    _render_cached,
    _site_get,
    _starmap_cn_map,
)
from astrbot_plugin_hd2_war_report.card_media import (
    _campaign_placeholder,
    _crop_cover,
)
from PIL import Image, ImageDraw


def _dss_variables_source():
    """Prefer the live site table, then use the bundled parity snapshot."""
    try:
        value = _site_get(
            "https://jerry114514.github.io/HD2-Galatic_war-Map/tables/hd2_variables.json"
        )
        if isinstance(value, dict) and isinstance(value.get("categories"), list):
            return value
    except Exception:
        pass
    for path in _table_candidates("hd2_variables.json"):
        try:
            with open(path, encoding="utf-8") as stream:
                value = json.load(stream)
            if isinstance(value, dict):
                return value
        except (OSError, ValueError, TypeError):
            continue
    return {}


def _dss_passive(variables):
    for category in (variables or {}).get("categories") or []:
        if category.get("key") != "tactical_action":
            continue
        for entry in category.get("entries") or []:
            if 1238 in (entry.get("effect_ids") or []):
                return entry
    return {}


def _dss_snapshot_label(dss):
    timestamp = (
        (dss or {}).get("donationUpdatedAtMs")
        if "donationUpdatedAtMs" in (dss or {})
        else (dss or {}).get("clientTimeMs")
    )
    try:
        timestamp = float(timestamp)
        if timestamp <= 0:
            raise ValueError
        label = datetime.fromtimestamp(timestamp / 1000).astimezone().strftime("%m-%d %H:%M")
        suffix = "（上次成功快照）" if (dss or {}).get("donationSource") == "snapshot" else ""
        return f"捐赠数据截至 {label}{suffix}"
    except (TypeError, ValueError, OSError):
        return "捐赠数据时间未知"


def _dss_hero_file(model):
    filename = os.path.basename((model or {}).get("image") or shared.DSS_HERO_FALLBACK)
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "dss-hero", filename)
    return path if os.path.isfile(path) and os.path.getsize(path) > 0 else None


def _dss_jump_label(dss):
    end = shared.number((dss or {}).get("electionEndWarTime"))
    current = shared.number((dss or {}).get("currentWarTime"))
    if end is None or current is None:
        return "空间站即将移动：等待信息更新"
    seconds = max(0, int(end - current))
    hours, remain = divmod(seconds, 3600)
    minutes, seconds = divmod(remain, 60)
    return f"空间站即将移动：{hours} 小时 {minutes} 分 {seconds} 秒"


def _dss_action_tone(model):
    if (model or {}).get("is_active"):
        return GREEN
    if (model or {}).get("is_cooldown"):
        return RED
    return GOLD


def _draw_dss_progress(img, dr, x, y, width, height, progress, tone):
    """Main-site-style contribution ratio plus a striped progress strip."""
    ratio = max(0.0, min(1.0, (progress or 0) / 100.0))
    filled = max(0, int(width * ratio))
    dr.rectangle([x, y, x + width, y + height], fill=(7, 9, 12), outline=LINE2)
    if filled:
        layer = Image.new("RGB", (width, height), tone)
        ldr = ImageDraw.Draw(layer)
        for offset in range(-height, width + height, 18):
            ldr.polygon(
                [
                    (offset, height),
                    (offset + height // 2, 0),
                    (offset + height // 2 + 7, 0),
                    (offset + 7, height),
                ],
                fill=(26, 14, 8),
            )
        mask = Image.new("L", (width, height), 0)
        ImageDraw.Draw(mask).rectangle([0, 0, filled, height], fill=255)
        img.paste(layer, (x, y), mask)
    dr.rectangle([x, y, x + width, y + height], outline=LINE2)
    label = "未知" if progress is None else f"{progress:.1f}%"
    label_w = dr.textlength(label, font=F(15, True)) + 22
    bx = x + (width - label_w) / 2
    dr.rectangle([bx, y + 3, bx + label_w, y + height - 3], fill=(0, 0, 0))
    dr.text((bx + 11, y + 4), label, font=F(15, True), fill=TEXT)


def _draw_dss_action(img, dr, y, model, position, total):
    """One full-width action: hero image, name, description and donation progress."""
    x0, x1 = PAD, W - PAD
    width = x1 - x0
    image_h = 250
    title = measure(dr, model.get("name") or "未知战术行动", F(30, True), width - 36)
    desc = measure(dr, model.get("description") or "暂无本地中文说明。", F(19), width - 36)
    resources = measure(dr, "；".join(model.get("resource_lines") or []) or "捐赠资源限制未下发",
                        F(16), width - 36)
    card_h = image_h + 154 + title.height + desc.height + resources.height
    tone = _dss_action_tone(model)
    dr.rectangle([x0, y, x1, y + card_h], fill=(24, 29, 37), outline=LINE2)
    image_box = (x0 + 4, y + 4, x1 - 4, y + 4 + image_h)
    hero = _crop_cover(
        _dss_hero_file(model),
        (image_box[2] - image_box[0], image_box[3] - image_box[1]),
    )
    if hero:
        img.paste(hero, (image_box[0], image_box[1]))
    else:
        _campaign_placeholder(dr, image_box, "DSS")
    overlay = Image.new("RGBA", (image_box[2] - image_box[0], 46),
                        (4, 8, 13, 205))
    img.paste(overlay, (image_box[0], image_box[3] - overlay.height), overlay)
    dr.text(
        (image_box[0] + 16, image_box[3] - 34),
        f"ACTION {position:02d}/{total:02d}",
        font=F(15, True),
        fill=TEXT,
    )
    phase_w = dr.textlength(model.get("phase") or "", font=F(17, True))
    dr.rectangle(
        [image_box[2] - phase_w - 34, image_box[3] - 48,
         image_box[2] - 14, image_box[3] - 16],
        fill=BG,
        outline=tone,
    )
    dr.text(
        (image_box[2] - phase_w - 24, image_box[3] - 42),
        model.get("phase") or "",
        font=F(17, True),
        fill=tone,
    )

    yy = y + image_h + 20
    dr.rectangle([x0 + 18, yy + 5, x0 + 23, yy + 31], fill=GOLD)
    dr.text((x0 + 34, yy), "战术行动", font=F(14, True), fill=GOLD2)
    yy += 32
    yy = title.draw(dr, x0 + 18, yy, TEXT) + 6
    yy = desc.draw(dr, x0 + 18, yy, DIM) + 12
    progress = model.get("progress")
    yy = resources.draw(dr, x0 + 18, yy, DIM) + 8
    dr.line([(x0 + 18, yy), (x1 - 18, yy)], fill=LINE)
    yy += 14
    dr.text((x0 + 18, yy), "贡献度 / CONTRIBUTION", font=F(14, True), fill=MUTE)
    yy += 30
    _draw_dss_progress(img, dr, x0 + 18, yy, width - 36, 24, progress, tone)
    return y + card_h + 16


def render_dss_card(out_dir=None):
    """/dss 图片卡：停靠信息 + 同一视图内完整展示全部 DSS 战术行动。"""
    out_dir = out_dir or CACHE_DIR
    try:
        os.makedirs(out_dir, exist_ok=True)
        out_path = os.path.join(out_dir, "dss_card.png")
        data = _site_get(DATA_URL)
        dss = data.get("dss") or {}
        variables = _dss_variables_source()
        models = shared.dss_action_models(dss, variables)
        revision = hashlib.sha256(json.dumps(
            {"dss": dss, "variables": variables},
            ensure_ascii=False,
            sort_keys=True,
        ).encode()).hexdigest()
        rev = "dss-three-v7:" + revision
        meta_path = out_path + ".meta"

        def draw(dr, img):
            planets = {
                row.get("index"): row
                for row in data.get("planets") or []
                if isinstance(row, dict) and row.get("index") is not None
            }
            planet = planets.get(dss.get("planetIndex")) or {}
            planet_en = str(planet.get("name") or "")
            planet_cn = (
                _starmap_cn_map().get(shared.planet_key(planet_en))
                or planet_en
                or "未停靠"
            )
            y = _hud_head(dr, img, "民主空间站", "DEMOCRACY SPACE STATION")
            station_h = 112
            dr.rectangle([PAD, y, W - PAD, y + station_h], fill=PANEL, outline=LINE)
            dr.rectangle([PAD, y, W - PAD, y + 3], fill=GOLD)
            section_label(dr, PAD + 18, y + 13, "当前停靠", F(25, True))
            jump = _dss_jump_label(dss)
            jump_w = dr.textlength(jump, font=F(15, True)) + 24
            jump_box = [W - PAD - jump_w - 12, y + 14,
                        W - PAD - 12, y + 46]
            dr.rectangle(jump_box, fill=GOLD, outline=BRASS)
            dr.text((jump_box[0] + 12, jump_box[1] + 6), jump,
                    font=F(15, True), fill=(15, 18, 22))
            dr.text((PAD + 18, y + 50), planet_cn, font=F(34, True), fill=TEXT)
            location = "未停靠"
            if dss:
                location = " · ".join(
                    value for value in (planet_en, planet.get("sector")) if value
                )
            dr.text((PAD + 18, y + 88), location or "星球坐标未下发",
                    font=F(15), fill=MUTE)
            snapshot = _dss_snapshot_label(dss)
            snapshot_w = dr.textlength(snapshot, font=F(14))
            dr.text((W - PAD - 18 - snapshot_w, y + 88), snapshot,
                    font=F(14), fill=MUTE)
            y += station_h + 16

            heading_h = 52
            dr.rectangle([PAD, y, W - PAD, y + heading_h], fill=(20, 30, 43), outline=LINE2)
            dr.text((PAD + 18, y + 13), "战术行动", font=F(24, True), fill=TEXT)
            dr.text((PAD + 140, y + 20), "DSS TACTICAL ACTIONS",
                    font=F(13), fill=MUTE)
            count = f"{len(models)} 项同屏"
            count_w = dr.textlength(count, font=F(15, True))
            dr.text((W - PAD - 18 - count_w, y + 17), count,
                    font=F(15, True), fill=GOLD)
            y += heading_h + 12

            if models:
                for index, model in enumerate(models, 1):
                    y = _draw_dss_action(img, dr, y, model, index, len(models))
            else:
                empty_h = 92
                dr.rectangle([PAD, y, W - PAD, y + empty_h], fill=PANEL, outline=LINE)
                dr.text((PAD + 18, y + 18), "当前无进行中的战术行动",
                        font=F(22, True), fill=DIM)
                dr.text((PAD + 18, y + 53), "接口未下发可展示的募捐、激活或冷却行动。",
                        font=F(16), fill=MUTE)
                y += empty_h + 16

            passive = _dss_passive(variables)
            if passive:
                passive_cn = shared._dss_display_name(
                    passive.get("cn") or passive.get("name") or "行动支持"
                )
                passive_desc = passive.get("desc") or (
                    "DSS 停靠在这颗星球附近，一定程度上有助于该星球的解放战争进程。"
                )
                passive_block = measure(dr, passive_desc, F(17), W - PAD * 2 - 36)
                title_block = measure(dr, passive_cn, F(22, True), W - PAD * 2 - 118)
                passive_h = 30 + title_block.height + passive_block.height
                dr.rectangle([PAD, y, W - PAD, y + passive_h], fill=PANEL, outline=LINE)
                dr.rectangle([PAD, y, PAD + 5, y + passive_h], fill=BLUE)
                dr.text((PAD + 18, y + 13), "常驻被动", font=F(14, True), fill=DIM)
                yy = title_block.draw(dr, PAD + 100, y + 8, TEXT) + 6
                passive_block.draw(dr, PAD + 18, yy, DIM)
                y += passive_h + 14
            return y

        return _render_cached(
            out_path,
            meta_path,
            rev,
            draw,
            column_height=3200,
            document=data,
        )
    except Exception:
        if os.environ.get("HD2_CARD_DEBUG"):
            import traceback
            traceback.print_exc()
        return None
