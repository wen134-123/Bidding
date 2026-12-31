"""后台处理流水线：解析 → 切分 → 分类 → 去重 → 向量化 → 索引。"""
from __future__ import annotations

import logging
import shutil
import threading
from pathlib import Path

from .. import config, db, file_guard
from . import chunker, classifier, embedder, images, ocr, parser_docx, parser_pdf

log = logging.getLogger("kb.worker")

_stop_event = threading.Event()
_thread: threading.Thread | None = None


# ---------- 线程生命周期 ----------
def start() -> None:
    global _thread
    if _thread and _thread.is_alive():
        return
    _stop_event.clear()
    _thread = threading.Thread(target=_loop, name="kb-worker", daemon=True)
    _thread.start()
    log.info("处理线程已启动")


def stop() -> None:
    _stop_event.set()
    if _thread:
        _thread.join(timeout=5)


def _loop() -> None:
    conn = db.connect()
    try:
        while not _stop_event.is_set():
            processed = run_pending(conn)
            if not processed:
                _stop_event.wait(1.0)
    finally:
        conn.close()


def run_pending(conn, limit: int | None = None) -> int:
    """同步执行队列中的任务（后台线程与测试共用）。返回处理条数。"""
    processed = 0
    while True:
        job = _claim(conn)
        if not job:
            break
        _run_job(conn, job)
        processed += 1
        if limit and processed >= limit:
            break
    return processed


def _run_job(conn, job: dict) -> None:
    try:
        process_file(conn, job["file_id"])
        conn.execute(
            "UPDATE jobs SET status='done', finished_at=?, updated_at=? WHERE id=?",
            (db.now_iso(), db.now_iso(), job["id"]),
        )
        conn.commit()
    except Exception as exc:  # noqa: BLE001 - 单任务失败不影响后续任务
        log.exception("处理文件 %s 失败", job["file_id"])
        _fail(conn, job, str(exc))


def _claim(conn) -> dict | None:
    row = conn.execute(
        "SELECT id, file_id FROM jobs WHERE status='queued' ORDER BY id LIMIT 1"
    ).fetchone()
    if not row:
        return None
    updated = conn.execute(
        "UPDATE jobs SET status='running', attempts=attempts+1, started_at=?, updated_at=? "
        "WHERE id=? AND status='queued'",
        (db.now_iso(), db.now_iso(), row["id"]),
    ).rowcount
    conn.commit()
    if not updated:
        return None
    return {"id": row["id"], "file_id": row["file_id"]}


def _fail(conn, job: dict, message: str) -> None:
    conn.rollback()
    message = (message or "未知错误")[:500]
    conn.execute(
        "UPDATE jobs SET status='failed', error=?, finished_at=?, updated_at=? WHERE id=?",
        (message, db.now_iso(), db.now_iso(), job["id"]),
    )
    conn.execute(
        "UPDATE files SET status='failed', error_msg=?, updated_at=? WHERE id=?",
        (message, db.now_iso(), job["file_id"]),
    )
    conn.commit()


def _set_file(conn, file_id: int, **fields) -> None:
    fields["updated_at"] = db.now_iso()
    keys = ", ".join(f"{key} = ?" for key in fields)
    conn.execute(f"UPDATE files SET {keys} WHERE id = ?", (*fields.values(), file_id))
    conn.commit()


def purge_file_chunks(conn, file_id: int) -> None:
    """删除文件的全部分片、全文索引项、向量、图片记录与图片文件。"""
    ids = [row["id"] for row in conn.execute("SELECT id FROM file_chunks WHERE file_id = ?", (file_id,))]
    for chunk_id in ids:
        conn.execute("DELETE FROM vec_chunks WHERE chunk_id = ?", (chunk_id,))
    conn.execute("DELETE FROM file_chunks WHERE file_id = ?", (file_id,))
    conn.execute("DELETE FROM file_images WHERE file_id = ?", (file_id,))
    conn.commit()
    shutil.rmtree(config.images_dir() / str(file_id), ignore_errors=True)


def _clean_ocr_text(text: str) -> str:
    lines = [line.strip() for line in (text or "").splitlines()]
    return "\n".join(line for line in lines if line)


