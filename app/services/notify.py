from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import re
import time as time_module
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import now, settings, simulated_now
from ..models import (
    Assignment,
    Department,
    Notice,
    NotifyPolicy,
    NotifyTemplate,
    Office,
    Person,
    Slot,
    SmsQuota,
    SmsSetting,
)
from .calendar import weekday_cn

logger = logging.getLogger("duty.notify")

DEFAULT_NOTIFY_TEMPLATES = {
    "reminder": (
        "【{type}提醒】{name}，您{when}{place}需要{type}。\n"
        "联系方式：{phone}\n"
        "请点击链接确认或修改：{link}\n"
        "未处理视为接受。"
    ),
    "handoff": (
        "【{type}转办】{name}，有人把 {when}{place}{type}转给你，"
        "请在 {minutes} 分钟内处理。\n"
        "请点击链接确认或修改：{link}\n"
        "联系方式：{phone}"
    ),
    "returned": (
        "【{type}退回】{name}，{when}{place}{type}已退回给你。\n"
        "请点击链接确认或修改：{link}\n"
        "联系方式：{phone}\n未处理视为接受。"
    ),
}
TEMPLATE_LABELS = {"reminder": "提醒模板", "handoff": "转办模板", "returned": "退回模板"}
TEMPLATE_VARIABLES = (
    "name",
    "type",
    "when",
    "date",
    "weekday",
    "office",
    "place",
    "phone",
    "link",
    "minutes",
)
_TEMPLATE_VAR_RE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")


def _office_name(db: Session, slot: Slot) -> str:
    if not slot.office_id:
        return ""
    office = db.get(Office, slot.office_id)
    return office.name if office else ""


def _link(token: str) -> str:
    return f"{settings.link_base_url}/a/{token}"


def _type_cn(duty_type: str) -> str:
    return "值班" if duty_type == "duty" else "值日"


def template_content(db: Session, department_id: int, key: str) -> str:
    """返回部门自定义模板内容，未自定义时回退到内置默认模板。"""
    row = db.scalar(
        select(NotifyTemplate).where(
            NotifyTemplate.department_id == department_id, NotifyTemplate.key == key
        )
    )
    if row is not None and row.content.strip():
        return row.content
    return DEFAULT_NOTIFY_TEMPLATES.get(key, "")


def render_template(content: str, variables: dict[str, str]) -> str:
    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        return str(variables.get(name, match.group(0)))

    return _TEMPLATE_VAR_RE.sub(replace, content)


def build_message(
    db: Session, assignment: Assignment, slot: Slot, person: Person, stage: str
) -> str:
    kind = _type_cn(slot.duty_type)
    office = _office_name(db, slot)
    place = f"（{office}）" if office else ""
    day_text = f"{slot.day:%Y-%m-%d} {weekday_cn(slot.day)}"
    if stage == "d0":
        when = f"今天（{day_text}）"
    elif stage in ("now", "returned"):
        when = f"{day_text}"
    else:
        when = f"明天（{day_text}）"
    if stage == "now":
        key = "handoff"
    elif stage == "returned":
        key = "returned"
    else:
        key = "reminder"
    variables = {
        "name": person.name,
        "type": kind,
        "when": when,
        "date": slot.day.isoformat(),
        "weekday": weekday_cn(slot.day),
        "office": office,
        "place": place,
        "phone": person.phone or "未登记",
        "link": _link(assignment.token),
        "minutes": str(settings.handoff_confirm_minutes),
    }
    return render_template(template_content(db, slot.department_id, key), variables)


def _add_notice(
    db: Session,
    assignment: Assignment,
    person: Person,
    channel: str,
    stage: str,
    send_at: datetime,
    dedup_key: str,
) -> None:
    exists = db.scalar(select(Notice.id).where(Notice.dedup_key == dedup_key))
    if exists:
        return
    db.add(
        Notice(
            assignment_id=assignment.id,
            person_id=person.id,
            channel=channel,
            stage=stage,
            send_at=send_at,
            status="pending",
            dedup_key=dedup_key,
        )
    )


