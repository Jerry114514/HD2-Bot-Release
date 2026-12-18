# -*- coding: utf-8 -*-
"""
HD2 战报机器人 · Web 控制台（浏览器操作，替代命令行 TUI）
用法: python hd2_webui.py  → 自动打开 http://127.0.0.1:8630

功能：
  1. 推送战报 / 随机战备 / 星球信息 / 变种查询 / 自定义消息（真实发送到群）
  2. 机器人响应测试（WS 注入伪装群成员指令，不污染群聊，直接看机器人回复）
"""
import sys
import io
import os
import re
import json
import time
import socket
import shutil
import secrets
import tempfile
import subprocess
import threading
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# UTF-8 统一
if __name__ == "__main__" and hasattr(sys.stdout, "buffer"):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

# ============ 配置化（hd2_config + config.json） ============
_ROOT = os.environ.get("HD2_PROJECT_DIR") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
try:
    import hd2_config as _cfg
except Exception:
    _cfg = None


def _g(*k, d=None):
    return _cfg.get(*k, default=d) if _cfg else d

PYTHON = _g("astrbot", "python", d="python")
BASE = _ROOT
HD2 = _ROOT
TEMP = os.path.join(BASE, "temp")
os.makedirs(TEMP, exist_ok=True)
def _default_group() -> int:
    """默认推送群：**每次调用时**读配置。
    不能用模块级常量——那样"设为默认推送群"后必须重启控制台才生效。"""
    try:
        return int(_g("bot", "default_group", d=0) or 0)
    except Exception:
        return 0


def _target_group(raw=None):
    if instance.platform() != "napcat":
        raise ValueError("控制台主动推送只支持已配置的协议端通道（SnowLuma）；官方 QQ 请在 AstrBot 适配器中配置支持的会话能力")
    value = _default_group() if raw is None or str(raw).strip() == "" else raw
    return int(_norm_gid(value))
PORT = int(_g("webui", "port", d=8630))
from scripts import instance
sys.path.insert(0, os.path.join(_ROOT, "plugins"))
from astrbot_plugin_hd2_common import commands as service
from astrbot_plugin_hd2_common import diagnostics as _diagnostics
from astrbot_plugin_hd2_common.diagnostics import hd2_log
from astrbot_plugin_hd2_common.runtime import new_request, request_id
_CONFIG_LOCK = threading.RLock()
CSRF_TOKEN = secrets.token_urlsafe(32)

SEND_SCRIPT = os.path.join(BASE, "scripts", "onebot_send_msg.py")
GEN_REPORT = os.path.join(BASE, "scripts", "gen_report_live.py")
REPORT_FILE = os.path.join(TEMP, "report_live2.txt")
WS_INJECT = os.path.join(BASE, "scripts", "ws_inject.py")
RESTART_HELPER = os.path.join(BASE, "scripts", "restart_webui.py")
GUIDE_FILE = _cfg.resolve(_g("paths", "guide", d="tables/群使用说明.txt")) if _cfg else os.path.join(BASE, "tables", "群使用说明.txt")

APP_PATHS = [p for p in [_g("astrbot", "app_dir", d="")] if p]

# ===== 一键启动部署相关（配置化） =====
ASTRBOT_EXE = _g("astrbot", "exe", d="")
SNOWLUMA_DIR = _g("snowluma", "dir", d="")
SNOWLUMA_QQ_EXE = _g("snowluma", "qq_exe", d="")
SNOWLUMA_WEBUI_URL = _g("snowluma", "webui_url", d="http://127.0.0.1:5099")

PS = ["powershell", "-NoProfile", "-Command"]


def _ps(cmd: str, timeout=20) -> str:
    try:
        r = subprocess.run(PS + [cmd], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout)
        return (r.stdout or "").strip()
    except Exception:
        return ""


def _proc_names() -> list:
    if os.name == "nt":
        out = _ps("Get-Process | Where-Object { $_.ProcessName -match 'astrbot|SnowLuma|node|QQ' } | Select-Object -ExpandProperty ProcessName")
        return [l.strip() for l in out.splitlines() if l.strip()]
    try:
        out = subprocess.run(["ps", "-eo", "comm="], capture_output=True, text=True, timeout=15)
        return [l.strip() for l in (out.stdout or "").splitlines()
                if l.strip().lower().startswith(("astrbot", "napcat", "snowluma", "node", "qq"))]
    except Exception:
        return []


def _port_listen(port: int) -> bool:
    """socket 探测，Windows / Linux 通用"""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(1.0)
            return s.connect_ex(("127.0.0.1", int(port))) == 0
    except Exception:
        return False


