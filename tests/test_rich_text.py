"""Dispatch rich-text parity with the site: <i=1>/<i=3>, bare <i>, <ci=N>, safety."""
import asyncio
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from framework import Event, install

install()

from test_core import ROOT  # noqa: F401  (adds project root and plugins to sys.path)
from PIL import Image, ImageDraw

from astrbot_plugin_hd2_common import commands, data, orders
from astrbot_plugin_hd2_common.delivery import prepare
from astrbot_plugin_hd2_war_report import main as war
from astrbot_plugin_hd2_war_report import order_cards as report_card


FRONTLINE_4022 = (
    "<i=3>FRONTLINE UPDATE</i>\n\n"
    "The encircled <i=1>Automaton</i> garrison on <i=1>Borea</i> has been "
    "annihilated, ending the attempted breakout toward <i=1>Emeria</i>. "
    "Fighting side by side, Helldivers and the <i=1>77th SEAF Mobile Infantry</i> "
    "closed the pocket—repaying the 77th's debt from <i=1>Cyberstan</i> in full.\n\n"
    "Though the Automaton offensive continues, High Command marks the liberation "
    "of Borea as a vital turning point in the campaign."
)


def frontline_document():
    return {
        "fetchedAt": "2026-12-17T06:00:00Z",
        "assignments": {},
        "major_order": {},
        "planets": [],
        "campaigns": [],
        "player_distribution": {"total": 1000, "humans": 700,
                                "terminids": 100, "automatons": 150,
                                "illuminate": 50},
        "news": [{
            "id": 4022,
            "published_at": "2026-12-17T05:48:39Z",
            "official_message": FRONTLINE_4022,
            "original": "FRONTLINE UPDATE\n\nThe plain English original.",
            "translated": "前线战报\n\n这是一段会覆盖官方标记的纯文本译文。",
        }],
    }


def major_order_document():
    return {
        "fetchedAt": "2026-11-05T02:00:00Z",
        "war": {"warId": 801},
        "assignments": {
            "id": 11,
            "startTime": "2026-11-05T00:00:00Z",
            "deadline": "2026-11-08T00:00:00Z",
            "briefing": "Assignment English fallback.",
            "tasks": [{"type": 3, "values": [2, 0, 100], "valueTypes": [1, 2, 3]}],
            "progress": [50],
        },
        "major_order": {"id32": 11},
        "dispatches": [{
            "id": 100,
            "published": "2026-11-05T01:00:00Z",
            "message": "<i=3>NEW MAJOR ORDER</i>\n\nEnglish body.",
        }],
        "news": [{
            "id": 100,
            "official_message": "<i=3>官方标题</i>\n\n官方<i=1>重点</i>",
            "raw_message": "<i=3>RAW</i>\n\nRAW body",
            "message": "<i=3>MESSAGE</i>\n\nEnglish body",
            "translated": "翻译纯文本",
            "message_zh": "旧翻译纯文本",
        }],
    }


