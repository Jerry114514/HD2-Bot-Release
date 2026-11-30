"""流式画布：Token 感知换行 + 先量后画，消除手写像素坐标。

业务卡片只描述「画什么」（标题、KPI、进度条、明细行、胶囊），由 :class:`Canvas`
负责测高、留白与不越界；``done()`` 返回 ``(image, height)``，交给
:func:`astrbot_plugin_hd2_common.ui.pages.render_cached` 出图。
"""
from __future__ import annotations

from datetime import datetime

from astrbot_plugin_hd2_common.ui.tokens import (
    AMBER,
    AMBER_BG,
    BG,
    CARD,
    CARD2,
    CYAN,
    CYAN_BG,
    DIM,
    GREEN,
    GUTTER,
    LINE,
    LINE2,
    MUTE,
    PAD,
    RADIUS,
    RED,
    TALL,
    TEXT,
    WELL,
    F,
    W,
)
from astrbot_plugin_hd2_common.ui.typography import measure
from astrbot_plugin_hd2_common.ui.typography import tokens as tokens
from astrbot_plugin_hd2_common.ui.typography import wrap_runs as wrap_runs
from PIL import Image, ImageDraw


def ellipsize(dr, text, font, max_w: float, ellipsis: str = "…") -> str:
    text = str(text or "")
    if max_w <= 0:
        return ""
    if dr.textlength(text, font=font) <= max_w:
        return text
    if dr.textlength(ellipsis, font=font) >= max_w:
        return ""
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if dr.textlength(text[:mid], font=font) + dr.textlength(ellipsis, font=font) <= max_w:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo].rstrip() + ellipsis


def draw_header(draw, width, pad, title, subtitle="", right="", right2="", show_time=True):
    height = 92
    draw.rectangle((0, 0, width, height), fill=WELL)
    draw.rectangle((pad, 25, pad + 5, 65), fill=AMBER)
    draw.text((pad + 18, 12), title, font=F(32, True), fill=TEXT)
    draw.text((pad + 20, 57), subtitle, font=F(13), fill=CYAN)
    if show_time:
        draw.text((width - pad, 19), "生成 " + datetime.now().strftime("%Y-%m-%d %H:%M"),
                  font=F(13), fill=DIM, anchor="ra")
    draw.text((width - pad, 52), right or right2 or "真理部 · MOT", font=F(13), fill=MUTE, anchor="ra")
    draw.line((pad, height, width - pad, height), fill=LINE2)
    return height + 18


