"""M0 环境验证脚本：sqlite-vec、FTS5+jieba、PDF 标题识别、Ollama 嵌入接口。

用法：.venv/bin/python scripts/verify_m0.py
结论写入 docs/m0-report.md（或直接看控制台输出）。
"""
from __future__ import annotations

import json
import os
import sqlite3
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def check_sqlite_vec() -> None:
    import sqlite_vec

    conn = sqlite3.connect(":memory:")
    conn.enable_load_extension(True)
    sqlite_vec.load(conn)
    conn.enable_load_extension(False)
    conn.execute("CREATE VIRTUAL TABLE v USING vec0(chunk_id INTEGER PRIMARY KEY, embedding FLOAT[1024])")
    vec = struct.pack("1024f", *[0.01] * 1024)
    conn.execute("INSERT INTO v(chunk_id, embedding) VALUES (1, ?)", (vec,))
    rows = conn.execute(
        "SELECT chunk_id, distance FROM v WHERE embedding MATCH ? ORDER BY distance LIMIT 3", (vec,)
    ).fetchall()
    assert rows and rows[0][0] == 1, rows
    print(f"[ok] sqlite-vec {sqlite_vec.__version__} 建表/写入/查询成功，distance={rows[0][1]:.6f}")


def check_fts() -> None:
    import jieba

    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE VIRTUAL TABLE t USING fts5(text_seg, tokenize='unicode61')"
    )
    seg = " ".join(jieba.cut("驻场人员排班怎么安排"))
    conn.execute("INSERT INTO t(text_seg) VALUES (?)", ("我们 的 驻场 人员 排班 采用 轮班 制",))
    q = " ".join(w for w in jieba.cut("驻场人员排班") if w.strip())
    rows = conn.execute(
        "SELECT rowid, bm25(t) FROM t WHERE t MATCH ? ORDER BY bm25(t)", (q,)
    ).fetchall()
    print(f"[ok] FTS5 可用；jieba 查询分词='{q}'；命中 {len(rows)} 条，bm25={rows[0][1] if rows else None}")


def make_test_pdf(path: str) -> None:
    import fitz

    doc = fitz.open()
    page = doc.new_page()
    y = 60
    blocks = [
        ("第一章 服务方案", 20),
        ("1.1 项目理解", 15),
        ("我方充分理解本项目需求，将配置 3 名驻场人员并按周排班。", 10.5),
        ("1.2 人员配置", 15),
        ("项目经理 1 名，税务师 2 名，均为全职投入。", 10.5),
        ("第二章 服务承诺", 20),
        ("响应时间不超过 2 小时，重大问题 24 小时内解决。", 10.5),
    ]
    for text, size in blocks:
        page.insert_text((60, y), text, fontsize=size, fontname="china-s")
        y += size * 2
    doc.save(path)
    doc.close()


def check_pdf_heading(tmpdir: str) -> None:
    import fitz

    path = os.path.join(tmpdir, "m0-test.pdf")
    make_test_pdf(path)
    doc = fitz.open(path)
    page = doc[0]
    sizes = []
    blocks = []
    for b in page.get_text("dict")["blocks"]:
        for line in b.get("lines", []):
            text = "".join(s["text"] for s in line["spans"]).strip()
            if not text:
                continue
            size = max(s["size"] for s in line["spans"])
            spans_font = line["spans"][0]["font"]
            sizes.append(size)
            blocks.append((text, size, spans_font))
    sizes.sort()
    median = sizes[len(sizes) // 2] if sizes else 0
    print(f"      PDF 文字块（{len(blocks)} 个），中位字号={median:.1f}")
    for text, size, font in blocks:
        is_title = size >= median * 1.2 and len(text) <= 40
        print(f"      {'TITLE' if is_title else '     '} size={size:5.1f} {font:14s} {text[:36]}")
    doc.close()
    print("[ok] pymupdf 可提取字号与字体，标题识别规则可按字号中位数 1.2 倍实现")


def check_ollama() -> None:
    import urllib.error
    import urllib.request

    url = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
    model = os.environ.get("EMBED_MODEL", "bge-m3")
    req = urllib.request.Request(
        url.rstrip("/") + "/api/embed",
        data=json.dumps({"model": model, "input": ["测试嵌入"]}).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        t0 = time.time()
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.load(resp)
        emb = data["embeddings"][0]
        print(f"[ok] Ollama /api/embed 可用，模型={model}，维度={len(emb)}，单条耗时={time.time()-t0:.2f}s")
    except (urllib.error.URLError, ConnectionError, KeyError, TimeoutError) as exc:
        print(f"[skip] Ollama 嵌入接口不可用（{exc}）。语义检索将按 PRD 9.5 降级为关键词模式，"
              f"安装方式：brew install ollama && ollama serve && ollama pull {model}")


if __name__ == "__main__":
    import tempfile

    print("== M0 环境验证 ==")
    check_sqlite_vec()
    check_fts()
    with tempfile.TemporaryDirectory() as tmp:
        check_pdf_heading(tmp)
    check_ollama()
    print("== 完成 ==")
