"""Table display regressions, including the enemy-attack template's empty fields."""
import copy
from io import BytesIO
import tempfile
import unittest
from unittest.mock import patch

from framework import install
install()
from astrbot_plugin_hd2_wiki import tables, wiki_card
from astrbot_plugin_hd2_wiki.layout import plan_columns, table_breaks
from astrbot_plugin_hd2_wiki.table_display import compact, display_cells


def attack(title, damage):
    # Reduced reproduction of 阿尔法指挥官, revision 15555 (2026-11-08).
    # Hidden template rows remain in the extracted source; display omits only
    # empty data, not arbitrary CSS-hidden nonempty cells.
    return f'''<div class="biome-box"><div class="MPheading">{title}</div>
    <table class="enemy-attack-stats">
      <tr><th>属性</th><th colspan="2">数值</th></tr>
      <tr style="display:none"><th colspan="3">射弹伤害</th></tr>
      <tr style="display:none"><th>标准伤害</th><td colspan="2"></td></tr>
      <tr><th colspan="3">近战伤害</th></tr>
      <tr><th>标准伤害</th><td colspan="2">{damage}</td></tr>
      <tr><th>击退力</th><td colspan="2">0</td></tr>
      <tr><th>元素</th><td colspan="2"> </td></tr>
      <tr><th colspan="3">施加状态</th></tr>
      <tr><th colspan="3">状态效果伤害</th></tr>
      <tr><th>标准伤害</th><td colspan="2"></td></tr>
    </table></div>'''


