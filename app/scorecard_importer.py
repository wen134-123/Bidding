"""评分卡 Excel 多页签导入。

每个符合「评分卡」版式的工作表创建一张评分卡，版式与台账模板中的评分卡页一致：
- 表头行包含「维度 / 权重 / 得分 / 评估要点 / 证据位置」等列（按列名匹配，允许列序调整）；
- 项目全称位于「评估项目」标签右侧（模板固定为 C13）；
- 决策阈值位于「建议投标 ≥」「谨慎投标 ≥」标签右侧（模板 C15/C16）；
- 资格判断位于「资格判断」标签右侧（模板 C21），中文值映射为系统状态码。

目录、台账、人员库等非评分卡工作表自动忽略；空白评分卡母版跳过。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from . import config, db

# 中文资格判断 → 系统状态码
ELIGIBILITY_MAP = {
    "通过": "pass",
    "满足": "pass",
    "合格": "pass",
    "不满足": "fail",
    "不通过": "fail",
    "不合格": "fail",
    "待澄清": "clarify",
    "需澄清": "clarify",
    "澄清": "clarify",
    "可替代": "alternative",
    "替代": "alternative",
    "可联合体": "consortium",
    "联合体": "consortium",
}

_HEADER_SCAN_ROWS = 10
_LABEL_SCAN_ROWS = 26
_MAX_DIMENSION_ROWS = 12
_DIMENSION_STOP_WORDS = ("合计", "总计", "加权总分", "加权合计")


def _text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _norm(value: Any) -> str:
    text = _text(value) or ""
    return text.replace("（", "(").replace("）", ")").replace(" ", "").replace("　", "")


def _number(value: Any) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(",", "").replace("，", "").replace("%", "")
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


@dataclass
class ParsedScorecard:
    sheet_name: str
    project_name: str | None = None
    threshold_go: float = 7.0
    threshold_caution: float = 5.0
    eligibility: str = ""
    items: list[dict] = field(default_factory=list)
    total: float | None = None
    bid_id: int | None = None
    bid_ledger_seq: int | None = None
    bid_name: str | None = None
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    duplicate_sheets: list[str] = field(default_factory=list)
    blank: bool = False


@dataclass
class SkippedSheet:
    name: str
    reason: str


@dataclass
class ScorecardWorkbook:
    cards: list[ParsedScorecard] = field(default_factory=list)
    skipped: list[SkippedSheet] = field(default_factory=list)


@dataclass
class ScorecardPlan:
    creates: list[ParsedScorecard] = field(default_factory=list)
    updates: list[tuple[int, ParsedScorecard]] = field(default_factory=list)
    skips: list[ParsedScorecard] = field(default_factory=list)
    blockers: list[dict] = field(default_factory=list)

    def summary(self) -> dict:
        return {
            "create": len(self.creates),
            "update": len(self.updates),
            "skip": len(self.skips),
            "error": len(self.blockers),
        }


# ---------- 单元格定位 ----------
def _map_header_columns(sheet, header_row: int) -> dict[str, int]:
    """把表头行的列名映射为 dimension/weight/score/tip/evidence 字段。"""
    columns: dict[str, int] = {}
    for column in range(1, sheet.max_column + 1):
        header = _norm(sheet.cell(row=header_row, column=column).value)
        if not header:
            continue
        field_name = None
        if "维度" in header or "评估项" in header or "评价指标" in header:
            field_name = "dimension"
        elif "权重" in header:
            field_name = "weight"
        elif "证据" in header:
            field_name = "evidence"
        elif "要点" in header or "评估内容" in header or "评分标准" in header or "说明" in header:
            field_name = "tip"
        elif "得分" in header and "加权" not in header:
            field_name = "score"
        if field_name and field_name not in columns:
            columns[field_name] = column
    return columns


def _find_score_table(sheet) -> tuple[int, dict[str, int]] | None:
    """在前若干行中寻找同时包含维度、权重、得分列的表头。"""
    for row_no in range(1, min(sheet.max_row, _HEADER_SCAN_ROWS) + 1):
        columns = _map_header_columns(sheet, row_no)
        if all(key in columns for key in ("dimension", "weight", "score")):
            return row_no, columns
    return None


def _find_label_cell(sheet, keywords: tuple[str, ...], *, max_label_len: int = 14):
    """找到文本包含关键词的标签单元格，返回 (行, 列, 文本)。"""
    for row in range(1, min(sheet.max_row, _LABEL_SCAN_ROWS) + 1):
        for column in range(1, min(sheet.max_column, 6) + 1):
            text = _norm(sheet.cell(row=row, column=column).value)
            if not text or len(text) > max_label_len:
                continue
            if all(keyword in text for keyword in keywords):
                return row, column, text
    return None


def _value_right(sheet, row: int, column: int, *, max_offset: int = 4):
    """取标签右侧第一个非空单元格的值。"""
    for offset in range(1, max_offset + 1):
        target = sheet.cell(row=row, column=column + offset)
        if target.value is not None and str(target.value).strip():
            return target.value
    return None


def _find_text_after_label(sheet, keywords: tuple[str, ...]) -> str | None:
    found = _find_label_cell(sheet, keywords)
    if found is None:
        return None
    value = _value_right(sheet, found[0], found[1])
    return _text(value)


def _find_number_after_label(sheet, keywords: tuple[str, ...]) -> float | None:
    for row in range(1, min(sheet.max_row, _LABEL_SCAN_ROWS) + 1):
        for column in range(1, min(sheet.max_column, 6) + 1):
            text = _norm(sheet.cell(row=row, column=column).value)
            if not text or len(text) > 14 or not all(k in text for k in keywords):
                continue
            for offset in range(1, 5):
                number = _number(sheet.cell(row=row, column=column + offset).value)
                if number is not None:
                    return number
    return None


def _map_eligibility(raw: str | None) -> tuple[str, str | None]:
    if not raw:
        return "", None
    text = raw.strip()
    if text in ELIGIBILITY_MAP:
        return ELIGIBILITY_MAP[text], None
    for keyword, code in ELIGIBILITY_MAP.items():
        if keyword in text:
            return code, None
    return "", f"资格判断「{text}」无法识别，按未判断处理"


# ---------- 解析 ----------
def _parse_sheet(sheet) -> ParsedScorecard | None:
    table = _find_score_table(sheet)
    if table is None:
        return None
    header_row, columns = table
    card = ParsedScorecard(sheet_name=sheet.title)

    card.project_name = _find_text_after_label(sheet, ("评估项目",)) or \
        _find_text_after_label(sheet, ("项目名称",))

    go = _find_number_after_label(sheet, ("建议投标",))
    caution = _find_number_after_label(sheet, ("谨慎投标",))
    if go is not None:
        card.threshold_go = go
    if caution is not None:
        card.threshold_caution = caution
    if card.threshold_caution > card.threshold_go:
        card.warnings.append(
            f"谨慎投标阈值（{card.threshold_caution:g}）高于建议投标阈值"
            f"（{card.threshold_go:g}），请核对"
        )

    eligibility_raw = _find_text_after_label(sheet, ("资格判断",))
    eligibility, eligibility_warning = _map_eligibility(eligibility_raw)
    card.eligibility = eligibility
    if eligibility_warning:
        card.warnings.append(eligibility_warning)

    raw_items: list[dict] = []
    any_score = False
    for row_no in range(header_row + 1, header_row + 1 + _MAX_DIMENSION_ROWS):
        if row_no > sheet.max_row:
            break

        def cell(field_name: str):
            column = columns.get(field_name)
            return sheet.cell(row=row_no, column=column).value if column else None

        dimension = _text(cell("dimension"))
        if dimension and any(word in dimension for word in _DIMENSION_STOP_WORDS):
            break
        if not dimension:
            continue

        weight = _number(cell("weight"))
        score = _number(cell("score"))
        if score is not None:
            any_score = True
            if score < 0 or score > 10:
                card.warnings.append(f"第 {row_no} 行得分 {score:g} 超出 0–10，已置空")
                score = None
        if weight is None:
            card.warnings.append(f"维度「{dimension}」权重为空，按 0 处理")
            weight = 0.0

        raw_items.append(
            {
                "sort_order": len(raw_items) + 1,
                "dimension": dimension,
                "weight_raw": weight,
                "score": score,
                "tip": _text(cell("tip")),
                "evidence_ref": _text(cell("evidence")),
            }
        )

    if not raw_items:
        card.errors.append("未解析到评分维度行（维度表头下方应有 6 个维度）")

    # 权重兼容小数（0.2）与百分数（20）两种填法
    weights = [item["weight_raw"] for item in raw_items]
    percent_mode = any(w > 1.5 for w in weights)
    for item in raw_items:
        weight = item.pop("weight_raw")
        if percent_mode:
            weight = weight / 100.0
        item["weight"] = round(weight, 4)

    weight_sum = sum(item["weight"] for item in raw_items)
    if raw_items and abs(weight_sum - 1) > 0.02:
        shown = weight_sum * 100 if percent_mode else weight_sum
        unit = "%" if percent_mode else ""
        card.warnings.append(f"权重合计为 {shown:g}{unit}，不等于 100%，导入后可在评分卡中调整")

    card.items = raw_items
    scored = [(item["weight"], item["score"]) for item in raw_items if item["score"] is not None]
    card.total = round(sum(w * s for w, s in scored), 2) if scored else None

    if not card.project_name:
        if not any_score and not any(item["evidence_ref"] for item in raw_items):
            card.blank = True
        else:
            card.errors.append("未找到评估项目名称（「评估项目」标签右侧单元格，模板为 C13）")

    return card


def parse_workbook(path: str) -> ScorecardWorkbook:
    workbook = openpyxl.load_workbook(path, data_only=True)
    result = ScorecardWorkbook()
    try:
        for sheet_name in workbook.sheetnames:
            card = _parse_sheet(workbook[sheet_name])
            if card is None:
                result.skipped.append(SkippedSheet(sheet_name, "非评分卡版式（缺少维度/权重/得分表头）"))
            elif card.blank:
                result.skipped.append(SkippedSheet(sheet_name, "空白评分卡（未填项目名称与得分）"))
            else:
                result.cards.append(card)
    finally:
        workbook.close()

    if not result.cards:
        detail = "、".join(f"{s.name}（{s.reason}）" for s in result.skipped[:8]) or "工作簿为空"
        raise ValueError(
            "未在任何工作表中识别到可导入的评分卡。每个评分卡页需包含「维度 / 权重 / 得分」表头，"
            "并在「评估项目」右侧填写项目名称。已检查：" + detail
        )

    # 同一项目名在多个页签出现时（如母版 + 项目页），保留最后一个页签并记录来源
    deduped: list[ParsedScorecard] = []
    index_by_name: dict[str, int] = {}
    for card in result.cards:
        if card.errors or not card.project_name:
            deduped.append(card)
            continue
        key = card.project_name.strip()
        if key in index_by_name:
            previous_index = index_by_name[key]
            previous = deduped[previous_index]
            card.duplicate_sheets = previous.duplicate_sheets + [previous.sheet_name]
            deduped[previous_index] = card
        else:
            index_by_name[key] = len(deduped)
            deduped.append(card)
    result.cards = deduped
    return result


# ---------- 导入计划 ----------
def find_existing_scorecard(conn, project_name: str) -> int | None:
    row = conn.execute(
        "SELECT id FROM scorecards WHERE project_name = ? ORDER BY id DESC LIMIT 1",
        (project_name,),
    ).fetchone()
    return row["id"] if row else None


def match_bid(conn, project_name: str) -> tuple[int | None, str | None]:
    row = conn.execute(
        "SELECT id, project_name FROM bids WHERE project_name = ? ORDER BY id DESC LIMIT 1",
        (project_name,),
    ).fetchone()
    if row:
        return row["id"], row["project_name"]
    return None, None


def plan_import(conn, parsed: ScorecardWorkbook, mode: str = "upsert") -> ScorecardPlan:
    plan = ScorecardPlan()
    for card in parsed.cards:
        if card.errors:
            plan.blockers.append(
                {
                    "sheet": card.sheet_name,
                    "project": card.project_name or "（未命名）",
                    "reason": "；".join(card.errors),
                }
            )
            continue

        if card.duplicate_sheets:
            card.warnings.append(
                "与页签「" + "」「".join(card.duplicate_sheets) + "」项目同名，已按本页签导入"
            )

        card.bid_id, card.bid_name = match_bid(conn, card.project_name)
        if card.bid_id is not None:
            bid = conn.execute(
                "SELECT ledger_seq FROM bids WHERE id = ?", (card.bid_id,)
            ).fetchone()
            card.bid_ledger_seq = bid["ledger_seq"] if bid else None
        existing_id = find_existing_scorecard(conn, card.project_name)
        if existing_id is None:
            plan.creates.append(card)
        elif mode == "skip":
            plan.skips.append(card)
        else:
            plan.updates.append((existing_id, card))
    return plan


# ---------- 写入 ----------
def _save_scorecard(conn, card: ParsedScorecard, user_id: int | None,
                    scorecard_id: int | None) -> int:
    ts = db.now_iso()
    if scorecard_id is None:
        cursor = conn.execute(
            "INSERT INTO scorecards(project_name, bid_id, eligibility_status, note,"
            " threshold_go, threshold_caution, created_by, created_at, updated_at)"
            " VALUES (?, ?, ?, NULL, ?, ?, ?, ?, ?)",
            (
                card.project_name,
                card.bid_id,
                card.eligibility or "",
                card.threshold_go,
                card.threshold_caution,
                user_id,
                ts,
                ts,
            ),
        )
        scorecard_id = int(cursor.lastrowid)
    else:
        conn.execute(
            "UPDATE scorecards SET project_name = ?, bid_id = ?, eligibility_status = ?,"
            " threshold_go = ?, threshold_caution = ?, updated_at = ? WHERE id = ?",
            (
                card.project_name,
                card.bid_id,
                card.eligibility or "",
                card.threshold_go,
                card.threshold_caution,
                ts,
                scorecard_id,
            ),
        )
        conn.execute("DELETE FROM scorecard_items WHERE scorecard_id = ?", (scorecard_id,))

    for item in card.items:
        conn.execute(
            "INSERT INTO scorecard_items(scorecard_id, sort_order, dimension, weight, score,"
            " evidence_ref, tip, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                scorecard_id,
                item["sort_order"],
                item["dimension"],
                item["weight"],
                item.get("score"),
                item.get("evidence_ref"),
                item.get("tip"),
                ts,
                ts,
            ),
        )
    return scorecard_id


def iter_import(conn, plan: ScorecardPlan, user_id: int | None):
    """逐张评分卡写入并产出进度事件。"""
    counts = {
        "created": 0,
        "updated": 0,
        "skipped": len(plan.skips),
        "failed": 0,
    }
    failures: list[dict] = []
    total = len(plan.creates) + len(plan.updates)
    done = 0
    yield {"type": "start", "total": total, "counts": dict(counts)}

    for card in plan.creates:
        action = "created"
        try:
            _save_scorecard(conn, card, user_id, None)
            conn.commit()
            counts["created"] += 1
        except Exception as exc:  # noqa: BLE001 - 单张失败不影响其他页签
            conn.rollback()
            action = "failed"
            counts["failed"] += 1
            failures.append({"sheet": card.sheet_name, "project": card.project_name, "reason": str(exc)})
        done += 1
        yield {
            "type": "progress", "done": done, "total": total,
            "sheet": card.sheet_name, "project": card.project_name,
            "action": action, "counts": dict(counts),
        }

    for scorecard_id, card in plan.updates:
        action = "updated"
        try:
            _save_scorecard(conn, card, user_id, scorecard_id)
            conn.commit()
            counts["updated"] += 1
        except Exception as exc:  # noqa: BLE001
            conn.rollback()
            action = "failed"
            counts["failed"] += 1
            failures.append({"sheet": card.sheet_name, "project": card.project_name, "reason": str(exc)})
        done += 1
        yield {
            "type": "progress", "done": done, "total": total,
            "sheet": card.sheet_name, "project": card.project_name,
            "action": action, "counts": dict(counts),
        }

    yield {"type": "done", "counts": counts, "failures": failures}


def apply_import(conn, plan: ScorecardPlan, user_id: int | None) -> dict:
    outcome = {"counts": {"created": 0, "updated": 0, "skipped": 0, "failed": 0}, "failures": []}
    for event in iter_import(conn, plan, user_id):
        if event["type"] == "done":
            outcome = {"counts": event["counts"], "failures": event["failures"]}
    return outcome


# ---------- 导入模板 ----------
def template_workbook() -> openpyxl.Workbook:
    """生成单页评分卡导入模板，版式与台账模板评分卡页一致。"""
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "评分卡"

    bold = Font(bold=True)
    title_font = Font(bold=True, size=14)
    header_fill = PatternFill("solid", fgColor="DDEBF7")
    section_fill = PatternFill("solid", fgColor="BDD7EE")
    thin = Side(style="thin", color="BFBFBF")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    sheet["B1"] = "投标竞争力评分卡"
    sheet["B1"].font = title_font
    sheet["B2"] = ("每个工作表填写一张评分卡，可复制本页批量新增；权重支持小数（0.2）或百分数（20），"
                   "得分 0–10 分，项目名称请填在 C13。")
    sheet["B2"].font = Font(size=10, color="666666")
    sheet.merge_cells("B2:G2")
    sheet["B2"].alignment = Alignment(wrap_text=True, vertical="top")
    sheet.row_dimensions[2].height = 30

    headers = ["维度", "权重", "得分(0-10)", "加权得分", "评估要点", "证据位置（文件 + 页码）"]
    for column, value in enumerate(headers, start=2):
        cell = sheet.cell(row=4, column=column, value=value)
        cell.font = bold
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = border

    for index, (name, weight, tip) in enumerate(config.DEFAULT_SCORECARD_ITEMS):
        row = 5 + index
        sheet.cell(row=row, column=2, value=name).border = border
        weight_cell = sheet.cell(row=row, column=3, value=weight)
        weight_cell.number_format = "0%"
        weight_cell.border = border
        score_cell = sheet.cell(row=row, column=4)
        score_cell.border = border
        weighted = sheet.cell(row=row, column=5, value=f"=IF(D{row}=\"\",\"\",C{row}*D{row})")
        weighted.number_format = "0.00"
        weighted.border = border
        tip_cell = sheet.cell(row=row, column=6, value=tip)
        tip_cell.alignment = Alignment(wrap_text=True, vertical="top")
        tip_cell.border = border
        evidence = sheet.cell(row=row, column=7)
        evidence.alignment = Alignment(wrap_text=True, vertical="top")
        evidence.border = border

    sheet["B11"] = "合计"
    sheet["B11"].font = bold
    sheet["C11"] = "=SUM(C5:C10)"
    sheet["C11"].number_format = "0%"
    sheet["E11"] = "=SUM(E5:E10)"
    sheet["E11"].number_format = "0.00"

    sheet["B13"] = "评估项目"
    sheet["B13"].font = bold
    sheet["C13"] = "（请填写项目全称，需与台账项目名称一致以便自动关联）"
    sheet["C13"].font = Font(color="999999")

    sheet["B14"] = "决策阈值（可修改）"
    sheet["B14"].font = bold
    sheet["B15"] = "建议投标 ≥"
    sheet["C15"] = 7
    sheet["B16"] = "谨慎投标 ≥"
    sheet["C16"] = 5
    sheet["B17"] = "低于该值为放弃"

    sheet["B20"] = "资格符合性（先于评分卡判断）"
    sheet["B20"].font = bold
    sheet["B21"] = "资格判断"
    sheet["B21"].font = bold
    sheet["C21"] = "通过"
    validation = DataValidation(
        type="list",
        formula1='"通过,不满足,待澄清,可替代,可联合体"',
        allow_blank=True,
    )
    sheet.add_data_validation(validation)
    validation.add(sheet["C21"])
    sheet["B22"] = "备注：资格判断为「不满足」时，评分卡结果仅供参考，原则上不建议投标。"
    sheet["B22"].font = Font(size=10, color="666666")

    widths = {"A": 3, "B": 26, "C": 10, "D": 12, "E": 12, "F": 42, "G": 46}
    for column, width in widths.items():
        sheet.column_dimensions[column].width = width
    for row in range(5, 11):
        sheet.row_dimensions[row].height = 42

    return workbook
