"""图片文字识别：调用项目内置的 Swift + Vision 工具，全程本地离线（PRD 8.3 图片补充）。"""
from __future__ import annotations

import json
import logging
import subprocess
from pathlib import Path

from .. import config

log = logging.getLogger("kb.ocr")

BINARY = Path(__file__).resolve().parent.parent.parent / "tools" / "bin" / "kbocr"
MAX_SIDE = 1200
TIMEOUT_PER_IMAGE = 60


def is_available() -> bool:
    return BINARY.exists() and BINARY.is_file()


def recognize(paths: list[str]) -> list[dict]:
    """批量识别图片，返回 [{path, text, chars, ok}]；工具不可用时返回空列表。"""
    if not paths or not is_available():
        return []
    timeout = max(60, TIMEOUT_PER_IMAGE * len(paths))
    try:
        completed = subprocess.run(
            [str(BINARY), "--max-side", str(MAX_SIDE), *paths],
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except (subprocess.SubprocessError, OSError) as exc:
        log.warning("OCR 工具调用失败：%s", exc)
        return []
    if completed.returncode != 0:
        log.warning("OCR 工具返回码 %s：%s", completed.returncode,
                    completed.stderr.decode("utf-8", "ignore")[:200])
        return []
    try:
        results = json.loads(completed.stdout.decode("utf-8", "ignore") or "[]")
    except json.JSONDecodeError as exc:
        log.warning("OCR 结果解析失败：%s", exc)
        return []
    by_path = {item.get("path"): item for item in results}
    return [
        {
            "path": path,
            "text": (by_path.get(path) or {}).get("text", "") or "",
            "ok": bool((by_path.get(path) or {}).get("ok")),
        }
        for path in paths
    ]