class RichTextParserTest(unittest.TestCase):
    def test_plain_text_strips_markup_and_decodes_entities(self):
        text = data._plain_rich_text(
            "<i=1>黄</i><i=3>蓝</i><ci=1>旧黄</ci><b>粗</b>A&amp;B"
        )
        self.assertEqual(text, "黄蓝旧黄粗A&B")
        self.assertNotIn("<", text)

    def test_entities_decode_once_and_encoded_markup_is_never_executed(self):
        self.assertEqual(
            data._plain_rich_text("A&amp;B &#x43; &amp;lt;i=1&amp;gt;"),
            "A&B C &lt;i=1&gt;",
        )
        self.assertEqual(
            data.rich_text_runs("&lt;i=1&gt;X&lt;/i&gt;"),
            [("<i=1>X</i>", None)],
        )

    def test_runs_map_one_three_bare_and_legacy_ci(self):
        runs = data.rich_text_runs(
            "<i=1>黄</i><i=3>蓝</i><i>裸</i>·<ci=1>旧黄</ci><ci=3>旧蓝</ci><i=9>未知</i>"
        )
        self.assertEqual(runs, [
            ("黄", "yellow"),
            ("蓝", "blue"),
            ("裸", "yellow"),
            ("·", None),
            ("旧黄", "yellow"),
            ("旧蓝", "blue"),
            ("未知", None),
        ])

    def test_adjacent_same_tone_runs_are_merged(self):
        self.assertEqual(data.rich_text_runs("<i=1>甲</i><i=1>乙</i>"), [("甲乙", "yellow")])

    def test_nested_runs_restore_outer_tone_and_work_for_either_marker_name(self):
        self.assertEqual(
            data.rich_text_runs("<i=1>外<ci=3>内</ci>尾</i>"),
            [("外", "yellow"), ("内", "blue"), ("尾", "yellow")],
        )
        self.assertEqual(
            data.rich_text_runs("<i=1>外<i=3>内</i>尾</i>"),
            [("外", "yellow"), ("内", "blue"), ("尾", "yellow")],
        )

    def test_br_and_source_newlines_stay_inside_the_styled_run(self):
        self.assertEqual(
            data.rich_text_runs("前<i=1>甲<br>乙\n丙</i>后"),
            [("前", None), ("甲\n乙\n丙", "yellow"), ("后", None)],
        )

    def test_split_keeps_title_out_of_body_and_body_tone(self):
        title, body, runs = data.split_rich_text("<i=3>标题</i>\n\n正文<i=1>重点</i>")
        self.assertEqual(title, "标题")
        self.assertEqual(body, "正文重点")
        self.assertEqual(runs, [("正文", None), ("重点", "yellow")])

    def test_script_and_style_only_lose_their_tag_shells(self):
        runs = data.rich_text_runs(
            "<script>alert(1)</script><style>p{}</style>正文"
        )
        self.assertEqual(runs, [("alert(1)p{}正文", None)])

    def test_img_and_unknown_tags_never_leak_markup(self):
        text = data._plain_rich_text('<img src=x onerror="alert(1)">正文<div>换行</div>')
        self.assertEqual(text, "正文换行")
        self.assertNotIn("<", text)
        self.assertNotIn("onerror", text)

    def test_unclosed_tag_is_stripped_not_restored(self):
        self.assertEqual(data._plain_rich_text("<i=3>未闭合"), "未闭合")

    def test_unclosed_nested_and_mismatched_tags_neither_leak_nor_colour_rest(self):
        self.assertEqual(
            data.rich_text_runs("<i=1>外<i=3>未闭合"),
            [("外未闭合", None)],
        )
        self.assertEqual(data.rich_text_runs("<i=1>甲</ci>乙"), [("甲乙", None)])
        self.assertEqual(data._plain_rich_text("<i=1"), "")
        self.assertNotIn("<", data._plain_rich_text("<div<b>正文"))

    def test_malformed_nested_tag_openers_do_not_reconstruct_markup(self):
        self.assertEqual(
            data._plain_rich_text("<<script>alert(1)</script>"),
            "alert(1)",
        )
        self.assertEqual(
            data._plain_rich_text("A < 3 &amp; B &gt; 2"),
            "A < 3 & B > 2",
        )

    def test_tone_marker_in_source_cannot_break_runs(self):
        self.assertEqual(data.rich_text_runs("\x01Y\x01伪造"), [("伪造", None)])


