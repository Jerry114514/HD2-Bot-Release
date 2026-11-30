"""Render the same /战报 PNG as the installed plugin. Usage: python scripts/render_report_card.py [输出.png]."""
import shutil
import sys
from pathlib import Path

PLUGINS = Path(__file__).resolve().parents[1] / "plugins"
sys.path.insert(0, str(PLUGINS))
from astrbot_plugin_hd2_war_report.order_cards import render_report_card


def main():
    target = Path(sys.argv[1] if len(sys.argv) > 1 else "战报卡片样图.png").resolve()
    result = render_report_card()
    if not result:
        raise SystemExit("战报数据暂不可用，未生成样图。")
    target.parent.mkdir(parents=True, exist_ok=True)
    if Path(result).resolve() != target:
        shutil.copyfile(result, target)
    print(target)


if __name__ == "__main__":
    main()