def _prepare_images(conn, file_id: int, path: str, ext: str) -> tuple[list, list[dict]]:
    """抽取内嵌图片并本地识别，返回（图片片段列表, 图片记录列表）。失败不阻断主流程。"""
    out_dir = config.images_dir() / str(file_id)
    shutil.rmtree(out_dir, ignore_errors=True)
    try:
        found = images.extract(path, ext, out_dir)
    except Exception:  # noqa: BLE001 - 图片抽取失败不影响文字层索引
        log.exception("抽取图片失败 file=%s", file_id)
        return [], []
    if not found:
        return [], []

    recognized = {item["path"]: item for item in ocr.recognize([item["path"] for item in found])}
    chunks: list = []
    records: list[dict] = []
    for item in found:
        result = recognized.get(item["path"])
        text = _clean_ocr_text((result or {}).get("text", ""))
        if result is None:
            status = "failed"
        elif not text:
            status = "skipped"
        else:
            status = "done"
        records.append(
            {
                "seq": item["seq"],
                "page_no": item["page_no"],
                "stored_name": Path(item["path"]).name,
                "ext": item["ext"],
                "size_bytes": item["size_bytes"],
                "width": item["width"],
                "height": item["height"],
                "ocr_status": status,
                "ocr_text": text or None,
                "char_count": len(text),
                "chunk_id": None,
            }
        )
        if status == "done":
            heading = f"图片 OCR · 第 {item['seq']} 张"
            if item["page_no"]:
                heading += f"（第 {item['page_no']} 页）"
            chunk = chunker.Chunk(
                heading_path=heading,
                page_no=item["page_no"],
                para_start=None,
                para_end=None,
                text=text,
                category="evidence",
                image_seq=item["seq"],
            )
            chunk.content_hash = classifier.content_hash(text)
            chunk.text_seg = classifier.segment(f"{heading}\n{text}")
            chunks.append(chunk)
    return chunks, records


def _save_images(conn, file_id: int, records: list[dict]) -> None:
    """写入图片记录（不提交事务，由调用方控制）。"""
    ts = db.now_iso()
    for record in records:
        conn.execute(
            "INSERT INTO file_images(file_id, seq, page_no, stored_name, ext, size_bytes, width, height,"
            " ocr_status, ocr_text, char_count, chunk_id, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                file_id,
                record["seq"],
                record["page_no"],
                record["stored_name"],
                record["ext"],
                record["size_bytes"],
                record["width"],
                record["height"],
                record["ocr_status"],
                record["ocr_text"],
                record["char_count"],
                record["chunk_id"],
                ts,
                ts,
            ),
        )


