"""历年真题资料库（阶段一：试卷/文件上传、权限、原始文件安全、存储抽象、审计）。

全部接口仅业务管理员可用（`tenancy.require_admin()`）：普通账号 403、未登录 401。
阶段一只负责「底座」：试卷元数据（来源/版权/发布状态默认 pilot）、题目卷/答案卷
上传与校验、鉴权流式读取（记录下载审计）、归档/软删（审计不可删）、存储用量。
解析/候选/审核/转正/发布/统计在后续阶段实现。
"""

from __future__ import annotations

import hashlib
import uuid
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import ValidationError
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core import tenancy
from app.core.config import settings
from app.core.time import now_utc
from app.db.session import get_db
from app.models import (
    ExamPaper,
    ExamPaperFile,
    ExamPaperPage,
    ParseBatch,
    ParseQualityReview,
    Question,
    QuestionCandidate,
    Subject,
)
from app.models.exam_bank import CandidateRevision
from app.schemas.exam_bank import (
    AuditOut,
    DeleteOut,
    FilesUploadOut,
    PagesOut,
    PaperFileOut,
    PaperListOut,
    PaperMetaIn,
    PaperOut,
    PaperUpdate,
    StorageOut,
    UploadResult,
)
from app.services import accounts, exam_audit, storage as storage_service
from app.services.exam_bank import (
    UploadValidationError,
    detect_file_kind,
    ext_of,
    sanitize_filename,
)

router = APIRouter(prefix="/exam-bank", tags=["exam-bank"])

ROLE_LABELS = {"paper": "题目卷", "answer": "答案卷"}


# ---------------- 内部辅助 ----------------


def _actor(request: Request, db: Session) -> tuple[int | None, str | None]:
    user = accounts.verify_token(db, request.cookies.get(accounts.COOKIE_NAME))
    if user:
        return user.id, user.username
    return None, None


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _opt(v: str | None) -> str | None:
    if v is None:
        return None
    s = v.strip()
    return s or None


def _quota_bytes() -> int:
    return max(0, int(settings.exam_storage_quota_mb)) * 1024 * 1024


def _max_file_bytes() -> int:
    return int(settings.exam_upload_max_mb) * 1024 * 1024


def _max_paper_bytes() -> int:
    return int(settings.exam_paper_max_mb) * 1024 * 1024


def _get_storage_or_503() -> storage_service.StorageBackend:
    try:
        return storage_service.get_storage()
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc


def _get_paper(db: Session, paper_id: int) -> ExamPaper:
    paper = db.get(ExamPaper, paper_id)
    if not paper or paper.deleted_at is not None:
        raise HTTPException(404, "试卷不存在或已删除")
    return paper


def _paper_out(db: Session, paper: ExamPaper, with_files: bool = False) -> PaperOut:
    subject = db.get(Subject, paper.subject_id)
    out = PaperOut.model_validate(paper)
    out.subject_name = subject.name if subject else None
    out.file_count = (
        db.scalar(
            select(func.count()).select_from(ExamPaperFile).where(ExamPaperFile.paper_id == paper.id)
        )
        or 0
    )
    out.candidate_count = (
        db.scalar(
            select(func.count())
            .select_from(QuestionCandidate)
            .where(QuestionCandidate.paper_id == paper.id)
        )
        or 0
    )
    out.batch_count = (
        db.scalar(select(func.count()).select_from(ParseBatch).where(ParseBatch.paper_id == paper.id))
        or 0
    )
    if with_files:
        files = db.scalars(
            select(ExamPaperFile)
            .where(ExamPaperFile.paper_id == paper.id)
            .order_by(ExamPaperFile.sort_order, ExamPaperFile.id)
        ).all()
        out.files = [PaperFileOut.model_validate(f) for f in files]
    return out


