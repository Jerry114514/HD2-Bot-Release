# -*- coding: utf-8 -*-
"""Manage only the configured instance that actually owns the selected port.

Windows：PowerShell Get-NetTCPConnection / Get-CimInstance（原有路径）。
Linux：解析 /proc/net/tcp 找监听 socket inode → /proc/<pid>/fd 反查 pid →
       /proc/<pid>/exe + cmdline 做归属校验（无权限读取的进程安全跳过）。
"""
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
from urllib.parse import urlsplit
import hd2_config as cfg


def platform():
    mode = cfg.norm_platform(cfg.get("bot", "platform", default="napcat"))
    if mode not in ("napcat", "qq_official"):
        raise ValueError("bot.platform 必须为 napcat(=OneBot协议端通道,接受别名 snowluma/onebot) 或 qq_official")
    return mode


def port(kind):
    if kind == "napcat":
        # OneBot 协议端（SnowLuma）WebUI 端口，默认 5099
        return urlsplit(cfg.get("snowluma", "webui_url", default="http://127.0.0.1:5099")).port or 80
    return int(cfg.get("astrbot", "webui_port", default=6185) if kind == "astrbot" else cfg.get("webui", "port", default=8630))


def normalized(path):
    # os.path 在 Windows 上即 ntpath、Linux 上即 posixpath，双平台各自归一化
    path = str(path or "").strip('"')
    return os.path.normcase(os.path.normpath(path)) if path else ""


def configured(path):
    if not path:
        return ""
    return normalized(path if os.path.isabs(path) else cfg.resolve(path))


def _exe_variants(path):
    if not path:
        return set()
    path = str(path)
    if not os.path.dirname(path):
        path = shutil.which(path) or path
    path = configured(path)
    return {path, normalized(os.path.realpath(path))}


def _script_argument(record):
    argv = record.get("Argv")
    if argv is None:
        try:
            argv = shlex.split(record.get("CommandLine") or "", posix=False)
        except ValueError:
            return ""
    args = iter(argv[1:])
    for value in args:
        arg = str(value).strip('"')
        if arg in ("-X", "-W"):
            next(args, None)
        elif arg in ("-u", "-O", "-OO", "-B", "-I", "-E", "-s", "-S", "-b", "-bb"):
            continue
        else:
            if arg == "--":
                arg = str(next(args, "")).strip('"')
            return normalized(arg) if arg and not arg.startswith("-") else ""
    return ""


def _snowluma_entry(record, directory, script):
    if not directory or not script:
        return False
    entry = normalized(os.path.join(directory, "index.mjs"))
    if os.path.isabs(script):
        return script == entry
    if record.get("WorkingDirectory"):
        return normalized(os.path.join(record["WorkingDirectory"], script)) == entry
    # Windows launcher.bat invokes "node ./index.mjs". CIM has no cwd field.
    # Check the parent command shell's exact launcher path before claiming it.
    if os.name != "nt" or script != "index.mjs":
        return False
    parent = record.get("Parent") or {}
    if os.path.basename(normalized(parent.get("ExecutablePath"))) != "cmd.exe":
        return False
    command = re.search(r"(?:^|\s)/[ck]\s+(.+)$", parent.get("CommandLine") or "", re.I)
    return bool(command and normalized(command[1].strip().strip('"')) ==
                normalized(os.path.join(directory, "launcher.bat")))


def matches(record, kind):
    exe = normalized(record.get("ExecutablePath"))
    if not exe:
        return False
    script = _script_argument(record)
    if kind == "napcat":
        directory = configured(cfg.get("snowluma", "dir", default=""))
        return os.path.basename(exe) in ("node", "node.exe") and _snowluma_entry(record, directory, script)
    if script and not os.path.isabs(script):
        cwd = record.get("WorkingDirectory")
        script = normalized(os.path.join(cwd, script)) if cwd else ""
    python = cfg.get("astrbot", "python", default=sys.executable)
    interpreters = _exe_variants(python)
    if kind == "webui":
        interpreters.update(_exe_variants(sys.executable))
        if os.name == "nt":
            for path in tuple(interpreters):
                if os.path.basename(path) == "python.exe":
                    interpreters.add(os.path.join(os.path.dirname(path), "pythonw.exe"))
        return exe in interpreters and script == configured(cfg.resolve("scripts/hd2_webui.py"))
    if kind != "astrbot":
        return False
    launcher = _exe_variants(cfg.get("astrbot", "exe", default=""))
    if exe in launcher and exe not in interpreters:
        return True
    entries = launcher - interpreters
    app = configured(cfg.get("astrbot", "app_dir", default=""))
    if app:
        entries.add(normalized(os.path.join(app, "launch_backend.py")))
        if os.path.basename(app).lower() == "app":
            entries.add(normalized(os.path.join(os.path.dirname(app), "launch_backend.py")))
    return exe in interpreters and script in entries


