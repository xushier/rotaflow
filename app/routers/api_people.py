from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..config import now
from ..db import get_db
from ..models import (
    Assignment,
    Department,
    Office,
    Person,
    PersonUnavailable,
    PriorityCredit,
    Rotation,
    RotationMember,
    Slot,
    SwapIOU,
)
from ..services.importers import import_people_rows, rows_from_file
from ..services.planning import ensure_rotations, mark_unavailable
from ..security import require_editor, require_user

router = APIRouter(
    prefix="/api/admin",
    tags=["admin-api"],
    dependencies=[Depends(require_user)],
)

KIND_LABELS = {"trip": "出差", "leave": "请假", "other": "其他"}
DUTY_LABELS = {"duty": "值班", "clean": "值日"}


class PersonIn(BaseModel):
    name: str
    phone: str = ""
    wecom_userid: str = ""
    office_id: int


class PersonPatch(BaseModel):
    name: str | None = None
    phone: str | None = None
    wecom_userid: str | None = None
    office_id: int | None = None
    active: bool | None = None


class OfficeIn(BaseModel):
    name: str


class ReorderIn(BaseModel):
    ids: list[int] = []


class UnavailableIn(BaseModel):
    person_ids: list[int] = []
    office_ids: list[int] = []
    start: date
    end: date
    kind: str = "trip"
    note: str = ""
    reassign: bool = True


def _department(db: Session, dept_id: int) -> Department:
    dept = db.get(Department, dept_id)
    if dept is None:
        raise HTTPException(status_code=404, detail="部门不存在")
    return dept


@router.get("/departments/{dept_id}/people")
def list_people(dept_id: int, db: Session = Depends(get_db)):
    dept = _department(db, dept_id)
    today = now().date()

    offices = db.scalars(
        select(Office).where(Office.department_id == dept_id).order_by(Office.id)
    ).all()
    people = db.scalars(
        select(Person)
        .where(Person.department_id == dept_id)
        .order_by(Person.sort_order, Person.id)
    ).all()

    upcoming_rows = db.execute(
        select(Assignment.person_id, func.count())
        .join(Slot, Slot.id == Assignment.slot_id)
        .where(
            Slot.department_id == dept_id,
            Slot.day >= today,
            Assignment.status.in_(("pending", "confirmed", "auto_accepted")),
        )
        .group_by(Assignment.person_id)
    ).all()
    upcoming = {person_id: count for person_id, count in upcoming_rows}

    unavailable_rows = db.execute(
        select(PersonUnavailable, Person)
        .join(Person, Person.id == PersonUnavailable.person_id)
        .where(
            Person.department_id == dept_id,
            PersonUnavailable.end_day >= today,
        )
        .order_by(PersonUnavailable.start_day, PersonUnavailable.id)
    ).all()
    unavail_counts: dict[int, int] = {}
    for row, _person in unavailable_rows:
        unavail_counts[row.person_id] = unavail_counts.get(row.person_id, 0) + 1

    credit_rows = db.execute(
        select(PriorityCredit, Person)
        .join(Person, Person.id == PriorityCredit.person_id)
        .where(
            Person.department_id == dept_id,
            PriorityCredit.remaining > 0,
            PriorityCredit.expires_at > now(),
        )
        .order_by(PriorityCredit.expires_at)
    ).all()
    credit_counts: dict[int, int] = {}
    for credit, _person in credit_rows:
        credit_counts[credit.person_id] = credit_counts.get(credit.person_id, 0) + 1

    office_map = {office.id: office for office in offices}

    items = [
        {
            "id": person.id,
            "name": person.name,
            "phone": person.phone,
            "wecom_userid": person.wecom_userid,
            "office_id": person.office_id,
            "office_name": (
                office_map[person.office_id].name
                if person.office_id in office_map
                else ""
            ),
            "sort_order": person.sort_order,
            "active": person.active,
            "upcoming": upcoming.get(person.id, 0),
            "unavailable_count": unavail_counts.get(person.id, 0),
            "credit_count": credit_counts.get(person.id, 0),
        }
        for person in people
    ]

    unavailable = [
        {
            "id": row.id,
            "person_id": row.person_id,
            "person_name": person.name,
            "office_name": (
                office_map[person.office_id].name
                if person.office_id in office_map
                else ""
            ),
            "start_day": row.start_day.isoformat(),
            "end_day": row.end_day.isoformat(),
            "kind": row.kind,
            "kind_label": KIND_LABELS.get(row.kind, row.kind),
            "note": row.note,
        }
        for row, person in unavailable_rows
    ]

    credits = [
        {
            "id": credit.id,
            "person_id": credit.person_id,
            "person_name": person.name,
            "duty_type": credit.duty_type,
            "duty_type_label": DUTY_LABELS.get(credit.duty_type, credit.duty_type),
            "office_name": (
                office_map[credit.office_id].name
                if credit.office_id in office_map
                else ""
            ),
            "remaining": credit.remaining,
            "expires_at": credit.expires_at.strftime("%Y-%m-%d"),
            "reason": credit.reason,
        }
        for credit, person in credit_rows
    ]

    active_count = sum(1 for person in people if person.active)
    on_leave = len({row.person_id for row, _ in unavailable_rows})

    return {
        "department": {"id": dept.id, "name": dept.name},
        "offices": [
            {
                "id": office.id,
                "name": office.name,
                "active": office.active,
                "people_count": sum(
                    1 for person in people if person.office_id == office.id
                ),
            }
            for office in offices
        ],
        "items": items,
        "unavailable": unavailable,
        "credits": credits,
        "summary": {
            "total": len(people),
            "active": active_count,
            "inactive": len(people) - active_count,
            "office_count": len(offices),
            "on_leave": on_leave,
        },
    }


