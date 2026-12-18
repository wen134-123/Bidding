"""文件流水线与混合检索（PRD 8、9、13 章 M4/M5）。"""
from __future__ import annotations

import hashlib
import shutil

import pytest

from app import config, db
from app.processing import worker
from conftest import login, make_evidence_docx, make_scanned_pdf, make_text_docx, make_text_pdf


def _ingest(conn, path, doc_type="bid"):
    """把本地文件登记进 files 表并同步跑一次流水线。"""
    ext = path.suffix.lower().lstrip(".")
    stored_name = f"{hashlib.md5(path.name.encode()).hexdigest()}.{ext}"
    shutil.copy(path, config.files_dir() / stored_name)
    ts = db.now_iso()
    cursor = conn.execute(
        "INSERT INTO files(original_name, stored_name, ext, doc_type, size_bytes, sha256, status,"
        " pages_done, chunks_total, chunks_indexed, chunks_evidence, chunks_duplicate,"
        " uploaded_by, created_at, updated_at)"
        " VALUES (?, ?, ?, ?, ?, ?, 'queued', 0, 0, 0, 0, 0, 1, ?, ?)",
        (path.name, stored_name, ext, doc_type, path.stat().st_size, "x", ts, ts),
    )
    conn.commit()
    db.enqueue_job(conn, cursor.lastrowid)
    worker.run_pending(conn)
    return cursor.lastrowid


def test_pdf_pipeline_keyword_search(client, fake_embed, tmp_path):
    from app import search

    conn = db.connect()
    file_id = _ingest(conn, make_text_pdf(tmp_path / "招标文件.pdf"), "tender")
    row = conn.execute("SELECT * FROM files WHERE id = ?", (file_id,)).fetchone()
    assert row["status"] == "indexed"
    assert row["chunks_total"] > 0
    assert row["chunks_indexed"] > 0

    chunks = conn.execute(
        "SELECT * FROM file_chunks WHERE file_id = ? AND category = 'content'", (file_id,)
    ).fetchall()
    assert chunks
    assert all(chunk["page_no"] >= 1 for chunk in chunks)
    assert all(chunk["heading_path"] for chunk in chunks)

    result = search.run_search(conn, "驻场人员排班", k=10)
    assert result["mode"] == "hybrid"
    assert result["items"]
    assert any("排班" in item["text"] for item in result["items"])
    first = result["items"][0]
    assert first["file_id"] == file_id
    assert first["page_no"] is not None
    assert "<mark>" in first["snippet"]

    vector_count = conn.execute("SELECT COUNT(*) AS n FROM vec_chunks").fetchone()["n"]
    assert vector_count == row["chunks_indexed"]
    conn.close()


def test_docx_pipeline_and_evidence_category(client, fake_embed, tmp_path):
    conn = db.connect()
    file_id = _ingest(conn, make_text_docx(tmp_path / "投标文件.docx"), "bid")
    row = conn.execute("SELECT * FROM files WHERE id = ?", (file_id,)).fetchone()
    assert row["status"] == "indexed"
    assert row["chunks_total"] >= 2
    table_chunks = conn.execute(
        "SELECT text FROM file_chunks WHERE file_id = ? AND text LIKE '%项目经理 | 1%'", (file_id,)
    ).fetchall()
    assert table_chunks

    evidence_id = _ingest(conn, make_evidence_docx(tmp_path / "资格证明.docx"), "certificate")
    evidence_row = conn.execute("SELECT * FROM files WHERE id = ?", (evidence_id,)).fetchone()
    assert evidence_row["chunks_evidence"] >= 1
    assert evidence_row["chunks_indexed"] == 0
    conn.close()


def test_scanned_pdf_needs_ocr(client, tmp_path):
    conn = db.connect()
    file_id = _ingest(conn, make_scanned_pdf(tmp_path / "扫描件.pdf"), "certificate")
    row = conn.execute("SELECT * FROM files WHERE id = ?", (file_id,)).fetchone()
    assert row["status"] == "needs_ocr"
    assert "待识别" in row["error_msg"]
    assert conn.execute("SELECT COUNT(*) AS n FROM file_chunks").fetchone()["n"] == 0
    conn.close()


def test_duplicate_file_not_reembedded(client, fake_embed, tmp_path):
    conn = db.connect()
    path = make_text_pdf(tmp_path / "重复.pdf")
    first = _ingest(conn, path, "bid")
    second = _ingest(conn, path, "bid")
    first_row = conn.execute("SELECT * FROM files WHERE id = ?", (first,)).fetchone()
    second_row = conn.execute("SELECT * FROM files WHERE id = ?", (second,)).fetchone()
    assert second_row["chunks_duplicate"] == second_row["chunks_total"]
    assert second_row["chunks_indexed"] == 0
    total_vectors = conn.execute("SELECT COUNT(*) AS n FROM vec_chunks").fetchone()["n"]
    assert total_vectors == first_row["chunks_indexed"]
    conn.close()


