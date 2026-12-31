"""评分卡：页面与 JSON 接口（PRD 5.3、6.6）。"""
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
from fastapi import APIRouter, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, Response, StreamingResponse

from .. import auth, config, db, scorecard_importer, web

router = APIRouter()

ELIGIBILITY_VALUES = ["pass", "fail", "clarify", "alternative", "consortium", ""]
DECISION_VALUES = ["go", "caution", "drop", "pending"]
DECISION_OPTIONS = [
    ("go", "建议投标"),
    ("caution", "谨慎投标"),
    ("drop", "放弃投标"),
    ("pending", "待评分"),
]

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
EXCEL_PARSE_ERRORS = (
    ValueError,
    OSError,
    zipfile.BadZipFile,
    openpyxl.utils.exceptions.InvalidFileException,
)


def _save_temp_upload(upload: UploadFile) -> tuple[Path, str]:
    token = secrets.token_hex(16)
    suffix = Path(upload.filename or "").suffix.lower()
    if suffix != ".xlsx":
        raise HTTPException(status_code=415, detail="unsupported_type")
    path = config.tmp_dir() / f"scorecard-{token}.xlsx"
    config.tmp_dir().mkdir(parents=True, exist_ok=True)
    with path.open("wb") as handle:
        shutil.copyfileobj(upload.file, handle)
    return path, token


def _plan_entries(plan: scorecard_importer.ScorecardPlan) -> list[dict]:
    entries: list[dict] = []
    for card in plan.creates:
        entries.append({"action": "create", "card": card})
    for scorecard_id, card in plan.updates:
        entries.append({"action": "update", "card": card, "existing_id": scorecard_id})
    for card in plan.skips:
        entries.append({"action": "skip", "card": card})
    return entries


def compute_total(items: list[dict]) -> float | None:
    scored = [(item["weight"], item["score"]) for item in items if item.get("score") is not None]
    if not scored:
        return None
    return round(sum(weight * score for weight, score in scored), 2)


def decision_of(total: float | None, threshold_go: float, threshold_caution: float) -> str:
    if total is None:
        return "待评分"
    if total > 0 and total >= threshold_go:
        return "建议投标"
    if total >= threshold_caution:
        return "谨慎投标"
    return "放弃投标"


