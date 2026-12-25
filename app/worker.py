from __future__ import annotations

import logging
from datetime import date, timedelta

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import now, settings, simulated_now
from .db import SessionLocal
from .models import Department
from .services.actions import auto_accept_due, revert_expired_handoffs
from .services.notify import process_notices
from .services.planning import generate_slots

logger = logging.getLogger("duty.worker")

_last_plan_day: date | None = None


def ensure_horizon(db: Session) -> int:
    """补齐未来排班，并按最新日历规则回收不合规班次。"""
    today = now().date()
    end = today + timedelta(days=settings.plan_horizon_days)
    created = 0
    for dept in db.scalars(select(Department).order_by(Department.id)).all():
        stats = generate_slots(db, dept.id, today, end)
        created += stats["created"]
    if created:
        logger.info("auto plan created=%s horizon_days=%s", created, settings.plan_horizon_days)
    return created


def tick(force: bool = False) -> dict:
    """执行一次调度。测试模式（模拟时间）下仅允许手动强制触发。"""
    global _last_plan_day
    if simulated_now() is not None and not force:
        return {
            "skipped": True,
            "reason": "simulated",
            "at": now().isoformat(timespec="seconds"),
            "planned": 0,
            "sent": 0,
            "auto_accepted": 0,
            "reverted": 0,
        }
    with SessionLocal() as db:
        try:
            today = now().date()
            created = 0
            if _last_plan_day != today:
                created = ensure_horizon(db)
                _last_plan_day = today
            sent = process_notices(db)
            accepted = auto_accept_due(db)
            reverted = revert_expired_handoffs(db)
            if reverted:
                # 超时退回会即时生成“退回通知”，在同一轮调度内直接发出
                sent += process_notices(db)
            if created or sent or accepted or reverted:
                logger.info(
                    "tick planned=%s sent=%s auto_accepted=%s reverted=%s",
                    created,
                    sent,
                    accepted,
                    reverted,
                )
            return {
                "skipped": False,
                "at": now().isoformat(timespec="seconds"),
                "planned": created,
                "sent": sent,
                "auto_accepted": accepted,
                "reverted": reverted,
            }
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            logger.exception("worker tick failed")
            return {
                "skipped": False,
                "error": str(exc),
                "at": now().isoformat(timespec="seconds"),
                "planned": 0,
                "sent": 0,
                "auto_accepted": 0,
                "reverted": 0,
            }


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