def _tcp_established_count(port: int) -> int:
    """统计与本地 port 处于 ESTABLISHED 的连接数（Windows 用 PowerShell，Linux 用 /proc）"""
    if os.name == "nt":
        return 1 if _ps(f"(Get-NetTCPConnection -LocalPort {port} -State Established -ErrorAction SilentlyContinue | Measure-Object).Count") not in ("", "0") else 0
    count = 0
    local_hex = f"{int(port):04X}"
    for table in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            with open(table, encoding="ascii") as f:
                for line in f:
                    parts = line.split()
                    if len(parts) < 4:
                        continue
                    if parts[3] != "01":  # 01 = ESTABLISHED
                        continue
                    if parts[1].rsplit(":", 1)[1].upper() == local_hex or parts[2].rsplit(":", 1)[1].upper() == local_hex:
                        count += 1
        except (OSError, ValueError, IndexError):
            continue
    return count


def _ws_connected():
    if instance.platform() != "napcat":
        return False
    port = int(_g("astrbot","ws_port",d=6199))
    return _tcp_established_count(port) > 0


def _start_astrbot():
    port = int(_g("astrbot","webui_port",d=6185))
    if _port_listen(port):
        return instance.listening_status("astrbot", f"✅ 当前实例已监听 {port}；平台连接状态请在 AstrBot 中确认")
    exe = _cfg.resolve(str(_g("astrbot","exe",d="")))
    if not os.path.isfile(exe):
        return "❌ 未找到已配置的 AstrBot 程序"
    subprocess.Popen([exe],env=dict(os.environ,HD2_PROJECT_DIR=_ROOT))
    return "ℹ️ AstrBot 启动请求已提交，尚未确认平台在线"


def _start_snowluma() -> str:
    """启动 OneBot 协议端 SnowLuma：直接复用启动器逻辑（端口检测 → launcher.bat/sh → 扫码提示）"""
    from scripts.launch import start_snowluma
    return start_snowluma()


def action_boot_all():
    lines = [_start_astrbot()]
    if instance.platform() == "napcat":
        lines.append(_start_snowluma())
    else:
        lines.append("官方平台模式，请在 AstrBot 适配器完成认证；跳过协议端登录")
    return "\n".join(lines)


def action_status():
    port = int(_g("astrbot","webui_port",d=6185))
    lines = ["当前接入：" + instance.platform(), f"AstrBot {port}：" + ("已监听" if _port_listen(port) else "未监听")]
    if instance.platform() == "napcat":
        lines.append(f"OneBot {_g('astrbot','ws_port',d=6199)}：" + ("存在连接（不等于消息发送成功）" if _ws_connected() else "未连接"))
        lines.append(f"协议端 WebUI {SNOWLUMA_WEBUI_URL}：" + ("已监听" if _port_listen(instance.port("napcat")) else "未监听"))
    else:
        lines.append("官方平台认证和连接状态在 AstrBot 适配器中确认；控制台不使用协议端推送/欢迎能力")
    return "\n".join(lines)


def action_restart_snowluma():
    if instance.platform() != "napcat":
        return "❌ 当前是官方平台模式，不启动协议端"
    instance.stop("napcat")
    return _start_snowluma()


def action_open_webui() -> str:
    """SnowLuma 无二维码落盘文件：扫码在桌面 QQ 窗口完成；此按钮直达协议端 WebUI"""
    try:
        if os.name == "nt":
            os.startfile(SNOWLUMA_WEBUI_URL)
        else:
            subprocess.Popen(["xdg-open", SNOWLUMA_WEBUI_URL])
        return ("✅ 已打开协议端 WebUI：" + SNOWLUMA_WEBUI_URL
                + f"\n（首次登录密码在其控制台日志；扫码在桌面 QQ 窗口完成，主号 {_g('bot','self_id', d='机器人号')}）")
    except Exception as e:
        return f"❌ 打开失败: {e}"


def action_send_guide(group=None) -> dict | str:
    """一键推送：把群聊版使用说明直接发到群"""
    try:
        gid = _target_group(group)
        with io.open(GUIDE_FILE, encoding="utf-8") as f:
            guide = f.read().strip()
        if not guide:
            return "❌ 使用说明文件为空：" + GUIDE_FILE
        return _push_to("📖 使用说明", guide, [gid], guide[:200])
    except Exception as e:
        return f"❌ 推送使用说明失败: {e}"


def action_send_guide_to(group_id=None) -> dict | str:
    """推送使用说明到指定群（未指定时用默认推送群）"""
    try:
        gid = _target_group(group_id)
        with io.open(GUIDE_FILE, encoding="utf-8") as f:
            guide = f.read().strip()
        return _push_to("📖 使用说明", guide, [gid])
    except Exception as e:
        return f"❌ 推送失败: {e}"


def action_push_all():
    with open(GUIDE_FILE,encoding="utf-8") as stream:
        return _push_text_all("使用说明推送",stream.read())


