"""台账：页面与 JSON 接口（PRD 6.3–6.5、7.1、第十章）。"""
from __future__ import annotations

import io
import json
import re
import secrets
import shutil
import zipfile
from pathlib import Path
from urllib.parse import urlencode

import openpyxl
from fastapi import APIRouter, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, RedirectResponse, Response, StreamingResponse

from .. import auth, config, db, importer, web

router = APIRouter()

# Excel 上传后可预期的解析类错误：给用户明确提示，而不是 500
EXCEL_PARSE_ERRORS = (
    ValueError,
    OSError,
    zipfile.BadZipFile,
    openpyxl.utils.exceptions.InvalidFileException,
)

TEXT_FIELDS = [
    "industry", "region", "purchaser", "procurement_method", "notice_date", "deadline_date",
    "service_summary", "service_period", "price_formula", "scoring_summary",
    "qualification_summary", "price_note", "lose_reason", "disqualify_reason",
    "customer_feedback", "review_note", "tender_file_path", "bid_file_path",
    "clarification_file_path", "contract_file_path", "notice_url", "result", "data_source",
]
NUMBER_FIELDS = [
    "budget_amount", "control_price", "our_price", "win_price", "tech_score",
    "business_score", "price_score", "total_score", "rank", "actual_cost", "gross_profit",
]
DATE_RE = re.compile(r"^\d{4}(-\d{2}){0,2}$")


def get_db(request: Request):
    return request.state.db


# ---------- 校验 ----------
def _clean(value) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _parse_number(value) -> tuple[float | None, bool]:
    text = _clean(value).replace(",", "").replace("，", "")
    if not text:
        return None, True
    try:
        return float(text), True
    except ValueError:
        return None, False


def validate_bid(raw: dict) -> tuple[dict, dict[str, str]]:
    """把原始输入（表单字符串或 JSON）规范化为 bids 列值，并返回字段错误。"""
    errors: dict[str, str] = {}
    data: dict = {}

    project_name = _clean(raw.get("project_name"))
    if not project_name:
        errors["project_name"] = "项目名称不能为空"
    data["project_name"] = project_name or None

    year_text = _clean(raw.get("year"))
    year = None
    if not year_text:
        errors["year"] = "招标年份不能为空"
    else:
        try:
            year = int(float(year_text.replace("年", "")))
        except ValueError:
            errors["year"] = "招标年份须为整数"
    if year is not None and not (1990 <= year <= 2100):
        errors["year"] = "招标年份超出范围"
    data["year"] = year

    for field in TEXT_FIELDS:
        text = _clean(raw.get(field))
        data[field] = text or None

    for field in ("notice_date", "deadline_date"):
        value = data.get(field)
        if value and not DATE_RE.match(value):
            errors[field] = "日期格式须为 YYYY-MM-DD 或 YYYY-MM"
            data[field] = None

    method = data.get("procurement_method")
    if method and method not in config.PROCUREMENT_METHODS:
        errors["procurement_method"] = "采购方式不在允许范围内"
    result = data.get("result")
    if not result:
        errors["result"] = "请选择是否中标"
    elif result not in config.RESULT_LABELS:
        errors["result"] = "是否中标取值不合法"
    source = data.get("data_source") or "internal"
    if source not in ("public", "internal"):
        errors["data_source"] = "数据来源取值不合法"
    data["data_source"] = source

    for field in NUMBER_FIELDS:
        number, ok = _parse_number(raw.get(field))
        if not ok:
            errors[field] = "须为数字"
        data[field] = number

    if data.get("our_price") is None and not data.get("price_note"):
        errors["price_note"] = "我方报价为空时必须填写报价说明"

    url = data.get("notice_url")
    if url:
        if not re.match(r"^https?://", url, re.I):
            url = "https://" + url
        data["notice_url"] = url

    competitors: list[dict] = []
    if isinstance(raw.get("competitors"), list):
        for index, item in enumerate(raw["competitors"], start=1):
            if not isinstance(item, dict):
                continue
            name = _clean(item.get("name"))
            if not name:
                continue
            price, price_ok = _parse_number(item.get("price"))
            score, score_ok = _parse_number(item.get("score"))
            if not price_ok or not score_ok:
                errors["competitors"] = "对手报价与得分须为数字"
            competitors.append(
                {
                    "sort_order": int(item.get("sort_order") or index),
                    "name": name,
                    "price": price,
                    "score": score,
                }
            )
    else:
        orders = sorted({
            int(match.group(1))
            for key in raw
            if (match := re.match(r"^comp_(?:name|price|score)_(\d+)$", str(key)))
        })
        for order in orders:
            name = _clean(raw.get(f"comp_name_{order}"))
            if not name:
                continue
            price, price_ok = _parse_number(raw.get(f"comp_price_{order}"))
            score, score_ok = _parse_number(raw.get(f"comp_score_{order}"))
            if not price_ok:
                errors[f"comp_price_{order}"] = "对手报价须为数字"
            if not score_ok:
                errors[f"comp_score_{order}"] = "对手得分须为数字"
            competitors.append({"sort_order": order, "name": name, "price": price, "score": score})
    data["_competitors"] = competitors
    return data, errors


