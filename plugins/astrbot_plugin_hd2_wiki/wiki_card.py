# -*- coding: utf-8 -*-
"""Rebuild a Wiki card from the current article and return sendable PNG bytes."""
import hashlib
from io import BytesIO
import json
import os
import time
from urllib.parse import unquote
from PIL import Image, ImageDraw, ImageOps
from astrbot_plugin_hd2_common.ui.tokens import CARD, CARD2, W, PAD, BG, TEXT, GOLD, MUTE, LINE, F
from astrbot_plugin_hd2_common.ui.frame import _hud_head
from astrbot_plugin_hd2_common.ui.pages import compose_pages, save_pages
from astrbot_plugin_hd2_common.ui.typography import measure
from .wiki_data import wiki_lookup, _fetch_thumb
from .table_display import compact, display_cells
from .layout import plan_columns, table_breaks

WIKI_LONG_MAX = 70000        # 内容画布预检上限（超高内容仍拒绝，避免内存失控）
WIKI_MAX_AREA = 80_000_000   # 合并宽图像素面积上限（约 36 列）
WIKI_COLUMN_HEIGHT = 6000    # 普通词条在手机上纵向阅读，超长条目才合并为多栏。
WIKI_PNG_LEVEL = 3           # 大幅面 PNG 用低压缩换渲染速度


def _prepare_wiki_thumb(source):
    """载入缩略图：裁掉透明边，再按卡片底色合成，避免透明区域在深色画面上发黑。"""
    with Image.open(source) as src:
        if src.width * src.height > 16_000_000:
            raise ValueError("Wiki 主图过大")
        rgba = src.convert("RGBA")
    bbox = rgba.getchannel("A").getbbox()
    if bbox:
        rgba = rgba.crop(bbox)
    canvas = Image.new("RGB", rgba.size, BG)
    canvas.paste(rgba, (0, 0), rgba)
    return canvas


def _column_widths(probe, rows, columns, width):
    if len(columns) <= 2:
        return [width / len(columns)] * len(columns)
    # Give long names and effects more room than short labels or numbers.
    # Sampling bounds layout work on large tables. All rows still get rendered.
    font = F(16)
    needs = []
    for col in columns:
        samples = (str(row[col])[:48] for row in rows[:48] if col < len(row))
        longest = max((probe.textlength(s, font) for s in samples), default=0)
        header = probe.textlength(str(rows[0][col])[:48], F(16, True)) if col < len(rows[0]) else 0
        needs.append(max(72, min(width / 3, max(longest, header) + 24)))
    if sum(needs) <= width:
        spare = (width - sum(needs)) / len(columns)
        return [need + spare for need in needs]
    # Preserve columns that already fit. Share the space they free up among
    # the remaining columns in proportion to how much extra room each needs.
    bases = [min(need, width / len(columns)) for need in needs]
    spare = width - sum(bases)
    overflow = sum(needs) - sum(bases)
    return [base + spare * (need - base) / overflow for need, base in zip(needs, bases)]


