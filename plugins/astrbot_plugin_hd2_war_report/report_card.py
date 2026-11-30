"""Compatibility entry points for war cards and existing offline render scripts."""
import os
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from astrbot_plugin_hd2_common.help_card import HELP_NOTES, HELP_SECTIONS, build_help_text, render_help_card
from astrbot_plugin_hd2_common.ui.components import paste_contain
from astrbot_plugin_hd2_common.ui.frame import label_value_row, progress_bar, section_label, stripe_band, wrap
from astrbot_plugin_hd2_common.ui.layout import ellipsize
from astrbot_plugin_hd2_common.ui.pages import save_pages
from astrbot_plugin_hd2_common.ui.tokens import BG, F, PAD, W
from astrbot_plugin_hd2_common.ui.typography import wrap_text
from astrbot_plugin_hd2_war_report.api_card import render_api_card
from astrbot_plugin_hd2_war_report.card_data import fmt, pct
from astrbot_plugin_hd2_war_report.campaign_cards import campaign_grid_columns, render_briefing_card, render_campaigns_card
from astrbot_plugin_hd2_war_report.order_cards import render_major_order_card, render_report_card
from astrbot_plugin_hd2_war_report.planet_card import draw_planet_card, planet_rate_view, render_planet_card
from astrbot_plugin_hd2_war_report.station_card import render_dss_card

def ImageOps_thumbnail(path, size):
    from PIL import Image, ImageOps
    with Image.open(path) as source:
        return ImageOps.contain(source.convert("RGBA"), (size, size))


if __name__ == "__main__":
    from astrbot_plugin_hd2_war_report.card_data import CACHE_DIR, OUT_NAME
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(CACHE_DIR, OUT_NAME)
    print("rendered:", render_report_card(os.path.dirname(os.path.abspath(out))))
