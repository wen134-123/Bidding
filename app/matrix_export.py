"""要求矩阵导出与删除前归档。"""
from __future__ import annotations

import secrets
from pathlib import Path

import openpyxl

from . import config


def requirements_workbook(conn, file_id: int):
    rows = conn.execute(
        "SELECT r.*, u.display_name AS confirmer FROM tender_requirements r"
        " LEFT JOIN users u ON u.id=r.confirmed_by"
        " WHERE r.file_id=? ORDER BY r.seq",
        (file_id,),
    ).fetchall()
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "要求矩阵"
    sheet.append(["序号", "类型", "评分维度", "要求原文", "原文定位", "响应状态",
                  "证据位置", "来源", "确认人", "确认时间", "待复核"])
    for row in rows:
        sheet.append([
            row["seq"], row["req_type"], row["dimension"], row["requirement"], row["clause_ref"],
            row["response_status"], row["evidence_ref"], row["source"], row["confirmer"],
            row["confirmed_at"], "是" if row["needs_review"] else "否",
        ])
    for column, width in enumerate([8, 12, 24, 70, 24, 14, 40, 10, 12, 20, 10], start=1):
        sheet.column_dimensions[openpyxl.utils.get_column_letter(column)].width = width
    for cell in sheet[1]:
        cell.font = openpyxl.styles.Font(bold=True)
    sheet.freeze_panes = "A2"
    return workbook


def archive_requirements(conn, file_id: int) -> str | None:
    count = conn.execute(
        "SELECT COUNT(*) AS n FROM tender_requirements WHERE file_id=?", (file_id,)
    ).fetchone()["n"]
    if not count:
        return None
    directory = config.data_dir() / "archives"
    directory.mkdir(parents=True, exist_ok=True)
    filename = f"requirements-{file_id}-{secrets.token_hex(8)}.xlsx"
    path = Path(directory) / filename
    workbook = requirements_workbook(conn, file_id)
    workbook.save(path)
    workbook.close()
    return filename
