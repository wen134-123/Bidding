"""评分卡删除与统一确认入口。"""
from __future__ import annotations

from urllib.parse import unquote

from app import db


def _insert_scorecard() -> int:
    conn = db.connect()
    try:
        ts = db.now_iso()
        cursor = conn.execute(
            "INSERT INTO scorecards(project_name, eligibility_status, threshold_go,"
            " threshold_caution, created_by, created_at, updated_at)"
            " VALUES (?, '', 7, 5, 1, ?, ?)",
            ("待删除评分卡", ts, ts),
        )
        scorecard_id = int(cursor.lastrowid)
        conn.execute(
            "INSERT INTO scorecard_items(scorecard_id, sort_order, dimension, weight, created_at, updated_at)"
            " VALUES (?, 1, '资质', 1, ?, ?)",
            (scorecard_id, ts, ts),
        )
        conn.commit()
        return scorecard_id
    finally:
        conn.close()


def test_admin_can_delete_scorecard(admin):
    client, csrf = admin
    scorecard_id = _insert_scorecard()

    page = client.get("/scorecards")
    assert page.status_code == 200
    assert f"/scorecards/{scorecard_id}/delete" in page.text
    assert "data-confirm-title=\"删除评分卡\"" in page.text

    detail = client.get(f"/scorecards/{scorecard_id}")
    assert detail.status_code == 200
    assert "确认删除这张评分卡" in detail.text

    response = client.post(
        f"/scorecards/{scorecard_id}/delete",
        data={"csrf_token": csrf},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert "评分卡已删除" in unquote(response.headers["location"])

    conn = db.connect()
    try:
        assert conn.execute(
            "SELECT COUNT(*) FROM scorecards WHERE id = ?", (scorecard_id,)
        ).fetchone()[0] == 0
        assert conn.execute(
            "SELECT COUNT(*) FROM scorecard_items WHERE scorecard_id = ?", (scorecard_id,)
        ).fetchone()[0] == 0
    finally:
        conn.close()


def test_scorecard_delete_requires_admin(client):
    scorecard_id = _insert_scorecard()
    response = client.post(
        f"/scorecards/{scorecard_id}/delete",
        data={"csrf_token": "invalid"},
        follow_redirects=False,
    )
    # 未登录会先被重定向到登录页，不能删除。
    assert response.status_code in (302, 303)
    conn = db.connect()
    try:
        assert conn.execute(
            "SELECT COUNT(*) FROM scorecards WHERE id = ?", (scorecard_id,)
        ).fetchone()[0] == 1
    finally:
        conn.close()
