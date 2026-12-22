from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

from fastapi.templating import Jinja2Templates

from .services.calendar import weekday_cn

templates = Jinja2Templates(directory=str(Path(__file__).resolve().parent / "templates"))
templates.env.globals["weekday_cn"] = weekday_cn
templates.env.filters["dt"] = lambda value, fmt="%Y-%m-%d %H:%M": (
    value.strftime(fmt) if isinstance(value, (date, datetime)) else ""
)
templates.env.filters["day"] = lambda value: value.strftime("%Y-%m-%d") if value else ""
