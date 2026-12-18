"""数据库连接、建表、配置读写与首次管理员初始化。"""
from __future__ import annotations

import datetime as dt
import os
import secrets
import sqlite3
import string
from pathlib import Path

import sqlite_vec

from . import config

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"


def now_iso() -> str:
    return dt.datetime.now().replace(microsecond=0).isoformat(sep="T")


def connect() -> sqlite3.Connection:
    """建立连接：WAL、外键、sqlite-vec 扩展。"""
    path = config.db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=30000")
    conn.enable_load_extension(True)
    sqlite_vec.load(conn)
    conn.enable_load_extension(False)
    return conn


def init_db(conn: sqlite3.Connection | None = None) -> None:
    """首次启动自动建表，并写入默认配置。"""
    own = conn is None
    if own:
        conn = connect()
    try:
        sql = SCHEMA_PATH.read_text(encoding="utf-8").replace("{{EMBED_DIM}}", str(config.EMBED_DIM))
        conn.executescript(sql)
        for key, value in config.DEFAULT_SETTINGS.items():
            conn.execute(
                "INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)", (key, value)
            )
        conn.commit()
    finally:
        if own:
            conn.close()


def get_setting(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO settings(key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = datetime('now','localtime')",
        (key, str(value)),
    )


def get_int_setting(conn: sqlite3.Connection, key: str, default: int) -> int:
    try:
        return int(get_setting(conn, key, str(default)) or default)
    except (TypeError, ValueError):
        return default


def _random_password(length: int = 12) -> str:
    """生成满足策略（至少 8 位、含字母与数字）的初始密码。"""
    alphabet = string.ascii_letters + string.digits
    while True:
        pwd = "".join(secrets.choice(alphabet) for _ in range(length))
        if any(c.isalpha() for c in pwd) and any(c.isdigit() for c in pwd):
            return pwd


def ensure_admin(conn: sqlite3.Connection) -> str | None:
    """库中无用户时创建管理员账号；返回初始密码（仅首次创建时）。"""
    from .auth import hash_password  # 避免循环导入

    count = conn.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"]
    if count:
        return None
    username = os.environ.get("KB_ADMIN_USERNAME", "admin").strip().lower()
    display_name = os.environ.get("KB_ADMIN_NAME", "系统管理员").strip() or "系统管理员"
    password = os.environ.get("KB_ADMIN_PASSWORD") or _random_password()
    digest, salt = hash_password(password)
    ts = now_iso()
    conn.execute(
        "INSERT INTO users(username, display_name, password_hash, salt, role, is_active, created_at, updated_at)"
        " VALUES (?, ?, ?, ?, 'admin', 1, ?, ?)",
        (username, display_name, digest, salt, ts, ts),
    )
    conn.commit()
    return password


def reset_running_jobs(conn: sqlite3.Connection) -> None:
    """启动时把 running 任务重置为 queued，避免异常退出后任务卡死。"""
    conn.execute(
        "UPDATE jobs SET status = 'queued', updated_at = ? WHERE status = 'running'", (now_iso(),)
    )
    conn.execute(
        "UPDATE files SET status = 'queued', updated_at = ? WHERE status IN ('parsing','chunking','embedding')",
        (now_iso(),),
    )
    conn.commit()


def enqueue_job(conn: sqlite3.Connection, file_id: int) -> int:
    ts = now_iso()
    cur = conn.execute(
        "INSERT INTO jobs(file_id, status, attempts, created_at, updated_at) VALUES (?, 'queued', 0, ?, ?)",
        (file_id, ts, ts),
    )
    return int(cur.lastrowid)