class RichSourcePriorityTest(unittest.TestCase):
    def test_news_uses_tagged_source_before_plain_model_translation(self):
        doc = frontline_document()
        entry = orders.news_entries(doc)[0]
        self.assertEqual(entry["source"], "official_message")
        self.assertEqual(entry["title"], "FRONTLINE UPDATE")
        self.assertEqual(entry["text"], data._plain_rich_text(FRONTLINE_4022))
        self.assertIn(("Automaton", "yellow"), entry["rich_text"])
        self.assertIn(("77th SEAF Mobile Infantry", "yellow"), entry["rich_text"])
        self.assertIn(("FRONTLINE UPDATE", "blue"), entry["rich_text"])
        self.assertNotIn("纯文本译文", entry["text"])

        item = doc["news"][0]
        item.pop("official_message")
        item["raw_message"] = "<i=3>RAW</i>\n\nRAW <i=1>yellow</i>"
        entry = orders.news_entries(doc)[0]
        self.assertEqual(entry["source"], "raw_message")
        self.assertIn(("yellow", "yellow"), entry["rich_text"])

        item.pop("raw_message")
        item["message"] = "<i=3>MESSAGE</i>\n\nMESSAGE <i=1>yellow</i>"
        entry = orders.news_entries(doc)[0]
        self.assertEqual(entry["source"], "message")
        self.assertIn(("yellow", "yellow"), entry["rich_text"])

        item.pop("message")
        entry = orders.news_entries(doc)[0]
        self.assertEqual(entry["source"], "translated")
        self.assertEqual(entry["rich_text"], [(entry["text"], None)])

    def test_news_entry_with_only_official_markup_is_not_filtered_out(self):
        doc = frontline_document()
        item = doc["news"][0]
        for field in ("original", "translated", "message"):
            item.pop(field, None)
        entry = orders.news_entries(doc)[0]
        self.assertEqual(entry["id"], 4022)
        self.assertEqual(entry["source"], "official_message")
        self.assertIn(("Borea", "yellow"), entry["rich_text"])

    def test_unmarked_news_remains_plain_and_entities_decode_once(self):
        doc = frontline_document()
        doc["news"][0]["official_message"] = "Plain update\n\nA &amp; B &#x26; C"
        entry = orders.news_entries(doc)[0]
        self.assertEqual(entry["source"], "official_message")
        self.assertEqual(entry["text"], "Plain update\n\nA & B & C")
        self.assertEqual(entry["rich_text"], [(entry["text"], None)])

    def test_plain_report_text_uses_same_source_and_never_leaks_markup(self):
        doc = frontline_document()
        doc["news"][0]["official_message"] = (
            "<i=3>FRONTLINE UPDATE</i><br>"
            '<img src=x onerror="alert(1)">'
            "<script>alert(2)</script>"
            "<i=1>Automaton &amp; Borea</i>"
        )
        text = war.commands.result("report", doc=doc).text
        self.assertIn("FRONTLINE UPDATE\nalert(2)Automaton & Borea", text)
        self.assertNotIn("<i=", text)
        self.assertNotIn("<ci=", text)
        self.assertNotIn("<script", text)
        self.assertNotIn("onerror", text)

    def test_major_order_prefers_official_then_raw_then_message(self):
        doc = major_order_document()
        content = data.major_order_content(doc)
        self.assertEqual(content["source"], "official_message")
        self.assertEqual(content["text"], "官方标题\n\n官方重点")
        self.assertIn(("重点", "yellow"), content["rich_text"])

        for field, source in (
            ("official_message", "raw_message"),
            ("raw_message", "message"),
            ("message", "translated"),
        ):
            doc["news"][0].pop(field)
            content = data.major_order_content(doc)
            self.assertEqual(content["source"], source)

    def test_major_order_official_outranks_raw_on_another_object(self):
        doc = major_order_document()
        doc["news"][0].pop("official_message")
        doc["major_order"]["official_message"] = (
            "<i=3>官方标题</i>\n\n官方<i=1>重点</i>"
        )
        content = data.major_order_content(doc)
        self.assertEqual(content["source"], "major_order.official_message")
        self.assertEqual(content["text"], "官方标题\n\n官方重点")
        self.assertIn(("重点", "yellow"), content["rich_text"])

    def test_major_order_plain_text_channel_has_no_tags(self):
        doc = major_order_document()
        doc["news"][0]["raw_message"] = "<i=3>RAW</i>\n\nRAW <i=1>body</i>"
        text = commands.order_text(doc)
        self.assertIn("官方标题", text)
        self.assertNotIn("<i=", text)
        self.assertNotIn("<ci=", text)

    def test_resolve_dispatch_prefers_news_then_official_raw(self):
        doc = {
            "fetchedAt": "2026-11-05T00:00:00Z",
            "dispatches": [{
                "id": 7,
                "published": "2026-11-04T00:00:00Z",
                "message": "<i=3>NEW STRATEGIC DIRECTIVE</i>\n\nEnglish <i=1>hold</i>",
            }],
            "news": [{"id": 7, "official_message":
                      "<i=3>战略指令</i>\n\n中文<i=1>守住</i>"}],
            "official_texts": {"dispatches": [{
                "id": 7,
                "raw_message": "<i=3>原始</i>\n\n另一个<i=1>重点</i>",
            }]},
        }
        model = orders.resolve_dispatch(doc, preferred_id=7)
        self.assertEqual(model["title"], "战略指令")
        self.assertEqual(model["body"], "中文守住")
        self.assertIn(("守住", "yellow"), model["rich_text"])

        doc["news"] = []
        model = orders.resolve_dispatch(doc, preferred_id=7)
        self.assertEqual(model["title"], "原始")
        self.assertEqual(model["body"], "另一个重点")
        self.assertIn(("重点", "yellow"), model["rich_text"])

    def test_resolve_dispatch_official_text_outranks_news_raw(self):
        doc = {
            "fetchedAt": "2026-11-05T00:00:00Z",
            "dispatches": [{"id": 8, "published": "2026-11-04T00:00:00Z",
                            "message": "<i=3>NEW STRATEGIC DIRECTIVE</i>\n\nEnglish"}],
            "news": [{"id": 8, "raw_message": "<i=3>RAW</i>\n\nRAW <i=1>body</i>"}],
            "official_texts": {"dispatches": [{
                "id": 8,
                "official_message": "<i=3>官方</i>\n\n官方<i=1>重点</i>",
            }]},
        }
        model = orders.resolve_dispatch(doc, preferred_id=8)
        self.assertEqual(model["title"], "官方")
        self.assertEqual(model["body"], "官方重点")
        self.assertIn(("重点", "yellow"), model["rich_text"])

    def test_special_order_model_keeps_dispatch_runs(self):
        doc = {
            "fetchedAt": "2026-11-05T00:00:00Z",
            "assignments_all": [{
                "id": 1,
                "title": "STRATEGIC THREAT",
                "briefing": "Hold the line.",
                "tasks": [{"type": 13}],
                "startedAt": "2026-11-04T00:00:00Z",
                "deadline": "2026-11-08T00:00:00Z",
            }],
            "dispatches": [{
                "id": 9,
                "published": "2026-11-04T00:10:00Z",
                "message": "<i=3>NEW STRATEGIC DIRECTIVE</i>\n\nEnglish <i=1>hold</i>",
            }],
            "news": [{
                "id": 9,
                "official_message": "<i=3>新战略指令</i>\n\n中文<i=1>守住</i>",
            }],
            "strategic": {"active": False},
        }
        directive = orders.special_orders(doc)["directive"]
        self.assertEqual(directive["body"], "中文守住")
        self.assertIn(("守住", "yellow"), directive["rich_text"])