class Canvas:
    """流式画布：``self.y`` 是当前写入位置，所有绘制方法返回消耗的高度。"""

    def __init__(self, width: int = W, pad: int = PAD, tall: int = TALL, bg=BG):
        self.width, self.pad, self.bg = width, pad, bg
        self.img = Image.new("RGB", (width, tall), bg)
        self.dr = ImageDraw.Draw(self.img)
        self.y = 0
        self.footer_drawn = False
        self.footer_caption = ""
        self.footer_static = False

    # ── 度量 ──────────────────────────────────────────
    def text_w(self, text, font) -> float:
        return float(self.dr.textlength(str(text or ""), font=font))

    def line_h(self, font) -> int:
        b = self.dr.textbbox((0, 0), "国Ag", font=font)
        return b[3] - b[1]

    def _ensure(self, need: int):
        if self.y + need > self.img.height:
            new_h = max(self.img.height * 2, self.y + need + 200)
            bigger = Image.new("RGB", (self.width, new_h), self.bg)
            bigger.paste(self.img, (0, 0))
            self.img = bigger
            self.dr = ImageDraw.Draw(self.img)

    # ── 基础图元 ───────────────────────────────────────
    def gap(self, h: int = 12):
        self.y += h
        return h

    def panel(self, x, y, w, h, fill=CARD, outline=LINE, radius=RADIUS, accent=None):
        self.dr.rounded_rectangle([x, y, x + w, y + h], radius=radius, fill=fill, outline=outline)
        if accent:
            self.dr.rounded_rectangle([x, y, x + 4, y + h], radius=2, fill=accent)

    def pill(self, x, y, text, color=AMBER, bg=None, font=None, pad_x=10, h=24):
        font = font or F(12, True)
        tw = self.text_w(text, font)
        bg = bg if bg is not None else (30, 34, 42)
        self.dr.rounded_rectangle([x, y, x + tw + pad_x * 2, y + h], radius=h // 2, fill=bg)
        self.dr.text((x + pad_x, y + h / 2), text, font=font, fill=color, anchor="lm")
        return tw + pad_x * 2

    # ── 结构 ──────────────────────────────────────────
    def header(self, title, en="", right="", right2="", show_time=True):
        self._ensure(100)
        self.y = draw_header(self.dr, self.width, self.pad, title, en, right, right2, show_time)
        return self.y

    def section(self, title, en="", hint=""):
        self._ensure(52)
        y = self.y
        self.dr.rounded_rectangle([self.pad, y + 5, self.pad + 4, y + 25], radius=2, fill=AMBER)
        self.dr.text((self.pad + 12, y), title, font=F(19, True), fill=TEXT)
        x = self.pad + 12 + self.text_w(title, F(19, True)) + 10
        if en:
            self.dr.text((x, y + 5), en, font=F(11), fill=MUTE)
            x += self.text_w(en, F(11)) + 10
        if hint:
            hw = self.text_w(hint, F(12))
            self.dr.text((self.width - self.pad - hw, y + 4), hint, font=F(12), fill=MUTE)
        self.y = y + 40
        return 40

    def heading(self, text, sub="", font_size=30, color=TEXT, sub_color=MUTE):
        start = self.y
        runs = [(str(text), "title")]
        if sub:
            runs.append(("   " + str(sub), "sub"))
        self.paragraph(runs, F(font_size, True), color,
                       font_for=lambda style: F(13) if style == "sub" else F(font_size, True),
                       color_for=lambda style: sub_color if style == "sub" else color)
        self.gap(6)
        return self.y - start

    def paragraph(self, runs, font=None, color=DIM, max_w=None, line_gap=None,
                  font_for=None, color_for=None):
        block = measure(self.dr, runs, font or F(18), max_w or self.width - 2 * self.pad,
                        line_gap=line_gap, font_for=font_for, color_for=color_for)
        self._ensure(block.height)
        self.y = block.draw(self.dr, self.pad, self.y, color)
        return block.height

    def banner(self, text, label="结论", tone="amber", font_size=17):
        palette = {"amber": (AMBER, AMBER_BG), "green": (GREEN, (16, 52, 42)),
                   "red": (RED, (58, 22, 26)), "cyan": (CYAN, CYAN_BG)}
        color, bg = palette.get(tone, palette["amber"])
        label_font = F(13, True)
        indent = self.text_w(label, label_font) + 34 if label else 0
        x = self.pad + 16 + indent
        block = measure(self.dr, text, F(font_size, True), self.width - self.pad - 16 - x)
        height = 24 + max(26, block.height)
        self._ensure(height + 14)
        self.panel(self.pad, self.y, self.width - 2 * self.pad, height, fill=bg,
                   outline=None, accent=color)
        if label:
            self.pill(self.pad + 16, self.y + 12, label, color=color, bg=bg, font=label_font, h=26)
        block.draw(self.dr, x, self.y + 12, TEXT)
        self.y += height + 14
        return height + 14

    def kpi(self, items, cols=3, h=92, accents=None):
        """items: [(label, value, sub)]；网格并排，返回总高。"""
        start = self.y
        cols = max(1, min(cols, len(items)))
        width = (self.width - self.pad * 2 - GUTTER * (cols - 1)) // cols
        accents = accents or [AMBER] * len(items)
        for offset in range(0, len(items), cols):
            row = []
            for label, value, sub in items[offset:offset + cols]:
                row.append([measure(self.dr, str(text), font, width - 28)
                            for text, font in ((label, F(15)), (value, F(27, True)), (sub, F(14)))])
            height = max(h, max(32 + sum(block.height for block in cell) for cell in row))
            self._ensure(height)
            for col, (label, value, sub) in enumerate(row):
                x = self.pad + col * (width + GUTTER)
                self.panel(x, self.y, width, height, fill=CARD, outline=None,
                           accent=accents[offset + col])
                top = label.draw(self.dr, x + 14, self.y + 9, DIM)
                top = value.draw(self.dr, x + 14, top + 3, TEXT)
                sub.draw(self.dr, x + 14, top + 4, DIM)
            self.y += height + GUTTER
        return self.y - start

    def columns(self, left, right, gap=GUTTER):
        """Place two independently measured columns and continue below the taller one."""
        height = max(left.y, right.y)
        self._ensure(height)
        for column, x in ((left, self.pad), (right, self.pad + left.width + gap)):
            picture, _ = column.done()
            self.img.paste(picture, (x, self.y))
        self.y += height + 16
        return height + 16

    def rows(self, items, row_h=46, zebra=True, label_font=None, value_font=None):
        """无框行级明细：左标签，右数值；斑马纹。items: [(label, value, note|None)]"""
        label_font = label_font or F(15)
        value_font = value_font or F(15, True)
        start = self.y
        inner = self.width - self.pad * 2 - 22
        for i, item in enumerate(items):
            label, value = item[:2]
            note = item[2] if len(item) > 2 else None
            label_w = min(inner * 0.44, self.text_w(label, label_font) + 1)
            left = measure(self.dr, str(label), label_font, label_w)
            right_w = inner - label_w - 14
            right = measure(self.dr, str(value), value_font, right_w)
            detail = measure(self.dr, str(note or ""), F(13), right_w)
            right_h = right.height + detail.height
            height = max(row_h, max(left.height, right_h) + 12)
            self._ensure(height)
            if zebra and i % 2:
                self.dr.rectangle([self.pad, self.y, self.width - self.pad, self.y + height], fill=WELL)
            left.draw(self.dr, self.pad + 10, self.y + (height - left.height) // 2, TEXT)
            x = self.width - self.pad - 12 - right_w
            top = right.draw(self.dr, x, self.y + (height - right_h) // 2, TEXT, align="right", width=right_w)
            detail.draw(self.dr, x, top, MUTE, align="right", width=right_w)
            self.y += height
        self.gap(6)
        return self.y - start

    def progress(self, label, ratio, value_text="", color=AMBER, sub="", h=10):
        start = self.y
        width = self.width - self.pad * 2
        value_font = F(16, True)
        badge_w = self.text_w(value_text, value_font) + 24 if value_text else 0
        title = measure(self.dr, label, F(19, True), width - badge_w - 16)
        note = measure(self.dr, sub, F(16), width)
        title_h = max(30, title.height)
        self._ensure(title_h + h + note.height + 38)
        title.draw(self.dr, self.pad, start, TEXT)
        if value_text:
            self.pill(self.width - self.pad - badge_w, start, value_text, color=color,
                      bg=CARD2, font=value_font, pad_x=12, h=30)
        self.y += title_h + 6
        self.dr.rounded_rectangle([self.pad, self.y, self.width - self.pad, self.y + h],
                                  radius=h // 2, fill=LINE)
        fill_w = round(width * max(0.0, min(1.0, float(ratio or 0))))
        if fill_w:
            self.dr.rounded_rectangle([self.pad, self.y, self.pad + fill_w, self.y + h],
                                      radius=min(h, fill_w) // 2, fill=color)
        self.y += h
        if note.height:
            self.y = note.draw(self.dr, self.pad, self.y + 7, DIM)
        self.y += 14
        return self.y - start

    def chips(self, items, gap=8, h=26):
        """自适应换行的胶囊组；items: [(text, color, bg)] 或 text。"""
        x, y = self.pad, self.y
        line_used = h
        for it in items:
            if isinstance(it, str):
                text, color, bg = it, DIM, (30, 34, 42)
            else:
                text, color, bg = it
            font = F(11, True)
            w = self.text_w(text, font) + 22
            if x + w > self.width - self.pad and x > self.pad:
                x = self.pad
                y += h + gap
                line_used += h + gap
            self.pill(x, y, text, color=color, bg=bg, font=font, h=h)
            x += w + gap
        self.y = y + h + 10
        return line_used + 10

    def footer(self, caption="", static=False, brand="真理部 · MOT"):
        """记录页脚文案（由 pages.save_pages 统一绘制，避免出现双层页脚）。

        静态卡（/帮助 等）由调用方显式传 ``static=True``，页脚不再出现
        「数据时间 见正文」这类无意义占位。
        """
        self.footer_caption = caption
        self.footer_static = static
        self.footer_drawn = True
        return 0

    def done(self):
        if not self.footer_drawn:
            self.footer(static=False)
        self._ensure(6)
        height = self.y + 6
        return self.img.crop((0, 0, self.width, height)), height


def two_cols(width: int = W, pad: int = PAD, gap: int = GUTTER):
    """左右并排双栏的 (左 x, 左宽, 右 x, 右宽)。"""
    cw = (width - pad * 2 - gap) / 2
    return pad, cw, pad + cw + gap, cw
