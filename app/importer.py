"""Excel 台账导入导出（PRD 第十章）。"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from typing import Any

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from . import config, db

SHEET_NAME = "投标决策台账"
HEADER_ROW = 2
DATA_START_ROW = 3

GROUP_COLUMNS = [
    ("基本信息", 1),
    ("规模与要求", 10),
    ("报价与得分", 17),
    ("结果与复盘", 33),
    ("关联文件", 39),
]

HEADERS = [
    "序号", "项目名称*", "招标年份*", "行业", "地区", "采购人", "采购方式", "公告日期", "投标截止日期",
    "预算金额(元)", "控制价(元)", "服务内容摘要", "服务周期", "价格分公式", "评分办法摘要", "资格要求摘要",
    "我方报价(元)*", "中标价(元)", "报价说明",
    "对手名称1", "对手报价1(元)", "对手名称2", "对手报价2(元)", "对手名称3", "对手报价3(元)",
    "技术分", "商务分", "价格分", "总分", "排名", "报价相对中标价偏差",
    "是否中标*", "未中标原因", "废标或扣分原因", "实际成本(元)", "最终毛利(元)", "客户反馈", "复盘结论",
    "招标文件路径", "投标文件路径", "澄清文件路径", "合同与验收材料路径", "公示链接", "数据来源",
]

TEXT_COLUMNS = {
    "行业": "industry",
    "地区": "region",
    "采购人": "purchaser",
    "服务内容摘要": "service_summary",
    "服务周期": "service_period",
    "价格分公式": "price_formula",
    "评分办法摘要": "scoring_summary",
    "资格要求摘要": "qualification_summary",
    "报价说明": "price_note",
    "未中标原因": "lose_reason",
    "废标或扣分原因": "disqualify_reason",
    "客户反馈": "customer_feedback",
    "复盘结论": "review_note",
    "招标文件路径": "tender_file_path",
    "投标文件路径": "bid_file_path",
    "澄清文件路径": "clarification_file_path",
    "合同与验收材料路径": "contract_file_path",
    "公示链接": "notice_url",
}
NUMBER_COLUMNS = {
    "预算金额(元)": "budget_amount",
    "控制价(元)": "control_price",
    "我方报价(元)*": "our_price",
    "中标价(元)": "win_price",
    "实际成本(元)": "actual_cost",
    "最终毛利(元)": "gross_profit",
    "技术分": "tech_score",
    "商务分": "business_score",
    "价格分": "price_score",
    "总分": "total_score",
}
DATE_COLUMNS = {"公告日期": "notice_date", "投标截止日期": "deadline_date"}

BID_FIELDS = [
    "project_name", "year", "industry", "region", "purchaser", "procurement_method",
    "notice_date", "deadline_date", "budget_amount", "control_price", "service_summary",
    "service_period", "price_formula", "scoring_summary", "qualification_summary",
    "our_price", "win_price", "price_note", "tech_score", "business_score", "price_score",
    "total_score", "rank", "result", "lose_reason", "disqualify_reason", "actual_cost",
    "gross_profit", "customer_feedback", "review_note", "tender_file_path", "bid_file_path",
    "clarification_file_path", "contract_file_path", "notice_url", "data_source",
]

_DATE_RE = re.compile(r"^(\d{4})(?:[-/.](\d{1,2}))?(?:[-/.](\d{1,2}))?$")


def _text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _number(value: Any) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(",", "").replace("，", "").replace("元", "").replace(" ", "")
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _integer(value: Any) -> int | None:
    number = _number(value)
    if number is None:
        return None
    return int(number)


def _date(value: Any) -> str | None:
    if value is None or value == "":
        return None
    if isinstance(value, (dt.datetime, dt.date)):
        return value.strftime("%Y-%m-%d")
    text = str(value).strip()
    if not text:
        return None
    text = text.replace("年", "-").replace("月", "-").replace("日", "").replace("/", "-").replace(".", "-")
    text = text.rstrip("-")
    match = _DATE_RE.match(text)
    if not match:
        return None
    year, month, day = match.groups()
    if month is None:
        return year
    if day is None:
        return f"{year}-{int(month):02d}"
    return f"{year}-{int(month):02d}-{int(day):02d}"


@dataclass
class ParsedRow:
    row_no: int
    data: dict[str, Any] = field(default_factory=dict)
    competitors: list[dict[str, Any]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass
class ParsedWorkbook:
    rows: list[ParsedRow] = field(default_factory=list)
    missing_columns: list[str] = field(default_factory=list)

    @property
    def errors(self) -> list[dict]:
        items: list[dict] = []
        for row in self.rows:
            for reason in row.errors:
                items.append({"row": row.row_no, "reason": reason, "severity": "error"})
            for reason in row.warnings:
                items.append({"row": row.row_no, "reason": reason, "severity": "warning"})
        return items


def parse_workbook(path: str) -> ParsedWorkbook:
    workbook = openpyxl.load_workbook(path, data_only=True)
    if SHEET_NAME not in workbook.sheetnames:
        workbook.close()
        raise ValueError(f"工作簿缺少「{SHEET_NAME}」工作表")
    sheet = workbook[SHEET_NAME]

    header_index: dict[str, int] = {}
    for column in range(1, sheet.max_column + 1):
        name = _text(sheet.cell(row=HEADER_ROW, column=column).value)
        if name:
            header_index[name] = column
    missing = [name for name in HEADERS if name not in header_index and name not in ("序号", "报价相对中标价偏差")]
    result = ParsedWorkbook(missing_columns=missing)

    for row_no in range(DATA_START_ROW, sheet.max_row + 1):
        def cell(name: str):
            column = header_index.get(name)
            return sheet.cell(row=row_no, column=column).value if column else None

        project_name = _text(cell("项目名称*"))
        if not project_name:
            continue  # 项目名称为空的行忽略

        parsed = ParsedRow(row_no=row_no)
        parsed.data["project_name"] = project_name

        year = _integer(cell("招标年份*"))
        if year is None:
            parsed.errors.append("招标年份无法解析")
        parsed.data["year"] = year

        for excel_name, field_name in TEXT_COLUMNS.items():
            parsed.data[field_name] = _text(cell(excel_name))
        for excel_name, field_name in NUMBER_COLUMNS.items():
            parsed.data[field_name] = _number(cell(excel_name))
        for excel_name, field_name in DATE_COLUMNS.items():
            parsed.data[field_name] = _date(cell(excel_name))

        parsed.data["rank"] = _integer(cell("排名"))

        method = _text(cell("采购方式"))
        if method and method not in config.PROCUREMENT_METHODS:
            parsed.warnings.append(f"采购方式「{method}」不在下拉值内，已置空")
            method = None
        parsed.data["procurement_method"] = method

        raw_result = _text(cell("是否中标*"))
        if not raw_result:
            parsed.errors.append("是否中标为空")
            parsed.data["result"] = None
        elif raw_result not in config.RESULT_VALUES:
            parsed.errors.append(f"是否中标「{raw_result}」无法识别")
            parsed.data["result"] = None
        else:
            parsed.data["result"] = config.RESULT_VALUES[raw_result]

        source = _text(cell("数据来源"))
        parsed.data["data_source"] = "public" if source == "公开公告" else "internal"

        if parsed.data.get("our_price") is None and not parsed.data.get("price_note"):
            parsed.warnings.append("我方报价与报价说明均为空，请后续补充")
        if parsed.data.get("notice_url"):
            parsed.data["notice_url"] = parsed.data["notice_url"].strip()

        for order in (1, 2, 3):
            name = _text(cell(f"对手名称{order}"))
            if not name:
                continue
            parsed.competitors.append(
                {
                    "sort_order": order,
                    "name": name,
                    "price": _number(cell(f"对手报价{order}(元)")),
                    "score": _number(cell(f"对手得分{order}")),
                }
            )
        result.rows.append(parsed)

    workbook.close()
    return result


# ---------- 导入计划 ----------
@dataclass
class ImportPlan:
    inserts: list[ParsedRow] = field(default_factory=list)
    updates: list[tuple[int, ParsedRow]] = field(default_factory=list)
    skips: list[ParsedRow] = field(default_factory=list)
    errors: list[dict] = field(default_factory=list)

    def summary(self) -> dict:
        return {
            "insert": len(self.inserts),
            "update": len(self.updates),
            "skip": len(self.skips),
            "error": len([item for item in self.errors if item.get("severity") == "error"]),
        }


def find_existing(conn, data: dict) -> int | None:
    notice_url = (data.get("notice_url") or "").strip()
    if notice_url:
        row = conn.execute("SELECT id FROM bids WHERE notice_url = ?", (notice_url,)).fetchone()
        if row:
            return row["id"]
    row = conn.execute(
        "SELECT id FROM bids WHERE project_name = ? AND year = ?", (data["project_name"], data["year"])
    ).fetchone()
    return row["id"] if row else None


def plan_import(conn, parsed: ParsedWorkbook, mode: str = "upsert") -> ImportPlan:
    plan = ImportPlan()
    for row in parsed.rows:
        if row.errors:
            plan.errors.append({"row": row.row_no, "reason": "；".join(row.errors), "severity": "error"})
            continue
        for warning in row.warnings:
            plan.errors.append({"row": row.row_no, "reason": warning, "severity": "warning"})
        existing_id = find_existing(conn, row.data)
        if existing_id is None:
            plan.inserts.append(row)
        elif mode == "skip":
            plan.skips.append(row)
        else:
            plan.updates.append((existing_id, row))
    return plan


def _insert_bid(conn, data: dict, competitors: list[dict], user_id: int | None) -> int:
    ts = db.now_iso()
    values = dict(data)
    values["created_by"] = user_id
    values["updated_by"] = user_id
    columns = BID_FIELDS + ["created_by", "updated_by", "created_at", "updated_at"]
    payload = [values.get(key) for key in BID_FIELDS] + [user_id, user_id, ts, ts]
    placeholders = ",".join("?" for _ in columns)
    cursor = conn.execute(
        f"INSERT INTO bids({', '.join(columns)}) VALUES ({placeholders})", payload
    )
    bid_id = cursor.lastrowid
    _replace_competitors(conn, bid_id, competitors)
    return bid_id


def _update_bid(conn, bid_id: int, data: dict, competitors: list[dict], user_id: int | None) -> None:
    assignments = ", ".join(f"{key} = ?" for key in BID_FIELDS)
    payload = [data.get(key) for key in BID_FIELDS] + [user_id, db.now_iso(), bid_id]
    conn.execute(
        f"UPDATE bids SET {assignments}, updated_by = ?, updated_at = ? WHERE id = ?", payload
    )
    _replace_competitors(conn, bid_id, competitors)


def _replace_competitors(conn, bid_id: int, competitors: list[dict]) -> None:
    conn.execute("DELETE FROM bid_competitors WHERE bid_id = ?", (bid_id,))
    ts = db.now_iso()
    for item in competitors:
        conn.execute(
            "INSERT INTO bid_competitors(bid_id, sort_order, name, price, score, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (bid_id, item["sort_order"], item["name"], item.get("price"), item.get("score"), ts, ts),
        )


def apply_import(conn, plan: ImportPlan, user_id: int | None) -> dict:
    counts = {"inserted": 0, "updated": 0, "skipped": len(plan.skips), "failed": 0}
    failures: list[dict] = []
    for row in plan.inserts:
        try:
            _insert_bid(conn, row.data, row.competitors, user_id)
            conn.commit()
            counts["inserted"] += 1
        except Exception as exc:  # noqa: BLE001 - 单行失败继续导入
            conn.rollback()
            counts["failed"] += 1
            failures.append({"row": row.row_no, "reason": str(exc)})
    for bid_id, row in plan.updates:
        try:
            _update_bid(conn, bid_id, row.data, row.competitors, user_id)
            conn.commit()
            counts["updated"] += 1
        except Exception as exc:  # noqa: BLE001
            conn.rollback()
            counts["failed"] += 1
            failures.append({"row": row.row_no, "reason": str(exc)})
    return {"counts": counts, "failures": failures}


# ---------- 导出 ----------
def export_workbook(rows: list[dict]) -> openpyxl.Workbook:
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = SHEET_NAME

    bold = Font(bold=True)
    header_fill = PatternFill("solid", fgColor="DDEBF7")
    group_fill = PatternFill("solid", fgColor="BDD7EE")
    thin = Side(style="thin", color="BFBFBF")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    for index, (name, start_column) in enumerate(GROUP_COLUMNS):
        end_column = GROUP_COLUMNS[index + 1][1] - 1 if index + 1 < len(GROUP_COLUMNS) else len(HEADERS)
        cell = sheet.cell(row=1, column=start_column, value=name)
        cell.font = bold
        cell.fill = group_fill
        cell.alignment = Alignment(horizontal="center")
        if end_column > start_column:
            sheet.merge_cells(start_row=1, start_column=start_column, end_row=1, end_column=end_column)

    for column, header in enumerate(HEADERS, start=1):
        cell = sheet.cell(row=HEADER_ROW, column=column, value=header)
        cell.font = bold
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = border

    for offset, bid in enumerate(rows):
        row_no = DATA_START_ROW + offset
        competitors = {item["sort_order"]: item for item in bid.get("competitors", [])}
        deviation = None
        if bid.get("our_price") and bid.get("win_price"):
            try:
                deviation = (float(bid["our_price"]) - float(bid["win_price"])) / float(bid["win_price"])
            except (TypeError, ValueError, ZeroDivisionError):
                deviation = None
        values = [
            offset + 1,
            bid.get("project_name"),
            bid.get("year"),
            bid.get("industry"),
            bid.get("region"),
            bid.get("purchaser"),
            bid.get("procurement_method"),
            bid.get("notice_date"),
            bid.get("deadline_date"),
            bid.get("budget_amount"),
            bid.get("control_price"),
            bid.get("service_summary"),
            bid.get("service_period"),
            bid.get("price_formula"),
            bid.get("scoring_summary"),
            bid.get("qualification_summary"),
            bid.get("our_price"),
            bid.get("win_price"),
            bid.get("price_note"),
            competitors.get(1, {}).get("name"),
            competitors.get(1, {}).get("price"),
            competitors.get(2, {}).get("name"),
            competitors.get(2, {}).get("price"),
            competitors.get(3, {}).get("name"),
            competitors.get(3, {}).get("price"),
            bid.get("tech_score"),
            bid.get("business_score"),
            bid.get("price_score"),
            bid.get("total_score"),
            bid.get("rank"),
            deviation,
            config.RESULT_LABELS.get(bid.get("result"), ""),
            bid.get("lose_reason"),
            bid.get("disqualify_reason"),
            bid.get("actual_cost"),
            bid.get("gross_profit"),
            bid.get("customer_feedback"),
            bid.get("review_note"),
            bid.get("tender_file_path"),
            bid.get("bid_file_path"),
            bid.get("clarification_file_path"),
            bid.get("contract_file_path"),
            bid.get("notice_url"),
            "公开公告" if bid.get("data_source") == "public" else "公司记录",
        ]
        for column, value in enumerate(values, start=1):
            sheet.cell(row=row_no, column=column, value=value)

    money_columns = [10, 11, 17, 18, 21, 23, 25, 35, 36]
    for row_no in range(DATA_START_ROW, DATA_START_ROW + len(rows)):
        for column in money_columns:
            sheet.cell(row=row_no, column=column).number_format = "#,##0.00"
        sheet.cell(row=row_no, column=31).number_format = "0.0%"
        sheet.cell(row=row_no, column=8).number_format = "@"
        sheet.cell(row=row_no, column=9).number_format = "@"

    widths = {1: 6, 2: 46, 3: 10, 4: 18, 5: 12, 6: 30, 7: 12, 8: 12, 9: 12, 12: 40, 13: 12,
              14: 20, 15: 24, 16: 24, 19: 24, 31: 16, 33: 30, 34: 30, 37: 24, 38: 24, 39: 24,
              40: 24, 41: 24, 42: 24, 43: 40, 44: 12}
    for column, width in widths.items():
        sheet.column_dimensions[get_column_letter(column)].width = width

    sheet.freeze_panes = "A3"
    return workbook
