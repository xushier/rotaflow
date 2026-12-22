from __future__ import annotations

import logging
from datetime import date, timedelta

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import now, settings
from .db import SessionLocal
from .models import Department, Slot
from .services.actions import auto_accept_due, revert_expired_handoffs
from .services.notify import process_notices
from .services.planning import generate_slots, sync_calendar_days

logger = logging.getLogger("duty.worker")

_last_plan_day: date | None = None


def ensure_horizon(db: Session) -> int:
    """补齐未来排班，避免管理员忘记点“生成排班”导致断档。"""
    today = now().date()
    end = today + timedelta(days=settings.plan_horizon_days)
    created = 0
    for dept in db.scalars(select(Department).order_by(Department.id)).all():
        last_day = db.scalar(
            select(func.max(Slot.day)).where(
                Slot.department_id == dept.id, Slot.day >= today
            )
        )
        if last_day is not None and last_day >= end:
            # 排班已覆盖到期末，但仍按最新日历规则回收不合规班次
            sync_calendar_days(db, dept.id, today, end)
            continue
        stats = generate_slots(db, dept.id, today, end)
        created += stats["created"]
    if created:
        logger.info("auto plan created=%s horizon_days=%s", created, settings.plan_horizon_days)
    return created


def tick() -> None:
    global _last_plan_day
    with SessionLocal() as db:
        try:
            today = now().date()
            if _last_plan_day != today:
                ensure_horizon(db)
                _last_plan_day = today
            sent = process_notices(db)
            accepted = auto_accept_due(db)
            reverted = revert_expired_handoffs(db)
            if sent or accepted or reverted:
                logger.info(
                    "tick sent=%s auto_accepted=%s reverted=%s", sent, accepted, reverted
                )
        except Exception:  # noqa: BLE001
            db.rollback()
            logger.exception("worker tick failed")


def start_scheduler() -> BackgroundScheduler:
    scheduler = BackgroundScheduler(timezone="Asia/Shanghai")
    scheduler.add_job(
        tick,
        "interval",
        seconds=max(settings.worker_interval_seconds, 5),
        id="duty-tick",
        max_instances=1,
        coalesce=True,
    )
    scheduler.start()
    return scheduler


if __name__ == "__main__":
    tick()
    print("worker tick done")
