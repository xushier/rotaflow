from __future__ import annotations

import csv
import io
from datetime import date, timedelta
from urllib.parse import quote

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    Request,
    UploadFile,
)
from fastapi.responses import RedirectResponse, StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import now, settings
from ..db import get_db
from ..models import (
    Assignment,
    AssignmentEvent,
    Department,
    HolidayDutyDay,
    Notice,
    NotifyPolicy,
    Office,
    Person,
    PersonUnavailable,
    PriorityCredit,
    Slot,
    SwapIOU,
)
from ..security import require_admin
from ..services import actions
from ..services.calendar import (
    CalendarResolver,
    TYPE_LABELS,
    import_calendar_csv,
    set_day_range,
    set_day_type,
    toggle_holiday_duty,
    weekday_cn,
)
from ..services.importers import import_people_rows, rows_from_file
from ..services.notify import test_sms, test_webhook
from ..services.planning import (
    ensure_policies,
    ensure_rotations,
    generate_slots,
    mark_unavailable,
    reassign_slot,
)
from ..templating import templates

public = APIRouter(prefix="/admin")
router = APIRouter(prefix="/admin", dependencies=[Depends(require_admin)])

DUTY_LABEL = {"duty": "值班", "clean": "值日"}


def _back(dept_id: int, msg: str) -> RedirectResponse:
    return RedirectResponse(f"/admin/d/{dept_id}?msg={quote(msg)}", status_code=303)


def _parse_day(value: str) -> date:
    return date.fromisoformat(value)


def _dept(db: Session, dept_id: int) -> Department:
    dept = db.get(Department, dept_id)
    if dept is None:
        raise ValueError("部门不存在")
    return dept


@public.get("/login")
def login_page(request: Request):
    return templates.TemplateResponse(
        request=request, name="login.html", context={"request": request, "error": ""}
    )


@public.post("/login")
def login(request: Request, password: str = Form(...)):
    if password != settings.admin_password:
        return templates.TemplateResponse(
            request=request,
            name="login.html",
            context={"request": request, "error": "密码不正确"},
            status_code=401,
        )
    request.session["admin"] = True
    return RedirectResponse("/admin", status_code=303)


@public.get("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/admin/login", status_code=303)


@router.get("")
def dashboard(request: Request, db: Session = Depends(get_db)):
    today = now().date()
    departments = db.scalars(select(Department).order_by(Department.id)).all()
    rows = []
    for dept in departments:
        people_count = db.scalar(
            select(func.count()).select_from(Person).where(
                Person.department_id == dept.id, Person.active.is_(True)
            )
        )
        office_count = db.scalar(
            select(func.count()).select_from(Office).where(
                Office.department_id == dept.id, Office.active.is_(True)
            )
        )
        upcoming = db.scalar(
            select(func.count()).select_from(Slot).where(
                Slot.department_id == dept.id, Slot.day >= today
            )
        )
        unfilled = db.scalar(
            select(func.count()).select_from(Slot).where(
                Slot.department_id == dept.id,
                Slot.day >= today,
                Slot.status == "unfilled",
            )
        )
        rows.append(
            {
                "dept": dept,
                "people": people_count or 0,
                "offices": office_count or 0,
                "upcoming": upcoming or 0,
                "unfilled": unfilled or 0,
            }
        )
    return templates.TemplateResponse(
        request=request,
        name="dashboard.html",
        context={
            "request": request,
            "rows": rows,
            "msg": request.query_params.get("msg", ""),
        },
    )


@router.post("/departments")
def create_department(name: str = Form(...), db: Session = Depends(get_db)):
    name = name.strip()
    if not name:
        return RedirectResponse("/admin?msg=部门名称不能为空", status_code=303)
    if db.scalar(select(Department).where(Department.name == name)):
        return RedirectResponse("/admin?msg=部门已存在", status_code=303)
    dept = Department(name=name)
    db.add(dept)
    db.flush()
    ensure_policies(db, dept.id)
    ensure_rotations(db, dept.id)
    db.commit()
    return RedirectResponse(f"/admin/d/{dept.id}", status_code=303)


