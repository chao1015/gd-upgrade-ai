"""密钥信封：对「用户在网页里自己导入的 API Key」做落库加密。

背景：`.env` 里的 `AI_MODELS` 走环境变量，密钥本来就不入库；但本模块要支持
用户在「设置 → 导入自己的 API」里粘贴密钥，那就必须有地方存。

这里的取舍：
- 密钥用 **Fernet 对称加密**后再入库（cryptography 提供的成熟实现，
  AES-128-CBC + HMAC-SHA256，自带完整性校验），主密钥由 `SECRET_KEY` 派生，
  不单独落盘、不进日志、不下发前端。
- 派生方式：HKDF-SHA256(secret_key, salt=固定串, info=固定串)。
  固定 salt 让同一把密钥派生稳定（重启后仍能解），info 区分用途。
- 没有 cryptography 时退化为「不落库、只保存在进程内存」模式：
  功能可用，但重启后需要重新导入（前端会明确提示），绝不降级成明文入库。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os

from app.core.config import settings

_KDF_SALT = b"zhiben-ai-key-v1"
_KDF_INFO = b"api-key-envelope"

# 进程内内存态（cryptography 不可用时的降级容器）
_MEMORY_STORE: dict[str, str] = {}

try:  # pragma: no cover - 取决于运行环境
    from cryptography.fernet import Fernet

    _HAS_CRYPTO = True
except Exception:  # noqa: BLE001
    Fernet = None  # type: ignore[assignment]
    _HAS_CRYPTO = False


def crypto_available() -> bool:
    return _HAS_CRYPTO


def _derive_key() -> bytes:
    """HKDF-SHA256：从 SECRET_KEY 派生 32 字节主密钥。"""
    secret = (settings.secret_key or "change-me-to-a-random-string").encode("utf-8")
    prk = hmac.new(_KDF_SALT, secret, hashlib.sha256).digest()
    okm = hmac.new(prk, _KDF_INFO + b"\x01", hashlib.sha256).digest()
    return base64.urlsafe_b64encode(okm)


def encrypt(plaintext: str) -> str:
    """加密并加信封前缀，返回可安全落库的字符串。"""
    if plaintext is None:
        return ""
    if not _HAS_CRYPTO:
        # 降级：不落库明文，用进程内存保存
        return ""
    token = Fernet(_derive_key()).encrypt(plaintext.encode("utf-8")).decode("ascii")
    return f"enc:v1:{token}"


def decrypt(blob: str) -> str:
    """解密信封内容；不是信封格式则原样返回（兼容历史明文值）。"""
    if not blob:
        return ""
    if blob.startswith("enc:v1:"):
        if not _HAS_CRYPTO:
            return _MEMORY_STORE.get(blob, "")
        try:
            return Fernet(_derive_key()).decrypt(blob[7:].encode("ascii")).decode("utf-8")
        except Exception:  # noqa: BLE001
            return ""
    return blob


def store_memory(blob: str, plaintext: str) -> None:
    """无 cryptography 时的内存降级容器。"""
    if blob and not blob.startswith("enc:v1:"):
        _MEMORY_STORE[blob] = plaintext


def memory_lookup(blob: str) -> str:
    return _MEMORY_STORE.get(blob, "")


def mask(secret: str) -> str:
    """前端展示用的掩码：保留头尾各 4 位，中间打码。"""
    if not secret:
        return ""
    s = secret.strip()
    if len(s) <= 8:
        return "****"
    return f"{s[:4]}****{s[-4:]}"


def random_token(nbytes: int = 12) -> str:
    return os.urandom(nbytes).hex()