def _push_text_all(title,text):
    if instance.platform() != "napcat":
        return "❌ 控制台主动推送只支持已配置的协议端（SnowLuma）；官方平台能力在 AstrBot 管理"
    groups = [_target_group(g) for g in (_g("bot","groups",d=[]) or [])]
    if not groups:
        return "❌ 未配置推送目标"
    return _push_to(title, text, groups)


def action_push_all_report() -> dict | str:
    """战报群发：生成战报推送到所有群"""
    try:
        return _push_text_all("📊 战报群发", _generate_report())
    except Exception as e:
        return f"❌ 战报生成失败：{e}"


def action_push_all_dss():
    return _push_text_all("战况推送",service.result("dss").text)


def action_push_all_campaigns():
    return _push_text_all("战况推送",service.result("campaigns").text)


def action_push_all_analysis() -> dict | str:
    """LLM 战局分析群发（走 WS 注入拿回复后群发；注入群用当前默认群）"""
    gid = _target_group()
    r = run_sub([PYTHON, WS_INJECT, "/分析", str(gid)], timeout=180)
    out = (r.stdout or "") + ("\n" + r.stderr if r.stderr else "")
    reply = _extract_reply(out)
    if not reply:
        return "❌ 机器人未返回有效回复，未推送。\n\n" + out[-300:]
    return _push_text_all("🧠 战局分析群发", reply)


def action_push_all_campaign_brief():
    return _push_text_all("战况推送",service.result("briefing").text)


def action_groups() -> str:
    """返回可用群列表（供前端下拉）"""
    return json.dumps({"groups": _g("bot", "groups", d=[]) or [], "default": _default_group()}, ensure_ascii=False)


# ============================================================
# 👥 群号管理：只维护本项目 config.json 的 bot.groups（推送群 / 指令守卫范围）
# ============================================================
# AstrBot 4.29.3 起：
#   * 框架不再读取 <AstrBot data>/platform_whitelist.json，入群白名单只认
#     cmd_config.json 的 platform_settings.id_whitelist，设置入口是
#     AstrBot WebUI → 配置 → 访问控制 → 白名单 ID 列表。
#   * 本控制台因此只写本项目 config.json 的 bot.groups：HD2 指令守卫每次事件
#     实时读取（plugins/astrbot_plugin_hd2_guard/main.py），保存即生效，无需重启。
#   * 旧 platform_whitelist.json 若仍存在，只做只读探测 + 一次性迁移提示，绝不写它。
FRAMEWORK_WHITELIST_HINT = (
    "框架入群白名单请在 AstrBot WebUI → 配置 → 访问控制 → 白名单 ID 列表"
    "（platform_settings.id_whitelist）中设置；本控制台只维护本项目 config.json 的 bot.groups。"
)
_CFG_PATH = os.path.join(BASE, "config.json")


def _mode_of(path: str):
    """取文件 stat（不存在返回 None）"""
    try:
        return os.stat(path)
    except Exception:
        return None


def _read_json(path: str, default=None):
    """读 JSON，失败抛异常（带文件名，便于前端展示原因）
    注意：必须用 utf-8-sig —— AstrBot 自己写出的配置带 UTF-8 BOM。"""
    try:
        with io.open(path, encoding="utf-8-sig") as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except Exception as e:
        raise RuntimeError(f"读取 {os.path.basename(path)} 失败（JSON 格式错误？）: {e}")


def _atomic_write(path: str, text: str) -> None:
    """原子写：同目录临时文件 + os.replace，避免写一半把配置写坏"""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp_webui_", dir=os.path.dirname(path) or ".")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _backup_file(path):
    if not os.path.isfile(path):
        return ""
    import hashlib
    folder = os.path.join(TEMP,"config_backups")
    os.makedirs(folder,exist_ok=True)
    key = hashlib.sha256(os.path.abspath(path).encode()).hexdigest()[:12]
    backup = os.path.join(folder,os.path.basename(path) + ".bak_webui_" + key + "_" + str(time.time_ns()))
    shutil.copy2(path,backup)
    return backup


def _astrbot_data_dir(refresh=False):
    path = str(_g("astrbot", "data_dir", d="") or "")
    if not path:
        raise RuntimeError("请明确配置 astrbot.data_dir，不能自动选择其他实例")
    path = _cfg.resolve(path)
    config = os.path.join(path, "cmd_config.json")
    if not os.path.isdir(path):
        raise RuntimeError("指定的 AstrBot 数据目录不存在")
    return path, config, _mode_of(config)


def _push_groups():
    """本项目 config.json 的推送群列表（bot.groups），统一转字符串便于比较"""
    return [str(g) for g in (_g("bot", "groups", d=[]) or [])]


