"""API change bulletin."""
import hashlib
import os
from datetime import datetime

from astrbot_plugin_hd2_common import api_watch
from astrbot_plugin_hd2_common import data as shared
from astrbot_plugin_hd2_common.ui.components import table
from astrbot_plugin_hd2_common.ui.layout import Canvas
from astrbot_plugin_hd2_common.ui.tokens import (
    DIM,
    TEXT,
    F,
)
from astrbot_plugin_hd2_war_report.card_data import (
    CACHE_DIR,
    _render_cached,
)

ISSUE_URL = api_watch.ISSUE_URL


def _fetch_issue60():
    active = shared._snapshot.get() or {}
    if "_issue_body" in active:
        return active["_issue_body"]
    return api_watch.fetch_issue60(ttl=api_watch.DEFAULT_CACHE_SECONDS)["body"]


def _parse_issue60(body):
    """解析 Issue #60 正文 → {detected, effect_count, changed, groups}。
    只解析分隔线之前的最新状态（--- 之后是手动重放的版式示例）。"""
    return api_watch.parse_issue60(body)


def render_api_card(out_dir=None):
    """/api 图片卡：主仓 Issue #60 的 API 变动监测。失败返回 None（调用方回退文本）。"""
    out_dir = out_dir or CACHE_DIR
    try:
        os.makedirs(out_dir, exist_ok=True)
        body = _fetch_issue60()
        info = _parse_issue60(body)
        out_path = os.path.join(out_dir, "api_card.png")
        meta_path = out_path + ".meta"
        rev = hashlib.sha256(body.encode("utf-8")).hexdigest()

        def draw(dr, img):
            c = Canvas()
            c.header("API 变动监测", "API CHANGE WATCH")
            groups = info["groups"]
            changed = not info["no_change"]
            message = f"检测到 {len(groups)} 组变更" if changed else "基线一致 · 无新增 / 移除 / 定义变更"
            c.banner(message, "状态", "amber" if changed else "green", font_size=22)
            stamp = info.get("detected") or "未知"
            c.paragraph("检测时间（UTC） " + stamp, F(17), DIM)
            try:
                local = datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone()
                c.paragraph("本地时间 " + local.strftime("%Y-%m-%d %H:%M"), F(17), DIM)
            except ValueError:
                pass
            c.gap(14)
            for group in groups:
                c.paragraph(group["name"], F(22, True), TEXT)
                rows = [(mark, "#" + eid, name) for key, mark in (("added", "新增"), ("removed", "移除"))
                        for eid, name in group[key]]
                table(c, ("变更", "编号", "名称"), rows, (16, 24, 60), aligns=("left", "left", "left"))
            count = info.get("effect_count")
            c.paragraph(f"当前银河效果定义 {count if count is not None else '未知'} 条", F(18), TEXT)
            c.gap(8)
            c.paragraph("官方 API 字段名与类型比对 · 本会话每 60 秒检查一次，内容变化时推送。", F(16), DIM)
            c.paragraph("明细与历史：github.com/Jerry114514/Jerry114514.github.io/issues/60", F(15), DIM)
            picture, height = c.done()
            img.paste(picture)
            return height

        return _render_cached(out_path, meta_path, rev, draw)
    except Exception:
        if os.environ.get("HD2_CARD_DEBUG"):
            import traceback
            traceback.print_exc()
        return None
