from __future__ import annotations

import hashlib
import hmac
import secrets

from fastapi import HTTPException, Request

ROLE_LABELS = {"admin": "管理员", "editor": "编辑", "viewer": "只读"}
ROLE_RANK = {"viewer": 1, "editor": 2, "admin": 3}


class AuthRedirect(Exception):
    """未登录访问后台页面时抛出，由全局异常处理器重定向到登录页。"""


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 120_000).hex()
    return f"pbkdf2_sha256${salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, salt, digest = stored.split("$", 2)
    except ValueError:
        return False
    if algo != "pbkdf2_sha256":
        return False
    current = hashlib.pbkdf2_hmac(
        "sha256", password.encode(), salt.encode(), 120_000
    ).hex()
    return hmac.compare_digest(current, digest)


def session_user(request: Request) -> dict | None:
    user_id = request.session.get("user_id")
    if user_id:
        from .db import SessionLocal
        from .models import User

        with SessionLocal() as db:
            user = db.get(User, int(user_id))
            if user and user.active:
                return {
                    "id": user.id,
                    "username": user.username,
                    "display_name": user.display_name or user.username,
                    "role": user.role,
                }
        request.session.pop("user_id", None)
        request.session.pop("admin", None)
        return None
    # 兼容旧版仅密码登录的会话（Jinja 后台）
    if request.session.get("admin") is True:
        return {"id": 0, "username": "admin", "display_name": "管理员", "role": "admin"}
    return None


def sign_in(request: Request, user) -> dict:
    data = {
        "id": user.id,
        "username": user.username,
        "display_name": user.display_name or user.username,
        "role": user.role,
    }
    request.session.clear()
    # 只保存用户 ID，权限与启用状态每次请求从数据库读取，角色变更即时生效
    request.session["user_id"] = user.id
    request.session["admin"] = user.role == "admin"
    return data


def require_user(request: Request) -> dict:
    user = session_user(request)
    if user is None:
        raise HTTPException(status_code=401, detail="未登录")
    return user


def require_editor(request: Request) -> dict:
    user = require_user(request)
    if ROLE_RANK.get(str(user.get("role")), 0) < ROLE_RANK["editor"]:
        raise HTTPException(status_code=403, detail="当前账号为只读权限，无法执行该操作")
    return user


def require_admin_user(request: Request) -> dict:
    user = require_user(request)
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="仅管理员可执行该操作")
    return user


def require_admin(request: Request) -> None:
    """旧版 Jinja 后台页面的登录校验。"""
    if not request.session.get("admin"):
        raise AuthRedirect()


def ensure_default_admin() -> None:
    """首次启动时创建默认管理员账号。"""
    from sqlalchemy import select

    from .config import settings
    from .db import SessionLocal
    from .models import User

    with SessionLocal() as db:
        if db.scalar(select(User.id).limit(1)) is not None:
            return
        db.add(
            User(
                username=settings.admin_username,
                display_name="管理员",
                password_hash=hash_password(settings.admin_password),
                role="admin",
            )
        )
        db.commit()