def _legacy_whitelist_path() -> str:
    """旧版 platform_whitelist.json 的路径；未配置 astrbot.data_dir 时返回空串（不猜其他实例）"""
    if not str(_g("astrbot", "data_dir", d="") or "").strip():
        return ""
    try:
        directory, _, _ = _astrbot_data_dir()
    except Exception:
        return ""
    return os.path.join(directory, "platform_whitelist.json")


def _read_legacy_whitelist() -> dict:
    """只读探测旧版 platform_whitelist.json（AstrBot 4.29.3 起框架已不再读取它）。
    返回 {"path","exists","adapter","groups","platforms","pending","error"}；
    任何情况下都不写、不删除这个文件。"""
    adapter = str(_g("bot", "platform_id", d="") or "")
    info = {"path": _legacy_whitelist_path(), "exists": False, "adapter": adapter,
            "groups": [], "platforms": [], "pending": [], "error": ""}
    if not info["path"] or not os.path.isfile(info["path"]):
        return info
    info["exists"] = True
    try:
        data = _read_json(info["path"], default={})
        if not isinstance(data, dict):
            raise RuntimeError("旧白名单不是 JSON 对象")
        info["platforms"] = sorted(str(k) for k in data)
        raw = data.get(adapter, []) if adapter else []
        if raw is None:
            raw = []
        if not isinstance(raw, list):
            raise RuntimeError("旧白名单中当前平台的段不是数组")
        info["groups"] = sorted({str(g).strip() for g in raw if str(g).strip()})
    except Exception as e:
        info["error"] = str(e)
    info["pending"] = [g for g in info["groups"] if g not in _push_groups()]
    return info


def _norm_gid(raw) -> str:
    """群号规范化 + 校验：纯数字、5~12 位"""
    gid = str(raw or "").strip()
    if not re.fullmatch(r"[1-9][0-9]{4,11}", gid):
        raise ValueError("群号需为 5~12 位数字，不能包含其他字符")
    return gid


def action_group_list():
    """群列表：只报告本项目 bot.groups + 旧白名单的只读探测结果（不再读框架白名单）"""
    legacy = _read_legacy_whitelist()
    groups = _push_groups()
    out = {"platform": instance.platform(), "groups": groups, "push_groups": groups,
           "default_group": str(_g("bot", "default_group", d="") or ""),
           "data_dir": str(_g("astrbot", "data_dir", d="") or ""),
           "config_active": _active_cfg_path(), "config_local": _local_cfg_path(),
           "source_kind": "本项目 config.json 的 bot.groups（推送群 / 指令守卫范围）",
           "framework_whitelist": FRAMEWORK_WHITELIST_HINT, "legacy": legacy}
    if instance.platform() == "qq_official":
        out["source_kind"] = "官方平台会话由 AstrBot 管理；bot.groups 仍决定本项目推送目标"
    return json.dumps(out, ensure_ascii=False)


def _active_cfg_path() -> str:
    """**进程真正使用**的 config.json 路径。
    注意：hd2_config 会优先用环境变量 HD2_PROJECT_DIR 定位项目根，
    它可能与本控制台脚本所在目录不同（本机就是这种情况：环境变量指向
    HD2-Bot，而控制台跑在 HD2-Bot-Release）。推送/群列表读的是前者，
    所以写也必须写前者，否则会出现"文件改了但列表不变"。
    """
    try:
        if _cfg:
            return os.path.abspath(_cfg.config_path())
    except Exception:
        pass
    return _CFG_PATH


def _local_cfg_path() -> str:
    """本控制台脚本所在目录的 config.json（工作区里的那份，保持同步用）"""
    return _CFG_PATH


def action_config_paths() -> str:
    """诊断用：显示两份 config.json 的实际路径"""
    act, loc = _active_cfg_path(), _local_cfg_path()
    return json.dumps({
        "active": act,
        "local": loc,
        "same": os.path.normcase(act) == os.path.normcase(loc),
        "env_project_dir": os.environ.get("HD2_PROJECT_DIR", ""),
        "active_groups": _g("bot", "groups", d=[]) or [],
    }, ensure_ascii=False)


def _write_push_groups(path: str, groups: list, default_group=None) -> dict:
    """把群列表写进指定 config.json（改前备份、原子写）"""
    cfg = _read_json(path, default=None)
    if not isinstance(cfg, dict):
        raise RuntimeError("config.json 不存在或格式异常：" + path)
    cfg.setdefault("bot", {})
    cfg["bot"]["groups"] = [int(g) for g in groups]
    if default_group is not None:
        cfg["bot"]["default_group"] = int(default_group)
    bak = _backup_file(path)
    _atomic_write(path, json.dumps(cfg, ensure_ascii=False, indent=2) + "\n")
    return {"path": path, "backup": bak, "cfg": cfg}


