"""四库页面、JSON API、审核与导出。"""
from __future__ import annotations

import io
import json
import sqlite3

import openpyxl
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response

from .. import auth, component_index, db, kb_registry, web

router = APIRouter()


def fail(status: int, code: str, message: str, fields: dict | None = None):
    from fastapi import HTTPException

    raise HTTPException(status_code=status, detail={"code": code, "message": message, "fields": fields or {}})


def _entity(key: str):
    try:
        return kb_registry.get_entity(key)
    except KeyError:
        fail(404, "not_found", "资料库不存在")


def _csrf_api(request: Request) -> None:
    auth.check_csrf(request, request.headers.get("x-csrf-token"))


async def _payload(request: Request) -> dict:
    if request.headers.get("content-type", "").startswith("application/json"):
        try:
            data = await request.json()
        except Exception:  # noqa: BLE001
            fail(422, "validation_failed", "JSON 请求体不合法")
        return data if isinstance(data, dict) else {}
    form = await request.form()
    auth.check_csrf(request, form.get("csrf_token"))
    return dict(form)


def _get_row(conn, table: str, row_id: int):
    row = conn.execute(f"SELECT * FROM {table} WHERE id = ?", (row_id,)).fetchone()
    if row is None:
        fail(404, "not_found", "记录不存在")
    return row


def _next_component_code(conn) -> str:
    maximum = 0
    rows = conn.execute("SELECT code FROM components WHERE code IS NOT NULL").fetchall()
    for row in rows:
        code = str(row["code"] or "")
        if code.startswith("C") and code[1:].isdigit():
            maximum = max(maximum, int(code[1:]))
    return f"C{maximum + 1:03d}"


def _list_rows(conn, entity_key: str, entity: dict, q: str, status: str, page: int, page_size: int):
    where = []
    params: list = []
    if q:
        terms = [term for term in q.split() if term]
        for term in terms:
            clause = " OR ".join(f"{field} LIKE ?" for field in entity["search"])
            where.append(f"({clause})")
            params.extend([f"%{term}%"] * len(entity["search"]))
    if status and "audit_status" in kb_registry.field_map(entity):
        where.append("audit_status = ?")
        params.append(status)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    total = conn.execute(f"SELECT COUNT(*) AS n FROM {entity['table']}{clause}", params).fetchone()["n"]
    pager = web.paginate(total, page, page_size)
    rows = conn.execute(
        f"SELECT * FROM {entity['table']}{clause} ORDER BY updated_at DESC, id DESC LIMIT ? OFFSET ?",
        [*params, page_size, (pager["page"] - 1) * page_size],
    ).fetchall()
    return [dict(row) for row in rows], pager


def _reference_maps(conn):
    files = {
        row["id"]: row["original_name"]
        for row in conn.execute("SELECT id, original_name FROM files").fetchall()
    }
    bids = {
        row["id"]: f"#{row['ledger_seq'] or row['id']} {row['project_name']}"
        for row in conn.execute("SELECT id, ledger_seq, project_name FROM bids").fetchall()
    }
    return files, bids


# ---------- 页面 ----------
@router.get("/kb")
def kb_index(request: Request):
    auth.current_user(request)
    return RedirectResponse("/kb/persons", status_code=302)


@router.get("/kb/{entity_key}")
def kb_page(request: Request, entity_key: str):
    auth.current_user(request)
    entity_key, entity = _entity(entity_key)
    conn = request.state.db
    q = (request.query_params.get("q") or "").strip()
    status = (request.query_params.get("status") or "").strip()
    page, page_size = web.parse_pagination(request)
    rows, pager = _list_rows(conn, entity_key, entity, q, status, page, page_size)
    files, bids = _reference_maps(conn)
    fields = kb_registry.field_map(entity)
    columns = [fields[name] for name in entity["columns"]]
    for row in rows:
        row["display"] = {
            column["name"]: kb_registry.display_value(
                column, row.get(column["name"]), files, bids
            )
            for column in columns
        }
    status_options = kb_registry.AUDIT_STATUS if entity_key == "components" else []
    return web.render(
        request,
        "kb/list.html",
        {
            "entity_key": entity_key,
            "entity": entity,
            "columns": columns,
            "rows": rows,
            "pager": pager,
            "q": q,
            "status": status,
            "status_options": status_options,
            "can_edit": auth.can_edit(auth.current_user(request)),
        },
        active="kb",
    )