def test_embedding_unavailable_marks_failed(client, tmp_path):
    conn = db.connect()
    file_id = _ingest(conn, make_text_pdf(tmp_path / "无嵌入.pdf"), "bid")
    row = conn.execute("SELECT * FROM files WHERE id = ?", (file_id,)).fetchone()
    assert row["status"] == "failed"
    assert row["error_msg"]
    assert conn.execute("SELECT COUNT(*) AS n FROM file_chunks").fetchone()["n"] == 0
    conn.close()


def test_delete_removes_chunks_and_vectors(client, fake_embed, tmp_path):
    conn = db.connect()
    file_id = _ingest(conn, make_text_pdf(tmp_path / "待删除.pdf"), "bid")
    before = conn.execute("SELECT COUNT(*) AS n FROM vec_chunks").fetchone()["n"]
    assert before > 0
    worker.purge_file_chunks(conn, file_id)
    conn.execute("DELETE FROM files WHERE id = ?", (file_id,))
    conn.commit()
    assert conn.execute("SELECT COUNT(*) AS n FROM file_chunks").fetchone()["n"] == 0
    assert conn.execute("SELECT COUNT(*) AS n FROM vec_chunks").fetchone()["n"] == 0
    fts_hits = conn.execute(
        "SELECT COUNT(*) AS n FROM file_chunks_fts WHERE file_chunks_fts MATCH '驻场'"
    ).fetchone()["n"]
    assert fts_hits == 0
    conn.close()


def test_search_degrades_without_embed(client, tmp_path):
    conn = db.connect()
    _ingest(conn, make_text_docx(tmp_path / "降级.docx"), "bid")
    conn.close()
    from app import search

    connection = db.connect()
    result = search.run_search(connection, "驻场人员排班")
    connection.close()
    assert result["mode"] == "keyword"


def test_search_page_accepts_multiple_doc_types(admin, fake_embed, tmp_path):
    client, _csrf = admin
    conn = db.connect()
    _ingest(conn, make_text_docx(tmp_path / "多类型筛选.docx"), "bid")
    conn.close()

    response = client.get("/search", params=[
        ("q", "驻场人员排班"),
        ("doc_type", "tender"),
        ("doc_type", "bid"),
    ])
    assert response.status_code == 200
    assert "多类型筛选.docx" in response.text
    assert 'value="bid"' in response.text


def test_file_api_requires_login(client):
    assert client.get("/files/1/raw", follow_redirects=False).status_code == 302
    assert client.get("/files/1/pdf", follow_redirects=False).status_code == 302


def test_upload_and_reprocess_api(admin, fake_embed, tmp_path):
    client, csrf = admin
    path = make_text_pdf(tmp_path / "上传测试.pdf", pages=2)
    data = path.read_bytes()
    response = client.post(
        "/api/files",
        files={"file": (path.name, data, "application/pdf")},
        data={"doc_type": "tender", "csrf_token": csrf},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 201, response.text
    file_id = response.json()["id"]
    assert response.json()["status"] == "uploaded"

    # 测试环境关闭了后台线程，这里手动跑一次
    conn = db.connect()
    worker.run_pending(conn)
    row = conn.execute("SELECT * FROM files WHERE id = ?", (file_id,)).fetchone()
    assert row["status"] == "indexed"
    conn.close()

    response = client.post(f"/api/files/{file_id}/reprocess", headers={"X-CSRF-Token": csrf})
    assert response.status_code == 200
    assert response.json()["ok"] is True

    response = client.delete(f"/api/files/{file_id}", headers={"X-CSRF-Token": csrf})
    assert response.status_code == 200
    assert client.get(f"/api/files/{file_id}").status_code == 404


def test_upload_rejects_bad_extension(admin):
    client, csrf = admin
    response = client.post(
        "/api/files",
        files={"file": ("bad.exe", b"MZ", "application/octet-stream")},
        data={"doc_type": "other", "csrf_token": csrf},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 415


def test_bidder_cannot_reprocess_another_users_file(admin, tmp_path):
    client, csrf = admin
    response = client.post(
        "/api/users",
        json={"username": "bidder2", "display_name": "另一位专员", "role": "bidder", "password": "bidder123"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 201, response.text

    path = make_text_pdf(tmp_path / "权限测试.pdf", pages=1)
    response = client.post(
        "/api/files",
        files={"file": (path.name, path.read_bytes(), "application/pdf")},
        data={"doc_type": "tender", "csrf_token": csrf},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 201, response.text
    file_id = response.json()["id"]

    other = client.__class__(client.app)
    other.__enter__()
    try:
        other_csrf = login(other, "bidder2", "bidder123")
        response = other.post(
            f"/api/files/{file_id}/reprocess", headers={"X-CSRF-Token": other_csrf}
        )
        assert response.status_code == 403
        response = other.post(
            f"/files/{file_id}/reprocess", data={"csrf_token": other_csrf}
        )
        assert response.status_code == 403
    finally:
        other.__exit__(None, None, None)
