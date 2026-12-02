"""Offline regression through real AstrBot wake, dispatch and response stages.

Run separately from tests/framework.py, which installs SDK doubles. Network and
transport are blocked; data/rendering are fixtures, not live platform acceptance.
"""
import asyncio
import copy
import importlib
import importlib.metadata
import os
from pathlib import Path
import socket
import sys
from types import SimpleNamespace
import types
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "plugins")]


def main():
    sandbox = Path(os.environ.get("HD2_SDK_TEST_DIR", ROOT / ".qa-artifacts/sdk-pipeline")).resolve()
    sandbox.mkdir(parents=True, exist_ok=True)
    os.chdir(sandbox)
    os.environ["ASTRBOT_ROOT"] = str(sandbox)
    os.environ["HD2_PROJECT_DIR"] = str(ROOT)
    config = sandbox / "offline-config.json"
    config.write_text("{}", encoding="utf-8")
    os.environ["HD2_CONFIG"] = str(config)

    # Windows creates a local socket pair for the event loop. Create it before
    # denying connects; subsequent imports/handlers cannot open network sockets.
    loop = asyncio.new_event_loop()
    # 4.27.2 also creates a preferences loop during import. Reserve native local
    # socket pairs before blocking connects; do not permit network exceptions.
    original_socketpair = socket.socketpair
    reserved_pairs = [socket.socketpair() for _ in range(4)] if sys.platform == "win32" else []
    if sys.platform == "win32":
        def local_pair(*args, **kwargs):
            if not reserved_pairs:
                raise RuntimeError("SDK regression exhausted reserved loop sockets")
            return reserved_pairs.pop()
        socket.socketpair = local_pair
    def offline(*args, **kwargs):
        raise OSError("SDK pipeline regression is offline")
    socket.socket.connect = offline
    socket.create_connection = offline

    from astrbot.api.message_components import At, Image, Plain
    from astrbot.core.platform.astr_message_event import AstrMessageEvent
    from astrbot.core.platform.astrbot_message import AstrBotMessage, MessageMember
    from astrbot.core.platform.message_type import MessageType
    from astrbot.core.platform.platform_metadata import PlatformMetadata
    from astrbot.core.pipeline.context import PipelineContext
    from astrbot.core.config.default import DEFAULT_CONFIG
    from astrbot.core.pipeline.whitelist_check.stage import WhitelistCheckStage
    from astrbot.core.pipeline.process_stage.stage import ProcessStage
    from astrbot.core.pipeline.result_decorate.stage import ResultDecorateStage
    from astrbot.core.pipeline.waking_check.stage import WakingCheckStage
    from astrbot.core.pipeline.respond.stage import RespondStage
    from astrbot.core.pipeline.scheduler import PipelineScheduler
    from astrbot.core.star.star import star_map
    from astrbot.core.star.star_handler import star_handlers_registry
    from astrbot.core.star.session_plugin_manager import SessionPluginManager
    from astrbot_plugin_hd2_common import commands, diagnostics
    diagnostics.LOG_FILE = str(sandbox / "commands.jsonl")

    # Load the real built-in help before HD2, as in an ordinary framework boot.
    from astrbot.builtin_stars.builtin_commands import main as builtin
    from astrbot.builtin_stars.builtin_commands.commands.help import HelpCommand
    builtin_help = HelpCommand(None)
    builtin_md = star_map[builtin.__name__]
    builtin_md.name = "builtin_commands"
    builtin_md.reserved = True
    for handler in star_handlers_registry.get_handlers_by_module_name(builtin.__name__):
        handler.enabled = handler.handler_name == "help"
        if handler.enabled:
            handler.handler = builtin_help.help

    # Match PluginManager's real import namespace, without copying deployment data.
    data_pkg = types.ModuleType("data")
    data_pkg.__path__ = [str(sandbox / "data")]
    plugin_pkg = types.ModuleType("data.plugins")
    plugin_pkg.__path__ = [str(ROOT / "plugins")]
    sys.modules.update({"data": data_pkg, "data.plugins": plugin_pkg})
    modules = {}
    for name in ("common", "monitor", "guard", "war_report", "roll", "wiki", "planet_info",
                 "variant_query", "lookup", "welcome", "btk", "demolition"):
        module = importlib.import_module("data.plugins.astrbot_plugin_hd2_" + name + ".main")
        modules[name] = module
        metadata = star_map[module.__name__]
        metadata.name = "hd2_" + name
        if name == "welcome":
            with patch.object(metadata.star_cls_type, "_load_cfg", return_value={}):
                metadata.star_cls = metadata.star_cls_type(None)
        else:
            metadata.star_cls = metadata.star_cls_type(None)
        for handler in star_handlers_registry.get_handlers_by_module_name(module.__name__):
            handler.handler = getattr(metadata.star_cls, handler.handler_name)

    extra = [name for name in star_map if name.startswith("astrbot_plugin_hd2_")]
    assert not extra, f"Cross-imported plugin entrypoints registered twice: {extra}"

    class CaptureEvent(AstrMessageEvent):
        def __init__(self, text, platform, mention, private=False):
            message = AstrBotMessage()
            message.type = MessageType.FRIEND_MESSAGE if private else MessageType.GROUP_MESSAGE
            message.self_id = "fixture-bot"
            message.sender = MessageMember("fixture-user", "tester")
            message.group_id = "" if private else "fixture-group"
            message.message_id = "fixture-message"
            message.message_str = text
            message.raw_message = {}
            message.message = ([At(qq=message.self_id)] if mention else []) + [Plain(text)]
            super().__init__(text, message, PlatformMetadata(platform, "offline", "fixture-adapter"), "fixture-session")
            self.sent = []

        async def send(self, message):
            self.sent.append(list(message.chain))
            self._has_send_oper = True

    async def run():
        config = copy.deepcopy(DEFAULT_CONFIG)
        config.update(admins_id=[], wake_prefix=["/"], plugin_set=["*"], t2i=False)
        config["provider_settings"].update(enable=True, wake_prefix="")
        config["platform_settings"].update(reply_with_mention=False, reply_with_quote=False)
        config["platform_settings"]["segmented_reply"]["enable"] = False
        context = SimpleNamespace(get_using_tts_provider_async=AsyncMock(return_value=None),
                                  get_using_tts_provider=lambda *a, **kw: None,
                                  conversation_manager=None, provider_manager=None, get_config=lambda *a: config)
        ctx = PipelineContext(config, SimpleNamespace(context=context), "offline")
        scheduler = object.__new__(PipelineScheduler)
        scheduler.ctx = ctx
        scheduler.stages = [WakingCheckStage(), WhitelistCheckStage(), ProcessStage(), ResultDecorateStage(), RespondStage()]
        for stage in scheduler.stages:
            await stage.initialize(ctx)
        count = 0
        llm_attempts = []
        async def no_default_llm(event):
            llm_attempts.append(event.message_str)
            if False:
                yield
        scheduler.stages[2].agent_sub_stage.process = no_default_llm

        async def check(text, platform="qq_official", mention=True, private=False, expected=True, image_pages=0,
                        reply_prefix=None, contains=None, stopped=True):
            nonlocal count
            event = CaptureEvent(text, platform, mention, private)
            await scheduler.execute(event)
            if text.startswith("/") and "/" in config["wake_prefix"]:
                assert event.message_str == text[1:].strip(), "Real waking stage did not strip the prefix"
            assert len(event.sent) == (image_pages or int(expected)), (text, platform, event.message_str, event.sent)
            if expected:
                for chain in event.sent:
                    assert any(isinstance(c, Image) if image_pages else isinstance(c, Plain) and c.text.strip() for c in chain), text
                    reply = "\n".join(c.text for c in chain if isinstance(c, Plain))
                    if reply_prefix is not None:
                        assert reply.startswith(reply_prefix), (text, reply)
                    else:
                        assert not any(isinstance(c, Plain) and c.text.startswith(("⚠️", ":(")) for c in chain), chain
                    if contains is not None:
                        assert contains in reply, (text, reply)
            assert event.is_stopped() == stopped, text
            count += 1
            return event

        # Session storage is isolated. Real handlers, ordering and stop/yield behavior stay intact.
        with patch.object(builtin_help, "_query_astrbot_notice", new=AsyncMock(return_value="")), \
             patch.object(builtin_help, "_build_reserved_command_lines", new=AsyncMock(return_value=[])), \
             patch.object(SessionPluginManager, "filter_handlers_by_session", new=AsyncMock(side_effect=lambda event, handlers: handlers)), \
             patch.object(commands, "result", side_effect=lambda kind, *a, **kw: SimpleNamespace(text="fixture " + kind, document={})), \
             patch.object(commands, "render_result", side_effect=ImportError("text fallback fixture")), \
             patch.object(modules["roll"], "draw", return_value={}), \
             patch.object(modules["roll"], "format_result", return_value="fixture seven slots"), \
             patch.object(modules["roll"], "render", side_effect=ImportError("text fallback fixture")), \
             patch.object(modules["btk"], "_run_bridge", return_value={"ok": True, "weapon": "AR-23 解放者", "enemy": "武斗虫", "part": "头部", "btk": 2, "ttk": 0.1, "path": "part", "label": "打爆致死部位", "perShotDamage": 150, "pelletsPerShot": 1, "stuck": None}), \
             patch.object(modules["demolition"], "build_view", return_value={"kind": "info", "text": "fixture demolition"}), \
             patch.object(modules["lookup"], "_render_help_card", None), \
             patch.object(modules["lookup"], "_build_help_text", return_value="fixture help"):
            if "--wiki-tables" in sys.argv:
                from sdk_wiki_tables import audit_wiki_tables
                count = await audit_wiki_tables(modules, scheduler, CaptureEvent, sandbox)
                assert not llm_attempts, f"Unexpected default LLM requests: {llm_attempts}"
                print(f"AstrBot {importlib.metadata.version('AstrBot')}: {count} Wiki table pipeline cases passed; no real sends")
                return
            for platform in ("qq_official", "aiocqhttp"):
                for mention in (False, True):
                    for text in ("/roll", "/api", "/战报", "/战报 t", "/wiki",
                                 "/拆毁值 EAT-17 炮舰设施", "/星球 X-45", "/变种", "/帮助"):
                        await check(text, platform, mention)
                    await check("/btk AR-23 武斗虫 头部", platform, mention, image_pages=1)
                    await check("/星球", platform, mention,
                                reply_prefix="⚠️ 星球查询缺少星球名。", contains="/星球 X-45")
                for text, suggestion in (("roll", "/roll"), ("api", "/api"), ("战报", "/战报"),
                                         ("/unknown", "/帮助")):
                    await check(text, platform, reply_prefix="未知指令", contains=suggestion)
                await check("普通消息", platform, expected=False)
                await check("/roll", platform, mention=False, private=True)
                await check("roll", platform, mention=False, private=True, reply_prefix="未知指令", contains="/roll")
            # Receiving an @ with no configured slash wake prefix also works.
            config["wake_prefix"] = ["!"]
            await check("/roll", expected=True)
            config["wake_prefix"] = ["/"]
            settings = {"groups": [12345], "platform": "napcat"}
            with patch.object(modules["guard"], "setting", side_effect=lambda *k, default=None: settings.get(k[-1], default)):
                # Legacy NapCat IDs must not block official OpenIDs, while the
                # NapCat list and an explicitly configured official list still block.
                await check("/roll", "qq_official")
                await check("/roll", "qq_official_webhook")
                await check("/roll", "aiocqhttp", expected=False, stopped=False)
                settings["platform"] = "qq_official"
                await check("/roll", "qq_official", expected=False, stopped=False)
                await check("/roll", "qq_official_webhook", expected=False, stopped=False)
                settings["groups"] = ["fixture-group"]
                await check("/roll", "qq_official")
                await check("/roll", "qq_official_webhook")
            from PIL import Image as PillowImage
            fixture_image = sandbox / "fixture.png"
            PillowImage.new("RGB", (2, 2), "black").save(fixture_image)
            with patch.object(modules["roll"], "render", return_value=str(fixture_image)):
                await check("/roll", image_pages=1)
            with patch.object(modules["btk"], "render", return_value=str(fixture_image)):
                await check("/btk AR-23 武斗虫 头部", image_pages=1)
            with patch.object(commands, "render_result", return_value=[str(fixture_image)] * 2):
                await check("/战报", image_pages=2)
            from sdk_contracts import audit
            count += await audit(modules, scheduler, config, CaptureEvent, sandbox, check, llm_attempts)
            from sdk_choices import check_choices
            count += await check_choices(modules, scheduler, config, CaptureEvent, sandbox)
            from sdk_quoted_choices import check_quoted_choices
            count += await check_quoted_choices(modules, scheduler, CaptureEvent, sandbox)
            from sdk_wiki_buttons import check_wiki_buttons
            count += await check_wiki_buttons(modules, scheduler, CaptureEvent, sandbox)
            from sdk_wiki_tables import audit_wiki_tables
            count += await audit_wiki_tables(modules, scheduler, CaptureEvent, sandbox)
            assert not llm_attempts, f"Unexpected default LLM requests: {llm_attempts}"
        print(f"AstrBot {importlib.metadata.version('AstrBot')}: {count} pipeline cases passed; no real sends")

    try:
        with asyncio.Runner(loop_factory=lambda: loop) as runner:
            runner.run(run())
    finally:
        socket.socketpair = original_socketpair
        for pair in reserved_pairs:
            for stream in pair:
                stream.close()


if __name__ == "__main__":
    main()
