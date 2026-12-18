"""账号 JSON 接口：登录、退出、当前用户（PRD 7.1）。"""
from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from .. import auth, config, db

router = APIRouter()


@router.post("/api/auth/login")
async def api_login(request: Request):
    conn = request.state.db
    payload = await request.json()
    username = str(payload.get("username") or "").strip().lower()
    password = str(payload.get("password") or "")
    row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    ok = False
    if row and row["is_active"] and len(password) <= 200:
        ok = auth.verify_password(password, row["salt"], row["password_hash"])
    if not ok:
        auth.audit(conn, row["id"] if row else None, "login_failed", "user",
                   row["id"] if row else None, username[:32])
        conn.commit()
        return JSONResponse(status_code=401, content={"error": {"code": "unauthenticated"}})
    session = auth.create_session(conn, row["id"])
    conn.execute(
        "UPDATE users SET last_login_at = ?, updated_at = ? WHERE id = ?",
        (db.now_iso(), db.now_iso(), row["id"]),
    )
    auth.audit(conn, row["id"], "login", "user", row["id"], None)
    conn.commit()
    response = JSONResponse(
        content={
            "ok": True,
            "user": {
                "id": row["id"],
                "username": row["username"],
                "display_name": row["display_name"],
                "role": row["role"],
            },
            "csrf_token": session["csrf_token"],
        }
    )
    response.set_cookie(
        config.SESSION_COOKIE,
        session["token"],
        httponly=True,
        samesite="strict",
        max_age=config.SESSION_ABS_HOURS * 3600,
        path="/",
    )
    return response


@router.post("/api/auth/logout")
def api_logout(request: Request):
    conn = request.state.db
    auth.csrf_from_header(request)
    token = request.cookies.get(config.SESSION_COOKIE)
    if token:
        auth.destroy_session(conn, token)
    response = JSONResponse(content={"ok": True})
    response.delete_cookie(config.SESSION_COOKIE, path="/")
    return response


@router.get("/api/auth/me")
def api_me(request: Request):
    user = auth.current_user(request)
    return {"user": user, "csrf_token": request.state.csrf_token}
