"""切分、分类、去重哈希（PRD 8.3–8.4）。"""
from __future__ import annotations

from app.processing import chunker, classifier


def _para(text: str, level=None, page=1, no=1):
    return {"text": text, "heading_level": level, "page_no": page, "para_no": no, "size": 10.0}


def test_heading_path_and_chunk_size():
    paragraphs = [
        _para("第一章 服务方案", level=1, no=1),
        _para("1.1 项目理解", level=2, no=2),
        _para("理解一" * 60, no=3),
        _para("理解二" * 60, no=4),
        _para("1.2 人员配置", level=2, no=5),
        _para("人员一" * 60, no=6),
    ]
    chunks = chunker.build_chunks(paragraphs, min_chars=400, max_chars=700)
    assert len(chunks) == 2
    assert chunks[0].heading_path == "第一章 服务方案 / 1.1 项目理解"
    assert "第一章 服务方案" not in chunks[0].text  # 正文不包含标题
    assert chunks[1].heading_path == "第一章 服务方案 / 1.2 人员配置"
    assert all(chunk.page_no == 1 for chunk in chunks)


def test_short_tail_merged():
    paragraphs = [
        _para("第一章 概述", level=1, no=1),
        _para("正文" * 250, no=2),
        _para("很短的结尾", no=3),
    ]
    chunks = chunker.build_chunks(paragraphs, min_chars=400, max_chars=700)
    assert len(chunks) == 1
    assert chunks[0].text.endswith("很短的结尾")


def test_long_paragraph_split():
    paragraphs = [
        _para("第一章 概述", level=1, no=1),
        _para("句子内容。" * 400, no=2),
    ]
    chunks = chunker.build_chunks(paragraphs, min_chars=400, max_chars=700)
    assert len(chunks) >= 2
    assert all(len(chunk.text) <= 1400 for chunk in chunks)


def test_classify_evidence_by_keyword():
    keywords = classifier.load_keywords("资格,资质,证照,证书,营业执照,财务报告")
    assert classifier.classify("第一章 资格证明", "营业执照复印件…", keywords) == "evidence"
    assert classifier.classify("第一章 服务方案", "我方将配置驻场团队…", keywords) == "content"
    assert classifier.classify("", "资格证明文件见附件", keywords) == "evidence"


def test_content_hash_ignores_whitespace():
    left = classifier.content_hash("我方 承诺\n服务  响应时间")
    right = classifier.content_hash("我方承诺服务响应时间")
    assert left == right


def test_segment_produces_spaces():
    segmented = classifier.segment("驻场人员排班怎么安排")
    assert " " in segmented
    assert "驻场" in segmented
