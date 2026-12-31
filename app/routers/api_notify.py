from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import now, settings
from ..db import get_db
from ..models import (
    Assignment,
    Department,
    Notice,
    NotifyPolicy,
    NotifyTemplate,
    Person,
    Slot,
    SmsQuota,
    SmsSetting,
)
from ..services.notify import DEFAULT_NOTIFY_TEMPLATES
from ..services.notify import TEMPLATE_LABELS
from ..services.notify import TEMPLATE_VARIABLES
from ..services.notify import refresh_notices
from ..services.notify import sms_available
from ..services.notify import sms_config
from ..services.notify import stage_label
from ..services.notify import test_sms as send_test_sms
from ..services.notify import test_webhook as send_test_webhook
from ..security import require_admin_user, require_editor, require_user

router = APIRouter(
    prefix="/api/admin",
    tags=["admin-api"],
    dependencies=[Depends(require_user)],
)

DUTY_LABELS = {"duty": "值班", "clean": "值日"}
SMS_PROVIDER_LABELS = {"mock": "模拟发送", "aliyun": "阿里云", "tencent": "腾讯云"}
CHANNEL_LABELS = {"wecom": "企业微信", "sms": "短信"}
NOTICE_STATUS_LABELS = {
    "pending": "待发送",
    "sent": "已发送",
    "failed": "发送失败",
    "skipped": "已跳过",
}
TIME_PATTERN = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
TEMPLATE_KEYS = ("reminder", "handoff", "returned")
TEMPLATE_MAX_LENGTH = 500
TEMPLATE_VAR_PATTERN = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")

CHANNEL_ORDER = {"wecom": 0, "sms": 1}


class PolicyIn(BaseModel):
    id: int
    enabled: bool
    send_time: str
    lead_days: int = 1


class NotifySettingsIn(BaseModel):
    wecom_webhook: str = ""
    policies: list[PolicyIn] = []
    templates: dict[str, str] = {}


class SmsSettingsIn(BaseModel):
    provider: str = ""
    backup_provider: str = ""
    aliyun_access_key_id: str = ""
    aliyun_access_key_secret: str = ""
    aliyun_sign_name: str = ""
    aliyun_template_code: str = ""
    tencent_secret_id: str = ""
    tencent_secret_key: str = ""
    tencent_sms_app_id: str = ""
    tencent_sign_name: str = ""
    tencent_template_id: str = ""
    tencent_region: str = ""


class TestSmsIn(BaseModel):
    phone: str


def _department(db: Session, dept_id: int) -> Department:
    dept = db.get(Department, dept_id)
    if dept is None:
        raise HTTPException(status_code=404, detail="部门不存在")
    return dept


def _quota_state(db: Session) -> dict:
    year = now().year
    quota = db.scalar(select(SmsQuota).where(SmsQuota.year == year))
    total = quota.total_limit if quota else settings.sms_total_limit
    used = quota.used if quota else 0
    provider = sms_config(db)["provider"]
    return {
        "year": year,
        "total_limit": total,
        "used": used,
        "remaining": max(total - used, 0),
        "provider": SMS_PROVIDER_LABELS.get(provider, "未配置"),
    }


def _template_state(db: Session, dept_id: int) -> list[dict]:
    rows = {
        row.key: row
        for row in db.scalars(
            select(NotifyTemplate).where(NotifyTemplate.department_id == dept_id)
        ).all()
    }
    items = []
    for key in TEMPLATE_KEYS:
        row = rows.get(key)
        custom = bool(row and row.content.strip())
        items.append(
            {
                "key": key,
                "label": TEMPLATE_LABELS.get(key, key),
                "content": row.content if custom else DEFAULT_NOTIFY_TEMPLATES[key],
                "default": DEFAULT_NOTIFY_TEMPLATES[key],
                "customized": custom,
            }
        )
    return items


def _validate_template(content: str) -> str:
    content = content.strip()
    if len(content) > TEMPLATE_MAX_LENGTH:
        raise HTTPException(
            status_code=400, detail=f"模板不能超过 {TEMPLATE_MAX_LENGTH} 个字符"
        )
    unknown = sorted(set(TEMPLATE_VAR_PATTERN.findall(content)) - set(TEMPLATE_VARIABLES))
    if unknown:
        raise HTTPException(
            status_code=400, detail=f"模板包含未知变量：{'、'.join(unknown)}"
        )
    return content


