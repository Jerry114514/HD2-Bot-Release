"""Common framing and metric rows for Pillow cards."""
from astrbot_plugin_hd2_common.ui.layout import draw_header, ellipsize
from astrbot_plugin_hd2_common.ui.tokens import (
    BG,
    GOLD,
    LINE2,
    MUTE,
    PAD,
    PANEL,
    TEXT,
    F,
)
from astrbot_plugin_hd2_common.ui.typography import wrap_text
from PIL import Image, ImageDraw


def _text_w(draw, text, font):
    """``textlength`` 统一入口（空串安全，返回值恒为 float）。"""
    return float(draw.textlength(str(text or ""), font=font))


def label_value_row(draw, x, y, width, label, value, label_font=None, value_font=None,
                    note=None, note_font=None, gap=16, label_reserve_ratio=0.45,
                    label_min=48, label_fill=MUTE, value_fill=TEXT,
                    note_fill=(90, 90, 90)):
    """「标签 ＋（副标签）… 数值（右对齐）」单行，先量后画，永不重叠/越界。

    降级顺序：副标签换小号 → 截断标签给副标签让位 → 丢弃副标签 → 截断数值。
    返回 ``(行高, boxes)``；``boxes`` 是 label/note/value 的真实包围盒，供离线溢出检查断言。
    """
    label, value = str(label or ""), str(value or "")
    label_font = label_font or F(15)
    value_font = value_font or F(18, True)
    note_font = note_font or F(13)
    right = x + width
    label_w = _text_w(draw, label, label_font)
    max_value = width - gap - max(12.0, min(label_w, width * label_reserve_ratio))
    if _text_w(draw, value, value_font) > max_value:
        value = ellipsize(draw, value, value_font, max_value)
    value_w = _text_w(draw, value, value_font)
    avail = width - value_w - gap

    note_txt = str(note or "")
    note_w = _text_w(draw, note_txt, note_font) if note_txt else 0.0
    if note_txt and label_w + 10 + note_w > avail:
        for _ in range(2):                       # 副标签优先缩号，最多两档
            smaller = F(max(9, int(getattr(note_font, "size", 13)) - 4))
            if _text_w(draw, note_txt, smaller) >= note_w:
                break
            note_font, note_w = smaller, _text_w(draw, note_txt, smaller)
            if label_w + 10 + note_w <= avail:
                break
    if note_txt and label_w + 10 + note_w > avail:
        room = avail - note_w - 10
        if room >= label_min:                    # 截断标签给副标签让位（保住副标签信息）
            label = ellipsize(draw, label, label_font, room)
            label_w = _text_w(draw, label, label_font)
        else:
            note_txt, note_w = "", 0.0
    avail_label = avail - ((note_w + 10.0) if note_txt else 0.0)
    if avail_label < 12:                         # 数值过宽：让出 12px 给标签再截数值
        value = ellipsize(draw, value, value_font, max(12.0, width - gap - 12))
        value_w = _text_w(draw, value, value_font)
        avail_label = max(12.0, width - value_w - gap)
        if note_txt:
            note_txt, note_w = "", 0.0
    label = ellipsize(draw, label, label_font, avail_label)
    label_w = _text_w(draw, label, label_font)

    boxes = {"label": None, "note": None, "value": None}
    if label:
        draw.text((x, y), label, font=label_font, fill=label_fill)
        boxes["label"] = draw.textbbox((x, y), label, font=label_font)
    if note_txt:
        nx = x + label_w + 10
        draw.text((nx, y + 4), note_txt, font=note_font, fill=note_fill)
        boxes["note"] = draw.textbbox((nx, y + 4), note_txt, font=note_font)
    if value:
        vx = right - value_w
        draw.text((vx, y), value, font=value_font, fill=value_fill)
        boxes["value"] = draw.textbbox((vx, y), value, font=value_font)
    heights = [b[3] - b[1] for b in boxes.values() if b]
    return (max(heights) + 10 if heights else 8), boxes


def progress_bar(dr, x, y, w, h, ratio, fill=GOLD):
    dr.rectangle([x, y, x + w, y + h], fill=(20, 30, 43), outline=LINE2)
    fw = int(w * max(0.0, min(1.0, ratio)))
    if fw > 0:
        dr.rectangle([x, y, x + fw, y + h], fill=fill)
    for k in (1, 2, 3):
        dr.line([x + int(w * k / 4), y, x + int(w * k / 4), y + h], fill=BG)


def section_label(dr, x, y, text, f_label):
    dr.rectangle([x, y + 2, x + 6, y + 2 + 28], fill=GOLD)
    dr.text((x + 16, y), text, font=f_label, fill=TEXT)


def _hud_head(dr, img, title, sub_en):
    return draw_header(dr, img.width, PAD, title, sub_en)


def wrap(text, width_chars):
    if width_chars < 1:
        return []
    draw = ImageDraw.Draw(Image.new("L", (1, 1)))
    font = F(16)
    return wrap_text(draw, text, font, width_chars * font.size)


def _help_wrap(text, font, max_w, dr):
    return wrap_text(dr, text, font, max_w) or [""]


def stripe_band(img, y0, h, alpha=22):
    draw = ImageDraw.Draw(img)
    draw.rectangle((0, y0, img.width, y0 + h - 1), fill=PANEL)
    draw.line((0, y0 + h - 1, img.width, y0 + h - 1), fill=LINE2)
