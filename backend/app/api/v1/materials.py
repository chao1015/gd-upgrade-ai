"""复习资料（网盘链接）：管理员维护全局资料，所有登录账号只读并点击跳转。

- 读：任何登录账号可见所有已上架（is_active=True）资料；管理员可带
  `include_inactive=true` 查看已下架资料。
- 写：新增 / 修改 / 删除仅业务管理员（`tenancy.require_admin()`），
  普通账号 403、未登录 401。
- 链接只接受 http/https，避免 javascript: 等协议被渲染成可点击链接。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import tenancy
from app.db.session import get_db
from app.models import StudyMaterial
from app.schemas.content import (
    MaterialCreate,
    MaterialOut,
    MaterialUpdate,
    detect_provider,
)

router = APIRouter(prefix="/materials", tags=["materials"])


def _clean_optional(value: str | None) -> str | None:
    text = (value or "").strip()
    return text or None


@router.get("", response_model=list[MaterialOut])
def list_materials(
    include_inactive: bool = Query(False),
    db: Session = Depends(get_db),
) -> list[StudyMaterial]:
    stmt = select(StudyMaterial).order_by(
        StudyMaterial.sort_order, StudyMaterial.id.desc()
    )
    # 普通账号强制只看上架资料；管理员才允许 include_inactive
    if not include_inactive or tenancy.current_uid.get() is not None:
        stmt = stmt.where(StudyMaterial.is_active.is_(True))
    return list(db.scalars(stmt).all())


@router.post("", response_model=MaterialOut, status_code=201)
def create_material(
    payload: MaterialCreate, db: Session = Depends(get_db)
) -> StudyMaterial:
    tenancy.require_admin()
    data = payload.model_dump()
    data["provider"] = _clean_optional(data.get("provider")) or detect_provider(data["url"])
    data["category"] = _clean_optional(data.get("category"))
    data["description"] = _clean_optional(data.get("description"))
    material = StudyMaterial(**data)
    db.add(material)
    db.commit()
    db.refresh(material)
    return material


@router.patch("/{material_id}", response_model=MaterialOut)
def update_material(
    material_id: int, payload: MaterialUpdate, db: Session = Depends(get_db)
) -> StudyMaterial:
    tenancy.require_admin()
    material = db.get(StudyMaterial, material_id)
    if not material:
        raise HTTPException(404, "资料不存在")
    tenancy.require_shared_owner(material)

    data = payload.model_dump(exclude_unset=True)
    provider_given = bool(_clean_optional(data.get("provider")))
    url_changed = data.get("url") is not None
    for key, value in data.items():
        if key in ("provider", "category", "description"):
            value = _clean_optional(value)
        setattr(material, key, value)
    # 改了链接又没手动指定网盘类型时，按新链接重新识别
    if (url_changed and not provider_given) or not material.provider:
        material.provider = detect_provider(material.url)
    db.commit()
    db.refresh(material)
    return material


@router.delete("/{material_id}")
def delete_material(material_id: int, db: Session = Depends(get_db)) -> dict:
    tenancy.require_admin()
    material = db.get(StudyMaterial, material_id)
    if not material:
        raise HTTPException(404, "资料不存在")
    tenancy.require_shared_owner(material)
    db.delete(material)
    db.commit()
    return {"deleted": True}
