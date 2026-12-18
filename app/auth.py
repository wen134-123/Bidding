"""密码哈希、会话、CSRF 与角色依赖。"""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import os
import secrets
import sqlite3
from typing import Iterable

from fastapi import HTTPException, Request

from . import config, db

PBKDF2_ITERATIONS = 600000
SESSION_ABS = dt.timedelta(hours=config.SESSION_ABS_HOURS)
SESSION_IDLE = dt.timedelta(hours=config.SESSION_IDLE_HOURS)


# ---------- 密码 ----------
def hash_password(password: str, salt: bytes | None = None) -> tuple[bytes, bytes]:
    salt = salt or os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS, dklen=32)
    return digest, salt


def verify_password(password: str, salt: bytes, expected: bytes) -> bool:
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS, dklen=32)
    return hmac.compare_digest(digest, expected)


def password_policy_error(password: str) -> str | None:
    if len(password) < 8:
        return "密码至少 8 位"
    if not any(c.isalpha() for c in password):
        return "密码须包含字母"
    if not any(c.isdigit() for c in password):
        return "密码须包含数字"
    return None


def username_error(username: str) -> str | None:
    if not username:
        return "用户名不能为空"
    if len(username) > 32:
        return "用户名最长 32 字符"
    if not all(c.islower() or c.isdigit() for c in username):
        return "用户名只能使用小写字母与数字"
    return None


# ---------- 会话 ----------
def _now() -> dt.datetime:
    return dt.datetime.now().replace(microsecond=0)


def create_session(conn: sqlite3.Connection, user_id: int) -> dict[str, str]:
    token = secrets.token_hex(32)
    csrf = secrets.token_hex(32)
    now = _now()
    conn.execute(
        "INSERT INTO sessions(token, user_id, csrf_token, created_at, expires_at, last_seen_at, updated_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            token,
            user_id,
            csrf,
            now.isoformat(sep="T"),
            (now + SESSION_ABS).isoformat(sep="T"),
            now.isoformat(sep="T"),
            now.isoformat(sep="T"),
        ),
    )
    conn.commit()
    return {"token": token, "csrf_token": csrf}


def load_session(conn: sqlite3.Connection, token: str) -> dict | None:
    """校验会话：绝对时长、空闲时长、账号是否停用。"""
    row = conn.execute(
        "SELECT s.token, s.csrf_token, s.expires_at, s.last_seen_at,"
        "       u.id, u.username, u.display_name, u.role, u.is_active"
        "  FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token = ?",
        (token,),
    ).fetchone()
    if not row:
        return None
    if not row["is_active"]:
        destroy_session(conn, token)
        return None
    now = _now()
    try:
        expires_at = dt.datetime.fromisoformat(row["expires_at"])
        last_seen = dt.datetime.fromisoformat(row["last_seen_at"])
    except ValueError:
        destroy_session(conn, token)
        return None
    if now >= expires_at or now - last_seen > SESSION_IDLE:
        destroy_session(conn, token)
        return None
    # 每 60 秒更新一次 last_seen_at，避免每个请求都写库
    if (now - last_seen).total_seconds() > 60:
        conn.execute(
            "UPDATE sessions SET last_seen_at = ?, updated_at = ? WHERE token = ?",
            (now.isoformat(sep="T"), now.isoformat(sep="T"), token),
        )
        conn.commit()
    user = {
        "id": row["id"],
        "username": row["username"],
        "display_name": row["display_name"],
        "role": row["role"],
        "role_label": config.ROLE_LABELS.get(row["role"], row["role"]),
    }
    return {"user": user, "csrf_token": row["csrf_token"], "session_token": token}


def destroy_session(conn: sqlite3.Connection, token: str) -> None:
    conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
    conn.commit()


def destroy_user_sessions(conn: sqlite3.Connection, user_id: int) -> None:
    conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
    conn.commit()


# ---------- 审计 ----------
def audit(
    conn: sqlite3.Connection,
    user_id: int | None,
    action: str,
    object_type: str | None = None,
    object_id: int | None = None,
    detail: str | None = None,
) -> None:
    conn.execute(
        "INSERT INTO audit_log(user_id, action, object_type, object_id, detail, created_at, updated_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (user_id, action, object_type, object_id, detail, db.now_iso(), db.now_iso()),
    )


# ---------- 依赖 ----------
def current_user(request: Request) -> dict:
    user = getattr(request.state, "user", None)
    if not user:
        raise HTTPException(status_code=401, detail="unauthenticated")
    return user


def require_role(*roles: str):
    def dependency(request: Request) -> dict:
        user = current_user(request)
        if roles and user["role"] not in roles:
            raise HTTPException(status_code=403, detail="forbidden")
        return user

    return dependency


def check_csrf(request: Request, token: str | None) -> None:
    expected = getattr(request.state, "csrf_token", None)
    if not expected or not token or not hmac.compare_digest(str(token), str(expected)):
        raise HTTPException(status_code=403, detail="csrf_invalid")


def csrf_from_header(request: Request) -> None:
    """JSON 接口：从 X-CSRF-Token 头校验。"""
    check_csrf(request, request.headers.get("x-csrf-token"))


def can_edit(user: dict) -> bool:
    return user["role"] in ("admin", "bidder")


def can_export(user: dict) -> bool:
    return user["role"] in ("admin", "bidder")


def has_role(user: dict, roles: Iterable[str]) -> bool:
    return user["role"] in roles
