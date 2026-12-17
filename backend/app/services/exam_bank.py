"""资料库上传文件校验（扩展名白名单 + magic 字节校验 + 文件名清洗）。

只做纯函数校验，不读写数据库/磁盘，便于单测覆盖。
"""

from __future__ import annotations

import re
from pathlib import PurePath

ALLOWED_EXT_KIND: dict[str, str] = {
    ".pdf": "pdf",
    ".docx": "docx",
    ".png": "image",
    ".jpg": "image",
    ".jpeg": "image",
    ".webp": "image",
    ".bmp": "image",
}

EXT_MIME: dict[str, str] = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
}

_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
_BAD_NAME_CHARS = re.compile(r'[\\/:*?"<>|]')


class UploadValidationError(ValueError):
    """上传文件校验失败（消息可直接展示给管理员）。"""


def sanitize_filename(name: str | None) -> str:
    """只保留文件名本身，去掉路径与控制字符；用于回显与审计，不用于落盘。"""
    raw = (name or "").replace("\\", "/").split("/")[-1]
    raw = _CTRL_RE.sub("", raw).strip().strip(".")
    raw = _BAD_NAME_CHARS.sub("_", raw)
    if not raw:
        raw = "file"
    if len(raw) > 180:
        stem, dot, ext = raw.rpartition(".")
        raw = f"{stem[:150]}{dot}{ext}" if dot and len(ext) <= 12 else raw[:180]
    return raw


def ext_of(filename: str) -> str:
    return PurePath(filename).suffix.lower()


def _magic_ok(ext: str, data: bytes) -> bool:
    if ext == ".pdf":
        return data[:5] == b"%PDF-"
    if ext == ".docx":
        return data[:4] == b"PK\x03\x04"
    if ext == ".png":
        return data[:8] == b"\x89PNG\r\n\x1a\n"
    if ext in (".jpg", ".jpeg"):
        return data[:3] == b"\xff\xd8\xff"
    if ext == ".webp":
        return data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    if ext == ".bmp":
        return data[:2] == b"BM"
    return False


def detect_file_kind(filename: str, data: bytes) -> tuple[str, str]:
    """校验扩展名与 magic，返回 (file_kind, mime)；不合法抛 UploadValidationError。"""
    ext = ext_of(filename)
    kind = ALLOWED_EXT_KIND.get(ext)
    if not kind:
        raise UploadValidationError(
            f"「{filename}」文件类型不支持，仅允许 PDF / DOCX / PNG / JPG / WEBP / BMP"
        )
    if not data:
        raise UploadValidationError(f"「{filename}」是空文件")
    if not _magic_ok(ext, data):
        raise UploadValidationError(f"「{filename}」内容与扩展名不符（magic 校验失败）")
    return kind, EXT_MIME[ext]
