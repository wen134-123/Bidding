"""评分卡：权重、建议规则与资格提示（PRD 5.3、6.6、M3）。"""
from __future__ import annotations

import re

from conftest import login
from app import db


def _form(client, csrf, *, scores=None, weights=None, eligibility="pass", bid_id=""):
    scores = scores or {}
    weights = weights or {1: 20, 2: 20, 3: 20, 4: 20, 5: 10, 6: 10}
    data = {
        "csrf_token": csrf,
        "project_name": "测试标讯",
        "bid_id": bid_id,
        "eligibility_status": eligibility,
        "threshold_go": "7",
        "threshold_caution": "5",
        "note": "",
    }
    for index in range(1, 7):
        data[f"dimension_{index}"] = f"维度{index}"
        data[f"weight_{index}"] = str(weights[index])
        data[f"score_{index}"] = str(scores.get(index, "")) if scores.get(index) is not None else ""
        data[f"tip_{index}"] = ""
        data[f"evidence_{index}"] = ""
    return client.post("/scorecards/new", data=data, follow_redirects=False)


def test_weights_must_sum_to_100(admin):
    client, csrf = admin
    response = _form(client, csrf, weights={1: 30, 2: 20, 3: 20, 4: 20, 5: 10, 6: 10})
    assert response.status_code == 200
    assert "合计须为 100%" in response.text


def test_all_eights_gives_go_recommendation(admin):
    client, csrf = admin
    scores = {index: 8 for index in range(1, 7)}
    response = _form(client, csrf, scores=scores)
    assert response.status_code == 303, response.text
    location = response.headers["location"]
    scorecard_id = int(re.search(r"/scorecards/(\d+)", location).group(1))
    card = client.get(f"/api/scorecards/{scorecard_id}").json()
    assert card["total"] == 8.0
    assert card["decision"] == "建议投标"
    assert card["eligibility_status"] == "pass"


def test_pending_when_no_scores(admin):
    client, csrf = admin
    response = _form(client, csrf, scores={})
    assert response.status_code == 303
    scorecard_id = int(re.search(r"/scorecards/(\d+)", response.headers["location"]).group(1))
    card = client.get(f"/api/scorecards/{scorecard_id}").json()
    assert card["total"] is None
    assert card["decision"] == "待评分"


def test_caution_and_give_up_thresholds(admin):
    client, csrf = admin
    scores = {index: 6 for index in range(1, 7)}
    response = _form(client, csrf, scores=scores)
    scorecard_id = int(re.search(r"/scorecards/(\d+)", response.headers["location"]).group(1))
    assert client.get(f"/api/scorecards/{scorecard_id}").json()["decision"] == "谨慎投标"

    scores = {index: 2 for index in range(1, 7)}
    response = _form(client, csrf, scores=scores)
    scorecard_id = int(re.search(r"/scorecards/(\d+)", response.headers["location"]).group(1))
    assert client.get(f"/api/scorecards/{scorecard_id}").json()["decision"] == "放弃投标"


def test_eligibility_fail_shows_hint(admin):
    client, csrf = admin
    response = _form(client, csrf, scores={1: 8}, eligibility="fail")
    scorecard_id = int(re.search(r"/scorecards/(\d+)", response.headers["location"]).group(1))
    page = client.get(f"/scorecards/{scorecard_id}")
    assert "资格不满足，评分结果仅供参考" in page.text


def test_weighted_total_only_counts_scored_items(admin):
    client, csrf = admin
    response = _form(client, csrf, scores={1: 10, 2: 5})
    scorecard_id = int(re.search(r"/scorecards/(\d+)", response.headers["location"]).group(1))
    card = client.get(f"/api/scorecards/{scorecard_id}").json()
    assert card["total"] == round(0.2 * 10 + 0.2 * 5, 2)


def test_viewer_cannot_create_scorecard(admin):
    client, csrf = admin
    client.post(
        "/api/users",
        json={"username": "ro1", "display_name": "只读", "role": "viewer", "password": "ro1234567"},
        headers={"X-CSRF-Token": csrf},
    )
    viewer = client.__class__(client.app)
    viewer.__enter__()
    try:
        viewer_csrf = login(viewer, "ro1", "ro1234567")
        response = viewer.post(
            "/api/scorecards",
            json={"project_name": "x", "items": [], "eligibility_status": "pass"},
            headers={"X-CSRF-Token": viewer_csrf},
        )
        assert response.status_code == 403
        assert viewer.get("/scorecards/new").status_code == 403
    finally:
        viewer.__exit__(None, None, None)


def test_new_scorecard_validation_error_keeps_create_action(admin):
    client, csrf = admin
    response = _form(client, csrf, weights={1: 30, 2: 20, 3: 20, 4: 20, 5: 10, 6: 10})
    assert response.status_code == 200
    assert 'action="/scorecards/new"' in response.text
    assert "合计须为 100%" in response.text


def test_linked_ledger_number_matches_bid_list_and_detail(admin):
    client, csrf = admin
    created = client.post(
        "/api/bids",
        json={
            "project_name": "编号回显测试项目",
            "year": 2026,
            "result": "pending",
            "price_note": "据实结算",
        },
        headers={"X-CSRF-Token": csrf},
    )
    bid_id = created.json()["id"]

    conn = db.connect()
    try:
        conn.execute("UPDATE bids SET ledger_seq = 48 WHERE id = ?", (bid_id,))
        conn.commit()
    finally:
        conn.close()

    response = _form(client, csrf, bid_id=str(bid_id))
    assert response.status_code == 303, response.text

    list_page = client.get("/scorecards").text
    assert f'href="/bids/{bid_id}" title="打开关联台账">已关联台账 #48</a>' in list_page

    bid_list = client.get("/bids").text
    assert "<td class=\"num muted\">#48</td>" in bid_list

    detail = client.get(f"/bids/{bid_id}").text
    assert "台账编号 #48" in detail
