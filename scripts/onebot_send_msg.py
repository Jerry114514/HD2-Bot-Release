# -*- coding: utf-8 -*-
"""OneBot v11 HTTP 通用消息发送脚本：python onebot_send_msg.py <消息文件路径> [群号]

协议端为 SnowLuma（NapCat 同团队新一代实现）：不再走 NapCat WebUI 的
debug-primary 私有接口，改用标准 OneBot v11 HTTP（默认 http://127.0.0.1:3000），
鉴权用 snowluma.access_token（Bearer）。消息以 CQ 码字符串发送，
需在 SnowLuma 的 onebot 配置里把 messageFormat 设为 string。
"""
import json
from http.client import HTTPException
import os
from pathlib import Path
import socket
import sys
import urllib.error
import urllib.request

sys.path.insert(0, os.environ.get("HD2_PROJECT_DIR") or str(Path(__file__).resolve().parents[1]))
import hd2_config as cfg


def send(group_id: int, message: str):
    base = cfg.get("snowluma", "onebot_http", default="http://127.0.0.1:3000").rstrip("/")
    token = cfg.get("snowluma", "access_token", default="")
    if not token:
        return "FAILED", "未配置 snowluma.access_token"
    payload = {"group_id": group_id, "message": message, "auto_escape": False}
    req = urllib.request.Request(
        base + "/send_group_msg",
        data=json.dumps(payload).encode("utf-8"), method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as e:
        state = "UNKNOWN" if e.code == 408 or e.code >= 500 else "FAILED"
        return state, f"OneBot HTTP {e.code}"
    except urllib.error.URLError as e:
        state = "FAILED" if isinstance(e.reason, (ConnectionRefusedError, socket.gaierror)) else "UNKNOWN"
        return state, f"OneBot 连接异常（{type(e.reason).__name__}）"
    except (OSError, ValueError, EOFError, HTTPException) as e:
        return "UNKNOWN", f"未收到完整 OneBot 回执（{type(e).__name__}）"
    if not isinstance(body, dict):
        return "UNKNOWN", "OneBot 回执格式无效"
    status, code = body.get("status"), body.get("retcode")
    if (status == "ok" or code == 0) and status in (None, "ok") and code in (None, 0):
        return "OK", ""
    if status == "failed" or (isinstance(code, int) and code not in (0, 1)):
        return "FAILED", f"OneBot 拒绝发送（retcode={code}）"
    return "UNKNOWN", "OneBot 尚未确认发送"


def main(args):
    if not args:
        print("USAGE: python onebot_send_msg.py <msg_file> [group_id]")
        return 2
    msg_file = Path(args[0])
    group_id = int(args[1]) if len(args) > 1 else int(cfg.get("bot", "default_group", default=0))
    if not msg_file.is_file():
        print(f"RESULT: FILE_NOT_FOUND {msg_file}")
        return 1
    state, detail = send(group_id, msg_file.read_text(encoding="utf-8"))
    if detail:
        print(detail)
    print("RESULT:", state)
    return {"OK": 0, "FAILED": 1, "UNKNOWN": 3}[state]


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))