def _set_push_groups(groups, default_group=None):
    path = _cfg.config_path()
    with _CONFIG_LOCK:
        updated = _write_push_groups(path, groups, default_group)
        _cfg.load_config(force=True)
    return updated["cfg"], ["✅ 已保存当前配置的推送群列表"]


def _restart_astrbot():
    instance.stop("astrbot")
    return [_start_astrbot()]


def action_group_add(raw=None) -> str:
    """添加推送群：只写本项目 config.json 的 bot.groups（不再碰 AstrBot 白名单文件）"""
    if instance.platform() != "napcat":
        return "❌ 官方平台请在 AstrBot 中管理会话与白名单"
    try:
        gid = _norm_gid(raw)
    except ValueError as e:
        return f"❌ {e}"
    push = _push_groups()
    if gid in push:
        return (f"ℹ️ 群 {gid} 已在推送群列表中（bot.groups 无变化）\n\n"
                "· " + FRAMEWORK_WHITELIST_HINT)
    groups = push + [gid]
    try:
        _, msgs = _set_push_groups(groups)
    except Exception as e:
        return f"❌ 写 config.json 失败: {e}"
    return "\n".join([
        f"👥 已添加群 {gid}", *msgs,
        f"· 推送群列表（{len(groups)} 个）：{', '.join(groups)}",
        "· 已即时生效：HD2 指令守卫每次事件实时读取 bot.groups，无需重启 AstrBot",
        "· " + FRAMEWORK_WHITELIST_HINT,
    ])


def action_group_remove(raw=None) -> str:
    """移除推送群：只改本项目 config.json 的 bot.groups（旧白名单文件保持原样）"""
    try:
        if instance.platform() != "napcat":
            raise ValueError("官方平台请在 AstrBot 中管理会话白名单")
        gid = _norm_gid(raw)
        push = _push_groups()
        if gid not in push:
            return (f"ℹ️ 群 {gid} 不在推送群列表中（bot.groups 无变化）\n\n"
                    "· " + FRAMEWORK_WHITELIST_HINT)
        groups = [g for g in push if g != gid]
        old_default = _default_group()
        default = old_default
        if str(default) == gid:
            default = int(groups[0]) if groups else 0
        _, msgs = _set_push_groups(groups, default)
        lines = [f"✅ 已移除群 {gid}", *msgs,
                 f"· 推送群列表（{len(groups)} 个）：{', '.join(groups) or '（空）'}"]
        if str(old_default) == gid:
            lines.append(f"· 原默认推送群被移除，已自动改为 {default}" if groups
                         else "· 原默认推送群被移除，且已无推送群，默认群清空")
        lines.append("· " + FRAMEWORK_WHITELIST_HINT)
        return "\n".join(lines)
    except Exception as error:
        return "❌ " + str(error)


def action_group_default(raw=None) -> str:
    """设为默认推送群（只影响推送目标，不影响是否响应）"""
    if instance.platform() != "napcat":
        return "❌ 官方平台请在 AstrBot 中管理会话与白名单"
    try:
        gid = _norm_gid(raw)
    except ValueError as e:
        return f"❌ {e}"
    push = _push_groups()
    if gid not in push:
        return f"❌ 群 {gid} 不在推送群列表里，请先「添加群」"
    try:
        _, pmsg = _set_push_groups(push, int(gid))
    except Exception as e:
        return f"❌ 写 config.json 失败: {e}"
    return ("✅ 默认推送群已设为 " + gid + "\n" + "\n".join(pmsg) +
            f"\n· 推送群列表：{', '.join(push)}\n"
            "· 提示：默认群只决定控制台里不带群号的推送目标；刷新页面即更新")


def action_group_migrate(_value=None) -> str:
    """把旧版 platform_whitelist.json 中当前平台（bot.platform_id）的群号一次性并入
    bot.groups。旧文件保持原样：不删除、不回写（AstrBot 4.29.3 起框架已不读取它）。"""
    if instance.platform() != "napcat":
        return "❌ 官方平台请在 AstrBot 中管理会话与白名单"
    legacy = _read_legacy_whitelist()
    if not legacy["exists"]:
        configured = str(_g("astrbot", "data_dir", d="") or "")
        where = legacy["path"] or (f"astrbot.data_dir={configured} 的目录不存在" if configured
                                   else "未配置 astrbot.data_dir")
        return f"ℹ️ 未发现旧版 platform_whitelist.json（{where}），无需迁移"
    if legacy["error"]:
        return f"❌ 旧白名单读取失败：{legacy['error']}"
    if not legacy["adapter"]:
        return "❌ 请先配置 bot.platform_id，迁移需要确认旧文件里哪一段属于当前平台"
    valid = [g for g in legacy["groups"] if re.fullmatch(r"[1-9][0-9]{4,11}", g)]
    skipped = [g for g in legacy["groups"] if g not in valid]
    push = _push_groups()
    added = [g for g in valid if g not in push]
    merged = push + added
    lines = [f"📥 旧名单迁移（平台 {legacy['adapter']}）：{legacy['path']}",
             f"· 旧名单群号 {len(valid)} 个，其中 {len(added)} 个将并入本项目 bot.groups"]
    if skipped:
        lines.append("· 跳过非数字群号：" + ", ".join(skipped))
    if not added:
        lines.append("ℹ️ 旧名单中的群号都已在本项目 bot.groups 中，未修改配置")
        lines.append("· 旧文件保持原样，可自行删除（AstrBot 4.29.3 起框架不再读取它）")
        return "\n".join(lines)
    try:
        _, msgs = _set_push_groups(merged)
    except Exception as e:
        return "❌ 写 config.json 失败: " + str(e)
    lines += msgs
    lines.append(f"· 迁移后推送群列表（{len(merged)} 个）：{', '.join(merged)}")
    lines.append("· 旧文件保持原样（未删除、未回写），确认无误后可自行归档删除")
    lines.append("· " + FRAMEWORK_WHITELIST_HINT)
    return "\n".join(lines)


