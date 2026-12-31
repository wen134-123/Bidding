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


PAGE_SIZE_CHOICES = (10, 20, 50, 100)
DEFAULT_PAGE_SIZE = 20


def page_items(page: int, pages: int) -> list:
    """页码窗口：始终保留首末页，当前页左右各 1 页，None 表示省略号。"""
    if pages <= 7:
        return list(range(1, pages + 1))
    items: list = [1]
    left = max(2, page - 1)
    right = min(pages - 1, page + 1)
    if left > 2:
        items.append(None)
    items.extend(range(left, right + 1))
    if right < pages - 1:
        items.append(None)
    items.append(pages)
    return items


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
        "page_items": page_items(page, pages),
    }


def parse_pagination(request, default: int = DEFAULT_PAGE_SIZE) -> tuple[int, int]:
    """从 query 解析 page/page_size，非法值回退，page_size 限定在可选档位。"""
    try:
        page = int(request.query_params.get("page") or 1)
    except (TypeError, ValueError):
        page = 1
    try:
        page_size = int(request.query_params.get("page_size") or default)
    except (TypeError, ValueError):
        page_size = default
    if page_size not in PAGE_SIZE_CHOICES:
        page_size = default
    return max(1, page), page_size
