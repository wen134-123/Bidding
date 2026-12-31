"""四库字段、Excel 表头与校验规则的唯一注册表。"""
from __future__ import annotations

import datetime as dt
import re
from typing import Any

from . import config


def f(name: str, label: str, kind: str = "text", **kwargs):
    return {"name": name, "label": label, "kind": kind, **kwargs}


EMPLOYMENT = [("active", "在职"), ("left", "离职"), ("leave", "休假")]
ACCEPTANCE = [("accepted", "已验收"), ("ongoing", "进行中"), ("pending", "待验收")]
SHOWABLE = [(1, "是"), (0, "否")]
AUDIT_STATUS = [("pending", "待审核"), ("approved", "已通过"), ("rejected", "已退回"), ("retired", "已淘汰")]

ENTITIES = {
    "persons": {
        "title": "人员资质库",
        "sheet": "人员资质库",
        "table": "persons",
        "icon": "users",
        "search": ["name", "certificate_name", "certificate_no", "professional_title", "expertise"],
        "columns": ["name", "title", "employment", "certificate_name", "certificate_no",
                    "certificate_valid_until", "availability", "scan_file_id"],
        "fields": [
            f("name", "姓名", required=True),
            f("title", "岗位"),
            f("grade", "职级"),
            f("employment", "在职状态", "select", options=EMPLOYMENT),
            f("availability", "可投入时间"),
            f("education", "学历"),
            f("professional_title", "职称"),
            f("certificate_name", "证书名称"),
            f("certificate_no", "证书编号"),
            f("certificate_valid_until", "证书有效期", "date"),
            f("expertise", "擅长领域", "textarea"),
            f("projects_roles", "参与项目与角色", "textarea"),
            f("labor_relation", "社保与劳动关系"),
            f("occupancy", "是否被占用", "textarea"),
            f("secrecy", "保密等级"),
            f("scan_file_id", "证书扫描件", "file"),
            f("scan_page_no", "扫描件页码", "integer"),
        ],
        "excel": [
            ("姓名", "name"), ("岗位", "title"), ("职级", "grade"),
            ("在职状态", "employment"), ("可投入时间", "availability"), ("学历", "education"),
            ("职称", "professional_title"), ("证书名称", "certificate_name"),
            ("证书编号", "certificate_no"), ("证书有效期", "certificate_valid_until"),
            ("擅长领域", "expertise"), ("参与项目与角色", "projects_roles"),
            ("社保与劳动关系", "labor_relation"), ("是否被占用", "occupancy"),
            ("保密等级", "secrecy"), ("证书扫描件路径", "scan_file_id"),
        ],
    },
    "performances": {
        "title": "业绩库",
        "sheet": "业绩库",
        "table": "performances",
        "icon": "briefcase",
        "search": ["project_name", "customer", "service_summary"],
        "columns": ["project_name", "customer", "amount", "start_date", "end_date",
                    "acceptance", "showable", "bid_id"],
        "fields": [
            f("project_name", "项目名称", required=True, wide=True),
            f("bid_id", "关联台账", "bid"),
            f("customer", "客户名称"),
            f("amount", "合同金额（元）", "number"),
            f("service_summary", "服务内容", "textarea"),
            f("start_date", "开始时间", "date"),
            f("end_date", "结束时间", "date"),
            f("acceptance", "验收情况", "select", options=ACCEPTANCE),
            f("showable", "是否可对外展示", "select", options=SHOWABLE, default=1),
            f("contract_file_id", "合同扫描件", "file"),
            f("contract_pages", "合同页码/位置"),
            f("acceptance_file_id", "验收材料", "file"),
            f("acceptance_pages", "验收材料页码/位置"),
        ],
        "excel": [
            ("项目名称", "project_name"), ("客户名称", "customer"),
            ("合同金额(元)", "amount"), ("服务内容", "service_summary"),
            ("起止时间", "date_range"), ("验收情况", "acceptance"),
            ("是否可对外展示", "showable"), ("合同扫描件路径", "contract_file_id"),
            ("验收材料路径", "acceptance_file_id"), ("关联台账序号", "bid_id"),
        ],
    },
    "components": {
        "title": "方案组件库",
        "sheet": "方案组件库",
        "table": "components",
        "icon": "layers",
        "search": ["code", "name", "comp_type", "summary", "source_project"],
        "columns": ["code", "name", "comp_type", "audit_status", "version", "owner",
                    "historical_score", "source_project"],
        "fields": [
            f("code", "组件编号", placeholder="留空自动生成"),
            f("comp_type", "组件类型"),
            f("name", "组件名称", required=True),
            f("industry", "适用行业"),
            f("customer_type", "适用客户类型"),
            f("version", "版本"),
            f("owner", "负责人"),
            f("audit_status", "审核状态", "select", options=AUDIT_STATUS, default="pending"),
            f("secrecy", "保密等级"),
            f("summary", "内容摘要", "textarea", wide=True),
            f("source_project", "来源项目"),
            f("historical_score", "历史得分（0–10）", "number", readonly=True),
        ],
        "excel": [
            ("组件编号", "code"), ("组件类型", "comp_type"), ("组件名称", "name"),
            ("适用行业", "industry"), ("适用客户类型", "customer_type"), ("版本", "version"),
            ("负责人", "owner"), ("审核状态", "audit_status"), ("保密等级", "secrecy"),
            ("内容摘要", "summary"), ("文件路径", "source_file"),
            ("来源项目", "source_project"), ("来源文件位置", "source_location"),
            ("历史得分", "historical_score"),
        ],
    },
    "cost-items": {
        "title": "报价成本库",
        "sheet": "报价成本库",
        "table": "cost_items",
        "icon": "calculator",
        "search": ["category", "item", "note", "data_source"],
        "columns": ["category", "item", "value", "unit", "note", "data_source", "updated_on"],
        "fields": [
            f("category", "类别", required=True),
            f("item", "项目", required=True),
            f("value", "数值", "number"),
            f("unit", "单位"),
            f("note", "适用说明", "textarea"),
            f("data_source", "数据来源"),
            f("updated_on", "更新日期", "date"),
        ],
        "excel": [
            ("类别", "category"), ("项目", "item"), ("数值", "value"), ("单位", "unit"),
            ("适用说明", "note"), ("数据来源", "data_source"), ("更新日期", "updated_on"),
        ],
    },
}