def action_restart_astrbot() -> str:
    """手动重启 AstrBot（排障用；修改 bot.groups 本身不需要重启）"""
    lines = ["🔄 重启 AstrBot："]
    lines += _restart_astrbot()
    lines.append("· 当前推送群列表（bot.groups）：" + (", ".join(_push_groups()) or "（空）"))
    lines.append("· 修改 bot.groups 不需要重启 AstrBot（指令守卫每次事件实时读取配置）")
    return "\n".join(lines)


# 指令流水现在写在 AstrBot 插件数据目录（data/plugin_data/...）；旧版 temp/ 文件仅作兼容读取。
LOG_FILE = _diagnostics.LOG_FILE
LEGACY_LOG_FILE = os.path.join(BASE, "temp", "指令日志.jsonl")


def _log_candidates():
    return [LOG_FILE, LEGACY_LOG_FILE]


def action_logs() -> str:
    """读取指令执行流水（最近 200 条）"""
    try:
        rows, target = [], next((p for p in _log_candidates() if os.path.exists(p)), LOG_FILE)
        if os.path.exists(target):
            with io.open(target, encoding="utf-8") as f:
                for line in f.readlines()[-200:]:
                    line = line.strip()
                    if line:
                        try:
                            rows.append(json.loads(line))
                        except Exception:
                            pass
        return json.dumps({"logs": rows, "path": target}, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"logs": [], "error": str(e)}, ensure_ascii=False)

def action_restart_webui():
    helper = os.path.join(_ROOT,"scripts","restart_webui.py")
    subprocess.Popen([sys.executable,helper,"--parent-pid",str(os.getpid())],creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),env=dict(os.environ,HD2_PROJECT_DIR=_ROOT))
    return "ℹ️ 已请求重启当前控制台，完成后请刷新页面"



def run_sub(args, timeout=180):
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["HD2_PROJECT_DIR"] = _ROOT
    r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=timeout, env=env, cwd=HD2)
    return r


@dataclass(frozen=True)
class Receipt:
    group: int
    status: str
    message: str


def _send_receipt(text, group_id=None):
    gid = _target_group(group_id)
    fd, path = tempfile.mkstemp(prefix="send_",suffix=".txt",dir=TEMP)
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as stream:
            stream.write(text)
        hd2_log("submitted",plugin="console",group=gid,platform="napcat",detail="提交发送请求")
        try:
            run = run_sub([PYTHON,SEND_SCRIPT,path,str(gid)],timeout=60)
        except subprocess.TimeoutExpired:
            receipt = Receipt(gid, "unknown", f"⚠️ 群 {gid} 发送结果不明，请先核对群消息")
        except OSError as error:
            receipt = Receipt(gid, "failed", f"❌ 群 {gid} 发送脚本启动失败（{type(error).__name__}）")
        else:
            lines = run.stdout.strip().splitlines()
            marker = lines[-1] if lines else ""
            if run.returncode == 0 and marker == "RESULT: OK":
                receipt = Receipt(gid, "acknowledged", f"✅ 平台已确认群 {gid} 的发送请求")
            elif marker == "RESULT: FAILED" or marker.startswith("RESULT: FILE_NOT_FOUND "):
                detail = (run.stdout or run.stderr or "").strip()[-300:]
                receipt = Receipt(gid, "failed", f"❌ 群 {gid} 发送失败：{detail}")
            else:
                receipt = Receipt(gid, "unknown", f"⚠️ 群 {gid} 发送结果不明，请先核对群消息")
        hd2_log(receipt.status, plugin="console", group=gid, platform="napcat", detail=receipt.message)
        return receipt
    finally:
        try:
            os.unlink(path)
        except OSError as error:
            print(f"发送暂存文件清理失败（{type(error).__name__}）", file=sys.stderr)


