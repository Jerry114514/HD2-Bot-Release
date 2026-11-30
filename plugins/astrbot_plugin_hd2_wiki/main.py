"""Wiki queries retain their text result when optional image dependencies are unavailable."""
import os
import sys
import asyncio
import time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from astrbot.api import logger
from astrbot.api.event import filter
from astrbot.api.star import Star
try:
    from astrbot.api.message_components import ActionRow, Button
except ImportError:  # AstrBot 4.29.3 supports numbered text replies.
    ActionRow = Button = None
from astrbot_plugin_hd2_common.commands import parse_event
from astrbot_plugin_hd2_common import errors
from astrbot_plugin_hd2_common.data import setting
from astrbot_plugin_hd2_common.runtime import wiki_blocking, singleflight, text_reply, request_scope
from astrbot_plugin_hd2_common.diagnostics import hd2_log
from astrbot_plugin_hd2_wiki.wiki_data import wiki_lookup, format_text, catalogue, RULE_VERSION
from astrbot_plugin_hd2_wiki.chat_context import (
    WIKI_LOOKUP_TOOL, build_wiki_context, chat_search_text, polish_chat_reply, render_chat_reference,
    render_reply_policy, render_tool_result, reply_limit, should_ground,
)
from astrbot_plugin_hd2_common.search import normalize
from astrbot_plugin_hd2_common.choices import choices, PAGE_SIZE, TTL, OFFICIAL, quote_diagnostics
from astrbot_plugin_hd2_common.menu_receipts import capture_menu_receipts

GROUP_PLATFORMS = {"aiocqhttp": "napcat", "qq_official": "qq_official", "qq_official_webhook": "qq_official"}


def _button_allowed(event):
    """Enforce adapter and group guard checks on button interactions."""
    adapter = str(getattr(event, "unified_msg_origin", "")).split(":", 1)[0]
    selected = setting("bot", "platform_id", default="")
    if selected and adapter != selected:
        return False
    groups = {str(g) for g in setting("bot", "groups", default=[])}
    if not groups:
        return True
    platform_name = event.get_platform_name()
    group_platform = GROUP_PLATFORMS.get(platform_name)
    selected_platform = setting("bot", "platform", default="napcat")
    applies = group_platform is None or group_platform == selected_platform or (
        group_platform == "napcat" and selected_platform in ("snowluma", "onebot"))
    if applies and str(getattr(getattr(event, "message_obj", None), "group_id", "")) not in groups:
        return False
    return True


def _tag_menu_text(text, tag):
    """Keep the quote identifier on a separate line so a mobile code block fits."""
    body, fence, tail = text.rpartition("\n```")
    marker = f"〔菜单 {tag}〕"
    return f"{body}\n{marker}{fence}{tail}" if fence else f"{text}\n{marker}"