def _competitors_of_form(form) -> dict:
    raw = {"project_name": form.get("project_name"), "year": form.get("year")}
    for field in TEXT_FIELDS + NUMBER_FIELDS:
        raw[field] = form.get(field)
    for key, value in form.multi_items():
        if key.startswith("comp_"):
            raw[key] = value
    return raw


def _save_bid(conn, data: dict, competitor_rows: list[dict], user_id: int | None, bid_id: int | None) -> int:
    fields = [key for key in importer.BID_FIELDS if key in data]
    ts = db.now_iso()
    values = {key: data.get(key) for key in fields}
    if bid_id is None:
        ledger_seq = db.next_bid_ledger_seq(conn)
        columns = ["ledger_seq"] + fields + ["created_by", "updated_by", "created_at", "updated_at"]
        payload = [ledger_seq] + [values[key] for key in fields] + [user_id, user_id, ts, ts]
        placeholders = ",".join("?" for _ in columns)
        cursor = conn.execute(f"INSERT INTO bids({', '.join(columns)}) VALUES ({placeholders})", payload)
        bid_id = int(cursor.lastrowid)
    else:
        assignments = ", ".join(f"{key} = ?" for key in fields)
        payload = [values[key] for key in fields] + [user_id, ts, bid_id]
        conn.execute(f"UPDATE bids SET {assignments}, updated_by = ?, updated_at = ? WHERE id = ?", payload)
    conn.execute("DELETE FROM bid_competitors WHERE bid_id = ?", (bid_id,))
    for item in competitor_rows:
        conn.execute(
            "INSERT INTO bid_competitors(bid_id, sort_order, name, price, score, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (bid_id, item["sort_order"], item["name"], item.get("price"), item.get("score"), ts, ts),
        )
    conn.commit()
    return bid_id


