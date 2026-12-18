"""管理员：用户管理与审计日志（PRD 6.10、11）。"""
from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from .. import auth, backup, config, db, web

router = APIRouter()
ROLES = ("admin", "bidder", "viewer")


def _user_dict(row) -> dict:
    return {
        "id": row["id"],
        "username": row["username"],
        "display_name": row["display_name"],
        "role": row["role"],
        "is_active": row["is_active"],
        "last_login_at": row["last_login_at"],
    }


def _users(conn) -> list[dict]:
    rows = conn.execute(
        "SELECT id, username, display_name, role, is_active, last_login_at FROM users ORDER BY id"
    ).fetchall()
    return [_user_dict(row) for row in rows]


def _render_users(request: Request, errors: dict | None = None, new_password: str | None = None,
                  new_username: str = "", status_code: int = 200):
    conn = request.state.db
    return web.render(
        request,
        "admin/users.html",
        {
            "users": _users(conn),
            "errors": errors or {},
            "new_password": new_password,
            "new_username": new_username,
            "roles": [(value, config.ROLE_LABELS[value]) for value in ROLES],
        },
        status_code=status_code,
        active="admin",
    )


@router.get("/admin/users")
def admin_users_page(request: Request):
    auth.require_role("admin")(request)
    return _render_users(request)


@router.post("/admin/users")
async def admin_user_create(request: Request):
    user = auth.require_role("admin")(request)
    conn = request.state.db
    form = await request.form()
    auth.check_csrf(request, form.get("csrf_token"))
    errors: dict[str, str] = {}
    username = (form.get("username") or "").strip().lower()
    display_name = (form.get("display_name") or "").strip()
    role = (form.get("role") or "").strip()
    password = (form.get("password") or "").strip()

    message = auth.username_error(username)
    if message:
        errors["username"] = message
    if not display_name:
        errors["display_name"] = "姓名不能为空"
    if role not in ROLES:
        errors["role"] = "角色不合法"
    policy = auth.password_policy_error(password)
    if policy:
        errors["password"] = policy
    if errors:
        return _render_users(request, errors, new_username=username, status_code=200)

    digest, salt = auth.hash_password(password)
    ts = db.now_iso()
    try:
        cursor = conn.execute(
            "INSERT INTO users(username, display_name, password_hash, salt, role, is_active, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, 1, ?, ?)",
            (username, display_name, digest, salt, role, ts, ts),
        )
    except Exception:  # noqa: BLE001 - 用户名唯一约束
        conn.rollback()
        return _render_users(request, {"username": "用户名已存在"}, new_username=username)
    user_id = int(cursor.lastrowid)
    auth.audit(conn, user["id"], "user_create", "user", user_id,
               json.dumps({"username": username, "role": role}, ensure_ascii=False))
    conn.commit()
    return _render_users(request, new_password=password, new_username=username)


@router.post("/admin/users/{user_id}")
async def admin_user_update(request: Request, user_id: int):
    operator = auth.require_role("admin")(request)
    conn = request.state.db
    form = await request.form()
    auth.check_csrf(request, form.get("csrf_token"))
    row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="not_found")

    display_name = (form.get("display_name") or "").strip()
    role = (form.get("role") or "").strip()
    reset = form.get("reset_password") in ("1", "on", "true")
    errors: dict[str, str] = {}
    if not display_name:
        errors["display_name"] = "姓名不能为空"
    if role not in ROLES:
        errors["role"] = "角色不合法"
    if user_id == operator["id"] and role != "admin":
        errors["role"] = "不能取消自己的管理员角色"
    if errors:
        return _render_users(request, errors, status_code=200)

    new_password = None
    if reset:
        new_password = db._random_password()
        digest, salt = auth.hash_password(new_password)
        conn.execute(
            "UPDATE users SET password_hash = ?, salt = ?, updated_at = ? WHERE id = ?",
            (digest, salt, db.now_iso(), user_id),
        )
    conn.execute(
        "UPDATE users SET display_name = ?, role = ?, updated_at = ? WHERE id = ?",
        (display_name, role, db.now_iso(), user_id),
    )
    if reset or role != row["role"]:
        auth.destroy_user_sessions(conn, user_id)
    auth.audit(conn, operator["id"], "user_update", "user", user_id,
               json.dumps({"role": role, "password_reset": reset}, ensure_ascii=False))
    conn.commit()
    return _render_users(request, new_password=new_password, new_username=row["username"])


