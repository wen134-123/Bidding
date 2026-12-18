"""登录页、首页与退出（PRD 6.1–6.2）。"""
from __future__ import annotations

import secrets

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse

from .. import auth, config, db, web
from .files import NON_TERMINAL

router = APIRouter()


@router.get("/login")
def login_page(request: Request):
    if getattr(request.state, "user", None):
        return web.redirect("/", status_code=302)
    csrf = request.cookies.get(config.CSRF_COOKIE) or secrets.token_hex(32)
    response = web.render(request, "login.html", {"pre_csrf": csrf, "error": None})
    response.set_cookie(config.CSRF_COOKIE, csrf, httponly=True, samesite="strict")
    return response


@router.post("/login")
async def login_submit(request: Request):
    conn = request.state.db
    form = await request.form()
    cookie_csrf = request.cookies.get(config.CSRF_COOKIE)
    supplied = str(form.get("csrf_token") or "")
    if not cookie_csrf or not secrets.compare_digest(cookie_csrf, supplied):
        csrf = secrets.token_hex(32)
        response = web.render(
            request, "login.html", {"pre_csrf": csrf, "error": "页面已过期，请重新输入"}, status_code=403
        )
        response.set_cookie(config.CSRF_COOKIE, csrf, httponly=True, samesite="strict")
        return response

    username = str(form.get("username") or "").strip().lower()
    password = str(form.get("password") or "")
    row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    ok = False
    if row and row["is_active"] and len(password) <= 200:
        ok = auth.verify_password(password, row["salt"], row["password_hash"])
    if not ok:
        auth.audit(conn, row["id"] if row else None, "login_failed", "user", row["id"] if row else None,
                   username[:32])
        conn.commit()
        csrf = secrets.token_hex(32)
        response = web.render(
            request, "login.html", {"pre_csrf": csrf, "error": "用户名或密码错误", "username": username},
            status_code=200,
        )
        response.set_cookie(config.CSRF_COOKIE, csrf, httponly=True, samesite="strict")
        return response

    session = auth.create_session(conn, row["id"])
    conn.execute(
        "UPDATE users SET last_login_at = ?, updated_at = ? WHERE id = ?",
        (db.now_iso(), db.now_iso(), row["id"]),
    )
    auth.audit(conn, row["id"], "login", "user", row["id"], None)
    conn.commit()
    response = RedirectResponse("/", status_code=303)
    response.set_cookie(
        config.SESSION_COOKIE,
        session["token"],
        httponly=True,
        samesite="strict",
        max_age=config.SESSION_ABS_HOURS * 3600,
        path="/",
    )
    response.delete_cookie(config.CSRF_COOKIE)
    return response


@router.post("/logout")
async def logout(request: Request):
    conn = request.state.db
    form = await request.form()
    token = request.cookies.get(config.SESSION_COOKIE)
    if token:
        try:
            auth.check_csrf(request, form.get("csrf_token"))
        except Exception:  # noqa: BLE001 - CSRF 失败时不删除会话，仅回首页
            return web.redirect("/")
        auth.destroy_session(conn, token)
    response = RedirectResponse("/login", status_code=303)
    response.delete_cookie(config.SESSION_COOKIE, path="/")
    return response


@router.get("/")
def index(request: Request):
    user = auth.current_user(request)
    conn = request.state.db
    year = web.today_year()
    total_year = conn.execute("SELECT COUNT(*) AS n FROM bids WHERE year = ?", (year,)).fetchone()["n"]
    win_year = conn.execute(
        "SELECT COUNT(*) AS n FROM bids WHERE year = ? AND result = 'win'", (year,)
    ).fetchone()["n"]
    win_rate = (win_year / total_year) if total_year else None
    files_total = conn.execute("SELECT COUNT(*) AS n FROM files").fetchone()["n"]
    placeholders = ",".join("?" for _ in NON_TERMINAL)
    processing = conn.execute(
        f"SELECT COUNT(*) AS n FROM files WHERE status IN ({placeholders})", tuple(NON_TERMINAL)
    ).fetchone()["n"]
    indexed_chunks = conn.execute(
        "SELECT COUNT(*) AS n FROM file_chunks WHERE category = 'content' AND dup_of IS NULL"
    ).fetchone()["n"]
    recent_bids = [
        dict(row)
        for row in conn.execute(
            "SELECT id, project_name, year, result, our_price, updated_at FROM bids"
            " ORDER BY updated_at DESC, id DESC LIMIT 5"
        ).fetchall()
    ]
    recent_jobs = [
        dict(row)
        for row in conn.execute(
            "SELECT f.id, f.original_name, f.status, f.pages_done, f.pages_total, f.chunks_indexed,"
            " f.chunks_total, f.updated_at FROM files f ORDER BY f.updated_at DESC LIMIT 5"
        ).fetchall()
    ]
    return web.render(
        request,
        "index.html",
        {
            "stats": {
                "year": year,
                "total_year": total_year,
                "win_year": win_year,
                "win_rate": win_rate,
                "files_total": files_total,
                "processing": processing,
                "indexed_chunks": indexed_chunks,
            },
            "recent_bids": recent_bids,
            "recent_jobs": recent_jobs,
            "can_edit": auth.can_edit(user),
        },
        active="index",
    )
