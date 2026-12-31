"""台账与文件的正式关联。"""
from __future__ import annotations

from fastapi import APIRouter, Request

from .. import auth, db
from .kb import fail

router = APIRouter()


def _validate(conn, bid_id: int, file_id: int, link_type: str):
    if not conn.execute("SELECT 1 FROM bids WHERE id=?", (bid_id,)).fetchone():
        fail(404, "not_found", "台账不存在")
    if not conn.execute("SELECT 1 FROM files WHERE id=?", (file_id,)).fetchone():
        fail(404, "not_found", "文件不存在")
    if link_type not in ("tender", "bid", "clarification", "contract", "other"):
        fail(422, "validation_failed", "关联类型不合法")


def list_links(conn, bid_id: int):
    rows = conn.execute(
        "SELECT l.*, f.original_name, f.status, f.doc_type FROM bid_file_links l"
        " JOIN files f ON f.id=l.file_id WHERE l.bid_id=? ORDER BY l.is_primary DESC, l.id",
        (bid_id,),
    ).fetchall()
    return [dict(row) for row in rows]


@router.get("/api/bids/{bid_id}/files")
def api_list_links(request: Request, bid_id: int):
    auth.current_user(request)
    return {"items": list_links(request.state.db, bid_id)}


@router.post("/api/bids/{bid_id}/files")
async def api_create_link(request: Request, bid_id: int):
    user = auth.require_role("admin", "bidder")(request)
    auth.csrf_from_header(request)
    payload = await request.json()
    conn = request.state.db
    file_id = int(payload.get("file_id") or 0)
    link_type = str(payload.get("link_type") or "other")
    is_primary = 1 if payload.get("is_primary") else 0
    _validate(conn, bid_id, file_id, link_type)
    if is_primary and link_type != "tender":
        fail(422, "validation_failed", "只有招标文件可设为主文件")
    if is_primary and conn.execute(
        "SELECT 1 FROM bid_file_links WHERE bid_id=? AND link_type='tender' AND is_primary=1",
        (bid_id,),
    ).fetchone():
        fail(409, "primary_exists", "该台账已有主招标文件")
    try:
        cursor = conn.execute(
            "INSERT INTO bid_file_links(bid_id,file_id,link_type,is_primary,created_by,"
            "created_at,updated_at) VALUES (?,?,?,?,?,?,?)",
            (bid_id, file_id, link_type, is_primary, user["id"], db.now_iso(), db.now_iso()),
        )
    except Exception:
        conn.rollback()
        fail(409, "duplicate", "该文件已关联到此台账")
    auth.audit(conn, user["id"], "bid_file_link", "bid", bid_id,
               f"file_id={file_id},type={link_type}")
    conn.commit()
    return {"id": cursor.lastrowid}, 201


@router.delete("/api/bids/{bid_id}/files/{link_id}")
def api_delete_link(request: Request, bid_id: int, link_id: int):
    user = auth.require_role("admin", "bidder")(request)
    auth.csrf_from_header(request)
    conn = request.state.db
    result = conn.execute(
        "DELETE FROM bid_file_links WHERE id=? AND bid_id=?", (link_id, bid_id)
    )
    if not result.rowcount:
        fail(404, "not_found", "文件关联不存在")
    auth.audit(conn, user["id"], "bid_file_unlink", "bid", bid_id, f"link_id={link_id}")
    conn.commit()
    return {"ok": True}


@router.post("/bids/{bid_id}/files")
async def page_create_link(request: Request, bid_id: int):
    user = auth.require_role("admin", "bidder")(request)
    form = await request.form()
    auth.check_csrf(request, form.get("csrf_token"))
    conn = request.state.db
    file_id = int(form.get("file_id") or 0)
    link_type = str(form.get("link_type") or "other")
    is_primary = 1 if form.get("is_primary") == "1" else 0
    _validate(conn, bid_id, file_id, link_type)
    if is_primary and conn.execute(
        "SELECT 1 FROM bid_file_links WHERE bid_id=? AND link_type='tender' AND is_primary=1",
        (bid_id,),
    ).fetchone():
        return __import__("app.web", fromlist=["redirect"]).redirect(
            f"/bids/{bid_id}?err=已有主招标文件，请先取消原主文件"
        )
    conn.execute(
        "INSERT OR IGNORE INTO bid_file_links(bid_id,file_id,link_type,is_primary,created_by,"
        "created_at,updated_at) VALUES (?,?,?,?,?,?,?)",
        (bid_id, file_id, link_type, is_primary, user["id"], db.now_iso(), db.now_iso()),
    )
    conn.commit()
    return __import__("app.web", fromlist=["redirect"]).redirect(f"/bids/{bid_id}?msg=文件已关联")


@router.post("/bids/{bid_id}/files/{link_id}/delete")
async def page_delete_link(request: Request, bid_id: int, link_id: int):
    auth.require_role("admin", "bidder")(request)
    form = await request.form()
    auth.check_csrf(request, form.get("csrf_token"))
    conn = request.state.db
    conn.execute("DELETE FROM bid_file_links WHERE id=? AND bid_id=?", (link_id, bid_id))
    conn.commit()
    return __import__("app.web", fromlist=["redirect"]).redirect(f"/bids/{bid_id}?msg=关联已解除")
