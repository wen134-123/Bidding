"""PDF 解析：文字层提取、页码、字号与标题识别。"""
from __future__ import annotations

import re
import statistics

import fitz

CHAPTER_RE = re.compile(r"^第([一二三四五六七八九十百零\d]+)([章节条部分编])")
NUMBER_RE = re.compile(r"^(\d+(?:\.\d+){0,3})\s+\S")


def _join_lines(lines: list[str]) -> str:
    out = ""
    for line in lines:
        if not line:
            continue
        if out and out[-1].isascii() and out[-1].isalnum() and line[0].isascii() and line[0].isalnum():
            out += " "
        out += line
    return out.strip()


def _heading_level(text: str, size: float, median: float, size_rank: dict[float, int]) -> int | None:
    """PRD 8.3：正则命中或字号不小于中位字号 1.2 倍（长度 ≤40、不以句号结尾）视为标题。"""
    m = CHAPTER_RE.match(text)
    if m:
        return 1 if m.group(2) in "章部编" else 2
    m = NUMBER_RE.match(text)
    if m:
        return min(3, m.group(1).count(".") + 1)
    if size >= median * 1.2 and len(text) <= 40 and not text.endswith("。"):
        return size_rank.get(round(size, 1), 1)
    return None


def parse_pdf(path: str) -> dict:
    """返回 {needs_ocr, pages_total, paragraphs:[{page_no, para_no, text, size, heading_level}]}"""
    doc = fitz.open(path)
    pages_total = doc.page_count
    total_chars = 0
    raw: list[dict] = []
    para_no = 0
    try:
        for page_index in range(pages_total):
            page = doc[page_index]
            page_text = page.get_text("text") or ""
            total_chars += len(page_text.strip())
            for block in page.get_text("dict").get("blocks", []):
                if block.get("type") != 0:
                    continue
                lines: list[str] = []
                sizes: list[float] = []
                for line in block.get("lines", []):
                    text = "".join(span.get("text", "") for span in line.get("spans", []))
                    if not text.strip():
                        continue
                    lines.append(text)
                    sizes.extend(float(span.get("size", 0)) for span in line.get("spans", []))
                if not lines:
                    continue
                text = _join_lines(lines)
                if not text:
                    continue
                para_no += 1
                raw.append(
                    {
                        "page_no": page_index + 1,
                        "para_no": para_no,
                        "text": text,
                        "size": max(sizes) if sizes else 0.0,
                        "heading_level": None,
                    }
                )
    finally:
        doc.close()

    if total_chars / max(1, pages_total) < 20:
        return {"needs_ocr": True, "pages_total": pages_total, "paragraphs": []}

    sizes = [p["size"] for p in raw]
    median = statistics.median(sizes) if sizes else 0.0
    heading_sizes = sorted(
        {
            round(p["size"], 1)
            for p in raw
            if p["size"] >= median * 1.2 and len(p["text"]) <= 40 and not p["text"].endswith("。")
        },
        reverse=True,
    )
    size_rank = {size: index + 1 for index, size in enumerate(heading_sizes)}
    for p in raw:
        p["heading_level"] = _heading_level(p["text"], p["size"], median, size_rank)
    return {"needs_ocr": False, "pages_total": pages_total, "paragraphs": raw}
