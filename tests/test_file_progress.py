"""文件处理进度展示口径。"""
from __future__ import annotations

from app import db


def test_indexed_file_shows_complete_progress_even_with_evidence_chunks(admin):
    client, _csrf = admin
    conn = db.connect()
    try:
        ts = db.now_iso()
        conn.execute(
            "INSERT INTO files(original_name, stored_name, ext, doc_type, size_bytes, sha256,"
            " status, pages_total, chunks_total, chunks_indexed, chunks_evidence,"
            " chunks_duplicate, uploaded_by, created_at, updated_at, processed_at)"
            " VALUES (?, ?, 'docx', 'tender', 1024, 'sha', 'indexed', 0, 54, 52, 2, 0, 1, ?, ?, ?)",
            ("证据片段文件.docx", "progress-test.docx", ts, ts, ts),
        )
        conn.commit()
    finally:
        conn.close()

    html = client.get("/files").text

    assert "索引完成" in html
    assert "52/54" not in html
    assert 'style="width: 100%;"' in html