def schedule_notices(
    db: Session,
    assignment: Assignment,
    slot: Slot,
    person: Person,
    immediate: bool = False,
    stage: str = "now",
    dedup_suffix: str = "",
) -> None:
    if immediate:
        key = f"{assignment.id}:{stage}:wecom"
        if dedup_suffix:
            key = f"{assignment.id}:{stage}:{dedup_suffix}:wecom"
        _add_notice(
            db,
            assignment,
            person,
            "wecom",
            stage,
            now(),
            key,
        )
        db.flush()
        return

    policies = db.scalars(
        select(NotifyPolicy).where(
            NotifyPolicy.department_id == slot.department_id,
            NotifyPolicy.duty_type == slot.duty_type,
        )
    ).all()
    sms_ok = sms_available(db)
    for policy in policies:
        if not policy.enabled:
            continue
        if policy.channel == "sms" and not sms_ok:
            continue
        offset = 1 if policy.stage == "d1" else 0
        try:
            hour, minute = [int(x) for x in policy.send_time.split(":")]
        except (ValueError, AttributeError):
            hour, minute = 20, 0
        send_at = datetime.combine(slot.day - timedelta(days=offset), datetime.min.time())
        send_at = send_at.replace(hour=hour, minute=minute)
        if send_at < now():
            if policy.stage == "d1" and slot.day <= now().date():
                continue
            if policy.stage == "d0" and slot.day < now().date():
                continue
            # 测试模式下时间被冻结，过期通知立即补发；正式运行留 10 秒缓冲
            send_at = now() if simulated_now() is not None else now() + timedelta(seconds=10)
        _add_notice(
            db,
            assignment,
            person,
            policy.channel,
            policy.stage,
            send_at,
            f"{assignment.id}:{policy.stage}:{policy.channel}",
        )
    db.flush()


def _send_wecom(webhook: str, content: str, person: Person) -> tuple[bool, str]:
    if not webhook:
        logger.info("[dry-run wecom] %s", content.replace("\n", " | "))
        return True, "dry-run：未配置群机器人 webhook"
    payload = {"msgtype": "text", "text": {"content": content}}
    if person.wecom_userid:
        payload["text"]["mentioned_list"] = [person.wecom_userid]
    if person.phone:
        payload["text"]["mentioned_mobile_list"] = [person.phone]
    try:
        response = httpx.post(webhook, json=payload, timeout=8)
        data = response.json()
        if data.get("errcode") == 0:
            return True, ""
        return False, f"企微返回：{data}"
    except Exception as exc:  # noqa: BLE001
        return False, f"企微发送异常：{exc}"


def sms_config(db: Session) -> dict[str, str]:
    """数据库中的短信配置优先，空值回退到环境变量。"""
    row = db.get(SmsSetting, 1)

    def pick(value: str, fallback: str) -> str:
        return (value or fallback or "").strip()

    return {
        "provider": pick(row.provider if row else "", settings.sms_primary),
        "backup": pick(row.backup_provider if row else "", settings.sms_backup),
        "aliyun_access_key_id": pick(
            row.aliyun_access_key_id if row else "", settings.aliyun_access_key_id
        ),
        "aliyun_access_key_secret": pick(
            row.aliyun_access_key_secret if row else "",
            settings.aliyun_access_key_secret,
        ),
        "aliyun_sign_name": pick(
            row.aliyun_sign_name if row else "", settings.aliyun_sign_name
        ),
        "aliyun_template_code": pick(
            row.aliyun_template_code if row else "", settings.aliyun_template_code
        ),
        "tencent_secret_id": pick(
            row.tencent_secret_id if row else "", settings.tencent_secret_id
        ),
        "tencent_secret_key": pick(
            row.tencent_secret_key if row else "", settings.tencent_secret_key
        ),
        "tencent_sms_app_id": pick(
            row.tencent_sms_app_id if row else "", settings.tencent_sms_app_id
        ),
        "tencent_sign_name": pick(
            row.tencent_sign_name if row else "", settings.tencent_sign_name
        ),
        "tencent_template_id": pick(
            row.tencent_template_id if row else "", settings.tencent_template_id
        ),
        "tencent_region": pick(
            row.tencent_region if row else "", settings.tencent_region
        ),
    }


def sms_available(db: Session) -> bool:
    """短信通道是否可用：需配置阿里云/腾讯云的企业资质、签名与模板。"""
    cfg = sms_config(db)
    providers = {cfg["provider"], cfg["backup"]}
    if "aliyun" in providers and all(
        cfg[key]
        for key in (
            "aliyun_access_key_id",
            "aliyun_access_key_secret",
            "aliyun_sign_name",
            "aliyun_template_code",
        )
    ):
        return True
    if "tencent" in providers and all(
        cfg[key]
        for key in (
            "tencent_secret_id",
            "tencent_secret_key",
            "tencent_sms_app_id",
            "tencent_sign_name",
            "tencent_template_id",
        )
    ):
        return True
    return False


def _percent_encode(value: str) -> str:
    return quote(str(value), safe="~")


