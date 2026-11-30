"""插件加载顺序回归：common 的导入必须排在 sys.path 引导之后。

AstrBot 按目录名顺序导入插件，`astrbot_plugin_hd2_btk` 排在
`astrbot_plugin_hd2_common` 之前；若在引导 `plugins` 父目录进 sys.path 之前
就 `from astrbot_plugin_hd2_common... import ...`，btk 会直接加载失败。
"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGINS = ROOT / "plugins"
BOOTSTRAP = "sys.path.insert("
COMMON_IMPORT = "from astrbot_plugin_hd2_common"
COMMON_INSTALL = "import astrbot_plugin_hd2_common"


def _first_index(lines, needle, *, top_level=False):
    for index, line in enumerate(lines):
        if needle not in line:
            continue
        if top_level and line[:1].strip():
            continue
        return index
    return None


class PluginBootstrapTests(unittest.TestCase):
    def test_common_imports_follow_path_bootstrap(self):
        offenders = []
        for path in sorted(PLUGINS.glob("astrbot_plugin_hd2_*/main.py")):
            if path.parent.name == "astrbot_plugin_hd2_common":
                continue
            lines = path.read_text(encoding="utf-8").splitlines()
            bootstrap = _first_index(lines, BOOTSTRAP)
            common = _first_index(lines, COMMON_IMPORT, top_level=True)
            if common is None:
                common = _first_index(lines, COMMON_INSTALL, top_level=True)
            if common is None:
                continue
            if bootstrap is None:
                # 目录名排在 common 之后的插件，靠加载顺序仍能工作（此处只约束
                # 显式自带引导的插件不要写反顺序；排序在 common 之前的另有用例）。
                if path.parent.name < "astrbot_plugin_hd2_common":
                    offenders.append(f"{path.parent.name}: import={common} bootstrap=None")
                continue
            if common < bootstrap:
                offenders.append(f"{path.parent.name}: import={common} bootstrap={bootstrap}")
        self.assertEqual([], offenders, "common 导入早于 sys.path 引导：" + "; ".join(offenders))

    def test_plugins_sorted_before_common_bootstrap_themselves(self):
        for path in sorted(PLUGINS.glob("astrbot_plugin_hd2_*/main.py")):
            name = path.parent.name
            if name >= "astrbot_plugin_hd2_common":
                continue
            lines = path.read_text(encoding="utf-8").splitlines()
            self.assertIsNotNone(
                _first_index(lines, BOOTSTRAP),
                f"{name} 按字母序先于 common 加载，必须自带 sys.path 引导",
            )


if __name__ == "__main__":
    unittest.main()