@router.post("/admin/users/{user_id}/toggle")
async def admin_user_toggle(request: Request, user_id: int):
    operator = auth.require_role("admin")(request)
    conn = request.state.db
    form = await request.form()
    auth.check_csrf(request, form.get("csrf_token"))
    row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="not_found")
    if user_id == operator["id"]:
        return web.redirect("/admin/users?err=不能停用自己的账号")
    target = 0 if row["is_active"] else 1
    conn.execute("UPDATE users SET is_active = ?, updated_at = ? WHERE id = ?", (target, db.now_iso(), user_id))
    if target == 0:
        auth.destroy_user_sessions(conn, user_id)
    auth.audit(conn, operator["id"], "user_toggle", "user", user_id,
               json.dumps({"is_active": target}, ensure_ascii=False))
    conn.commit()
    return web.redirect("/admin/users?msg=" + ("已启用" if target else "已停用"))


@router.get("/admin/audit")
def admin_audit_page(request: Request):
    auth.require_role("admin")(request)
    conn = request.state.db
    user_id = request.query_params.get("user_id") or ""
    action = request.query_params.get("action") or ""
    page = int(request.query_params.get("page") or 1)
    where: list[str] = []
    params: list = []
    if user_id.isdigit():
        where.append("a.user_id = ?")
        params.append(int(user_id))
    if action:
        where.append("a.action = ?")
        params.append(action)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    total = conn.execute(f"SELECT COUNT(*) AS n FROM audit_log a{clause}", params).fetchone()["n"]
    pager = web.paginate(total, page, 50)
    rows = conn.execute(
        f"SELECT a.*, u.display_name, u.username FROM audit_log a LEFT JOIN users u ON u.id = a.user_id"
        f"{clause} ORDER BY a.id DESC LIMIT ? OFFSET ?",
        params + [50, (pager["page"] - 1) * 50],
    ).fetchall()
    actions = [
        row["action"]
        for row in conn.execute("SELECT DISTINCT action FROM audit_log ORDER BY action").fetchall()
    ]
    return web.render(
        request,
        "admin/audit.html",
        {
            "items": [dict(row) for row in rows],
            "pager": pager,
            "users": _users(conn),
            "actions": actions,
            "filter_user_id": user_id,
            "filter_action": action,
        },
        active="admin",
    )


@router.post("/admin/backup")
def admin_backup(request: Request):
    user = auth.require_role("admin")(request)
    conn = request.state.db
    dest = backup.create_backup()
    auth.audit(conn, user["id"], "backup", "system", None, str(dest))
    conn.commit()
    return web.redirect(f"/admin/users?msg=备份完成：{dest.name}")


# ---------- JSON 接口 ----------
@router.get("/api/users")
def api_users(request: Request):
    auth.require_role("admin")(request)
    return {"items": _users(request.state.db)}


