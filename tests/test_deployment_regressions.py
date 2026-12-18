import asyncio
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_core import ROOT, load_console
import hd2_config as cfg
import sync_plugins
from scripts import check, instance, launch, onebot_send_msg


class DeploymentTests(unittest.TestCase):
    def test_snowluma_start_prefers_its_bundled_node_runtime(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            node = root / ("node.exe" if os.name == "nt" else "node")
            entry = root / "index.mjs"
            launcher = root / ("launcher.bat" if os.name == "nt" else "launcher.sh")
            for path in (node, entry, launcher):
                path.write_text("fixture", encoding="utf-8")

            def setting(section, key, default=None):
                if (section, key) == ("snowluma", "dir"):
                    return str(root)
                if (section, key) == ("snowluma", "qq_exe"):
                    return ""
                return default

            with patch.object(launch, "_g", side_effect=setting), \
                 patch.object(launch.instance, "platform", return_value="napcat"), \
                 patch.object(launch, "port_listen", return_value=False), \
                 patch.object(launch, "wait_port", return_value=True), \
                 patch.object(launch.subprocess, "Popen") as popen:
                result = launch.start_snowluma()

            self.assertIn("SnowLuma 已启动", result)
            command = popen.call_args.args[0]
            self.assertEqual(command, [str(node), str(entry)])

    def test_market_config_survives_replacement_and_preserves_overrides(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory) / "data"
            package = data / "plugins" / "HD2-Bot-Release"
            package.mkdir(parents=True)
            old = package / "config.json"
            persistent = data / "plugin_data/astrbot_plugin_hd2_suite/config.json"
            with patch.dict(os.environ, {"HD2_PROJECT_DIR": str(package), "HD2_CONFIG": ""}):
                self.assertEqual(Path(cfg.config_path()), persistent)
                old.write_text('{"bot":{"groups":["original"]}}', encoding="utf-8-sig")
                self.assertEqual(cfg.get("bot", "groups"), ["original"])
                self.assertEqual(persistent.read_bytes(), old.read_bytes())
                persistent.write_text('{"bot":{"groups":["saved"]}}', encoding="utf-8")
                self.assertEqual(cfg.get("bot", "groups"), ["saved"])
                old.unlink()
                self.assertEqual(cfg.load_config(force=True)["bot"]["groups"], ["saved"])
                with patch.dict(os.environ, {"HD2_CONFIG": str(old)}):
                    self.assertEqual(cfg.config_path(), str(old))
            with patch.dict(os.environ, {"HD2_PROJECT_DIR": directory, "HD2_CONFIG": ""}):
                self.assertEqual(Path(cfg.config_path()), Path(directory) / "config.json")

    def test_preflight_accepts_configured_onebot_aliases(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ), \
                patch.object(check.subprocess, "run", return_value=SimpleNamespace(stdout="v22.0.0")):
            path = Path(directory) / "config.json"
            for mode in ("snowluma", "onebot", "napcat", "qq_official"):
                with self.subTest(mode=mode):
                    path.write_text(json.dumps({"bot": {"platform": mode}, "astrbot": {"data_dir": directory},
                                                "snowluma": {"access_token": "test"}}), encoding="utf-8")
                    with contextlib.redirect_stdout(io.StringIO()):
                        check.preflight(path)

    def test_configured_console_and_snowluma_entrypoints(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            python = root / "python.exe"
            snow = root / "protocol"
            config = {"bot": {}, "snowluma": {"dir": str(snow)}, "astrbot": {"python": str(python)}}
            path = root / "config.json"
            path.write_text(json.dumps(config), encoding="utf-8")
            with patch.dict(os.environ, {"HD2_PROJECT_DIR": directory, "HD2_CONFIG": str(path)}):
                exe = str(root / "pythonw.exe") if os.name == "nt" else str(python)
                console = {"ExecutablePath": exe, "Argv": [exe, "-X", "utf8", str(root/"scripts/hd2_webui.py")]}
                self.assertTrue(instance.matches(console, "webui"))
                protocol = {"ExecutablePath": str(root / "node"), "Argv": ["node", str(snow / "index.mjs")]}
                self.assertTrue(instance.matches(protocol, "napcat"))
                self.assertFalse(instance.matches({}, "napcat"))

    def test_sync_rolls_back_failed_replacement_and_can_retry(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            plugin = Path("astrbot_plugin_hd2_demo")
            source, target = root / "source/plugins" / plugin, root / "target"
            source.mkdir(parents=True)
            (target / plugin).mkdir(parents=True)
            for name in ("first.py", "new.py", "third.py"):
                (source / name).write_text("new", encoding="utf-8")
            for name in ("first.py", "third.py"):
                (target / plugin / name).write_text("old", encoding="utf-8")
            third = (target / plugin / "third.py").resolve()
            original_replace = Path.replace
            def replace(path, dest):
                if dest == third:
                    raise PermissionError("locked target")
                return original_replace(path, dest)
            with patch.object(sync_plugins, "ROOT", root/"source"):
                with patch.object(Path, "replace", replace), self.assertRaises(PermissionError):
                    sync_plugins.sync(target, update=True)
                self.assertEqual((target / plugin / "first.py").read_text(), "old")
                self.assertFalse((target / plugin / "new.py").exists())
                self.assertEqual(third.read_text(), "old")
                self.assertEqual(len(sync_plugins.sync(target, update=True)), 3)
                self.assertEqual(third.read_text(), "new")
                backup = list((target/".hd2-sync-backups").glob(f"*/{plugin}/first.py"))
                self.assertTrue(backup)
                self.assertTrue(all(p.read_text() == "old" for p in backup))

    def test_split_install_keeps_framework_plugin_namespace(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "data/plugins"
            planned = sync_plugins.sync(target, dry_run=True)
            self.assertFalse(target.exists())
            self.assertTrue(planned)
            self.assertTrue(all(len(Path(name).parts) >= 2 and
                                Path(name).parts[0].startswith("astrbot_plugin_hd2_") for name in planned))
            target.mkdir(parents=True)
            marker = target / "__init__.py"
            marker.write_bytes(b"# AstrBot plugin namespace\n")
            sync_plugins.sync(target, update=True)
            self.assertEqual(marker.read_bytes(), b"# AstrBot plugin namespace\n")
            self.assertTrue((target / "astrbot_plugin_hd2_common/main.py").is_file())
            marker.unlink()
            self.assertEqual(sync_plugins.sync(target, update=True), [])
            self.assertFalse(marker.exists())

    def test_sync_recovers_after_an_interrupted_process(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            plugin = Path("astrbot_plugin_hd2_demo")
            source, target = root / "source/plugins" / plugin, root / "target"
            source.mkdir(parents=True)
            (target / plugin).mkdir(parents=True)
            for name in ("a", "b"):
                (source / name).write_text("new", encoding="utf-8")
                (target / plugin / name).write_text("old", encoding="utf-8")
            fixture = """
import os, sys
from pathlib import Path
from unittest.mock import patch
import sync_plugins
source, target = map(Path, sys.argv[1:])
sync_plugins.ROOT = source
replace = Path.replace
interrupted_dest = (target / 'astrbot_plugin_hd2_demo' / 'b').resolve()
def interrupt(path, dest):
    if dest == interrupted_dest:
        os._exit(3)
    return replace(path, dest)
with patch.object(Path, 'replace', interrupt):
    sync_plugins.sync(target, update=True)
"""
            child = subprocess.run([sys.executable, "-c", fixture, str(root/"source"), str(target)], cwd=ROOT)
            self.assertEqual(child.returncode, 3)
            self.assertEqual((target / plugin / "a").read_text(), "new")
            self.assertEqual((target / plugin / "b").read_text(), "old")
            with patch.object(sync_plugins, "ROOT", root/"source"), self.assertRaises(ValueError):
                sync_plugins.sync(target)
            self.assertEqual((target / plugin / "a").read_text(), "old")
            self.assertFalse((target / ".hd2-sync-backups/pending.json").exists())

    def test_batch_push_propagates_each_real_onebot_receipt(self):
        web = load_console()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text(json.dumps({"bot": {"platform": "snowluma", "groups": [12345, 23456, 34567]},
                                        "snowluma": {"access_token": "fixture"}}), encoding="utf-8")
            def child(args, timeout):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    rc = onebot_send_msg.main(args[-2:])
                return subprocess.CompletedProcess(args, rc, out.getvalue(), "")
            outcomes = [io.BytesIO(b'{"status":"ok","retcode":0}'), TimeoutError(),
                        io.BytesIO(b'{"status":"failed","retcode":100}')]
            body = json.dumps({"action": "push_fixture"}).encode()
            handler = web.Handler.__new__(web.Handler)
            handler.path = "/api/action"
            handler.headers = {"Content-Length": str(len(body))}
            handler.rfile = io.BytesIO(body)
            with patch.dict(os.environ, {"HD2_CONFIG": str(path)}), patch.object(web, "TEMP", directory), \
                    patch.object(web, "run_sub", side_effect=child), \
                    patch.object(onebot_send_msg.urllib.request, "urlopen", side_effect=outcomes) as transport, \
                    patch.object(web, "hd2_log") as log, patch.object(handler, "_trusted_request", return_value=True), \
                    patch.object(handler, "_send") as response, \
                    patch.dict(web.ACTIONS, {"push_fixture": lambda: web._push_text_all("测试群发", "fixture")}):
                handler.do_POST()
            result = json.loads(response.call_args.args[1])
            statuses = [record["status"] for record in result["deliveries"]]
            self.assertEqual(statuses, ["acknowledged", "unknown", "failed"])
            self.assertEqual([call.args[0] for call in log.call_args_list][1::2], statuses)
            self.assertFalse(result["ok"])
            self.assertEqual(result["status"], "partial")
            self.assertIn("已确认 1，失败 1，结果不明 1", result["output"])
            self.assertEqual(transport.call_count, 3)

    def test_console_uses_chat_variant_result_and_scope(self):
        from framework import install
        install()
        from astrbot_plugin_hd2_variant_query import main as variant
        web = load_console()
        gid = 12345
        key = "SPORE BURST STRAIN"
        for planets, complete, expected in [(["TEST IX"], True, "测试星——孢裂变种"), ([], False, "尚不能判断")]:
            scan = {"variants": {key: planets}, "source": "fixture", "fetched_at": "now", "complete": complete}
            sent = web.Receipt(gid, "acknowledged", "测试回执")
            with patch.object(variant, "_scan_all_variants", return_value=scan), \
                    patch.object(variant, "_load_planet_cn_map", return_value={"TEST IX": "测试星"}), \
                    patch.object(web, "_target_group", return_value=gid), patch.object(web, "_send_receipt", return_value=sent) as sender:
                actual = web.action_variant("孢裂变种", gid)
                self.assertTrue(actual["ok"], actual)
                chat, _ = asyncio.run(variant.query_variant("孢裂变种"))
                self.assertEqual(sender.call_args.args[0], chat)
                self.assertIn(expected, chat)
        with patch.object(web, "_target_group", return_value=gid), patch.object(web, "_send_receipt") as sender:
            self.assertIn("请使用 /变种", web.action_variant("不存在的变种", gid))
            sender.assert_not_called()