ENTITY_ALIASES = {"cost_items": "cost-items"}

STATUS_MAP = {
    "employment": {"在职": "active", "离职": "left", "休假": "leave"},
    "acceptance": {"已验收": "accepted", "进行中": "ongoing", "待验收": "pending"},
    "showable": {"是": 1, "否": 0, "1": 1, "0": 0},
    "audit_status": {"待审核": "pending", "已通过": "approved", "已退回": "rejected",
                     "已淘汰": "retired", "通过": "approved", "退回": "rejected", "淘汰": "retired"},
}


def get_entity(key: str) -> tuple[str, dict]:
    key = ENTITY_ALIASES.get(key, key)
    if key not in ENTITIES:
        raise KeyError(key)
    return key, ENTITIES[key]


def field_map(entity: dict) -> dict[str, dict]:
    return {item["name"]: item for item in entity["fields"]}


def display_value(field: dict, value, files=None, bids=None) -> str:
    if value is None or value == "":
        return ""
    if field["kind"] == "select":
        for candidate, label in field.get("options", []):
            if value == candidate or str(value) == str(candidate):
                return label
    if field["kind"] == "file" and files:
        return files.get(int(value), f"文件 #{value}") if str(value).isdigit() else str(value)
    if field["kind"] == "bid" and bids:
        return bids.get(int(value), f"台账 #{value}") if str(value).isdigit() else str(value)
    if field["kind"] == "number":
        try:
            number = float(value)
            return f"{number:g}"
        except (TypeError, ValueError):
            return str(value)
    return str(value)


