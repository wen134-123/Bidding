"""已完成文件也允许管理员手动重建索引。"""
from __future__ import annotations

from app import db


def test_indexed_file_can_be_reprocessed(admin):
    client, csrf = admin
    conn = db.connect()
    try:
        ts = db.now_iso()
        cursor = conn.execute(
            "INSERT INTO files(original_name, stored_name, ext, doc_type, size_bytes, sha256,"
            " status, chunks_total, chunks_indexed, chunks_evidence, uploaded_by,"
            " created_at, updated_at, processed_at)"
            " VALUES (?, ?, 'docx', 'tender', 1024, 'sha-reprocess', 'indexed', 54, 52, 2, 1, ?, ?, ?)",
            ("需要重建的文件.docx", "reprocess-test.docx", ts, ts, ts),
        )
        file_id = int(cursor.lastrowid)
        conn.commit()
    finally:
        conn.close()

    page = client.get("/files")
    assert 'action="/files/%s/reprocess"' % file_id in page.text
    assert "重新处理文件" in page.text

    response = client.post(
        f"/files/{file_id}/reprocess",
        data={"csrf_token": csrf},
        follow_redirects=False,
    )

    assert response.status_code == 303
    conn = db.connect()
    try:
        row = conn.execute(
            "SELECT status, chunks_total, chunks_indexed, chunks_evidence, processed_at"
            " FROM files WHERE id = ?",
            (file_id,),
        ).fetchone()
        assert row["status"] == "queued"
        assert row["chunks_total"] == 0
        assert row["chunks_indexed"] == 0
        assert row["chunks_evidence"] == 0
        assert row["processed_at"] is None
    finally:
        conn.close()