@router.get("/departments/{dept_id}/notify")
def notify_settings(dept_id: int, db: Session = Depends(get_db)):
    dept = _department(db, dept_id)

    policies = db.scalars(
        select(NotifyPolicy).where(NotifyPolicy.department_id == dept_id)
    ).all()
    policies = sorted(
        policies,
        key=lambda p: (
            0 if p.duty_type == "duty" else 1,
            -(p.lead_days if p.lead_days is not None else 1),
            CHANNEL_ORDER.get(p.channel, 9),
        ),
    )

    sms_ok = sms_available(db)

    status_rows = db.execute(
        select(Notice.status, func.count())
        .join(Assignment, Assignment.id == Notice.assignment_id)
        .join(Slot, Slot.id == Assignment.slot_id)
        .where(Slot.department_id == dept_id)
        .group_by(Notice.status)
    ).all()
    stats = {status: 0 for status in NOTICE_STATUS_LABELS}
    for status, count in status_rows:
        stats[status] = count

    recent_rows = db.execute(
        select(Notice, Assignment, Slot, Person)
        .join(Assignment, Assignment.id == Notice.assignment_id)
        .join(Slot, Slot.id == Assignment.slot_id)
        .join(Person, Person.id == Assignment.person_id)
        .where(Slot.department_id == dept_id)
        .order_by(Notice.send_at.desc(), Notice.id.desc())
        .limit(8)
    ).all()

    recent = [
        {
            "id": notice.id,
            "send_at": notice.send_at.strftime("%Y-%m-%d %H:%M"),
            "sent_at": notice.sent_at.strftime("%Y-%m-%d %H:%M")
            if notice.sent_at
            else "",
            "channel": notice.channel,
            "channel_label": CHANNEL_LABELS.get(notice.channel, notice.channel),
            "stage": notice.stage,
            "stage_label": stage_label(notice.stage),
            "status": notice.status,
            "status_label": NOTICE_STATUS_LABELS.get(notice.status, notice.status),
            "person_name": person.name,
            "day": slot.day.isoformat(),
            "duty_type_label": DUTY_LABELS.get(slot.duty_type, slot.duty_type),
            "error": notice.error,
        }
        for notice, _assignment, slot, person in recent_rows
    ]

    return {
        "department": {
            "id": dept.id,
            "name": dept.name,
            "wecom_webhook": dept.wecom_webhook,
        },
        "wecom_configured": bool(dept.wecom_webhook or settings.wecom_webhook),
        "handoff_confirm_minutes": settings.handoff_confirm_minutes,
        "policies": [
            {
                "id": policy.id,
                "duty_type": policy.duty_type,
                "duty_type_label": DUTY_LABELS.get(policy.duty_type, policy.duty_type),
                "stage": policy.stage,
                "stage_label": stage_label(policy.stage),
                "lead_days": policy.lead_days if policy.lead_days is not None else 1,
                "channel": policy.channel,
                "channel_label": CHANNEL_LABELS.get(policy.channel, policy.channel),
                "enabled": policy.enabled
                and (policy.channel != "sms" or sms_ok),
                "send_time": policy.send_time,
            }
            for policy in policies
        ],
        "quota": _quota_state(db),
        "sms_available": sms_ok,
        "notice_stats": stats,
        "recent": recent,
        "templates": _template_state(db, dept_id),
        "template_variables": list(TEMPLATE_VARIABLES),
    }