@router.post("/api/users")
async def api_user_create(request: Request):
    operator = auth.require_role("admin")(request)
    auth.csrf_from_header(request)
    conn = request.state.db
    payload = await request.json()
    username = str(payload.get("username") or "").strip().lower()
    display_name = str(payload.get("display_name") or "").strip()
    role = str(payload.get("role") or "").strip()
    password = str(payload.get("password") or "")
    errors: dict[str, str] = {}
    message = auth.username_error(username)
    if message:
        errors["username"] = message
    if not display_name:
        errors["display_name"] = "姓名不能为空"
    if role not in ROLES:
        errors["role"] = "角色不合法"
    policy = auth.password_policy_error(password)
    if policy:
        errors["password"] = policy
    if errors:
        return JSONResponse(status_code=422, content={"error": {"code": "validation_failed", "fields": errors}})
    digest, salt = auth.hash_password(password)
    ts = db.now_iso()
    try:
        cursor = conn.execute(
            "INSERT INTO users(username, display_name, password_hash, salt, role, is_active, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, 1, ?, ?)",
            (username, display_name, digest, salt, role, ts, ts),
        )
    except Exception:  # noqa: BLE001
        conn.rollback()
        return JSONResponse(
            status_code=422,
            content={"error": {"code": "validation_failed", "fields": {"username": "用户名已存在"}}},
        )
    user_id = int(cursor.lastrowid)
    auth.audit(conn, operator["id"], "user_create", "user", user_id, None)
    conn.commit()
    return JSONResponse(status_code=201, content={"id": user_id})


@router.put("/api/users/{user_id}")
async def api_user_update(request: Request, user_id: int):
    operator = auth.require_role("admin")(request)
    auth.csrf_from_header(request)
    conn = request.state.db
    row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="not_found")
    payload = await request.json()
    display_name = str(payload.get("display_name") or row["display_name"]).strip()
    role = str(payload.get("role") or row["role"]).strip()
    if role not in ROLES:
        return JSONResponse(
            status_code=422,
            content={"error": {"code": "validation_failed", "fields": {"role": "角色不合法"}}},
        )
    if user_id == operator["id"] and role != "admin":
        return JSONResponse(
            status_code=422,
            content={"error": {"code": "validation_failed", "fields": {"role": "不能取消自己的管理员角色"}}},
        )
    password = payload.get("password")
    if password is not None:
        policy = auth.password_policy_error(str(password))
        if policy:
            return JSONResponse(
                status_code=422,
                content={"error": {"code": "validation_failed", "fields": {"password": policy}}},
            )
        digest, salt = auth.hash_password(str(password))
        conn.execute(
            "UPDATE users SET password_hash = ?, salt = ?, updated_at = ? WHERE id = ?",
            (digest, salt, db.now_iso(), user_id),
        )
        auth.destroy_user_sessions(conn, user_id)
    is_active = payload.get("is_active")
    if is_active is not None:
        target = 1 if is_active else 0
        if user_id == operator["id"] and target == 0:
            return JSONResponse(
                status_code=422,
                content={"error": {"code": "validation_failed", "fields": {"is_active": "不能停用自己"}}},
            )
        conn.execute("UPDATE users SET is_active = ?, updated_at = ? WHERE id = ?",
                     (target, db.now_iso(), user_id))
        if target == 0:
            auth.destroy_user_sessions(conn, user_id)
    conn.execute(
        "UPDATE users SET display_name = ?, role = ?, updated_at = ? WHERE id = ?",
        (display_name, role, db.now_iso(), user_id),
    )
    if role != row["role"]:
        auth.destroy_user_sessions(conn, user_id)
    auth.audit(conn, operator["id"], "user_update", "user", user_id, None)
    conn.commit()
    return {"ok": True}


@router.get("/api/audit")
def api_audit(request: Request):
    auth.require_role("admin")(request)
    conn = request.state.db
    user_id = request.query_params.get("user_id") or ""
    action = request.query_params.get("action") or ""
    page = int(request.query_params.get("page") or 1)
    where: list[str] = []
    params: list = []
    if user_id.isdigit():
        where.append("user_id = ?")
        params.append(int(user_id))
    if action:
        where.append("action = ?")
        params.append(action)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    total = conn.execute(f"SELECT COUNT(*) AS n FROM audit_log{clause}", params).fetchone()["n"]
    pager = web.paginate(total, page, 50)
    rows = conn.execute(
        f"SELECT * FROM audit_log{clause} ORDER BY id DESC LIMIT ? OFFSET ?",
        params + [50, (pager["page"] - 1) * 50],
    ).fetchall()
    return {"total": total, "items": [dict(row) for row in rows]}
