from __future__ import annotations


def test_person_crud_and_pages(admin):
    client, csrf = admin
    response = client.post(
        "/api/persons",
        headers={"X-CSRF-Token": csrf},
        json={
            "name": "张三", "title": "项目经理", "employment": "active",
            "certificate_name": "税务师", "certificate_no": "T001",
            "certificate_valid_until": "2028-12-31",
        },
    )
    assert response.status_code == 201, response.text
    person_id = response.json()["id"]

    listing = client.get("/api/persons").json()["items"]
    assert listing[0]["name"] == "张三"
    assert client.get("/kb/persons").status_code == 200
    assert client.get(f"/kb/persons/{person_id}/edit").status_code == 200

    response = client.put(
        f"/api/persons/{person_id}",
        headers={"X-CSRF-Token": csrf},
        json={"title": "高级项目经理"},
    )
    assert response.status_code == 200, response.text
    assert client.get(f"/api/persons/{person_id}").json()["title"] == "高级项目经理"


def test_component_reject_and_review_index(admin):
    client, csrf = admin
    response = client.post(
        "/api/components",
        headers={"X-CSRF-Token": csrf},
        json={"name": "驻场服务流程", "comp_type": "流程", "summary": "主备轮换与响应机制"},
    )
    assert response.status_code == 201, response.text
    component_id = response.json()["id"]
    code = client.get(f"/api/components/{component_id}").json()["code"]
    assert code == "C001"

    response = client.post(
        f"/api/components/{component_id}/review",
        headers={"X-CSRF-Token": csrf},
        json={"action": "reject"},
    )
    assert response.status_code == 200, response.text
    assert client.get(f"/api/components/{component_id}").json()["audit_status"] == "rejected"

    response = client.post(
        f"/api/components/{component_id}/review",
        headers={"X-CSRF-Token": csrf},
        json={"action": "approve", "name": "驻场服务标准流程"},
    )
    assert response.status_code == 200, response.text
    row = client.get(f"/api/components/{component_id}").json()
    assert row["audit_status"] == "approved"
    assert row["name"] == "驻场服务标准流程"


def test_component_with_score_cannot_delete(admin):
    from app import db

    client, csrf = admin
    component_id = client.post(
        "/api/components", headers={"X-CSRF-Token": csrf}, json={"name": "方案"}
    ).json()["id"]
    conn = db.connect()
    try:
        cursor = conn.execute(
            "INSERT INTO bids(project_name, year, result, price_note) VALUES (?, ?, 'pending', '待定')",
            ("测试项目", 2026),
        )
        bid_id = cursor.lastrowid
        conn.execute(
            "INSERT INTO component_scores(component_id,bid_id,dimension,score,registration_key,"
            "revision,scored_at) VALUES (?,?,?,?,?,?,datetime('now'))",
            (component_id, bid_id, "服务方案匹配度与差异化", 8, "k1", 1),
        )
        conn.commit()
    finally:
        conn.close()

    response = client.delete(
        f"/api/components/{component_id}", headers={"X-CSRF-Token": csrf}
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "has_scores"