@router.put(
    "/departments/{dept_id}/notify", dependencies=[Depends(require_editor)]
)
def save_notify_settings(
    dept_id: int, payload: NotifySettingsIn, db: Session = Depends(get_db)
):
    dept = _department(db, dept_id)
    dept.wecom_webhook = payload.wecom_webhook.strip()

    policies = {
        policy.id: policy
        for policy in db.scalars(
            select(NotifyPolicy).where(NotifyPolicy.department_id == dept_id)
        ).all()
    }
    targets: list[tuple[NotifyPolicy, int, PolicyIn]] = []
    seen: set[tuple[str, int, str]] = set()
    for item in payload.policies:
        policy = policies.get(item.id)
        if policy is None:
            continue
        lead = max(0, min(item.lead_days, 30))
        key = (policy.duty_type, lead, policy.channel)
        if key in seen:
            raise HTTPException(
                status_code=400,
                detail="同类型、同渠道不能设置两个相同的提前天数",
            )
        seen.add(key)
        targets.append((policy, lead, item))

    # 先把 stage 换成临时值，避免两条策略互换提前天数时触发唯一约束
    for policy, _lead, _item in targets:
        policy.stage = f"x{policy.id}"
    db.flush()
    for policy, lead, item in targets:
        policy.lead_days = lead
        policy.stage = f"d{lead}"
        policy.enabled = item.enabled and (
            policy.channel != "sms" or sms_available(db)
        )
        if TIME_PATTERN.match(item.send_time):
            policy.send_time = item.send_time

    for key, raw_content in payload.templates.items():
        if key not in TEMPLATE_KEYS:
            continue
        content = _validate_template(raw_content)
        row = db.scalar(
            select(NotifyTemplate).where(
                NotifyTemplate.department_id == dept_id, NotifyTemplate.key == key
            )
        )
        if not content or content == DEFAULT_NOTIFY_TEMPLATES.get(key):
            if row is not None:
                db.delete(row)
            continue
        if row is None:
            db.add(NotifyTemplate(department_id=dept_id, key=key, content=content))
        else:
            row.content = content

    db.flush()
    refreshed = refresh_notices(db, dept_id)
    db.commit()
    return {"ok": True, "refreshed": refreshed}


@router.post(
    "/departments/{dept_id}/notify/test-webhook",
    dependencies=[Depends(require_editor)],
)
def test_webhook(dept_id: int, db: Session = Depends(get_db)):
    dept = _department(db, dept_id)
    ok, error = send_test_webhook(db, dept)
    return {"ok": ok, "error": error}


@router.post(
    "/departments/{dept_id}/notify/test-sms",
    dependencies=[Depends(require_editor)],
)
def test_sms(dept_id: int, payload: TestSmsIn, db: Session = Depends(get_db)):
    _ = dept_id
    phone = payload.phone.strip()
    if not phone:
        raise HTTPException(status_code=400, detail="请填写手机号")
    ok, error = send_test_sms(db, phone)
    return {"ok": ok, "error": error}


def _masked_sms_state(cfg: dict[str, str]) -> dict:
    return {
        "provider": cfg["provider"],
        "backup_provider": cfg["backup"],
        "aliyun": {
            "access_key_id": cfg["aliyun_access_key_id"],
            "sign_name": cfg["aliyun_sign_name"],
            "template_code": cfg["aliyun_template_code"],
            "has_secret": bool(cfg["aliyun_access_key_secret"]),
        },
        "tencent": {
            "secret_id": cfg["tencent_secret_id"],
            "sms_app_id": cfg["tencent_sms_app_id"],
            "sign_name": cfg["tencent_sign_name"],
            "template_id": cfg["tencent_template_id"],
            "region": cfg["tencent_region"],
            "has_secret": bool(cfg["tencent_secret_key"]),
        },
    }


@router.get("/sms-settings", dependencies=[Depends(require_admin_user)])
def get_sms_settings(db: Session = Depends(get_db)):
    return _masked_sms_state(sms_config(db))


@router.put("/sms-settings", dependencies=[Depends(require_admin_user)])
def save_sms_settings(payload: SmsSettingsIn, db: Session = Depends(get_db)):
    allowed = {"", "mock", "aliyun", "tencent"}
    if payload.provider not in allowed or payload.backup_provider not in allowed:
        raise HTTPException(status_code=400, detail="不支持的短信通道")
    row = db.get(SmsSetting, 1)
    if row is None:
        row = SmsSetting(id=1)
        db.add(row)
    row.provider = payload.provider
    row.backup_provider = payload.backup_provider
    row.aliyun_access_key_id = payload.aliyun_access_key_id.strip()
    row.aliyun_sign_name = payload.aliyun_sign_name.strip()
    row.aliyun_template_code = payload.aliyun_template_code.strip()
    if payload.aliyun_access_key_secret.strip():
        row.aliyun_access_key_secret = payload.aliyun_access_key_secret.strip()
    row.tencent_secret_id = payload.tencent_secret_id.strip()
    row.tencent_sms_app_id = payload.tencent_sms_app_id.strip()
    row.tencent_sign_name = payload.tencent_sign_name.strip()
    row.tencent_template_id = payload.tencent_template_id.strip()
    row.tencent_region = payload.tencent_region.strip()
    if payload.tencent_secret_key.strip():
        row.tencent_secret_key = payload.tencent_secret_key.strip()
    db.commit()
    return {"ok": True}