def fetch_competitors(conn, bid_id: int) -> list[dict]:
    rows = conn.execute(
        "SELECT sort_order, name, price, score FROM bid_competitors WHERE bid_id = ? ORDER BY sort_order",
        (bid_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def bid_to_dict(conn, row) -> dict:
    item = dict(row)
    item["competitors"] = fetch_competitors(conn, row["id"])
    item["deviation"] = web.deviation(item.get("our_price"), item.get("win_price"))
    return item


def query_bids(conn, *, year=None, result=None, data_source=None, q=None, page=1, page_size=50):
    where: list[str] = []
    params: list = []
    if year:
        where.append("year = ?")
        params.append(int(year))
    if result:
        where.append("result = ?")
        params.append(result)
    if data_source:
        where.append("data_source = ?")
        params.append(data_source)
    if q:
        where.append("(project_name LIKE ? OR purchaser LIKE ?)")
        like = f"%{q}%"
        params.extend([like, like])
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    total = conn.execute(f"SELECT COUNT(*) AS n FROM bids{clause}", params).fetchone()["n"]
    pager = web.paginate(total, page, page_size)
    rows = conn.execute(
        f"SELECT * FROM bids{clause} ORDER BY (notice_date IS NULL OR notice_date = ''), "
        f"notice_date DESC, id DESC LIMIT ? OFFSET ?",
        params + [page_size, (pager["page"] - 1) * page_size],
    ).fetchall()
    return rows, pager


def available_years(conn) -> list[int]:
    rows = conn.execute("SELECT DISTINCT year FROM bids ORDER BY year DESC").fetchall()
    years = [row["year"] for row in rows]
    if web.today_year() not in years:
        years.insert(0, web.today_year())
    return sorted(years, reverse=True)


# ---------- 页面 ----------
@router.get("/bids")
def bids_page(request: Request):
    user = auth.current_user(request)
    conn = get_db(request)
    year = request.query_params.get("year") or None
    result = request.query_params.get("result") or None
    data_source = request.query_params.get("data_source") or None
    q = request.query_params.get("q") or None
    page, page_size = web.parse_pagination(request)
    rows, pager = query_bids(
        conn, year=year, result=result, data_source=data_source, q=q,
        page=page, page_size=page_size,
    )
    items = []
    for row in rows:
        item = dict(row)
        item["deviation"] = web.deviation(item.get("our_price"), item.get("win_price"))
        items.append(item)
    filters = {"year": year or "", "result": result or "", "data_source": data_source or "", "q": q or ""}
    querystring = urlencode({key: value for key, value in filters.items() if value})
    return web.render(
        request,
        "bids/list.html",
        {
            "items": items,
            "pager": pager,
            "filters": filters,
            "years": available_years(conn),
            "querystring": querystring,
            "can_edit": auth.can_edit(user),
            "can_export": auth.can_export(user),
        },
        active="bids",
    )


def _bid_form_context(
    request: Request,
    conn,
    bid: dict | None,
    competitors: list[dict],
    errors: dict,
    status_code: int = 200,
    extra: dict | None = None,
    is_new: bool | None = None,
):
    file_rows = conn.execute(
        "SELECT original_name, doc_type FROM files ORDER BY created_at DESC LIMIT 200"
    ).fetchall()
    comp_rows = list(competitors)
    while len(comp_rows) < 3:
        comp_rows.append({"sort_order": len(comp_rows) + 1, "name": None, "price": None, "score": None})
    context = {
        "bid": bid or {},
        "competitors": comp_rows,
        "errors": errors,
        "files": [dict(row) for row in file_rows],
        "can_edit": auth.can_edit(auth.current_user(request)),
        "is_new": (bid is None if is_new is None else is_new),
    }
    if extra:
        context.update(extra)
    return web.render(
        request,
        "bids/form.html",
        context,
        status_code=status_code,
        active="bids",
    )


@router.get("/bids/new")
def bid_new_page(request: Request):
    user = auth.require_role("admin", "bidder")(request)
    conn = get_db(request)
    return _bid_form_context(request, conn, None, [], {})


@router.post("/bids/new")
async def bid_new_submit(request: Request):
    user = auth.require_role("admin", "bidder")(request)
    conn = get_db(request)
    form = await request.form()
    auth.check_csrf(request, form.get("csrf_token"))
    data, errors = validate_bid(_competitors_of_form(form))
    competitors = data.pop("_competitors", [])
    if errors:
        return _bid_form_context(
            request, conn, data, competitors, errors, status_code=200, is_new=True
        )
    bid_id = _save_bid(conn, data, competitors, user["id"], None)
    auth.audit(conn, user["id"], "bid_create", "bid", bid_id, json.dumps({"project_name": data["project_name"]}, ensure_ascii=False))
    conn.commit()
    return web.redirect(f"/bids/{bid_id}?msg=" + "已保存")


@router.get("/bids/import")
def bid_import_page(request: Request):
    auth.require_role("admin", "bidder")(request)
    return web.render(request, "bids/import.html", {"preview": None}, active="bids")


def _save_temp_upload(upload: UploadFile) -> tuple[Path, str]:
    token = secrets.token_hex(16)
    suffix = Path(upload.filename or "").suffix.lower()
    if suffix != ".xlsx":
        raise HTTPException(status_code=415, detail="unsupported_type")
    path = config.tmp_dir() / f"{token}.xlsx"
    config.tmp_dir().mkdir(parents=True, exist_ok=True)
    with path.open("wb") as handle:
        shutil.copyfileobj(upload.file, handle)
    return path, token


@router.post("/bids/import")
async def bid_import_preview(request: Request):
    user = auth.require_role("admin", "bidder")(request)
    conn = get_db(request)
    form = await request.form()
    auth.check_csrf(request, form.get("csrf_token"))
    upload: UploadFile = form.get("file")
    mode = form.get("mode") or "upsert"
    if upload is None or not getattr(upload, "filename", ""):
        return web.render(request, "bids/import.html", {"error": "请选择 .xlsx 文件"}, status_code=400, active="bids")
    try:
        path, token = _save_temp_upload(upload)
    except HTTPException as exc:
        message = "只接受 .xlsx 文件" if exc.status_code == 415 else "文件保存失败"
        return web.render(request, "bids/import.html", {"error": message}, status_code=exc.status_code, active="bids")
    try:
        parsed = importer.parse_workbook(str(path))
        plan = importer.plan_import(conn, parsed, mode)
    except EXCEL_PARSE_ERRORS as exc:
        try:
            path.unlink()
        except OSError:
            pass
        return web.render(
            request,
            "bids/import.html",
            {"error": f"文件无法解析：{exc}", "filename": upload.filename},
            status_code=400,
            active="bids",
        )
    return web.render(
        request,
        "bids/import.html",
        {
            "preview": plan.summary(),
            "errors": plan.errors,
            "token": token,
            "mode": mode,
            "missing_columns": parsed.missing_columns,
            "filename": upload.filename,
        },
        active="bids",
    )


@router.post("/bids/import/confirm")
async def bid_import_confirm(request: Request):
    user = auth.require_role("admin", "bidder")(request)
    conn = get_db(request)
    form = await request.form()
    auth.check_csrf(request, form.get("csrf_token"))
    token = re.sub(r"[^a-f0-9]", "", form.get("token") or "")
    mode = form.get("mode") or "upsert"
    path = config.tmp_dir() / f"{token}.xlsx"
    if not token or not path.exists():
        return web.render(request, "bids/import.html", {"error": "上传已过期，请重新上传"}, status_code=400, active="bids")
    try:
        parsed = importer.parse_workbook(str(path))
        plan = importer.plan_import(conn, parsed, mode)
    except EXCEL_PARSE_ERRORS as exc:
        return web.render(
            request,
            "bids/import.html",
            {"error": f"文件无法解析：{exc}"},
            status_code=400,
            active="bids",
        )
    outcome = importer.apply_import(conn, plan, user["id"])
    auth.audit(
        conn,
        user["id"],
        "bid_import",
        "bid",
        None,
        json.dumps({"mode": mode, **outcome["counts"]}, ensure_ascii=False),
    )
    conn.commit()
    error_token = None
    if outcome["failures"]:
        error_token = secrets.token_hex(8)
        error_path = config.tmp_dir() / f"errors-{error_token}.csv"
        lines = ["行号,原因"] + [f"{item['row']},\"{item['reason']}\"".replace("\n", " ") for item in outcome["failures"]]
        error_path.write_text("\n".join(lines), encoding="utf-8-sig")
    try:
        path.unlink()
    except OSError:
        pass
    return web.render(
        request,
        "bids/import.html",
        {
            "result": outcome["counts"],
            "failures": outcome["failures"],
            "error_token": error_token,
            "preview": None,
        },
        active="bids",
    )


@router.get("/bids/import/errors/{token}.csv")
def bid_import_errors(request: Request, token: str):
    auth.require_role("admin", "bidder")(request)
    token = re.sub(r"[^a-f0-9]", "", token)
    path = config.tmp_dir() / f"errors-{token}.csv"
    if not path.exists():
        raise HTTPException(status_code=404, detail="not_found")
    return Response(
        content=path.read_bytes(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="import-errors-{token}.csv"'},
    )


@router.post("/bids/import/confirm/stream")
async def bid_import_confirm_stream(request: Request):
    """流式导入：逐行返回 NDJSON 进度事件，供前端进度条实时更新。"""
    user = auth.require_role("admin", "bidder")(request)
    form = await request.form()
    auth.check_csrf(request, form.get("csrf_token"))
    token = re.sub(r"[^a-f0-9]", "", form.get("token") or "")
    mode = form.get("mode") or "upsert"
    if mode not in ("upsert", "skip"):
        mode = "upsert"
    path = config.tmp_dir() / f"{token}.xlsx"
    if not token or not path.exists():
        return JSONResponse({"message": "上传已过期，请重新上传"}, status_code=400)
    try:
        parsed = importer.parse_workbook(str(path))
        plan = importer.plan_import(request.state.db, parsed, mode)
    except EXCEL_PARSE_ERRORS as exc:
        return JSONResponse({"message": f"文件无法解析：{exc}"}, status_code=400)

    def event_stream():
        conn = db.connect()
        final_event = None
        try:
            for event in importer.iter_import(conn, plan, user["id"]):
                if event["type"] == "done":
                    final_event = event
                yield json.dumps(event, ensure_ascii=False) + "\n"
            counts = (final_event or {}).get("counts", {})
            failures = (final_event or {}).get("failures", [])
            error_token = None
            if failures:
                error_token = secrets.token_hex(8)
                error_path = config.tmp_dir() / f"errors-{error_token}.csv"
                lines = ["行号,原因"] + [
                    f"{item['row']},\"{str(item['reason']).replace(chr(10), ' ')}\""
                    for item in failures
                ]
                error_path.write_text("\n".join(lines), encoding="utf-8-sig")
            auth.audit(
                conn, user["id"], "bid_import", "bid", None,
                json.dumps({"mode": mode, **counts}, ensure_ascii=False),
            )
            conn.commit()
            if error_token:
                yield json.dumps({"type": "error_csv", "token": error_token}, ensure_ascii=False) + "\n"
        finally:
            conn.close()
            try:
                path.unlink()
            except OSError:
                pass

    return StreamingResponse(event_stream(), media_type="application/x-ndjson")


@router.get("/bids/{bid_id}")
def bid_detail_page(request: Request, bid_id: int):
    auth.current_user(request)
    conn = get_db(request)
    row = conn.execute("SELECT * FROM bids WHERE id = ?", (bid_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="not_found")
    updater = None
    if row["updated_by"]:
        updater = conn.execute(
            "SELECT display_name FROM users WHERE id = ?", (row["updated_by"],)
        ).fetchone()
    return _bid_form_context(
        request,
        conn,
        dict(row),
        fetch_competitors(conn, bid_id),
        {},
        extra={"updated_by_name": updater["display_name"] if updater else ""},
    )


@router.post("/bids/{bid_id}")
async def bid_update_submit(request: Request, bid_id: int):
    user = auth.require_role("admin", "bidder")(request)
    conn = get_db(request)
    before = conn.execute("SELECT * FROM bids WHERE id = ?", (bid_id,)).fetchone()
    if not before:
        raise HTTPException(status_code=404, detail="not_found")
    form = await request.form()
    auth.check_csrf(request, form.get("csrf_token"))
    data, errors = validate_bid(_competitors_of_form(form))
    competitors = data.pop("_competitors", [])
    if errors:
        return _bid_form_context(
            request, conn, {**dict(before), **data}, competitors, errors, status_code=200
        )
    _save_bid(conn, data, competitors, user["id"], bid_id)
    detail = {
        "before": {"our_price": before["our_price"], "win_price": before["win_price"], "result": before["result"]},
        "after": {"our_price": data.get("our_price"), "win_price": data.get("win_price"), "result": data.get("result")},
    }
    auth.audit(conn, user["id"], "bid_update", "bid", bid_id, json.dumps(detail, ensure_ascii=False))
    conn.commit()
    return web.redirect(f"/bids/{bid_id}?msg=已保存")


@router.post("/bids/{bid_id}/delete")
async def bid_delete_submit(request: Request, bid_id: int):
    user = auth.require_role("admin")(request)
    conn = get_db(request)
    form = await request.form()
    auth.check_csrf(request, form.get("csrf_token"))
    row = conn.execute("SELECT project_name FROM bids WHERE id = ?", (bid_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="not_found")
    conn.execute("DELETE FROM bid_competitors WHERE bid_id = ?", (bid_id,))
    conn.execute("DELETE FROM bids WHERE id = ?", (bid_id,))
    auth.audit(conn, user["id"], "bid_delete", "bid", bid_id, json.dumps({"project_name": row["project_name"]}, ensure_ascii=False))
    conn.commit()
    return web.redirect("/bids?msg=已删除")


# ---------- JSON 接口 ----------
@router.get("/api/bids")
def api_bids(request: Request):
    auth.current_user(request)
    conn = get_db(request)
    year = request.query_params.get("year") or None
    result = request.query_params.get("result") or None
    data_source = request.query_params.get("data_source") or None
    q = request.query_params.get("q") or None
    page = int(request.query_params.get("page") or 1)
    page_size = int(request.query_params.get("page_size") or 50)
    rows, pager = query_bids(conn, year=year, result=result, data_source=data_source, q=q, page=page, page_size=page_size)
    return {
        "total": pager["total"],
        "page": pager["page"],
        "page_size": page_size,
        "items": [bid_to_dict(conn, row) for row in rows],
    }


@router.get("/api/bids/export.xlsx")
def api_bid_export(request: Request):
    user = auth.require_role("admin", "bidder")(request)
    conn = get_db(request)
    rows, _pager = query_bids(
        conn,
        year=request.query_params.get("year") or None,
        result=request.query_params.get("result") or None,
        data_source=request.query_params.get("data_source") or None,
        q=request.query_params.get("q") or None,
        page=1,
        page_size=100000,
    )
    bids = [bid_to_dict(conn, row) for row in rows]
    workbook = importer.export_workbook(bids)
    buffer = io.BytesIO()
    workbook.save(buffer)
    workbook.close()
    auth.audit(conn, user["id"], "bid_export", "bid", None, json.dumps({"count": len(bids)}, ensure_ascii=False))
    conn.commit()
    return Response(
        content=buffer.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="bids-export.xlsx"'},
    )


@router.get("/api/bids/{bid_id}")
def api_bid(request: Request, bid_id: int):
    auth.current_user(request)
    conn = get_db(request)
    row = conn.execute("SELECT * FROM bids WHERE id = ?", (bid_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="not_found")
    return bid_to_dict(conn, row)


def _json_validation(errors: dict) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content={"error": {"code": "validation_failed", "fields": errors}},
    )


@router.post("/api/bids")
async def api_bid_create(request: Request):
    user = auth.require_role("admin", "bidder")(request)
    auth.csrf_from_header(request)
    conn = get_db(request)
    payload = await request.json()
    data, errors = validate_bid(payload)
    if errors:
        return _json_validation(errors)
    competitors = data.pop("_competitors", [])
    bid_id = _save_bid(conn, data, competitors, user["id"], None)
    auth.audit(conn, user["id"], "bid_create", "bid", bid_id, json.dumps({"project_name": data["project_name"]}, ensure_ascii=False))
    conn.commit()
    return JSONResponse(status_code=201, content={"id": bid_id})


@router.put("/api/bids/{bid_id}")
async def api_bid_update(request: Request, bid_id: int):
    user = auth.require_role("admin", "bidder")(request)
    auth.csrf_from_header(request)
    conn = get_db(request)
    if not conn.execute("SELECT 1 FROM bids WHERE id = ?", (bid_id,)).fetchone():
        raise HTTPException(status_code=404, detail="not_found")
    payload = await request.json()
    data, errors = validate_bid(payload)
    if errors:
        return _json_validation(errors)
    competitors = data.pop("_competitors", [])
    _save_bid(conn, data, competitors, user["id"], bid_id)
    auth.audit(conn, user["id"], "bid_update", "bid", bid_id, None)
    conn.commit()
    return {"ok": True}


@router.delete("/api/bids/{bid_id}")
def api_bid_delete(request: Request, bid_id: int):
    user = auth.require_role("admin")(request)
    auth.csrf_from_header(request)
    conn = get_db(request)
    row = conn.execute("SELECT project_name FROM bids WHERE id = ?", (bid_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="not_found")
    conn.execute("DELETE FROM bid_competitors WHERE bid_id = ?", (bid_id,))
    conn.execute("DELETE FROM bids WHERE id = ?", (bid_id,))
    auth.audit(conn, user["id"], "bid_delete", "bid", bid_id, json.dumps({"project_name": row["project_name"]}, ensure_ascii=False))
    conn.commit()
    return {"ok": True}


@router.post("/api/bids/import")
async def api_bid_import(request: Request):
    user = auth.require_role("admin", "bidder")(request)
    auth.csrf_from_header(request)
    conn = get_db(request)
    form = await request.form()
    upload: UploadFile = form.get("file")
    mode = form.get("mode") or "upsert"
    confirm = str(form.get("confirm") or "").lower() in ("1", "true", "yes")
    if upload is None or not getattr(upload, "filename", ""):
        raise HTTPException(status_code=422, detail={"code": "validation_failed", "fields": {"file": "请选择文件"}})
    if Path(upload.filename).suffix.lower() != ".xlsx":
        raise HTTPException(status_code=415, detail="unsupported_type")
    path, _token = _save_temp_upload(upload)
    try:
        parsed = importer.parse_workbook(str(path))
        plan = importer.plan_import(conn, parsed, mode)
        if not confirm:
            return {"preview": True, **plan.summary(), "errors": plan.errors}
        outcome = importer.apply_import(conn, plan, user["id"])
        auth.audit(conn, user["id"], "bid_import", "bid", None,
                   json.dumps({"mode": mode, **outcome["counts"]}, ensure_ascii=False))
        conn.commit()
        return {**outcome["counts"], "errors": outcome["failures"]}
    except EXCEL_PARSE_ERRORS as exc:
        raise HTTPException(status_code=400, detail=f"文件无法解析：{exc}") from exc
    finally:
        try:
            path.unlink()
        except OSError:
            pass

