from __future__ import annotations

import csv
import io

from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Office, Person
from .planning import ensure_rotations

HEADER_ALIASES = {
    "姓名": "name",
    "员工姓名": "name",
    "name": "name",
    "手机号": "phone",
    "手机": "phone",
    "电话": "phone",
    "phone": "phone",
    "mobile": "phone",
    "企业微信userid": "wecom_userid",
    "企微userid": "wecom_userid",
    "userid": "wecom_userid",
    "wecom_userid": "wecom_userid",
    "办公室": "office",
    "房间": "office",
    "office": "office",
    "room": "office",
}


def normalize_headers(row: dict) -> dict[str, str]:
    """把 Excel/CSV 的列名映射为内部字段，兼容中英文表头。"""
    result = {"name": "", "phone": "", "wecom_userid": "", "office": ""}
    for key, value in row.items():
        target = HEADER_ALIASES.get(str(key or "").strip().lower())
        if target and value is not None:
            result[target] = str(value).strip()
    return result


def rows_from_file(filename: str, raw: bytes) -> list[dict]:
    """解析 xlsx / csv 为字典列表。"""
    if filename.lower().endswith((".xlsx", ".xlsm")):
        workbook = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        sheet = workbook.active
        data = list(sheet.iter_rows(values_only=True))
        if not data:
            return []
        headers = [str(cell).strip() if cell is not None else "" for cell in data[0]]
        rows = []
        for values in data[1:]:
            if not any(value is not None for value in values):
                continue
            rows.append({headers[i]: values[i] for i in range(len(headers))})
        return rows

    text = None
    for encoding in ("utf-8-sig", "gbk", "utf-8"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ValueError("无法识别文件编码")
    return list(csv.DictReader(io.StringIO(text)))


def import_people_rows(
    db: Session, department_id: int, raw_rows: list[dict]
) -> tuple[int, int]:
    """导入人员，按姓名+办公室与手机号去重。返回 (新增, 跳过)。"""
    offices = {
        o.name: o
        for o in db.scalars(
            select(Office).where(Office.department_id == department_id)
        ).all()
    }
    existing = db.scalars(
        select(Person).where(Person.department_id == department_id)
    ).all()
    existing_phones = {p.phone for p in existing if p.phone}
    existing_names = {(p.name, p.office_id) for p in existing}
    max_order = max((p.sort_order for p in existing), default=0)

    created = 0
    skipped = 0
    for raw_row in raw_rows:
        row = normalize_headers(raw_row)
        name = row["name"]
        if not name:
            skipped += 1
            continue
        office_name = row["office"] or "未分组"
        office = offices.get(office_name)
        if office is None:
            office = Office(department_id=department_id, name=office_name)
            db.add(office)
            db.flush()
            offices[office_name] = office
        phone = row["phone"]
        if phone and phone in existing_phones:
            skipped += 1
            continue
        if (name, office.id) in existing_names:
            skipped += 1
            continue
        max_order += 10
        db.add(
            Person(
                department_id=department_id,
                office_id=office.id,
                name=name,
                phone=phone,
                wecom_userid=row["wecom_userid"],
                sort_order=max_order,
            )
        )
        existing_phones.add(phone)
        existing_names.add((name, office.id))
        created += 1

    db.flush()
    ensure_rotations(db, department_id)
    db.commit()
    return created, skipped