def fetch_items(conn, scorecard_id: int) -> list[dict]:
    rows = conn.execute(
        "SELECT id, sort_order, dimension, weight, score, evidence_ref, tip"
        "  FROM scorecard_items WHERE scorecard_id = ? ORDER BY sort_order",
        (scorecard_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def scorecard_dict(conn, row) -> dict:
    items = fetch_items(conn, row["id"])
    total = compute_total(items)
    return {
        **dict(row),
        "items": items,
        "total": total,
        "decision": decision_of(total, row["threshold_go"], row["threshold_caution"]),
    }


def _default_items() -> list[dict]:
    return [
        {
            "sort_order": index + 1,
            "dimension": name,
            "weight": weight,
            "score": None,
            "evidence_ref": None,
            "tip": tip,
        }
        for index, (name, weight, tip) in enumerate(config.DEFAULT_SCORECARD_ITEMS)
    ]


def _parse_scorecard_form(form) -> tuple[dict, list[dict], dict[str, str]]:
    errors: dict[str, str] = {}
    project_name = (form.get("project_name") or "").strip()
    if not project_name:
        errors["project_name"] = "评估项目名称不能为空"

    bid_id_raw = (form.get("bid_id") or "").strip()
    bid_id = None
    if bid_id_raw:
        try:
            bid_id = int(bid_id_raw)
        except ValueError:
            errors["bid_id"] = "关联台账不合法"

    eligibility = (form.get("eligibility_status") or "").strip()
    if eligibility not in ELIGIBILITY_VALUES:
        errors["eligibility_status"] = "资格判断取值不合法"

    def threshold(name: str, default: float) -> float:
        raw = (form.get(name) or "").strip()
        if not raw:
            return default
        try:
            return float(raw)
        except ValueError:
            errors[name] = "阈值须为数字"
            return default

    threshold_go = threshold("threshold_go", 7.0)
    threshold_caution = threshold("threshold_caution", 5.0)
    if threshold_caution > threshold_go:
        errors["threshold_caution"] = "谨慎投标阈值不能高于建议投标阈值"

    items: list[dict] = []
    weight_sum = 0.0
    for index in range(1, 7):
        dimension = (form.get(f"dimension_{index}") or "").strip() or f"维度{index}"
        weight_raw = (form.get(f"weight_{index}") or "").strip()
        try:
            weight_percent = float(weight_raw) if weight_raw else 0.0
        except ValueError:
            errors[f"weight_{index}"] = "权重须为数字"
            weight_percent = 0.0
        weight_sum += weight_percent
        score_raw = (form.get(f"score_{index}") or "").strip()
        score = None
        if score_raw:
            try:
                score = float(score_raw)
            except ValueError:
                errors[f"score_{index}"] = "得分须为数字"
            else:
                if score < 0 or score > 10:
                    errors[f"score_{index}"] = "得分须在 0 到 10 之间"
        items.append(
            {
                "sort_order": index,
                "dimension": dimension,
                "weight": round(weight_percent / 100, 4),
                "score": score,
                "evidence_ref": (form.get(f"evidence_{index}") or "").strip() or None,
                "tip": (form.get(f"tip_{index}") or "").strip() or None,
            }
        )
    if abs(weight_sum - 100) > 0.01:
        errors["weights"] = f"六项权重合计须为 100%，当前为 {weight_sum:g}%"

    data = {
        "project_name": project_name,
        "bid_id": bid_id,
        "eligibility_status": eligibility,
        "note": (form.get("note") or "").strip() or None,
        "threshold_go": threshold_go,
        "threshold_caution": threshold_caution,
    }
    return data, items, errors


def _save_scorecard(conn, data: dict, items: list[dict], user_id: int, scorecard_id: int | None) -> int:
    ts = db.now_iso()
    if scorecard_id is None:
        cursor = conn.execute(
            "INSERT INTO scorecards(project_name, bid_id, eligibility_status, note, threshold_go,"
            " threshold_caution, created_by, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                data["project_name"], data.get("bid_id"), data.get("eligibility_status") or "",
                data.get("note"), data["threshold_go"], data["threshold_caution"], user_id, ts, ts,
            ),
        )
        scorecard_id = int(cursor.lastrowid)
    else:
        conn.execute(
            "UPDATE scorecards SET project_name = ?, bid_id = ?, eligibility_status = ?, note = ?,"
            " threshold_go = ?, threshold_caution = ?, updated_at = ? WHERE id = ?",
            (
                data["project_name"], data.get("bid_id"), data.get("eligibility_status") or "",
                data.get("note"), data["threshold_go"], data["threshold_caution"], ts, scorecard_id,
            ),
        )
        conn.execute("DELETE FROM scorecard_items WHERE scorecard_id = ?", (scorecard_id,))
    for item in items:
        conn.execute(
            "INSERT INTO scorecard_items(scorecard_id, sort_order, dimension, weight, score, evidence_ref,"
            " tip, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                scorecard_id, item["sort_order"], item["dimension"], item["weight"], item.get("score"),
                item.get("evidence_ref"), item.get("tip"), ts, ts,
            ),
        )
    conn.commit()
    return scorecard_id


def _form_context(request: Request, conn, scorecard: dict | None, items: list[dict], errors: dict,
                  status_code: int = 200, is_new: bool | None = None):
    bids = conn.execute(
        "SELECT id, ledger_seq, project_name, year FROM bids ORDER BY id DESC LIMIT 200"
    ).fetchall()
    files = conn.execute(
        "SELECT original_name FROM files ORDER BY created_at DESC LIMIT 200"
    ).fetchall()
    total = compute_total(items)
    return web.render(
        request,
        "scorecards/form.html",
        {
            "scorecard": scorecard or {},
            "items": items,
            "errors": errors,
            "bids": [dict(row) for row in bids],
            "files": [dict(row) for row in files],
            "total": total,
            "decision": decision_of(
                total,
                (scorecard or {}).get("threshold_go", 7.0),
                (scorecard or {}).get("threshold_caution", 5.0),
            ),
            "can_edit": auth.can_edit(auth.current_user(request)),
            "is_new": (scorecard is None if is_new is None else is_new),
            "eligibility_values": ELIGIBILITY_VALUES,
        },
        status_code=status_code,
        active="scorecards",
    )


