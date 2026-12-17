"""文件存储抽象层（历年真题资料库）。

业务代码只通过 `get_storage()` 读写原始文件，不直接拼磁盘路径：
- `LocalStorage`：本地 `data/uploads/`（当前默认，一期完整实现）；
- `S3Storage`：对象存储预留骨架（兼容阿里云 OSS / MinIO / AWS S3，
  二期按需安装 boto3 后实现；未安装时给出明确提示，不影响 local 启动）。

文件表只保存 `storage_key`（相对 key）与 `storage_backend`，不存绝对路径，
便于后续把原始试卷迁移到对象存储而不改业务代码与表结构。
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Protocol, runtime_checkable

from app.core.config import settings

_CHUNK = 64 * 1024


class StorageError(Exception):
    """存储层错误（非法 key、文件丢失等）。"""


@runtime_checkable
class StorageBackend(Protocol):
    name: str

    def save(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> None: ...
    def open(self, key: str) -> Iterator[bytes]: ...
    def delete(self, key: str) -> None: ...
    def exists(self, key: str) -> bool: ...
    def size(self, key: str) -> int: ...
    def presign_get(self, key: str, ttl: int | None = None) -> str | None: ...


def _validate_key(key: str) -> Path:
    """校验相对 key，返回可安全拼接的 Path（相对路径）。"""
    if not key or not isinstance(key, str):
        raise StorageError("存储 key 不能为空")
    if key.startswith("/") or "\\" in key or "\x00" in key or ":" in key:
        raise StorageError("非法存储 key")
    rel = Path(key)
    if rel.is_absolute() or any(part in ("", ".", "..") for part in rel.parts):
        raise StorageError("非法存储 key")
    return rel


class LocalStorage:
    """本地磁盘存储：根目录下按 key 层级保存，文件 600、目录 700。"""

    name = "local"

    def __init__(self, root: Path | str) -> None:
        self.root = Path(root).resolve()

    def _path(self, key: str) -> Path:
        rel = _validate_key(key)
        target = (self.root / rel).resolve()
        if not target.is_relative_to(self.root):
            raise StorageError("存储 key 越界")
        return target

    def save(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> None:
        target = self._path(key)
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            os.replace(tmp, target)
        except Exception:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        try:
            os.chmod(target, 0o600)
        except OSError:
            pass

    def open(self, key: str) -> Iterator[bytes]:
        target = self._path(key)

        def _gen() -> Iterator[bytes]:
            with target.open("rb") as fh:
                while True:
                    chunk = fh.read(_CHUNK)
                    if not chunk:
                        break
                    yield chunk

        return _gen()

    def delete(self, key: str) -> None:
        target = self._path(key)
        try:
            target.unlink()
        except FileNotFoundError:
            return

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    def size(self, key: str) -> int:
        target = self._path(key)
        return target.stat().st_size if target.is_file() else 0

    def presign_get(self, key: str, ttl: int | None = None) -> str | None:
        return None


class S3Storage:
    """对象存储后端骨架（预留）。

    二期接入时在 `.env` 配置 `S3_ENDPOINT / S3_BUCKET / S3_ACCESS_KEY ...`，
    私有桶 + 短时预签名或后端流式代理读取；业务代码无需改动。
    """

    name = "s3"

    def __init__(
        self,
        endpoint: str = "",
        region: str = "",
        bucket: str = "",
        access_key: str = "",
        secret_key: str = "",
        prefix: str = "",
        presign_ttl: int = 300,
    ) -> None:
        self.endpoint = endpoint
        self.region = region
        self.bucket = bucket
        self.access_key = access_key
        self.secret_key = secret_key
        self.prefix = prefix
        self.presign_ttl = presign_ttl

    def _not_ready(self) -> None:
        raise NotImplementedError(
            "S3 对象存储后端为预留骨架，当前版本仅实现本地存储；请将 STORAGE_BACKEND 设为 local"
        )

    def save(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> None:
        self._not_ready()

    def open(self, key: str) -> Iterator[bytes]:
        self._not_ready()
        raise AssertionError("unreachable")

    def delete(self, key: str) -> None:
        self._not_ready()

    def exists(self, key: str) -> bool:
        self._not_ready()
        return False

    def size(self, key: str) -> int:
        self._not_ready()
        return 0

    def presign_get(self, key: str, ttl: int | None = None) -> str | None:
        self._not_ready()
        return None


def get_storage(backend: str | None = None) -> StorageBackend:
    """按后端名返回存储实例；默认取配置 `storage_backend`（local）。"""
    name = (backend or settings.storage_backend or "local").strip().lower()
    if name == "local":
        return LocalStorage(settings.upload_root)
    if name == "s3":
        try:
            import boto3  # noqa: F401
        except ImportError as exc:  # pragma: no cover - 依赖缺失分支
            raise RuntimeError(
                "对象存储后端 s3 需要安装 boto3（见 requirements-oss.txt），当前请使用 local"
            ) from exc
        return S3Storage(
            endpoint=settings.s3_endpoint,
            region=settings.s3_region,
            bucket=settings.s3_bucket,
            access_key=settings.s3_access_key,
            secret_key=settings.s3_secret_key,
            prefix=settings.s3_prefix,
            presign_ttl=settings.s3_presign_ttl,
        )
    raise ValueError(f"未知存储后端：{name}")


def dir_size(root: Path | str) -> int:
    """统计目录下所有文件字节数（目录不存在返回 0）。"""
    base = Path(root)
    if not base.exists():
        return 0
    total = 0
    for dirpath, _dirnames, filenames in os.walk(base):
        for name in filenames:
            try:
                total += (Path(dirpath) / name).stat().st_size
            except OSError:
                continue
    return total
