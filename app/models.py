from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from .config import now
from .db import Base

DUTY = "duty"
CLEAN = "clean"


class Department(Base):
    __tablename__ = "departments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    wecom_webhook: Mapped[str] = mapped_column(String(600), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Office(Base):
    __tablename__ = "offices"
    __table_args__ = (UniqueConstraint("department_id", "name", name="uq_office_dept_name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    department_id: Mapped[int] = mapped_column(ForeignKey("departments.id"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Person(Base):
    __tablename__ = "people"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    department_id: Mapped[int] = mapped_column(ForeignKey("departments.id"), index=True)
    office_id: Mapped[int | None] = mapped_column(
        ForeignKey("offices.id"), nullable=True, index=True
    )
    name: Mapped[str] = mapped_column(String(80))
    phone: Mapped[str] = mapped_column(String(30), default="")
    wecom_userid: Mapped[str] = mapped_column(String(80), default="")
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    # 连续顺延次数：达到上限后需联系管理员，确认值班后清零
    decline_streak: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Rotation(Base):
    __tablename__ = "rotations"
    __table_args__ = (
        UniqueConstraint(
            "department_id", "duty_type", "office_id", name="uq_rotation_scope"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    department_id: Mapped[int] = mapped_column(ForeignKey("departments.id"), index=True)
    duty_type: Mapped[str] = mapped_column(String(10))
    office_id: Mapped[int | None] = mapped_column(ForeignKey("offices.id"), nullable=True)
    cursor: Mapped[int] = mapped_column(Integer, default=0)


class RotationMember(Base):
    __tablename__ = "rotation_members"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    rotation_id: Mapped[int] = mapped_column(ForeignKey("rotations.id"), index=True)
    person_id: Mapped[int] = mapped_column(ForeignKey("people.id"), index=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    # 手动多排一次记一次欠班，后续轮到该成员时跳过（可累计）
    skip_credits: Mapped[int] = mapped_column(Integer, default=0)


class CalendarDay(Base):
    __tablename__ = "calendar_days"
    __table_args__ = (Index("ix_calendar_dept_day", "department_id", "day"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    department_id: Mapped[int | None] = mapped_column(
        ForeignKey("departments.id"), nullable=True
    )
    day: Mapped[date] = mapped_column(Date)
    day_type: Mapped[str] = mapped_column(String(10))  # work / rest / holiday
    source: Mapped[str] = mapped_column(String(20), default="manual")
    note: Mapped[str] = mapped_column(String(200), default="")


class HolidayDutyDay(Base):
    __tablename__ = "holiday_duty_days"
    __table_args__ = (
        UniqueConstraint("department_id", "day", name="uq_holiday_duty_dept_day"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    department_id: Mapped[int] = mapped_column(ForeignKey("departments.id"), index=True)
    day: Mapped[date] = mapped_column(Date)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    note: Mapped[str] = mapped_column(String(200), default="")


class ScheduleRule(Base):
    """部门排班规则：值班 / 值日开关与安排日期。"""

    __tablename__ = "schedule_rules"
    __table_args__ = (UniqueConstraint("department_id", name="uq_schedule_rule_dept"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    department_id: Mapped[int] = mapped_column(ForeignKey("departments.id"), index=True)
    duty_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    # 值班星期，逗号分隔的 0-6（0=周一），默认仅周六
    duty_weekdays: Mapped[str] = mapped_column(String(20), default="5")
    # 开启时仅所选星期的休息日安排值班；关闭则所选星期均安排
    duty_rest_only: Mapped[bool] = mapped_column(Boolean, default=True)
    # 节假日是否默认每天安排值班（可在日历上按天关闭）
    holiday_duty: Mapped[bool] = mapped_column(Boolean, default=True)
    clean_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    # first_workday / every_workday / weekday
    clean_mode: Mapped[str] = mapped_column(String(20), default="first_workday")
    clean_weekdays: Mapped[str] = mapped_column(String(20), default="0")


class Slot(Base):
    __tablename__ = "slots"
    __table_args__ = (
        Index("ix_slot_lookup", "department_id", "duty_type", "office_id", "day"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    department_id: Mapped[int] = mapped_column(ForeignKey("departments.id"), index=True)
    duty_type: Mapped[str] = mapped_column(String(10))
    office_id: Mapped[int | None] = mapped_column(ForeignKey("offices.id"), nullable=True)
    rotation_id: Mapped[int] = mapped_column(ForeignKey("rotations.id"))
    day: Mapped[date] = mapped_column(Date, index=True)
    capacity: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(20), default="open")
    current_assignment_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Assignment(Base):
    __tablename__ = "assignments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    slot_id: Mapped[int] = mapped_column(ForeignKey("slots.id"), index=True)
    person_id: Mapped[int] = mapped_column(ForeignKey("people.id"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    token: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    source: Mapped[str] = mapped_column(String(20), default="rotation")
    requires_explicit: Mapped[bool] = mapped_column(Boolean, default=False)
    parent_assignment_id: Mapped[int | None] = mapped_column(
        ForeignKey("assignments.id"), nullable=True
    )
    deadline: Mapped[datetime] = mapped_column(DateTime)
    notified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    link_opened_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    note: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class AssignmentEvent(Base):
    __tablename__ = "assignment_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    assignment_id: Mapped[int] = mapped_column(ForeignKey("assignments.id"), index=True)
    event_type: Mapped[str] = mapped_column(String(40))
    actor_person_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    detail: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Notice(Base):
    __tablename__ = "notices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    assignment_id: Mapped[int] = mapped_column(ForeignKey("assignments.id"), index=True)
    person_id: Mapped[int] = mapped_column(ForeignKey("people.id"))
    channel: Mapped[str] = mapped_column(String(10))  # wecom / sms
    stage: Mapped[str] = mapped_column(String(10))  # d1 / d0 / now
    send_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(String(500), default="")
    sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    dedup_key: Mapped[str] = mapped_column(String(120), unique=True)


class NotifyPolicy(Base):
    __tablename__ = "notify_policies"
    __table_args__ = (
        UniqueConstraint(
            "department_id", "duty_type", "stage", "channel", name="uq_policy"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    department_id: Mapped[int] = mapped_column(ForeignKey("departments.id"), index=True)
    duty_type: Mapped[str] = mapped_column(String(10))
    stage: Mapped[str] = mapped_column(String(10))
    channel: Mapped[str] = mapped_column(String(10))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    send_time: Mapped[str] = mapped_column(String(5), default="20:00")
    lead_days: Mapped[int] = mapped_column(Integer, default=1)


class NotifyTemplate(Base):
    __tablename__ = "notify_templates"
    __table_args__ = (
        UniqueConstraint("department_id", "key", name="uq_notify_template"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    department_id: Mapped[int] = mapped_column(ForeignKey("departments.id"), index=True)
    key: Mapped[str] = mapped_column(String(20))
    content: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)


class PersonUnavailable(Base):
    __tablename__ = "person_unavailable"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    person_id: Mapped[int] = mapped_column(ForeignKey("people.id"), index=True)
    start_day: Mapped[date] = mapped_column(Date)
    end_day: Mapped[date] = mapped_column(Date)
    kind: Mapped[str] = mapped_column(String(20), default="trip")
    note: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class PriorityCredit(Base):
    __tablename__ = "priority_credits"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    person_id: Mapped[int] = mapped_column(ForeignKey("people.id"), index=True)
    duty_type: Mapped[str] = mapped_column(String(10))
    office_id: Mapped[int | None] = mapped_column(ForeignKey("offices.id"), nullable=True)
    remaining: Mapped[int] = mapped_column(Integer, default=1)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    reason: Mapped[str] = mapped_column(String(200), default="出差返岗")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class SwapIOU(Base):
    __tablename__ = "swap_ious"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    department_id: Mapped[int] = mapped_column(ForeignKey("departments.id"), index=True)
    duty_type: Mapped[str] = mapped_column(String(10))
    office_id: Mapped[int | None] = mapped_column(ForeignKey("offices.id"), nullable=True)
    from_person_id: Mapped[int] = mapped_column(ForeignKey("people.id"))
    to_person_id: Mapped[int] = mapped_column(ForeignKey("people.id"))
    remaining: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    assignment_id: Mapped[int | None] = mapped_column(
        ForeignKey("assignments.id"), nullable=True
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class SmsQuota(Base):
    __tablename__ = "sms_quota"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    year: Mapped[int] = mapped_column(Integer, unique=True)
    total_limit: Mapped[int] = mapped_column(Integer, default=200)
    used: Mapped[int] = mapped_column(Integer, default=0)


class SmsSetting(Base):
    __tablename__ = "sms_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider: Mapped[str] = mapped_column(String(20), default="")
    backup_provider: Mapped[str] = mapped_column(String(20), default="")
    aliyun_access_key_id: Mapped[str] = mapped_column(String(120), default="")
    aliyun_access_key_secret: Mapped[str] = mapped_column(String(120), default="")
    aliyun_sign_name: Mapped[str] = mapped_column(String(80), default="")
    aliyun_template_code: Mapped[str] = mapped_column(String(80), default="")
    tencent_secret_id: Mapped[str] = mapped_column(String(120), default="")
    tencent_secret_key: Mapped[str] = mapped_column(String(120), default="")
    tencent_sms_app_id: Mapped[str] = mapped_column(String(40), default="")
    tencent_sign_name: Mapped[str] = mapped_column(String(80), default="")
    tencent_template_id: Mapped[str] = mapped_column(String(80), default="")
    tencent_region: Mapped[str] = mapped_column(String(40), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    actor: Mapped[str] = mapped_column(String(80), default="system")
    action: Mapped[str] = mapped_column(String(60))
    target_type: Mapped[str] = mapped_column(String(40), default="")
    target_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    detail: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(80), default="")
    password_hash: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(20), default="viewer")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class AppSetting(Base):
    __tablename__ = "app_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(80), default="")
    subtitle: Mapped[str] = mapped_column(String(120), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now)
