"""Offline command and cache regression tests for the December effect revision."""
import asyncio
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from test_integration import collect, planet, variant
from test_core import snapshot
from astrbot_plugin_hd2_common import data, effects, sources
from astrbot_plugin_hd2_war_report import planet_card


def live(eid, kind, types, values):
    return {"id": eid, "effectType": kind, "valueTypes": types, "values": values}


class EffectCommands(unittest.TestCase):
    def test_coverage(self):
        names = sources.load_effect_id_cn()
        details = effects.read_table("galactic_effects.json")
        params = effects.read_table("effect_values.json")
        self.assertEqual(set(names), set(map(int, details)))
        self.assertEqual(set(names) - {1184, 1185}, set(map(int, params["effects"])))
        self.assertEqual({int(i) for i, e in details.items() if e.get("historical")}, {1184, 1185})
        self.assertEqual({str(v["t"]) for v in params["effects"].values()}, set(params["types"]) - {"—"})
        self.assertEqual([names[i] for i in range(1311, 1315)],
                         ["虫窝世界", "轻度“阴霾”笼罩", "中度“阴霾”笼罩", "缺少飞行员"])
        self.assertEqual([params["effects"][i]["v"][1] for i in ("1439", "1440", "1441")], [3, 3, -90])
        self.assertEqual(details["1220"]["status"], "待补充")
        self.assertEqual(details["1184"]["status"], "仅英文")

    def test_planet_command(self):
        doc = snapshot()
        doc["planets"][0]["activeEffects"] = [
            1439, 1440, 1441, 1220, 1184, 1435, "1436", 99999, None, {}, [], True]
        doc["galacticWarEffects"] = [
            live(1441, 36, [4, 1], [4294006725, -67]),
            live(1220, 77, [1, 0], [27500, 0])]
        with patch.object(data, "site_doc", return_value=doc), patch.object(data, "planet_frames", return_value=[]), \
                patch("astrbot_plugin_hd2_common.tactical.compute_for", return_value=[]):
            event, result = asyncio.run(collect(planet.Hd2PlanetInfoPlugin(None), "/星球 X-45 文字"))
        self.assertTrue(event.stopped)
        text = result[0][1]
        for term in ["迷你核打击", "凝固汽油弹火力网", "减少67秒", "+2.75%", "燃烧地雷", "#99999"]:
            self.assertIn(term, text)
        self.assertEqual(text.count("机器人网络中队"), 2)  # label + first sentence
        self.assertNotIn("#V_TWO", text)

    def test_gloom_command_reads_inactive_link_from_same_snapshot(self):
        doc = snapshot()
        doc["planets"][0]["activeEffects"] = [1313]
        primary = live(1313, 21, [3, 1], [0, 42])
        for linked, expected in [([live(1314, 23, [2, 0], [35, 0])], "35"), ([], "[动态值]")]:
            payload = {"galacticWarEffects": [primary, *linked]}
            with self.subTest(expected=expected), patch.object(data, "site_doc", return_value=doc), \
                    patch.object(data, "planet_frames", return_value=[]), \
                    patch("astrbot_plugin_hd2_common.tactical.compute_for", return_value=[]), \
                    patch.object(data, "get_json", return_value=payload) as fetch:
                _, result = asyncio.run(collect(planet.Hd2PlanetInfoPlugin(None), "/星球 X-45 文字"))
                fetch.assert_called_once_with(sources.LIVE_API_URL, ttl=300, timeout=3)
                text = result[0][1]
                self.assertIn(f"撤离时间延长42秒，“飞鹰”重新装弹时间延长{expected}%", text)
                for stale in ("延长20%", "缺少飞行员", "#V_ONE", "#V_TWO"):
                    self.assertNotIn(stale, text)

    def test_gloom_missing_or_invalid_link_never_uses_catalog_number(self):
        primary = live(1313, 21, [3, 1], [0, 30])
        for row in [None, live(1314, 23, [2, 0], [0, 0]), live(1314, 23, [2, 0], [-35, 0]),
                    live(1314, 23, [4, 0], [35, 0]), live(1314, 32, [2, 0], [35, 0]),
                    live(1314, 23, [2, 0], [True, 0]), live(1314, 23, [2, 0], [35])]:
            with self.subTest(row=row):
                doc = {"galacticWarEffects": [primary, row]}
                text = effects.catalog(doc, [1313])[1313]["desc"]
                self.assertIn("撤离时间延长30秒，“飞鹰”重新装弹时间延长[动态值]%", text)
        with patch.object(data, "get_json", side_effect=OSError):
            self.assertEqual(effects.catalog({}, [1313])[1313]["desc"], "")

    def test_gloom_card_refreshes_when_only_link_changes(self):
        doc = snapshot()
        doc["planets"][0]["activeEffects"] = [1313]
        primary = live(1313, 21, [3, 1], [0, 30])
        rate = {"net": 0, "source_label": "测试"}
        with tempfile.TemporaryDirectory() as temp, patch.object(planet_card, "_site_get", return_value=doc), \
                patch.object(planet_card, "_render_cached", return_value="card.png") as render:
            for value in (20, 35, None):
                doc["galacticWarEffects"] = [primary]
                if value is not None:
                    doc["galacticWarEffects"].append(live(1314, 23, [2, 0], [value, 0]))
                planet_card.render_planet_card("X-45", out_dir=temp, rate=rate)
            revisions = [call.args[2] for call in render.call_args_list]
            self.assertEqual(len(set(revisions)), 3)

    def test_gloom_links_are_independent(self):
        doc = {"galacticWarEffects": [
            live(1315, 21, [3, 1], [0, 47]), live(1316, 23, [2, 0], [31, 0]),
            live(1317, 56, [2, 1], [-55, 0]), live(1320, 23, [2, 0], [37, 0])]}
        rows = effects.catalog(doc, [1315, 1318])
        self.assertIn("延长47秒，“飞鹰”重新装弹时间延长31%，拾取获得的弹药数量减少55%", rows[1315]["desc"])
        self.assertIn("重新装弹时间延长37%，拾取获得的弹药数量减少[动态值]%", rows[1318]["desc"])

    def test_variant_command(self):
        status = {"campaigns": [{"planetIndex": 45, "planet": {"name": "X-45"}}],
                  "planetActiveEffects": [{"index": 45, "galacticEffectId": i} for i in (1435, 1436, 1)]}
        with patch.object(variant, "_scan_cache", {"ts": 0, "data": {}}), \
                patch.object(variant, "_fetch_official", return_value=status):
            _, result = asyncio.run(collect(variant.Hd2VariantQueryPlugin(None), "/变种 机器人网络中队"))
        self.assertEqual(result[0][1].count("——机器人网络中队"), 1)
        self.assertIn("部分星球/效果尚未确认", result[0][1])

    def test_offline_stale_cache_and_invalid_parameters(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(planet_card, "CACHE_DIR", temp), \
                patch.object(planet_card, "_site_get", side_effect=OSError), \
                patch.object(data, "get_json", side_effect=OSError):
            Path(temp, "effect_id_cn.json").write_text(json.dumps({"1256": "旧译名", "99999": "补充"}))
            names, _ = planet_card._planet_intel()
            self.assertIn("掷弹兵防卫墙", names[1256])
            self.assertEqual(names[99999], "补充")
            self.assertEqual(effects.catalog({}, [1441])[1441]["desc"], "")
        for malformed in (None, [], [True, 1], [1, -90], [4294006725, "90"]):
            doc = {"galacticWarEffects": [None, live(1441, 36, [4, 1], malformed)]}
            self.assertEqual(effects.catalog(doc, [1441])[1441]["desc"], "")
        doc = {"galacticWarEffects": [live(1429, 72, [16, 2], [3478611010, 3000]),
                                      live(113, 63, [1, 0], [7, 0])]}
        catalog = effects.catalog(doc, [1429, 113])
        self.assertIn("+2,900%", catalog[1429]["desc"])
        self.assertIn("7个", catalog[113]["desc"])
        switched = {"galacticWarEffects": [live(1439, 32, [4, 1], [1402882285, 3])]}
        self.assertIn("凝固汽油弹火力网", effects.catalog(switched, [1439])[1439]["desc"])
