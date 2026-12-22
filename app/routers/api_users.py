from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User
from ..security import ROLE_LABELS, hash_password, require_admin_user

router = APIRouter(
    prefix="/api/admin/users",
    tags=["users"],
    dependencies=[Depends(require_admin_user)],
)

USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD_LEN = 6


class UserIn(BaseModel):
    username: str
    display_name: str = ""
    password: str
    role: str = "viewer"


class UserPatch(BaseModel):
    display_name: str | None = None
    password: str | None = None
    role: str | None = None
    active: bool | None = None


def _serialize(user: User) -> dict:
    return {
        "id": user.id,
        "username": user.username,
        "display_name": user.display_name or user.username,
        "role": user.role,
        "role_label": ROLE_LABELS.get(user.role, user.role),
        "active": user.active,
        "last_login_at": (
            user.last_login_at.strftime("%Y-%m-%d %H:%M") if user.last_login_at else ""
        ),
        "created_at": user.created_at.strftime("%Y-%m-%d"),
    }


def _check_role(role: str) -> str:
    if role not in ROLE_LABELS:
        raise HTTPException(status_code=400, detail="角色无效")
    return role


def _check_password(password: str) -> str:
    if len(password) < MIN_PASSWORD_LEN:
        raise HTTPException(
            status_code=400, detail=f"密码至少 {MIN_PASSWORD_LEN} 位"
        )
    return password


def _active_admin_count(db: Session, exclude_id: int | None = None) -> int:
    conditions = [User.role == "admin", User.active.is_(True)]
    if exclude_id is not None:
        conditions.append(User.id != exclude_id)
    return db.scalar(select(func.count()).select_from(User).where(*conditions)) or 0


@router.get("")
def list_users(request: Request, db: Session = Depends(get_db)):
    users = db.scalars(select(User).order_by(User.id)).all()
    current = require_admin_user(request)
    return {
        "items": [_serialize(user) for user in users],
        "roles": [
            {"value": value, "label": label} for value, label in ROLE_LABELS.items()
        ],
        "current_user_id": current["id"],
    }


@router.post("")
def create_user(payload: UserIn, db: Session = Depends(get_db)):
    username = payload.username.strip()
    if not USERNAME_PATTERN.match(username):
        raise HTTPException(
            status_code=400, detail="用户名需为 3-32 位字母、数字、下划线或短横线"
        )
    if db.scalar(select(User).where(User.username == username)) is not None:
        raise HTTPException(status_code=400, detail="用户名已存在")
    role = _check_role(payload.role)
    password = _check_password(payload.password)

    user = User(
        username=username,
        display_name=payload.display_name.strip() or username,
        password_hash=hash_password(password),
        role=role,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return {"ok": True, "id": user.id}


@router.patch("/{user_id}")
def update_user(
    user_id: int,
    payload: UserPatch,
    request: Request,
    db: Session = Depends(get_db),
):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="用户不存在")

    current = require_admin_user(request)
    is_self = user.id == current["id"]
    next_role = _check_role(payload.role) if payload.role is not None else user.role
    next_active = payload.active if payload.active is not None else user.active

    if is_self and next_role != "admin":
        raise HTTPException(status_code=400, detail="不能修改自己的管理员角色")
    if is_self and not next_active:
        raise HTTPException(status_code=400, detail="不能停用自己的账号")

    demote_admin = user.role == "admin" and user.active and (
        next_role != "admin" or not next_active
    )
    if demote_admin and _active_admin_count(db, exclude_id=user.id) == 0:
        raise HTTPException(status_code=400, detail="至少保留一名启用状态的管理员")

    if payload.display_name is not None:
        user.display_name = payload.display_name.strip() or user.username
    if payload.password:
        user.password_hash = hash_password(_check_password(payload.password))
    user.role = next_role
    user.active = next_active
    db.commit()
    return {"ok": True}


@router.delete("/{user_id}")
def delete_user(user_id: int, request: Request, db: Session = Depends(get_db)):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="用户不存在")
    current = require_admin_user(request)
    if user.id == current["id"]:
        raise HTTPException(status_code=400, detail="不能删除自己的账号")
    if user.role == "admin" and user.active and _active_admin_count(
        db, exclude_id=user.id
    ) == 0:
        raise HTTPException(status_code=400, detail="至少保留一名启用状态的管理员")
    db.delete(user)
    db.commit()
    return {"ok": True}
