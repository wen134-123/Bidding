"""登录、会话、CSRF 与三角色权限（PRD 6.1、11、12）。"""
from __future__ import annotations

import hashlib

from conftest import login


def test_unauthenticated_redirects_and_api_401(client):
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 302
    assert response.headers["location"] == "/login"

    response = client.get("/bids", follow_redirects=False)
    assert response.status_code == 302

    response = client.get("/api/bids")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthenticated"


def test_login_wrong_password(client):
    client.get("/login")
    csrf = client.cookies.get("kb_csrf")
    response = client.post(
        "/login", data={"username": "admin", "password": "wrong-pass1", "csrf_token": csrf}
    )
    assert response.status_code == 200
    assert "用户名或密码错误" in response.text


def test_login_success_and_me(admin):
    client, csrf = admin
    response = client.get("/")
    assert response.status_code == 200
    body = client.get("/api/auth/me").json()
    assert body["user"]["username"] == "admin"
    assert body["user"]["role"] == "admin"
    assert body["csrf_token"] == csrf


def test_csrf_required_for_mutation(admin):
    client, _csrf = admin
    response = client.post("/bids/new", data={"project_name": "缺令牌", "year": "2026", "result": "win"})
    assert response.status_code == 403
    assert "CSRF" in response.text or "刷新" in response.text

    response = client.post("/api/bids", json={"project_name": "缺令牌", "year": 2026, "result": "win"})
    assert response.status_code == 403


def test_password_not_stored_in_plaintext(client):
    conn = client.app.state if False else None  # noqa: F841 - 保持夹具语义
    from app import db

    connection = db.connect()
    row = connection.execute("SELECT password_hash, salt FROM users WHERE username = 'admin'").fetchone()
    assert len(row["password_hash"]) == 32
    assert len(row["salt"]) == 16
    dump = bytes(row["password_hash"]) + bytes(row["salt"])
    assert b"admin12345" not in dump
    assert hashlib.sha256(b"admin12345").digest() not in dump
    connection.close()


def test_roles_and_permissions(admin):
    client, csrf = admin
    # 管理员创建只读与投标专员
    response = client.post(
        "/api/users",
        json={"username": "viewer1", "display_name": "只读用户", "role": "viewer", "password": "viewer123"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 201, response.text
    response = client.post(
        "/api/users",
        json={"username": "bidder1", "display_name": "投标专员", "role": "bidder", "password": "bidder123"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 201

    # 只读账号：可查看，不可新建/导出
    viewer = client.__class__(client.app)
    viewer.__enter__()
    try:
        login(viewer, "viewer1", "viewer123")
        assert viewer.get("/bids").status_code == 200
        assert viewer.get("/bids/new").status_code == 403
        assert viewer.get("/api/bids/export.xlsx").status_code == 403
        assert viewer.get("/files").status_code == 200
    finally:
        viewer.__exit__(None, None, None)

    # 投标专员：可新建，不可删除台账
    bidder = client.__class__(client.app)
    bidder.__enter__()
    try:
        bidder_csrf = login(bidder, "bidder1", "bidder123")
        response = bidder.post(
            "/api/bids",
            json={"project_name": "专员新建", "year": 2026, "result": "win", "our_price": 100},
            headers={"X-CSRF-Token": bidder_csrf},
        )
        assert response.status_code == 201
        bid_id = response.json()["id"]
        assert bidder.delete(f"/api/bids/{bid_id}", headers={"X-CSRF-Token": bidder_csrf}).status_code == 403
        assert bidder.get("/admin/users").status_code == 403
    finally:
        bidder.__exit__(None, None, None)


def test_deactivated_user_session_invalidated(admin):
    client, csrf = admin
    response = client.post(
        "/api/users",
        json={"username": "auto1", "display_name": "待停用", "role": "bidder", "password": "auto12345"},
        headers={"X-CSRF-Token": csrf},
    )
    user_id = response.json()["id"]

    other = client.__class__(client.app)
    other.__enter__()
    try:
        login(other, "auto1", "auto12345")
        assert other.get("/bids").status_code == 200
        response = client.put(
            f"/api/users/{user_id}", json={"is_active": False}, headers={"X-CSRF-Token": csrf}
        )
        assert response.status_code == 200
        redirected = other.get("/bids", follow_redirects=False)
        assert redirected.status_code == 302
    finally:
        other.__exit__(None, None, None)


def test_audit_log_written(admin):
    client, csrf = admin
    client.post(
        "/api/bids",
        json={"project_name": "审计测试项目", "year": 2026, "result": "win", "our_price": 10},
        headers={"X-CSRF-Token": csrf},
    )
    body = client.get("/api/audit?action=bid_create").json()
    assert body["total"] >= 1
    assert any(item["action"] == "bid_create" for item in body["items"])


def test_new_bid_validation_error_keeps_create_action(admin):
    client, csrf = admin
    response = client.post(
        "/bids/new",
        data={
            "csrf_token": csrf,
            "project_name": "校验失败项目",
            "year": "",
            "result": "",
        },
    )
    assert response.status_code == 200
    assert 'action="/bids/new"' in response.text
    assert "招标年份不能为空" in response.text
    assert "请选择是否中标" in response.text
