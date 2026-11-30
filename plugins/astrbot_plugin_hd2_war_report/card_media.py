"""Campaign and station artwork and local fallback imagery."""
import hashlib
import os
import urllib.request

from astrbot_plugin_hd2_common import data as shared
from astrbot_plugin_hd2_common.ui.tokens import LINE2, MUTE, F
from astrbot_plugin_hd2_war_report.card_data import (
    CACHE_DIR,
    FETCH_TIMEOUT,
)
from PIL import Image


def _banner_file(rel):
    """Campaign/MO image → local cache; accepts site-relative paths and full URLs."""
    if not rel:
        return None
    source = str(rel).replace("\\", "/")
    name = os.path.basename(source)
    if not name:
        return None
    bundled = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "campaign", name)
    if os.path.isfile(bundled) and os.path.getsize(bundled) > 0:
        return bundled
    if source.startswith(("http://", "https://")):
        cache_name = hashlib.sha256(source.encode()).hexdigest()[:10] + "_" + name
        url = source
    else:
        cache_name = name
        url = shared.site_url(source.lstrip("./"))
    cache_file = os.path.join(CACHE_DIR, "banners", cache_name)
    if os.path.exists(cache_file) and os.path.getsize(cache_file) > 0:
        return cache_file
    try:
        os.makedirs(os.path.dirname(cache_file), exist_ok=True)
        req = urllib.request.Request(url, headers={"User-Agent": "HD2Bot/1.0"})
        with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT) as r:
            blob = r.read()
        if not blob or not blob.startswith((b"\x89PNG", b"\xff\xd8", b"RIFF")):
            raise ValueError("图片响应格式无效")
        with open(cache_file, "wb") as f:
            f.write(blob)
        return cache_file
    except Exception:
        return None


def _campaign_image_file(sources):
    for source in sources or ():
        path = _banner_file(source)
        if path:
            return path
    return None


def _crop_cover(path, size):
    from PIL import ImageOps
    if not path:
        return None
    try:
        return ImageOps.fit(Image.open(path).convert("RGB"), size)
    except Exception:
        return None


def _campaign_placeholder(dr, box, faction):
    x0, y0, x1, y1 = box
    palette = {
        "Terminids": ((55, 48, 12), (24, 20, 10)),
        "Automaton": ((58, 29, 24), (22, 15, 14)),
        "Illuminate": ((45, 26, 61), (20, 15, 29)),
    }.get(faction, ((24, 39, 57), (14, 20, 28)))
    height = max(1, y1 - y0)
    for row in range(height):
        ratio = row / height
        color = tuple(int(start + (end - start) * ratio) for start, end in zip(palette[0], palette[1]))
        dr.line([(x0, y0 + row), (x1, y0 + row)], fill=color)
    for offset in range(-height, x1 - x0, 42):
        left, right = max(0, offset), min(x1 - x0, offset + height)
        dr.line((x0 + left, y1 - (left - offset), x0 + right, y1 - (right - offset)),
                fill=(48, 43, 31), width=2)
    dr.rectangle(box, outline=LINE2)
    dr.text((x0 + 18, y0 + 16), "ARCHIVE IMAGE / SIGNAL LOST", font=F(12), fill=MUTE)