async def _read_uploads(
    uploads: list[tuple[str, UploadFile]],
) -> list[dict[str, Any]]:
    """读取并校验上传文件（类型/大小/魔数），返回规范化条目；失败抛 HTTPException。"""
    max_file = _max_file_bytes()
    items: list[dict[str, Any]] = []
    for role, up in uploads:
        if role not in ROLE_LABELS:
            raise HTTPException(422, f"文件角色不合法：{role}")
        filename = sanitize_filename(up.filename)
        data = await up.read(max_file + 1)
        if len(data) > max_file:
            raise HTTPException(
                413,
                f"「{filename}」超过单文件上限 {settings.exam_upload_max_mb} MB",
            )
        try:
            kind, mime = detect_file_kind(filename, data)
        except UploadValidationError as exc:
            raise HTTPException(400, str(exc)) from exc
        items.append(
            {
                "role": role,
                "filename": filename,
                "data": data,
                "size": len(data),
                "file_kind": kind,
                "mime": mime,
                "sha256": hashlib.sha256(data).hexdigest(),
                "ext": ext_of(filename),
            }
        )
    return items


def _check_limits(
    db: Session, new_items: list[dict[str, Any]], existing_count: int, existing_bytes: int
) -> None:
    if not new_items:
        raise HTTPException(422, "至少上传一个文件（题目卷或答案卷）")
    if existing_count + len(new_items) > int(settings.exam_paper_max_files):
        raise HTTPException(400, f"单卷文件数不能超过 {settings.exam_paper_max_files} 个")
    total_new = sum(it["size"] for it in new_items)
    if existing_bytes + total_new > _max_paper_bytes():
        raise HTTPException(413, f"单卷文件总大小不能超过 {settings.exam_paper_max_mb} MB")
    used = storage_service.dir_size(settings.upload_root)
    quota = _quota_bytes()
    if quota and used + total_new > quota:
        raise HTTPException(413, "全库存储配额不足，请先归档清理或联系管理员调整配额")


def _check_intra_paper_duplicates(
    db: Session, paper_id: int, new_items: list[dict[str, Any]]
) -> None:
    seen: set[str] = set()
    for it in new_items:
        if it["sha256"] in seen:
            raise HTTPException(409, f"本次上传包含内容相同的文件：「{it['filename']}」")
        seen.add(it["sha256"])
    if not seen:
        return
    existing = db.scalars(
        select(ExamPaperFile.sha256).where(
            ExamPaperFile.paper_id == paper_id, ExamPaperFile.sha256.in_(seen)
        )
    ).all()
    if existing:
        raise HTTPException(409, "同一试卷已存在内容相同的文件（sha256 重复）")


def _cross_paper_warnings(db: Session, new_items: list[dict[str, Any]], current_paper_id: int | None) -> list[str]:
    shas = {it["sha256"] for it in new_items}
    if not shas:
        return []
    rows = db.execute(
        select(ExamPaperFile.sha256, ExamPaperFile.filename, ExamPaper.id, ExamPaper.title)
        .join(ExamPaper, ExamPaper.id == ExamPaperFile.paper_id)
        .where(ExamPaperFile.sha256.in_(shas), ExamPaper.deleted_at.is_(None))
    ).all()
    warnings: list[str] = []
    names = {it["sha256"]: it["filename"] for it in new_items}
    for sha, _fname, pid, ptitle in rows:
        if current_paper_id is not None and pid == current_paper_id:
            continue
        warnings.append(f"「{names.get(sha, '文件')}」与已有试卷「{ptitle}」中的文件内容相同（sha256 重复），请留意版权与重复上传")
    return warnings


