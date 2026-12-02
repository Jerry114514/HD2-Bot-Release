"""Stage and deploy the HD2 plugins while preserving configuration and backups."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
from uuid import uuid4

ROOT = Path(__file__).resolve().parent


def _target_path(target, relative):
    path = target / relative
    if path.resolve() != path or not path.is_relative_to(target):
        raise ValueError(f"部署目标包含链接或无效路径：{relative}")
    return path


def _plan(target, update):
    copied = []
    source_plugins = ROOT / "plugins"
    for source in sorted(source_plugins.glob("astrbot_plugin_hd2_*/**/*")):
        relative = source.relative_to(source_plugins)
        if not source.is_file() or {"cache", "__pycache__"}.intersection(relative.parts):
            continue
        dest = _target_path(target, relative)
        if dest.exists():
            if dest.name == "welcome_config.json" or source.read_bytes() == dest.read_bytes():
                continue
            if not update:
                raise ValueError(f"已有不同文件 {relative}；预览后使用 --update，旧文件将备份")
        copied.append(str(relative))
    return copied


@contextmanager
def _sync_lock(history):
    lock_path = _target_path(history, "sync.lock")
    with lock_path.open("a+b") as stream:
        if os.name == "nt":
            import msvcrt
            if stream.tell() == 0:
                stream.write(b"\0")
                stream.flush()
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield  # Closing the descriptor releases the OS lock, including after a crash.


def _digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _rollback(target, history, journal, work):
    plan = json.loads(journal.read_text(encoding="utf-8"))
    backup = _target_path(history, plan["backup"])
    conflicts = []
    for row in reversed(plan["files"]):
        name = row["path"]
        dest = _target_path(target, name)
        old = _target_path(backup, name)
        try:
            current = _digest(dest) if dest.exists() else None
            if current == row["old"]:
                continue
            if current != row["new"]:
                raise ValueError("部署期间有其他修改")
            if row["old"] is None:
                dest.unlink()
            else:
                if _digest(old) != row["old"]:
                    raise ValueError("备份发生变化")
                restored = work / uuid4().hex
                shutil.copy2(old, restored)
                restored.replace(dest)
        except (OSError, ValueError) as error:
            conflicts.append(f"{name}（{error}）")
    if conflicts:
        raise RuntimeError(f"部分文件需核对，原始备份位于 {backup}：" + "、".join(conflicts))
    journal.unlink()


def sync(target, dry_run=False, update=False):
    target = Path(target).resolve()
    if dry_run:
        return _plan(target, update=True)
    history = _target_path(target, ".hd2-sync-backups")
    history.mkdir(parents=True, exist_ok=True)
    with _sync_lock(history), tempfile.TemporaryDirectory(dir=history) as staging:
        work = Path(staging)
        journal = _target_path(history, "pending.json")
        if journal.is_file():
            _rollback(target, history, journal, work)
        copied = _plan(target, update)
        if not copied:
            return []
        backup = history / uuid4().hex
        files = []
        for name in copied:
            dest = _target_path(target, name)
            staged = work / name
            staged.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / "plugins" / name, staged)
            old_digest = None
            if dest.exists():
                old = backup / name
                old.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(dest, old)
                old_digest = _digest(old)
            files.append({"path": name, "old": old_digest, "new": _digest(staged)})
        pending = work / "pending.json"
        pending.write_text(json.dumps({"backup": backup.name, "files": files}), encoding="utf-8")
        pending.replace(journal)
        try:
            for row in files:
                dest = _target_path(target, row["path"])
                if (_digest(dest) if dest.exists() else None) != row["old"]:
                    raise RuntimeError(f"部署期间文件发生变化：{row['path']}")
                dest.parent.mkdir(parents=True, exist_ok=True)
                (work / row["path"]).replace(dest)
            journal.unlink()
        except BaseException:
            _rollback(target, history, journal, work)
            raise
    return copied


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--target",required=True,type=Path,help="AstrBot data/plugins directory")
    parser.add_argument("--dry-run",action="store_true")
    parser.add_argument("--update",action="store_true")
    args=parser.parse_args()
    files=sync(args.target,args.dry_run,args.update)
    print(("将同步" if args.dry_run else "已同步") + f" {len(files)} 个文件；请在 AstrBot 重载插件。")


if __name__=="__main__":main()
