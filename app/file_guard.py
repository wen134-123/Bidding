"""文件删除/重处理前的引用检查、来源快照与重连。"""
from __future__ import annotations

from . import db


def reference_impact(conn, file_id: int) -> dict:
    links = [
        dict(row)
        for row in conn.execute(
            "SELECT l.id, l.bid_id, l.link_type, b.project_name"
            " FROM bid_file_links l JOIN bids b ON b.id=l.bid_id WHERE l.file_id=?",
            (file_id,),
        ).fetchall()
    ]
    components = [
        dict(row)
        for row in conn.execute(
            "SELECT DISTINCT c.id, c.code, c.name FROM components c"
            " LEFT JOIN file_chunks fc ON fc.id=c.source_chunk_id"
            " WHERE fc.file_id=? OR c.source_file_id=?",
            (file_id, file_id),
        ).fetchall()
    ]
    persons = [
        dict(row)
        for row in conn.execute(
            "SELECT id, name FROM persons WHERE scan_file_id=?", (file_id,)
        ).fetchall()
    ]
    performances = [
        dict(row)
        for row in conn.execute(
            "SELECT id, project_name FROM performances"
            " WHERE contract_file_id=? OR acceptance_file_id=?",
            (file_id, file_id),
        ).fetchall()
    ]
    requirement_row = conn.execute(
        "SELECT COUNT(*) AS total,"
        " SUM(CASE WHEN source='manual' OR confirmed_by IS NOT NULL THEN 1 ELSE 0 END) AS valuable"
        " FROM tender_requirements WHERE file_id=?",
        (file_id,),
    ).fetchone()
    requirements = {
        "total": requirement_row["total"] or 0,
        "valuable": requirement_row["valuable"] or 0,
    }
    has_references = bool(links or components or persons or performances or requirements["total"])
    return {
        "file_id": file_id,
        "has_references": has_references,
        "links": links,
        "components": components,
        "persons": persons,
        "performances": performances,
        "requirements": requirements,
    }


def snapshot_components(conn, file_id: int, *, deleted: bool) -> int:
    rows = conn.execute(
        """
        SELECT c.id, c.source_chunk_id, c.source_snapshot, fc.page_no, fc.heading_path,
               fc.content_hash, f.original_name
          FROM components c
          JOIN file_chunks fc ON fc.id=c.source_chunk_id
          JOIN files f ON f.id=fc.file_id
         WHERE fc.file_id=?
        """,
        (file_id,),
    ).fetchall()
    now = db.now_iso()
    for row in rows:
        location = row["heading_path"] or (f"第 {row['page_no']} 页" if row["page_no"] else "原文位置未知")
        snapshot = f"{row['original_name']} · {location}"
        conn.execute(
            "UPDATE components SET source_chunk_id=NULL, source_file_id=?, source_content_hash=?,"
            " source_snapshot=?, source_deleted_at=?, updated_at=? WHERE id=?",
            (file_id, row["content_hash"], snapshot, now if deleted else now, now, row["id"]),
        )
    return len(rows)


def reconnect_components(conn, file_id: int) -> int:
    """重索引后按文件与内容哈希重连；同哈希多片段时取第一条。"""
    rows = conn.execute(
        "SELECT id, source_content_hash FROM components"
        " WHERE source_file_id=? AND source_chunk_id IS NULL AND source_content_hash IS NOT NULL",
        (file_id,),
    ).fetchall()
    now = db.now_iso()
    connected = 0
    for row in rows:
        chunk = conn.execute(
            "SELECT id FROM file_chunks WHERE file_id=? AND content_hash=?"
            " ORDER BY id LIMIT 1",
            (file_id, row["source_content_hash"]),
        ).fetchone()
        if chunk:
            conn.execute(
                "UPDATE components SET source_chunk_id=?, source_deleted_at=NULL,"
                " source_snapshot=NULL, updated_at=? WHERE id=?",
                (chunk["id"], now, row["id"]),
            )
            connected += 1
    return connected
