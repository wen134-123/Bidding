"""bids 结果枚举迁移与子表外键修复的回归测试。"""
from __future__ import annotations

import sqlite3

import pytest

from app import config, db


@pytest.fixture()
def tmp_db(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "KB_DATA_DIR", tmp_path)
    conn = db.connect()
    yield conn
    conn.close()


def test_abandon_migration_keeps_child_foreign_keys(tmp_db):
    conn = tmp_db
    # 模拟旧版 bids（CHECK 不含 abandon）与子表外键
    conn.executescript(
        """
        CREATE TABLE bids (
            id INTEGER PRIMARY KEY,
            project_name TEXT NOT NULL,
            year INTEGER,
            notice_url TEXT,
            result TEXT NOT NULL CHECK (result IN ('win','lose','void','pending'))
        );
        CREATE TABLE bid_competitors (
            id INTEGER PRIMARY KEY,
            bid_id INTEGER NOT NULL REFERENCES bids(id) ON DELETE CASCADE,
            sort_order INTEGER NOT NULL,
            name TEXT NOT NULL
        );
        INSERT INTO bids(id, project_name, year, result) VALUES (1, '旧项目', 2025, 'win');
        INSERT INTO bid_competitors(bid_id, sort_order, name) VALUES (1, 1, '对手甲');
        """
    )
    conn.commit()

    db.init_db(conn)

    # 数据保留
    assert conn.execute("SELECT project_name, result FROM bids WHERE id=1").fetchone()[:] == ("旧项目", "win")
    assert conn.execute("SELECT name FROM bid_competitors WHERE bid_id=1").fetchone()[0] == "对手甲"

    # 子表外键仍指向 bids，而不是被改名的临时表
    fk_sql = conn.execute(
        "SELECT sql FROM sqlite_master WHERE name='bid_competitors'"
    ).fetchone()[0]
    assert "bids_old" not in fk_sql
    assert "REFERENCES bids" in fk_sql

    # 新枚举可写入，外键可用
    conn.execute("INSERT INTO bids(project_name, year, result) VALUES ('放弃项目', 2026, 'abandon')")
    conn.execute(
        "INSERT INTO bid_competitors(bid_id, sort_order, name) VALUES (2, 1, '对手乙')"
    )
    conn.commit()
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_repair_dangling_bids_old_foreign_keys(tmp_db):
    conn = tmp_db
    # 先建最新 bids，再模拟缺陷迁移后子表外键指向已删除的 bids_old
    conn.execute("PRAGMA foreign_keys=OFF")
    conn.executescript(
        """
        CREATE TABLE bids (
            id INTEGER PRIMARY KEY,
            project_name TEXT NOT NULL,
            year INTEGER,
            notice_url TEXT,
            result TEXT NOT NULL CHECK (result IN ('win','lose','void','pending','abandon'))
        );
        CREATE TABLE bid_competitors (
            id INTEGER PRIMARY KEY,
            bid_id INTEGER NOT NULL REFERENCES "bids_old"(id),
            sort_order INTEGER NOT NULL,
            name TEXT NOT NULL
        );
        CREATE TABLE scorecards (
            id INTEGER PRIMARY KEY,
            project_name TEXT NOT NULL,
            bid_id INTEGER REFERENCES "bids_old"(id)
        );
        CREATE TABLE performances (
            id INTEGER PRIMARY KEY,
            bid_id INTEGER REFERENCES "bids_old"(id),
            project_name TEXT NOT NULL
        );
        INSERT INTO bids(id, project_name, result) VALUES (7, '修复项目', 'abandon');
        INSERT INTO bid_competitors(bid_id, sort_order, name) VALUES (7, 1, '对手丙');
        INSERT INTO scorecards(project_name, bid_id) VALUES ('修复项目', 7);
        INSERT INTO performances(project_name, bid_id) VALUES ('业绩甲', 7);
        """
    )
    conn.commit()

    db.init_db(conn)

    for table in ("bid_competitors", "scorecards", "performances"):
        sql = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone()[0]
        assert "bids_old" not in sql, table

    assert conn.execute("SELECT COUNT(*) FROM bid_competitors").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM scorecards").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM performances").fetchone()[0] == 1
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []

    # 外键关系恢复：按 bid 关联查询可用
    row = conn.execute(
        "SELECT b.project_name, c.name FROM bids b "
        "JOIN bid_competitors c ON c.bid_id = b.id WHERE b.id=7"
    ).fetchone()
    assert tuple(row) == ("修复项目", "对手丙")


def test_ledger_seq_backfill_is_stable_and_idempotent(tmp_db):
    conn = tmp_db
    conn.executescript(
        """
        CREATE TABLE bids (
            id INTEGER PRIMARY KEY,
            project_name TEXT NOT NULL,
            year INTEGER,
            notice_url TEXT,
            result TEXT NOT NULL CHECK (result IN ('win','lose','void','pending','abandon'))
        );
        INSERT INTO bids(id, project_name, year, result) VALUES (7, '项目七', 2026, 'win');
        INSERT INTO bids(id, project_name, year, result) VALUES (9, '项目九', 2026, 'win');
        """
    )
    conn.commit()

    db.init_db(conn)

    rows = conn.execute("SELECT id, ledger_seq FROM bids ORDER BY id").fetchall()
    assert [(row["id"], row["ledger_seq"]) for row in rows] == [(7, 1), (9, 2)]

    db.init_db(conn)

    rows = conn.execute("SELECT id, ledger_seq FROM bids ORDER BY id").fetchall()
    assert [(row["id"], row["ledger_seq"]) for row in rows] == [(7, 1), (9, 2)]
    assert db.next_bid_ledger_seq(conn) == 3