# ---------- 页面 ----------
@router.get("/scorecards")
def scorecards_page(request: Request):
    user = auth.current_user(request)
    conn = request.state.db

    q = (request.query_params.get("q") or "").strip()
    eligibility = (request.query_params.get("eligibility") or "").strip()
    decision = (request.query_params.get("decision") or "").strip()
    if eligibility not in ELIGIBILITY_VALUES and eligibility != "none":
        eligibility = ""
    if decision not in DECISION_VALUES:
        decision = ""

    where: list[str] = []
    params: list = []
    if q:
        where.append("project_name LIKE ?")
        params.append(f"%{q}%")
    if eligibility == "none":
        where.append("(eligibility_status IS NULL OR eligibility_status = '')")
    elif eligibility:
        where.append("eligibility_status = ?")
        params.append(eligibility)
    if decision:
        where.append(
            """
            CASE
                WHEN scored_total IS NULL THEN 'pending'
                WHEN scored_total >= threshold_go THEN 'go'
                WHEN scored_total >= threshold_caution THEN 'caution'
                ELSE 'drop'
            END = ?
            """
        )
        params.append(decision)

    source_sql = """
        FROM (
            SELECT s.*, b.ledger_seq AS bid_ledger_seq,
                   (
                       SELECT SUM(si.weight * si.score)
                         FROM scorecard_items si
                        WHERE si.scorecard_id = s.id AND si.score IS NOT NULL
                   ) AS scored_total
              FROM scorecards s
              LEFT JOIN bids b ON b.id = s.bid_id
        ) scorecard_view
    """
    clause = (" WHERE " + " AND ".join(where)) if where else ""

    page, page_size = web.parse_pagination(request)
    total = conn.execute(
        f"SELECT COUNT(*) AS n {source_sql}{clause}", params
    ).fetchone()["n"]
    pager = web.paginate(total, page, page_size)
    rows = conn.execute(
        f"""
        SELECT * {source_sql}{clause}
         ORDER BY updated_at DESC, id DESC
         LIMIT ? OFFSET ?
        """,
        params + [page_size, (pager["page"] - 1) * page_size],
    ).fetchall()
    items = [scorecard_dict(conn, row) for row in rows]

    filters = {"q": q, "eligibility": eligibility, "decision": decision}
    querystring = urlencode({key: value for key, value in filters.items() if value})
    return web.render(
        request,
        "scorecards/list.html",
        {
            "items": items,
            "pager": pager,
            "filters": filters,
            "querystring": querystring,
            "filter_params": filters,
            "eligibility_labels": config.ELIGIBILITY_LABELS,
            "decision_options": DECISION_OPTIONS,
            "can_edit": auth.can_edit(user),
        },
        active="scorecards",
    )


@router.get("/scorecards/new")
def scorecard_new_page(request: Request):
    auth.require_role("admin", "bidder")(request)
    return _form_context(request, request.state.db, None, _default_items(), {})


@router.post("/scorecards/new")
async def scorecard_new_submit(request: Request):
    user = auth.require_role("admin", "bidder")(request)
    conn = request.state.db
    form = await request.form()
    auth.check_csrf(request, form.get("csrf_token"))
    data, items, errors = _parse_scorecard_form(form)
    if errors:
        return _form_context(
            request, conn, {**data, "id": None}, items, errors, status_code=200, is_new=True
        )
    scorecard_id = _save_scorecard(conn, data, items, user["id"], None)
    auth.audit(conn, user["id"], "scorecard_create", "scorecard", scorecard_id,
               json.dumps({"project_name": data["project_name"]}, ensure_ascii=False))
    conn.commit()
    return web.redirect(f"/scorecards/{scorecard_id}?msg=已保存")


# ---------- Excel 多页签导入 ----------
@router.get("/scorecards/import")
def scorecard_import_page(request: Request):
    auth.require_role("admin", "bidder")(request)
    return web.render(request, "scorecards/import.html", {"preview": None}, active="scorecards")


