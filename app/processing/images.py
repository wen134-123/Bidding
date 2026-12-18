"""内嵌图片抽取：DOCX 读 word/media，PDF 按页取图。图片本身留档，供详情页查看与后续 OCR。"""
from __future__ import annotations

import re
import zipfile
from pathlib import Path

import fitz

SUPPORTED = {"png", "jpg", "jpeg", "gif", "bmp", "tif", "tiff", "webp"}
MIN_SIDE = 80          # 小于该边长的图视为图标或线条，跳过
MIN_BYTES = 4096       # 小于该体积的图跳过


def _natural_key(name: str) -> list:
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", name)]


def _probe(path: Path) -> tuple[int | None, int | None]:
    try:
        pix = fitz.Pixmap(str(path))
        return pix.width, pix.height
    except Exception:  # noqa: BLE001 - 尺寸仅用于展示，取不到不影响主流程
        return None, None


def _accept(size_bytes: int, width: int | None, height: int | None) -> bool:
    if size_bytes < MIN_BYTES:
        return False
    if width and height and min(width, height) < MIN_SIDE:
        return False
    return True


def extract_docx(path: str, out_dir: Path) -> list[dict]:
    """按 word/media 内文件顺序抽图。DOCX 无绝对页码，page_no 记为空。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    results: list[dict] = []
    with zipfile.ZipFile(path) as archive:
        names = [n for n in archive.namelist() if n.startswith("word/media/") and not n.endswith("/")]
        names.sort(key=_natural_key)
        for name in names:
            ext = name.rsplit(".", 1)[-1].lower()
            if ext not in SUPPORTED:
                continue
            info = archive.getinfo(name)
            if info.file_size < MIN_BYTES:
                continue
            seq = len(results) + 1
            target = out_dir / f"{seq:03d}.{ext}"
            with archive.open(name) as source, target.open("wb") as sink:
                sink.write(source.read())
            width, height = _probe(target)
            if not _accept(target.stat().st_size, width, height):
                target.unlink(missing_ok=True)
                continue
            results.append(
                {
                    "seq": seq,
                    "page_no": None,
                    "path": str(target),
                    "ext": ext,
                    "size_bytes": target.stat().st_size,
                    "width": width,
                    "height": height,
                }
            )
    # 序号可能因过滤出现空档，重排连续编号
    for index, item in enumerate(results, start=1):
        if item["seq"] != index:
            old = Path(item["path"])
            new = old.with_name(f"{index:03d}.{item['ext']}")
            if old != new and old.exists():
                old.rename(new)
                item["path"] = str(new)
            item["seq"] = index
    return results


def extract_pdf(path: str, out_dir: Path) -> list[dict]:
    """按页抽图，同一张图在多页复用时只保留首次出现的页码。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    results: list[dict] = []
    seen: set[int] = set()
    doc = fitz.open(path)
    try:
        for page_index in range(doc.page_count):
            for image in doc[page_index].get_images(full=True):
                xref = image[0]
                if xref in seen:
                    continue
                seen.add(xref)
                try:
                    base = doc.extract_image(xref)
                except Exception:  # noqa: BLE001 - 单张图失败不影响整份文件
                    continue
                data = base.get("image") or b""
                ext = (base.get("ext") or "png").lower()
                if ext not in SUPPORTED or len(data) < MIN_BYTES:
                    continue
                width, height = base.get("width"), base.get("height")
                if not _accept(len(data), width, height):
                    continue
                seq = len(results) + 1
                target = out_dir / f"{seq:03d}.{ext}"
                target.write_bytes(data)
                results.append(
                    {
                        "seq": seq,
                        "page_no": page_index + 1,
                        "path": str(target),
                        "ext": ext,
                        "size_bytes": len(data),
                        "width": width,
                        "height": height,
                    }
                )
    finally:
        doc.close()
    return results


def _make_thumb(src: Path, dest: Path, max_side: int = 360) -> bool:
    """生成缩略图，避免详情页一次加载几十 MB 原图。"""
    try:
        doc = fitz.open(str(src))
        page = doc.load_page(0)
        longest = max(page.rect.width, page.rect.height) or 1
        zoom = min(1.0, max_side / longest)
        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
        pix.save(str(dest))
        doc.close()
        return dest.exists()
    except Exception:  # noqa: BLE001 - 缩略图失败时前端回退原图
        return False


def extract(path: str, ext: str, out_dir: Path) -> list[dict]:
    ext = (ext or "").lower()
    if ext == "docx":
        items = extract_docx(path, out_dir)
    elif ext == "pdf":
        items = extract_pdf(path, out_dir)
    else:
        return []
    for item in items:
        thumb = Path(item["path"]).with_name(f"{item['seq']:03d}_thumb.jpg")
        item["thumb_name"] = thumb.name if _make_thumb(Path(item["path"]), thumb) else None
    return items