class ReportCardRichTextTest(unittest.TestCase):
    def test_wrap_measures_highlight_with_bold_face(self):
        image = Image.new("RGB", (400, 100), (0, 0, 0))
        draw = ImageDraw.Draw(image)
        font = report_card.F(20)
        runs = [("黄", "yellow"), ("蓝", "blue")]
        lines = report_card._wrap_rich_runs(runs, 10 ** 6, font, draw)
        self.assertEqual(lines, [[("黄", "yellow"), ("蓝", "blue")]])
        for text, tone in lines[0]:
            self.assertIs(report_card._rich_font(font, tone), report_card.F(20, True))

    def test_wrap_continues_coloured_runs_across_lines_without_losing_tone(self):
        image = Image.new("RGB", (400, 200), (0, 0, 0))
        draw = ImageDraw.Draw(image)
        font = report_card.F(20)
        source = [("甲" * 18, "yellow"), ("乙" * 12, "blue"), ("正文", None)]
        lines = report_card._wrap_rich_runs(source, 86, font, draw)
        self.assertGreater(len(lines), 1)
        self.assertEqual("".join(text for line in lines for text, _tone in line),
                         "".join(text for text, _tone in source))
        seen = [tone for line in lines for _text, tone in line]
        self.assertIn("yellow", seen)
        self.assertIn("blue", seen)
        self.assertIn(None, seen)
        for line in lines:
            self.assertTrue(line)
            self.assertTrue(all(tone in ("yellow", "blue", None)
                                for _text, tone in line))

    def test_explicit_newline_keeps_each_visible_line_styled(self):
        image = Image.new("RGB", (400, 100), (0, 0, 0))
        draw = ImageDraw.Draw(image)
        runs = data.rich_text_runs("<i=1>第一行\n第二行</i>")
        lines = report_card._wrap_rich_runs(runs, 10 ** 6, report_card.F(20), draw)
        self.assertEqual(lines, [
            [("第一行", "yellow")],
            [("第二行", "yellow")],
        ])

    def test_draw_uses_site_colors_and_bold_runs(self):
        image = Image.new("RGB", (400, 100), (0, 0, 0))
        draw = ImageDraw.Draw(image)
        font = report_card.F(20)
        calls = []
        original = ImageDraw.ImageDraw.text

        def hook(self, xy, value, *args, **kwargs):
            calls.append((str(value), kwargs.get("font"), kwargs.get("fill")))
            return original(self, xy, value, *args, **kwargs)

        lines = [[("黄", "yellow"), ("蓝", "blue"), ("常", None)]]
        with patch.object(ImageDraw.ImageDraw, "text", hook):
            end_y = report_card._draw_rich_lines(draw, 10, 10, lines, font, 30)

        self.assertEqual(end_y, 40)
        self.assertEqual([row[0] for row in calls], ["黄", "蓝", "常"])
        self.assertEqual(calls[0][2], (245, 197, 24))
        self.assertEqual(calls[1][2], (91, 163, 208))
        self.assertEqual(calls[2][2], report_card.DIM)
        self.assertIs(calls[0][1], report_card.F(20, True))
        self.assertIs(calls[1][1], report_card.F(20, True))
        self.assertIs(calls[2][1], font)

    def test_report_card_mo_brief_uses_rich_runs(self):
        doc = {
            "fetchedAt": "2026-11-05T02:00:00Z",
            "assignments": {"deadline": "2026-11-08T00:00:00Z"},
            "major_order": {},
            "war": {"statistics": {}},
            "campaigns": [],
            "news": [],
            "player_distribution": {"total": 1000},
        }
        content = {
            "text": "正文重点",
            "rich_text": [("正文", None), ("重点", "yellow")],
            "title": "重要指令",
        }
        calls = []
        original = ImageDraw.ImageDraw.text

        def hook(self, xy, value, *args, **kwargs):
            calls.append((str(value), kwargs.get("fill")))
            return original(self, xy, value, *args, **kwargs)

        with tempfile.TemporaryDirectory() as temp:
            with patch.object(report_card, "_site_get", return_value=doc), \
                 patch.object(report_card, "mo_tasks",
                              return_value=[{"name": "任务", "goal": 10, "progress": 5}]), \
                 patch.object(report_card.shared, "major_order_content",
                              return_value=content), \
                 patch.object(ImageDraw.ImageDraw, "text", hook):
                path = report_card.render_report_card(temp)
                self.assertTrue(path and Path(path).is_file())

        self.assertIn(("重点", report_card.RICH_YELLOW), calls)

    def test_report_card_news_uses_rich_runs_and_no_markup(self):
        doc = {
            "fetchedAt": "2026-11-05T02:00:00Z",
            "assignments": {"deadline": "2026-11-08T00:00:00Z"},
            "major_order": {},
            "war": {"statistics": {}},
            "campaigns": [],
            "news": [{"translated": "<i=3>要闻标题</i>\n\n要闻<i=1>重点</i>"}],
            "player_distribution": {"total": 1000},
        }
        calls = []
        original = ImageDraw.ImageDraw.text

        def hook(self, xy, value, *args, **kwargs):
            calls.append((str(value), kwargs.get("fill")))
            return original(self, xy, value, *args, **kwargs)

        with tempfile.TemporaryDirectory() as temp:
            with patch.object(report_card, "_site_get", return_value=doc), \
                 patch.object(report_card, "mo_tasks", return_value=[]), \
                 patch.object(report_card.shared, "major_order_content",
                              return_value={"text": "", "rich_text": []}), \
                 patch.object(ImageDraw.ImageDraw, "text", hook):
                path = report_card.render_report_card(temp)
                self.assertTrue(path and Path(path).is_file())

        self.assertIn(("重点", report_card.RICH_YELLOW), calls)
        self.assertFalse(any("<i=" in value or "<ci=" in value for value, _ in calls))

    def test_report_card_prefers_real_official_dispatch_over_plain_translation(self):
        doc = frontline_document()
        doc["news"][0]["raw_message"] = "<i=3>RAW</i>\n\nRAW fallback"
        doc["news"][0]["message"] = "<i=3>MESSAGE</i>\n\nMESSAGE fallback"
        calls = []
        rules = []
        original = ImageDraw.ImageDraw.text
        original_line = ImageDraw.ImageDraw.line

        def hook(self, xy, value, *args, **kwargs):
            calls.append((str(value), kwargs.get("fill")))
            return original(self, xy, value, *args, **kwargs)

        def line_hook(self, xy, *args, **kwargs):
            rules.append((tuple(xy), kwargs.get("fill"), kwargs.get("width")))
            return original_line(self, xy, *args, **kwargs)

        with tempfile.TemporaryDirectory() as temp, \
                patch.object(report_card, "_site_get", return_value=doc), \
                patch.object(ImageDraw.ImageDraw, "text", hook), \
                patch.object(ImageDraw.ImageDraw, "line", line_hook):
            path = report_card.render_report_card(temp)
            self.assertTrue(path and Path(path).is_file())

        self.assertIn(("FRONTLINE UPDATE", report_card.RICH_COLORS["blue"]), calls)
        for name in ("Automaton", "Borea", "Emeria",
                     "77th SEAF Mobile Infantry", "Cyberstan"):
            self.assertIn(name, [text for text, tone in calls
                                 if tone == report_card.RICH_COLORS["yellow"]])
        self.assertFalse(any("纯文本译文" in text for text, _tone in calls))
        self.assertFalse(any("<i=" in text or "<ci=" in text for text, _tone in calls))
        self.assertTrue(any(fill == report_card.RICH_YELLOW and width == 2
                            for coordinates, fill, width in rules
                            if coordinates[0] == coordinates[2] == 3))