def _aliyun_send(
    cfg: dict[str, str], phone: str, params: dict[str, str]
) -> tuple[bool, str]:
    if not (
        cfg["aliyun_access_key_id"]
        and cfg["aliyun_access_key_secret"]
        and cfg["aliyun_sign_name"]
        and cfg["aliyun_template_code"]
    ):
        return False, "阿里云短信配置不完整"
    common = {
        "AccessKeyId": cfg["aliyun_access_key_id"],
        "Action": "SendSms",
        "Format": "JSON",
        "PhoneNumbers": phone,
        "RegionId": "cn-hangzhou",
        "SignName": cfg["aliyun_sign_name"],
        "SignatureMethod": "HMAC-SHA1",
        "SignatureNonce": str(uuid.uuid4()),
        "SignatureVersion": "1.0",
        "TemplateCode": cfg["aliyun_template_code"],
        "TemplateParam": json.dumps(params, ensure_ascii=False),
        "Timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "Version": "2017-05-25",
    }
    canonical = "&".join(
        f"{_percent_encode(k)}={_percent_encode(v)}" for k, v in sorted(common.items())
    )
    string_to_sign = "POST&%2F&" + _percent_encode(canonical)
    digest = hmac.new(
        (cfg["aliyun_access_key_secret"] + "&").encode(),
        string_to_sign.encode(),
        hashlib.sha1,
    ).digest()
    common["Signature"] = base64.b64encode(digest).decode()
    try:
        response = httpx.post("https://dysmsapi.aliyuncs.com/", data=common, timeout=10)
        data = response.json()
        if data.get("Code") == "OK":
            return True, ""
        return False, f"阿里云返回：{data}"
    except Exception as exc:  # noqa: BLE001
        return False, f"阿里云发送异常：{exc}"


def _hmac_sha256(key: bytes, message: str) -> bytes:
    return hmac.new(key, message.encode(), hashlib.sha256).digest()


