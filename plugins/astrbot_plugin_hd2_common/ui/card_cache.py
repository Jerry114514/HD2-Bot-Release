"""Bound disk usage of generated PNG cards in the plugin's own cache."""
import json
import os
from pathlib import Path
import re
import threading
import time

from ..paths import plugin_cache_dir


MAX_CARDS = 128
MAX_BYTES = 128 * 1024 * 1024
DELIVERY_GRACE = 15 * 60
SWEEP_INTERVAL = 60
_card_name = re.compile(r"_[0-9a-f]{16}(?:_long)?\.png\.meta$")
_sweep_after = {}
_guard = threading.Lock()


def _owns_pair(meta, png):
    """Recognize both card manifest formats without following stored paths."""
    try:
        record = json.loads(meta.read_text(encoding="utf-8"))
        if not isinstance(record, dict):
            return False
        pages = record.get("pages")
        if isinstance(pages, list) and len(pages) == 1 and isinstance(pages[0], str):
            return Path(pages[0]).name == png.name
        digest = record.get("digest", "")
        return (isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest)
                and png.name == f"wiki_{digest[:16]}_long.png")
    except (OSError, ValueError):
        return False


def _trim(directory, current, now):
    entries = []
    for meta in directory.glob("*.png.meta"):
        if not _card_name.search(meta.name):
            continue
        png = meta.with_suffix("")
        try:
            if meta.is_symlink() or png.is_symlink() or not meta.is_file() or not png.is_file():
                continue
            info = meta.stat()
            entries.append((info.st_mtime, png.stat().st_size + info.st_size, meta, png))
        except OSError:
            continue

    # Account for the card about to be written on a cache miss.
    kept = 0 if current.exists() else 1
    size = 0
    for touched, pair_size, meta, png in sorted(entries, key=lambda entry: entry[0], reverse=True):
        if (meta == current or now - touched < DELIVERY_GRACE
                or (kept < MAX_CARDS and size + pair_size <= MAX_BYTES)):
            kept += 1
            size += pair_size
        elif _owns_pair(meta, png):
            try:
                png.unlink()
                meta.unlink()
            except OSError:
                continue


def protect_card(out_path):
    """Give the adapter time to upload a returned file, then retire older cards."""
    png = Path(out_path).absolute()
    directory = png.parent
    plugin = directory.parent.name
    if (directory.name != "cache" or not plugin.startswith("astrbot_plugin_hd2_")
            or directory != plugin_cache_dir(plugin).absolute()):
        return  # A caller-provided export directory belongs to its owner.
    from ..diagnostics import _process_lock

    meta = png.with_suffix(".png.meta")
    try:
        # The console and AstrBot may use the same cache from different processes.
        with _guard, _process_lock(directory / ".hd2-cards"):
            if meta.is_file() and not meta.is_symlink():
                os.utime(meta, None)
            tick = time.monotonic()
            if tick >= _sweep_after.get(directory, 0):
                _trim(directory, meta, time.time())
                _sweep_after[directory] = tick + SWEEP_INTERVAL
    except OSError:
        pass  # Housekeeping must not prevent delivery of an otherwise usable card.