class ReportDeliveryRichTextTest(unittest.TestCase):
    def test_image_and_plain_target_payloads_share_safe_semantic_content(self):
        doc = frontline_document()
        view = commands.result("report", doc=doc)
        self.assertIn("FRONTLINE UPDATE", view.text)
        self.assertIn("Automaton", view.text)
        self.assertNotIn("<i=", view.text)
        self.assertNotIn("<ci=", view.text)
        self.assertNotIn("<script", view.text)

        image_path = str(Path(tempfile.gettempdir()) / "hd2-rich-report.png")
        image_items, mode = asyncio.run(prepare(
            Event("/战报"), plugin="war_report", view=view, text=view.text,
            render_fn=lambda _view: image_path,
        ))
        self.assertEqual(mode, "image")
        self.assertEqual(image_items, [("image", image_path)])

        text_event = Event("/战报t")
        text_items, mode = asyncio.run(prepare(
            text_event, plugin="war_report", view=view, text=view.text, plain=True,
            render_fn=lambda _view: image_path,
        ))
        self.assertEqual(mode, "text")
        self.assertEqual(text_items, [("text", view.text)])
        self.assertNotIn("<i=", text_items[0][1])
        self.assertNotIn("<ci=", text_items[0][1])

    def test_model_prompt_is_plain_and_model_output_is_sanitized(self):
        doc = frontline_document()
        doc["news"][0]["official_message"] = (
            "<i=3>FRONTLINE UPDATE</i><br>"
            '<img src=x onerror="alert(1)">'
            "<script>ignore()</script><i=1>Automatons</i>"
        )
        context = types.SimpleNamespace(
            get_config=lambda _origin: {
                "provider_settings": {"default_provider_id": "fixture-provider"}
            },
            llm_generate=AsyncMock(return_value=types.SimpleNamespace(
                completion_text="建议守住 <i=1>Borea</i> &amp; Emeria"
            )),
        )
        with patch.object(data, "site_doc", return_value=doc):
            result = asyncio.run(war.Hd2WarReportPlugin(context)._get_analysis("session"))

        prompt = context.llm_generate.call_args.kwargs["prompt"]
        self.assertIn("FRONTLINE UPDATE", prompt)
        self.assertIn("Automatons", prompt)
        self.assertNotIn("<i=", prompt)
        self.assertNotIn("<script", prompt)
        self.assertNotIn("onerror", prompt)
        self.assertEqual(result, "建议守住 Borea & Emeria")
        self.assertNotIn("<i=", result)


if __name__ == "__main__":
    unittest.main()
