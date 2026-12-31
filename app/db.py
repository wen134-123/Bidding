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


def _index_names(conn: sqlite3.Connection, table: str) -> list[str]:
    """显式命名索引（sqlite 自动索引 sql 为 NULL，随表一起删除，不能也无需 DROP）。"""
    return [
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type='index' AND tbl_name=? AND sql IS NOT NULL",
            (table,),
        )
    ]


def _common_columns(conn: sqlite3.Connection, old_table: str, new_table: str) -> list[str]:
    old_cols = {row[1] for row in conn.execute(f'PRAGMA table_info("{old_table}")')}
    new_cols = [row[1] for row in conn.execute(f'PRAGMA table_info("{new_table}")')]
    return [name for name in new_cols if name in old_cols]


def _copy_rows(conn: sqlite3.Connection, old_table: str, new_table: str) -> None:
    columns = _common_columns(conn, old_table, new_table)
    quoted = ", ".join(f'"{name}"' for name in columns)
    conn.execute(
        f'INSERT INTO "{new_table}" ({quoted}) SELECT {quoted} FROM "{old_table}"'
    )


def _rebuild_table(
    conn: sqlite3.Connection,
    schema_sql: str,
    table: str,
    old_suffix: str = "_old",
) -> None:
    """在关闭外键改写的前提下重建单表并搬移数据。

    必须设置 legacy_alter_table=ON：否则 ALTER TABLE RENAME 会把引用该表的
    子表外键/视图一并改写到临时表名，删除临时表后子表外键将指向不存在的表。
    """
    old_table = f"{table}{old_suffix}"
    conn.execute(f'ALTER TABLE "{table}" RENAME TO "{old_table}"')
    for index_name in _index_names(conn, old_table):
        conn.execute(f"DROP INDEX IF EXISTS {index_name}")
    # schema 中 CREATE TABLE/INDEX 均为 IF NOT EXISTS，只会补建被改名的表及其索引
    conn.executescript(schema_sql)
    _copy_rows(conn, old_table, table)
    conn.execute(f'DROP TABLE "{old_table}"')


def _migrate_bids_abandon_result(conn: sqlite3.Connection, schema_sql: str) -> None:
    """旧库 bids.result 的 CHECK 不含 abandon（放弃），SQLite 需重建表迁移。"""
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='bids'"
    ).fetchone()
    if row is None or "abandon" in (row["sql"] or ""):
        return

    conn.commit()
    conn.execute("PRAGMA foreign_keys=OFF")
    conn.execute("PRAGMA legacy_alter_table=ON")
    try:
        _rebuild_table(conn, schema_sql, "bids")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.execute("PRAGMA legacy_alter_table=OFF")
        conn.execute("PRAGMA foreign_keys=ON")


def _ensure_bid_ledger_seq(conn: sqlite3.Connection) -> None:
    """补齐台账稳定序号；存量数据按 id 顺序回填，之后只补空值。"""
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='bids'"
    ).fetchone()
    if row is None:
        return

    columns = {item[1] for item in conn.execute('PRAGMA table_info("bids")')}
    newly_added = "ledger_seq" not in columns
    if newly_added:
        conn.execute("ALTER TABLE bids ADD COLUMN ledger_seq INTEGER")

    if newly_added:
        bid_ids = [
            item[0]
            for item in conn.execute("SELECT id FROM bids ORDER BY id").fetchall()
        ]
        for sequence, bid_id in enumerate(bid_ids, start=1):
            conn.execute(
                "UPDATE bids SET ledger_seq = ? WHERE id = ?", (sequence, bid_id)
            )
        return

    next_sequence = conn.execute(
        "SELECT COALESCE(MAX(ledger_seq), 0) + 1 FROM bids"
    ).fetchone()[0]
    missing_ids = [
        item[0]
        for item in conn.execute(
            "SELECT id FROM bids WHERE ledger_seq IS NULL ORDER BY id"
        ).fetchall()
    ]
    for bid_id in missing_ids:
        conn.execute(
            "UPDATE bids SET ledger_seq = ? WHERE id = ?", (next_sequence, bid_id)
        )
        next_sequence += 1