@router.get("/d/{dept_id}")
def department_detail(
    request: Request,
    dept_id: int,
    start: str = "",
    end: str = "",
    db: Session = Depends(get_db),
):
    dept = db.get(Department, dept_id)
    if dept is None:
        return RedirectResponse("/admin?msg=部门不存在", status_code=303)

    today = now().date()
    try:
        range_start = _parse_day(start) if start else today
        range_end = _parse_day(end) if end else today + timedelta(days=14)
    except ValueError:
        range_start, range_end = today, today + timedelta(days=14)

    offices = db.scalars(
        select(Office).where(Office.department_id == dept.id).order_by(Office.id)
    ).all()
    office_map = {o.id: o for o in offices}
    people = db.scalars(
        select(Person)
        .where(Person.department_id == dept.id)
        .order_by(Person.sort_order, Person.id)
    ).all()
    person_map = {p.id: p for p in people}

    slots = db.scalars(
        select(Slot)
        .where(
            Slot.department_id == dept.id,
            Slot.day >= range_start,
            Slot.day <= range_end,
        )
        .order_by(Slot.day, Slot.duty_type, Slot.office_id)
    ).all()
    assignment_ids = [s.current_assignment_id for s in slots if s.current_assignment_id]
    assignments = (
        {
            a.id: a
            for a in db.scalars(
                select(Assignment).where(Assignment.id.in_(assignment_ids))
            ).all()
        }
        if assignment_ids
        else {}
    )
    rows = []
    for slot in slots:
        assignment = assignments.get(slot.current_assignment_id)
        rows.append(
            {
                "slot": slot,
                "assignment": assignment,
                "person": person_map.get(assignment.person_id) if assignment else None,
                "office": office_map.get(slot.office_id) if slot.office_id else None,
                "duty_label": DUTY_LABEL.get(slot.duty_type, slot.duty_type),
            }
        )

    resolver = CalendarResolver(db, dept.id, today, today + timedelta(days=60))
    calendar_rows = []
    for offset in range(61):
        day = today + timedelta(days=offset)
        kind = resolver.day_type(day)
        calendar_rows.append(
            {
                "day": day,
                "weekday": weekday_cn(day),
                "type": kind,
                "type_label": TYPE_LABELS.get(kind, kind),
                "duty": resolver.is_duty(day),
            }
        )

    policies = db.scalars(
        select(NotifyPolicy)
        .where(NotifyPolicy.department_id == dept.id)
        .order_by(NotifyPolicy.duty_type, NotifyPolicy.stage, NotifyPolicy.channel)
    ).all()

    unavailable = db.scalars(
        select(PersonUnavailable)
        .where(
            PersonUnavailable.person_id.in_([p.id for p in people]),
            PersonUnavailable.end_day >= today,
        )
        .order_by(PersonUnavailable.start_day)
    ).all()
    credits = db.scalars(
        select(PriorityCredit)
        .where(
            PriorityCredit.person_id.in_([p.id for p in people]),
            PriorityCredit.remaining > 0,
        )
        .order_by(PriorityCredit.expires_at)
    ).all()
    ious = db.scalars(
        select(SwapIOU)
        .where(
            SwapIOU.department_id == dept.id,
            SwapIOU.status.in_(("pending", "open")),
        )
        .order_by(SwapIOU.created_at)
    ).all()

    unfilled = db.scalar(
        select(func.count()).select_from(Slot).where(
            Slot.department_id == dept.id,
            Slot.day >= today,
            Slot.status == "unfilled",
        )
    )

    return templates.TemplateResponse(
        request=request,
        name="department.html",
        context={
            "request": request,
            "dept": dept,
            "offices": offices,
            "office_map": office_map,
            "people": people,
            "person_map": person_map,
            "rows": rows,
            "range_start": range_start,
            "range_end": range_end,
            "today": today,
            "calendar_rows": calendar_rows,
            "policies": policies,
            "unavailable": unavailable,
            "credits": credits,
            "ious": ious,
            "unfilled": unfilled or 0,
            "duty_label": DUTY_LABEL,
            "msg": request.query_params.get("msg", ""),
            "base_url": settings.base_url,
        },
    )


