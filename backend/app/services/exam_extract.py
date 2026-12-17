"""历年真题资料库（阶段二）：原文提取（PDF / DOCX / 图片 → exam_paper_pages）。

原则（与 docs/13-历年真题资料库方案.md v3 §11 对齐）：
- 只转写/提取原文，不答题、不补全、不改写；
- 按 `(file_id, page_no)` 幂等：同一文件已提取过则直接复用（原文留档不被重解析改写）；
- 文本型 PDF/DOCX 直接提取；扫描页/图片交给视觉模型逐页转写；未配置视觉模型时
  记为 `extract_method='none'`（不猜文字），由解析阶段判定该卷不可解析；
- 视觉模型「未配置」与「调用失败」区分：未配置按无能处理；调用失败抛错让批次失败，
  不写入残缺原文，便于重试时重新转写。
"""

from __future__ import annotations

import base64
import io
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import ExamPaper, ExamPaperFile, ExamPaperPage
from app.services import ai as ai_service
from app.services import storage as storage_service

# 一页文字太少时视为扫描页（可能是扫描件只带了页眉/水印文本）
_MIN_TEXT_CHARS = 20

VISION_SYSTEM_PROMPT = (
    "你是试卷文字转写助手：只逐字转写图片中的全部可见文字，保留题号、选项、章节标题、"
    "数学公式与符号、原有的换行与标点。不要答题、不要改写、不要补全、不要翻译。"
    "看不清的字符用 [?] 标记；若图片中没有可识别文字，只输出空字符串。"
)


class ExtractionError(RuntimeError):
    """原文提取失败（消息可直接展示给管理员）。"""


def _load_bytes(file: ExamPaperFile) -> bytes:
    try:
        if file.storage_backend == (settings.storage_backend or "local").lower():
            storage = storage_service.get_storage()
        else:
            storage = storage_service.get_storage(file.storage_backend)
    except (RuntimeError, ValueError) as exc:
        raise ExtractionError(f"存储后端不可用：{exc}") from exc
    try:
        if not storage.exists(file.storage_key):
            raise ExtractionError(f"原始文件「{file.filename}」已丢失")
        return b"".join(storage.open(file.storage_key))
    except storage_service.StorageError as exc:
        raise ExtractionError(f"读取原始文件「{file.filename}」失败：{exc}") from exc


async def _vision_transcribe(
    db: Session, data: bytes, mime: str, *, model_id: str | None
) -> tuple[str | None, str | None]:
    """视觉模型逐页转写。返回 (text, error)。

    - `(text, None)`：转写成功；
    - `(None, None)`：未配置视觉模型（不报错，按缺文本层处理）；
    - `(None, error)`：调用失败（由调用方抛错，避免把空页留档导致无法重试）。
    """
    from app.services import ocr_local

    try:
        prepared, prepared_mime = ocr_local.prepare_image(data)
    except ValueError as exc:
        return None, f"图片预处理失败：{exc}"
    b64 = base64.b64encode(prepared).decode("ascii")
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": VISION_SYSTEM_PROMPT},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "请逐字转写这张试卷页面的全部文字。"},
                {"type": "image", "mime": prepared_mime, "b64": b64},
            ],
        },
    ]
    try:
        res = await ai_service.complete(
            messages,
            db=db,
            model_id=model_id or None,
            purpose="exam_ocr",
            temperature=0.0,
            max_tokens=settings.exam_parse_max_tokens,
            require_vision=True,
        )
    except ai_service.AINoVision:
        return None, None
    except ai_service.AIUnavailable:
        return None, None
    except ai_service.AIError as exc:
        return None, str(exc)[:400]
    text = (res.content or "").strip()
    if text == "[?]" or not text:
        return "", None
    return text, None


def _docx_text(data: bytes) -> str:
    try:
        from docx import Document
    except ImportError as exc:  # pragma: no cover - 依赖缺失时明确报错
        raise ExtractionError("服务端缺少 python-docx，无法解析 Word 文档") from exc
    try:
        doc = Document(io.BytesIO(data))
    except Exception as exc:  # noqa: BLE001
        raise ExtractionError(f"Word 文档无法解析：{type(exc).__name__}") from exc
    parts: list[str] = []
    for para in doc.paragraphs:
        t = (para.text or "").strip()
        if t:
            parts.append(t)
    for table in doc.tables:
        for row in table.rows:
            cells = [(c.text or "").strip() for c in row.cells]
            line = " | ".join(c for c in cells if c)
            if line:
                parts.append(line)
    return "\n".join(parts).strip()