def _text(value) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _number(value):
    text = _text(value).replace(",", "").replace("，", "").replace("元", "").strip()
    if not text:
        return None, True
    try:
        return float(text), True
    except ValueError:
        return None, False


def _date(value):
    if value is None or value == "":
        return None, True
    if isinstance(value, (dt.date, dt.datetime)):
        return value.strftime("%Y-%m-%d"), True
    text = _text(value).replace("年", "-").replace("月", "-").replace("日", "")
    text = text.replace("/", "-").replace(".", "-").rstrip("-")
    match = re.match(r"^(\d{4})(?:-(\d{1,2}))?(?:-(\d{1,2}))?$", text)
    if not match:
        return None, False
    year, month, day = match.groups()
    if month is None:
        return year, True
    if day is None:
        return f"{year}-{int(month):02d}", True
    return f"{year}-{int(month):02d}-{int(day):02d}", True


def normalize(entity: dict, raw: dict[str, Any], *, partial: bool = False):
    values: dict[str, Any] = {}
    errors: dict[str, str] = {}
    for field in entity["fields"]:
        name = field["name"]
        if name not in raw:
            if not partial and field.get("default") is not None:
                values[name] = field["default"]
            continue
        if field.get("readonly") and name != "historical_score":
            continue
        value = raw.get(name)
        kind = field["kind"]
        if kind in ("number", "integer"):
            number, ok = _number(value)
            if not ok:
                errors[name] = "须为数字"
                continue
            if number is not None and kind == "integer":
                number = int(number)
            values[name] = number
        elif kind == "date":
            parsed, ok = _date(value)
            if not ok:
                errors[name] = "日期须为 YYYY-MM-DD 或 YYYY-MM"
                continue
            values[name] = parsed
        elif kind in ("file", "bid"):
            text = _text(value)
            if not text:
                values[name] = None
            else:
                try:
                    values[name] = int(float(text))
                except ValueError:
                    errors[name] = "关联记录不合法"
        elif kind == "select":
            text = _text(value)
            if not text:
                values[name] = None
                continue
            text = STATUS_MAP.get(name, {}).get(text, text)
            allowed = {candidate for candidate, _ in field.get("options", [])}
            if name == "showable":
                try:
                    text = int(text)
                except ValueError:
                    pass
            if text not in allowed and str(text) not in {str(item) for item in allowed}:
                errors[name] = "取值不合法"
                continue
            if name == "showable":
                text = int(text)
            values[name] = text
        else:
            values[name] = _text(value) or None

    if not partial:
        for field in entity["fields"]:
            if field.get("required") and not values.get(field["name"]):
                errors[field["name"]] = f"{field['label']}不能为空"
    if name := values.get("historical_score"):
        if name < 0 or name > 10:
            errors["historical_score"] = "历史得分须在 0 到 10 之间"
    return values, errors


def update_keys(entity_key: str, row: dict) -> list[tuple[str, Any]]:
    if entity_key == "persons":
        if row.get("certificate_no"):
            return [("name", row.get("name")), ("certificate_no", row.get("certificate_no"))]
        if row.get("certificate_name"):
            return [("name", row.get("name")), ("certificate_name", row.get("certificate_name"))]
        return [("name", row.get("name")), ("title", row.get("title"))]
    if entity_key == "performances":
        return [("project_name", row.get("project_name"))]
    if entity_key == "components":
        return [("code", row.get("code"))]
    return [("category", row.get("category")), ("item", row.get("item"))]


def status_badge(field_name: str, value) -> str:
    if field_name == "audit_status":
        return config.COMPONENT_STATUS_LABELS.get(value, value or "")
    if field_name == "employment":
        return dict(EMPLOYMENT).get(value, value or "")
    if field_name == "acceptance":
        return dict(ACCEPTANCE).get(value, value or "")
    if field_name == "showable":
        return "是" if value == 1 else "否"
    return str(value or "")
