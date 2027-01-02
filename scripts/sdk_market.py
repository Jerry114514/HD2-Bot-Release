"""Install the local marketplace archive, exercise real SDK callbacks, then hot reload it."""
import argparse
import asyncio
import copy
import importlib.metadata
import json
import os
import socket
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch


ROOT = Path(__file__).resolve().parents[1]
SUITE = "astrbot_plugin_hd2_suite"
DIRECTORY = "HD2-Bot-Release"
MODULE = f"data.plugins.{DIRECTORY}.main"


def install_archive(sandbox):
    """Use git archive attributes, including unstaged runtime changes, without touching the index."""
    def git(*args, env=None):
        return subprocess.check_output(["git", "-C", str(ROOT), *args], env=env)

    objects = sandbox / "objects"
    objects.mkdir()
    existing = git("rev-parse", "--path-format=absolute", "--git-path", "objects").decode().strip()
    env = dict(os.environ, GIT_INDEX_FILE=str(sandbox / "index"), GIT_OBJECT_DIRECTORY=str(objects),
               GIT_ALTERNATE_OBJECT_DIRECTORIES=existing)
    git("read-tree", "HEAD", env=env)
    git("add", "-A", "--", "main.py", "suite_modules.py", "hd2_config.py", "plugins", ".gitattributes", env=env)
    tree = git("write-tree", env=env).decode().strip()
    archive = sandbox / "market.zip"
    git("archive", "--format=zip", "-o", str(archive), tree, env=env)
    return archive


def extract(archive, installed):
    with zipfile.ZipFile(archive) as release:
        release.extractall(installed)


def configure(sandbox):
    os.environ["ASTRBOT_ROOT"] = str(sandbox)
    os.environ["HD2_PLUGIN_DATA_DIR"] = str(sandbox / "data" / "plugin_data")
    os.environ.pop("HD2_PROJECT_DIR", None)
    os.environ.pop("HD2_CONFIG", None)
    target = sandbox / "data" / "plugin_data" / SUITE / "config.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps({
        "bot": {"platform": "snowluma", "platform_id": "selected", "groups": ["1001"], "allow_chat": True},
        "data": {"api_watch_enable": False, "report_warm_enable": False},
    }), encoding="utf-8")
    other = sandbox / "data" / "plugins" / "scope_observer"
    other.mkdir()
    (other / "metadata.yaml").write_text("name: scope_observer\nauthor: test\ndesc: fixture\nversion: 1.0.0\n", encoding="utf-8")
    (other / "main.py").write_text(
        "from astrbot.api.event import filter\nfrom astrbot.api.star import Star\n"
        "class Observer(Star):\n"
        "    @filter.event_message_type(filter.EventMessageType.ALL, priority=-100)\n"
        "    async def observe(self, event):\n"
        "        event.set_extra('other_plugin_ran', True)\n", encoding="utf-8")