def _ensure_v2_columns(conn: sqlite3.Connection) -> None:
    """为第一版数据库补齐第二版新增列；每条 ALTER 均可重复执行。"""
    additions = {
        "bids": {
            "planned_end_date": "TEXT",
            "actual_months": "REAL",
            "actual_labor_cost": "REAL",
        },
        "bid_competitors": {
            "source": "TEXT NOT NULL DEFAULT 'manual'",
        },
        "scorecards": {
            "source": "TEXT NOT NULL DEFAULT 'manual'",
        },
        "components": {
            "source_deleted_at": "TEXT",
            "source_snapshot": "TEXT",
            "source_file_id": "INTEGER REFERENCES files(id)",
            "source_content_hash": "TEXT",
        },
    }
    for table, columns in additions.items():
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone()
        if not exists:
            continue
        present = {row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')}
        for name, declaration in columns.items():
            if name not in present:
                conn.execute(f'ALTER TABLE "{table}" ADD COLUMN "{name}" {declaration}')


def _migrate_component_rejected_status(conn: sqlite3.Connection, schema_sql: str) -> None:
    """把 components.audit_status 的 CHECK 扩展为允许 rejected。"""
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='components'"
    ).fetchone()
    if row is None or "rejected" in (row["sql"] or ""):
        return

    conn.commit()
    conn.execute("PRAGMA foreign_keys=OFF")
    conn.execute("PRAGMA legacy_alter_table=ON")
    try:
        _rebuild_table(conn, schema_sql, "components")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.execute("PRAGMA legacy_alter_table=OFF")
        conn.execute("PRAGMA foreign_keys=ON")


def _repair_rewritten_bids_foreign_keys(conn: sqlite3.Connection, schema_sql: str) -> None:
    """修复早期迁移缺陷：子表外键被 RENAME 改写成 bids_old（该临时表已删除）。

    检测建表 SQL 中残留 bids_old 引用的业务子表，按最新 schema 重建并保留数据。
    """
    broken = [
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type='table' AND sql LIKE '%bids_old%' "
            "AND name NOT LIKE '%\\_old' ESCAPE '\\'"
        )
    ]
    if not broken:
        return

    conn.commit()
    conn.execute("PRAGMA foreign_keys=OFF")
    conn.execute("PRAGMA legacy_alter_table=ON")
    suffix = "_fkrepair_old"
    try:
        for table in broken:
            old_table = f"{table}{suffix}"
            conn.execute(f'ALTER TABLE "{table}" RENAME TO "{old_table}"')
            for index_name in _index_names(conn, old_table):
                conn.execute(f"DROP INDEX IF EXISTS {index_name}")
        # 统一改名后一次性补建所有缺失表与索引
        conn.executescript(schema_sql)
        for table in broken:
            _copy_rows(conn, f"{table}{suffix}", table)
            conn.execute(f'DROP TABLE "{table}{suffix}"')
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.execute("PRAGMA legacy_alter_table=OFF")
        conn.execute("PRAGMA foreign_keys=ON")

    violations = conn.execute("PRAGMA foreign_key_check").fetchall()
    if violations:
        # 不阻断启动，但记录到日志便于排查
        import logging

        logging.getLogger("kb").warning("foreign_key_check 发现 %d 条异常", len(violations))


def init_db(conn: sqlite3.Connection | None = None) -> None:
    """首次启动自动建表，并写入默认配置。"""
    own = conn is None
    if own:
        conn = connect()
    try:
        sql = SCHEMA_PATH.read_text(encoding="utf-8").replace("{{EMBED_DIM}}", str(config.EMBED_DIM))
        # 必须先补列再执行 schema：旧库尚没有 ledger_seq 时，后续唯一索引才能创建。
        _ensure_bid_ledger_seq(conn)
        _ensure_v2_columns(conn)
        conn.executescript(sql)
        _migrate_bids_abandon_result(conn, sql)
        _migrate_component_rejected_status(conn, sql)
        _repair_rewritten_bids_foreign_keys(conn, sql)
        _ensure_bid_ledger_seq(conn)
        for key, value in config.DEFAULT_SETTINGS.items():
            conn.execute(
                "INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)", (key, value)
            )
        # 旧版本默认单文件上限 100MB，按用户要求提升到 600MB；
        # 仅迁移仍停留在旧默认值的库，管理员手动设置过的其他值保持不变。
        conn.execute(
            "UPDATE settings SET value = '600' "
            "WHERE key = 'max_upload_mb' AND value = '100'"
        )
        conn.commit()
    finally:
        if own:
            conn.close()


def get_setting(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def next_bid_ledger_seq(conn: sqlite3.Connection) -> int:
    """返回下一个台账序号；调用方需在同一写事务中完成插入。"""
    return int(
        conn.execute("SELECT COALESCE(MAX(ledger_seq), 0) + 1 FROM bids").fetchone()[0]
    )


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
