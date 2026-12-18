"""Ollama 嵌入接口封装（PRD 8.4 第 3 条）。"""
from __future__ import annotations

import json
import struct
import urllib.error
import urllib.request

from .. import config


class EmbedUnavailable(RuntimeError):
    """嵌入服务不可达或返回异常（503 embed_unavailable）。"""


class EmbedConfigError(RuntimeError):
    """嵌入维度与配置不一致。"""


def _post(payload: dict, timeout: float) -> dict:
    request = urllib.request.Request(
        config.OLLAMA_URL.rstrip("/") + "/api/embed",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:  # 模型未拉取等
        detail = exc.read().decode("utf-8", "ignore")[:200]
        raise EmbedUnavailable(f"HTTP {exc.code} {detail}") from exc
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
        raise EmbedUnavailable(str(exc)) from exc
    except json.JSONDecodeError as exc:
        raise EmbedUnavailable("嵌入服务返回非 JSON 内容") from exc


def embed_texts(texts: list[str], batch_size: int = 16, timeout: float = 180.0) -> list[list[float]]:
    """每批 16 条调用嵌入接口，校验维度。"""
    vectors: list[list[float]] = []
    for start in range(0, len(texts), batch_size):
        batch = texts[start : start + batch_size]
        data = _post({"model": config.EMBED_MODEL, "input": batch}, timeout)
        embeddings = data.get("embeddings")
        if not embeddings or len(embeddings) != len(batch):
            raise EmbedUnavailable("嵌入接口返回条数与请求不一致")
        for vector in embeddings:
            if len(vector) != config.EMBED_DIM:
                raise EmbedConfigError(
                    f"嵌入维度 {len(vector)} 与配置 EMBED_DIM={config.EMBED_DIM} 不一致，请检查 settings 或重建向量表"
                )
            vectors.append(vector)
    return vectors


def to_blob(vector: list[float]) -> bytes:
    return struct.pack(f"{len(vector)}f", *vector)


def is_available(timeout: float = 2.0) -> bool:
    try:
        with urllib.request.urlopen(config.OLLAMA_URL.rstrip("/") + "/api/tags", timeout=timeout):
            return True
    except Exception:  # noqa: BLE001 - 任何异常都视为不可用
        return False