@router.post("/d/{dept_id}/offices")
def add_office(dept_id: int, name: str = Form(...), db: Session = Depends(get_db)):
    _dept(db, dept_id)
    name = name.strip()
    if not name:
        return _back(dept_id, "办公室名称不能为空")
    if db.scalar(
        select(Office).where(Office.department_id == dept_id, Office.name == name)
    ):
        return _back(dept_id, "办公室已存在")
    db.add(Office(department_id=dept_id, name=name))
    db.flush()
    ensure_rotations(db, dept_id)
    db.commit()
    return _back(dept_id, f"已新增办公室：{name}")


@router.post("/d/{dept_id}/people/import")
async def import_people(
    dept_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    _dept(db, dept_id)
    raw = await file.read()
    try:
        raw_rows = rows_from_file(file.filename or "", raw)
    except Exception as exc:  # noqa: BLE001
        return _back(dept_id, f"解析失败：{exc}")

    created, skipped = import_people_rows(db, dept_id, raw_rows)
    return _back(dept_id, f"导入完成：新增 {created} 人，跳过 {skipped} 行")


@router.post("/d/{dept_id}/people")
def add_person(
    dept_id: int,
    name: str = Form(...),
    phone: str = Form(""),
    wecom_userid: str = Form(""),
    office_id: int = Form(...),
    db: Session = Depends(get_db),
):
    _dept(db, dept_id)
    office = db.get(Office, office_id)
    if office is None or office.department_id != dept_id:
        return _back(dept_id, "办公室无效")
    max_order = db.scalar(
        select(func.max(Person.sort_order)).where(Person.department_id == dept_id)
    )
    db.add(
        Person(
            department_id=dept_id,
            office_id=office.id,
            name=name.strip(),
            phone=phone.strip(),
            wecom_userid=wecom_userid.strip(),
            sort_order=(max_order or 0) + 10,
        )
    )
    db.flush()
    ensure_rotations(db, dept_id)
    db.commit()
    return _back(dept_id, f"已新增人员：{name}")


@router.post("/d/{dept_id}/people/{person_id}/toggle")
def toggle_person(dept_id: int, person_id: int, db: Session = Depends(get_db)):
    person = db.get(Person, person_id)
    if person and person.department_id == dept_id:
        person.active = not person.active
        db.flush()
        ensure_rotations(db, dept_id)
        db.commit()
    return _back(dept_id, "已更新人员状态")


@router.post("/d/{dept_id}/people/{person_id}/move")
def move_person(
    dept_id: int,
    person_id: int,
    office_id: int = Form(...),
    db: Session = Depends(get_db),
):
    person = db.get(Person, person_id)
    office = db.get(Office, office_id)
    if person and person.department_id == dept_id and office and office.department_id == dept_id:
        person.office_id = office.id
        db.flush()
        ensure_rotations(db, dept_id)
        db.commit()
        return _back(dept_id, f"已调整 {person.name} 的办公室")
    return _back(dept_id, "调整失败")


@router.post("/d/{dept_id}/generate")
def generate(
    dept_id: int,
    start: str = Form(...),
    end: str = Form(...),
    db: Session = Depends(get_db),
):
    _dept(db, dept_id)
    try:
        stats = generate_slots(db, dept_id, _parse_day(start), _parse_day(end))
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        return _back(dept_id, f"生成失败：{exc}")
    return _back(
        dept_id,
        f"生成完成：分配 {stats['assigned']} 个，待补 {stats['unfilled']} 个",
    )


@router.post("/d/{dept_id}/slots/{slot_id}/reassign")
def reassign(
    dept_id: int,
    slot_id: int,
    person_id: int = Form(...),
    db: Session = Depends(get_db),
):
    slot = db.get(Slot, slot_id)
    if slot is None or slot.department_id != dept_id:
        return _back(dept_id, "班次不存在")
    _, error = reassign_slot(db, slot, person_id)
    return _back(dept_id, error or "已调整班次")


@router.post("/d/{dept_id}/slots/{slot_id}/cancel")
def cancel_slot(dept_id: int, slot_id: int, db: Session = Depends(get_db)):
    slot = db.get(Slot, slot_id)
    if slot is None or slot.department_id != dept_id:
        return _back(dept_id, "班次不存在")
    if slot.current_assignment_id:
        assignment = db.get(Assignment, slot.current_assignment_id)
        if assignment:
            assignment.status = "cancelled"
            db.add(
                AssignmentEvent(
                    assignment_id=assignment.id, event_type="cancelled_by_admin"
                )
            )
    slot.current_assignment_id = None
    slot.status = "cancelled"
    db.commit()
    return _back(dept_id, "已取消该班次")


@router.post("/d/{dept_id}/unavailable")
def add_unavailable(
    dept_id: int,
    person_id: str = Form(""),
    office_id: str = Form(""),
    start: str = Form(...),
    end: str = Form(...),
    kind: str = Form("trip"),
    note: str = Form(""),
    reassign: str = Form(""),
    db: Session = Depends(get_db),
):
    _dept(db, dept_id)
    try:
        start_day, end_day = _parse_day(start), _parse_day(end)
    except ValueError:
        return _back(dept_id, "日期格式不正确")
    person_ids: list[int] = []
    if person_id:
        person_ids = [int(person_id)]
    elif office_id:
        person_ids = [
            p.id
            for p in db.scalars(
                select(Person).where(
                    Person.office_id == int(office_id), Person.active.is_(True)
                )
            ).all()
        ]
    if not person_ids:
        return _back(dept_id, "请选择人员或办公室")
    stats = mark_unavailable(
        db,
        dept_id,
        person_ids,
        start_day,
        end_day,
        kind,
        note,
        reassign=bool(reassign),
    )
    return _back(
        dept_id,
        f"已登记 {stats['people']} 人；重排 {stats['reassigned']} 班，待补 {stats['unfilled']} 班，返岗优先额度 {stats['credits']}",
    )


@router.post("/d/{dept_id}/calendar/set")
def calendar_set(
    dept_id: int,
    day: str = Form(...),
    day_type: str = Form(...),
    db: Session = Depends(get_db),
):
    _dept(db, dept_id)
    if day_type not in ("work", "rest", "holiday"):
        return _back(dept_id, "日期类型无效")
    try:
        target = _parse_day(day)
    except ValueError:
        return _back(dept_id, "日期格式不正确")
    set_day_type(db, dept_id, target, day_type)
    db.commit()
    return _back(dept_id, f"已设置 {day} 为 {TYPE_LABELS[day_type]}")


@router.post("/d/{dept_id}/calendar/range")
def calendar_range(
    dept_id: int,
    start: str = Form(...),
    end: str = Form(...),
    day_type: str = Form(...),
    db: Session = Depends(get_db),
):
    _dept(db, dept_id)
    try:
        start_day, end_day = _parse_day(start), _parse_day(end)
    except ValueError:
        return _back(dept_id, "日期格式不正确")
    if day_type not in ("work", "rest", "holiday"):
        return _back(dept_id, "日期类型无效")
    count = set_day_range(db, dept_id, start_day, end_day, day_type)
    db.commit()
    return _back(dept_id, f"已批量设置 {count} 天为 {TYPE_LABELS[day_type]}")


@router.post("/d/{dept_id}/calendar/toggle-duty")
def calendar_toggle_duty(
    dept_id: int, day: str = Form(...), db: Session = Depends(get_db)
):
    _dept(db, dept_id)
    try:
        target = _parse_day(day)
    except ValueError:
        return _back(dept_id, "日期格式不正确")
    enabled = toggle_holiday_duty(db, dept_id, target)
    db.commit()
    return _back(dept_id, f"{day} 节假日值班已{'开启' if enabled else '关闭'}")


@router.post("/d/{dept_id}/calendar/import")
async def calendar_import(
    dept_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    _dept(db, dept_id)
    raw = await file.read()
    try:
        ok, skipped = import_calendar_csv(db, dept_id, raw)
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        return _back(dept_id, f"导入失败：{exc}")
    db.commit()
    return _back(dept_id, f"日历导入完成：{ok} 天，跳过 {skipped} 行")


@router.post("/d/{dept_id}/settings")
async def save_settings(dept_id: int, request: Request, db: Session = Depends(get_db)):
    dept = _dept(db, dept_id)
    form = await request.form()
    dept.wecom_webhook = str(form.get("wecom_webhook", "")).strip()
    policies = db.scalars(
        select(NotifyPolicy).where(NotifyPolicy.department_id == dept_id)
    ).all()
    for policy in policies:
        policy.enabled = form.get(f"enabled_{policy.id}") == "on"
        send_time = str(form.get(f"time_{policy.id}", policy.send_time))
        try:
            hour, minute = [int(x) for x in send_time.split(":")]
            if 0 <= hour <= 23 and 0 <= minute <= 59:
                policy.send_time = f"{hour:02d}:{minute:02d}"
        except ValueError:
            pass
    db.commit()
    return _back(dept_id, "通知设置已保存")


@router.post("/d/{dept_id}/test-webhook")
def test_webhook_route(dept_id: int, db: Session = Depends(get_db)):
    dept = _dept(db, dept_id)
    ok, error = test_webhook(db, dept)
    return _back(dept_id, "企微测试消息已发送" if ok else f"发送失败：{error}")


@router.post("/d/{dept_id}/test-sms")
def test_sms_route(dept_id: int, phone: str = Form(...)):
    ok, error = test_sms(phone.strip())
    return _back(dept_id, "短信测试已发送" if ok else f"发送失败：{error}")


@router.get("/d/{dept_id}/export")
def export_schedule(
    dept_id: int,
    start: str = "",
    end: str = "",
    db: Session = Depends(get_db),
):
    _dept(db, dept_id)
    today = now().date()
    try:
        range_start = _parse_day(start) if start else today
        range_end = _parse_day(end) if end else today + timedelta(days=30)
    except ValueError:
        range_start, range_end = today, today + timedelta(days=30)
    slots = db.scalars(
        select(Slot)
        .where(
            Slot.department_id == dept_id,
            Slot.day >= range_start,
            Slot.day <= range_end,
        )
        .order_by(Slot.day, Slot.duty_type, Slot.office_id)
    ).all()
    assignment_ids = [s.current_assignment_id for s in slots if s.current_assignment_id]
    assignments = (
        {
            a.id: a
            for a in db.scalars(
                select(Assignment).where(Assignment.id.in_(assignment_ids))
            ).all()
        }
        if assignment_ids
        else {}
    )
    person_map = {
        p.id: p
        for p in db.scalars(select(Person).where(Person.department_id == dept_id)).all()
    }
    office_map = {
        o.id: o
        for o in db.scalars(select(Office).where(Office.department_id == dept_id)).all()
    }
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["日期", "星期", "类型", "办公室", "人员", "状态", "来源", "截止时间"])
    for slot in slots:
        assignment = assignments.get(slot.current_assignment_id)
        person = person_map.get(assignment.person_id) if assignment else None
        office = office_map.get(slot.office_id) if slot.office_id else None
        writer.writerow(
            [
                slot.day.isoformat(),
                weekday_cn(slot.day),
                DUTY_LABEL.get(slot.duty_type, slot.duty_type),
                office.name if office else "",
                person.name if person else "",
                assignment.status if assignment else slot.status,
                assignment.source if assignment else "",
                assignment.deadline.strftime("%Y-%m-%d %H:%M") if assignment else "",
            ]
        )
    content = "\ufeff" + buffer.getvalue()
    return StreamingResponse(
        iter([content]),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f"attachment; filename=duty_{dept_id}_{range_start}_{range_end}.csv"
        },
    )
