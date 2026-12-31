"""Excel 导入导出验收（PRD 3.3 第 1 条、第十章、13 章 M2）。"""
from __future__ import annotations

import io
import json
import re

import openpyxl

from conftest import SEED_XLSX
from app import importer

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
    before = {
        item["id"]: item["ledger_seq"]
        for item in client.get("/api/bids?page_size=100").json()["items"]
    }
    second = _import(client, csrf).json()
    assert second["inserted"] == 0
    assert second["updated"] == 12
    body = client.get("/api/bids?page_size=100").json()
    assert body["total"] == 12
    after = {item["id"]: item["ledger_seq"] for item in body["items"]}
    assert after == before
    assert sorted(after.values()) == list(range(1, 13))


def test_reimport_skip_mode(admin):
    client, csrf = admin
    _import(client, csrf)
    second = _import(client, csrf, mode="skip").json()
    assert second["inserted"] == 0
    assert second["skipped"] == 12
    assert client.get("/api/bids?page_size=100").json()["total"] == 12


def test_import_normalizes_source_and_notice_url(tmp_path):
    workbook = openpyxl.load_workbook(SEED_XLSX)
    sheet = workbook["投标决策台账"]
    sheet["AQ3"] = "招投标归档/2026/评审结果记录.pdf"
    sheet["AR3"] = "内部复盘"
    sheet["AQ4"] = "www.ccgp.gov.cn/notice/123"
    sheet["AR4"] = "公开公告"
    path = tmp_path / "source-and-url.xlsx"
    workbook.save(path)
    workbook.close()

    parsed = importer.parse_workbook(str(path))
    first, second = parsed.rows[0], parsed.rows[1]

    assert first.data["data_source"] == "internal"
    assert first.data["notice_url"] is None
    assert any("数据来源" in warning and "公司记录" in warning for warning in first.warnings)
    assert any("公示链接" in warning and "已置空" in warning for warning in first.warnings)
    assert second.data["data_source"] == "public"
    assert second.data["notice_url"] == "https://www.ccgp.gov.cn/notice/123"
    assert not second.warnings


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


def test_sheet1_without_group_row_and_abandon_result(tmp_path):
    """只导出台账页时表名可能是 Sheet1、分组行可能被删，且业务允许「放弃」结果。"""
    workbook = openpyxl.load_workbook(SEED_XLSX)
    sheet = workbook["投标决策台账"]
    sheet.title = "Sheet1"
    # 先解除分组合并（模拟在线表格导出为单行表头），再删除分组名行
    for merged in list(sheet.merged_cells.ranges):
        sheet.unmerge_cells(str(merged))
    sheet.delete_rows(1)  # 删除分组名行，列名上移到第 1 行
    # 删除分组行后，原第 3 行数据变为第 2 行；是否中标为第 32 列
    sheet.cell(row=2, column=32).value = "放弃"
    path = tmp_path / "sheet1-only.xlsx"
    workbook.save(path)
    workbook.close()

    parsed = importer.parse_workbook(str(path))
    assert len(parsed.rows) == 12
    assert parsed.rows[0].data["result"] == "abandon"


def test_confirm_stream_emits_progress_and_imports(admin):
    client, csrf = admin
    content = SEED_XLSX.read_bytes()
    preview = client.post(
        "/bids/import",
        files={"file": ("ledger.xlsx", content, XLSX_MIME)},
        data={"csrf_token": csrf, "mode": "upsert"},
    )
    token = re.search(r'name="token" value="([0-9a-f]+)"', preview.text).group(1)

    response = client.post(
        "/bids/import/confirm/stream",
        data={"csrf_token": csrf, "token": token, "mode": "upsert"},
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/x-ndjson")
    events = [json.loads(line) for line in response.text.splitlines() if line.strip()]
    assert events[0]["type"] == "start"
    progress = [e for e in events if e["type"] == "progress"]
    assert len(progress) == 12
    done = next(e for e in events if e["type"] == "done")
    assert done["counts"]["inserted"] == 12
    assert done["counts"]["failed"] == 0

    bids = client.get("/api/bids?page_size=20").json()
    assert bids["total"] == 12


def test_preview_page_renders_counts_not_dict_methods(admin):
    """回归：summary 含 update 键时，Jinja 点取值会命中 dict.update 方法。"""
    client, csrf = admin
    content = SEED_XLSX.read_bytes()
    response = client.post(
        "/bids/import",
        files={"file": ("ledger.xlsx", content, XLSX_MIME)},
        data={"csrf_token": csrf, "mode": "upsert"},
    )
    assert response.status_code == 200
    assert "导入预览" in response.text
    assert "built-in method" not in response.text
    assert ">12<" in response.text  # 将新增 12


def test_import_unrecognized_sheet_returns_friendly_page(admin):
    client, csrf = admin
    workbook = openpyxl.Workbook()
    workbook.active["A1"] = "无关表格"
    buffer = io.BytesIO()
    workbook.save(buffer)
    response = client.post(
        "/bids/import",
        files={"file": ("bad.xlsx", buffer.getvalue(), XLSX_MIME)},
        data={"csrf_token": csrf, "mode": "upsert"},
        follow_redirects=False,
    )
    assert response.status_code == 400
    assert "未识别到台账表头" in response.text


def test_validation_requires_price_note(admin):
    client, csrf = admin
    response = client.post(
        "/api/bids",
        json={"project_name": "缺报价说明", "year": 2026, "result": "win"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 422
    assert "price_note" in response.json()["error"]["fields"]
