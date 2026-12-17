"""历年真题资料库（阶段一：底座；阶段二：原文提取 + AI 拆题 + 候选审核）。

全部接口仅业务管理员可用（`tenancy.require_admin()`）：普通账号 403、未登录 401。
- 阶段一：试卷元数据（来源/版权/发布状态默认 pilot）、题目卷/答案卷上传与校验、
  鉴权流式读取（记录下载审计）、归档/软删（审计不可删）、存储用量。
- 阶段二：解析批次（`POST /papers/{id}/parse`、解析状态/批次列表）、AI 拆题与
  答案卷匹配（服务 `services/exam_parse.py`）、候选题列表/详情/编辑/忽略（写修订审计）。
  候选题只留在待审池，绝不自动写入正式 `questions`；查重/核定答案/转正/发布/统计在阶段三及以后。
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import date, datetime, time, timezone
from typing import Any
from urllib.parse import quote

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from fastapi.responses import StreamingResponse
from pydantic import ValidationError
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import tenancy
from app.core.config import settings
from app.core.time import now_utc
from app.db.session import get_db
from app.models import (
    ExamPaper,
    ExamPaperFile,
    ExamPaperPage,
    KnowledgeNode,
    ParseBatch,
    ParseQualityReview,
    Question,
    QuestionCandidate,
    Subject,
    SyllabusDocument,
)
from app.models.exam_bank import CandidateRevision
from app.schemas.exam_bank import (
    AuditOut,
    ApproveOut,
    BatchApproveOut,
    BatchListOut,
    BatchOut,
    CandidateApproveIn,
    CandidateDetailOut,
    CandidateListOut,
    CandidateOut,
    CandidateRejectIn,
    CandidateResolveAnswerIn,
    CandidateUpdate,
    DeleteOut,
    FilesUploadOut,
    PagesOut,
    PaperFileOut,
    PaperListOut,
    PaperMetaIn,
    PaperOut,
    PaperUpdate,
    ParseIn,
    ParseStartOut,
    ParseStatusOut,
    PublishIn,
    QualityReviewIn,
    QualityReviewListOut,
    QualityReviewOut,
    RetrieveIn,
    RetrieveItem,
    RetrieveOut,
    SampleIn,
    SampleOut,
    SimilarOut,
    StorageOut,
    SyllabusListOut,
    SyllabusOut,
    UploadResult,
)
from app.services import accounts, ai as ai_service, exam_audit, storage as storage_service
from app.services import exam_dedupe, exam_parse, exam_review, exam_stats
from app.services.exam_bank import (
    UploadValidationError,
    detect_file_kind,
    ext_of,
    sanitize_filename,
)
from app.services.question_dedupe import compute_question_hashes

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


# ===========================================================================
# 阶段二：解析批次 / 候选题审核
# ===========================================================================

_PARSE_RUNNING = ("queued", "running")
_FIELD_FLAGS = ("选项缺失", "分值缺失", "难度未标注", "知识点未标注", "低置信", "题型未识别")


def _ensure_not_parsing(db: Session, paper_id: int) -> None:
    """解析运行期间冻结该卷候选审核操作（方案 §11.5.2）。"""
    running = db.scalar(
        select(ParseBatch.id).where(
            ParseBatch.paper_id == paper_id, ParseBatch.status.in_(_PARSE_RUNNING)
        )
    )
    if running:
        raise HTTPException(409, "试卷解析中，候选审核操作已冻结，请等待解析完成")


def _batch_out(batch: ParseBatch) -> BatchOut:
    return BatchOut.model_validate(batch)


def _candidate_out(cand: QuestionCandidate, batch: ParseBatch | None) -> CandidateOut:
    out = CandidateOut.model_validate(cand)
    out.batch_is_current = bool(batch and batch.is_current)
    return out


def _current_batch_ids(db: Session, batch_ids: set[int]) -> set[int]:
    if not batch_ids:
        return set()
    rows = db.execute(
        select(ParseBatch.id).where(ParseBatch.id.in_(batch_ids), ParseBatch.is_current.is_(True))
    ).all()
    return {int(r[0]) for r in rows}


def _recompute_candidate_flags(cand: QuestionCandidate) -> list[str]:
    """按当前字段重算「字段类」flag；答案/原文类 flag 保持（需核定/转正流程处理）。"""
    flags = [f for f in (cand.review_flags or []) if f not in _FIELD_FLAGS]
    if cand.question_type == "unknown":
        flags.append("题型未识别")
    if cand.question_type in ("single", "multiple") and (
        not cand.options or len(cand.options) < 2
    ):
        flags.append("选项缺失")
    if cand.score is None:
        flags.append("分值缺失")
    if cand.difficulty is None:
        flags.append("难度未标注")
    if not cand.node_ids:
        flags.append("知识点未标注")
    if cand.confidence == "low":
        flags.append("低置信")
    return list(dict.fromkeys(flags))


@router.post("/papers/{paper_id}/parse", response_model=ParseStartOut, status_code=202)
async def start_parse(
    paper_id: int,
    payload: ParseIn,
    request: Request,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
) -> ParseStartOut:
    """触发解析批次（后台执行）：initial 首次 / retry 失败重试 / reparse 重新解析。"""
    tenancy.require_admin()
    paper = _get_paper(db, paper_id)
    if paper.status == "archived":
        raise HTTPException(409, "已归档试卷不能解析")
    if paper.copyright_status == "restricted":
        raise HTTPException(409, "版权状态为 restricted（受限）的试卷不执行解析")

    running = db.scalar(
        select(ParseBatch.id).where(
            ParseBatch.paper_id == paper.id, ParseBatch.status.in_(_PARSE_RUNNING)
        )
    )
    if running:
        raise HTTPException(409, "该试卷已有解析任务进行中，请等待完成")

    batches = db.scalars(
        select(ParseBatch)
        .where(ParseBatch.paper_id == paper.id)
        .order_by(ParseBatch.batch_no.desc(), ParseBatch.id.desc())
    ).all()
    last = batches[0] if batches else None
    current = next((b for b in batches if b.is_current), None)
    has_succeeded = current is not None or any(b.status == "succeeded" for b in batches)
    mode = payload.mode
    reason = (payload.reason or "").strip() or None

    if last is None:
        if mode not in (None, "initial"):
            raise HTTPException(400, "尚无解析记录，首次解析必须使用 initial 模式")
        purpose = "initial"
    elif not has_succeeded:
        if mode not in (None, "retry", "initial"):
            raise HTTPException(400, "上一次解析未成功，请使用 retry 模式重试")
        purpose = "retry"
    else:
        if mode != "reparse":
            raise HTTPException(
                400, "该试卷已有成功解析批次；重新解析必须指定 mode=reparse 并填写原因 reason"
            )
        if not reason:
            raise HTTPException(422, "重新解析必须填写原因 reason（将记录到批次与审计）")
        cur_model = current.model_id if current else None
        cur_prompt = current.prompt_version if current else exam_parse.PROMPT_VERSION
        if payload.model_id and payload.model_id.strip() and payload.model_id.strip() != cur_model:
            purpose = "model_change"
        elif payload.prompt_version and payload.prompt_version.strip() != cur_prompt:
            purpose = "prompt_change"
        else:
            purpose = "reparse"

    model_id = (payload.model_id or "").strip() or None
    if model_id is None:
        model_id = (settings.exam_parse_model or "").strip() or None
    if model_id:
        known = {m.id for m in ai_service.get_models(db) if m.configured}
        if model_id not in known:
            raise HTTPException(422, "model_id 不存在或对应模型未配置可用密钥")
    prompt_version = (payload.prompt_version or "").strip() or exam_parse.PROMPT_VERSION
    if prompt_version not in exam_parse.PROMPT_VERSIONS:
        raise HTTPException(
            422, f"prompt_version 仅支持：{', '.join(exam_parse.PROMPT_VERSIONS)}"
        )

    actor_id, actor_name = _actor(request, db)
    batch = ParseBatch(
        paper_id=paper.id,
        batch_no=(last.batch_no if last else 0) + 1,
        purpose=purpose,
        status="queued",
        is_current=False,
        model_id=model_id,
        prompt_version=prompt_version,
        schema_version=exam_parse.SCHEMA_VERSION,
        parent_batch_id=last.id if last else None,
        trigger_reason=reason,
        triggered_by=actor_id,
        config={
            "requested_by": actor_name,
            "chunk_chars": int(settings.exam_parse_chunk_chars),
            "source_paper_status": paper.status,
        },
    )
    db.add(batch)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "该试卷已有解析任务进行中，请等待完成") from exc
    db.refresh(batch)

    exam_audit.log_event(
        "parse_start",
        paper.id,
        actor_id=actor_id,
        actor_name=actor_name,
        ip=_client_ip(request),
        batch_no=batch.batch_no,
        purpose=batch.purpose,
        model_id=model_id,
        prompt_version=prompt_version,
        reason=reason,
    )
    background_tasks.add_task(exam_parse.run_parse_batch, batch.id)
    return ParseStartOut(batch=_batch_out(batch))


@router.get("/papers/{paper_id}/parse-status", response_model=ParseStatusOut)
def parse_status(paper_id: int, db: Session = Depends(get_db)) -> ParseStatusOut:
    tenancy.require_admin()
    paper = _get_paper(db, paper_id)
    batches = db.scalars(
        select(ParseBatch)
        .where(ParseBatch.paper_id == paper.id)
        .order_by(ParseBatch.batch_no.desc(), ParseBatch.id.desc())
    ).all()
    latest = batches[0] if batches else None
    current = next((b for b in batches if b.is_current), None)
    running = any(b.status in _PARSE_RUNNING for b in batches)
    return ParseStatusOut(
        paper_id=paper.id,
        paper_status=paper.status,
        current_batch_id=paper.current_batch_id,
        running=running,
        current_batch=_batch_out(current) if current else None,
        latest_batch=_batch_out(latest) if latest else None,
    )


@router.get("/papers/{paper_id}/batches", response_model=BatchListOut)
def list_batches(paper_id: int, db: Session = Depends(get_db)) -> BatchListOut:
    tenancy.require_admin()
    _get_paper(db, paper_id)
    batches = db.scalars(
        select(ParseBatch)
        .where(ParseBatch.paper_id == paper_id)
        .order_by(ParseBatch.batch_no.desc(), ParseBatch.id.desc())
    ).all()
    items = [_batch_out(b) for b in batches]
    return BatchListOut(paper_id=paper_id, total=len(items), items=items)


@router.get("/candidates", response_model=CandidateListOut)
def list_candidates(
    paper_id: int | None = Query(None),
    batch_id: int | None = Query(None),
    include_history: bool = Query(False),
    status: str | None = Query(None),
    flag: str | None = Query(None, max_length=40),
    q: str | None = Query(None, max_length=100),
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=200),
    db: Session = Depends(get_db),
) -> CandidateListOut:
    """候选题列表：默认只返回当前生效批次；include_history/batch_id 可只读查看历史批次。"""
    tenancy.require_admin()
    stmt = select(QuestionCandidate)
    resolved_batch_id: int | None = None
    if batch_id is not None:
        batch = db.get(ParseBatch, batch_id)
        if not batch:
            raise HTTPException(404, "解析批次不存在")
        if paper_id is not None and batch.paper_id != paper_id:
            raise HTTPException(400, "批次不属于该试卷")
        stmt = stmt.where(QuestionCandidate.batch_id == batch_id)
        resolved_batch_id = batch_id
    elif paper_id is not None:
        paper = _get_paper(db, paper_id)
        if not include_history:
            if paper.current_batch_id is None:
                return CandidateListOut(total=0, page=page, size=size, batch_id=None, items=[])
            stmt = stmt.where(QuestionCandidate.batch_id == paper.current_batch_id)
            resolved_batch_id = paper.current_batch_id
        else:
            stmt = stmt.where(QuestionCandidate.paper_id == paper.id)
    elif not include_history:
        stmt = stmt.join(ParseBatch, ParseBatch.id == QuestionCandidate.batch_id).where(
            ParseBatch.is_current.is_(True)
        )
    if status:
        stmt = stmt.where(QuestionCandidate.status == status)
    if q:
        stmt = stmt.where(QuestionCandidate.stem.contains(q.strip()))
    ordered = stmt.order_by(
        QuestionCandidate.created_at.asc(),
        QuestionCandidate.paper_id.asc(),
        QuestionCandidate.id.asc(),
    )
    if flag:
        # SQLite 的 JSON 列按 ASCII 转义存储，中文 flag 不能用 LIKE；按当前筛选结果精确过滤
        all_rows = db.scalars(ordered.limit(5000)).all()
        filtered = [r for r in all_rows if flag in (r.review_flags or [])]
        total = len(filtered)
        start = (page - 1) * size
        rows = filtered[start : start + size]
    else:
        total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        rows = db.scalars(ordered.offset((page - 1) * size).limit(size)).all()
    current_ids = _current_batch_ids(db, {r.batch_id for r in rows})
    items = []
    for r in rows:
        out = CandidateOut.model_validate(r)
        out.batch_is_current = r.batch_id in current_ids
        items.append(out)
    return CandidateListOut(
        total=total, page=page, size=size, batch_id=resolved_batch_id, items=items
    )


def _get_candidate(db: Session, candidate_id: int) -> QuestionCandidate:
    cand = db.get(QuestionCandidate, candidate_id)
    if not cand:
        raise HTTPException(404, "候选题不存在")
    return cand


@router.get("/candidates/{candidate_id}", response_model=CandidateDetailOut)
def get_candidate(candidate_id: int, db: Session = Depends(get_db)) -> CandidateDetailOut:
    tenancy.require_admin()
    cand = _get_candidate(db, candidate_id)
    batch = db.get(ParseBatch, cand.batch_id)
    revisions = db.scalars(
        select(CandidateRevision)
        .where(CandidateRevision.candidate_id == cand.id)
        .order_by(CandidateRevision.id.asc())
    ).all()
    out = CandidateDetailOut.model_validate(cand)
    out.batch_is_current = bool(batch and batch.is_current)
    out.revisions = [
        {
            "id": r.id,
            "action": r.action,
            "batch_id": r.batch_id,
            "actor_id": r.actor_id,
            "actor_name": r.actor_name,
            "diff": r.diff,
            "note": r.note,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in revisions
    ]
    return out


@router.patch("/candidates/{candidate_id}", response_model=CandidateDetailOut)
def update_candidate(
    candidate_id: int,
    payload: CandidateUpdate,
    request: Request,
    db: Session = Depends(get_db),
) -> CandidateDetailOut:
    """管理员编辑候选题（题干/选项/解析/题型/分值/难度/章节/知识点/题号）。

    不改答案/答案来源（阶段三「核定答案」）、不改 parsed_snapshot；每次实际变化写 candidate_revisions。
    """
    tenancy.require_admin()
    cand = _get_candidate(db, candidate_id)
    if cand.status == "superseded":
        raise HTTPException(409, "该候选题已被新解析批次替代（只读保留），不可编辑")
    if cand.status == "rejected":
        raise HTTPException(409, "该候选题已忽略，不可再编辑")
    _ensure_not_parsing(db, cand.paper_id)
    data = payload.model_dump(exclude_unset=True)
    if not data:
        return get_candidate(candidate_id, db)

    actor_id, actor_name = _actor(request, db)
    diff: dict[str, Any] = {}
    if "node_ids" in data:
        node_ids = list(dict.fromkeys(int(n) for n in (data["node_ids"] or [])))
        if node_ids:
            subject_id = cand.subject_id
            valid = {
                int(r[0])
                for r in db.execute(
                    select(KnowledgeNode.id).where(
                        KnowledgeNode.id.in_(node_ids), KnowledgeNode.subject_id == subject_id
                    )
                ).all()
            }
            if len(valid) != len(node_ids):
                raise HTTPException(400, "存在不属于该科目的知识点 id")
        data["node_ids"] = node_ids or None
    if "options" in data:
        options_in = data["options"]
        if options_in is not None:
            keys = [o["key"] for o in options_in]
            if len(keys) != len(set(keys)):
                raise HTTPException(400, "选项 key 不能重复")
            data["options"] = [{"key": o["key"], "text": o["text"]} for o in options_in] or None
    if "stem" in data:
        stem = (data["stem"] or "").strip()
        if not stem:
            raise HTTPException(422, "题干不能为空")
        data["stem"] = stem
    if "seq" in data:
        data["seq"] = (data["seq"] or "").strip() or None
    if "section" in data:
        data["section"] = (data["section"] or "").strip() or None
    if "analysis" in data and data["analysis"] is not None:
        data["analysis"] = data["analysis"].strip() or None

    old_status = cand.status
    for key, value in data.items():
        before = getattr(cand, key)
        if before != value:
            diff[key] = {"before": before, "after": value}
            setattr(cand, key, value)
    if "stem" in diff:
        stem = cand.stem
        cand.norm_hash, cand.simhash = compute_question_hashes(stem)
        cand.stem_hash = hashlib.sha256("".join(stem.split()).encode("utf-8")).hexdigest()
    if "analysis" in diff:
        cand.analysis_origin = "manual" if cand.analysis else None

    flags = _recompute_candidate_flags(cand)
    if flags != list(cand.review_flags or []):
        cand.review_flags = flags
    if old_status in ("pending", "needs_review"):
        new_status = "needs_review" if cand.review_flags else "pending"
        if new_status != old_status:
            diff["status"] = {"before": old_status, "after": new_status}
            cand.status = new_status

    if not diff:
        return get_candidate(candidate_id, db)

    # 已转正候选：同步更新对应正式题目（写 sync_question 审计）
    synced_question: Question | None = None
    if cand.status == "approved" and cand.approved_question_id:
        q = db.get(Question, cand.approved_question_id)
        if q is not None:
            paper = db.get(ExamPaper, cand.paper_id)
            subject = db.get(Subject, cand.subject_id or (paper.subject_id if paper else 0))
            synced_question = q
            if "stem" in diff:
                q.stem = cand.stem
                q.norm_hash, q.simhash = compute_question_hashes(cand.stem)
                q.stem_hash = hashlib.sha256("".join(cand.stem.split()).encode("utf-8")).hexdigest()
            if "options" in diff:
                q.options = cand.options
            if "analysis" in diff:
                q.analysis = cand.analysis
            if "question_type" in diff:
                q.type = cand.question_type
            if "difficulty" in diff:
                q.difficulty = cand.difficulty or 3
            if "score" in diff:
                q.score = cand.score if cand.score is not None else 2.0
            if "node_ids" in diff:
                if cand.node_ids:
                    valid_nodes = db.scalars(
                        select(KnowledgeNode).where(
                            KnowledgeNode.id.in_(cand.node_ids),
                            KnowledgeNode.subject_id == (cand.subject_id or (paper.subject_id if paper else 0)),
                        )
                    ).all()
                    q.nodes = list(valid_nodes)
                else:
                    q.nodes = []
            if "seq" in diff or "section" in diff:
                q.source = exam_review._source_label(paper, subject, cand.seq) if paper else q.source
            diff["synced_question_id"] = q.id

    db.add(
        CandidateRevision(
            candidate_id=cand.id,
            paper_id=cand.paper_id,
            batch_id=cand.batch_id,
            action="sync_question" if synced_question is not None else "edit",
            actor_id=actor_id,
            actor_name=actor_name,
            diff=diff,
            note="已转正候选题编辑同步正式题目" if synced_question is not None else None,
        )
    )
    db.commit()
    db.refresh(cand)
    exam_audit.log_event(
        "sync_question" if synced_question is not None else "candidate_edit",
        cand.paper_id,
        actor_id=actor_id,
        actor_name=actor_name,
        ip=_client_ip(request),
        candidate_id=cand.id,
        question_id=synced_question.id if synced_question is not None else None,
        fields=sorted(k for k in diff.keys() if k not in ("status", "synced_question_id")),
    )
    return get_candidate(candidate_id, db)


@router.post("/candidates/{candidate_id}/reject", response_model=CandidateDetailOut)
def reject_candidate(
    candidate_id: int,
    request: Request,
    payload: CandidateRejectIn | None = None,
    db: Session = Depends(get_db),
) -> CandidateDetailOut:
    """忽略候选题（不删除、只改状态，审计保留；忽略后不进正式题库）。"""
    tenancy.require_admin()
    cand = _get_candidate(db, candidate_id)
    if cand.status == "superseded":
        raise HTTPException(409, "该候选题已被新解析批次替代（只读保留），不可操作")
    if cand.status == "approved":
        raise HTTPException(409, "已转正候选题不可忽略")
    _ensure_not_parsing(db, cand.paper_id)
    if cand.status == "rejected":
        return get_candidate(candidate_id, db)
    reason = ((payload.reason if payload else None) or "").strip() or None
    actor_id, actor_name = _actor(request, db)
    before = cand.status
    cand.status = "rejected"
    cand.reviewed_by = actor_id
    cand.reviewed_at = now_utc()
    if reason:
        cand.review_note = reason
    db.add(
        CandidateRevision(
            candidate_id=cand.id,
            paper_id=cand.paper_id,
            batch_id=cand.batch_id,
            action="reject",
            actor_id=actor_id,
            actor_name=actor_name,
            diff={"status": {"before": before, "after": "rejected"}},
            note=reason,
        )
    )
    db.commit()
    exam_audit.log_event(
        "candidate_reject",
        cand.paper_id,
        actor_id=actor_id,
        actor_name=actor_name,
        ip=_client_ip(request),
        candidate_id=cand.id,
        reason=reason,
    )
    return get_candidate(candidate_id, db)


# ===========================================================================
# 阶段三：查重 / 核定答案 / 转正 / 发布 / 溯源 / 抽样核验 / 质量统计
# ===========================================================================


@router.get("/candidates/{candidate_id}/similar", response_model=SimilarOut)
def candidate_similar(candidate_id: int, db: Session = Depends(get_db)) -> SimilarOut:
    """与某候选重复（精确/近似）的题库题与其他试卷当前批次候选。"""
    tenancy.require_admin()
    cand = _get_candidate(db, candidate_id)
    data = exam_dedupe.similar_for_candidate(db, cand)
    return SimilarOut(**data)


@router.post("/candidates/{candidate_id}/resolve-answer", response_model=CandidateDetailOut)
def resolve_candidate_answer(
    candidate_id: int,
    payload: CandidateResolveAnswerIn,
    request: Request,
    db: Session = Depends(get_db),
) -> CandidateDetailOut:
    """人工核定答案（→ answer_origin='manual'），必须填写核定依据 note。"""
    tenancy.require_admin()
    cand = _get_candidate(db, candidate_id)
    _ensure_not_parsing(db, cand.paper_id)
    actor_id, actor_name = _actor(request, db)
    exam_review.resolve_answer(
        db,
        cand,
        answer=payload.answer,
        note=payload.note,
        answer_file_id=payload.answer_file_id,
        answer_page_no=payload.answer_page_no,
        answer_raw_text=payload.answer_raw_text,
        actor_id=actor_id,
        actor_name=actor_name,
        ip=_client_ip(request),
    )
    return get_candidate(candidate_id, db)


@router.post("/candidates/{candidate_id}/approve", response_model=ApproveOut)
def approve_candidate_endpoint(
    candidate_id: int,
    request: Request,
    payload: CandidateApproveIn | None = None,
    db: Session = Depends(get_db),
) -> ApproveOut:
    """审核通过 → 转正为正式题目（pilot 卷写 is_active=False）。"""
    tenancy.require_admin()
    cand = _get_candidate(db, candidate_id)
    _ensure_not_parsing(db, cand.paper_id)
    body = payload or CandidateApproveIn()
    actor_id, actor_name = _actor(request, db)
    q, created = exam_review.approve_candidate(
        db,
        cand,
        force=body.force,
        reason=body.reason,
        no_official_answer=body.no_official_answer,
        note=body.note,
        actor_id=actor_id,
        actor_name=actor_name,
        ip=_client_ip(request),
    )
    return ApproveOut(
        candidate_id=cand.id,
        question_id=q.id,
        created=created,
        is_active=bool(q.is_active),
        message="已转正（试卷为试点态，普通用户暂不可见）" if not q.is_active else "已转正",
    )


@router.post("/papers/{paper_id}/approve-clean", response_model=BatchApproveOut)
def approve_clean_endpoint(
    paper_id: int, request: Request, db: Session = Depends(get_db)
) -> BatchApproveOut:
    """批量通过当前生效批次中无 flag、非重复、答案完整的候选题。"""
    tenancy.require_admin()
    paper = _get_paper(db, paper_id)
    _ensure_not_parsing(db, paper.id)
    actor_id, actor_name = _actor(request, db)
    result = exam_review.batch_approve_clean(
        db, paper, actor_id=actor_id, actor_name=actor_name, ip=_client_ip(request)
    )
    return BatchApproveOut(**result)


@router.post("/papers/{paper_id}/publish", response_model=PaperOut)
def publish_paper_endpoint(
    paper_id: int,
    payload: PublishIn,
    request: Request,
    db: Session = Depends(get_db),
) -> PaperOut:
    """发布整卷：pilot → published，并把该卷已转正题批量置 is_active=True。"""
    tenancy.require_admin()
    paper = _get_paper(db, paper_id)
    actor_id, actor_name = _actor(request, db)
    exam_review.publish_paper(
        db, paper, confirm=payload.confirm, actor_id=actor_id, actor_name=actor_name, ip=_client_ip(request)
    )
    return _paper_out(db, paper, with_files=True)


@router.post("/papers/{paper_id}/unpublish", response_model=PaperOut)
def unpublish_paper_endpoint(
    paper_id: int, request: Request, db: Session = Depends(get_db)
) -> PaperOut:
    """取消发布：published → pilot，转正题批量置 is_active=False（不删题、不回退审核）。"""
    tenancy.require_admin()
    paper = _get_paper(db, paper_id)
    actor_id, actor_name = _actor(request, db)
    exam_review.unpublish_paper(
        db, paper, actor_id=actor_id, actor_name=actor_name, ip=_client_ip(request)
    )
    return _paper_out(db, paper, with_files=True)


@router.get("/trace/candidate/{candidate_id}")
def trace_candidate_endpoint(candidate_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    tenancy.require_admin()
    cand = _get_candidate(db, candidate_id)
    return exam_review.trace_of_candidate(db, cand)


@router.get("/trace/question/{question_id}")
def trace_question_endpoint(question_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    tenancy.require_admin()
    return exam_review.trace_of_question(db, question_id)


# ---------------- 抽样核验 ----------------


@router.post("/papers/{paper_id}/sample", response_model=SampleOut)
def sample_paper_endpoint(
    paper_id: int,
    payload: SampleIn,
    request: Request,
    db: Session = Depends(get_db),
) -> SampleOut:
    tenancy.require_admin()
    paper = _get_paper(db, paper_id)
    actor_id, actor_name = _actor(request, db)
    data = exam_review.create_sample(
        db,
        paper,
        ratio=payload.ratio,
        n=payload.n,
        actor_id=actor_id,
        actor_name=actor_name,
        ip=_client_ip(request),
    )
    return SampleOut(**data)


@router.get("/quality/reviews", response_model=QualityReviewListOut)
def list_quality_reviews(
    status: str | None = Query(None),
    paper_id: int | None = Query(None),
    sample_batch_no: str | None = Query(None),
    db: Session = Depends(get_db),
) -> QualityReviewListOut:
    tenancy.require_admin()
    if status and status not in ("pending", "done"):
        raise HTTPException(422, "status 仅支持 pending / done")
    stmt = select(ParseQualityReview)
    if status:
        stmt = stmt.where(ParseQualityReview.status == status)
    if paper_id:
        stmt = stmt.where(ParseQualityReview.paper_id == paper_id)
    if sample_batch_no:
        stmt = stmt.where(ParseQualityReview.sample_batch_no == sample_batch_no)
    rows = db.scalars(stmt.order_by(ParseQualityReview.id.desc()).limit(1000)).all()
    items: list[QualityReviewOut] = []
    for r in rows:
        out = QualityReviewOut.model_validate(r)
        cand = db.get(QuestionCandidate, r.candidate_id)
        if cand:
            out.candidate_stem = (cand.stem or "")[:200]
            out.candidate_seq = cand.seq
            out.candidate_question_type = cand.question_type
        items.append(out)
    return QualityReviewListOut(total=len(items), items=items)


def _get_review(db: Session, review_id: int) -> ParseQualityReview:
    review = db.get(ParseQualityReview, review_id)
    if not review:
        raise HTTPException(404, "抽样核验记录不存在")
    return review


@router.post("/quality/reviews/{review_id}", response_model=QualityReviewOut)
def submit_quality_review_endpoint(
    review_id: int,
    payload: QualityReviewIn,
    request: Request,
    db: Session = Depends(get_db),
) -> QualityReviewOut:
    tenancy.require_admin()
    review = _get_review(db, review_id)
    _ensure_not_parsing(db, review.paper_id)
    actor_id, actor_name = _actor(request, db)
    verdict = {"stem": payload.stem, "answer": payload.answer}
    if payload.options is not None:
        verdict["options"] = payload.options
    exam_review.submit_quality_review(
        db,
        review,
        verdict=verdict,
        note=payload.note,
        verifier_id=actor_id,
        verifier_name=actor_name,
        ip=_client_ip(request),
    )
    out = QualityReviewOut.model_validate(review)
    cand = db.get(QuestionCandidate, review.candidate_id)
    if cand:
        out.candidate_stem = (cand.stem or "")[:200]
        out.candidate_seq = cand.seq
        out.candidate_question_type = cand.question_type
    return out


@router.get("/quality/stats")
def quality_stats_endpoint(
    subject_id: int | None = Query(None),
    paper_id: int | None = Query(None),
    paper_kind: str | None = Query(None),
    model: str | None = Query(None),
    prompt_version: str | None = Query(None),
    batch_no: int | None = Query(None),
    date_from: date | None = Query(None),
    date_to: date | None = Query(None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """AI 解析质量统计（双口径：修订率 + 抽样严格正确率/加权得分/题级全对率）。"""
    tenancy.require_admin()
    dt_from = datetime.combine(date_from, time.min, tzinfo=timezone.utc) if date_from else None
    dt_to = datetime.combine(date_to, time.max, tzinfo=timezone.utc) if date_to else None
    return exam_review.quality_stats(
        db,
        subject_id=subject_id,
        paper_id=paper_id,
        paper_kind=paper_kind,
        model=model,
        prompt_version=prompt_version,
        batch_no=batch_no,
        date_from=dt_from,
        date_to=dt_to,
    )


# ===========================================================================
# 阶段五：官方真题统计 / 检索 / 考纲
# ===========================================================================


def _stats_filters(
    subject_id: int | None, year_from: int | None, year_to: int | None
) -> dict[str, int | None]:
    return {"subject_id": subject_id, "year_from": year_from, "year_to": year_to}


@router.get("/stats/overview")
def stats_overview_endpoint(
    subject_id: int | None = Query(None),
    year_from: int | None = Query(None, ge=1990, le=2100),
    year_to: int | None = Query(None, ge=1990, le=2100),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    tenancy.require_admin()
    return exam_stats.overview(db, **_stats_filters(subject_id, year_from, year_to))


@router.get("/stats/nodes")
def stats_nodes_endpoint(
    subject_id: int | None = Query(None),
    year_from: int | None = Query(None, ge=1990, le=2100),
    year_to: int | None = Query(None, ge=1990, le=2100),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    tenancy.require_admin()
    return exam_stats.nodes_stats(db, **_stats_filters(subject_id, year_from, year_to))


@router.get("/stats/types")
def stats_types_endpoint(
    subject_id: int | None = Query(None),
    year_from: int | None = Query(None, ge=1990, le=2100),
    year_to: int | None = Query(None, ge=1990, le=2100),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    tenancy.require_admin()
    return exam_stats.types_stats(db, **_stats_filters(subject_id, year_from, year_to))


@router.get("/stats/difficulty")
def stats_difficulty_endpoint(
    subject_id: int | None = Query(None),
    year_from: int | None = Query(None, ge=1990, le=2100),
    year_to: int | None = Query(None, ge=1990, le=2100),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    tenancy.require_admin()
    return exam_stats.difficulty_stats(db, **_stats_filters(subject_id, year_from, year_to))


@router.get("/stats/trend")
def stats_trend_endpoint(
    subject_id: int | None = Query(None),
    year_from: int | None = Query(None, ge=1990, le=2100),
    year_to: int | None = Query(None, ge=1990, le=2100),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    tenancy.require_admin()
    return exam_stats.trend_stats(db, **_stats_filters(subject_id, year_from, year_to))


@router.get("/stats/sources")
def stats_sources_endpoint(
    subject_id: int | None = Query(None),
    year_from: int | None = Query(None, ge=1990, le=2100),
    year_to: int | None = Query(None, ge=1990, le=2100),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    tenancy.require_admin()
    return exam_stats.sources_stats(db, **_stats_filters(subject_id, year_from, year_to))


@router.get("/stats/pilot")
def stats_pilot_endpoint(
    subject_id: int | None = Query(None), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """试点卷统计单列（未发布，不计入官方真题统计）。"""
    tenancy.require_admin()
    return exam_stats.pilot_stats(db, subject_id=subject_id)


@router.post("/retrieve", response_model=RetrieveOut)
def retrieve_endpoint(payload: RetrieveIn, db: Session = Depends(get_db)) -> RetrieveOut:
    """真题检索：默认只返回已发布试卷的启用题；include_pilot 仅管理员内部使用。"""
    tenancy.require_admin()
    if not db.get(Subject, payload.subject_id):
        raise HTTPException(404, "科目不存在")
    if payload.include_pilot:
        # 试点结果单独标记，不混入普通检索
        pass
    items = exam_stats.retrieve(
        db,
        subject_id=payload.subject_id,
        year_from=payload.year_from,
        year_to=payload.year_to,
        years=payload.years,
        node_ids=payload.node_ids,
        types=payload.types,
        difficulty_min=payload.difficulty_min,
        difficulty_max=payload.difficulty_max,
        source_type=payload.source_type,
        keyword=payload.keyword,
        exclude_ids=payload.exclude_ids,
        include_pilot=payload.include_pilot,
        limit=payload.limit,
    )
    return RetrieveOut(total=len(items), items=[RetrieveItem(**it) for it in items])


@router.post("/syllabus", response_model=SyllabusOut, status_code=201)
async def create_syllabus(
    request: Request,
    subject_id: int = Form(...),
    title: str = Form(...),
    year: int | None = Form(None),
    source_note: str | None = Form(None),
    source_org: str | None = Form(None),
    copyright_status: str = Form("unknown"),
    rights_holder: str | None = Form(None),
    license_note: str | None = Form(None),
    file: UploadFile | None = File(None),
    db: Session = Depends(get_db),
) -> SyllabusOut:
    """上传考试大纲（PDF/DOCX/TXT），尽力提取纯文本留档。"""
    tenancy.require_admin()
    if not db.get(Subject, subject_id):
        raise HTTPException(404, "科目不存在")
    title_clean = (title or "").strip()
    if not title_clean:
        raise HTTPException(422, "考纲标题不能为空")
    if copyright_status not in ("public_domain", "authorized", "internal_use", "unknown", "restricted"):
        raise HTTPException(422, "版权状态不合法")
    if copyright_status == "authorized" and not (rights_holder or "").strip():
        raise HTTPException(422, "版权状态为 authorized 时必须填写权利人 rights_holder")
    doc = SyllabusDocument(
        subject_id=subject_id,
        year=year,
        title=title_clean,
        source_note=_opt(source_note),
        source_org=_opt(source_org),
        copyright_status=copyright_status,
        rights_holder=_opt(rights_holder),
        license_note=_opt(license_note),
    )
    actor_id, actor_name = _actor(request, db)
    doc.created_by = actor_id
    if file is not None and (file.filename or "").strip():
        filename = sanitize_filename(file.filename)
        data = await file.read(_max_file_bytes() + 1)
        if len(data) > _max_file_bytes():
            raise HTTPException(413, f"文件超过上限 {settings.exam_upload_max_mb} MB")
        if not data:
            raise HTTPException(400, "文件是空的")
        ext = ext_of(filename)
        key = f"syllabus/{uuid.uuid4().hex}{ext}"
        backend = _get_storage_or_503()
        try:
            backend.save(key, data, file.content_type or "application/octet-stream")
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(500, f"保存考纲文件失败：{exc}") from exc
        doc.filename = filename
        doc.storage_backend = backend.name
        doc.storage_key = key
        doc.mime = file.content_type
        doc.size = len(data)
        doc.sha256 = hashlib.sha256(data).hexdigest()
        text = exam_stats.extract_syllabus_text(data, filename)
        doc.content_md = text or None
    db.add(doc)
    db.commit()
    db.refresh(doc)
    exam_audit.log_event(
        "syllabus_create",
        None,
        actor_id=actor_id,
        actor_name=actor_name,
        ip=_client_ip(request),
        syllabus_id=doc.id,
        subject_id=subject_id,
        title=title_clean,
    )
    return SyllabusOut.model_validate(doc)


@router.get("/syllabus", response_model=SyllabusListOut)
def list_syllabus(
    subject_id: int | None = Query(None), db: Session = Depends(get_db)
) -> SyllabusListOut:
    tenancy.require_admin()
    stmt = select(SyllabusDocument)
    if subject_id:
        stmt = stmt.where(SyllabusDocument.subject_id == subject_id)
    rows = db.scalars(stmt.order_by(SyllabusDocument.id.desc()).limit(500)).all()
    return SyllabusListOut(total=len(rows), items=[SyllabusOut.model_validate(r) for r in rows])