class WikiTableTests(unittest.TestCase):
    def test_balanced_columns_leave_whole_tables_together_and_in_order(self):
        breaks = {100: None}
        for top, bottom in ((100, 400), (400, 750), (750, 1000)):
            table_breaks(breaks, [(top, bottom, (top, top + 15), [top + 15, top + 100, bottom])], 700)
        self.assertEqual(plan_columns(1100, breaks, 700), [(0, 400, None), (400, 1100, None)])
        self.assertEqual(plan_columns(1100, breaks, 1200), [(0, 1100, None)])

    def test_long_table_repeats_the_actual_header_pixels_in_one_png(self):
        rows = [['属性', '值']] + [[f'行{n}', str(n)] for n in range(19)]
        table = {'section': '属性表', 'rows': rows, 'headers': [[True, True]] + [[True, False]] * 19}
        value = {'status': 'resolved', 'title': '测试', 'text': '正文', 'url': 'https://example.test',
                 'tables': [table], 'blocks': [('table', 0)]}
        compose = wiki_card.compose_pages
        observed = []

        def verify(img, height, **opts):
            columns = opts['columns']
            self.assertEqual((columns[0][0], columns[-1][1]), (0, height))
            self.assertEqual([s for s, _, _ in columns[1:]], [e for _, e, _ in columns[:-1]])
            canvas = compose(img, height, **opts)
            for i, (start, end, header) in enumerate(columns):
                if header is None:
                    continue
                ht, hb = header
                x = i * (img.width + 24)
                observed.append(start)
                self.assertEqual(canvas.crop((x, 56, x + img.width, 56 + hb - ht)).tobytes(),
                                 img.crop((0, ht, img.width, hb)).tobytes())
                self.assertEqual(canvas.crop((x, 56 + hb - ht, x + img.width, 56 + hb - ht + end - start)).tobytes(),
                                 img.crop((0, start, img.width, end)).tobytes())
            return canvas

        with patch.object(wiki_card, 'WIKI_COLUMN_HEIGHT', 340), patch.object(wiki_card, 'compose_pages', side_effect=verify):
            raw = wiki_card.render_wiki_card('测试', data=value)
        self.assertGreaterEqual(len(observed), 2)
        with wiki_card.Image.open(BytesIO(raw)) as image:
            self.assertEqual(image.format, 'PNG')
            self.assertGreater(image.width, wiki_card.W)
            image.verify()

    def test_article_render_keeps_source_order_and_omits_empty_fields_and_captions(self):
        html = '''<nav>站点导航</nav><div class="mw-parser-output"><div class="toc">目录</div>
          <p>表格之前</p><div class="druid-infobox"><div class="druid-main-image"><img data-src="/lead.png"></div>
          <div class="druid-section-container"><div class="druid-section">空属性分类</div>
          <div class="druid-row"><div class="druid-label">空属性</div><div class="druid-data">&nbsp;&#8203;</div></div></div>
          <div class="druid-section-container"><div class="druid-section">基础信息</div>
          <div class="druid-row"><div class="druid-label">击退力</div><div class="druid-data">0</div></div></div></div>
          <h2>武器配置<span class="mw-editsection">编辑</span></h2>''' + attack('抓挠', '55') + '''
          <div class="biome-box"><div class="MPheading">没有数据的招式</div>
          <table class="enemy-attack-stats"><tr><th>属性</th><th>数值</th></tr><tr><th>空字段</th><td></td></tr></table></div>
          <ol start="3"><li>表格之后<ul><li>子项目</li></ul></li></ol></div><p>站点页脚</p>'''
        article = tables.read_article(html, 30000)
        self.assertEqual(article['thumb'], '/lead.png')
        self.assertEqual(article['blocks'], [
            ('text', '表格之前'), ('heading', '基础信息'), ('field', '击退力：0'), ('heading', '武器配置'),
            ('table', 0), ('table', 1), ('item', '3. 表格之后'), ('item', '• 子项目')])
        labels = []
        original = wiki_card.ImageDraw.ImageDraw.text

        def record(draw, xy, label, *args, **kwargs):
            labels.append(str(label))
            return original(draw, xy, label, *args, **kwargs)

        value = {**article, 'status': 'resolved', 'title': '测试', 'rev': '1', 'url': 'https://example.test',
                 'thumb': None, 'text': '原始摘要里含有空字段'}
        with patch.object(wiki_card.ImageDraw.ImageDraw, 'text', record):
            png = wiki_card.render_wiki_card('测试', data=value)
        self.assertTrue(png.startswith(b'\x89PNG'))
        expected = ['表格之前', '基础信息', '击退力：0', '武器配置', '抓挠', '55', '0', '3. 表格之后', '• 子项目']
        self.assertEqual([v for v in labels if v in expected], expected)
        for label in ('射弹伤害', '施加状态', '没有数据的招式', '空字段', '空属性', '空属性分类', value['text']):
            self.assertNotIn(label, labels)

    def test_enemy_sections_values_names_and_source_are_preserved(self):
        source, bad = tables.extract('<h2>武器配置<span class="mw-editsection">编辑</span></h2>'
                                    + attack('抓挠', '55') + attack('野蛮冲撞', '70'))
        before = copy.deepcopy(source)
        self.assertEqual(bad, 0)
        views = [compact(t) for t in source]
        self.assertEqual([t['title'] for t in views], ['抓挠', '野蛮冲撞'])
        self.assertEqual(views[0]['section'], '武器配置')
        self.assertEqual(views[0]['rows'], [
            ['属性', '数值'], ['近战伤害', '近战伤害'], ['标准伤害', '55'], ['击退力', '0']])
        self.assertEqual(views[1]['rows'][2], ['标准伤害', '70'])
        self.assertEqual(display_cells(views[0], 1), ['近战伤害', ''])
        self.assertEqual(source, before)

    def test_explicit_values_are_not_mistaken_for_missing(self):
        values = ['0', '0%', '0 (震荡)', '无', '否', '未知', 'None', 'No', 'N/A', '-', '—']
        body = ''.join(f'<tr><th>值{i}</th><td>{v}</td></tr>' for i, v in enumerate(values))
        body += '<tr><th>未填</th><td>&nbsp;\u200b</td></tr>'
        source, _ = tables.extract('<table><tr><th>属性</th><th>值</th></tr>' + body + '</table>')
        view = compact(source[0])
        self.assertEqual([r[1] for r in view['rows'][1:]], values)

    def test_empty_table_and_orphan_groups_are_omitted(self):
        source, _ = tables.extract('''<table>
          <tr><th>属性</th><th>值</th></tr><tr><th colspan="2">空分类</th></tr>
          <tr><th>伤害</th><td> </td></tr></table>''')
        self.assertIsNone(compact(source[0]))
        self.assertEqual(len(source[0]['rows']), 3)
        blank, _ = tables.extract('<table><tr><th> </th><th>&nbsp;</th></tr></table>')
        self.assertIsNone(compact(blank[0]))

    def test_multi_level_headers_and_rowspans_keep_value_ownership(self):
        source, _ = tables.extract('''<table>
          <tr><th rowspan="2">部位</th><th colspan="2">伤害</th><th rowspan="2">空列</th></tr>
          <tr><th>标准</th><th>耐久</th></tr>
          <tr><th rowspan="2">头部</th><td>55</td><td>55</td><td></td></tr>
          <tr><td>70</td><td>65</td><td></td></tr></table>''')
        view = compact(source[0])
        self.assertEqual(view['rows'], [
            ['部位', '伤害', '伤害'], ['部位', '标准', '耐久'], ['头部', '55', '55'], ['头部', '70', '65']])
        self.assertEqual(display_cells(view, 2), ['头部', '55', '55'])
        self.assertEqual(view['origins'][3][0], [2, 0])

    def test_header_hierarchy_retains_table_title_but_not_empty_section(self):
        source, _ = tables.extract('''<table>
          <tr><th colspan="2">整表名称</th></tr><tr><th colspan="2">空分类</th></tr>
          <tr><th>空字段</th><td></td></tr><tr><th colspan="2">有效分类</th></tr>
          <tr><th>伤害</th><td>1</td></tr><tr><th colspan="2">末尾空分类</th></tr></table>''')
        self.assertEqual([r[0] for r in compact(source[0])['rows']], ['整表名称', '有效分类', '伤害'])

    def test_image_only_values_and_known_td_field_labels(self):
        source, _ = tables.extract('''<table class="table-weapon-stats">
          <tr><th colspan="2">武器</th></tr><tr><td>空字段</td><td></td></tr>
          <tr><td>图标</td><td><img alt="中甲" src="x"></td></tr>
          <tr><td>示意图</td><td><img src="x"></td></tr></table>''')
        self.assertEqual(compact(source[0])['rows'], [
            ['武器', '武器'], ['图标', '中甲'], ['示意图', '图片（见原文）']])

    def test_unknown_layouts_are_not_guessed_and_hidden_real_data_survives(self):
        source, _ = tables.extract('''<table><tr hidden style="display:none"><td>0</td><td></td></tr>
          <tr><td>未知布局中的文字</td><td></td></tr></table>''')
        self.assertEqual(compact(source[0])['rows'], [['0'], ['未知布局中的文字']])
        for overrides in ({'unsupported': True}, {'headers': []}):
            value = {**source[0], **overrides}
            self.assertEqual(compact(value), value)

    def test_padded_headers_and_all_th_data_are_not_lost(self):
        source, _ = tables.extract('''<table><tr><th>部位</th><th>生命值</th></tr>
          <tr><td>头部</td><td>250</td><td>额外说明</td></tr></table>
          <table><tr><th>伤害</th><th>100</th></tr></table>''')
        self.assertEqual(compact(source[0])['rows'], source[0]['rows'])
        self.assertEqual(compact(source[1]), source[1])

    def test_explicit_export_keeps_distinct_attacks_and_their_values(self):
        source, _ = tables.extract('<h2>武器配置</h2>' + attack('抓挠', '55') + attack('野蛮冲撞', '70'))
        value = {'status': 'resolved', 'title': '测试怪物', 'url': 'https://example.test',
                 'rev': '15555', 'text': '测试摘要', 'table_status': 'available', 'tables': source}
        labels = []
        original = wiki_card.ImageDraw.ImageDraw.text

        def record(draw, xy, label, *args, **kwargs):
            labels.append(str(label))
            return original(draw, xy, label, *args, **kwargs)

        with tempfile.TemporaryDirectory() as temp, patch.object(wiki_card.ImageDraw.ImageDraw, 'text', record):
            first = wiki_card.render_wiki_card('测试怪物', temp, value)
            with wiki_card.Image.open(first) as img:
                self.assertEqual(img.width, wiki_card.W)
                self.assertLess(img.height, 1100)
            self.assertIn('武器配置 · 抓挠', labels)
            self.assertIn('武器配置 · 野蛮冲撞', labels)
            self.assertIn('55', labels)
            self.assertIn('70', labels)
            self.assertEqual(labels.count('近战伤害'), 2)
            self.assertNotIn('射弹伤害', labels)
            self.assertTrue(any('已收起空字段' in s for s in labels))
            value['tables'][0]['title'] = '新攻击名'
            second = wiki_card.render_wiki_card('测试怪物', temp, value)
            self.assertNotEqual(first, second)


if __name__ == '__main__':
    unittest.main()
