import asyncio
import tempfile
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_core import ROOT  # also adds the plugin path
from framework import Event, install
install()
from astrbot_plugin_hd2_common import commands, diagnostics
from astrbot_plugin_hd2_guard.main import Hd2GuardPlugin
from astrbot_plugin_hd2_war_report.main import Hd2WarReportPlugin
from astrbot_plugin_hd2_roll import main as roll
from astrbot_plugin_hd2_lookup import main as lookup
from astrbot_plugin_hd2_monitor.main import Hd2MonitorPlugin
from astrbot_plugin_hd2_common.runtime import request_scope, request_id, text_reply


def stripped_event(original):
    event = Event(original[1:])
    event.message_obj.message_str = original
    return event


class EventCommandTests(unittest.TestCase):
    def test_request_scope_survives_generator_close_from_another_task(self):
        observations = []
        class Plugin:
            @request_scope
            async def handler(self, event):
                try:
                    observations.append(request_id.get())
                    yield text_reply(event, "result")
                finally:
                    observations.append(request_id.get())
        async def run():
            outer = request_id.get()
            event = Event("/roll")
            iterator = Plugin().handler(event)
            result = await anext(iterator)
            self.assertFalse(result.use_t2i_)
            self.assertFalse(result.use_markdown_)
            self.assertEqual(request_id.get(), outer)
            await asyncio.create_task(iterator.aclose())
            self.assertEqual(request_id.get(), outer)
            self.assertEqual(observations, [event._hd2_request_id] * 2)
        asyncio.run(run())

    def test_original_text_is_authoritative_and_slash_stays_required(self):
        for original in ("/roll", "/api", "/战报 t", "/wiki AR23", "/btk AR-23 武斗虫 头部",
                          "/拆毁值 EAT-17 炮舰设施", "/星球 X45", "/变种", "/help"):
            event = stripped_event(original)
            self.assertEqual(commands.parse_event(event), commands.parse(original))
            self.assertEqual(event.message_str, original[1:])
        for original in ("roll", "api", "战报", "", "/unknown"):
            event = Event("/roll")
            event.message_obj.message_str = original
            self.assertIsNone(commands.parse_event(event))
        # Older event doubles/adapters without an original field still work;
        # a missing slash is never invented merely because the event is awake.
        self.assertEqual(commands.parse_event(Event("/roll")), ("roll", "", False))
        self.assertIsNone(commands.parse_event(Event("roll")))

    def test_guard_and_monitor_agree_after_wake_prefix_removal(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(diagnostics, "LOG_FILE", str(Path(temp) / "log")), \
             patch("astrbot_plugin_hd2_guard.main.setting", side_effect=lambda *k, default=None: default):
            event = stripped_event("/roll")
            asyncio.run(Hd2MonitorPlugin(None).monitor(event))
            asyncio.run(Hd2GuardPlugin(None).guard(event))
            self.assertFalse(event.stopped)
            self.assertIn('"received"', Path(temp, "log").read_text(encoding="utf-8"))
            with patch("astrbot_plugin_hd2_guard.main.setting", side_effect=lambda *k, default=None: ["different-group"] if k[-1] == "groups" else default):
                asyncio.run(Hd2GuardPlugin(None).guard(event))
                self.assertFalse(event.stopped)
                self.assertFalse(event._hd2_in_scope)

    def test_screenshot_commands_and_help_reach_their_handlers(self):
        async def collect(plugin, text):
            event = stripped_event(text)
            outputs = [item async for item in plugin.keyword_trigger(event)]
            self.assertTrue(event.stopped)
            return outputs
        with tempfile.TemporaryDirectory() as temp, patch.object(diagnostics, "LOG_FILE", str(Path(temp) / "log")), \
             patch.object(commands, "result", side_effect=lambda kind: SimpleNamespace(text="result " + kind, document={})), \
             patch.object(commands, "render_result", side_effect=ImportError("fixture")), \
             patch.object(roll, "draw", return_value={}) as draw, \
             patch.object(roll, "format_result", return_value="seven slots"), \
             patch.object(roll, "render", side_effect=ImportError("fixture")), \
             patch.object(lookup, "_render_help_card", None), \
             patch.object(lookup, "_build_help_text", return_value="help"):
            for command, kind in (("/api", "api"), ("/战报", "report")):
                self.assertEqual(asyncio.run(collect(Hd2WarReportPlugin(None), command)), [("text", "result " + kind)])
            self.assertEqual(asyncio.run(collect(roll.Hd2RollPlugin(None), "/roll")), [("text", "seven slots")])
            draw.assert_called_once_with("assessment")
            self.assertEqual(asyncio.run(collect(lookup.Hd2LookupPlugin(None), "/help")),
                             [("text", "help\n\n" + lookup.HELP_LINKS)])

    def test_help_sends_image_text_and_mention_in_one_chain(self):
        async def run(group, user):
            event = Event("/help")
            event.message_obj.message_str = "/help"
            event.message_obj.group_id = group
            event.user = user
            outputs = [item async for item in lookup.Hd2LookupPlugin(None).keyword_trigger(event)]
            return outputs, event
        with tempfile.TemporaryDirectory() as temp, patch.object(diagnostics, "LOG_FILE", str(Path(temp) / "log")), \
             patch.object(lookup, "_render_help_card", return_value="card.png"), \
             patch.object(lookup, "_build_help_text", return_value="help"):
            outputs, event = asyncio.run(run("group-1", "user-42"))
            self.assertTrue(event.stopped)
            self.assertEqual(len(outputs), 1)
            kind, parts = outputs[0]
            self.assertEqual(kind, "chain")
            self.assertEqual([type(p).__name__ for p in parts], ["Image", "At", "Plain"])
            self.assertEqual(parts[0].file, "card.png")
            self.assertEqual(parts[1].qq, "user-42")
            self.assertEqual(parts[2].text, "\n" + lookup.HELP_LINKS)
            outputs, _ = asyncio.run(run("", "user-42"))  # 私聊不加 @
            self.assertEqual([type(p).__name__ for p in outputs[0][1]], ["Image", "Plain"])

    def test_help_falls_back_to_separate_messages_when_chain_rejected(self):
        async def run():
            event = Event("/help")
            event.message_obj.message_str = "/help"
            with patch.object(event, "chain_result", side_effect=ValueError("chain unsupported")):
                return [item async for item in lookup.Hd2LookupPlugin(None).keyword_trigger(event)]
        with tempfile.TemporaryDirectory() as temp, patch.object(diagnostics, "LOG_FILE", str(Path(temp) / "log")), \
             patch.object(lookup, "_render_help_card", return_value="card.png"), \
             patch.object(lookup, "_build_help_text", return_value="help"):
            outputs = asyncio.run(run())
            self.assertEqual([kind for kind, _ in outputs], ["image", "text"])
            self.assertEqual(outputs[0][1], "card.png")
            self.assertIn("helldivers.wiki.gg", outputs[1][1])

    def test_help_plain_mode_appends_links(self):
        async def collect():
            event = Event("/help 文字")
            event.message_obj.message_str = "/help 文字"
            return [item async for item in lookup.Hd2LookupPlugin(None).keyword_trigger(event)]
        with tempfile.TemporaryDirectory() as temp, patch.object(diagnostics, "LOG_FILE", str(Path(temp) / "log")), \
             patch.object(lookup, "_render_help_card", return_value="card.png"), \
             patch.object(lookup, "_build_help_text", return_value="help"):
            outputs = asyncio.run(collect())
            self.assertEqual(len(outputs), 1)
            kind, text = outputs[0]
            self.assertEqual(kind, "text")
            self.assertTrue(text.startswith("help\n\n"))
            self.assertIn("helldivers.wiki.gg", text)
            self.assertIn("HD2-Bot-Release", text)

    def test_group_allowlist_keeps_platform_identity_namespaces_separate(self):
        settings = {"groups": [12345], "platform": "napcat"}
        with patch("astrbot_plugin_hd2_guard.main.setting", side_effect=lambda *k, default=None: settings.get(k[-1], default)):
            for platform in ("qq_official", "qq_official_webhook"):
                event = stripped_event("/roll")
                event.get_platform_name = lambda: platform
                asyncio.run(Hd2GuardPlugin(None).guard(event))
                self.assertFalse(event.stopped)
            event = stripped_event("/roll")  # NapCat: keep enforcing its own list.
            asyncio.run(Hd2GuardPlugin(None).guard(event))
            self.assertFalse(event.stopped)
            self.assertFalse(event._hd2_in_scope)
            settings["platform"] = "qq_official"
            for allowed in (False, True):
                settings["groups"] = ["official-group-A" if allowed else "different-openid"]
                event = stripped_event("/roll")
                event.get_platform_name = lambda: "qq_official"
                asyncio.run(Hd2GuardPlugin(None).guard(event))
                self.assertFalse(event.stopped)
                self.assertEqual(event._hd2_in_scope, allowed)


if __name__ == "__main__":
    unittest.main()
