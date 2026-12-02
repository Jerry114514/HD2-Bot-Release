"""Commands-only by default; this does not intercept non-message notices."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from astrbot.api.event import filter
from astrbot.api.event import MessageChain
from astrbot_plugin_hd2_common.registration import plugin_bindings
from astrbot_plugin_hd2_common.access import excluded_scope
from astrbot_plugin_hd2_common.commands import command_suggestion, parse_event
from astrbot_plugin_hd2_common.data import setting
from astrbot_plugin_hd2_common.choices import choices, owner

PluginBase, register_handler = plugin_bindings(__package__)


class Hd2GuardPlugin(PluginBase):
    @register_handler(filter.event_message_type(filter.EventMessageType.ALL, priority=1000))
    async def guard(self, event):
        event._hd2_choice = None
        event._hd2_choices_allowed = False
        excluded = excluded_scope(event, setting)
        event._hd2_in_scope = excluded is None
        if excluded:
            had_menu = owner(event) in choices.menus
            choices.cancel(event)
            if excluded == "group" and (parse_event(event) or had_menu):
                # An HD2 prompt outside its configured groups should not fall
                # through to the default model. Other plugin handlers may run.
                suppress = getattr(event, "should_call_llm", None)
                if suppress:
                    suppress(True)
            return
        if getattr(event, "get_button_interaction", lambda: None)() is not None:
            return  # Button handlers validate access. A click is not a new chat message.
        raw = getattr(event.message_obj, "raw_message", None)
        if (event.get_platform_name() == "aiocqhttp" and callable(getattr(raw, "get", None))
                and raw.get("post_type") == "notice"):
            return  # Notice listeners (such as welcome) are not chat commands.
        parsed = parse_event(event)
        event._hd2_choices_allowed = True
        if parsed:
            choices.cancel(event)
        else:
            get_extra = getattr(event, "get_extra", None)
            handlers = get_extra("activated_handlers") if callable(get_extra) else None
            wiki_enabled = handlers is None or any(
                h.handler_module_path.endswith("astrbot_plugin_hd2_wiki.main")
                or getattr(h, "handler_name", "") == "suite_wiki" for h in handlers)
            if wiki_enabled:
                event._hd2_choice = choices.handle(event)
            else:
                choices.cancel(event)
            if event._hd2_choice is not None:
                return
        if not parsed:
            # 关键词检测：像指令的唤醒消息（拼写错误/缺斜杠/官方@唤醒）回复
            # 对应或相近的指令提示并拦截，不再漏进 LLM；普通聊天维持原行为
            hint = command_suggestion(event)
            if hint:
                await event.send(MessageChain().message(hint))
                event.stop_event()
                return
        if setting("bot", "allow_chat", default=False):
            return
        if event.is_wake_up() and not parsed:
            event.stop_event()
