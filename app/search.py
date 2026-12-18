"""混合检索：关键词（FTS5 + jieba）与向量（sqlite-vec）按倒数排名融合（PRD 第九章）。"""
from __future__ import annotations

import html
import re

from . import config
from .processing import classifier, embedder


def _fts_query(tokens: list[str], operator: str) -> str:
    quoted = []
    for token in tokens:
        cleaned = token.replace('"', "").strip()
        if cleaned:
            quoted.append(f'"{cleaned}"')
    return f" {operator} ".join(quoted)


def _filters(doc_types: list[str], year: str | None, include_evidence: bool) -> tuple[str, list]:
    clauses = ["c.dup_of IS NULL"]
    params: list = []
    if not include_evidence:
        clauses.append("c.category = 'content'")
    if doc_types:
        clauses.append(f"f.doc_type IN ({','.join('?' for _ in doc_types)})")
        params.extend(doc_types)
    if year:
        clauses.append("substr(f.created_at, 1, 4) = ?")
        params.append(str(year))
    return " AND ".join(clauses), params


def keyword_search(conn, query: str, doc_types: list[str], year: str | None,
                   include_evidence: bool, limit: int = 50) -> list[dict]:
    tokens = classifier.query_tokens(query)
    if not tokens:
        return []
    where, params = _filters(doc_types, year, include_evidence)
    base = f"""
        SELECT c.id AS chunk_id, bm25(file_chunks_fts) AS rank_score
          FROM file_chunks_fts
          JOIN file_chunks c ON c.id = file_chunks_fts.rowid
          JOIN files f ON f.id = c.file_id
         WHERE file_chunks_fts MATCH ? AND {where}
         ORDER BY rank_score
         LIMIT ?
    """
    for operator in ("AND", "OR"):
        fts_query = _fts_query(tokens, operator)
        if not fts_query:
            return []
        rows = conn.execute(base, [fts_query, *params, limit]).fetchall()
        if rows:
            return [dict(row) for row in rows]
    return []


def vector_search(conn, query: str, doc_types: list[str], year: str | None,
                  include_evidence: bool, limit: int = 50) -> list[dict] | None:
    """返回 None 表示嵌入服务不可用（检索降级为关键词模式）。"""
    try:
        vector = embedder.embed_texts([query])[0]
    except Exception:  # noqa: BLE001 - 嵌入不可用一律降级
        return None
    rows = conn.execute(
        """
        SELECT v.chunk_id AS chunk_id, v.distance AS distance
          FROM vec_chunks v
          JOIN file_chunks c ON c.id = v.chunk_id
          JOIN files f ON f.id = c.file_id
         WHERE v.embedding MATCH ? AND k = 200
         ORDER BY v.distance
        """,
        (embedder.to_blob(vector),),
    ).fetchall()
    where, params = _filters(doc_types, year, include_evidence)
    allowed: set[int] = set()
    if rows:
        ids = [row["chunk_id"] for row in rows]
        placeholders = ",".join("?" for _ in ids)
        filtered = conn.execute(
            f"SELECT c.id FROM file_chunks c JOIN files f ON f.id = c.file_id "
            f"WHERE c.id IN ({placeholders}) AND {where}",
            [*ids, *params],
        ).fetchall()
        allowed = {row["id"] for row in filtered}
    result = [
        {"chunk_id": row["chunk_id"], "distance": row["distance"]}
        for row in rows
        if row["chunk_id"] in allowed
    ]
    return result[:limit]


def heading_search(conn, query: str, doc_types: list[str], year: str | None,
                   include_evidence: bool, limit: int = 50) -> list[dict]:
    """标题检索：命中章节标题的片段单独成一路，命中词数多的排前。"""
    tokens = classifier.query_tokens(query)
    if not tokens:
        return []
    score_expr = " + ".join(["(c.heading_path LIKE ?)"] * len(tokens))
    where, params = _filters(doc_types, year, include_evidence)
    rows = conn.execute(
        f"""
        SELECT c.id AS chunk_id, ({score_expr}) AS hits
          FROM file_chunks c JOIN files f ON f.id = c.file_id
         WHERE ({score_expr}) > 0
           AND c.heading_path IS NOT NULL AND c.heading_path != ''
           AND {where}
         ORDER BY hits DESC, c.id
         LIMIT ?
        """,
        [*[f"%{t}%" for t in tokens], *[f"%{t}%" for t in tokens], *params, limit],
    ).fetchall()
    return [dict(row) for row in rows]


