from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..config import now, settings
from ..db import get_db
from ..models import AppSetting
from ..security import ROLE_LABELS, require_admin_user
from ..version import CHANGELOG, VERSION

public = APIRouter(prefix="/api/app", tags=["app"])
admin = APIRouter(prefix="/api/admin", tags=["app"])


class AppInfoIn(BaseModel):
    name: str
    subtitle: str = ""


def ensure_app_setting() -> None:
    """启动时写入默认软件名称，避免首次并发请求重复创建。"""
    from ..db import SessionLocal

    with SessionLocal() as db:
        if db.get(AppSetting, 1) is None:
            db.add(
                AppSetting(id=1, name=settings.app_name, subtitle=settings.app_subtitle)
            )
            db.commit()


def get_app_setting(db: Session) -> AppSetting:
    row = db.get(AppSetting, 1)
    if row is None:
        row = AppSetting(id=1, name=settings.app_name, subtitle=settings.app_subtitle)
        db.add(row)
        db.commit()
        db.refresh(row)
    return row


@public.get("/info")
def app_info(db: Session = Depends(get_db)):
    row = get_app_setting(db)
    return {
        "name": row.name or settings.app_name,
        "subtitle": row.subtitle,
        "version": VERSION,
        "developer": settings.app_developer,
        "changelog": CHANGELOG,
        "roles": [{"value": value, "label": label} for value, label in ROLE_LABELS.items()],
    }


@admin.put("/app-info", dependencies=[Depends(require_admin_user)])
def update_app_info(payload: AppInfoIn, db: Session = Depends(get_db)):
    name = payload.name.strip()
    subtitle = payload.subtitle.strip()
    if not name:
        raise HTTPException(status_code=400, detail="软件名称不能为空")
    if len(name) > 40:
        raise HTTPException(status_code=400, detail="软件名称不能超过 40 个字符")
    if len(subtitle) > 60:
        raise HTTPException(status_code=400, detail="副标题不能超过 60 个字符")

    row = get_app_setting(db)
    row.name = name
    row.subtitle = subtitle
    row.updated_at = now()
    db.commit()
    return {"ok": True, "name": row.name, "subtitle": row.subtitle}