def _form_context(request, conn, entity_key, entity, row, errors=None, status_code=200):
    files, bids = _reference_maps(conn)
    file_options = [{"id": key, "name": value} for key, value in files.items()]
    bid_options = [{"id": key, "name": value} for key, value in bids.items()]
    return web.render(
        request,
        "kb/form.html",
        {
            "entity_key": entity_key,
            "entity": entity,
            "row": row,
            "errors": errors or {},
            "file_options": file_options,
            "bid_options": bid_options,
            "can_edit": auth.can_edit(auth.current_user(request)),
        },
        status_code=status_code,
        active="kb",
    )


@router.get("/kb/{entity_key}/new")
def kb_new_page(request: Request, entity_key: str):
    auth.require_role("admin", "bidder")(request)
    entity_key, entity = _entity(entity_key)
    row = {}
    for field in entity["fields"]:
        if field.get("default") is not None:
            row[field["name"]] = field["default"]
    return _form_context(request, request.state.db, entity_key, entity, row)


@router.get("/kb/{entity_key}/{row_id}/edit")
def kb_edit_page(request: Request, entity_key: str, row_id: int):
    auth.require_role("admin", "bidder")(request)
    entity_key, entity = _entity(entity_key)
    row = dict(_get_row(request.state.db, entity["table"], row_id))
    return _form_context(request, request.state.db, entity_key, entity, row)


@router.post("/kb/{entity_key}/new")
async def kb_create_submit(request: Request, entity_key: str):
    user = auth.require_role("admin", "bidder")(request)
    entity_key, entity = _entity(entity_key)
    form = await request.form()
    auth.check_csrf(request, form.get("csrf_token"))
    values, errors = kb_registry.normalize(entity, dict(form))
    if entity_key == "components" and not values.get("code"):
        values["code"] = _next_component_code(request.state.db)
    if errors:
        return _form_context(request, request.state.db, entity_key, entity, values, errors, 422)
    conn = request.state.db
    now = db.now_iso()
    columns = list(values) + ["created_at", "updated_at"]
    try:
        cursor = conn.execute(
            f"INSERT INTO {entity['table']}({', '.join(columns)}) "
            f"VALUES ({', '.join('?' for _ in columns)})",
            [*values.values(), now, now],
        )
    except sqlite3.IntegrityError as exc:
        conn.rollback()
        return _form_context(
            request, conn, entity_key, entity, values, {"code": "编号或唯一键重复"}, 409
        )
    row_id = int(cursor.lastrowid)
    if entity_key == "components":
        component_index.upsert_component_index(conn, row_id)
    auth.audit(conn, user["id"], "kb_create", entity_key, row_id,
               json.dumps({"name": values.get("name") or values.get("project_name")}, ensure_ascii=False))
    conn.commit()
    return web.redirect(f"/kb/{entity_key}?msg=已创建")


@router.post("/kb/{entity_key}/{row_id}/edit")
async def kb_update_submit(request: Request, entity_key: str, row_id: int):
    user = auth.require_role("admin", "bidder")(request)
    entity_key, entity = _entity(entity_key)
    conn = request.state.db
    old = _get_row(conn, entity["table"], row_id)
    form = await request.form()
    auth.check_csrf(request, form.get("csrf_token"))
    values, errors = kb_registry.normalize(entity, dict(form))
    if errors:
        return _form_context(request, conn, entity_key, entity, {**dict(old), **values}, errors, 422)
    assignments = ", ".join(f"{key} = ?" for key in values)
    try:
        conn.execute(
            f"UPDATE {entity['table']} SET {assignments}, updated_at = ? WHERE id = ?",
            [*values.values(), db.now_iso(), row_id],
        )
    except sqlite3.IntegrityError:
        conn.rollback()
        return _form_context(request, conn, entity_key, entity, {**dict(old), **values},
                             {"code": "编号或唯一键重复"}, 409)
    if entity_key == "components":
        component_index.upsert_component_index(conn, row_id)
    auth.audit(conn, user["id"], "kb_update", entity_key, row_id, None)
    conn.commit()
    return web.redirect(f"/kb/{entity_key}?msg=已保存")