async def _extract_file_pages(
    db: Session, file: ExamPaperFile, *, vision_model_id: str | None
) -> list[dict[str, Any]]:
    """提取单个文件的全部页；返回 [{page_no,text_content,extract_method,ocr_confidence}]。"""
    data = _load_bytes(file)
    pages: list[dict[str, Any]] = []
    if file.file_kind == "pdf":
        try:
            import pymupdf  # type: ignore
        except ImportError:  # pragma: no cover
            try:
                import fitz as pymupdf  # type: ignore
            except ImportError as exc:
                raise ExtractionError("服务端缺少 PyMuPDF，无法解析 PDF") from exc
        try:
            doc = pymupdf.open(stream=data, filetype="pdf")
        except Exception as exc:  # noqa: BLE001
            raise ExtractionError(f"PDF「{file.filename}」无法打开：{type(exc).__name__}") from exc
        try:
            for index, page in enumerate(doc):
                page_no = index + 1
                text = (page.get_text("text") or "").strip()
                method = "text"
                if len(text) < _MIN_TEXT_CHARS:
                    # 扫描页：渲染整页交给视觉模型逐页转写（只转写，不答题）
                    try:
                        pix = page.get_pixmap(dpi=144)
                        img = pix.tobytes("jpeg")
                    except Exception:  # noqa: BLE001
                        img = b""
                    if img:
                        ocr, err = await _vision_transcribe(
                            db, img, "image/jpeg", model_id=vision_model_id
                        )
                        if err:
                            raise ExtractionError(
                                f"「{file.filename}」第 {page_no} 页视觉模型转写失败：{err}"
                            )
                        if ocr:
                            text = ocr
                            method = "vision_ocr"
                if not text:
                    method = "none"
                pages.append(
                    {
                        "page_no": page_no,
                        "text_content": text or None,
                        "extract_method": method,
                        "ocr_confidence": None,
                    }
                )
        finally:
            try:
                doc.close()
            except Exception:  # noqa: BLE001
                pass
    elif file.file_kind == "docx":
        text = _docx_text(data)
        pages.append(
            {
                "page_no": 1,
                "text_content": text or None,
                "extract_method": "docx" if text else "none",
                "ocr_confidence": None,
            }
        )
    elif file.file_kind == "image":
        ocr, err = await _vision_transcribe(db, data, file.mime or "image/png", model_id=vision_model_id)
        if err:
            raise ExtractionError(f"「{file.filename}」视觉模型转写失败：{err}")
        text = (ocr or "").strip()
        pages.append(
            {
                "page_no": 1,
                "text_content": text or None,
                "extract_method": "vision_ocr" if text else "none",
                "ocr_confidence": None,
            }
        )
    else:  # pragma: no cover - 上传时已白名单校验
        raise ExtractionError(f"不支持的文件类型：{file.file_kind}")
    return pages


async def extract_paper_pages(
    db: Session,
    paper: ExamPaper,
    *,
    vision_model_id: str | None = None,
) -> dict[str, Any]:
    """提取试卷全部文件的原文页并写入 `exam_paper_pages`（按文件幂等）。

    - 已有页的文件直接复用（原文只增不改）；
    - 每个文件提取完成后即提交，原文留档不因后续 AI 失败而丢失；
    - 返回统计 `{files, extracted_files, reused_files, pages, text_pages, empty_pages,
      vision_pages, warnings}`，其中 `text_pages` 为截断前的原始统计口径（字符串非空）。
    """
    files = db.scalars(
        select(ExamPaperFile)
        .where(ExamPaperFile.paper_id == paper.id)
        .order_by(ExamPaperFile.sort_order, ExamPaperFile.id)
    ).all()
    stats: dict[str, Any] = {
        "files": len(files),
        "extracted_files": 0,
        "reused_files": 0,
        "pages": 0,
        "text_pages": 0,
        "empty_pages": 0,
        "vision_pages": 0,
        "warnings": [],
    }
    for file in files:
        existing = db.scalar(
            select(func.count())
            .select_from(ExamPaperPage)
            .where(ExamPaperPage.file_id == file.id)
        ) or 0
        if existing > 0:
            stats["reused_files"] += 1
            rows = db.scalars(
                select(ExamPaperPage).where(ExamPaperPage.file_id == file.id)
            ).all()
            stats["pages"] += len(rows)
            stats["text_pages"] += sum(1 for r in rows if (r.text_content or "").strip())
            stats["empty_pages"] += sum(1 for r in rows if not (r.text_content or "").strip())
            stats["vision_pages"] += sum(1 for r in rows if r.extract_method == "vision_ocr")
            continue
        pages = await _extract_file_pages(db, file, vision_model_id=vision_model_id)
        for item in pages:
            db.add(
                ExamPaperPage(
                    paper_id=paper.id,
                    file_id=file.id,
                    page_no=item["page_no"],
                    text_content=item["text_content"],
                    extract_method=item["extract_method"],
                    ocr_confidence=item["ocr_confidence"],
                    char_count=len(item["text_content"] or ""),
                )
            )
        file.page_count = len(pages)
        stats["extracted_files"] += 1
        stats["pages"] += len(pages)
        stats["text_pages"] += sum(1 for p in pages if (p["text_content"] or "").strip())
        stats["empty_pages"] += sum(1 for p in pages if not (p["text_content"] or "").strip())
        stats["vision_pages"] += sum(1 for p in pages if p["extract_method"] == "vision_ocr")
        if pages and all(not (p["text_content"] or "").strip() for p in pages):
            stats["warnings"].append(f"「{file.filename}」未提取到文字（扫描件且未配置视觉模型）")
        db.commit()
    if stats["text_pages"] == 0:
        detail = "；".join(stats["warnings"]) if stats["warnings"] else ""
        raise ExtractionError(
            "所有文件均未提取到可用文字，无法进行 AI 拆题"
            + (f"：{detail}" if detail else "")
            + "。请确认已配置视觉模型（扫描件/图片）或上传带文本层的文件"
        )
    return stats
