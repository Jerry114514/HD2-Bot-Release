# -*- coding: utf-8 -*-
"""common.ui 基建：Token 感知换行、流式画布测高与缓存页脚。"""
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from test_core import ROOT  # noqa: F401  (adds project root and plugins to sys.path)

from PIL import Image, ImageDraw

from astrbot_plugin_hd2_common.ui import layout, pages, typography
from astrbot_plugin_hd2_common import paths
from astrbot_plugin_hd2_common.ui import card_cache
from astrbot_plugin_hd2_common.ui import tokens as T


class WrapTests(unittest.TestCase):
    def setUp(self):
        self.img = Image.new("RGB", (16, 16))
        self.dr = ImageDraw.Draw(self.img)
        self.font = T.F(14)

    def test_tokens_keep_units_whole(self):
        self.assertEqual(layout.tokens("50%"), ["50%"])
        self.assertEqual(layout.tokens("AR-23 发"), ["AR-23", " ", "发"])
        self.assertEqual(layout.tokens("X-45"), ["X-45"])

    def test_wrap_never_splits_percent_or_word(self):
        lines = layout.wrap_runs(self.dr, [("进度 50% 达成 AR-23", None)], self.font, 70)
        texts = ["".join(tok for tok, _ in line) for line in lines]
        self.assertTrue(any("50%" in line for line in texts))
        self.assertTrue(any("AR-23" in line for line in texts))

    def test_mixed_fonts_measure_the_actual_ink_and_preserve_word_boundaries(self):
        body = T.F(19)
        bold = T.F(19, True)
        runs = [("请观察 PL", False), ("AS-1", True), (" 的 50%/h。\n\n更多：", False),
                ("x" * 57, True)]
        width = 119
        block = typography.measure(self.dr, runs, body, width, font_for=lambda style: bold if style else body,
                                   color_for=lambda _: None)
        lines = ["".join(p[0] for p in parts) for _, parts in block.lines]
        self.assertTrue(any("PLAS-1" in line for line in lines))
        self.assertTrue(any("50%/h。" in line for line in lines))
        self.assertEqual("".join(lines).count("x"), 57)
        self.assertFalse(any(line.startswith("。") for line in lines))
        for baseline, parts in block.lines:
            self.assertLessEqual(sum(p[3] for p in parts), width)
            for text, font, _, _ in parts:
                bbox = self.dr.textbbox((0, baseline), text, font=font, anchor="ls")
                self.assertGreaterEqual(bbox[1], 0)
                self.assertLessEqual(bbox[3], block.height)
        idx = next(i for i, line in enumerate(lines) if line.startswith("更多"))
        baselines = [b for b, _ in block.lines]
        self.assertGreater(baselines[idx] - baselines[idx-1], baselines[-1] - baselines[-2])

    def test_ellipsize_stays_within_width(self):
        out = layout.ellipsize(self.dr, "超长中文名称测试文本", self.font, 40)
        self.assertTrue(out.endswith("…"))
        self.assertLessEqual(self.dr.textlength(out, font=self.font), 40)


class CanvasTests(unittest.TestCase):
    def test_layout_is_monotonic_and_height_matches(self):
        c = layout.Canvas()
        start = c.y
        c.header("银河战争速报", "GALACTIC WAR REPORT")
        self.assertGreater(c.y, start)
        after_header = c.y
        c.section("重要指令", "MAJOR ORDER")
        c.kpi([("在线指挥官", "62,480", "3 战区活跃"), ("MO 进度", "2/3", "74.2%")], cols=2, h=96)
        self.assertGreater(c.y, after_header)
        c.banner("结论前置", "结论", tone="cyan")
        c.rows([("项目", "值"), ("项目二", "值二")], row_h=44)
        c.chips(["战略指令", "战略机遇", "次要指令"])
        img, height = c.done()
        self.assertEqual(img.width, T.W)
        self.assertGreaterEqual(height, c.y)
        self.assertLessEqual(height, T.TALL)


