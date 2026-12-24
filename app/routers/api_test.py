from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from ..config import real_now, set_simulated_now, simulated_now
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
    return {"ok": "error" not in stats, "stats": stats, "state": _state()}