@router.get("/scorecards/import/template")
def scorecard_import_template(request: Request):
    auth.require_role("admin", "bidder")(request)
    workbook = scorecard_importer.template_workbook()
    buffer = io.BytesIO()
    workbook.save(buffer)
    workbook.close()
    return Response(
        content=buffer.getvalue(),
        media_type=XLSX_MIME,
        headers={"Content-Disposition": 'attachment; filename="scorecard-import-template.xlsx"'},
    )


@router.post("/scorecards/import")
async def scorecard_import_preview(request: Request):
    user = auth.require_role("admin", "bidder")(request)
    conn = request.state.db
    form = await request.form()
    auth.check_csrf(request, form.get("csrf_token"))
    upload: UploadFile = form.get("file")
    mode = form.get("mode") or "upsert"
    if mode not in ("upsert", "skip"):
        mode = "upsert"

    if upload is None or not getattr(upload, "filename", ""):
        return web.render(
            request, "scorecards/import.html",
            {"error": "请选择 .xlsx 文件", "preview": None},
            status_code=400, active="scorecards",
        )
    try:
        path, token = _save_temp_upload(upload)
    except HTTPException as exc:
        message = "只接受 .xlsx 文件" if exc.status_code == 415 else "文件保存失败"
        return web.render(
            request, "scorecards/import.html",
            {"error": message, "preview": None},
            status_code=exc.status_code, active="scorecards",
        )

    try:
        parsed = scorecard_importer.parse_workbook(str(path))
        plan = scorecard_importer.plan_import(conn, parsed, mode)
    except EXCEL_PARSE_ERRORS as exc:
        try:
            path.unlink()
        except OSError:
            pass
        return web.render(
            request, "scorecards/import.html",
            {"error": f"文件无法解析：{exc}", "preview": None, "filename": upload.filename},
            status_code=400, active="scorecards",
        )

    return web.render(
        request,
        "scorecards/import.html",
        {
            "preview": plan.summary(),
            "entries": _plan_entries(plan),
            "blockers": plan.blockers,
            "skipped": parsed.skipped,
            "token": token,
            "mode": mode,
            "filename": upload.filename,
        },
        active="scorecards",
    )


@router.post("/scorecards/import/confirm")
async def scorecard_import_confirm(request: Request):
    user = auth.require_role("admin", "bidder")(request)
    conn = request.state.db
    form = await request.form()
    auth.check_csrf(request, form.get("csrf_token"))
    token = re.sub(r"[^a-f0-9]", "", form.get("token") or "")
    mode = form.get("mode") or "upsert"
    if mode not in ("upsert", "skip"):
        mode = "upsert"
    path = config.tmp_dir() / f"scorecard-{token}.xlsx"
    if not token or not path.exists():
        return web.render(
            request, "scorecards/import.html",
            {"error": "上传已过期，请重新上传", "preview": None},
            status_code=400, active="scorecards",
        )

    try:
        parsed = scorecard_importer.parse_workbook(str(path))
        plan = scorecard_importer.plan_import(conn, parsed, mode)
        outcome = scorecard_importer.apply_import(conn, plan, user["id"])
    except EXCEL_PARSE_ERRORS as exc:
        return web.render(
            request, "scorecards/import.html",
            {"error": f"文件无法解析：{exc}", "preview": None},
            status_code=400, active="scorecards",
        )

    auth.audit(
        conn, user["id"], "scorecard_import", "scorecard", None,
        json.dumps({"mode": mode, **outcome["counts"]}, ensure_ascii=False),
    )
    conn.commit()
    try:
        path.unlink()
    except OSError:
        pass

    return web.render(
        request,
        "scorecards/import.html",
        {
            "result": outcome["counts"],
            "failures": outcome["failures"],
            "preview": None,
        },
        active="scorecards",
    )