class PagesTests(unittest.TestCase):
    def test_shared_render_lock_released_after_concurrent_requests(self):
        with tempfile.TemporaryDirectory() as temp:
            out = os.path.join(temp, "card.png")
            calls = Mock(return_value=80)
            def render(_):
                return pages.render_cached(out, "", "shared", calls, width=320, tall=110)
            with ThreadPoolExecutor(max_workers=4) as pool:
                files = list(pool.map(render, range(8)))
            self.assertEqual(len(set(files)), 1)
            calls.assert_called_once()
            self.assertNotIn(os.path.abspath(files[0]), pages._render_locks)

    def test_prune_old_generated_pairs_preserves_recent_uploads_and_exports(self):
        with tempfile.TemporaryDirectory() as temp, \
                patch.dict(os.environ, {"HD2_PLUGIN_DATA_DIR": temp}), \
                patch.dict(paths._RESOLVED, {}, clear=True), \
                patch.object(card_cache, "MAX_CARDS", 2), \
                patch.object(card_cache, "SWEEP_INTERVAL", 0):
            cache = paths.plugin_cache_dir("astrbot_plugin_hd2_roll", create=True)
            export = Path(temp, "gallery")
            def render(directory, revision):
                return Path(pages.render_cached(str(directory / "card.png"), "", revision,
                                                lambda dr, img: 70, width=320, tall=120))
            old = time.time() - card_cache.DELIVERY_GRACE - 100
            originals = [render(cache, str(i)) for i in range(4)]
            # All four references can still be used during the delivery grace.
            self.assertTrue(all(file.exists() for file in originals))
            for i, file in enumerate(originals):
                os.utime(str(file) + ".meta", (old + i, old + i))
            foreign = cache / "manual_1234567890abcdef.png"
            foreign.write_bytes(b"user-owned")
            foreign_meta = Path(str(foreign) + ".meta")
            foreign_meta.write_text("{}", encoding="utf-8")
            os.utime(foreign_meta, (old - 10, old - 10))
            self.assertEqual(render(cache, "0"), originals[0])
            self.assertTrue(originals[0].is_file())
            self.assertTrue(originals[3].is_file())
            self.assertFalse(originals[1].exists())
            self.assertFalse(Path(str(originals[1]) + ".meta").exists())
            self.assertFalse(originals[2].exists())
            self.assertEqual(foreign.read_bytes(), b"user-owned")
            self.assertTrue(foreign_meta.exists())

            exports = []
            for i in range(4):
                file = render(export, str(i))
                os.utime(str(file) + ".meta", (old, old))
                exports.append(file)
            self.assertTrue(all(file.is_file() for file in exports))

    def test_render_cached_single_page_and_caption(self):
        with tempfile.TemporaryDirectory() as temp:
            out = os.path.join(temp, "card.png")

            def draw(dr, img):
                dr.rectangle([0, 0, 40, 40], fill=T.AMBER)
                return 120

            path = pages.render_cached(out, out + ".meta", "ui-rev-1", draw,
                                       width=320, tall=600, caption="静态卡页脚")
            with Image.open(path) as image:
                self.assertEqual(image.width, 320)
                self.assertGreater(image.height, 120)
            again = pages.render_cached(out, out + ".meta", "ui-rev-1", draw,
                                        width=320, tall=600, caption="静态卡页脚")
            self.assertEqual(path, again)

    def test_render_cached_bumps_on_revision(self):
        with tempfile.TemporaryDirectory() as temp:
            out = os.path.join(temp, "card.png")

            def draw(dr, img):
                return 80

            first = pages.render_cached(out, out + ".meta", "rev-a", draw, width=320, tall=600)
            second = pages.render_cached(out, out + ".meta", "rev-b", draw, width=320, tall=600)
            self.assertNotEqual(first, second)


if __name__ == "__main__":
    unittest.main()
