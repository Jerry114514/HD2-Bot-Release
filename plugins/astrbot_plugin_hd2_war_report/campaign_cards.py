"""Active fronts and campaign archives."""
import hashlib
import json
import os

from astrbot_plugin_hd2_common import data as shared
from astrbot_plugin_hd2_common.ui.frame import (
    _hud_head,
)
from astrbot_plugin_hd2_common.ui.layout import Canvas, ellipsize
from astrbot_plugin_hd2_common.ui.tokens import CARD2 as PANEL2
from astrbot_plugin_hd2_common.ui.tokens import (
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
    FACTION_CN,
    FACTION_COLOR,
    _money_amount,
    _render_cached,
    _site_get,
    _starmap_cn_map,
    fmt,
)
from astrbot_plugin_hd2_war_report.card_media import (
    _campaign_image_file,
    _campaign_placeholder,
    _crop_cover,
)
from PIL import Image, ImageDraw


def render_campaigns_card(out_dir=None):
    """/战线 图片卡：全部进行中战役，按在线玩家降序。失败返回 None。"""
    out_dir = out_dir or CACHE_DIR
    try:
        os.makedirs(out_dir, exist_ok=True)
        out_path = os.path.join(out_dir, "campaigns_card.png")
        meta_path = out_path + ".meta"
        data = _site_get(DATA_URL)
        rev = "lines:" + str(data.get("fetchedAt") or "")

        def draw(dr, img):
            cs = data.get("campaigns") or []
            planets = {p.get("index"): p for p in (data.get("planets") or []) if p.get("index") is not None}
            smcn = _starmap_cn_map()
            rows = []
            for c in cs:
                cp = c.get("planet") or {}
                pl = planets.get(cp.get("index"))
                if not pl:
                    continue
                planet_name = pl.get("name") or ""
                en = planet_name.upper()
                cn = smcn.get(shared.planet_key(planet_name)) or cp.get("name") or en
                fac_en = c.get("faction") or pl.get("currentOwner") or ""
                fac = FACTION_CN.get(fac_en, fac_en)
                state = shared.campaign_state(data, pl)
                fac = FACTION_CN.get(state["faction"], str(state["faction"] or "未知"))
                rows.append((cn, pl.get("sector") or "", fac, state["progress"],
                             pl.get("players") or 0, state))
            rows.sort(key=lambda x: -x[4])
            players_sum = sum(r[4] for r in rows)
            top_lib = max((r[3] for r in rows if r[3] is not None), default=0.0)
            c = Canvas()
            c.header("战线总览", "CAMPAIGN LINES")
            c.kpi([("进行中战线", f"{len(rows)} 条", "当前活动战役"),
                   ("最高战役进度", f"{top_lib:.1f}%" if rows else "未知", "解放或防御"),
                   ("战线在线", fmt(players_sum), "各战线人数合计")], cols=3)
            c.section("全部战线", hint="按在线人数排序")
            for cn, sector, faction, progress, players, state in rows:
                label = " · ".join(filter(None, (cn, sector)))
                value = "未知" if progress is None else f"{progress:.1f}%"
                note = f"{faction} · {state['status']} · {fmt(players)} 人"
                if state["defending"] and state["deadline"]:
                    note += " · 截止 " + str(state["deadline"])[:16]
                c.progress(label, (progress or 0) / 100, value,
                           color=FACTION_COLOR.get(faction, GOLD), sub=note)
            if not rows:
                c.paragraph("当前没有进行中的战线。", F(18), DIM)
            picture, height = c.done()
            img.paste(picture)
            return height

        return _render_cached(out_path, meta_path, rev, draw, document=data)
    except Exception:
        if os.environ.get("HD2_CARD_DEBUG"):
            import traceback
            traceback.print_exc()
        return None


def campaign_grid_columns(count):
    return max(1, min(3, int(count or 0)))


def _phase_color(status_key):
    return {
        "success": GREEN,
        "failure": RED,
        "in_progress": GOLD,
    }.get(status_key, MUTE)