def render_wiki_card(keyword, out_dir=None, data=None):
    """Render in memory. An explicit export directory requests a freshly written file."""
    value = dict(data) if data is not None else wiki_lookup(keyword)
    if value["status"] not in ("resolved", "ok") or value.get("table_status") == "unavailable":
        return None
    deadline = value.pop("deadline", time.monotonic()+8)
    if time.monotonic() >= deadline:
        return None
    thumb = _fetch_thumb(value.get("thumb"), deadline=deadline) if value.get("thumb") else None
    thumb_image = None
    if thumb:
        try:
            thumb_image = ImageOps.contain(_prepare_wiki_thumb(BytesIO(thumb)), (200, 200))
        except (OSError, ValueError, Image.DecompressionBombError):
            pass
    probe = ImageDraw.Draw(Image.new("L", (1, 1)))
    width = W - 2 * PAD
    items, y = [], 112
    breaks = {}

    def paragraph(text, size=19, color=TEXT, *, bold=False, gap=8, break_after=True):
        nonlocal y
        block = measure(probe, str(text), F(size, bold), width)
        items.append(("text", y, block, color))
        if break_after and block.height > WIKI_COLUMN_HEIGHT:
            for baseline, parts in block.lines[1:]:
                ascent = max(font.getmetrics()[0] for _, font, _, _ in parts)
                breaks[y + baseline - ascent] = None
        y += block.height + gap
        if break_after:
            breaks[y] = None

    paragraph(value["title"], 30, GOLD, bold=True)
    if keyword != value["title"]:
        paragraph("查询：" + keyword, 15, MUTE)
    if thumb_image is not None:
        items.append(("thumb", y, thumb_image))
        y += thumb_image.height + 14
        breaks[y] = None
    source_tables = value.get("tables", [])
    views = [compact(tb) for tb in source_tables]

    def add_table(tb, section, anchor):
        nonlocal y
        rows = tb["rows"]
        start = y if anchor is None else anchor
        y += 12
        caption = " · ".join(filter(None, (tb.get("section") if tb.get("section") != section else "", tb.get("title"))))
        if caption:
            paragraph(caption, 21, GOLD, bold=True, break_after=False)
        columns = max(map(len, rows))
        # Wide tables keep the leftmost identifying cell next to each group of values.
        max_columns = max(2, width // 110)
        if columns <= max_columns:
            groups = [list(range(columns))]
        else:
            groups = [[0, *range(start, min(columns, start + max_columns - 1))]
                      for start in range(1, columns, max_columns - 1)]
        headers = tb.get("headers") or []
        ranges = []
        for group in groups:
            group_start = y if ranges else start
            if len(groups) > 1:
                paragraph(f"首列 · 第 {group[1] + 1}–{group[-1] + 1} 列", 15, MUTE, break_after=False)
            widths = _column_widths(probe, rows, group, width)
            head_top = head_end = y
            row_ends = []
            for row_index in range(len(rows)):
                if y >= WIKI_LONG_MAX:
                    raise ValueError("Wiki 内容超过渲染上限，请使用文字查询或原文链接")
                cells = display_cells(tb, row_index)
                flags = headers[row_index] if row_index < len(headers) else []
                is_header = bool(flags) and all(flags)
                blocks = [measure(probe, str(cells[col]) if col < len(cells) else "",
                                  F(16, is_header), cell_width - 20) for col, cell_width in zip(group, widths)]
                row_h = max(block.height for block in blocks) + 14
                items.append(("row", y, blocks, widths, is_header, row_h, row_index))
                if is_header and y == head_end:
                    head_end += row_h
                y += row_h
                row_ends.append(y)
            head = (head_top, head_end) if head_top < head_end < y else None
            if head and head_end - head_top > WIKI_COLUMN_HEIGHT // 3:
                head = (head_top, row_ends[0]) if row_ends[0] - head_top <= WIKI_COLUMN_HEIGHT // 3 else None
            ranges.append((group_start, y, head, row_ends))
        table_breaks(breaks, ranges, WIKI_COLUMN_HEIGHT)

    article = value.get("blocks")
    if article is None:
        article = [("text", value.get("text") or "暂无正文摘要")]
        article.extend(("table", i) for i in range(len(views)))
    if value.get("table_status") == "unsupported":
        paragraph("部分表格布局无法完整显示，请核对原文。", 16, GOLD)
    section = ""
    heading_anchor = None
    for kind, content in article:
        if kind == "table":
            if views[content] is not None:
                add_table(views[content], section, heading_anchor)
        elif kind == "heading":
            section = content
            heading_anchor = y
            y += 7
            paragraph(content, 23, GOLD, bold=True, break_after=False)
        elif kind in ("quote", "field"):
            paragraph(content, 17, MUTE, gap=5)
        else:
            paragraph(content)
        if kind != "heading":
            heading_anchor = None
        if y + 40 > WIKI_LONG_MAX:
            raise ValueError("Wiki 内容超过渲染上限，请使用文字查询或原文链接")
    if value.get("prose_truncated"):
        paragraph("正文较长，后续内容请查看原文。", 16, MUTE)
    tables = [view for view in views if view is not None]
    total_rows = sum(len(t["rows"]) for t in tables)
    hidden_rows = sum(len(t["rows"]) for t in source_tables) - total_rows
    y += 14
    paragraph(f"表格：{len(tables)} 张 · {total_rows} 行 · 有效单元格完整显示", 15, MUTE)
    if hidden_rows:
        paragraph(f"已收起空字段及空分类 {hidden_rows} 行（含 {len(source_tables)-len(tables)} 张空表）；空白不代表数值为0。", 15, MUTE)
    paragraph("原文：" + unquote(value["url"]), 14, MUTE)

    def draw(dr, img):
        _hud_head(dr, img, "Wiki 档案", "HELLDIVERS WIKI · ZH")
        for kind, top, *args in items:
            if kind == "text":
                block, color = args
                block.draw(dr, PAD, top, color)
            elif kind == "thumb":
                img.paste(args[0], (PAD, top))
            else:
                blocks, widths, header, height, row_index = args
                if header or row_index % 2:
                    dr.rectangle((PAD, top, W - PAD, top + height), fill=CARD2 if header else CARD)
                dr.line([(PAD, top), (W - PAD, top)], fill=LINE)
                x = PAD + 10
                for block, cell_width in zip(blocks, widths):
                    block.draw(dr, x, top + 7, GOLD if header else TEXT)
                    x += cell_width

    height = y + 12
    if height > WIKI_LONG_MAX:
        raise ValueError("Wiki 内容超过渲染上限，请使用文字查询或原文链接")
    img = Image.new("RGB", (W, height), BG)
    draw(ImageDraw.Draw(img), img)
    caption = f"Wiki · helldivers.wiki.gg 中文站 · 页面版本 #{value.get('rev', '0')}"
    options = dict(caption=caption, max_area=WIKI_MAX_AREA,
                   columns=plan_columns(height, breaks, WIKI_COLUMN_HEIGHT))
    if out_dir is not None:
        visible = {k: v for k, v in value.items() if k != "diagnostics"}
        key = json.dumps([keyword, visible], ensure_ascii=False, sort_keys=True).encode()
        filename = f"wiki_{hashlib.sha256(key).hexdigest()[:16]}_long.png"
        return save_pages(img, height, os.path.join(out_dir, filename), png_level=WIKI_PNG_LEVEL, **options)[0]
    with compose_pages(img, height, **options) as canvas, BytesIO() as stream:
        canvas.save(stream, format="PNG", compress_level=WIKI_PNG_LEVEL)
        return stream.getvalue()
