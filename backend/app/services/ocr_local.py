"""图片校验与本地 OCR 兜底（未配置视觉模型时只提取文字，由用户校对）。"""

from __future__ import annotations

import io
import threading

ALLOWED_FORMATS = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp", "BMP": "image/bmp"}

_ocr_lock = threading.Lock()
_ocr_engine = None
_ocr_failed: str | None = None


def prepare_image(data: bytes, max_side: int = 2000) -> tuple[bytes, str]:
    """校验图片并适度压缩；返回 (bytes, mime)。无法识别时抛 ValueError。"""
    if not data:
        raise ValueError("图片是空的")
    try:
        from PIL import Image
    except Exception as exc:  # noqa: BLE001
        raise ValueError("服务端缺少图片处理库（Pillow），无法处理图片") from exc
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except Exception as exc:  # noqa: BLE001
        raise ValueError("图片无法解析，请确认上传的是 PNG/JPG 等常见图片格式") from exc
    fmt = (img.format or "").upper()
    if fmt not in ALLOWED_FORMATS:
        raise ValueError("仅支持 PNG / JPG / WEBP / BMP 格式的图片")
    w, h = img.size
    if w < 16 or h < 16:
        raise ValueError("图片尺寸过小，无法识别")
    if w > 8000 or h > 8000:
        raise ValueError("图片尺寸过大，请压缩后再上传")
    longest = max(w, h)
    need_resize = longest > max_side
    need_reencode = len(data) > 4 * 1024 * 1024
    if not need_resize and not need_reencode:
        return data, ALLOWED_FORMATS[fmt]
    out = img.convert("RGB")
    if need_resize:
        scale = max_side / float(longest)
        out = out.resize((max(1, int(w * scale)), max(1, int(h * scale))))
    buf = io.BytesIO()
    out.save(buf, format="JPEG", quality=88)
    return buf.getvalue(), "image/jpeg"


def ocr_available() -> bool:
    if _ocr_engine is not None:
        return True
    if _ocr_failed:
        return False
    try:
        import numpy  # noqa: F401
        from PIL import Image  # noqa: F401
        import rapidocr  # noqa: F401
    except Exception:  # noqa: BLE001
        _ocr_failed = "本机未安装 rapidocr / Pillow，无法使用本地 OCR"
        return False
    return True


def _engine():
    global _ocr_engine, _ocr_failed
    if _ocr_engine is not None:
        return _ocr_engine
    with _ocr_lock:
        if _ocr_engine is not None:
            return _ocr_engine
        try:
            from rapidocr import RapidOCR

            _ocr_engine = RapidOCR()
        except Exception as exc:  # noqa: BLE001
            _ocr_failed = f"本地 OCR 初始化失败：{type(exc).__name__}"
            raise RuntimeError(_ocr_failed) from exc
    return _ocr_engine


def ocr_image(data: bytes) -> str:
    """用本地 RapidOCR 提取纯文字（按阅读顺序换行拼接）。失败抛 RuntimeError。"""
    if not ocr_available():
        raise RuntimeError(_ocr_failed or "本地 OCR 不可用")
    import numpy as np
    from PIL import Image

    img = Image.open(io.BytesIO(data)).convert("RGB")
    arr = np.array(img)
    engine = _engine()
    try:
        res = engine(arr)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"本地 OCR 识别失败：{type(exc).__name__}") from exc
    txts = getattr(res, "txts", None) or []
    lines = [str(t).strip() for t in txts if str(t).strip()]
    return "\n".join(lines)
