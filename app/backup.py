"""备份与恢复（PRD 第十二章）。"""
from __future__ import annotations

import datetime as dt
import shutil
import sqlite3
from pathlib import Path

from . import config, db


def create_backup(keep: int = 14) -> Path:
    """SQLite 在线备份 + 复制 files 目录，默认保留最近 14 份。"""
    config.ensure_dirs()
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M")
    dest = config.backups_dir() / stamp
    suffix = 1
    while dest.exists():
        dest = config.backups_dir() / f"{stamp}-{suffix}"
        suffix += 1
    dest.mkdir(parents=True)

    source = db.connect()
    target = sqlite3.connect(dest / "kb.db")
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()

    if config.files_dir().exists():
        shutil.copytree(config.files_dir(), dest / "files", dirs_exist_ok=True)
    _prune(keep)
    return dest


def _prune(keep: int) -> None:
    directories = sorted(
        [path for path in config.backups_dir().iterdir() if path.is_dir()],
        key=lambda path: path.name,
        reverse=True,
    )
    for old in directories[keep:]:
        shutil.rmtree(old, ignore_errors=True)


def list_backups() -> list[Path]:
    if not config.backups_dir().exists():
        return []
    return sorted(
        [path for path in config.backups_dir().iterdir() if path.is_dir()],
        key=lambda path: path.name,
        reverse=True,
    )


def restore_backup(source: str | Path) -> None:
    """停止服务后替换数据库与文件目录。"""
    src = Path(source).expanduser().resolve()
    if not (src / "kb.db").exists():
        raise FileNotFoundError(f"备份目录中没有 kb.db：{src}")
    config.ensure_dirs()
    target = config.db_path()
    for suffix in ("", "-wal", "-shm"):
        try:
            Path(str(target) + suffix).unlink()
        except FileNotFoundError:
            pass
    shutil.copy2(src / "kb.db", target)
    if (src / "files").exists():
        shutil.rmtree(config.files_dir(), ignore_errors=True)
        shutil.copytree(src / "files", config.files_dir())
