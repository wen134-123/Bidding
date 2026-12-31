"""评分卡列表筛选。"""
from __future__ import annotations

from urllib.parse import urlencode

from app import db


def _create_card(conn, name: str, *, eligibility: str, score: float | None) -> int:
    ts = db.now_iso()
    cursor = conn.execute(
        "INSERT INTO scorecards(project_name, eligibility_status, threshold_go,"
        " threshold_caution, created_by, created_at, updated_at)"
        " VALUES (?, ?, 7, 5, 1, ?, ?)",
        (name, eligibility, ts, ts),
    )
    card_id = int(cursor.lastrowid)
    if score is not None:
        conn.execute(
            "INSERT INTO scorecard_items(scorecard_id, sort_order, dimension, weight, score)"
            " VALUES (?, 1, '综合评分', 1, ?)",
            (card_id, score),
        )
    return card_id


def test_scorecard_filters_by_decision_eligibility_and_keyword(admin):
    client, _csrf = admin
    conn = db.connect()
    try:
        go_id = _create_card(conn, "高飞项目评分卡", eligibility="pass", score=9)
        caution_id = _create_card(conn, "谨慎项目评分卡", eligibility="clarify", score=6)
        drop_id = _create_card(conn, "放弃项目评分卡", eligibility="fail", score=3)
        pending_id = _create_card(conn, "待评分项目评分卡", eligibility="", score=None)
        conn.commit()
    finally:
        conn.close()

    def visible_ids(**params):
        html = client.get("/scorecards?" + urlencode(params)).text
        return {
            card_id
            for card_id in (go_id, caution_id, drop_id, pending_id)
            if f'href="/scorecards/{card_id}"' in html
        }

    assert visible_ids() == {go_id, caution_id, drop_id, pending_id}
    assert visible_ids(decision="go") == {go_id}
    assert visible_ids(decision="caution") == {caution_id}
    assert visible_ids(decision="drop") == {drop_id}
    assert visible_ids(decision="pending") == {pending_id}
    assert visible_ids(eligibility="fail") == {drop_id}
    assert visible_ids(eligibility="none") == {pending_id}
    assert visible_ids(q="谨慎") == {caution_id}

    html = client.get("/scorecards?decision=go&eligibility=pass&q=高飞").text
    assert "没有符合条件的评分卡" not in html
    assert '<option value="go" selected>' in html
    assert '<option value="pass" selected>' in html
    assert 'value="高飞"' in html
