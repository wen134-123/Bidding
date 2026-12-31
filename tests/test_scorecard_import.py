"""评分卡 Excel 多页签导入：每个评分卡工作表创建一张卡（含同名更新/跳过）。"""
from __future__ import annotations

import io
import json
import re

import openpyxl

from app import scorecard_importer

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

WEIGHTS = [0.2, 0.15, 0.15, 0.3, 0.05, 0.15]
DIMENSIONS = [
    "资质与强制要求满足度", "类似项目业绩匹配度", "人员资历与可用性",
    "服务方案匹配度与差异化", "客户关系与竞争态势", "报价竞争力",
]


def _fill_scorecard(ws, project, scores=(8, 7, 7, 8, 6, 7), eligibility="通过",
                    weights=None, go=7, caution=5):
    ws["B1"] = "投标竞争力评分卡"
    for column, header in enumerate(
        ["维度", "权重", "得分(0-10)", "加权得分", "评估要点", "证据位置"], start=2
    ):
        ws.cell(row=4, column=column, value=header)
    weights = weights or WEIGHTS
    for index in range(6):
        row = 5 + index
        ws.cell(row=row, column=2, value=DIMENSIONS[index])
        ws.cell(row=row, column=3, value=weights[index])
        ws.cell(row=row, column=4, value=scores[index])
        ws.cell(row=row, column=6, value=f"要点{index + 1}")
        ws.cell(row=row, column=7, value=f"证据{index + 1}")
    ws["B11"] = "合计"
    ws["C13"] = project
    ws["B13"] = "评估项目"
    ws["C15"] = go
    ws["C16"] = caution
    ws["B21"] = "资格判断"
    ws["C21"] = eligibility


def _workbook_bytes(sheets):
    workbook = openpyxl.Workbook()
    workbook.remove(workbook.active)
    for title, kwargs in sheets:
        ws = workbook.create_sheet(title)
        _fill_scorecard(ws, **kwargs)
    # 非评分卡页应被忽略
    other = workbook.create_sheet("评分卡目录")
    other["A1"] = "序号"
    other["B1"] = "项目全称"
    buffer = io.BytesIO()
    workbook.save(buffer)
    workbook.close()
    return buffer.getvalue()


def _upload_preview(client, csrf, content, mode="upsert"):
    return client.post(
        "/scorecards/import",
        files={"file": ("cards.xlsx", content, XLSX_MIME)},
        data={"csrf_token": csrf, "mode": mode},
        follow_redirects=False,
    )


def _confirm(client, csrf, html, mode="upsert"):
    token = re.search(r'name="token" value="([0-9a-f]+)"', html).group(1)
    return client.post(
        "/scorecards/import/confirm",
        data={"csrf_token": csrf, "token": token, "mode": mode},
        follow_redirects=False,
    )


def test_parse_multiple_sheets_and_skip_directory():
    content = _workbook_bytes([
        ("1-甲项目", {"project": "甲项目全称"}),
        ("2-乙项目", {"project": "乙项目全称", "eligibility": "不满足"}),
    ])
    parsed = scorecard_importer.parse_workbook(io.BytesIO(content))
    assert [c.project_name for c in parsed.cards] == ["甲项目全称", "乙项目全称"]
    assert any(s.name == "评分卡目录" for s in parsed.skipped)
    second = parsed.cards[1]
    assert second.eligibility == "fail"
    assert len(second.items) == 6
    assert second.total is not None
    assert second.threshold_go == 7 and second.threshold_caution == 5


def test_percent_weights_normalized():
    content = _workbook_bytes([
        ("pct", {"project": "百分数权重项目", "weights": [20, 15, 15, 30, 5, 15]}),
    ])
    parsed = scorecard_importer.parse_workbook(io.BytesIO(content))
    weights = [item["weight"] for item in parsed.cards[0].items]
    assert abs(sum(weights) - 1) < 1e-6
    assert weights[3] == 0.3


