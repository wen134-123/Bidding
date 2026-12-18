"""DOCX 解析：段落、标题样式、表格行。"""
from __future__ import annotations

import re

from docx import Document

_HEADING_NUM = re.compile(r"(\d)\s*$")


def _style_level(style_name: str) -> int | None:
    name = (style_name or "").strip()
    if not name:
        return None
    lowered = name.lower()
    if lowered.startswith("heading"):
        m = _HEADING_NUM.search(lowered)
        return min(int(m.group(1)), 3) if m else 1
    if name.startswith("标题"):
        m = _HEADING_NUM.search(name)
        return min(int(m.group(1)), 3) if m else 1
    return None


def parse_docx(path: str) -> dict:
    """返回 {needs_ocr:False, pages_total:None, paragraphs:[...]}"""
    doc = Document(path)
    paragraphs: list[dict] = []
    para_no = 0
    for paragraph in doc.paragraphs:
        text = paragraph.text.strip()
        if not text:
            continue
        para_no += 1
        paragraphs.append(
            {
                "page_no": None,
                "para_no": para_no,
                "text": text,
                "size": 0.0,
                "heading_level": _style_level(paragraph.style.name if paragraph.style else ""),
            }
        )
    for table in doc.tables:
        for row in table.rows:
            cells = [cell.text.strip().replace("\n", " ") for cell in row.cells]
            text = " | ".join(cells).strip(" |")
            if not text:
                continue
            para_no += 1
            paragraphs.append(
                {
                    "page_no": None,
                    "para_no": para_no,
                    "text": text,
                    "size": 0.0,
                    "heading_level": None,
                    "is_table": True,
                }
            )
    return {"needs_ocr": False, "pages_total": None, "paragraphs": paragraphs}
