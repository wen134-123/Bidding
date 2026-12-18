"""Excel 导入导出验收（PRD 3.3 第 1 条、第十章、13 章 M2）。"""
from __future__ import annotations

import io

import openpyxl

from conftest import SEED_XLSX

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _import(client, csrf, mode="upsert", confirm=True):
    data = SEED_XLSX.read_bytes()
    payload = {"mode": mode}
    if confirm:
        payload["confirm"] = "true"
    return client.post(
        "/api/bids/import",
        files={"file": ("seed.xlsx", data, XLSX_MIME)},
        data=payload,
        headers={"X-CSRF-Token": csrf},
    )


def test_import_seed_acceptance(admin):
    client, csrf = admin
    preview = _import(client, csrf, confirm=False).json()
    assert preview["preview"] is True
    assert preview["insert"] == 12
    assert preview["update"] == 0
    assert [item for item in preview["errors"] if item["severity"] == "error"] == []

    result = _import(client, csrf).json()
    assert result["inserted"] == 12
    assert result["failed"] == 0

    body = client.get("/api/bids?page_size=100").json()
    assert body["total"] == 12
    competitors = sum(len(item["competitors"]) for item in body["items"])
    assert competitors == 15
    priced = sum(
        1 for item in body["items"] for comp in item["competitors"] if comp["price"] is not None
    )
    assert priced == 8

    zunyi = next(item for item in body["items"] if "遵义" in item["project_name"])
    assert round(zunyi["deviation"] * 100, 1) == -19.0
    assert zunyi["our_price"] == 867924.53
    assert zunyi["win_price"] == 1070943.4

    settled = next(item for item in body["items"] if item["notice_date"] == "2026-12-04")
    assert settled["deviation"] is None
    assert settled["our_price"] is None
    assert settled["price_note"] == "据实结算（无固定金额）"


def test_reimport_upsert_no_duplicates(admin):
    client, csrf = admin
    _import(client, csrf)
    second = _import(client, csrf).json()
    assert second["inserted"] == 0
    assert second["updated"] == 12
    assert client.get("/api/bids?page_size=100").json()["total"] == 12


def test_reimport_skip_mode(admin):
    client, csrf = admin
    _import(client, csrf)
    second = _import(client, csrf, mode="skip").json()
    assert second["inserted"] == 0
    assert second["skipped"] == 12
    assert client.get("/api/bids?page_size=100").json()["total"] == 12


def test_export_matches_template(admin):
    client, csrf = admin
    _import(client, csrf)
    response = client.get("/api/bids/export.xlsx")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith(XLSX_MIME)
    workbook = openpyxl.load_workbook(io.BytesIO(response.content))
    sheet = workbook["投标决策台账"]
    assert sheet.max_column == 44
    assert sheet.cell(row=1, column=1).value == "基本信息"
    assert sheet.cell(row=2, column=2).value == "项目名称*"
    assert sheet.cell(row=2, column=31).value == "报价相对中标价偏差"
    assert sheet.max_row == 14  # 2 行表头 + 12 条
    wb_values = [sheet.cell(row=row, column=2).value for row in range(3, 15)]
    assert len([value for value in wb_values if value]) == 12
    workbook.close()


def test_deviation_formula_null_when_missing(admin):
    client, csrf = admin
    response = client.post(
        "/api/bids",
        json={"project_name": "无金额项目", "year": 2026, "result": "pending",
              "price_note": "据实结算"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 201
    bid_id = response.json()["id"]
    item = client.get(f"/api/bids/{bid_id}").json()
    assert item["deviation"] is None


def test_validation_requires_price_note(admin):
    client, csrf = admin
    response = client.post(
        "/api/bids",
        json={"project_name": "缺报价说明", "year": 2026, "result": "win"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 422
    assert "price_note" in response.json()["error"]["fields"]
