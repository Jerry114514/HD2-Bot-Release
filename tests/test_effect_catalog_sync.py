import json
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
TABLES = ROOT / "tables"


class EffectCatalogSyncTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.names = json.loads(
            (TABLES / "effect_id_cn.json").read_text(encoding="utf-8")
        )
        cls.details = json.loads(
            (TABLES / "galactic_effects.json").read_text(encoding="utf-8")
        )
        cls.variables = json.loads(
            (TABLES / "hd2_variables.json").read_text(encoding="utf-8")
        )
        cls.values = json.loads(
            (TABLES / "effect_values.json").read_text(encoding="utf-8")
        )["effects"]

    def test_name_mapping_contains_reference_corrections(self):
        self.assertEqual(len(self.names), 254)
        expected = {
            "12": "额外奖励",
            "71": "情报包裹遭泄露",
            "113": "充足治疗剂",
            "121": "市场崩溃",
            "1137": "军械库扩充：RS-422 磁轨炮",
            "1178": "武器试验",
            "1186": "轻度“阴霾”笼罩",
            "1187": "“阴霾”",
            "1188": "重度“阴霾”笼罩",
            "1219": "星球抵抗度调整",
            "1222": "再生覆盖",
            "1303": "爆裂虫族变种",
            "1395": "终结族遏制体系+",
            "1400": "超级地球武装部队驻守",
            "1402": "无票者变种",
            "1435": "机器人网络中队",
            "1436": "机器人网络中队",
        }
        for effect_id, name in expected.items():
            self.assertEqual(self.names[effect_id], name)

    def test_arsenal_augmentation_titles_are_standalone(self):
        for effect_id, chinese in self.names.items():
            english = self.details.get(effect_id, {}).get("name", "")
            if english.upper().startswith("ARSENAL AUGMENTATION:"):
                self.assertTrue(
                    chinese.startswith("军械库扩充："),
                    (effect_id, english, chinese),
                )
                self.assertNotIn(chinese, {"装备试验", "武器试验"})

    def test_discord_history_and_fresh_unpack_updates_are_synchronized(self):
        for effect_id in ("1129", "1145", "1152", "1154", "1426", "1427", "1428", "1437", "1438"):
            self.assertEqual(self.names[effect_id], "武器试验")
            self.assertEqual(
                self.details[effect_id]["name"],
                "WEAPONS EXPERIMENTATION",
            )

        resolved = {
            "1129": "轨道激光炮战略配备可供所有绝地潜兵使用。",
            "1178": "FX-12 防护罩生成中继器战略配备可供所有绝地潜兵使用。",
            "1189": "“阴霾”云作用强度：+85%。",
            "1210": "绝地喷射舱空间优化强化资源在全部任务中自动激活。",
            "1289": "轨道炮攻击战略配备的冷却时间缩短120秒。",
            "1384": "EXO-51“伐木者”外骨骼装甲战略配备的冷却时间缩短35%。",
            "1423": "TD-110“风暴漩涡”战略配备可供所有绝地潜兵使用。",
            "1426": "飞鹰掠过战略配备可供所有绝地潜兵使用。",
            "1427": "轨道彩纸秀战略配备可供所有绝地潜兵使用。",
            "1428": "轨道炮攻击战略配备可供所有绝地潜兵使用。",
            "1429": "食腐虫生成调整：+2,900%。",
            "1437": "“飞鹰”凝固汽油弹空袭战略配备可供所有绝地潜兵使用。",
            "1438": "AX/FLAM-75“热狗”（AX/FLAM-75 HOT DOG）战略配备可供所有绝地潜兵使用。",
        }
        for effect_id, description in resolved.items():
            self.assertEqual(self.details[effect_id]["description_cn"], description)

        self.assertEqual(self.names["1189"], "“阴霾”云")
        self.assertEqual(self.names["1289"], "战略配备冷却时间调整")
        self.assertEqual(self.names["1429"], "敌方生成调整")
        self.assertEqual(self.values["1129"]["v"][1], 3)
        self.assertEqual(self.values["1426"]["v"], [2381989410, 4])
        self.assertEqual(self.values["1426"]["vt"], [4, 1])
        self.assertEqual(self.values["1427"]["vt"], [4, 1])
        self.assertEqual(len(self.values), 321)

    def test_corrected_effect_details_are_synchronized(self):
        self.assertEqual(
            self.details["1219"]["name"],
            "Planetary regen adjustment",
        )
        self.assertEqual(self.details["1222"]["name"], "Regen Override")
        self.assertIn("理论抵抗度 -1.00%", self.details["1219"]["description_cn"])
        self.assertEqual(
            self.details["1359"]["description_cn"],
            "机器人已向该星球部署了大量蹂躏者。请做好应对重甲敌军的准备。",
        )
        self.assertIn(
            "终结族的蟑龙变种",
            self.details["1306"]["description_cn"],
        )

    def test_botnet_squadron_effect_ids_are_synchronized(self):
        description = (
            "机器人网络中队正在这颗星球上威胁理应属于超级地球的领空。"
            "自动扫射机压制绝地潜兵的移动，而围攻巡洋舰负责释放轨道轰炸，"
            "其唯一目的就是破坏民主的光荣进军。"
        )
        for effect_id in ("1435", "1436"):
            self.assertEqual(self.names[effect_id], "机器人网络中队")
            self.assertEqual(
                self.details[effect_id],
                {
                    "galacticEffectId": int(effect_id),
                    "name": "BotNet Squadron",
                    "description_cn": description,
                },
            )

        entries = [
            entry
            for category in self.variables["categories"]
            for entry in category.get("entries", [])
        ]
        squadron = next(
            entry
            for entry in entries
            if entry["key"] == "BotNet Squadron"
        )
        self.assertEqual(squadron["cn"], "机器人网络中队")
        self.assertEqual(squadron["desc"], description)
        self.assertEqual(squadron["effect_ids"], [1435, 1436])
        self.assertEqual(
            {
                effect_id: (
                    self.values[effect_id]["t"],
                    self.values[effect_id]["vt"],
                    self.values[effect_id]["v"],
                )
                for effect_id in ("1435", "1436")
            },
            {
                "1435": (40, [16, 0], [3178831684, 0]),
                "1436": (71, [16, 0], [2780311998, 0]),
            },
        )

    def test_variable_catalog_uses_corrected_names_and_descriptions(self):
        entries = [
            entry
            for category in self.variables["categories"]
            for entry in category.get("entries", [])
        ]

        rupture = next(entry for entry in entries if 1303 in entry["effect_ids"])
        self.assertEqual(rupture["cn"], "爆裂虫族变种")
        self.assertIn("地下破土而出", rupture["desc"])

        devastator = next(
            entry for entry in entries if entry["key"] == "Devastator Surge"
        )
        self.assertEqual(devastator["cn"], "蹂躏者激增")
        self.assertIn("大量蹂躏者", devastator["desc"])

        hulk = next(entry for entry in entries if entry["key"] == "Hulk Surge")
        self.assertEqual(hulk["cn"], "巨型者激增")
        self.assertIn("大量敌方巨型者", hulk["desc"])

        tcs = next(
            entry
            for entry in entries
            if entry["key"] == "TERMINID CONTROL SYSTEM +"
        )
        self.assertEqual(tcs["cn"], "终结族遏制体系+")


if __name__ == "__main__":
    unittest.main()