def _highlight(text: str, terms: list[str], width: int = 200, context: int = 100) -> str:
    position = -1
    for term in terms:
        if not term:
            continue
        found = text.find(term)
        if found >= 0 and (position < 0 or found < position):
            position = found
    if position < 0:
        snippet = text[:width]
    else:
        start = max(0, position - context)
        snippet = text[start : start + width]
    escaped = html.escape(snippet)
    candidates = sorted({html.escape(term) for term in terms if term}, key=len, reverse=True)
    if candidates:
        pattern = "|".join(re.escape(term) for term in candidates)
        escaped = re.sub(f"({pattern})", r"<mark>\1</mark>", escaped, flags=re.IGNORECASE)
    return escaped


def run_search(conn, q: str, *, doc_types: list[str] | None = None, year: str | None = None,
               include_evidence: bool = False, k: int = 20, offset: int = 0) -> dict:
    query = (q or "").strip()
    if not query:
        return {"mode": "keyword", "items": [], "empty_query": True}
    doc_types = [item for item in (doc_types or []) if item]
    keyword_rows = keyword_search(conn, query, doc_types, year, include_evidence)
    heading_rows = heading_search(conn, query, doc_types, year, include_evidence)
    vector_rows = vector_search(conn, query, doc_types, year, include_evidence)
    mode = "keyword" if vector_rows is None else "hybrid"

    scores: dict[int, float] = {}
    for rank, row in enumerate(keyword_rows, start=1):
        scores[row["chunk_id"]] = scores.get(row["chunk_id"], 0.0) + 1.0 / (60 + rank)
    for rank, row in enumerate(heading_rows, start=1):
        scores[row["chunk_id"]] = scores.get(row["chunk_id"], 0.0) + 1.2 / (60 + rank)
    for rank, row in enumerate(vector_rows or [], start=1):
        scores[row["chunk_id"]] = scores.get(row["chunk_id"], 0.0) + 1.0 / (60 + rank)

    all_ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    total = len(all_ranked)
    k = max(1, k)
    offset = max(0, offset)
    if offset >= total and total:
        offset = ((total - 1) // k) * k
    ranked = all_ranked[offset : offset + k]
    if not ranked:
        return {"mode": mode, "items": [], "total": total}

    ids = [chunk_id for chunk_id, _ in ranked]
    placeholders = ",".join("?" for _ in ids)
    rows = conn.execute(
        f"""
        SELECT c.id AS chunk_id, c.text, c.heading_path, c.page_no, c.file_id, c.category,
               f.original_name AS file_name, f.doc_type
          FROM file_chunks c JOIN files f ON f.id = c.file_id
         WHERE c.id IN ({placeholders})
        """,
        ids,
    ).fetchall()
    by_id = {row["chunk_id"]: dict(row) for row in rows}

    dup_rows = conn.execute(
        f"SELECT dup_of, COUNT(DISTINCT file_id) AS files FROM file_chunks "
        f"WHERE dup_of IN ({placeholders}) GROUP BY dup_of",
        ids,
    ).fetchall()
    dup_files = {row["dup_of"]: row["files"] for row in dup_rows}

    terms = classifier.query_tokens(query)
    items = []
    for chunk_id, score in ranked:
        row = by_id.get(chunk_id)
        if not row:
            continue
        items.append(
            {
                "chunk_id": chunk_id,
                "text": row["text"],
                "snippet": _highlight(row["text"], terms),
                "file_id": row["file_id"],
                "file_name": row["file_name"],
                "doc_type": row["doc_type"],
                "category": row["category"],
                "heading_path": row["heading_path"],
                "page_no": row["page_no"],
                "score": round(score, 6),
                "dup_files": dup_files.get(chunk_id, 0),
            }
        )
    return {"mode": mode, "items": items, "total": total}