def _tencent_send(
    cfg: dict[str, str], phone: str, params: dict[str, str]
) -> tuple[bool, str]:
    if not (
        cfg["tencent_secret_id"]
        and cfg["tencent_secret_key"]
        and cfg["tencent_sms_app_id"]
        and cfg["tencent_sign_name"]
        and cfg["tencent_template_id"]
    ):
        return False, "腾讯云短信配置不完整"

    host = "sms.tencentcloudapi.com"
    service = "sms"
    action = "SendSms"
    version = "2021-01-11"
    region = cfg["tencent_region"] or "ap-guangzhou"
    timestamp = int(time_module.time())
    day = datetime.fromtimestamp(timestamp, timezone.utc).strftime("%Y-%m-%d")

    payload = {
        "PhoneNumberSet": [f"+86{phone}"],
        "SmsSdkAppId": cfg["tencent_sms_app_id"],
        "SignName": cfg["tencent_sign_name"],
        "TemplateId": cfg["tencent_template_id"],
        "TemplateParamSet": [
            params.get("name", ""),
            params.get("date", ""),
            params.get("type", ""),
            params.get("link", ""),
        ],
    }
    body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
    canonical_headers = (
        "content-type:application/json; charset=utf-8\n"
        f"host:{host}\n"
        f"x-tc-action:{action.lower()}\n"
    )
    signed_headers = "content-type;host;x-tc-action"
    hashed_payload = hashlib.sha256(body.encode()).hexdigest()
    canonical_request = (
        f"POST\n/\n\n{canonical_headers}\n{signed_headers}\n{hashed_payload}"
    )
    credential_scope = f"{day}/{service}/tc3_request"
    string_to_sign = (
        "TC3-HMAC-SHA256\n"
        f"{timestamp}\n"
        f"{credential_scope}\n"
        f"{hashlib.sha256(canonical_request.encode()).hexdigest()}"
    )
    secret_date = _hmac_sha256(("TC3" + cfg["tencent_secret_key"]).encode(), day)
    secret_service = _hmac_sha256(secret_date, service)
    secret_signing = _hmac_sha256(secret_service, "tc3_request")
    signature = hmac.new(secret_signing, string_to_sign.encode(), hashlib.sha256).hexdigest()
    authorization = (
        "TC3-HMAC-SHA256 "
        f"Credential={cfg['tencent_secret_id']}/{credential_scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )
    headers = {
        "Authorization": authorization,
        "Content-Type": "application/json; charset=utf-8",
        "Host": host,
        "X-TC-Action": action,
        "X-TC-Timestamp": str(timestamp),
        "X-TC-Version": version,
        "X-TC-Region": region,
    }
    try:
        response = httpx.post(
            f"https://{host}", content=body.encode(), headers=headers, timeout=10
        )
        data = response.json()
        status = (data.get("Response", {}).get("SendStatusSet") or [{}])[0]
        if status.get("Code") == "Ok":
            return True, ""
        return False, f"腾讯云返回：{data}"
    except Exception as exc:  # noqa: BLE001
        return False, f"腾讯云发送异常：{exc}"


def _mock_sms(phone: str, params: dict[str, str]) -> tuple[bool, str]:
    logger.info("[dry-run sms] %s %s", phone, params)
    return True, "dry-run：mock 短信通道"


def _send_sms(
    db: Session, phone: str, params: dict[str, str]
) -> tuple[bool, str]:
    if not sms_available(db):
        return False, "短信通道未启用（需企业短信资质）"
    cfg = sms_config(db)
    providers = [p for p in (cfg["provider"], cfg["backup"]) if p]
    if not providers:
        return False, "未配置短信通道"
    last_error = ""
    for provider in providers:
        if provider == "mock":
            return _mock_sms(phone, params)
        if provider == "aliyun":
            ok, error = _aliyun_send(cfg, phone, params)
        elif provider == "tencent":
            ok, error = _tencent_send(cfg, phone, params)
        else:
            ok, error = False, f"未知短信通道：{provider}"
        if ok:
            return True, ""
        last_error = error
    return False, last_error


def _quota(db: Session) -> SmsQuota:
    year = now().year
    quota = db.scalar(select(SmsQuota).where(SmsQuota.year == year))
    if quota is None:
        quota = SmsQuota(year=year, total_limit=settings.sms_total_limit, used=0)
        db.add(quota)
        db.flush()
    return quota


def process_notices(db: Session, limit: int = 50) -> int:
    due = db.scalars(
        select(Notice)
        .where(Notice.status == "pending", Notice.send_at <= now())
        .order_by(Notice.send_at)
        .limit(limit)
    ).all()
    sent = 0
    for notice in due:
        assignment = db.get(Assignment, notice.assignment_id)
        if assignment is None:
            notice.status = "skipped"
            notice.error = "班次记录不存在"
            continue
        slot = db.get(Slot, assignment.slot_id)
        person = db.get(Person, assignment.person_id)
        if slot is None or person is None:
            notice.status = "skipped"
            notice.error = "人员或班次不存在"
            continue

        if notice.channel == "sms":
            if not sms_available(db):
                notice.status = "skipped"
                notice.error = "短信通道未启用"
                continue
            if assignment.link_opened_at:
                notice.status = "skipped"
                notice.error = "用户已打开链接"
                continue
            if assignment.status != "pending":
                notice.status = "skipped"
                notice.error = f"班次状态为 {assignment.status}"
                continue
            if not person.phone:
                notice.status = "skipped"
                notice.error = "未配置手机号"
                continue
            quota = _quota(db)
            if quota.used >= quota.total_limit:
                notice.status = "skipped"
                notice.error = "年度短信配额已用完"
                continue

        if notice.channel == "wecom":
            if assignment.status in ("cancelled", "transferred"):
                notice.status = "skipped"
                notice.error = f"班次状态为 {assignment.status}"
                continue
            if notice.stage == "d1" and assignment.status in (
                "confirmed",
                "auto_accepted",
            ):
                notice.status = "skipped"
                notice.error = "已确认，无需再提醒"
                continue

        notice.attempts += 1
        if notice.channel == "wecom":
            department = db.get(Department, slot.department_id)
            webhook = (department.wecom_webhook if department else "") or settings.wecom_webhook
            content = build_message(db, assignment, slot, person, notice.stage)
            ok, error = _send_wecom(webhook, content, person)
        else:
            content = build_message(db, assignment, slot, person, "d1")
            params = {
                "name": person.name,
                "date": f"{slot.day:%m月%d日}",
                "type": _type_cn(slot.duty_type),
                "link": _link(assignment.token),
            }
            ok, error = _send_sms(db, person.phone, params)

        notice.error = error
        if ok:
            notice.status = "sent"
            notice.sent_at = now()
            sent += 1
            if notice.channel == "sms":
                _quota(db).used += 1
            if assignment.notified_at is None:
                assignment.notified_at = now()
        else:
            notice.status = "failed"
    db.commit()
    return sent


def test_webhook(db: Session, department: Department) -> tuple[bool, str]:
    webhook = department.wecom_webhook or settings.wecom_webhook
    dummy = Person(name="测试", phone="", wecom_userid="")
    return _send_wecom(
        webhook,
        f"【测试】{department.name} 值班通知机器人连通正常。",
        dummy,
    )


def test_sms(db: Session, phone: str) -> tuple[bool, str]:
    return _send_sms(
        db,
        phone,
        {
            "name": "测试",
            "date": now().strftime("%m月%d日"),
            "type": "值班",
            "link": settings.link_base_url,
        },
    )