def test_import_page_creates_cards(admin):
    client, csrf = admin
    content = _workbook_bytes([
        ("1-甲", {"project": "甲项目全称"}),
        ("2-乙", {"project": "乙项目全称"}),
    ])
    preview = _upload_preview(client, csrf, content)
    assert preview.status_code == 200
    assert "将新建" in preview.text
    assert "甲项目全称" in preview.text

    result = _confirm(client, csrf, preview.text)
    assert result.status_code == 200
    assert "导入完成" in result.text

    cards = client.get("/api/scorecards").json()["items"]
    names = {c["project_name"] for c in cards}
    assert names == {"甲项目全称", "乙项目全称"}
    detail = client.get(f"/api/scorecards/{cards[0]['id']}").json()
    assert len(detail["items"]) == 6
    assert detail["eligibility_status"] == "pass"


def test_reimport_upsert_updates_instead_of_duplicate(admin):
    client, csrf = admin
    content = _workbook_bytes([("1-甲", {"project": "重复项目", "scores": (6,) * 6})])
    first = _confirm(client, csrf, _upload_preview(client, csrf, content).text)
    assert "新建</td>" in first.text or ">1<" in first.text

    content2 = _workbook_bytes([("1-甲", {"project": "重复项目", "scores": (9,) * 6})])
    preview2 = _upload_preview(client, csrf, content2)
    assert "将更新" in preview2.text
    _confirm(client, csrf, preview2.text)

    cards = client.get("/api/scorecards").json()["items"]
    assert len(cards) == 1
    detail = client.get(f"/api/scorecards/{cards[0]['id']}").json()
    assert detail["total"] == 9.0


def test_reimport_skip_mode(admin):
    client, csrf = admin
    content = _workbook_bytes([("1-甲", {"project": "跳过项目"})])
    _confirm(client, csrf, _upload_preview(client, csrf, content).text)

    preview = _upload_preview(client, csrf, content, mode="skip")
    assert "将跳过" in preview.text
    _confirm(client, csrf, preview.text, mode="skip")
    assert len(client.get("/api/scorecards").json()["items"]) == 1


def test_duplicate_project_sheets_keep_last(admin):
    client, csrf = admin
    content = _workbook_bytes([
        ("评分卡", {"project": "同名项目", "scores": (5,) * 6}),
        ("1-正式页", {"project": "同名项目", "scores": (9,) * 6}),
    ])
    preview = _upload_preview(client, csrf, content)
    # 预检只保留后一个页签，并提示同名来源
    assert preview.text.count("同名项目") >= 1
    assert "已按本页签导入" in preview.text
    _confirm(client, csrf, preview.text)
    cards = client.get("/api/scorecards").json()["items"]
    assert len(cards) == 1
    assert cards[0]["total"] == 9.0


def test_unrecognized_workbook_shows_friendly_error(admin):
    client, csrf = admin
    workbook = openpyxl.Workbook()
    workbook.active["A1"] = "只是一张普通表"
    buffer = io.BytesIO()
    workbook.save(buffer)
    response = _upload_preview(client, csrf, buffer.getvalue())
    assert response.status_code == 400
    assert "未在任何工作表中识别到" in response.text


def test_confirm_stream_emits_progress(admin):
    client, csrf = admin
    content = _workbook_bytes([
        ("1-甲", {"project": "流式项目甲"}),
        ("2-乙", {"project": "流式项目乙"}),
    ])
    preview = _upload_preview(client, csrf, content)
    token = re.search(r'name="token" value="([0-9a-f]+)"', preview.text).group(1)
    response = client.post(
        "/scorecards/import/confirm/stream",
        data={"csrf_token": csrf, "token": token, "mode": "upsert"},
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/x-ndjson")
    events = [json.loads(line) for line in response.text.splitlines() if line.strip()]
    assert len([e for e in events if e["type"] == "progress"]) == 2
    done = next(e for e in events if e["type"] == "done")
    assert done["counts"]["created"] == 2
    assert len(client.get("/api/scorecards").json()["items"]) == 2


def test_template_download(admin):
    client, _csrf = admin
    response = client.get("/scorecards/import/template")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith(XLSX_MIME)
    workbook = openpyxl.load_workbook(io.BytesIO(response.content))
    assert "评分卡" in workbook.sheetnames
