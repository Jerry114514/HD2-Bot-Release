# -*- coding: utf-8 -*-
"""Wiki 卡：全量内容渲染，超长时按分区合并为单张宽图（自左向右连续阅读）。

2026-11 改版：旧实现只画前 8 张表、每表 26 行、单元格 60 字、画布 30000px 封顶，
长页面大量内容被丢弃；现完整保留已填写的数据与单元格文本，
仅在展示层收起空字段、空分类、空表及合并单元格造成的重复列，
正文不再 900 字截断；超高内容复用 common.ui.pages.save_pages 的多页合并逻辑
（均衡切段、分区标签、统一页脚），不再依赖单图高度上限。
"""
import hashlib
import json
import os
import time
from PIL import Image, ImageDraw, ImageOps
from astrbot_plugin_hd2_common.ui.tokens import CARD, CARD2, W, PAD, BG, TEXT, GOLD, MUTE, LINE, F
from astrbot_plugin_hd2_common.ui.frame import _hud_head
from astrbot_plugin_hd2_common.ui.pages import card_lock, save_pages
from astrbot_plugin_hd2_common.ui.typography import measure
from astrbot_plugin_hd2_common.paths import plugin_cache_dir
from astrbot_plugin_hd2_common.data import atomic_json
from .wiki_data import wiki_lookup, _fetch_thumb
from .table_display import compact, display_cells

# 成品卡与缩略图缓存统一落 wiki 插件数据目录，不写插件安装目录。
CACHE_DIR = str(plugin_cache_dir("astrbot_plugin_hd2_wiki", create=False))

WIKI_LONG_MAX = 70000        # 内容画布预检上限（超高内容仍拒绝，避免内存失控）
WIKI_MAX_AREA = 80_000_000   # 合并宽图像素面积上限（约 36 列）
WIKI_COLUMN_HEIGHT = 6000    # 普通词条在手机上纵向阅读，超长条目才合并为多栏。
WIKI_PNG_LEVEL = 3           # 大幅面 PNG 用低压缩换渲染速度


def _prepare_wiki_thumb(path):
    """载入缩略图：裁掉透明边，再按卡片底色合成，避免透明区域在深色画面上发黑。"""
    with Image.open(path) as src:
        rgba = src.convert("RGBA")
    bbox = rgba.getchannel("A").getbbox()
    if bbox:
        rgba = rgba.crop(bbox)
    canvas = Image.new("RGB", rgba.size, BG)
    canvas.paste(rgba, (0, 0), rgba)
    return canvas


def _render_long_cached(out_path, meta_path, digest, draw, height, caption):
    """渲染全量内容并缓存为合并宽图；返回 PNG 路径。"""
    try:
        with open(meta_path, encoding="utf-8") as stream:
            meta = json.load(stream)
        if meta.get("digest") == digest and os.path.isfile(out_path):
            with Image.open(out_path) as cached:
                cached.verify()
            return out_path
    except (OSError, ValueError, KeyError):
        pass
    if height + 40 > WIKI_LONG_MAX:
        raise ValueError("Wiki 内容超过渲染上限，请使用文字查询或原文链接")
    img = Image.new("RGB", (W, max(2600, height + 40)), BG)
    bottom = draw(ImageDraw.Draw(img), img)
    img = img.crop((0, 0, W, bottom + 12))
    paths = save_pages(img, bottom + 12, out_path, document=None,
                       caption=caption, max_area=WIKI_MAX_AREA, png_level=WIKI_PNG_LEVEL,
                       column_height=WIKI_COLUMN_HEIGHT)
    atomic_json(meta_path, {"digest": digest, "height": bottom + 12})
    return paths[0]