def select(records, owners, kind):
    by_pid = {int(r["ProcessId"]): r for r in records}
    selected = []
    for pid in sorted(set(map(int, owners))):
        record = by_pid.get(int(pid))
        if record is None or not matches(record, kind):
            raise RuntimeError("目标端口由其他进程占用，拒绝结束进程")
        selected.append(int(pid))
    return selected


# ============ Windows 实现（PowerShell） ============

def _query(command):
    run = subprocess.run(["powershell", "-NoProfile", "-Command", command], capture_output=True, text=True, timeout=15, check=True)
    value = json.loads(run.stdout) if run.stdout.strip() else []
    return value if isinstance(value, list) else [value]


def verified_pids(kind):
    if os.name != "nt":
        return _posix_verified_pids(kind)
    owners = _query(f"Get-NetTCPConnection -LocalPort {port(kind)} -State Listen -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess | ConvertTo-Json -Compress")
    if not owners:
        return []
    ids = sorted({int(pid) for pid in owners})
    clause = " or ".join(f"ProcessId={pid}" for pid in ids)
    records = _query('Get-CimInstance Win32_Process -Filter "' + clause + '" | Select-Object ProcessId,ParentProcessId,ExecutablePath,CommandLine | ConvertTo-Json -Compress')
    if kind == "napcat":
        parents = {int(r["ParentProcessId"]) for r in records if r.get("ParentProcessId")}
        if parents:
            clause = " or ".join(f"ProcessId={pid}" for pid in parents)
            rows = _query('Get-CimInstance Win32_Process -Filter "' + clause + '" | Select-Object ProcessId,ExecutablePath,CommandLine | ConvertTo-Json -Compress')
            by_pid = {int(row["ProcessId"]): row for row in rows}
            for record in records:
                record["Parent"] = by_pid.get(record.get("ParentProcessId"))
    return select(records, owners, kind)


def stop(kind):
    pids = verified_pids(kind)
    if pids:
        if os.name != "nt":
            for pid in pids:
                try:
                    os.kill(pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
        else:
            subprocess.run(["powershell", "-NoProfile", "-Command", "Stop-Process -Id " + ",".join(map(str, pids)) + " -Force -ErrorAction Stop"], check=True, capture_output=True, timeout=15)
    return pids


def listening_status(kind, ready_message):
    try:
        if verified_pids(kind):
            return ready_message
    except (RuntimeError, OSError, subprocess.SubprocessError) as error:
        return f"⚠️ 端口 {port(kind)} 正在监听，无法核实为当前实例（{error}）"
    return f"⚠️ 无法确认端口 {port(kind)} 的监听实例"


# ============ Linux 实现（/proc） ============

_LISTEN_STATE = "0A"  # /proc/net/tcp 的 LISTEN 状态码


def _listening_inodes(port_int):
    """从 /proc/net/tcp(6) 找出该端口的监听 socket inode 集合"""
    inodes = set()
    for table in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            with open(table, encoding="ascii") as f:
                for line in f:
                    parts = line.split()
                    if len(parts) < 10 or parts[3] != _LISTEN_STATE:
                        continue
                    try:
                        local_port = int(parts[1].rsplit(":", 1)[1], 16)
                    except (ValueError, IndexError):
                        continue
                    if local_port == int(port_int):
                        inodes.add(int(parts[9]))
        except (OSError, ValueError, IndexError):
            continue
    return inodes


def _proc_record(pid):
    """读取 /proc/<pid> 构造进程记录；无权限时返回 None（安全跳过）"""
    proc_dir = f"/proc/{pid}"
    try:
        exe = os.readlink(os.path.join(proc_dir, "exe"))
        with open(os.path.join(proc_dir, "cmdline"), "rb") as f:
            argv = [a.decode("utf-8", "replace") for a in f.read().split(b"\0") if a]
        try:
            cwd = os.readlink(os.path.join(proc_dir, "cwd"))
        except OSError:
            cwd = None
        return {"ProcessId": pid, "ExecutablePath": exe, "Argv": argv, "WorkingDirectory": cwd}
    except OSError:
        return None


def _posix_verified_pids(kind):
    """Every listening socket must have an identifiable owner before stopping anything."""
    inodes = _listening_inodes(port(kind))
    if not inodes:
        return []
    owners = set()
    identified = set()
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        fddir = os.path.join("/proc", entry, "fd")
        try:
            fdnames = os.listdir(fddir)
        except OSError:
            continue
        for fd in fdnames:
            try:
                target = os.readlink(os.path.join(fddir, fd))
            except OSError:
                continue
            match = re.fullmatch(r"socket:\[(\d+)\]", target)
            if match and int(match.group(1)) in inodes:
                owners.add(int(entry))
                identified.add(int(match.group(1)))
    if identified != inodes:
        raise RuntimeError("无法核实监听端口的所有者，请在对应实例中管理该服务")
    records = [record for pid in owners if (record := _proc_record(pid)) is not None]
    return select(records, owners, kind)