@router.post("/kb/{entity_key}/{row_id}/delete")
def kb_delete_submit(request: Request, entity_key: str, row_id: int):
    user = auth.require_role("admin", "bidder")(request)
    entity_key, entity = _entity(entity_key)
    conn = request.state.db
    _get_row(conn, entity["table"], row_id)
    if entity_key == "components":
        score_count = conn.execute(
            "SELECT COUNT(*) AS n FROM component_scores WHERE component_id = ?", (row_id,)
        ).fetchone()["n"]
        if score_count:
            fail(409, "has_scores", "该组件已有得分历史，只能淘汰")
        component_index.remove_component_index(conn, row_id)
    conn.execute(f"DELETE FROM {entity['table']} WHERE id = ?", (row_id,))
    auth.audit(conn, user["id"], "kb_delete", entity_key, row_id, None)
    conn.commit()
    return web.redirect(f"/kb/{entity_key}?msg=已删除")


@router.post("/kb/components/{row_id}/review")
async def kb_review_submit(request: Request, row_id: int):
    user = auth.require_role("admin", "bidder")(request)
    conn = request.state.db
    row = _get_row(conn, "components", row_id)
    form = await request.form()
    auth.check_csrf(request, form.get("csrf_token"))
    action = form.get("action")
    status = {"approve": "approved", "reject": "rejected", "retire": "retired"}.get(str(action))
    if not status:
        fail(422, "validation_failed", "审核动作不合法")
    values = {}
    for field in ("name", "comp_type", "summary"):
        if form.get(field) is not None:
            values[field] = str(form.get(field)).strip() or None
    assignments = ["audit_status = ?", "updated_at = ?"]
    params: list = [status, db.now_iso()]
    for key, value in values.items():
        assignments.insert(0, f"{key} = ?")
        params.insert(0, value)
    params.append(row_id)
    conn.execute(f"UPDATE components SET {', '.join(assignments)} WHERE id = ?", params)
    component_index.upsert_component_index(conn, row_id)
    auth.audit(conn, user["id"], "component_review", "component", row_id,
               json.dumps({"from": row["audit_status"], "to": status,
                           "note": form.get("note") or ""}, ensure_ascii=False))
    conn.commit()
    return web.redirect("/kb/components?msg=审核已处理")


# ---------- JSON API ----------
@router.get("/api/{entity_key}")
def api_list(request: Request, entity_key: str):
    auth.current_user(request)
    entity_key, entity = _entity(entity_key)
    q = (request.query_params.get("q") or "").strip()
    status = (request.query_params.get("status") or "").strip()
    rows, _ = _list_rows(request.state.db, entity_key, entity, q, status, 1, 500)
    return {"items": rows}


@router.post("/api/{entity_key}")
async def api_create(request: Request, entity_key: str):
    user = auth.require_role("admin", "bidder")(request)
    _csrf_api(request)
    entity_key, entity = _entity(entity_key)
    payload = await _payload(request)
    values, errors = kb_registry.normalize(entity, payload)
    if errors:
        fail(422, "validation_failed", "字段校验失败", errors)
    if entity_key == "components" and not values.get("code"):
        values["code"] = _next_component_code(request.state.db)
    conn = request.state.db
    now = db.now_iso()
    columns = list(values) + ["created_at", "updated_at"]
    try:
        cursor = conn.execute(
            f"INSERT INTO {entity['table']}({', '.join(columns)}) "
            f"VALUES ({', '.join('?' for _ in columns)})",
            [*values.values(), now, now],
        )
    except sqlite3.IntegrityError as exc:
        fail(409, "duplicate", "编号或唯一键重复")
    row_id = int(cursor.lastrowid)
    if entity_key == "components":
        component_index.upsert_component_index(conn, row_id)
    auth.audit(conn, user["id"], "kb_create", entity_key, row_id, None)
    conn.commit()
    return JSONResponse({"id": row_id}, status_code=201)


@router.get("/api/{entity_key}/{row_id}")
def api_get(request: Request, entity_key: str, row_id: str):
    if row_id == "export.xlsx":
        return api_export(request, entity_key)
    auth.current_user(request)
    entity_key, entity = _entity(entity_key)
    if not row_id.isdigit():
        fail(404, "not_found", "记录不存在")
    return dict(_get_row(request.state.db, entity["table"], int(row_id)))


