"""备份与恢复（PRD 12、M1 验收）。"""
from __future__ import annotations

from app import backup, db


def test_backup_and_restore(admin):
    client, _csrf = admin
    from conftest import SEED_XLSX

    client.post(
        "/api/bids/import",
        files={"file": ("seed.xlsx", SEED_XLSX.read_bytes(),
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        data={"mode": "upsert", "confirm": "true"},
        headers={"X-CSRF-Token": _csrf},
    )
    assert client.get("/api/bids?page_size=100").json()["total"] == 12

    destination = backup.create_backup()
    assert (destination / "kb.db").exists()
    assert (destination / "files").exists()

    # 破坏数据
    conn = db.connect()
    conn.execute("DELETE FROM bid_competitors")
    conn.execute("DELETE FROM bids")
    conn.commit()
    conn.close()
    assert client.get("/api/bids").json()["total"] == 0

    backup.restore_backup(destination)
    assert client.get("/api/bids?page_size=100").json()["total"] == 12
    assert client.get("/").status_code == 200


def test_backup_retention(admin):
    for _ in range(15):
        backup.create_backup(keep=14)
    assert len(backup.list_backups()) <= 14