def _store_new_files(
    db: Session,
    paper: ExamPaper,
    new_items: list[dict[str, Any]],
    start_order: int,
    storage: storage_service.StorageBackend,
) -> list[ExamPaperFile]:
    """写入文件实体（存储 + 数据库行）；失败时清理已写文件。"""
    saved_keys: list[str] = []
    created: list[ExamPaperFile] = []
    try:
        for idx, it in enumerate(new_items):
            key = f"exam_papers/{paper.id}/{uuid.uuid4().hex}{it['ext']}"
            storage.save(key, it["data"], it["mime"])
            saved_keys.append(key)
            row = ExamPaperFile(
                paper_id=paper.id,
                role=it["role"],
                file_kind=it["file_kind"],
                filename=it["filename"],
                storage_backend=storage.name,
                storage_key=key,
                mime=it["mime"],
                size=it["size"],
                sha256=it["sha256"],
                page_count=0,
                sort_order=start_order + idx,
            )
            db.add(row)
            created.append(row)
        db.flush()
        return created
    except Exception:
        db.rollback()
        for key in saved_keys:
            try:
                storage.delete(key)
            except Exception:  # noqa: BLE001
                pass
        raise


# ---------------- 试卷 ----------------


@router.post("/papers", response_model=UploadResult, status_code=201)
async def create_paper(
    request: Request,
    subject_id: int = Form(...),
    title: str = Form(...),
    paper_kind: str = Form(...),
    source_note: str = Form(""),
    copyright_status: str = Form(""),
    year: int | None = Form(None),
    exam_name: str | None = Form(None),
    province: str = Form("广东"),
    source_url: str | None = Form(None),
    source_org: str | None = Form(None),
    obtained_at: str | None = Form(None),
    obtained_via: str | None = Form(None),
    rights_holder: str | None = Form(None),
    license_note: str | None = Form(None),
    total_score: float | None = Form(None),
    duration_min: int | None = Form(None),
    files: list[UploadFile] | None = File(None),
    answer_files: list[UploadFile] | None = File(None),
    db: Session = Depends(get_db),
) -> UploadResult:
    tenancy.require_admin()
    raw = {
        "subject_id": subject_id,
        "title": title,
        "year": year,
        "paper_kind": paper_kind,
        "exam_name": _opt(exam_name),
        "province": province,
        "source_note": source_note,
        "source_url": _opt(source_url),
        "source_org": _opt(source_org),
        "obtained_at": _opt(obtained_at),
        "obtained_via": _opt(obtained_via),
        "copyright_status": copyright_status,
        "rights_holder": _opt(rights_holder),
        "license_note": _opt(license_note),
        "total_score": total_score,
        "duration_min": duration_min,
    }
    try:
        meta = PaperMetaIn.model_validate(raw)
    except ValidationError as exc:
        detail = "；".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
        raise HTTPException(422, f"参数校验失败：{detail}") from exc

    if not db.get(Subject, meta.subject_id):
        raise HTTPException(404, "科目不存在")

    uploads: list[tuple[str, UploadFile]] = []
    for up in files or []:
        uploads.append(("paper", up))
    for up in answer_files or []:
        uploads.append(("answer", up))
    new_items = await _read_uploads(uploads)
    _check_limits(db, new_items, 0, 0)
    _check_intra_paper_duplicates(db, 0, new_items)
    warnings = _cross_paper_warnings(db, new_items, None)

    storage = _get_storage_or_503()
    actor_id, actor_name = _actor(request, db)
    paper = ExamPaper(
        **meta.model_dump(),
        status="uploaded",
        publish_status="pilot",
        created_by=actor_id,
    )
    db.add(paper)
    db.flush()
    created_files = _store_new_files(db, paper, new_items, 0, storage)
    try:
        db.commit()
    except Exception:
        db.rollback()
        for f in created_files:
            try:
                storage.delete(f.storage_key)
            except Exception:  # noqa: BLE001
                pass
        raise
    db.refresh(paper)
    exam_audit.log_event(
        "upload",
        paper.id,
        actor_id=actor_id,
        actor_name=actor_name,
        ip=_client_ip(request),
        files=[{"id": f.id, "filename": f.filename, "role": f.role, "size": f.size} for f in created_files],
    )
    out = _paper_out(db, paper, with_files=True)
    return UploadResult(
        paper=out,
        files=[PaperFileOut.model_validate(f) for f in created_files],
        warnings=warnings,
    )