# ---------- 单文件处理 ----------
def process_file(conn, file_id: int) -> None:
    row = conn.execute("SELECT * FROM files WHERE id = ?", (file_id,)).fetchone()
    if not row:
        raise RuntimeError("文件记录不存在")
    ext = (row["ext"] or "").lower()
    path = str(config.files_dir() / row["stored_name"])

    _set_file(
        conn,
        file_id,
        status="parsing",
        error_msg=None,
        pages_done=0,
        chunks_total=0,
        chunks_indexed=0,
        chunks_evidence=0,
        chunks_duplicate=0,
    )

    if ext not in config.PARSED_EXT:
        # 只保存原件，不解析
        _set_file(conn, file_id, status="indexed", processed_at=db.now_iso(), pages_total=None)
        return

    parsed = parser_pdf.parse_pdf(path) if ext == "pdf" else parser_docx.parse_docx(path)
    pages_total = parsed.get("pages_total")
    _set_file(conn, file_id, pages_total=pages_total, pages_done=pages_total or 0)

    if parsed.get("needs_ocr"):
        _set_file(
            conn,
            file_id,
            status="needs_ocr",
            processed_at=db.now_iso(),
            error_msg="PDF 无文字层，待识别，将在后续版本处理",
        )
        return

    _set_file(conn, file_id, status="chunking")
    min_chars = db.get_int_setting(conn, "chunk_min_chars", 400)
    max_chars = db.get_int_setting(conn, "chunk_max_chars", 700)
    chunks = chunker.build_chunks(parsed["paragraphs"], min_chars=min_chars, max_chars=max_chars)

    keywords = classifier.load_keywords(db.get_setting(conn, "evidence_keywords"))
    for chunk in chunks:
        chunk.category = classifier.classify(chunk.heading_path, chunk.text, keywords)
        chunk.content_hash = classifier.content_hash(chunk.text)
        # 章节标题一并参与分词，使「报价基础」「授权委托书」等标题词可被关键词检索命中
        searchable = f"{chunk.heading_path}\n{chunk.text}" if chunk.heading_path else chunk.text
        chunk.text_seg = classifier.segment(searchable)

    # 内嵌图片：抽取留档并本地识别，识别文本作为证据类片段参与检索
    image_chunks, image_records = _prepare_images(conn, file_id, path, ext)
    chunks.extend(image_chunks)
    if not chunks:
        _save_images(conn, file_id, image_records)
        _set_file(conn, file_id, status="indexed", processed_at=db.now_iso(), chunks_total=0)
        return

    # 精确去重：与已入库的 content 片段比对（evidence 不参与）
    hashes = {chunk.content_hash for chunk in chunks if chunk.category == "content"}
    existing: dict[str, int] = {}
    if hashes:
        placeholders = ",".join("?" for _ in hashes)
        rows = conn.execute(
            f"SELECT content_hash, MIN(id) AS id FROM file_chunks "
            f"WHERE category = 'content' AND content_hash IN ({placeholders}) GROUP BY content_hash",
            tuple(hashes),
        ).fetchall()
        existing = {r["content_hash"]: r["id"] for r in rows}
    for chunk in chunks:
        if chunk.category == "content" and chunk.content_hash in existing:
            chunk.dup_of = existing[chunk.content_hash]

    to_embed = [chunk for chunk in chunks if chunk.category == "content" and chunk.dup_of is None]
    _set_file(conn, file_id, status="embedding", chunks_total=len(chunks))
    if to_embed:
        texts = [
            (chunk.heading_path + "\n" + chunk.text) if chunk.heading_path else chunk.text
            for chunk in to_embed
        ]
        vectors = embedder.embed_texts(texts)
        for chunk, vector in zip(to_embed, vectors):
            chunk.embedding = vector

    # 全部片段与向量在同一事务中提交
    evidence_count = sum(1 for chunk in chunks if chunk.category == "evidence")
    try:
        inserted: dict[str, int] = {}
        indexed_count = 0
        duplicate_count = 0
        image_by_seq = {record["seq"]: record for record in image_records}
        for seq, chunk in enumerate(chunks, start=1):
            dup_of = chunk.dup_of
            if chunk.category == "content" and dup_of is None and chunk.content_hash in inserted:
                dup_of = inserted[chunk.content_hash]
            if dup_of is not None:
                duplicate_count += 1
            cursor = conn.execute(
                "INSERT INTO file_chunks(file_id, seq, category, heading_path, page_no, para_start, para_end,"
                " text, text_seg, char_count, content_hash, dup_of, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    file_id,
                    seq,
                    chunk.category,
                    chunk.heading_path or None,
                    chunk.page_no,
                    chunk.para_start,
                    chunk.para_end,
                    chunk.text,
                    chunk.text_seg,
                    len(chunk.text),
                    chunk.content_hash,
                    dup_of,
                    db.now_iso(),
                    db.now_iso(),
                ),
            )
            chunk_id = cursor.lastrowid
            if chunk.image_seq is not None and chunk.image_seq in image_by_seq:
                image_by_seq[chunk.image_seq]["chunk_id"] = chunk_id
            if chunk.category == "content" and dup_of is None:
                inserted[chunk.content_hash] = chunk_id
                if chunk.embedding is not None:
                    conn.execute(
                        "INSERT INTO vec_chunks(chunk_id, embedding) VALUES (?, ?)",
                        (chunk_id, embedder.to_blob(chunk.embedding)),
                    )
                    indexed_count += 1
        _save_images(conn, file_id, image_records)
        conn.execute(
            "UPDATE files SET status='indexed', chunks_total=?, chunks_indexed=?, chunks_evidence=?,"
            " chunks_duplicate=?, error_msg=NULL, processed_at=?, pages_done=?, updated_at=? WHERE id=?",
            (
                len(chunks),
                indexed_count,
                evidence_count,
                duplicate_count,
                db.now_iso(),
                pages_total or 0,
                db.now_iso(),
                file_id,
            ),
        )
        file_guard.reconnect_components(conn, file_id)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
