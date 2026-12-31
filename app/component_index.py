"""方案组件独立 FTS / 向量索引同步。"""
from __future__ import annotations

from .processing import classifier, embedder


def component_text(row) -> str:
    parts = [row["name"] or "", row["comp_type"] or "", row["summary"] or ""]
    if row["source_chunk_id"]:
        # 来源正文由调用方在需要时拼入；常规 CRUD 不额外查询大字段。
        pass
    return "\n".join(part for part in parts if part)


def remove_component_index(conn, component_id: int) -> None:
    conn.execute("DELETE FROM components_fts WHERE rowid = ?", (component_id,))
    try:
        conn.execute("DELETE FROM vec_components WHERE component_id = ?", (component_id,))
    except Exception:  # noqa: BLE001 - 向量表不可用时不影响主业务
        pass


def upsert_component_index(conn, component_id: int, *, include_vector: bool = True) -> bool:
    row = conn.execute("SELECT * FROM components WHERE id = ?", (component_id,)).fetchone()
    if row is None or row["audit_status"] != "approved":
        remove_component_index(conn, component_id)
        return False

    text = component_text(row)
    if row["source_chunk_id"]:
        chunk = conn.execute(
            "SELECT text FROM file_chunks WHERE id = ?", (row["source_chunk_id"],)
        ).fetchone()
        if chunk:
            text += "\n" + chunk["text"]
    tokens = classifier.query_tokens(text)
    text_seg = " ".join(tokens) if tokens else text
    conn.execute("DELETE FROM components_fts WHERE rowid = ?", (component_id,))
    conn.execute(
        "INSERT INTO components_fts(rowid, text_seg) VALUES (?, ?)",
        (component_id, text_seg),
    )
    if not include_vector or not text.strip():
        return True
    try:
        vector = embedder.embed_texts([text])[0]
        conn.execute("DELETE FROM vec_components WHERE component_id = ?", (component_id,))
        conn.execute(
            "INSERT INTO vec_components(component_id, embedding) VALUES (?, ?)",
            (component_id, embedder.to_blob(vector)),
        )
    except Exception:  # noqa: BLE001 - 嵌入不可用时保留 FTS，审核不失败
        return False
    return True


def rebuild_keyword(conn) -> int:
    rows = conn.execute("SELECT id FROM components WHERE audit_status='approved'").fetchall()
    conn.execute("DELETE FROM components_fts")
    for row in rows:
        upsert_component_index(conn, row["id"], include_vector=False)
    conn.commit()
    return len(rows)
