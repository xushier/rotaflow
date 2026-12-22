from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from .config import settings
from .db import init_db
from .routers import (
    admin,
    api_admin,
    api_app,
    api_calendar,
    api_h5,
    api_logs,
    api_notify,
    api_people,
    api_users,
    h5,
)
from .security import AuthRedirect, ensure_default_admin
from .worker import start_scheduler

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s"
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    ensure_default_admin()
    api_app.ensure_app_setting()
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
    return RedirectResponse("/admin/login", status_code=303)


@app.get("/")
def index():
    return RedirectResponse("/admin")


@app.get("/healthz")
def healthz():
    return {"ok": True}


app.include_router(admin.public)
app.include_router(admin.router)
app.include_router(api_admin.router)
app.include_router(api_people.router)
app.include_router(api_calendar.router)
app.include_router(api_notify.router)
app.include_router(api_logs.router)
app.include_router(api_h5.router)
app.include_router(api_app.public)
app.include_router(api_app.admin)
app.include_router(api_users.router)
app.include_router(h5.router)