@router.post("/scorecards/import/confirm/stream")
async def scorecard_import_confirm_stream(request: Request):
    """流式导入评分卡：逐张返回 NDJSON 进度事件。"""
    user = auth.require_role("admin", "bidder")(request)
    form = await request.form()
    auth.check_csrf(request, form.get("csrf_token"))
    token = re.sub(r"[^a-f0-9]", "", form.get("token") or "")
    mode = form.get("mode") or "upsert"
    if mode not in ("upsert", "skip"):
        mode = "upsert"
    path = config.tmp_dir() / f"scorecard-{token}.xlsx"
    if not token or not path.exists():
        return JSONResponse({"message": "上传已过期，请重新上传"}, status_code=400)

    try:
        parsed = scorecard_importer.parse_workbook(str(path))
        plan = scorecard_importer.plan_import(request.state.db, parsed, mode)
    except EXCEL_PARSE_ERRORS as exc:
        return JSONResponse({"message": f"文件无法解析：{exc}"}, status_code=400)

    def event_stream():
        conn = db.connect()
        final_event = None
        try:
            for event in scorecard_importer.iter_import(conn, plan, user["id"]):
                if event["type"] == "done":
                    final_event = event
                yield json.dumps(event, ensure_ascii=False) + "\n"
            counts = (final_event or {}).get("counts", {})
            auth.audit(
                conn, user["id"], "scorecard_import", "scorecard", None,
                json.dumps({"mode": mode, **counts}, ensure_ascii=False),
            )
            conn.commit()
        finally:
            conn.close()
            try:
                path.unlink()
            except OSError:
                pass

    return StreamingResponse(event_stream(), media_type="application/x-ndjson")


@router.get("/scorecards/{scorecard_id}")
def scorecard_detail_page(request: Request, scorecard_id: int):
    auth.current_user(request)
    conn = request.state.db
    row = conn.execute(
        "SELECT s.*, b.ledger_seq AS bid_ledger_seq"
        "  FROM scorecards s LEFT JOIN bids b ON b.id = s.bid_id"
        " WHERE s.id = ?",
        (scorecard_id,),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="not_found")
    return _form_context(request, conn, dict(row), fetch_items(conn, scorecard_id), {})


@router.post("/scorecards/{scorecard_id}")
async def scorecard_update_submit(request: Request, scorecard_id: int):
    user = auth.require_role("admin", "bidder")(request)
    conn = request.state.db
    if not conn.execute("SELECT 1 FROM scorecards WHERE id = ?", (scorecard_id,)).fetchone():
        raise HTTPException(status_code=404, detail="not_found")
    form = await request.form()
    auth.check_csrf(request, form.get("csrf_token"))
    data, items, errors = _parse_scorecard_form(form)
    if errors:
        return _form_context(
            request, conn, {**data, "id": scorecard_id}, items, errors, status_code=200, is_new=False
        )
    _save_scorecard(conn, data, items, user["id"], scorecard_id)
    auth.audit(conn, user["id"], "scorecard_update", "scorecard", scorecard_id, None)
    conn.commit()
    return web.redirect(f"/scorecards/{scorecard_id}?msg=已保存")


@router.post("/scorecards/{scorecard_id}/delete")
async def scorecard_delete_submit(request: Request, scorecard_id: int):
    user = auth.require_role("admin")(request)
    conn = request.state.db
    form = await request.form()
    auth.check_csrf(request, form.get("csrf_token"))
    row = conn.execute(
        "SELECT project_name FROM scorecards WHERE id = ?", (scorecard_id,)
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="not_found")
    conn.execute("DELETE FROM scorecard_items WHERE scorecard_id = ?", (scorecard_id,))
    conn.execute("DELETE FROM scorecards WHERE id = ?", (scorecard_id,))
    auth.audit(
        conn, user["id"], "scorecard_delete", "scorecard", scorecard_id,
        json.dumps({"project_name": row["project_name"]}, ensure_ascii=False),
    )
    conn.commit()
    return web.redirect("/scorecards?msg=评分卡已删除")