@router.put("/api/{entity_key}/{row_id}")
async def api_update(request: Request, entity_key: str, row_id: int):
    user = auth.require_role("admin", "bidder")(request)
    _csrf_api(request)
    entity_key, entity = _entity(entity_key)
    conn = request.state.db
    _get_row(conn, entity["table"], row_id)
    values, errors = kb_registry.normalize(entity, await _payload(request), partial=True)
    if errors:
        fail(422, "validation_failed", "字段校验失败", errors)
    if not values:
        return {"ok": True}
    assignments = ", ".join(f"{key} = ?" for key in values)
    conn.execute(
        f"UPDATE {entity['table']} SET {assignments}, updated_at = ? WHERE id = ?",
        [*values.values(), db.now_iso(), row_id],
    )
    if entity_key == "components":
        component_index.upsert_component_index(conn, row_id)
    auth.audit(conn, user["id"], "kb_update", entity_key, row_id, None)
    conn.commit()
    return {"ok": True}


@router.delete("/api/{entity_key}/{row_id}")
def api_delete(request: Request, entity_key: str, row_id: int):
    user = auth.require_role("admin", "bidder")(request)
    _csrf_api(request)
    entity_key, entity = _entity(entity_key)
    conn = request.state.db
    _get_row(conn, entity["table"], row_id)
    if entity_key == "components":
        score_count = conn.execute(
            "SELECT COUNT(*) AS n FROM component_scores WHERE component_id = ?", (row_id,)
        ).fetchone()["n"]
        if score_count:
            fail(409, "has_scores", "该组件已有得分历史，只能淘汰")
        component_index.remove_component_index(conn, row_id)
    conn.execute(f"DELETE FROM {entity['table']} WHERE id = ?", (row_id,))
    auth.audit(conn, user["id"], "kb_delete", entity_key, row_id, None)
    conn.commit()
    return {"ok": True}


@router.post("/api/components/{row_id}/review")
async def api_review(request: Request, row_id: int):
    user = auth.require_role("admin", "bidder")(request)
    _csrf_api(request)
    conn = request.state.db
    row = _get_row(conn, "components", row_id)
    payload = await _payload(request)
    status = {"approve": "approved", "reject": "rejected", "retire": "retired"}.get(
        str(payload.get("action"))
    )
    if not status:
        fail(422, "validation_failed", "审核动作不合法")
    for key in ("name", "comp_type", "summary"):
        if key in payload:
            conn.execute(f"UPDATE components SET {key} = ? WHERE id = ?",
                         (str(payload[key] or "").strip() or None, row_id))
    conn.execute("UPDATE components SET audit_status=?, updated_at=? WHERE id=?",
                 (status, db.now_iso(), row_id))
    component_index.upsert_component_index(conn, row_id)
    auth.audit(conn, user["id"], "component_review", "component", row_id,
               json.dumps({"from": row["audit_status"], "to": status}, ensure_ascii=False))
    conn.commit()
    return {"ok": True}


@router.get("/api/{entity_key}/export.xlsx")
def api_export(request: Request, entity_key: str):
    auth.require_role("admin", "bidder")(request)
    entity_key, entity = _entity(entity_key)
    conn = request.state.db
    rows = conn.execute(f"SELECT * FROM {entity['table']} ORDER BY id").fetchall()
    files, bids = _reference_maps(conn)
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = entity["sheet"]
    sheet.append([label for label, _ in entity["excel"]])
    for row in rows:
        data = dict(row)
        output = []
        for _, field_name in entity["excel"]:
            if field_name in ("date_range", "source_file", "source_location"):
                if field_name == "date_range":
                    output.append(" 至 ".join(filter(None, [data.get("start_date"), data.get("end_date")])))
                elif field_name == "source_file":
                    output.append(files.get(data.get("source_file_id"), ""))
                else:
                    output.append(data.get("source_snapshot") or "")
                continue
            field = kb_registry.field_map(entity).get(field_name)
            value = data.get(field_name)
            if field:
                value = kb_registry.display_value(field, value, files, bids)
            output.append(value)
        sheet.append(output)
    buffer = io.BytesIO()
    workbook.save(buffer)
    workbook.close()
    return Response(
        content=buffer.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{entity_key}.xlsx"'},
    )
