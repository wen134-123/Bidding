"""投标台账页面的表单与交互回归测试。"""
from app import db


def test_create_bid_normalizes_scheme_free_notice_url_and_competitor_rows(admin):
    client, csrf = admin
    response = client.post(
        "/bids/new",
        data={
            "csrf_token": csrf,
            "project_name": "链接与对手行测试项目",
            "year": "2026",
            "result": "win",
            "our_price": "100000",
            "notice_url": "example.com/notice/123",
            "comp_name_7": "第七行对手",
            "comp_price_7": "98000",
            "comp_score_7": "91.5",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303, response.text

    conn = db.connect()
    try:
        bid = conn.execute(
            "SELECT id, notice_url FROM bids WHERE project_name = ?",
            ("链接与对手行测试项目",),
        ).fetchone()
        assert bid["notice_url"] == "https://example.com/notice/123"
        competitor = conn.execute(
            "SELECT sort_order, name, price, score FROM bid_competitors WHERE bid_id = ?",
            (bid["id"],),
        ).fetchone()
        assert dict(competitor) == {
            "sort_order": 7,
            "name": "第七行对手",
            "price": 98000.0,
            "score": 91.5,
        }
    finally:
        conn.close()


def test_new_bid_allocates_ledger_seq_and_update_keeps_it(admin):
    client, csrf = admin
    payload = {
        "project_name": "稳定序号测试项目",
        "year": 2026,
        "result": "pending",
        "price_note": "据实结算",
    }
    response = client.post(
        "/api/bids",
        json=payload,
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 201, response.text
    bid_id = response.json()["id"]
    assert client.get(f"/api/bids/{bid_id}").json()["ledger_seq"] == 1

    update = client.put(
        f"/api/bids/{bid_id}",
        json={**payload, "result": "abandon", "review_note": "更新不应换号"},
        headers={"X-CSRF-Token": csrf},
    )
    assert update.status_code == 200, update.text
    assert client.get(f"/api/bids/{bid_id}").json()["ledger_seq"] == 1

    second = client.post(
        "/api/bids",
        json={**payload, "project_name": "第二条"},
        headers={"X-CSRF-Token": csrf},
    )
    second_id = second.json()["id"]
    assert client.get(f"/api/bids/{second_id}").json()["ledger_seq"] == 2
