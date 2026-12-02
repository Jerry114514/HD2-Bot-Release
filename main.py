# -*- coding: utf-8 -*-
"""HD2 战况机器人 · AstrBot 插件市场安装入口。

套件在本模块注册回调。子系统提供共享实现，也可独立安装。
默认配置位于 data/plugin_data/astrbot_plugin_hd2_suite/config.json，
可用 HD2_CONFIG 显式指定配置文件。
"""
from importlib import import_module
from pathlib import Path
import sys

_ROOT = Path(__file__).resolve().parent
_prefix = f"{__package__}." if __package__ else ""
_release_modules = import_module(_prefix + "suite_modules").release_local_modules
_release_modules(_ROOT)
_suite_paths = (str(_ROOT), str(_ROOT / "plugins"))
_previous_paths = {path: sys.path.count(path) for path in _suite_paths}
for _path in _suite_paths:
    if _path not in sys.path:
        sys.path.insert(0, _path)


def _component(name):
    return import_module(f"{_prefix}plugins.astrbot_plugin_hd2_{name}.main")


from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star

from astrbot_plugin_hd2_common.runtime import request_scope

Hd2BtkPlugin = _component("btk").Hd2BtkPlugin
Hd2DemolitionPlugin = _component("demolition").Hd2DemolitionPlugin
Hd2GuardPlugin = _component("guard").Hd2GuardPlugin
Hd2LookupPlugin = _component("lookup").Hd2LookupPlugin
Hd2MonitorPlugin = _component("monitor").Hd2MonitorPlugin
Hd2PlanetInfoPlugin = _component("planet_info").Hd2PlanetInfoPlugin
Hd2RollPlugin = _component("roll").Hd2RollPlugin
Hd2VariantQueryPlugin = _component("variant_query").Hd2VariantQueryPlugin
Hd2WarReportPlugin = _component("war_report").Hd2WarReportPlugin
Hd2WelcomePlugin = _component("welcome").Hd2WelcomePlugin
_wiki_module = _component("wiki")
Hd2WikiPlugin = _wiki_module.Hd2WikiPlugin

__all__ = ["Hd2SuitePlugin"]


class Hd2SuitePlugin(Star):
    """HD2 全家桶：战报/指令/战线/DSS/战役/星球/变种/Wiki/测伤/配装/帮助/欢迎/防护/埋点。"""

    def __init__(self, context: Context):
        super().__init__(context)
        self._war = Hd2WarReportPlugin(context)
        self._planet = Hd2PlanetInfoPlugin(context)
        self._variant = Hd2VariantQueryPlugin(context)
        self._wiki = Hd2WikiPlugin(context)
        self._roll = Hd2RollPlugin(context)
        self._btk = Hd2BtkPlugin(context)
        self._demolition = Hd2DemolitionPlugin(context)
        self._lookup = Hd2LookupPlugin(context)
        self._guard = Hd2GuardPlugin(context)
        self._monitor = Hd2MonitorPlugin(context)
        self._welcome = Hd2WelcomePlugin(context)

    async def initialize(self):
        await self._war.initialize()

    async def terminate(self):
        for sub, attr in ((self._war, "terminate"), (self._wiki, "terminate")):
            try:
                await getattr(sub, attr)()
            except Exception as error:
                logger.warning(f"[HD2] 子系统 terminate 异常：{type(error).__name__}: {error}")

        _release_modules(_ROOT)
        for path, before in _previous_paths.items():
            while sys.path.count(path) > before:
                sys.path.remove(path)

    # ── 优先级 1100：命令日志埋点（先于一切） ──
    @filter.event_message_type(filter.EventMessageType.ALL, priority=1100)
    async def suite_monitor(self, event):
        await self._monitor.monitor(event)

    # ── 优先级 1000：非指令拦截 / 平台白名单 ──
    @filter.event_message_type(filter.EventMessageType.ALL, priority=1000)
    async def suite_guard(self, event):
        await self._guard.guard(event)

    # ── 优先级 100：/帮助 作战手册 ──
    @filter.event_message_type(filter.EventMessageType.ALL, priority=100)
    @request_scope
    async def suite_lookup(self, event: AstrMessageEvent):
        async for reply in self._lookup.keyword_trigger(event):
            yield reply

    # ── 默认优先级：各战况子系统（原始注册顺序：btk/roll/variant/war/wiki/planet） ──
    @filter.event_message_type(filter.EventMessageType.ALL)
    @request_scope
    async def suite_btk(self, event: AstrMessageEvent):
        async for reply in self._btk.keyword_trigger(event):
            yield reply

    @filter.event_message_type(filter.EventMessageType.ALL)
    @request_scope
    async def suite_demolition(self, event: AstrMessageEvent):
        async for reply in self._demolition.keyword_trigger(event):
            yield reply

    @filter.event_message_type(filter.EventMessageType.ALL)
    @request_scope
    async def suite_roll(self, event: AstrMessageEvent):
        async for reply in self._roll.keyword_trigger(event):
            yield reply

    @filter.event_message_type(filter.EventMessageType.ALL)
    @request_scope
    async def suite_variant(self, event: AstrMessageEvent):
        async for reply in self._variant.keyword_trigger(event):
            yield reply

    @filter.event_message_type(filter.EventMessageType.ALL)
    @request_scope
    async def suite_war_report(self, event: AstrMessageEvent):
        async for reply in self._war.keyword_trigger(event):
            yield reply

    @filter.event_message_type(filter.EventMessageType.ALL)
    @request_scope
    async def suite_wiki(self, event: AstrMessageEvent):
        async for reply in self._wiki.keyword_trigger(event):
            yield reply

    @filter.on_llm_request()
    async def suite_wiki_chat_request(self, event, req):
        await self._wiki.ground_chat_with_wiki(event, req)

    @filter.on_llm_response()
    async def suite_wiki_chat_response(self, event, response):
        await self._wiki.polish_chat_response(event, response)

    @filter.llm_tool(name=_wiki_module.WIKI_LOOKUP_TOOL)
    async def suite_wiki_chat_lookup(self, event, query: str):
        """查询《绝地潜兵2》中文 Wiki，核实装备、敌人、机制或背景资料。

        Args:
            query(string): 要查询的 Wiki 主题或明确词条名
        """
        return await self._wiki.wiki_chat_lookup(event, query)

    @_wiki_module.wiki_button_handler
    @request_scope
    async def suite_wiki_button(self, event: AstrMessageEvent):
        async for reply in self._wiki.on_button_action(event):
            yield reply

    @filter.event_message_type(filter.EventMessageType.ALL)
    @request_scope
    async def suite_planet(self, event: AstrMessageEvent):
        async for reply in self._planet.keyword_trigger(event):
            yield reply

    # ── 群消息：进群欢迎 ──
    @filter.event_message_type(filter.EventMessageType.GROUP_MESSAGE)
    async def suite_welcome(self, event: AstrMessageEvent):
        async for reply in self._welcome.on_group_message(event):
            yield reply