@router.post(
    "/departments/{dept_id}/people", dependencies=[Depends(require_editor)]
)
def create_person(dept_id: int, payload: PersonIn, db: Session = Depends(get_db)):
    _department(db, dept_id)
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="姓名不能为空")
    office = db.get(Office, payload.office_id)
    if office is None or office.department_id != dept_id:
        raise HTTPException(status_code=400, detail="办公室无效")

    max_order = db.scalar(
        select(func.max(Person.sort_order)).where(Person.department_id == dept_id)
    )
    person = Person(
        department_id=dept_id,
        office_id=office.id,
        name=name,
        phone=payload.phone.strip(),
        wecom_userid=payload.wecom_userid.strip(),
        sort_order=(max_order or 0) + 10,
    )
    db.add(person)
    db.flush()
    ensure_rotations(db, dept_id)
    db.commit()
    return {"ok": True, "id": person.id}


@router.post(
    "/departments/{dept_id}/people/reorder",
    dependencies=[Depends(require_editor)],
)
def reorder_people(dept_id: int, payload: ReorderIn, db: Session = Depends(get_db)):
    """按给定顺序重置人员轮转顺序（值日/值班均按此顺序轮转）。"""
    _department(db, dept_id)
    if not payload.ids:
        raise HTTPException(status_code=400, detail="请提供人员顺序")
    if len(payload.ids) != len(set(payload.ids)):
        raise HTTPException(status_code=400, detail="人员顺序存在重复")

    people = db.scalars(select(Person).where(Person.department_id == dept_id)).all()
    by_id = {person.id: person for person in people}
    unknown = [pid for pid in payload.ids if pid not in by_id]
    if unknown:
        raise HTTPException(status_code=400, detail="所选人员不属于该部门")

    # 未出现在顺序列表中的人员保持原有顺序，排在最后
    rest = sorted(
        (person for person in people if person.id not in set(payload.ids)),
        key=lambda person: (person.sort_order, person.id),
    )
    ordered = [by_id[pid] for pid in payload.ids] + rest
    order_map: dict[int, int] = {}
    for index, person in enumerate(ordered, start=1):
        person.sort_order = index * 10
        order_map[person.id] = person.sort_order

    rotation_ids = db.scalars(
        select(Rotation.id).where(Rotation.department_id == dept_id)
    ).all()
    anchors: dict[int, int] = {}
    rotations: dict[int, Rotation] = {}
    members_by_rotation: dict[int, list[RotationMember]] = {}
    if rotation_ids:
        rotations = {
            rotation.id: rotation
            for rotation in db.scalars(
                select(Rotation).where(Rotation.id.in_(rotation_ids))
            ).all()
        }
        members = db.scalars(
            select(RotationMember).where(
                RotationMember.rotation_id.in_(rotation_ids)
            )
        ).all()
        for member in members:
            members_by_rotation.setdefault(member.rotation_id, []).append(member)
        # 记录调整前“下一位”值班的人，调整后锚定同一人，避免顺序变化导致跳人或重复
        for rotation_id, rows in members_by_rotation.items():
            ordered = sorted(rows, key=lambda member: (member.sort_order, member.id))
            rotation = rotations.get(rotation_id)
            if ordered and rotation is not None:
                anchors[rotation_id] = ordered[rotation.cursor % len(ordered)].person_id
        for member in members:
            if member.person_id in order_map:
                member.sort_order = order_map[member.person_id]
        db.flush()
        for rotation_id, person_id in anchors.items():
            ordered = sorted(
                members_by_rotation[rotation_id],
                key=lambda member: (member.sort_order, member.id),
            )
            index = next(
                (
                    position
                    for position, member in enumerate(ordered)
                    if member.person_id == person_id
                ),
                None,
            )
            if index is not None:
                rotations[rotation_id].cursor = index

    future_pending = db.scalar(
        select(func.count())
        .select_from(Assignment)
        .join(Slot, Slot.id == Assignment.slot_id)
        .where(
            Slot.department_id == dept_id,
            Slot.day >= now().date(),
            Slot.status != "deleted",
            Assignment.status == "pending",
            Assignment.source == "rotation",
        )
    ) or 0

    db.commit()
    return {"ok": True, "future_pending": future_pending}