def send_msg(text, group_id=None):
    """Text response for callers requesting a single send."""
    return _send_receipt(text, group_id).message


def _push_to(title, text, groups, preview=""):
    receipts = []
    for gid in groups:
        try:
            receipt = _send_receipt(text, gid)
        except OSError as error:
            receipt = Receipt(gid, "failed", f"❌ 群 {gid} 推送准备失败（{type(error).__name__}）")
            hd2_log(receipt.status, plugin="console", group=gid, platform="napcat", detail=receipt.message)
        receipts.append(receipt)
    statuses = {row.status for row in receipts}
    status = next(iter(statuses)) if len(statuses) == 1 else "partial"
    output = [title]
    if len(receipts) > 1:
        labels = {"acknowledged": "已确认", "failed": "失败", "unknown": "结果不明"}
        counts = [f"{label} {sum(row.status == key for row in receipts)}" for key, label in labels.items()]
        output.append("，".join(counts))
    output.extend(row.message for row in receipts)
    if preview:
        output.extend(["", preview])
    return {"ok": status == "acknowledged", "status": status, "output": "\n".join(output),
            "deliveries": [{"group": str(row.group), "status": row.status} for row in receipts]}


def _generate_report() -> str:
    """仅使用本次成功生成的产物，不读取历史战报文件。"""
    with tempfile.TemporaryDirectory(prefix="report_", dir=TEMP) as work:
        output = os.path.join(work, "report.txt")
        r = run_sub([PYTHON, GEN_REPORT, "--output", output], timeout=180)
        if r.returncode != 0 or not os.path.isfile(output):
            raise RuntimeError((r.stderr or r.stdout or "未生成战报")[-500:])
        with open(output, encoding="utf-8") as f:
            report = f.read().strip()
        if not report:
            raise RuntimeError("生成结果为空")
        return report


def action_report(group=None) -> dict | str:
    """生成战报并推送（LLM 翻译，约 30-60 秒）"""
    gid = _target_group(group)
    try:
        report = _generate_report()
        return _push_to(f"📊 战报已生成（{len(report)} 字符）", report, [gid], report)
    except Exception as e:
        return f"❌ 战报生成失败：{e}"


def action_roll(group=None,mode="assessment"):
    gid = _target_group(group)
    from astrbot_plugin_hd2_roll.loadout import draw, format_result
    result = draw(mode)
    text = format_result(result)
    return _push_to("配装推送", text, [gid], text)


def action_planet(name, group=None):
    gid = _target_group(group)
    view = service.result("planet",name)
    return _push_to("星球信息", view.text, [gid], view.text)


def action_variant(name: str, group=None) -> dict | str:
    import asyncio
    try:
        gid = _target_group(group)
        for p in APP_PATHS:
            if p not in sys.path:
                sys.path.append(p)
        from astrbot_plugin_hd2_variant_query.main import query_variant
        text, scan = asyncio.run(query_variant(name))
        if scan is None:
            return "⚠️ " + text
        return _push_to("🧬 变种查询", text, [gid], text)
    except Exception as e:
        return f"❌ 变种查询失败: {e}"


def action_custom(text: str, group=None) -> dict:
    gid = _target_group(group)
    return _push_to("📢 自定义消息", text, [gid], text)


def action_inject(cmd: str, group=None) -> str:
    """WS 注入测试：伪装群成员发指令，显示机器人回复（不推送到群）"""
    gid = _target_group(group)
    r = run_sub([PYTHON, WS_INJECT, cmd, str(gid)], timeout=90)
    out = (r.stdout or "") + ("\n" + r.stderr if r.stderr else "")
    return f"🧪 注入指令: {cmd}（模拟群 {gid}）\n\n" + out


def _extract_reply(out: str) -> str:
    """从 ws_inject 输出中提取机器人回复正文（找不到返回空串）"""
    m = re.search(r"✅ 机器人回复了.*?-----\s*\n(.*?)\n={5,}", out, re.S)
    if m:
        return m.group(1).strip()
    if "----- 回复 1 -----" in out:
        return out.split("----- 回复 1 -----", 1)[1].strip().rstrip("=").strip()
    return ""


def action_inject_push(cmd: str, group=None) -> dict | str:
    """WS 注入 + 推送：拿到机器人回复后直接推送到目标群"""
    gid = _target_group(group)
    r = run_sub([PYTHON, WS_INJECT, cmd, str(gid)], timeout=90)
    out = (r.stdout or "") + ("\n" + r.stderr if r.stderr else "")
    reply = _extract_reply(out)
    if not reply:
        return "❌ 机器人未返回有效回复，未推送。\n\n" + out[-500:]
    return _push_to(f"📤 模拟回复推送（{cmd}）", reply, [gid], reply)