async def verify(installed, current_archive, upgrading):
    from astrbot.api.event import filter
    from astrbot.api.message_components import At, Node, Nodes, Plain
    from astrbot.core import sp
    from astrbot.core.config.default import DEFAULT_CONFIG
    from astrbot.core.pipeline.context import PipelineContext, call_event_hook
    from astrbot.core.pipeline.process_stage.stage import ProcessStage
    from astrbot.core.pipeline.respond.stage import RespondStage
    from astrbot.core.pipeline.result_decorate.stage import ResultDecorateStage
    from astrbot.core.pipeline.scheduler import PipelineScheduler
    from astrbot.core.pipeline.waking_check.stage import WakingCheckStage
    from astrbot.core.pipeline.whitelist_check.stage import WhitelistCheckStage
    from astrbot.core.platform.astr_message_event import AstrMessageEvent
    from astrbot.core.platform.astrbot_message import AstrBotMessage, MessageMember
    from astrbot.core.platform.message_type import MessageType
    from astrbot.core.platform.platform_metadata import PlatformMetadata
    from astrbot.core.provider.register import llm_tools
    from astrbot.core.star.star import star_map
    from astrbot.core.star.star_handler import EventType, star_handlers_registry
    from astrbot.core.star.star_manager import PluginManager

    def plain_parts(components):
        # OneBot wraps long text in a forward even when segmented replies are disabled.
        for part in components:
            if isinstance(part, Plain):
                yield part.text
            elif isinstance(part, Node):
                yield from plain_parts(part.content)
            elif isinstance(part, Nodes):
                yield from plain_parts(part.nodes)

    class CaptureEvent(AstrMessageEvent):
        def __init__(self, text, *, private=False, group="1001", adapter="selected", notice=False, mention=False,
                     platform="aiocqhttp"):
            message = AstrBotMessage()
            message.type = MessageType.FRIEND_MESSAGE if private else MessageType.GROUP_MESSAGE
            message.self_id = "999"
            message.sender = MessageMember("15", "offline")
            message.group_id = "" if private else group
            message.message_id = "42"
            message.message_str = text
            message.raw_message = {"post_type": "notice", "notice_type": "group_increase",
                                   "user_id": "123", "group_id": group} if notice else {}
            message.message = ([At(qq=message.self_id)] if mention else []) + [Plain(text)]
            super().__init__(text, message, PlatformMetadata(platform, "offline", adapter), "session")
            self.replies = []

        async def send(self, chain):
            self.replies.append("".join(plain_parts(chain.chain)))
            self._has_send_oper = True

    # Cover both forms even if the help text drops below the forwarding threshold.
    probe = CaptureEvent("/帮助 文字")
    await probe.send(probe.plain_result("短回复"))
    await probe.send(probe.chain_result([Nodes(nodes=[
        Node(content=[At(qq="15"), Plain("正文")]), Node(content=[Plain("链接")]),
    ])]))
    assert probe.replies == ["短回复", "正文链接"], probe.replies

    config = copy.deepcopy(DEFAULT_CONFIG)
    config.update(admins_id=[], wake_prefix=["/"], plugin_set=["*"], t2i=False)
    config["provider_settings"].update(enable=True, wake_prefix="")
    config["platform_settings"].update(reply_with_mention=False, reply_with_quote=False)
    config["platform_settings"]["segmented_reply"]["enable"] = False
    context = SimpleNamespace(get_using_tts_provider_async=AsyncMock(return_value=None),
                              get_using_tts_provider=lambda *args: None, conversation_manager=None,
                              provider_manager=None, get_config=lambda *args: config,
                              get_llm_tool_manager=lambda: llm_tools)
    manager = PluginManager(context, config)
    ctx = PipelineContext(config, manager, "market-test")
    scheduler = object.__new__(PipelineScheduler)
    scheduler.ctx = ctx
    scheduler.stages = [WakingCheckStage(), WhitelistCheckStage(), ProcessStage(), ResultDecorateStage(), RespondStage()]
    for stage in scheduler.stages:
        await stage.initialize(ctx)

    async def no_model(event):
        event.set_extra("reached_llm", True)
        if False:
            yield

    scheduler.stages[2].agent_sub_stage.process = no_model

    async def run(text, **kwargs):
        event = CaptureEvent(text, **kwargs)
        await scheduler.execute(event)
        return event

    def ownership():
        assert [name for name in star_map if "hd2" in name.lower()] == [MODULE]
        for hook in (EventType.OnLLMRequestEvent, EventType.OnLLMResponseEvent):
            handlers = star_handlers_registry.get_handlers_by_event_type(hook, plugins_name=[SUITE])
            assert len(handlers) == 1 and handlers[0].handler_module_path == MODULE
        tool = llm_tools.get_func("hd2_wiki_lookup")
        assert tool and tool.handler_module_path == MODULE
        return tool

    async def chat_hooks(event, tool, allowed):
        request = SimpleNamespace(prompt="武斗虫怎么打", extra_user_content_parts=[], func_tool=None)
        response = SimpleNamespace(completion_text="战况。")
        wiki = sys.modules[star_map[MODULE].star_cls._wiki.__class__.__module__]
        sample = {"status": "unavailable", "query": "武斗虫", "source": "offline", "pages": [], "warnings": []}
        with patch.object(wiki, "build_wiki_context", return_value=sample) as fetch, \
             patch.object(wiki, "polish_chat_reply", return_value="整理后的回答") as polish:
            await call_event_hook(event, EventType.OnLLMRequestEvent, request)
            await call_event_hook(event, EventType.OnLLMResponseEvent, response)
            assert bool(request.extra_user_content_parts) == allowed
            assert bool(event.get_extra("_hd2_chat_policy_done")) == allowed
            assert bool(polish.called) == allowed
            result = await tool.handler(event, query="武斗虫")
            if allowed:
                assert request.func_tool and fetch.call_count == 2 and "unavailable" in result, result
                assert response.completion_text == "整理后的回答"
            else:
                assert fetch.call_count == 0 and response.completion_text == "战况。"

    async def check_buttons():
        if not hasattr(filter, "button_action"):
            return  # 4.29.3 uses numbered text choices.
        from astrbot_plugin_hd2_common.choices import choices

        config_path = installed.parents[1] / "plugin_data" / SUITE / "config.json"
        original = config_path.read_text(encoding="utf-8")
        official = json.loads(original)
        official["bot"]["platform"] = "qq_official"
        config_path.write_text(json.dumps(official), encoding="utf-8")
        try:
            for options, admitted in (({}, True), ({"private": True}, True),
                                      ({"group": "2002"}, False), ({"adapter": "unselected"}, False)):
                event = CaptureEvent("", platform="qq_official", **options)
                menu = choices.begin(event, False)
                choices.prepare(menu, {"candidates": [{"title": "离线测试"}]})
                choices.activate(menu)
                interaction = SimpleNamespace(action_id="hd2_wiki:cancel:" + menu.tag,
                                              data={"kind": "cancel", "tag": menu.tag, "owner": "15"},
                                              interaction_id=menu.tag)
                event.get_button_interaction = lambda: interaction
                await scheduler.execute(event)
                if admitted:
                    assert event.replies == ["已取消本次 Wiki 选择。"], event.replies
                else:
                    assert not event.replies and event.get_extra("other_plugin_ran")
        finally:
            choices.clear()
            config_path.write_text(original, encoding="utf-8")

    with patch.object(sp, "global_get", new=AsyncMock(side_effect=lambda key, default=None: default)), \
         patch.object(sp, "get_async", new=AsyncMock(side_effect=lambda *a, **kw: kw.get("default"))), \
         patch("astrbot.core.star.star_manager.sync_command_configs", new=AsyncMock()):
        assert (await manager.load(specified_dir_name="scope_observer"))[0]
        loaded, error = await manager.load(specified_dir_name=DIRECTORY)
        assert loaded, error
        if upgrading:
            assert any(name.startswith("astrbot_plugin_hd2_") and name.endswith(".main") for name in star_map)
            extract(current_archive, installed)
            loaded, error = await manager.reload(SUITE)
            assert loaded, error
        tool = ownership()
        await check_buttons()
        for selected in (["*"], [SUITE, "scope_observer"]):
            config["plugin_set"] = selected
            help_replies = (await run("/帮助 文字")).replies
            assert len(help_replies) == 1, help_replies
            assert "作战手册" in help_replies[0] and "HD2-Bot-Release" in help_replies[0], help_replies
            assert "欢迎" in (await run("", notice=True)).replies[0]
            # The same member is deliberately deduplicated for 120 seconds.
            star_map[MODULE].star_cls._welcome._seen.clear()
            chat = await run("你好", mention=True)
            assert not chat.replies and chat.get_extra("reached_llm")
            for private in (False, True):
                assert "星图" in (await run("/银河星图", private=private)).replies[0]
            for options in ({"adapter": "unselected"}, {"group": "2002"}):
                denied = await run("/银河星图", **options)
                assert not denied.replies and denied.get_extra("other_plugin_ran")
                denied_chat = await run("你好", private=not options.get("group"), **options)
                await chat_hooks(denied_chat, tool, False)
            await chat_hooks(await run("你好", private=True), tool, True)

        # A new installed release changes a business method and a shared module.
        # Native reload must run both new files in this same worker process.
        war = installed / "plugins" / "astrbot_plugin_hd2_war_report" / "main.py"
        old_service = star_map[MODULE].star_cls._war.__class__
        marker = "已生效的新版星图"
        original = war.read_text(encoding="utf-8")
        assert "🌌 中文银河星图" in original
        war.write_text(original.replace("🌌 中文银河星图", marker), encoding="utf-8")
        shared = installed / "plugins" / "astrbot_plugin_hd2_common" / "commands.py"
        with shared.open("a", encoding="utf-8") as stream:
            stream.write("\nALIASES['重载星图'] = 'map'\n")
        loaded, error = await manager.reload(SUITE)
        assert loaded, error
        tool = ownership()
        assert star_map[MODULE].star_cls._war.__class__ is not old_service
        assert marker in (await run("/重载星图")).replies[0]
        await chat_hooks(await run("你好", private=True), tool, True)
        assert "欢迎" in (await run("", notice=True)).replies[0]
        await star_map[MODULE].star_cls.terminate()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upgrade-from", metavar="COMMIT", help="also test upgrading a legacy 1.0.20 checkout")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="hd2-sdk-market-") as directory:
        sandbox = Path(directory)
        installed = sandbox / "data" / "plugins" / DIRECTORY
        current_archive = install_archive(sandbox)
        initial_archive = current_archive
        if args.upgrade_from:
            initial_archive = sandbox / "legacy.zip"
            subprocess.run(["git", "-C", str(ROOT), "archive", "--format=zip", "-o", str(initial_archive),
                            args.upgrade_from], check=True)
        extract(initial_archive, installed)
        configure(sandbox)
        # Disable startup networking in the old release before upgrading it.
        if args.upgrade_from:
            persistent = sandbox / "data" / "plugin_data" / SUITE / "config.json"
            (installed / "config.json").write_bytes(persistent.read_bytes())
        original_directory = Path.cwd()
        os.chdir(sandbox)
        sys.path.insert(0, str(sandbox))
        # Windows event loops use a local socket pair. Reserve it before blocking
        # connections so plugin imports and runtime callbacks cannot go online.
        loop = asyncio.new_event_loop()
        pairs = [socket.socketpair() for _ in range(4)] if os.name == "nt" else []
        def pair(*args, **kwargs):
            return pairs.pop()
        def offline(*args, **kwargs):
            raise OSError("offline marketplace regression")
        try:
            with patch.object(socket, "socketpair", pair if os.name == "nt" else socket.socketpair), \
                 patch.object(socket.socket, "connect", offline), patch.object(socket.socket, "connect_ex", offline), \
                 patch.object(socket, "getaddrinfo", offline), patch.object(socket, "create_connection", offline):
                with asyncio.Runner(loop_factory=lambda: loop) as runner:
                    runner.run(verify(installed, current_archive, bool(args.upgrade_from)))
        finally:
            os.chdir(original_directory)
            for endpoints in pairs:
                for endpoint in endpoints:
                    endpoint.close()
    print(f"AstrBot {importlib.metadata.version('AstrBot')}: marketplace install, routing, hooks, and hot reload passed")


if __name__ == "__main__":
    main()