@router.patch("/people/{person_id}", dependencies=[Depends(require_editor)])
def update_person(person_id: int, payload: PersonPatch, db: Session = Depends(get_db)):
    person = db.get(Person, person_id)
    if person is None:
        raise HTTPException(status_code=404, detail="人员不存在")

    rotation_affected = False
    if payload.name is not None:
        name = payload.name.strip()
        if not name:
            raise HTTPException(status_code=400, detail="姓名不能为空")
        person.name = name
    if payload.phone is not None:
        person.phone = payload.phone.strip()
    if payload.wecom_userid is not None:
        person.wecom_userid = payload.wecom_userid.strip()
    if payload.office_id is not None and payload.office_id != person.office_id:
        office = db.get(Office, payload.office_id)
        if office is None or office.department_id != person.department_id:
            raise HTTPException(status_code=400, detail="办公室无效")
        person.office_id = office.id
        rotation_affected = True
    if payload.active is not None and payload.active != person.active:
        person.active = payload.active
        rotation_affected = True

    db.flush()
    if rotation_affected:
        ensure_rotations(db, person.department_id)
    db.commit()
    return {"ok": True}


@router.delete("/people/{person_id}", dependencies=[Depends(require_editor)])
def delete_person(person_id: int, db: Session = Depends(get_db)):
    person = db.get(Person, person_id)
    if person is None:
        raise HTTPException(status_code=404, detail="人员不存在")

    assigned = db.scalar(
        select(func.count())
        .select_from(Assignment)
        .where(Assignment.person_id == person_id)
    )
    if assigned:
        raise HTTPException(
            status_code=400,
            detail=(
                f"该人员已有 {assigned} 条排班记录，不能删除；"
                "可改用停用，或由管理员在系统设置中彻底删除该部门"
            ),
        )
    iou = db.scalar(
        select(func.count())
        .select_from(SwapIOU)
        .where(
            (SwapIOU.from_person_id == person_id) | (SwapIOU.to_person_id == person_id)
        )
    )
    if iou:
        raise HTTPException(
            status_code=400,
            detail=(
                f"该人员有 {iou} 条换班记录，不能删除；"
                "可改用停用，或由管理员在系统设置中彻底删除该部门"
            ),
        )

    dept_id = person.department_id
    db.execute(delete(PersonUnavailable).where(PersonUnavailable.person_id == person_id))
    db.execute(delete(PriorityCredit).where(PriorityCredit.person_id == person_id))
    db.execute(delete(RotationMember).where(RotationMember.person_id == person_id))
    db.delete(person)
    db.flush()
    ensure_rotations(db, dept_id)
    db.commit()
    return {"ok": True}


