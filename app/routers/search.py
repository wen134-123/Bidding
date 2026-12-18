"""检索页与 JSON 接口（PRD 6.9、7.1）。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from .. import auth, config, search, web
from urllib.parse import urlencode

router = APIRouter()


def _filters(request: Request) -> tuple[list[str], str | None, bool]:
    doc_types: list[str] = []
    for raw in request.query_params.getlist("doc_type"):
        doc_types.extend(item.strip() for item in raw.split(",") if item.strip())
    year = request.query_params.get("year") or None
    include_evidence = request.query_params.get("include_evidence") in ("1", "true", "on")
    return doc_types, year, include_evidence


@router.get("/search")
def search_page(request: Request):
    auth.current_user(request)
    conn = request.state.db
    query = (request.query_params.get("q") or "").strip()
    doc_types, year, include_evidence = _filters(request)
    result = {"mode": "keyword", "items": []}
    error = None
    try:
        page = max(1, int(request.query_params.get("page") or 1))
    except ValueError:
        page = 1
    if query:
        if len(query) < 2:
            error = "关键词至少 2 个字"
        elif len(query) > 200:
            error = "关键词最长 200 字"
        else:
            result = search.run_search(
                conn, query, doc_types=doc_types, year=year,
                include_evidence=include_evidence, k=20, offset=(page - 1) * 20,
            )
    years = {
        row["y"]
        for row in conn.execute(
            "SELECT DISTINCT substr(created_at, 1, 4) AS y FROM files WHERE created_at IS NOT NULL"
        ).fetchall()
    }
    total = int(result.get("total") or 0)
    pager = web.paginate(total, page, 20)
    params = [("q", query)] if query else []
    params.extend(("doc_type", item) for item in doc_types)
    if year:
        params.append(("year", year))
    if include_evidence:
        params.append(("include_evidence", "1"))
    querystring = urlencode(params)
    return web.render(
        request,
        "search.html",
        {
            "query": query,
            "doc_types": doc_types,
            "year": year or "",
            "include_evidence": include_evidence,
            "result": result,
            "error": error,
            "pager": pager,
            "querystring": querystring,
            "years": sorted(years, reverse=True),
            "doc_type_options": config.DOC_TYPES,
        },
        active="search",
    )


@router.get("/api/search")
def api_search(request: Request):
    auth.current_user(request)
    conn = request.state.db
    query = (request.query_params.get("q") or "").strip()
    if not query:
        raise HTTPException(
            status_code=422,
            detail={"code": "validation_failed", "fields": {"q": "关键词不能为空"}},
        )
    if len(query) < 2 or len(query) > 200:
        raise HTTPException(
            status_code=422,
            detail={"code": "validation_failed", "fields": {"q": "关键词长度须为 2 至 200 字"}},
        )
    doc_types, year, include_evidence = _filters(request)
    try:
        k = int(request.query_params.get("k") or 20)
    except ValueError:
        k = 20
    k = max(1, min(k, 50))
    return search.run_search(
        conn, query, doc_types=doc_types, year=year, include_evidence=include_evidence, k=k
    )