# ---------- JSON 接口 ----------
def _validate_payload(payload: dict) -> tuple[dict, list[dict], dict[str, str]]:
    errors: dict[str, str] = {}
    project_name = str(payload.get("project_name") or "").strip()
    if not project_name:
        errors["project_name"] = "评估项目名称不能为空"
    eligibility = payload.get("eligibility_status", "")
    if eligibility not in ELIGIBILITY_VALUES:
        errors["eligibility_status"] = "资格判断取值不合法"
    try:
        threshold_go = float(payload.get("threshold_go", 7))
        threshold_caution = float(payload.get("threshold_caution", 5))
    except (TypeError, ValueError):
        errors["threshold_go"] = "阈值须为数字"
        threshold_go, threshold_caution = 7.0, 5.0
    items_input = payload.get("items") or []
    items: list[dict] = []
    weight_sum = 0.0
    for index, item in enumerate(items_input, start=1):
        try:
            weight = float(item.get("weight"))
        except (TypeError, ValueError):
            errors["weights"] = "权重须为数字"
            weight = 0.0
        weight_sum += weight
        score = item.get("score")
        if score is not None:
            try:
                score = float(score)
            except (TypeError, ValueError):
                errors["score"] = "得分须为数字"
                score = None
            else:
                if score < 0 or score > 10:
                    errors["score"] = "得分须在 0 到 10 之间"
        items.append(
            {
                "sort_order": int(item.get("sort_order") or index),
                "dimension": str(item.get("dimension") or f"维度{index}").strip(),
                "weight": weight,
                "score": score,
                "evidence_ref": item.get("evidence_ref"),
                "tip": item.get("tip"),
            }
        )
    if abs(weight_sum - 1) > 0.0001:
        errors["weights"] = f"六项权重合计须为 1（100%），当前为 {weight_sum:g}"
    data = {
        "project_name": project_name,
        "bid_id": payload.get("bid_id"),
        "eligibility_status": eligibility,
        "note": payload.get("note"),
        "threshold_go": threshold_go,
        "threshold_caution": threshold_caution,
    }
    return data, items, errors


@router.get("/api/scorecards")
def api_scorecards(request: Request):
    auth.current_user(request)
    conn = request.state.db
    rows = conn.execute(
        "SELECT s.*, b.ledger_seq AS bid_ledger_seq"
        "  FROM scorecards s LEFT JOIN bids b ON b.id = s.bid_id"
        " ORDER BY s.updated_at DESC, s.id DESC"
    ).fetchall()
    return {
        "items": [
            {
                "id": row["id"],
                "project_name": row["project_name"],
                "bid_id": row["bid_id"],
                "bid_ledger_seq": row["bid_ledger_seq"],
                "eligibility_status": row["eligibility_status"],
                "total": compute_total(fetch_items(conn, row["id"])),
                "updated_at": row["updated_at"],
            }
            for row in rows
        ]
    }


@router.get("/api/scorecards/{scorecard_id}")
def api_scorecard(request: Request, scorecard_id: int):
    auth.current_user(request)
    conn = request.state.db
    row = conn.execute(
        "SELECT s.*, b.ledger_seq AS bid_ledger_seq"
        "  FROM scorecards s LEFT JOIN bids b ON b.id = s.bid_id"
        " WHERE s.id = ?",
        (scorecard_id,),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="not_found")
    return scorecard_dict(conn, row)


@router.post("/api/scorecards")
async def api_scorecard_create(request: Request):
    user = auth.require_role("admin", "bidder")(request)
    auth.csrf_from_header(request)
    conn = request.state.db
    payload = await request.json()
    data, items, errors = _validate_payload(payload)
    if errors:
        return JSONResponse(status_code=422, content={"error": {"code": "validation_failed", "fields": errors}})
    scorecard_id = _save_scorecard(conn, data, items, user["id"], None)
    auth.audit(conn, user["id"], "scorecard_create", "scorecard", scorecard_id, None)
    conn.commit()
    return JSONResponse(status_code=201, content={"id": scorecard_id})


@router.put("/api/scorecards/{scorecard_id}")
async def api_scorecard_update(request: Request, scorecard_id: int):
    user = auth.require_role("admin", "bidder")(request)
    auth.csrf_from_header(request)
    conn = request.state.db
    if not conn.execute("SELECT 1 FROM scorecards WHERE id = ?", (scorecard_id,)).fetchone():
        raise HTTPException(status_code=404, detail="not_found")
    payload = await request.json()
    data, items, errors = _validate_payload(payload)
    if errors:
        return JSONResponse(status_code=422, content={"error": {"code": "validation_failed", "fields": errors}})
    _save_scorecard(conn, data, items, user["id"], scorecard_id)
    auth.audit(conn, user["id"], "scorecard_update", "scorecard", scorecard_id, None)
    conn.commit()
    return {"ok": True}
