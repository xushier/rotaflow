from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import and_, func, select

from ..config import real_now, set_simulated_now, simulated_now
from ..db import SessionLocal
from ..models import Assignment, Notice
from ..security import require_admin_user
from ..worker import tick

router = APIRouter(
    prefix="/api/admin/test",
    tags=["test"],
    dependencies=[Depends(require_admin_user)],
)


class ClockIn(BaseModel):
    now: datetime | None = None


def _state() -> dict:
    sim = simulated_now()
    return {
        "active": sim is not None,
        "simulated_now": sim.isoformat(timespec="seconds") if sim else None,
        "real_now": real_now().isoformat(timespec="seconds"),
        "worker_paused": sim is not None,
    }


def _pending_summary() -> dict:
    """统计仍会真正发送的待发通知，给出最近一条的发送时间。"""
    with SessionLocal() as db:
        count, next_at = db.execute(
            select(func.count(Notice.id), func.min(Notice.send_at))
            .join(Assignment, Assignment.id == Notice.assignment_id)
            .where(
                Notice.status == "pending",
                Assignment.status.notin_(("cancelled", "transferred")),
                ~and_(
                    Notice.stage.notin_(("d0", "now", "returned")),
                    Assignment.status.in_(("confirmed", "auto_accepted")),
                ),
            )
        ).one()
    return {
        "pending_notices": int(count or 0),
        "next_notice_at": next_at.isoformat(timespec="seconds") if next_at else None,
    }


@router.get("/state")
def test_state():
    return _state()


@router.put("/clock")
def set_clock(payload: ClockIn):
    value = payload.now
    if value is not None and value.tzinfo is not None:
        value = value.replace(tzinfo=None)
    set_simulated_now(value)
    return _state()


@router.post("/tick")
def run_tick():
    stats = tick(force=True)
    return {
        "ok": "error" not in stats,
        "stats": stats,
        "state": _state(),
        **_pending_summary(),
    }