@router.get("/papers", response_model=PaperListOut)
def list_papers(
    subject_id: int | None = Query(None),
    year: int | None = Query(None),
    paper_kind: str | None = Query(None),
    status: str | None = Query(None),
    copyright_status: str | None = Query(None),
    publish_status: str | None = Query(None),
    q: str | None = Query(None, max_length=100),
    include_deleted: bool = Query(False),
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=200),
    db: Session = Depends(get_db),
) -> PaperListOut:
    tenancy.require_admin()
    stmt = select(ExamPaper)
    if not include_deleted:
        stmt = stmt.where(ExamPaper.deleted_at.is_(None))
    if subject_id:
        stmt = stmt.where(ExamPaper.subject_id == subject_id)
    if year:
        stmt = stmt.where(ExamPaper.year == year)
    if paper_kind:
        stmt = stmt.where(ExamPaper.paper_kind == paper_kind)
    if status:
        stmt = stmt.where(ExamPaper.status == status)
    if copyright_status:
        stmt = stmt.where(ExamPaper.copyright_status == copyright_status)
    if publish_status:
        stmt = stmt.where(ExamPaper.publish_status == publish_status)
    if q:
        stmt = stmt.where(ExamPaper.title.contains(q.strip()))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(
        stmt.order_by(ExamPaper.created_at.desc(), ExamPaper.id.desc())
        .offset((page - 1) * size)
        .limit(size)
    ).all()
    return PaperListOut(
        total=total, page=page, size=size, items=[_paper_out(db, p) for p in rows]
    )


@router.get("/papers/{paper_id}", response_model=PaperOut)
def get_paper(paper_id: int, db: Session = Depends(get_db)) -> PaperOut:
    tenancy.require_admin()
    paper = _get_paper(db, paper_id)
    return _paper_out(db, paper, with_files=True)


@router.patch("/papers/{paper_id}", response_model=PaperOut)
def update_paper(
    paper_id: int,
    payload: PaperUpdate,
    request: Request,
    db: Session = Depends(get_db),
) -> PaperOut:
    tenancy.require_admin()
    paper = _get_paper(db, paper_id)
    data = payload.model_dump(exclude_unset=True)
    confirm = bool(data.pop("confirm", False))
    if "paper_kind" in data and data["paper_kind"] != paper.paper_kind and not confirm:
        raise HTTPException(400, "修改来源类型（paper_kind）需二次确认：请传 confirm=true")
    for key, value in data.items():
        setattr(paper, key, value)
    # 跨字段：已获授权必须填权利人
    if paper.copyright_status == "authorized" and not (paper.rights_holder or "").strip():
        db.rollback()
        raise HTTPException(422, "版权状态为 authorized 时必须填写权利人 rights_holder")
    db.commit()
    db.refresh(paper)
    actor_id, actor_name = _actor(request, db)
    exam_audit.log_event(
        "update",
        paper.id,
        actor_id=actor_id,
        actor_name=actor_name,
        ip=_client_ip(request),
        fields=sorted(data.keys()),
    )
    return _paper_out(db, paper, with_files=True)


@router.post("/papers/{paper_id}/archive", response_model=PaperOut)
def archive_paper(paper_id: int, request: Request, db: Session = Depends(get_db)) -> PaperOut:
    tenancy.require_admin()
    paper = _get_paper(db, paper_id)
    paper.status = "archived"
    # 归档即下架该卷所有已转正题（不删题、不删记录）
    db.execute(
        update(Question).where(Question.paper_id == paper.id).values(is_active=False)
    )
    db.commit()
    db.refresh(paper)
    actor_id, actor_name = _actor(request, db)
    exam_audit.log_event(
        "archive", paper.id, actor_id=actor_id, actor_name=actor_name, ip=_client_ip(request)
    )
    return _paper_out(db, paper, with_files=True)


