"""出图与分页合图（从 report_card 下沉，供所有插件共用）。

- :func:`save_pages`：超长画布按安静行均衡切段，自左向右合并为单张宽图。
- :func:`render_cached`：按 digest 复用成品，未命中则用 ``draw_fn`` 重绘。
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import tempfile
import threading
import weakref
from contextlib import contextmanager
from datetime import datetime

from PIL import Image, ImageDraw

from astrbot_plugin_hd2_common.ui.tokens import BG, DIM, F, GOLD, LINE, LINE2, MUTE, PAD, TEXT, W
from .card_cache import protect_card

_render_locks = weakref.WeakValueDictionary()
_render_lock_guard = threading.Lock()


@contextmanager
def card_lock(out_path):
    key = os.path.abspath(out_path)
    with _render_lock_guard:
        lock = _render_locks.setdefault(key, threading.Lock())
    with lock:
        protect_card(key)
        yield


def _doc_meta(document) -> dict:
    return (document or {}).get("_hd2") or {}


def _quiet_columns(img, height, column_height):
    width = img.width
    n_pages = max(1, math.ceil(height / max(1, column_height)))
    ideal = math.ceil(height / n_pages)
    spans, start = [], 0
    while start < height:
        end = min(height, start + ideal)
        if end < height:
            for row in range(end, max(start + ideal // 2, end - 100), -1):
                band = img.crop((PAD + 20, row, width - PAD - 20, row + 2)).convert("L")
                if band.point(lambda p: 255 if p > 100 else 0).getbbox() is None:
                    end = row
                    break
        spans.append((start, end))
        start = end
    min_span = max(120, ideal // 8)
    merged = [spans[0]]
    for s, e in spans[1:]:
        if e - s < min_span:
            ps, _pe = merged[-1]
            merged[-1] = (ps, e)
        else:
            merged.append((s, e))
    return [(start, end, None) for start, end in merged]


def compose_pages(img, height, document=None, page_info=None, caption=None,
                  max_area=None, column_height=2100, static=False, columns=None):
    """合并连续分栏。可按内容指定每栏的起止行和需要在栏首重复的表头范围。"""
    width = img.width
    spans = columns or _quiet_columns(img, height, column_height)
    doc = document or {}
    quality = " · 缓存/数据陈旧" if _doc_meta(doc).get("stale") else ""
    ts = str(doc.get("fetchedAt") or "")[:16].replace("T", " ")
    n = len(spans)

    GUTTER, LABEL_H, FOOT_H = 24, (56 if n > 1 else 0), 44
    col_h = max(e - s + (head[1] - head[0] if head else 0) for s, e, head in spans)
    total_w = n * width + (n - 1) * GUTTER
    total_h = LABEL_H + col_h + FOOT_H
    if total_w * total_h > (max_area or 34_000_000):
        raise ValueError("内容过长，请使用文字查询或原文链接")
    canvas = Image.new("RGB", (total_w, total_h), BG)
    dr = ImageDraw.Draw(canvas)
    for i, (s, e, head) in enumerate(spans):
        x = i * (width + GUTTER)
        if n > 1:
            if i:
                gx = x - GUTTER // 2
                dr.rectangle([gx - 1, 0, gx + 1, total_h - FOOT_H], fill=LINE)
            prefix = f"{page_info[2]} " if (page_info and len(page_info) >= 3) else ""
            dr.text((x + PAD, 14), f"{prefix}分区 {i + 1}/{n}", font=F(18, True), fill=GOLD)
            dr.line([(x, LABEL_H - 10), (x + width, LABEL_H - 10)], fill=LINE2)
        top = LABEL_H
        if head:
            canvas.paste(img.crop((0, head[0], width, head[1])), (x, top))
            top += head[1] - head[0]
        canvas.paste(img.crop((0, s, width, e)), (x, top))
    from astrbot_plugin_hd2_common.ui.typography import measure
    details = [caption] if caption else []
    if not static and (ts or quality):
        details.append(("数据快照 " + ts if ts else "数据快照时间未知") + quality)
    if not details:
        details.append("界面生成 " + datetime.now().strftime("%Y-%m-%d %H:%M"))
    if n > 1:
        details.append("各分区自左向右连续阅读")
    brand = "真理部 · MOT"
    brand_font = F(13)
    brand_w = dr.textlength(brand, font=brand_font)
    footer = measure(dr, " · ".join(details), F(14), total_w - 2 * PAD - brand_w - 24)
    extra = max(0, footer.height + 22 - FOOT_H)
    if extra:
        if total_w * (total_h + extra) > (max_area or 34_000_000):
            raise ValueError("内容过长，请使用文字查询或原文链接")
        expanded = Image.new("RGB", (total_w, total_h + extra), BG)
        expanded.paste(canvas)
        canvas, dr = expanded, ImageDraw.Draw(expanded)
    foot_y = total_h - FOOT_H
    dr.line([(0, foot_y), (total_w, foot_y)], fill=LINE)
    footer.draw(dr, PAD, foot_y + 10, DIM)
    dr.text((total_w - PAD, foot_y + 12), brand, font=brand_font, fill=MUTE, anchor="ra")
    return canvas


def save_pages(img, height, out_path, document=None, page_info=None, caption=None,
               max_area=None, png_level=6, column_height=2100, static=False, columns=None):
    """Write a composed card atomically for callers that request a file."""
    canvas = compose_pages(img, height, document, page_info, caption, max_area, column_height, static, columns)
    path = os.path.splitext(out_path)[0] + ".png"
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".card_", dir=os.path.dirname(path) or ".")
    os.close(fd)
    try:
        canvas.save(tmp, format="PNG", compress_level=png_level)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return [path]


def render_cached(out_path, meta_path, rev, draw_fn, page_info=None, column_height=2100,
                  width=W, tall=2600, layout_tag="layout-v6-prose", caption=None, static=False, document=None):
    """按 digest 复用成品图；返回单路径或路径列表。"""
    stem, _ = os.path.splitext(out_path)
    digest = hashlib.sha256(
        (str(rev) + layout_tag + str(width) + str(static) + str(column_height)
         + str((document or {}).get("fetchedAt", "")) + json.dumps(_doc_meta(document), sort_keys=True) + (str(page_info) if page_info else "")
         + (str(caption) if caption else "")).encode()
    ).hexdigest()[:16]
    out_path = stem + "_" + digest + ".png"
    meta_path = out_path + ".meta"
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    with card_lock(out_path):
        try:
            with open(meta_path, encoding="utf-8") as fh:
                paths = json.load(fh)["pages"]
            if paths and all(os.path.isfile(p) for p in paths):
                return paths[0] if len(paths) == 1 else paths
        except (OSError, ValueError, KeyError):
            pass
        img = Image.new("RGB", (width, tall), BG)
        y = draw_fn(ImageDraw.Draw(img), img)
        if y + 20 > tall:
            if y > 60000:
                raise ValueError("内容过长，请使用文字查询或原文链接")
            img = Image.new("RGB", (width, y + 40), BG)
            y = draw_fn(ImageDraw.Draw(img), img)
        paths = save_pages(img, y + 20, out_path, document=document, page_info=page_info,
                           column_height=column_height, caption=caption, static=static)
        from astrbot_plugin_hd2_common import data as _data
        _data.atomic_json(meta_path, {"pages": paths})
        return paths[0] if len(paths) == 1 else paths