def render_briefing_card(out_dir=None):
    """/战役：档案头图 + 全阶段简报/战报墙，所有阶段一次完整展示。"""
    out_dir = out_dir or CACHE_DIR
    try:
        os.makedirs(out_dir, exist_ok=True)
        out_path = os.path.join(out_dir, "briefing_card.png")
        document = _site_get(DATA_URL)
        campaign = shared.campaign_view(document)
        title = campaign.get("title_cn") or campaign.get("title") or ""
        description = (campaign.get("description_cn") or campaign.get("description")
                       or campaign.get("briefing_cn") or campaign.get("briefing") or "")
        phases = campaign.get("phases") or []
        if not (title or description) or not phases:
            return None
        current_index = campaign.get("current_phase_index")
        current_phase = phases[current_index] if isinstance(current_index, int) and 0 <= current_index < len(phases) else {}
        revision = "brief-wall-v6:" + hashlib.sha256(
            json.dumps(campaign, ensure_ascii=False, sort_keys=True).encode()
        ).hexdigest()

        def draw(dr, img):
            y = _hud_head(dr, img, "战役档案", "CAMPAIGN ARCHIVE")
            content_w = W - PAD * 2
            gap = 18
            left_w = int(content_w * 0.58)
            image_x = PAD + left_w + gap
            image_w = W - PAD - image_x
            image_h = 264
            desc_font = F(18)
            desc_w = left_w - 36
            desc = measure(dr, description, desc_font, desc_w)
            overall = {
                "in_progress": "进行中 / IN PROGRESS",
                "victory": "战役获胜 / VICTORY",
                "defeat": "战役失败 / DEFEAT",
            }.get(campaign.get("overall_status"), "进行中 / IN PROGRESS")
            title_cn = campaign.get("title_cn") or campaign.get("title") or ""
            title_en = campaign.get("title") if campaign.get("title_cn") else ""
            title = measure(dr, title_cn, F(32, True), desc_w)
            subtitle = measure(dr, title_en or "", F(17, True), desc_w)
            meta = measure(dr, " · ".join(value for value in (campaign.get("race_cn") or campaign.get("race_name"),
                                                              overall, f"{len(phases)} 个阶段") if value), F(15), desc_w)
            reward_offset = 68 + title.height + subtitle.height + meta.height + desc.height
            overview_h = max(image_h, reward_offset + 44)
            dr.rectangle([PAD, y, W - PAD, y + overview_h], fill=PANEL, outline=LINE)
            dr.rectangle([PAD, y, PAD + 5, y + overview_h], fill=GOLD)
            dr.text((PAD + 22, y + 14), "ACTIVE CAMPAIGN / 战役档案", font=F(13, True), fill=GOLD)
            yy = title.draw(dr, PAD + 22, y + 41, TEXT)
            yy = subtitle.draw(dr, PAD + 22, yy, GOLD2) + 6
            yy = meta.draw(dr, PAD + 22, yy, DIM) + 8
            desc.draw(dr, PAD + 22, yy, TEXT)
            dr.text((PAD + 22, y + reward_offset), "战役奖励",
                    font=F(14, True), fill=MUTE)
            dr.text((PAD + 94, y + reward_offset - 2),
                    _money_amount(campaign.get("reward")),
                    font=F(18, True), fill=GOLD)
            image_box = (image_x, y + 12, W - PAD - 12, y + overview_h - 12)
            image_path = _campaign_image_file(current_phase.get("image_sources"))
            image = _crop_cover(image_path, (image_box[2] - image_box[0], image_box[3] - image_box[1]))
            if image:
                img.paste(image, (image_box[0], image_box[1]))
            else:
                _campaign_placeholder(dr, image_box, campaign.get("race_name"))
            overlay = Image.new("RGBA", (
                image_box[2] - image_box[0], image_box[3] - image_box[1]
            ), (0, 0, 0, 0))
            odr = ImageDraw.Draw(overlay, "RGBA")
            odr.rectangle([0, overlay.height - 54, overlay.width, overlay.height],
                          fill=(0, 0, 0, 196))
            img.paste(overlay, (image_box[0], image_box[1]), overlay)
            dr.text((image_box[0] + 16, image_box[3] - 44),
                    ellipsize(dr, (current_phase.get("title_cn") or current_phase.get("title") or title_cn)
                              + " / CURRENT PHASE", F(15, True), image_w - 40),
                    font=F(15, True), fill=TEXT)
            y += overview_h + 18

            header_h = 50
            dr.rectangle([PAD, y, W - PAD, y + header_h], fill=PANEL2, outline=LINE2)
            dr.text((PAD + 18, y + 13), "战役章节", font=F(22, True), fill=TEXT)
            caption = f"{len(phases)} 个阶段全部展示"
            caption_w = dr.textlength(caption, font=F(14))
            dr.text((W - PAD - 18 - caption_w, y + 17), caption, font=F(14), fill=MUTE)
            y += header_h + 10

            columns = campaign_grid_columns(len(phases))
            card_gap = 16
            card_w = (content_w - card_gap * (columns - 1)) // columns
            phase_font = F(14)
            report_font = F(14)
            media_height = {1: 320, 2: 205, 3: 138}[columns]
            phase_text = []
            for phase in phases:
                brief = measure(dr, phase.get("briefing_cn") or phase.get("briefing") or "（该阶段暂无简报）",
                                phase_font, card_w - 28)
                report = measure(dr, phase.get("outcome") or "暂无可用战报。", report_font, card_w - 28)
                title = measure(dr, phase.get("title_cn") or phase.get("title") or "未命名阶段",
                                F(20 if columns < 3 else 17, True), card_w - 28)
                en = measure(dr, (phase.get("title") or "") if phase.get("title_cn") else "", F(13), card_w - 28)
                status = phase.get("status_cn") or "未知"
                if phase.get("status_en"):
                    status += " / " + phase["status_en"]
                result = measure(dr, "结果 · " + status, F(13, True), card_w - 28)
                reward = _money_amount(phase["reward"]) if phase.get("reward") else "无阶段奖励"
                phase_text.append((brief, report, title, en, result, measure(dr, reward, F(13), card_w - 28)))
            for start in range(0, len(phases), columns):
                row_items = enumerate(phases[start:start + columns], start)
                row_blocks = phase_text[start:start + columns]
                overlay_h = max(82, max(sum(block.height for block in row[2:]) + 32 for row in row_blocks))
                media_h = max(media_height, overlay_h + 24)
                card_h = 46 + media_h + 92 + max(row[0].height + row[1].height for row in row_blocks)
                for col_idx, (index, phase) in enumerate(row_items):
                    text_rows = phase_text[index]
                    x = PAD + col_idx * (card_w + card_gap)
                    is_current = index == current_index
                    status_key = phase.get("status_key") or "unknown"
                    status_color = _phase_color(status_key)
                    border = GOLD if is_current else LINE2
                    dr.rectangle([x, y, x + card_w, y + card_h], fill=PANEL, outline=border, width=2 if is_current else 1)
                    dr.rectangle([x, y, x + card_w, y + 46], fill=PANEL2, outline=LINE)
                    dr.text((x + 12, y + 8), f"阶段 {index + 1:02d}", font=F(16, True), fill=TEXT)
                    code = f"PHASE {index + 1:02d}"
                    dr.text((x + 12, y + 27), code, font=F(11), fill=MUTE)
                    status = phase.get("status_cn") or "未知"
                    status_w = dr.textlength(status, font=F(13, True))
                    dr.text((x + card_w - 10 - status_w, y + 14), status,
                            font=F(13, True), fill=status_color)
                    if is_current:
                        dr.rectangle([x + card_w - 48, y + 2, x + card_w - 2, y + 7], fill=GOLD)

                    media_box = (x + 1, y + 47, x + card_w - 1, y + 46 + media_h)
                    image_path = _campaign_image_file(phase.get("image_sources"))
                    phase_image = _crop_cover(
                        image_path,
                        (media_box[2] - media_box[0], media_box[3] - media_box[1]),
                    )
                    if phase_image:
                        img.paste(phase_image, (media_box[0], media_box[1]))
                    else:
                        _campaign_placeholder(dr, media_box, campaign.get("race_name"))
                    phase_overlay = Image.new(
                        "RGBA",
                        (media_box[2] - media_box[0], media_box[3] - media_box[1]),
                        (0, 0, 0, 0),
                    )
                    pdr = ImageDraw.Draw(phase_overlay, "RGBA")
                    pdr.rectangle([0, phase_overlay.height - overlay_h,
                                   phase_overlay.width, phase_overlay.height],
                                  fill=(0, 0, 0, 205))
                    pdr.rectangle([0, phase_overlay.height - overlay_h,
                                   5, phase_overlay.height],
                                  fill=(*status_color, 232))
                    img.paste(phase_overlay, (media_box[0], media_box[1]), phase_overlay)
                    overlay_y = media_box[3] - overlay_h + 10
                    next_y = text_rows[2].draw(dr, x + 13, overlay_y, TEXT)
                    next_y = text_rows[3].draw(dr, x + 13, next_y, GOLD2) + 6
                    next_y = text_rows[4].draw(dr, x + 13, next_y, status_color)
                    text_rows[5].draw(dr, x + 13, next_y, GOLD2)

                    body_y = media_box[3] + 12
                    dr.text((x + 12, body_y), "简报", font=F(13, True), fill=GOLD)
                    body_y += 24
                    body_y = text_rows[0].draw(dr, x + 12, body_y, TEXT) + 8
                    dr.line([(x + 12, body_y), (x + card_w - 12, body_y)], fill=LINE)
                    body_y += 10
                    dr.text((x + 12, body_y), "战报", font=F(13, True), fill=status_color)
                    body_y += 24
                    text_rows[1].draw(dr, x + 12, body_y, DIM)
                y += card_h + 18
            dr.text((PAD, y), "文案：活动战役中文层优先，缺失时按战役/阶段 ID 回退 campaign_zh.json。",
                    font=F(13), fill=MUTE)
            return y + 40

        caption = f"活动战役档案 · {len(phases)} 个阶段全部展示"
        return _render_cached(out_path, "", revision, draw, caption=caption, document=document)
    except Exception:
        if os.environ.get("HD2_CARD_DEBUG"):
            import traceback
            traceback.print_exc()
        return None