@router.delete("/papers/{paper_id}", response_model=DeleteOut)
def soft_delete_paper(paper_id: int, request: Request, db: Session = Depends(get_db)) -> DeleteOut:
    """仅零候选、零批次、零审计、零转正题的干净卷允许软删除；否则只能归档。"""
    tenancy.require_admin()
    paper = _get_paper(db, paper_id)
    counts = {
        "候选题": db.scalar(
            select(func.count()).select_from(QuestionCandidate).where(QuestionCandidate.paper_id == paper.id)
        )
        or 0,
        "解析批次": db.scalar(
            select(func.count()).select_from(ParseBatch).where(ParseBatch.paper_id == paper.id)
        )
        or 0,
        "修订/审核记录": db.scalar(
            select(func.count()).select_from(CandidateRevision).where(CandidateRevision.paper_id == paper.id)
        )
        or 0,
        "抽样核验记录": db.scalar(
            select(func.count()).select_from(ParseQualityReview).where(ParseQualityReview.paper_id == paper.id)
        )
        or 0,
        "已转正题": db.scalar(
            select(func.count()).select_from(Question).where(Question.paper_id == paper.id)
        )
        or 0,
    }
    blocking = [k for k, v in counts.items() if v > 0]
    if blocking:
        raise HTTPException(
            409,
            f"该试卷已有{'、'.join(blocking)}，按审计不可删除规则不能删除，只能归档",
        )
    actor_id, actor_name = _actor(request, db)
    paper.deleted_at = now_utc()
    paper.deleted_by = actor_id
    db.commit()
    exam_audit.log_event(
        "soft_delete", paper.id, actor_id=actor_id, actor_name=actor_name, ip=_client_ip(request)
    )
    return DeleteOut(deleted=True, soft_deleted=True)


# ---------------- 文件 ----------------


@router.post("/papers/{paper_id}/files", response_model=FilesUploadOut, status_code=201)
async def append_files(
    paper_id: int,
    request: Request,
    role: str = Form("paper"),
    files: list[UploadFile] | None = File(None),
    db: Session = Depends(get_db),
) -> FilesUploadOut:
    tenancy.require_admin()
    if role not in ROLE_LABELS:
        raise HTTPException(422, "文件角色不合法（仅 paper / answer）")
    paper = _get_paper(db, paper_id)
    if paper.status == "archived":
        raise HTTPException(409, "已归档试卷不能追加文件")
    if not files:
        raise HTTPException(422, "至少上传一个文件")
    new_items = await _read_uploads([(role, up) for up in files])
    existing = db.execute(
        select(
            func.count(ExamPaperFile.id),
            func.coalesce(func.sum(ExamPaperFile.size), 0),
            func.coalesce(func.max(ExamPaperFile.sort_order), -1),
        ).where(ExamPaperFile.paper_id == paper.id)
    ).one()
    existing_count, existing_bytes, max_order = int(existing[0]), int(existing[1]), int(existing[2])
    _check_limits(db, new_items, existing_count, existing_bytes)
    _check_intra_paper_duplicates(db, paper.id, new_items)
    warnings = _cross_paper_warnings(db, new_items, paper.id)

    storage = _get_storage_or_503()
    actor_id, actor_name = _actor(request, db)
    created = _store_new_files(db, paper, new_items, max_order + 1, storage)
    try:
        db.commit()
    except Exception:
        db.rollback()
        for f in created:
            try:
                storage.delete(f.storage_key)
            except Exception:  # noqa: BLE001
                pass
        raise
    exam_audit.log_event(
        "upload_files",
        paper.id,
        actor_id=actor_id,
        actor_name=actor_name,
        ip=_client_ip(request),
        files=[{"id": f.id, "filename": f.filename, "role": f.role, "size": f.size} for f in created],
    )
    return FilesUploadOut(
        paper_id=paper.id,
        files=[PaperFileOut.model_validate(f) for f in created],
        warnings=warnings,
    )


