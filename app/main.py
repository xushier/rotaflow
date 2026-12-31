from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from .config import settings
from .db import SessionLocal, init_db
from .routers import (
    api_admin,
    api_app,
    api_board,
    api_calendar,
    api_h5,
    api_logs,
    api_notify,
    api_people,
    api_test,
    api_users,
    h5,
)
from .security import AuthRedirect, ensure_default_admin
from .services.notify import upgrade_notify_policies
from .worker import start_scheduler

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s"
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    ensure_default_admin()
    api_app.ensure_app_setting()
    with SessionLocal() as db:
        upgrade_notify_policies(db)
    scheduler = start_scheduler()
    yield
    scheduler.shutdown(wait=False)


app = FastAPI(title="部门轮值排班", lifespan=lifespan)
app.add_middleware(SessionMiddleware, secret_key=settings.secret_key, same_site="lax")
app.mount(
    "/static",
    StaticFiles(directory=str(Path(__file__).resolve().parent / "static")),
    name="static",
)
_dist_dir = Path(__file__).resolve().parent.parent / "frontend" / "dist"
_h5_assets = _dist_dir / "assets"
if _h5_assets.exists():
    app.mount("/assets", StaticFiles(directory=str(_h5_assets)), name="h5-assets")


if (_dist_dir / "favicon.svg").exists():

    @app.get("/favicon.svg", include_in_schema=False)
    def favicon():
        return FileResponse(_dist_dir / "favicon.svg", media_type="image/svg+xml")


if (_dist_dir / "logo.svg").exists():

    @app.get("/logo.svg", include_in_schema=False)
    def logo():
        return FileResponse(_dist_dir / "logo.svg", media_type="image/svg+xml")


@app.exception_handler(AuthRedirect)
async def auth_redirect(request, exc):  # noqa: ARG001
    return RedirectResponse("/login", status_code=303)


@app.get("/healthz")
def healthz():
    return {"ok": True}


app.include_router(api_admin.router)
app.include_router(api_people.router)
app.include_router(api_calendar.router)
app.include_router(api_notify.router)
app.include_router(api_logs.router)
app.include_router(api_h5.router)
app.include_router(api_app.public)
app.include_router(api_app.admin)
app.include_router(api_users.router)
app.include_router(api_test.router)
app.include_router(api_board.router)
app.include_router(h5.router)

# 管理端为新版 Vue 单页应用：所有页面路由都回落到 dist/index.html，
# 旧的 Jinja 管理页面（/admin/*）仅保留跳转，避免部署后仍进入旧版界面。
_SPA_INDEX = _dist_dir / "index.html"
_RESERVED_PREFIXES = ("api/", "assets/", "static/")


@app.get("/", include_in_schema=False)
def index():
    if _SPA_INDEX.exists():
        return FileResponse(_SPA_INDEX)
    return HTMLResponse(
        "<h1>管理端尚未构建</h1><p>请在 frontend 目录执行 npm run build，或使用官方镜像。</p>",
        status_code=503,
    )


@app.get("/admin", include_in_schema=False)
@app.get("/admin/login", include_in_schema=False)
def legacy_admin():
    return RedirectResponse("/", status_code=303)


@app.get("/admin/{path:path}", include_in_schema=False)
def legacy_admin_path(path: str):  # noqa: ARG001
    return RedirectResponse("/", status_code=303)


# 独立展示页（大屏 / 任意人访问），不属于管理端 SPA，必须在回落之前注册
_BOARD_PAGE = _dist_dir / "board.html"


@app.get("/board", include_in_schema=False)
def board_page():
    if _BOARD_PAGE.exists():
        return FileResponse(_BOARD_PAGE)
    return HTMLResponse(
        "<h1>展示页尚未构建</h1><p>请在 frontend 目录执行 npm run build，或使用官方镜像。</p>",
        status_code=503,
    )


@app.get("/{path:path}", include_in_schema=False)
def spa_fallback(path: str):
    if path.startswith(_RESERVED_PREFIXES):
        raise HTTPException(status_code=404)
    if _SPA_INDEX.exists():
        return FileResponse(_SPA_INDEX)
    raise HTTPException(status_code=404)
