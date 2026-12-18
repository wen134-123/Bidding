"""分类、分词与内容哈希（PRD 8.3 第 4、5 条）。"""
from __future__ import annotations

import hashlib
import re
import threading
from pathlib import Path

import jieba

WHITESPACE_RE = re.compile(r"\s+")

DICT_PATH = Path(__file__).resolve().parent / "bid_dict.txt"

# 查询侧的虚词与疑问词：不参与关键词匹配，避免 AND 失败与 OR 噪声
STOPWORDS = {
    "的", "了", "是", "在", "和", "与", "或", "及", "等", "有", "为", "对", "从",
    "被", "把", "就", "也", "都", "而", "但", "并", "又", "很", "太", "更", "最",
    "我", "我们", "你", "你们", "他", "她", "它", "这", "那", "这个", "那个",
    "这些", "那些", "其", "之", "以", "于", "上", "下", "内", "外",
    "怎", "怎么", "怎样", "如何", "什么", "哪些", "哪个", "为什么", "是否",
    "能否", "可否", "多少", "几个", "请问", "一下", "吗", "呢", "吧", "啊",
    "可以", "需要", "应该", "要", "会", "能", "可能", "请", "应当", "进行",
}

cache_loaded = False
_dict_loaded = False
_dict_lock = threading.Lock()


def _ensure_dict() -> None:
    """首次分词前加载招投标领域词典，提升专业术语的成词率。"""
    global _dict_loaded
    if _dict_loaded:
        return
    with _dict_lock:
        if _dict_loaded:
            return
        if DICT_PATH.exists():
            jieba.load_userdict(str(DICT_PATH))
        _dict_loaded = True


def segment(text: str) -> str:
    """jieba 分词后以空格连接，用于 FTS5 索引与查询。"""
    _ensure_dict()
    return " ".join(word for word in jieba.cut(text or "") if word.strip())


def query_tokens(text: str) -> list[str]:
    """查询分词后去掉虚词与单字中文，只保留有检索意义的词。"""
    words = [word.strip() for word in segment(text).split() if word.strip()]
    kept = [w for w in words if w not in STOPWORDS and (len(w) > 1 or w.isascii())]
    return kept or words


def content_hash(text: str) -> str:
    """去掉全部空白字符后的 SHA-1。"""
    return hashlib.sha1(WHITESPACE_RE.sub("", text or "").encode("utf-8")).hexdigest()


def load_keywords(raw: str | None) -> list[str]:
    if not raw:
        return []
    return [item.strip() for item in raw.replace("，", ",").split(",") if item.strip()]


def classify(heading_path: str | None, text: str, keywords: list[str]) -> str:
    """章节路径或片段开头 50 字命中关键词 → evidence，其余 content。"""
    haystack = (heading_path or "") + " " + (text or "")[:50]
    for keyword in keywords:
        if keyword and keyword in haystack:
            return "evidence"
    return "content"
