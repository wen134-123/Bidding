"""切分规则（PRD 8.3）：按标题分节、按字数切片、短片段合并。"""
from __future__ import annotations

from dataclasses import dataclass, field

SENTENCE_ENDS = "。！？；"


@dataclass
class Chunk:
    heading_path: str
    page_no: int | None
    para_start: int | None
    para_end: int | None
    text: str
    category: str = "content"
    dup_of: int | None = None
    content_hash: str = ""
    text_seg: str = ""
    image_seq: int | None = None  # 来自图片 OCR 时记录图片序号
    embedding: list[float] | None = field(default=None, repr=False)


def _split_long(text: str, max_chars: int) -> list[str]:
    """单个段落超过 max_chars 时按句号切为多段。"""
    pieces: list[str] = []
    buf = ""
    for char in text:
        buf += char
        if char in SENTENCE_ENDS and len(buf) >= max_chars:
            pieces.append(buf.strip())
            buf = ""
        elif len(buf) >= max_chars * 2:
            pieces.append(buf.strip())
            buf = ""
    if buf.strip():
        pieces.append(buf.strip())
    result: list[str] = []
    for piece in pieces:
        while len(piece) > max_chars:
            result.append(piece[:max_chars])
            piece = piece[max_chars:]
        if piece:
            result.append(piece)
    return result


def build_chunks(
    paragraphs: list[dict],
    *,
    min_chars: int = 400,
    max_chars: int = 700,
    min_tail: int = 100,
) -> list[Chunk]:
    """把段落切成片段：标题变化立即切出，累计 ≥ min_chars 切出，短尾片段合并。"""
    sections: list[tuple[str, list[dict]]] = []
    stack: list[tuple[int, str]] = []
    current_path = ""
    buffer: list[dict] = []

    def flush_section() -> None:
        nonlocal buffer
        if buffer:
            sections.append((current_path, buffer))
            buffer = []

    for paragraph in paragraphs:
        level = paragraph.get("heading_level")
        if level:
            flush_section()
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, paragraph["text"]))
            current_path = " / ".join(text for _, text in stack)
            continue
        buffer.append(paragraph)
    flush_section()

    chunks: list[Chunk] = []
    for heading_path, paras in sections:
        acc: list[dict] = []
        acc_len = 0

        def emit(items: list[dict]) -> None:
            nonlocal acc, acc_len
            if not items:
                return
            text = "\n".join(item["text"] for item in items).strip()
            if not text:
                acc, acc_len = [], 0
                return
            page_no = items[0].get("page_no")
            chunks.append(
                Chunk(
                    heading_path=heading_path,
                    page_no=page_no,
                    para_start=items[0].get("para_no"),
                    para_end=items[-1].get("para_no"),
                    text=text,
                )
            )
            acc, acc_len = [], 0

        for paragraph in paras:
            text = paragraph["text"]
            if len(text) > max_chars:
                emit(acc)
                for piece in _split_long(text, max_chars):
                    chunks.append(
                        Chunk(
                            heading_path=heading_path,
                            page_no=paragraph.get("page_no"),
                            para_start=paragraph.get("para_no"),
                            para_end=paragraph.get("para_no"),
                            text=piece,
                        )
                    )
                continue
            acc.append(paragraph)
            acc_len += len(text)
            if acc_len >= min_chars:
                emit(acc)
        emit(acc)

    # 不足 min_tail 的片段：与下一片段合并，无法合并的舍弃
    merged: list[Chunk] = []
    carry: Chunk | None = None
    for chunk in chunks:
        if carry is not None:
            chunk.text = carry.text + "\n" + chunk.text
            chunk.para_start = carry.para_start if carry.para_start is not None else chunk.para_start
            if chunk.page_no is None:
                chunk.page_no = carry.page_no
            carry = None
        if len(chunk.text) < min_tail:
            carry = chunk
            continue
        merged.append(chunk)
    if carry is not None:
        if merged:
            tail = merged[-1]
            tail.text = tail.text + "\n" + carry.text
            tail.para_end = carry.para_end if carry.para_end is not None else tail.para_end
        # 无相邻片段可合并时舍弃
    return merged
