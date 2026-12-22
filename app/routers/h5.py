from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse, HTMLResponse, Response
from sqlalchemy.orm import Session

from ..db import get_db
from ..services import actions

router = APIRouter()

DIST_DIR = Path(__file__).resolve().parents[2] / "frontend" / "dist"
H5_PAGE = DIST_DIR / "h5.html"


def _page(status_code: int = 200) -> Response:
    if not H5_PAGE.exists():
        return HTMLResponse(
            "<h1>H5 站点尚未构建</h1><p>请先执行 npm run build（frontend 目录）。</p>",
            status_code=503,
        )
    return FileResponse(H5_PAGE, status_code=status_code)


@router.get("/a/{token}")
def assignment_page(token: str, db: Session = Depends(get_db)):
    # 页面本身交给 SPA 渲染，无效链接由前端调用接口后展示提示页
    status_code = 200 if actions.get_by_token(db, token) is not None else 404
    return _page(status_code)
