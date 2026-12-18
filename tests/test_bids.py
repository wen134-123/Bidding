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
