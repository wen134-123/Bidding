"""文件：上传、列表、进度、详情、原文下载、重新处理与删除（PRD 6.7–6.8、7.1）。"""
from __future__ import annotations

import hashlib
import re
import secrets
from pathlib import Path
from urllib.parse import urlencode

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse

from .. import auth, config, db, file_guard, matrix_export, web
from ..processing import worker

router = APIRouter()


@router.get("/api/file-archives/{filename}")
def download_requirements_archive(request: Request, filename: str):
    auth.current_user(request)
    if not re.fullmatch(r"requirements-\d+-[a-f0-9]{16}\.xlsx", filename):
        raise HTTPException(status_code=404, detail="not_found")
    path = config.data_dir() / "archives" / filename
    if not path.exists():
        raise HTTPException(status_code=404, detail="not_found")
    return FileResponse(path, filename=filename,
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

NON_TERMINAL = {"uploaded", "queued", "parsing", "chunking", "embedding"}


def _file_dict(conn, row) -> dict:
    item = dict(row)
    uploader = None
    if row["uploaded_by"]:
        uploader = conn.execute(
            "SELECT display_name FROM users WHERE id = ?", (row["uploaded_by"],)
        ).fetchone()
    item["uploaded_by_name"] = uploader["display_name"] if uploader else ""
    return item


def _get_file(conn, file_id: int):
    row = conn.execute("SELECT * FROM files WHERE id = ?", (file_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="not_found")
    return row


def _can_delete(user: dict, row) -> bool:
    return user["role"] == "admin" or (user["role"] == "bidder" and row["uploaded_by"] == user["id"])


def _can_reprocess(user: dict, row) -> bool:
    return _can_delete(user, row)


def _delete_file(conn, row) -> None:
    file_id = row["id"]
    archive = matrix_export.archive_requirements(conn, file_id)
    file_guard.snapshot_components(conn, file_id, deleted=True)
    # 处理任务与业务预留表引用先清理，避免外键阻止删除；
    # persons/performances 是业务记录，仅解除文件指针，不删除业务数据。
    conn.execute("DELETE FROM jobs WHERE file_id = ?", (file_id,))
    conn.execute(
        "UPDATE persons SET scan_file_id = NULL, scan_page_no = NULL WHERE scan_file_id = ?",
        (file_id,),
    )
    conn.execute(
        "UPDATE performances SET contract_file_id = NULL, contract_pages = NULL "
        "WHERE contract_file_id = ?",
        (file_id,),
    )
    conn.execute(
        "UPDATE performances SET acceptance_file_id = NULL, acceptance_pages = NULL "
        "WHERE acceptance_file_id = ?",
        (file_id,),
    )
    worker.purge_file_chunks(conn, file_id)
    conn.execute("DELETE FROM files WHERE id = ?", (file_id,))
    conn.commit()
    path = config.files_dir() / row["stored_name"]
    try:
        path.unlink()
    except OSError:
        pass
    return archive


def _reprocess(conn, row) -> int:
    file_guard.snapshot_components(conn, row["id"], deleted=False)
    worker.purge_file_chunks(conn, row["id"])
    ts = db.now_iso()
    conn.execute(
        "UPDATE files SET status='queued', error_msg=NULL, pages_done=0, chunks_total=0,"
        " chunks_indexed=0, chunks_evidence=0, chunks_duplicate=0, processed_at=NULL, updated_at=?"
        " WHERE id=?",
        (ts, row["id"]),
    )
    job_id = db.enqueue_job(conn, row["id"])
    conn.commit()
    return job_id


# ---------- 页面 ----------
@router.get("/files")
def files_page(request: Request):
    user = auth.current_user(request)
    conn = request.state.db
    where: list[str] = []
    params: list = []
    status = request.query_params.get("status") or ""
    doc_type = request.query_params.get("doc_type") or ""
    q = (request.query_params.get("q") or "").strip()
    processing = request.query_params.get("processing") == "1" or status == "processing"
    if status in config.STATUS_LABELS:
        where.append("status = ?")
        params.append(status)
    if doc_type in config.DOC_TYPES:
        where.append("doc_type = ?")
        params.append(doc_type)
    if q:
        where.append("original_name LIKE ?")
        params.append(f"%{q}%")
    if processing:
        placeholders = ",".join("?" for _ in NON_TERMINAL)
        where.append(f"status IN ({placeholders})")
        params.extend(sorted(NON_TERMINAL))
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    total = conn.execute(f"SELECT COUNT(*) FROM files{clause}", params).fetchone()[0]
    page, page_size = web.parse_pagination(request)
    pager = web.paginate(total, page, page_size)
    rows = conn.execute(
        f"SELECT * FROM files{clause} ORDER BY id DESC LIMIT ? OFFSET ?",
        params + [page_size, (pager["page"] - 1) * page_size],
    ).fetchall()
    items = []
    for row in rows:
        item = _file_dict(conn, row)
        item["can_reprocess"] = _can_reprocess(user, row)
        item["can_delete"] = _can_delete(user, row)
        items.append(item)
    filter_params = {
        key: value
        for key, value in {
            "status": status,
            "doc_type": doc_type,
            "q": q,
            "processing": "1" if processing and not status else "",
        }.items()
        if value
    }
    querystring = urlencode(filter_params)
    pending_placeholders = ",".join("?" for _ in NON_TERMINAL)
    pending_count = conn.execute(
        f"SELECT COUNT(*) FROM files WHERE status IN ({pending_placeholders})",
        tuple(sorted(NON_TERMINAL)),
    ).fetchone()[0]
    return web.render(
        request,
        "files/list.html",
        {
            "items": items,
            "pager": pager,
            "filter_params": filter_params,
            "querystring": querystring,
            "filters": {"status": status, "doc_type": doc_type, "q": q, "processing": processing},
            "doc_types": config.DOC_TYPES,
            "max_upload_mb": db.get_int_setting(conn, "max_upload_mb", 600),
            "can_edit": auth.can_edit(user),
            "can_purge": user["role"] == "admin",
            "pending_count": pending_count,
            "has_pending": any(item["status"] in NON_TERMINAL for item in items),
        },
        active="files",
    )


@router.get("/files/{file_id}")
def file_detail_page(request: Request, file_id: int):
    user = auth.current_user(request)
    conn = request.state.db
    row = _get_file(conn, file_id)
    chunks = conn.execute(
        "SELECT id, seq, category, heading_path, page_no, para_start, para_end, text, dup_of, char_count"
        "  FROM file_chunks WHERE file_id = ? ORDER BY seq LIMIT 2000",
        (file_id,),
    ).fetchall()
    dup_map: dict[int, int] = {}
    for chunk in chunks:
        if chunk["dup_of"]:
            dup_map[chunk["dup_of"]] = dup_map.get(chunk["dup_of"], 0) + 1
    image_rows = conn.execute(
        "SELECT seq, page_no, stored_name, ext, size_bytes, width, height, ocr_status, ocr_text, char_count"
        "  FROM file_images WHERE file_id = ? ORDER BY seq",
        (file_id,),
    ).fetchall()
    return web.render(
        request,
        "files/detail.html",
        {
            "file": _file_dict(conn, row),
            "chunks": [dict(chunk) for chunk in chunks],
            "dup_map": dup_map,
            "images": [dict(image) for image in image_rows],
            "images_done": sum(1 for image in image_rows if image["ocr_status"] == "done"),
            "can_edit": auth.can_edit(user),
            "can_delete": _can_delete(user, row),
            "can_reprocess": _can_reprocess(user, row),
            "non_terminal": row["status"] in NON_TERMINAL,
        },
        active="files",
    )


@router.post("/files/{file_id}/reprocess")
async def file_reprocess_page(request: Request, file_id: int):
    user = auth.require_role("admin", "bidder")(request)
    conn = request.state.db
    form = await request.form()
    auth.check_csrf(request, form.get("csrf_token"))
    row = _get_file(conn, file_id)
    if not _can_reprocess(user, row):
        raise HTTPException(status_code=403, detail="forbidden")
    impact = file_guard.reference_impact(conn, file_id)
    if impact["has_references"] and form.get("confirm") != "1":
        raise HTTPException(status_code=409, detail={"code": "referenced", "impact": impact})
    _reprocess(conn, row)
    auth.audit(conn, user["id"], "file_reprocess", "file", file_id, None)
    conn.commit()
    return web.redirect(f"/files/{file_id}?msg=已重新排队")


@router.post("/files/{file_id}/delete")
async def file_delete_page(request: Request, file_id: int):
    user = auth.require_role("admin", "bidder")(request)
    conn = request.state.db
    form = await request.form()
    auth.check_csrf(request, form.get("csrf_token"))
    row = _get_file(conn, file_id)
    if not _can_delete(user, row):
        raise HTTPException(status_code=403, detail="forbidden")
    impact = file_guard.reference_impact(conn, file_id)
    if impact["has_references"] and form.get("confirm") != "1":
        raise HTTPException(status_code=409, detail={"code": "referenced", "impact": impact})
    archive = _delete_file(conn, row)
    auth.audit(conn, user["id"], "file_delete", "file", file_id,
               f'{{"name": "{row["original_name"]}"}}')
    conn.commit()
    message = "已永久删除，要求矩阵已归档" if archive else "已永久删除"
    return web.redirect("/files?msg=" + message)


@router.post("/files/purge-pending")
async def file_purge_pending_page(request: Request):
    user = auth.require_role("admin")(request)
    conn = request.state.db
    form = await request.form()
    auth.check_csrf(request, form.get("csrf_token"))
    placeholders = ",".join("?" for _ in NON_TERMINAL)
    rows = conn.execute(
        f"SELECT * FROM files WHERE status IN ({placeholders}) ORDER BY id",
        tuple(sorted(NON_TERMINAL)),
    ).fetchall()
    for row in rows:
        _delete_file(conn, row)
    if rows:
        auth.audit(
            conn, user["id"], "file_purge_pending", "file", None,
            f'{{"count": {len(rows)}}}',
        )
        conn.commit()
    return web.redirect(f"/files?msg=已强制永久删除 {len(rows)} 个未完成文件")


@router.get("/files/{file_id}/raw")
def file_raw(request: Request, file_id: int):
    auth.current_user(request)
    conn = request.state.db
    row = _get_file(conn, file_id)
    path = config.files_dir() / row["stored_name"]
    if not path.exists():
        raise HTTPException(status_code=404, detail="not_found")
    return FileResponse(
        path,
        filename=row["original_name"],
        media_type="application/octet-stream",
        content_disposition_type="attachment",
    )


@router.get("/files/{file_id}/pdf")
def file_pdf(request: Request, file_id: int):
    auth.current_user(request)
    conn = request.state.db
    row = _get_file(conn, file_id)
    if (row["ext"] or "").lower() != "pdf":
        raise HTTPException(status_code=404, detail="not_found")
    path = config.files_dir() / row["stored_name"]
    if not path.exists():
        raise HTTPException(status_code=404, detail="not_found")
    return FileResponse(path, media_type="application/pdf", content_disposition_type="inline")


IMAGE_MEDIA = {
    "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "gif": "image/gif",
    "bmp": "image/bmp", "tif": "image/tiff", "tiff": "image/tiff", "webp": "image/webp",
}


@router.get("/files/{file_id}/images/{seq}")
def file_image(request: Request, file_id: int, seq: int, thumb: int = 0):
    auth.current_user(request)
    conn = request.state.db
    _get_file(conn, file_id)
    row = conn.execute(
        "SELECT stored_name, ext FROM file_images WHERE file_id = ? AND seq = ?", (file_id, seq)
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="not_found")
    base_dir = config.images_dir() / str(file_id)
    if thumb:
        thumb_path = base_dir / f"{seq:03d}_thumb.jpg"
        if thumb_path.exists():
            return FileResponse(thumb_path, media_type="image/jpeg", content_disposition_type="inline")
    path = base_dir / row["stored_name"]
    if not path.exists():
        raise HTTPException(status_code=404, detail="not_found")
    media_type = IMAGE_MEDIA.get((row["ext"] or "").lower(), "application/octet-stream")
    return FileResponse(path, media_type=media_type, content_disposition_type="inline")


# ---------- JSON 接口 ----------
@router.post("/api/files")
async def api_upload(
    request: Request,
    file: UploadFile = File(...),
    doc_type: str = Form(...),
    csrf_token: str = Form(""),
):
    user = auth.require_role("admin", "bidder")(request)
    auth.check_csrf(request, csrf_token or request.headers.get("x-csrf-token"))
    conn = request.state.db

    ext = Path(file.filename or "").suffix.lower().lstrip(".")
    if not ext or ext not in config.ALLOWED_EXT:
        raise HTTPException(status_code=415, detail="unsupported_type")
    if doc_type not in config.DOC_TYPES:
        raise HTTPException(
            status_code=422,
            detail={"code": "validation_failed", "fields": {"doc_type": "文件类型不合法"}},
        )

    max_mb = db.get_int_setting(conn, "max_upload_mb", 600)
    limit = max_mb * 1024 * 1024
    stored_name = f"{secrets.token_hex(16)}.{ext}"
    target = config.files_dir() / stored_name
    config.files_dir().mkdir(parents=True, exist_ok=True)

    digest = hashlib.sha256()
    size = 0
    try:
        with target.open("wb") as handle:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > limit:
                    raise HTTPException(status_code=413, detail="file_too_large")
                digest.update(chunk)
                handle.write(chunk)
    except HTTPException:
        try:
            target.unlink()
        except OSError:
            pass
        raise
    if size == 0:
        try:
            target.unlink()
        except OSError:
            pass
        raise HTTPException(
            status_code=422,
            detail={"code": "validation_failed", "fields": {"file": "文件为空"}},
        )

    ts = db.now_iso()
    cursor = conn.execute(
        "INSERT INTO files(original_name, stored_name, ext, doc_type, size_bytes, sha256, status,"
        " pages_done, chunks_total, chunks_indexed, chunks_evidence, chunks_duplicate,"
        " uploaded_by, created_at, updated_at)"
        " VALUES (?, ?, ?, ?, ?, ?, 'queued', 0, 0, 0, 0, 0, ?, ?, ?)",
        (file.filename or stored_name, stored_name, ext, doc_type, size, digest.hexdigest(),
         user["id"], ts, ts),
    )
    file_id = int(cursor.lastrowid)
    db.enqueue_job(conn, file_id)
    auth.audit(conn, user["id"], "file_upload", "file", file_id,
               f'{{"name": "{file.filename}", "size": {size}}}')
    conn.commit()
    return JSONResponse(status_code=201, content={"id": file_id, "status": "uploaded"})


@router.get("/api/files")
def api_files(request: Request):
    auth.current_user(request)
    conn = request.state.db
    where: list[str] = []
    params: list = []
    ids = request.query_params.get("ids")
    if ids:
        id_list = [int(item) for item in ids.split(",") if item.strip().isdigit()]
        if not id_list:
            return {"items": []}
        where.append(f"id IN ({','.join('?' for _ in id_list)})")
        params.extend(id_list)
    status = request.query_params.get("status")
    if status:
        where.append("status = ?")
        params.append(status)
    doc_type = request.query_params.get("doc_type")
    if doc_type:
        where.append("doc_type = ?")
        params.append(doc_type)
    q = (request.query_params.get("q") or "").strip()
    if q:
        where.append("original_name LIKE ?")
        params.append(f"%{q}%")
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    rows = conn.execute(f"SELECT * FROM files{clause} ORDER BY id DESC LIMIT 500", params).fetchall()
    return {"items": [_file_dict(conn, row) for row in rows]}


@router.get("/api/files/{file_id}")
def api_file(request: Request, file_id: int):
    auth.current_user(request)
    conn = request.state.db
    return _file_dict(conn, _get_file(conn, file_id))


@router.get("/api/files/{file_id}/status")
def api_file_status(request: Request, file_id: int):
    auth.current_user(request)
    conn = request.state.db
    row = _get_file(conn, file_id)
    return {
        "id": row["id"],
        "status": row["status"],
        "pages_done": row["pages_done"],
        "pages_total": row["pages_total"],
        "chunks_indexed": row["chunks_indexed"],
        "chunks_total": row["chunks_total"],
        "error_msg": row["error_msg"],
    }


@router.post("/api/files/{file_id}/reprocess")
def api_file_reprocess(request: Request, file_id: int):
    user = auth.require_role("admin", "bidder")(request)
    auth.csrf_from_header(request)
    conn = request.state.db
    row = _get_file(conn, file_id)
    if not _can_reprocess(user, row):
        raise HTTPException(status_code=403, detail="forbidden")
    impact = file_guard.reference_impact(conn, file_id)
    if impact["has_references"] and request.query_params.get("confirm") != "1":
        raise HTTPException(status_code=409, detail={"code": "referenced", "impact": impact})
    job_id = _reprocess(conn, row)
    auth.audit(conn, user["id"], "file_reprocess", "file", file_id, None)
    conn.commit()
    return {"ok": True, "job_id": job_id}


@router.delete("/api/files/{file_id}")
def api_file_delete(request: Request, file_id: int):
    user = auth.require_role("admin", "bidder")(request)
    auth.csrf_from_header(request)
    conn = request.state.db
    row = _get_file(conn, file_id)
    if not _can_delete(user, row):
        raise HTTPException(status_code=403, detail="forbidden")
    impact = file_guard.reference_impact(conn, file_id)
    if impact["has_references"] and request.query_params.get("confirm") != "1":
        raise HTTPException(status_code=409, detail={"code": "referenced", "impact": impact})
    archive = _delete_file(conn, row)
    auth.audit(conn, user["id"], "file_delete", "file", file_id, None)
    conn.commit()
    return {"ok": True, "archive": archive,
            "archive_url": f"/api/file-archives/{archive}" if archive else None}