@router.post(
    "/departments/{dept_id}/offices", dependencies=[Depends(require_editor)]
)
def create_office(dept_id: int, payload: OfficeIn, db: Session = Depends(get_db)):
    _department(db, dept_id)
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="办公室名称不能为空")
    exists = db.scalar(
        select(Office).where(Office.department_id == dept_id, Office.name == name)
    )
    if exists:
        raise HTTPException(status_code=400, detail="该办公室已存在")

    office = Office(department_id=dept_id, name=name)
    db.add(office)
    db.flush()
    ensure_rotations(db, dept_id)
    db.commit()
    return {"ok": True, "id": office.id, "name": office.name}


@router.delete("/offices/{office_id}", dependencies=[Depends(require_editor)])
def delete_office(office_id: int, db: Session = Depends(get_db)):
    office = db.get(Office, office_id)
    if office is None:
        raise HTTPException(status_code=404, detail="办公室不存在")

    dept_id = office.department_id
    people_count = db.scalar(
        select(func.count()).select_from(Person).where(Person.office_id == office_id)
    ) or 0
    if people_count:
        raise HTTPException(
            status_code=400,
            detail=f"该办公室下还有 {people_count} 名人员（含已停用），请先调整人员所属办公室",
        )

    slot_ids = db.scalars(select(Slot.id).where(Slot.office_id == office_id)).all()
    if slot_ids:
        assigned = db.scalar(
            select(func.count())
            .select_from(Assignment)
            .where(Assignment.slot_id.in_(slot_ids))
        )
        if assigned:
            raise HTTPException(
                status_code=400, detail="该办公室已有排班记录，不能删除"
            )
        db.execute(delete(Slot).where(Slot.office_id == office_id))

    rotation_ids = db.scalars(
        select(Rotation.id).where(Rotation.office_id == office_id)
    ).all()
    if rotation_ids:
        db.execute(
            delete(RotationMember).where(RotationMember.rotation_id.in_(rotation_ids))
        )
    db.execute(delete(Rotation).where(Rotation.office_id == office_id))
    db.execute(delete(PriorityCredit).where(PriorityCredit.office_id == office_id))
    db.execute(delete(SwapIOU).where(SwapIOU.office_id == office_id))
    db.delete(office)
    db.flush()
    ensure_rotations(db, dept_id)
    db.commit()
    return {"ok": True}


@router.post(
    "/departments/{dept_id}/people/import", dependencies=[Depends(require_editor)]
)
async def import_people(
    dept_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    _department(db, dept_id)
    raw = await file.read()
    try:
        raw_rows = rows_from_file(file.filename or "", raw)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"解析失败：{exc}") from exc

    created, skipped = import_people_rows(db, dept_id, raw_rows)
    return {"ok": True, "created": created, "skipped": skipped}


@router.post(
    "/departments/{dept_id}/unavailable", dependencies=[Depends(require_editor)]
)
def create_unavailable(
    dept_id: int, payload: UnavailableIn, db: Session = Depends(get_db)
):
    _department(db, dept_id)
    if payload.end < payload.start:
        raise HTTPException(status_code=400, detail="结束日期不能早于开始日期")
    if payload.kind not in KIND_LABELS:
        raise HTTPException(status_code=400, detail="登记类型无效")

    person_ids = set(payload.person_ids)
    if payload.office_ids:
        ids = db.scalars(
            select(Person.id).where(
                Person.department_id == dept_id,
                Person.active.is_(True),
                Person.office_id.in_(payload.office_ids),
            )
        ).all()
        person_ids |= set(ids)
    if not person_ids:
        raise HTTPException(status_code=400, detail="请选择人员或办公室")

    valid_ids = set(
        db.scalars(
            select(Person.id).where(
                Person.department_id == dept_id, Person.id.in_(person_ids)
            )
        ).all()
    )
    if not valid_ids:
        raise HTTPException(status_code=400, detail="所选人员不属于该部门")

    stats = mark_unavailable(
        db,
        dept_id,
        sorted(valid_ids),
        payload.start,
        payload.end,
        payload.kind,
        payload.note.strip(),
        reassign=payload.reassign,
    )
    return {"ok": True, **stats}