def render_wiki_card(keyword, out_dir=None, data=None):
    value = dict(data) if data is not None else wiki_lookup(keyword)
    if value["status"] not in ("resolved", "ok"):
        return None
    deadline = value.pop("deadline", time.monotonic()+8)
    if time.monotonic() >= deadline:
        return None
    thumb = _fetch_thumb(value.get("thumb"), deadline=deadline) if value.get("thumb") else None
    thumb_image = None
    if thumb:
        try:
            thumb_image = ImageOps.contain(_prepare_wiki_thumb(thumb), (200, 200))
        except (OSError, ValueError):
            pass
    visible = {k:v for k,v in value.items() if k not in ("diagnostics", "deadline")}
    visible["thumb_available"] = thumb_image is not None
    digest = hashlib.sha256(json.dumps([keyword,visible,"wiki-layout-10-mobile"],ensure_ascii=False,sort_keys=True).encode()).hexdigest()
    directory = out_dir or CACHE_DIR
    os.makedirs(directory,exist_ok=True)
    probe = ImageDraw.Draw(Image.new("L", (1, 1)))
    width = W - 2 * PAD
    items, y = [], 112

    def paragraph(text, size=19, color=TEXT, *, bold=False, gap=8):
        nonlocal y
        block = measure(probe, str(text), F(size, bold), width)
        items.append(("text", y, block, color))
        y += block.height + gap

    paragraph(value["title"], 30, GOLD, bold=True)
    if keyword != value["title"]:
        paragraph("查询：" + keyword, 15, MUTE)
    if thumb_image is not None:
        items.append(("thumb", y, thumb_image))
        y += thumb_image.height + 14
    paragraph(value.get("text") or "暂无正文摘要")
    if value.get("table_status") in ("unavailable", "unsupported"):
        paragraph("表格未完整取得或含不支持布局，请核对原文。", 16, GOLD)
    source_tables = value.get("tables", [])
    tables = [view for tb in source_tables if (view := compact(tb)) is not None]
    for tb in tables:
        rows = tb["rows"]
        if not rows:
            continue
        y += 12
        paragraph(" · ".join(filter(None, (tb.get("section"), tb.get("title")))), 21, GOLD, bold=True)
        columns = max(map(len, rows))
        # Wide tables keep the leftmost identifying cell next to each group of values.
        max_columns = max(2, width // 110)
        if columns <= max_columns:
            groups = [list(range(columns))]
        else:
            groups = [[0, *range(start, min(columns, start + max_columns - 1))]
                      for start in range(1, columns, max_columns - 1)]
        headers = tb.get("headers") or []
        for group in groups:
            if len(groups) > 1:
                paragraph(f"首列 · 第 {group[1] + 1}–{group[-1] + 1} 列", 15, MUTE)
            cell_width = width / len(group)
            for row_index in range(len(rows)):
                cells = display_cells(tb, row_index)
                flags = headers[row_index] if row_index < len(headers) else []
                is_header = bool(flags) and all(flags)
                blocks = [measure(probe, str(cells[col]) if col < len(cells) else "",
                                  F(16, is_header), cell_width - 20) for col in group]
                row_h = max(block.height for block in blocks) + 14
                items.append(("row", y, blocks, cell_width, is_header, row_h, row_index))
                y += row_h
    total_rows = sum(len(t["rows"]) for t in tables)
    hidden_rows = sum(len(t["rows"]) for t in source_tables) - total_rows
    y += 14
    paragraph(f"表格：{len(tables)} 张 · {total_rows} 行 · 有效单元格完整显示", 15, MUTE)
    if hidden_rows:
        paragraph(f"已收起空字段及空分类 {hidden_rows} 行（含 {len(source_tables)-len(tables)} 张空表）；空白不代表数值为0。", 15, MUTE)
    paragraph("原文：" + value["url"], 14, MUTE)

    def draw(dr, img):
        _hud_head(dr, img, "Wiki 档案", "HELLDIVERS WIKI · ZH")
        for kind, top, *args in items:
            if kind == "text":
                block, color = args
                block.draw(dr, PAD, top, color)
            elif kind == "thumb":
                img.paste(args[0], (PAD, top))
            else:
                blocks, cw, header, height, row_index = args
                if header or row_index % 2:
                    dr.rectangle((PAD, top, W - PAD, top + height), fill=CARD2 if header else CARD)
                dr.line([(PAD, top), (W - PAD, top)], fill=LINE)
                for col, block in enumerate(blocks):
                    block.draw(dr, PAD + col * cw + 10, top + 7, GOLD if header else TEXT)
        return y

    out = os.path.join(directory, f"wiki_{digest[:16]}_long.png")
    caption = f"Wiki · helldivers.wiki.gg 中文站 · 页面版本 #{value.get('rev', '0')}"
    with card_lock(out):
        return _render_long_cached(out, out + ".meta", digest, draw, y, caption)
