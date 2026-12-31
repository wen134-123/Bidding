"""等待处理文件的强制清空与永久删除。"""
from __future__ import annotations

from urllib.parse import unquote

from app import config, db


def _insert_pending_file(name: str = "卡住的投标文件.docx") -> tuple[int, str]:
    stored_name = "purge-test-file.docx"
    config.files_dir().mkdir(parents=True, exist_ok=True)
    path = config.files_dir() / stored_name
    path.write_bytes(b"fake-docx")

    conn = db.connect()
    try:
        ts = db.now_iso()
        cursor = conn.execute(
            "INSERT INTO files(original_name, stored_name, ext, doc_type, size_bytes, sha256,"
            " status, uploaded_by, created_at, updated_at)"
            " VALUES (?, ?, 'docx', 'bid', 9, 'sha', 'queued', 1, ?, ?)",
            (name, stored_name, ts, ts),
        )
        file_id = int(cursor.lastrowid)
        db.enqueue_job(conn, file_id)
        conn.execute(
            "INSERT INTO persons(name, scan_file_id) VALUES (?, ?)",
            ("张三", file_id),
        )
        conn.execute(
            "INSERT INTO performances(project_name, contract_file_id, acceptance_file_id)"
            " VALUES (?, ?, ?)",
            ("示例业绩", file_id, file_id),
        )
        conn.commit()
    finally:
        conn.close()
    return file_id, stored_name


def test_admin_can_purge_pending_files(admin):
    client, csrf = admin
    file_id, stored_name = _insert_pending_file()

    page = client.get("/files")
    assert page.status_code == 200
    assert "强制清空未完成文件" in page.text
    assert "永久删除" in page.text

    response = client.post(
        "/files/purge-pending",
        data={"csrf_token": csrf},
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert "已强制永久删除 1 个未完成文件" in unquote(response.headers["location"])

    conn = db.connect()
    try:
        assert conn.execute("SELECT COUNT(*) FROM files WHERE id = ?", (file_id,)).fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM jobs WHERE file_id = ?", (file_id,)).fetchone()[0] == 0
        person = conn.execute(
            "SELECT scan_file_id FROM persons WHERE name = '张三'"
        ).fetchone()
        assert person["scan_file_id"] is None
        performance = conn.execute(
            "SELECT contract_file_id, acceptance_file_id FROM performances WHERE project_name = '示例业绩'"
        ).fetchone()
        assert performance["contract_file_id"] is None
        assert performance["acceptance_file_id"] is None
    finally:
        conn.close()

    assert not (config.files_dir() / stored_name).exists()


def test_purge_route_requires_admin(client):
    # 未登录请求应被重定向到登录页，而不是执行删除。
    response = client.post("/files/purge-pending", data={}, follow_redirects=False)
    assert response.status_code in (302, 303)
    assert "/login" in response.headers["location"]
