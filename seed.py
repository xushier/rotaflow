from __future__ import annotations

import argparse
from datetime import date, timedelta

from sqlalchemy import select

from app.config import now
from app.db import Base, SessionLocal, engine, init_db
from app.models import (
    Assignment,
    CalendarDay,
    Department,
    HolidayDutyDay,
    Office,
    Person,
    Slot,
)
from app.services.planning import ensure_policies, ensure_rotations, generate_slots


def build_department(db, name: str, offices: list[tuple[str, list[str]]]) -> Department:
    dept = Department(name=name, wecom_webhook="")
    db.add(dept)
    db.flush()
    ensure_policies(db, dept.id)
    order = 0
    person_index = 0
    for office_name, members in offices:
        office = Office(department_id=dept.id, name=office_name)
        db.add(office)
        db.flush()
        for member_name in members:
            person_index += 1
            order += 10
            db.add(
                Person(
                    department_id=dept.id,
                    office_id=office.id,
                    name=member_name,
                    phone=f"138{dept.id:02d}{person_index:06d}",
                    wecom_userid=f"user{dept.id}{person_index:03d}",
                    sort_order=order,
                )
            )
    db.flush()
    ensure_rotations(db, dept.id)
    return dept


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true", help="清空数据库后重建演示数据")
    args = parser.parse_args()

    if args.reset:
        Base.metadata.drop_all(engine)
    init_db()

    with SessionLocal() as db:
        if db.scalar(select(Department.id).limit(1)) and not args.reset:
            print("数据库已有数据，使用 --reset 重建演示数据")
            return

        tech = build_department(
            db,
            "技术部",
            [
                ("301", ["张伟", "李娜", "王强", "赵敏"]),
                ("302", ["刘洋", "陈静", "杨帆", "周琳"]),
                ("303", ["吴磊", "徐婷", "孙浩", "马雪"]),
            ],
        )
        market = build_department(
            db,
            "市场部",
            [
                ("401", ["郑凯", "冯媛", "何俊", "许倩"]),
                ("402", ["高鹏", "林晓", "罗丹", "梁宇"]),
            ],
        )

        # 演示用节假日：真实使用时用 calendar/import 导入 holiday-cn 数据
        demo_holiday = date(2027, 1, 1)
        for offset in range(3):
            day = demo_holiday + timedelta(days=offset)
            db.add(
                CalendarDay(
                    department_id=tech.id,
                    day=day,
                    day_type="holiday",
                    source="demo",
                    note="演示节假日",
                )
            )
        db.add(HolidayDutyDay(department_id=tech.id, day=demo_holiday, enabled=True))
        db.add(
            HolidayDutyDay(
                department_id=tech.id, day=demo_holiday + timedelta(days=1), enabled=True
            )
        )
        db.commit()

        today = now().date()
        stats_tech = generate_slots(db, tech.id, today, today + timedelta(days=60))
        stats_market = generate_slots(db, market.id, today, today + timedelta(days=60))

        samples = db.scalars(
            select(Assignment)
            .join(Slot, Slot.id == Assignment.slot_id)
            .where(
                Slot.department_id == tech.id,
                Assignment.status == "pending",
            )
            .order_by(Slot.day, Assignment.id)
            .limit(5)
        ).all()

        print("演示数据已生成")
        print(f"技术部：分配 {stats_tech['assigned']}，待补 {stats_tech['unfilled']}")
        print(f"市场部：分配 {stats_market['assigned']}，待补 {stats_market['unfilled']}")
        print("示例确认链接：")
        for assignment in samples:
            slot = db.get(Slot, assignment.slot_id)
            person = db.get(Person, assignment.person_id)
            print(
                f"  {slot.day} {slot.duty_type} {person.name} -> /a/{assignment.token}"
            )


if __name__ == "__main__":
    main()
