"""模板渲染与表单工具。"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

from fastapi import Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from . import config

TEMPLATE_DIR = Path(__file__).resolve().parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATE_DIR))


def _money(value) -> str:
    if value is None or value == "":
        return ""
    try:
        return f"{float(value):,.2f}"
    except (TypeError, ValueError):
        return str(value)


def _pct(value) -> str:
    if value is None or value == "":
        return ""
    try:
        return f"{float(value) * 100:.1f}%"
    except (TypeError, ValueError):
        return str(value)


def _dt_short(value) -> str:
    if not value:
        return ""
    return str(value).replace("T", " ")[:16]


def _num(value) -> str:
    """数字去掉无意义的尾随 0（用于权重展示）。"""
    if value is None or value == "":
        return ""
    try:
        return f"{float(value):g}"
    except (TypeError, ValueError):
        return str(value)


def _filesize(value) -> str:
    try:
        size = float(value)
    except (TypeError, ValueError):
        return ""
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


templates.env.filters["money"] = _money
templates.env.filters["pct"] = _pct
templates.env.filters["dt"] = _dt_short
templates.env.filters["num"] = _num
templates.env.filters["filesize"] = _filesize
templates.env.globals.update(
    RESULT_LABELS=config.RESULT_LABELS,
    DOC_TYPES=config.DOC_TYPES,
    STATUS_LABELS=config.STATUS_LABELS,
    ROLE_LABELS=config.ROLE_LABELS,
    ELIGIBILITY_LABELS=config.ELIGIBILITY_LABELS,
    PROCUREMENT_METHODS=config.PROCUREMENT_METHODS,
    APP_NAME="投标知识库平台",
)


def render(
    request: Request,
    name: str,
    ctx: dict | None = None,
    *,
    status_code: int = 200,
    active: str | None = None,
) -> HTMLResponse:
    user = getattr(request.state, "user", None)
    context = {
        "request": request,
        "user": user,
        "csrf_token": getattr(request.state, "csrf_token", "") or "",
        "active": active,
        "msg": request.query_params.get("msg"),
        "err": request.query_params.get("err"),
    }
    if ctx:
        context.update(ctx)
    return templates.TemplateResponse(request, name, context, status_code=status_code)


def redirect(path: str, status_code: int = 303) -> RedirectResponse:
    return RedirectResponse(path, status_code=status_code)


def deviation(our_price, win_price) -> float | None:
    """报价相对中标价偏差：(our − win) / win，保留一位小数百分比由前端格式化。"""
    if our_price is None or win_price is None:
        return None
    try:
        our = float(our_price)
        win = float(win_price)
    except (TypeError, ValueError):
        return None
    if win <= 0:
        return None
    return (our - win) / win


def today_year() -> int:
    return dt.datetime.now().year


def paginate(total: int, page: int, page_size: int) -> dict:
    pages = max(1, (total + page_size - 1) // page_size)
    page = min(max(1, page), pages)
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": pages,
        "has_prev": page > 1,
        "has_next": page < pages,
    }