ACTIONS = {
    "boot_all": action_boot_all,
    "status": action_status,
    "restart_snowluma": action_restart_snowluma,
    "open_webui": action_open_webui,
    "restart_webui": action_restart_webui,
    "send_guide": action_send_guide,
    "send_guide_to": action_send_guide_to,
    "push_all": action_push_all,
    "push_all_report": action_push_all_report,
    "push_all_dss": action_push_all_dss,
    "push_all_campaigns": action_push_all_campaigns,
    "push_all_campaign_brief": action_push_all_campaign_brief,
    "push_all_analysis": action_push_all_analysis,
    "groups": action_groups,
    "group_list": action_group_list,
    "group_add": action_group_add,
    "group_remove": action_group_remove,
    "group_default": action_group_default,
    "group_migrate": action_group_migrate,
    "restart_astrbot": action_restart_astrbot,
    "logs": action_logs,
    "report": action_report,
    "roll": action_roll,
    "planet": action_planet,
    "variant": action_variant,
    "custom": action_custom,
    "inject": action_inject,
    "inject_push": action_inject_push,
}

PAGE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "console_ui.html")
with io.open(PAGE_PATH, encoding="utf-8") as _page_stream:
    PAGE = _page_stream.read()



class Handler(BaseHTTPRequestHandler):
    def _trusted_request(self, mutation=False):
        port = self.server.server_port
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        host = self.headers.get("Host", "").lower()
        origin = self.headers.get("Origin")
        if host not in hosts or (origin is not None and origin != "http://" + host):
            return False
        if self.headers.get("Sec-Fetch-Site") == "cross-site":
            return False
        if mutation:
            token = self.headers.get("X-HD2-CSRF", "")
            return (self.headers.get_content_type() == "application/json"
                    and secrets.compare_digest(token, CSRF_TOKEN))
        return True

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if not self._trusted_request():
            self._send(403, '{"ok":false,"output":"请求来源不可信"}')
            return
        if self.path == "/" or self.path == "/index.html":
            page = PAGE.replace("{GROUP}", str(_default_group())).replace("{CSRF_TOKEN}", CSRF_TOKEN)
            self._send(200, page, "text/html")
        elif self.path == "/api/logs":
            self._send(200, action_logs(), "application/json")
        elif self.path == "/api/groups":
            self._send(200, action_groups(), "application/json")
        else:
            self._send(404, "Not Found", "text/plain")

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length", 0))
        except (TypeError, ValueError):
            length = 0
        body = self.rfile.read(length) if 0 < length <= 65536 else None
        if not self._trusted_request(mutation=True):
            self._send(403,'{"ok":false,"output":"请求来源或会话校验失败，请刷新控制台"}')
            return
        if self.path != "/api/action":
            self._send(404,"Not Found","text/plain")
            return
        token = new_request()
        try:
            if body is None:
                raise ValueError("请求长度无效")
            req = json.loads(body.decode("utf-8"))
            if not isinstance(req,dict):
                raise ValueError("请求必须为JSON对象")
            if set(req) - {"action","value","group","mode"}:
                raise ValueError("请求含不支持的参数；抽取仅支持整套结果")
            action = req.get("action")
            fn = ACTIONS.get(action) if isinstance(action,str) else None
            if fn is None:
                raise ValueError("未知操作")
            value, group = str(req.get("value","")).strip(), req.get("group")
            with _CONFIG_LOCK:
                if action == "roll":
                    output = fn(group=group,mode=req.get("mode","assessment"))
                elif action in ("planet","variant","custom","inject","inject_push"):
                    output = fn(value,group=group)
                elif action in ("group_add","group_remove","group_default","group_migrate"):
                    output = fn(value)
                elif action in ("send_guide","report","roll","send_guide_to"):
                    output = fn(group=group)
                else:
                    output = fn()
            payload = output if isinstance(output, dict) else {
                "ok": not str(output).startswith(("❌", "⚠️")), "output": output}
            self._send(200, json.dumps(payload, ensure_ascii=False))
        except (ValueError,UnicodeError) as error:
            self._send(400,json.dumps({"ok":False,"output":str(error)},ensure_ascii=False))
        except Exception as error:
            print("控制台操作失败：",type(error).__name__,file=sys.stderr)
            self._send(500,'{"ok":false,"output":"操作失败，请检查配置和服务端日志"}')
        finally:
            request_id.reset(token)


def open_browser():
    try:
        import webbrowser
        time.sleep(1.2)
        webbrowser.open(f"http://127.0.0.1:{PORT}")
    except Exception:
        pass


if __name__ == "__main__":
    print(f"HD2 真理部控制台启动: http://127.0.0.1:{PORT}")
    threading.Thread(target=open_browser, daemon=True).start()
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