@router.get("/files/{file_id}")
def read_file(
    file_id: int,
    request: Request,
    inline: bool = Query(False),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    """管理员鉴权流式读取/预览原始文件；每次访问写审计日志。"""
    tenancy.require_admin()
    file = db.get(ExamPaperFile, file_id)
    if not file:
        raise HTTPException(404, "文件不存在")
    paper = db.get(ExamPaper, file.paper_id)
    if not paper or paper.deleted_at is not None:
        raise HTTPException(404, "文件所属试卷不存在或已删除")
    storage = _get_storage_or_503()
    if file.storage_backend != storage.name:
        try:
            storage = storage_service.get_storage(file.storage_backend)
        except (RuntimeError, ValueError) as exc:
            raise HTTPException(503, str(exc)) from exc
    try:
        ok = storage.exists(file.storage_key)
    except storage_service.StorageError as exc:
        raise HTTPException(500, str(exc)) from exc
    if not ok:
        raise HTTPException(404, "原始文件已丢失")

    actor_id, actor_name = _actor(request, db)
    exam_audit.log_event(
        "preview" if inline else "download",
        paper.id,
        actor_id=actor_id,
        actor_name=actor_name,
        ip=_client_ip(request),
        file_id=file.id,
        filename=file.filename,
        size=file.size,
    )
    disposition = "inline" if inline else "attachment"
    quoted = quote(file.filename)
    headers = {
        "Content-Disposition": f"{disposition}; filename*=UTF-8''{quoted}",
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store",
    }
    return StreamingResponse(
        storage.open(file.storage_key),
        media_type=file.mime or "application/octet-stream",
        headers=headers,
    )


# ---------------- 原文页 / 审计 / 存储 ----------------


@router.get("/papers/{paper_id}/pages", response_model=PagesOut)
def list_paper_pages(paper_id: int, db: Session = Depends(get_db)) -> PagesOut:
    tenancy.require_admin()
    _get_paper(db, paper_id)
    pages = db.scalars(
        select(ExamPaperPage)
        .where(ExamPaperPage.paper_id == paper_id)
        .order_by(ExamPaperPage.file_id, ExamPaperPage.page_no)
    ).all()
    from app.schemas.exam_bank import PaperPageOut

    items = [PaperPageOut.model_validate(p) for p in pages]
    return PagesOut(paper_id=paper_id, total=len(items), items=items)


@router.get("/papers/{paper_id}/audit", response_model=AuditOut)
def paper_audit(paper_id: int, db: Session = Depends(get_db)) -> AuditOut:
    tenancy.require_admin()
    paper = db.get(ExamPaper, paper_id)
    if not paper:
        raise HTTPException(404, "试卷不存在")
    events = exam_audit.list_events(paper_id)
    return AuditOut(paper_id=paper_id, total=len(events), events=events)


@router.get("/storage", response_model=StorageOut)
def storage_overview(db: Session = Depends(get_db)) -> StorageOut:
    tenancy.require_admin()
    used = storage_service.dir_size(settings.upload_root)
    quota = _quota_bytes()
    paper_count = (
        db.scalar(
            select(func.count()).select_from(ExamPaper).where(ExamPaper.deleted_at.is_(None))
        )
        or 0
    )
    file_count = (
        db.scalar(
            select(func.count())
            .select_from(ExamPaperFile)
            .join(ExamPaper, ExamPaper.id == ExamPaperFile.paper_id)
            .where(ExamPaper.deleted_at.is_(None))
        )
        or 0
    )
    return StorageOut(
        backend=(settings.storage_backend or "local").lower(),
        storage_usage_bytes=used,
        quota_bytes=quota,
        quota_exceeded=bool(quota and used >= quota),
        paper_count=paper_count,
        file_count=file_count,
    )