def _build_menu_buttons(menu):
    """Build portable QQ inline keyboard rows for one candidate page."""
    if ActionRow is None or Button is None or not hasattr(Button, "CallbackAction"):
        return []
    candidates = (menu.value or {}).get("candidates") or []
    if not candidates:
        return []
    start = menu.page * PAGE_SIZE
    end = min(start + PAGE_SIZE, len(candidates))
    page_count = max(1, (len(candidates) + PAGE_SIZE - 1) // PAGE_SIZE)
    owner_id = menu.key[3] if menu.key and len(menu.key) >= 4 else ""
    number_buttons = [
        Button(
            id=f"hd2_wiki:sel:{menu.tag}:{idx}",
            label=str(idx),
            action=Button.CallbackAction(
                data={"kind": "select", "tag": menu.tag, "index": idx - 1, "owner": owner_id}
            ),
            style=Button.Style.PRIMARY,
        )
        for idx in range(start + 1, end + 1)
    ]
    rows = [
        ActionRow(buttons=number_buttons[offset:offset + 5], action_timeout=TTL)
        for offset in range(0, len(number_buttons), 5)
    ]
    nav = []
    if page_count > 1:
        if menu.page > 0:
            nav.append(Button(
                id=f"hd2_wiki:page:{menu.tag}:prev",
                label="上页",
                action=Button.CallbackAction(
                    data={"kind": "page", "tag": menu.tag, "page": menu.page - 1, "owner": owner_id}
                ),
                style=Button.Style.DEFAULT,
            ))
        if end < len(candidates):
            nav.append(Button(
                id=f"hd2_wiki:page:{menu.tag}:next",
                label="下页",
                action=Button.CallbackAction(
                    data={"kind": "page", "tag": menu.tag, "page": menu.page + 1, "owner": owner_id}
                ),
                style=Button.Style.DEFAULT,
            ))
    nav.append(Button(id=f"hd2_wiki:cancel:{menu.tag}", label="取消",
                      action=Button.CallbackAction(data={"kind": "cancel", "tag": menu.tag,
                                                         "owner": owner_id})))
    rows.append(ActionRow(buttons=nav, action_timeout=TTL))
    return rows


def wiki_button_handler(fn):
    """Register an interaction handler on SDKs that support inline buttons."""
    register = getattr(filter, "button_action", None)
    return register()(fn) if register is not None else fn


def render(keyword, value):
    from astrbot_plugin_hd2_wiki.wiki_card import render_wiki_card
    return render_wiki_card(keyword, data=value)


class _LocalTempTextPart:
    """离线环境（无 AstrBot）下与 ``TextPart.mark_as_temp`` 等价的最小内容块。"""

    type = "text"

    def __init__(self, text):
        self.text = text
        self._no_save = True

    def mark_as_temp(self):
        return self

    def model_dump_for_context(self):
        return {"type": "text", "text": self.text, "_no_save": True}


def _temp_text_part(text):
    """构造只发给模型、不写入会话历史的文本块（`_no_save` 由框架过滤）。"""
    try:
        from astrbot.core.agent.message import TextPart
    except Exception:
        return _LocalTempTextPart(text)
    part = TextPart(text=str(text))
    marker = getattr(part, "mark_as_temp", None) or getattr(part, "make_as_temp", None)
    if callable(marker):
        marker()
    else:
        part._no_save = True
    return part


def _append_temp_context(req, text):
    """把一次性上下文追加到用户消息尾部，保持系统提示词稳定、可缓存。"""
    parts = getattr(req, "extra_user_content_parts", None)
    if parts is None:
        try:
            parts = []
            req.extra_user_content_parts = parts
        except Exception:
            return False
    parts.append(_temp_text_part(text))
    return True


class Hd2WikiPlugin(Star):
    async def terminate(self):
        choices.clear()

    def _chat_deadline(self, default=5.5):
        try:
            timeout = float(setting("chat", "wiki_timeout_seconds", default=default))
        except (TypeError, ValueError):
            timeout = default
        return time.monotonic() + max(1.0, min(12.0, timeout))

    def _ensure_wiki_tool(self, req):
        """Keep the managed wiki tool visible even after plugin tool filtering."""
        try:
            manager = self.context.get_llm_tool_manager()
            tool = manager.get_func(WIKI_LOOKUP_TOOL)
            if tool is None:
                return
            if getattr(req, "func_tool", None) is None:
                from astrbot.api import ToolSet
                req.func_tool = ToolSet()
            req.func_tool.add_tool(tool)
        except Exception:
            pass

    def _direct_quote_text(self, event):
        try:
            for message in event.get_messages():
                if type(message).__name__ == "Reply":
                    return str(getattr(message, "message_str", "") or "")
        except Exception:
            pass
        return ""

    @filter.on_llm_request()
    async def ground_chat_with_wiki(self, event, req):
        """Inject bounded wiki evidence into ordinary role-play chat."""
        try:
            if parse_event(event) or getattr(event, "_hd2_choice", None) is not None:
                return
            if event.get_extra("_hd2_chat_policy_done"):
                return
            current_message = str(getattr(req, "prompt", None) or getattr(event, "message_str", "") or "").strip()
            message = chat_search_text(
                current_message,
                getattr(req, "extra_user_content_parts", ()) or (),
                self._direct_quote_text(event),
            )
            try:
                reply_chars = int(setting("chat", "max_reply_chars", default=180))
            except (TypeError, ValueError):
                reply_chars = 180
            _append_temp_context(req, render_reply_policy(current_message, reply_chars))
            event.set_extra("_hd2_chat_policy_done", True)
            self._ensure_wiki_tool(req)
            if not setting("chat", "wiki_grounding", default=True):
                return
            if event.get_extra("_hd2_wiki_grounding_done"):
                return
            if not should_ground(message):
                return
            event.set_extra("_hd2_wiki_grounding_done", True)
            deadline = self._chat_deadline()
            try:
                max_chars = int(setting("chat", "wiki_context_chars", default=2600))
            except (TypeError, ValueError):
                max_chars = 2600
            value = await asyncio.wait_for(
                wiki_blocking(build_wiki_context, message, deadline=deadline,
                              max_chars=max(800, min(6000, max_chars))),
                timeout=max(1.1, deadline - time.monotonic() + 0.5),
            )
            reference = render_chat_reference(value)
            _append_temp_context(req, reference)
            hd2_log("generated", plugin="chat_grounding", source=value.get("source"),
                    output_mode="prompt", search={"status": value.get("status"),
                    "terms": value.get("terms"), "pages": [p.get("title") for p in value.get("pages", [])],
                    "elapsed_ms": value.get("elapsed_ms")})
        except Exception as error:
            try:
                fallback = {
                    "status": "unavailable",
                    "source": "https://helldivers.wiki.gg/zh",
                    "query": str(getattr(req, "prompt", "") or ""),
                    "pages": [], "candidates": [],
                    "warnings": [type(error).__name__],
                }
                _append_temp_context(req, render_chat_reference(fallback))
            except Exception:
                pass
            hd2_log("failed", plugin="chat_grounding", detail=type(error).__name__,
                    search={"status": "unavailable"})

    @filter.on_llm_response()
    async def polish_chat_response(self, event, response):
        """Apply lossless cleanup to chat replies without truncating content."""
        if parse_event(event) or getattr(event, "_hd2_choice", None) is not None:
            return
        original = getattr(response, "completion_text", None)
        if not isinstance(original, str) or not original.strip():
            return
        try:
            configured = int(setting("chat", "max_reply_chars", default=180))
        except (TypeError, ValueError):
            configured = 180
        limit = reply_limit(getattr(event, "message_str", "") or "", configured)
        polished = polish_chat_reply(original, limit)
        if polished != original:
            response.completion_text = polished
            hd2_log("generated", plugin="chat_cleanup", output_mode="response",
                    detail={"before": len(original), "after": len(polished),
                            "budget": limit, "content_truncated": False})

    @filter.llm_tool(name=WIKI_LOOKUP_TOOL)
    async def wiki_chat_lookup(self, event, query: str):
        """查询《绝地潜兵2》中文 Wiki。用于核实武器、战备、敌人、机制、背景和专有名词；不要用它查询实时战况。

        Args:
            query(string): 要查询的 Wiki 主题或明确词条名
        """
        deadline = self._chat_deadline(default=9.0)
        try:
            value = await asyncio.wait_for(
                wiki_blocking(build_wiki_context, query, deadline=deadline, max_chars=4200),
                timeout=max(1.1, deadline - time.monotonic() + 0.5),
            )
        except Exception as error:
            value = {
                "status": "unavailable", "source": "https://helldivers.wiki.gg/zh",
                "query": str(query or ""), "pages": [], "candidates": [],
                "warnings": [type(error).__name__], "terms": [],
            }
        hd2_log("generated", plugin="chat_grounding_tool", source=value.get("source"),
                output_mode="tool", search={"query": str(query or "")[:160],
                "status": value.get("status"), "pages": [p.get("title") for p in value.get("pages", [])],
                "elapsed_ms": value.get("elapsed_ms")})
        return render_tool_result(value)

    async def _menu(self, event, menu, value=None):
        fresh = value is not None
        if fresh and not choices.prepare(menu, value):
            return
        if not choices.current(menu):
            return
        try:
            is_official = event.get_platform_name() in OFFICIAL
            rows = _build_menu_buttons(menu) if is_official and not menu.plain else []
            prompt = format_text(menu.value, choice_page=menu.page, official=is_official,
                                 markdown=bool(rows), compact=True)
            if is_official:
                prompt = _tag_menu_text(prompt, menu.tag)
            prompt += "\n直接回复编号，或回复“取消”。"
            if rows:
                result = event.plain_result(prompt).use_t2i(False).use_markdown(True)
                result.chain.extend(rows)
            else:
                result = text_reply(event, prompt)
            with capture_menu_receipts(event, result) as receipts:
                yield result
            # Code after yield runs only after the framework sends the prompt.
            # A stopped hook or failed send must not leave an invisible menu.
            if getattr(event, "_has_send_oper", True):
                choices.activate(menu, refresh=fresh)
                choices.bind(menu, receipts, tag=menu.tag if receipts.sent and is_official else None)
                hd2_log("generated", plugin="wiki_choice", detail=f"receipts={len(receipts)}; sent={receipts.sent}",
                        platform=event.get_platform_name())
        finally:
            if menu.state == "publishing":
                choices.discard(menu)

    async def _send_interaction_images(self, event, images):
        """QQ 4.29.4 ignores Image components on clicks. Reply with the click's event ID."""
        source = event.message_obj.raw_message
        event_id = getattr(source, "event_id", None)
        upload = getattr(event, "upload_group_and_c2c_media", None)
        if not event_id or not callable(upload):
            return False
        scene = getattr(source, "scene", "")
        if scene == "group" and getattr(source, "group_openid", None):
            recipient = {"group_openid": source.group_openid}
            post = event.bot.api.post_group_message
        elif scene == "c2c" and getattr(source, "user_openid", None):
            recipient = {"openid": source.user_openid}
            post = event.bot.api.post_c2c_message
        else:
            return False
        paths = images if isinstance(images, (list, tuple)) else [images]
        try:
            for seq, path in enumerate(paths, 1):
                media = await upload(str(path), file_type=1, srv_send_msg=False, **recipient)
                receipt = await post(**recipient, event_id=event_id, msg_seq=seq, msg_type=7,
                                     media={"file_info": media["file_info"]})
                if not receipt:
                    return False
        except Exception as error:
            logger.warning(f"[HD2] Wiki 按钮被动回复图片失败，改发词条正文：{type(error).__name__}")
            return False
        return True

    async def _lookup_and_reply(self, event, keyword, plain, menu=None, selected=None, owns_menu=False):
        try:
            deadline = time.monotonic() + 20
            key = ("wiki", normalize(keyword), plain, catalogue()["version"], RULE_VERSION,
                   (selected.get("pageid"), selected["title"]) if selected is not None else None)
            options = {"selected": selected} if selected is not None else {}
            value = await asyncio.wait_for(singleflight(key, lambda: wiki_blocking(
                wiki_lookup, keyword, include_tables=not plain, deadline=deadline, **options)), timeout=20)
            if menu is not None and not choices.current(menu):
                return  # A newer command or ordinary message superseded this lookup.
            if menu is not None and value.get("candidates"):
                async for result in self._menu(event, menu, value):
                    yield result
                hd2_log("generated", plugin="wiki", source=value["url"], output_mode="text",
                        search={"status": value["status"], "candidate_count": len(value["candidates"]),
                                **value.get("diagnostics", {})})
                return
            images = None
            is_official = event.get_platform_name() in OFFICIAL
            if not plain and value["status"] in ("resolved", "ok") and time.monotonic() < deadline:
                # 全量渲染（含全部表格/行/完整单元格）耗时随页面大小增长，
                # 给渲染阶段独立的 60s 预算，不再复用抓取阶段的剩余 deadline
                render_deadline = time.monotonic() + 60
                try:
                    images = await asyncio.wait_for(wiki_blocking(render, keyword, {**value, "deadline": render_deadline}),
                                                    timeout=60)
                except Exception as error:
                    logger.warning(f"[HD2] Wiki图片不可用：{type(error).__name__}")
            text = format_text(value)
            if menu is not None and not choices.current(menu):
                return
            if selected is not None and value["status"] == "unavailable":
                choices.activate(menu)
                text += "\n候选仍在有效期内时，可以重新回复编号。"
            elif owns_menu:
                choices.discard(menu)

            is_official_interaction = (
                is_official
                and getattr(event, "get_button_interaction", lambda: None)() is not None
            )
            delivered_mode = "text"
            if images:
                if is_official_interaction:
                    if await self._send_interaction_images(event, images):
                        delivered_mode = "image"
                    else:
                        yield text_reply(event, text)
                else:
                    for image in images if isinstance(images, list) else [images]:
                        yield event.image_result(image)
                    delivered_mode = "image"
            else:
                yield text_reply(event, text)
            hd2_log("generated", plugin="wiki", group=getattr(event.message_obj, "group_id", ""),
                    source=value["url"], data_version=str(value["rev"]),
                    user=event.get_sender_id(), platform=getattr(event, "unified_msg_origin", ""),
                    output_mode=delivered_mode, search={"status": value["status"],
                    "revision": value["rev"], "table_status": value.get("table_status"),
                    "candidate_count": len(value.get("candidates", [])), "complete": value.get("search_complete"),
                    "warnings": value.get("warnings", []), **value.get("diagnostics", {})})
        except Exception as error:
            if menu is not None and not choices.current(menu):
                return
            if selected is not None:
                choices.activate(menu)
            elif owns_menu:
                choices.discard(menu)
            hd2_log("failed", plugin="wiki", detail=type(error).__name__, search={"status": "unavailable", "complete": False})
            if isinstance(error, TimeoutError):
                yield text_reply(event, "⚠️ Wiki 查询超时，尚不能判断是否存在该词条。\n💡 稍后重试；或加 t 请求纯文本结果。")
            else:
                yield text_reply(event, errors.friendly("wiki", error))

    async def _handle_action(self, event, action):
        menu = action.menu
        if action.kind == "duplicate":
            return
        errors_map = {
            "quote_unknown": "无法确认你引用的候选菜单。请重新发送 /wiki 关键词；若仍无法引用，可不引用消息，直接 @机器人 回复编号。",
            "quote_owner": "这是其他人的 Wiki 候选菜单，请先发送 /wiki 关键词，获取自己的候选。",
            "quote_expired": "你引用的 Wiki 候选菜单已失效，请重新发送 /wiki 关键词，或引用你最新的有效候选菜单。",
            "quote_page": "你引用/点击的是旧一页候选，请使用最新显示的那一页。",
            "button_expired": "该 Wiki 候选菜单已失效，请重新发送 /wiki 关键词。",
        }
        if action.kind in errors_map:
            hd2_log("failed", plugin="wiki_choice", detail=f"{action.kind}: {quote_diagnostics(event)}")
            yield text_reply(event, errors_map[action.kind])
            return
        if action.kind == "cancelled":
            yield text_reply(event, "已取消本次 Wiki 选择。")
            return
        if not choices.current(menu):
            return
        if action.kind == "page":
            async for result in self._menu(event, menu):
                yield result
            return
        if action.kind in ("busy", "range", "boundary"):
            start = menu.page * PAGE_SIZE + 1
            end = min(start + PAGE_SIZE - 1, len(menu.value["candidates"])) if menu.value else 0
            text = {"busy": "正在查询，请稍候。", "range": f"本页请选择 {start}–{end}，或回复“下一页”/“上一页”。",
                    "boundary": "已到候选列表边界，可选择本页编号或回复“取消”。"}[action.kind]
            yield text_reply(event, text)
            return
        selected = menu.value["candidates"][action.index]
        async for result in self._lookup_and_reply(
            event, selected["title"], menu.plain, menu=menu, selected=selected, owns_menu=True
        ):
            yield result

    @wiki_button_handler
    @request_scope
    async def on_button_action(self, event):
        interaction = event.get_button_interaction() if hasattr(event, "get_button_interaction") else None
        if interaction is None or not str(getattr(interaction, "action_id", "") or "").startswith("hd2_wiki:"):
            return
        if not _button_allowed(event):
            event.stop_event()
            return
        action = choices.handle_button(event, getattr(interaction, "data", None))
        menu = action.menu
        try:
            async for result in self._handle_action(event, action):
                yield result
        finally:
            if action.kind in ("select", "page") and menu is not None and menu.state in ("loading", "publishing"):
                choices.discard(menu)
            event.stop_event()

    @filter.event_message_type(filter.EventMessageType.ALL)
    @request_scope
    async def keyword_trigger(self, event):
        parsed = parse_event(event)
        action = getattr(event, "_hd2_choice", None)
        if action is None and (not parsed or parsed[0] != "wiki"):
            return
        menu = None
        owns_menu = False
        try:
            if action is not None:
                menu = action.menu
                owns_menu = action.kind in ("page", "select")
                async for result in self._handle_action(event, action):
                    yield result
                return
            _, keyword, plain = parsed
            if not keyword:
                yield text_reply(event, "用法：/wiki 关键词")
                return
            if getattr(event, "_hd2_choices_allowed", False):
                menu = choices.begin(event, plain)
                owns_menu = True
            async for result in self._lookup_and_reply(
                event, keyword, plain, menu=menu, selected=None, owns_menu=owns_menu
            ):
                yield result
        finally:
            if owns_menu and menu is not None and menu.state in ("loading", "publishing"):
                choices.discard(menu)
            event.stop_event()
