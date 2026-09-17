from __future__ import annotations

import re
from calendar import monthrange
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .config import EXPORT_DIR, TIMEZONE
from .db import audit, connection, now_text
from .payroll_service import JIANGXI_CITIES


def require_settlement_access(user: dict[str, Any]) -> None:
    if user["role"] not in {"admin", "city_uploader"}:
        raise HTTPException(403, "当前账号没有装维结算费用模块权限")


def validate_month(value: str) -> str:
    month = (value or "").strip()
    if not re.fullmatch(r"\d{6}", month):
        raise HTTPException(422, "请选择有效的年月")
    try:
        monthrange(int(month[:4]), int(month[4:]))
    except ValueError as exc:
        raise HTTPException(422, "请选择有效的年月") from exc
    return month


def resolve_city(user: dict[str, Any], requested_city: str | None) -> str:
    if user["role"] == "city_uploader":
        city = user.get("city") or ""
        if not city:
            raise HTTPException(409, "当前账号尚未绑定地市，请联系管理员")
        if requested_city and requested_city != city:
            raise HTTPException(403, f"当前账号只能填报{city}的结算费用")
        return city
    city = (requested_city or "").strip()
    if city not in JIANGXI_CITIES:
        raise HTTPException(422, "请选择江西省地市")
    return city


def amount_to_cents(value: Any) -> int:
    if isinstance(value, bool) or value is None:
        raise HTTPException(422, "当月结算费用不能为空")
    try:
        amount = Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as exc:
        raise HTTPException(422, "结算费用必须是有效数字") from exc
    if not amount.is_finite() or amount < 0:
        raise HTTPException(422, "结算费用必须大于或等于0")
    if abs(amount.as_tuple().exponent) > 2:
        raise HTTPException(422, "结算费用最多保留两位小数")
    if amount > Decimal("999999999999.99"):
        raise HTTPException(422, "结算费用超出允许范围")
    return int((amount * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def settlement_context(user: dict[str, Any]) -> dict[str, Any]:
    require_settlement_access(user)
    return {
        "cities": JIANGXI_CITIES,
        "bound_city": user.get("city"),
        "can_select_city": user["role"] == "admin",
        "can_submit": True,
    }


def save_settlement_fee(
    *, month: str, city: str | None, amount: Any, user: dict[str, Any]
) -> dict[str, Any]:
    require_settlement_access(user)
    valid_month = validate_month(month)
    valid_city = resolve_city(user, city)
    cents = amount_to_cents(amount)
    now = now_text()
    with connection() as conn:
        existing = conn.execute(
            "SELECT id FROM settlement_fees WHERE city=? AND month=?",
            (valid_city, valid_month),
        ).fetchone()
        conn.execute(
            """INSERT INTO settlement_fees(
               city,month,amount_cents,submitted_by,submitted_at,updated_at)
               VALUES(?,?,?,?,?,?) ON CONFLICT(city,month) DO UPDATE SET
               amount_cents=excluded.amount_cents,submitted_by=excluded.submitted_by,
               submitted_at=excluded.submitted_at,updated_at=excluded.updated_at""",
            (valid_city, valid_month, cents, user["id"], now, now),
        )
        row = conn.execute(
            """SELECT f.id,f.city,f.month,f.amount_cents,f.submitted_at,
               u.display_name submitter_name FROM settlement_fees f
               LEFT JOIN users u ON u.id=f.submitted_by
               WHERE f.city=? AND f.month=?""",
            (valid_city, valid_month),
        ).fetchone()
        audit(
            conn,
            user=user,
            action="settlement_fee.update" if existing else "settlement_fee.create",
            object_type="settlement_fee",
            object_id=row["id"],
            summary=f"提交{valid_city}{valid_month}装维结算费用{cents / 100:.2f}元",
        )
        return {
            "id": row["id"],
            "city": row["city"],
            "month": row["month"],
            "amount": row["amount_cents"] / 100,
            "submitted_at": row["submitted_at"],
            "submitter_name": row["submitter_name"],
            "updated": bool(existing),
        }


def get_settlement_fee(
    *, month: str, city: str | None, user: dict[str, Any]
) -> dict[str, Any] | None:
    require_settlement_access(user)
    valid_month = validate_month(month)
    valid_city = resolve_city(user, city)
    with connection() as conn:
        row = conn.execute(
            """SELECT f.id,f.city,f.month,f.amount_cents,f.submitted_at,
               u.display_name submitter_name FROM settlement_fees f
               LEFT JOIN users u ON u.id=f.submitted_by
               WHERE f.city=? AND f.month=?""",
            (valid_city, valid_month),
        ).fetchone()
        if not row:
            return None
        return {
            "id": row["id"],
            "city": row["city"],
            "month": row["month"],
            "amount": row["amount_cents"] / 100,
            "submitted_at": row["submitted_at"],
            "submitter_name": row["submitter_name"],
        }


def list_settlement_entries(year: str | None, user: dict[str, Any]) -> list[dict[str, Any]]:
    if user["role"] != "admin":
        raise HTTPException(403, "仅管理员可以管理装维结算费用数据")
    selected_year = year or str(datetime.now(ZoneInfo(TIMEZONE)).year)
    if not re.fullmatch(r"\d{4}", selected_year):
        raise HTTPException(422, "年份格式不正确")
    with connection() as conn:
        rows = conn.execute(
            """SELECT f.id,f.city,f.month,f.amount_cents,f.submitted_at,
               u.display_name submitter_name FROM settlement_fees f
               LEFT JOIN users u ON u.id=f.submitted_by
               WHERE f.month LIKE ? ORDER BY f.month DESC,f.city""",
            (f"{selected_year}%",),
        ).fetchall()
    return [
        {
            "id": row["id"],
            "city": row["city"],
            "month": row["month"],
            "amount": row["amount_cents"] / 100,
            "submitted_at": row["submitted_at"],
            "submitter_name": row["submitter_name"],
        }
        for row in rows
    ]


def delete_settlement_entries(entry_ids: list[int], user: dict[str, Any]) -> dict[str, Any]:
    if user["role"] != "admin":
        raise HTTPException(403, "仅管理员可以删除装维结算费用数据")
    ids = list(dict.fromkeys(item for item in entry_ids if item > 0))
    if not ids:
        raise HTTPException(422, "请至少选择一条结算费用记录")
    if len(ids) > 300:
        raise HTTPException(422, "单次最多删除300条结算费用记录")
    placeholders = ",".join("?" for _ in ids)
    with connection() as conn:
        rows = conn.execute(
            f"SELECT id,city,month FROM settlement_fees WHERE id IN ({placeholders})",
            ids,
        ).fetchall()
        if not rows:
            raise HTTPException(404, "所选结算费用记录不存在或已删除")
        found_ids = [row["id"] for row in rows]
        found_placeholders = ",".join("?" for _ in found_ids)
        conn.execute(
            f"DELETE FROM settlement_fees WHERE id IN ({found_placeholders})",
            found_ids,
        )
        audit(
            conn,
            user=user,
            action="settlement_fee.delete",
            object_type="settlement_fee",
            object_id=",".join(str(item) for item in found_ids),
            summary=f"批量删除{len(found_ids)}条装维结算费用记录",
        )
    return {"success": True, "deleted_count": len(found_ids)}


def settlement_report(year: str | None, user: dict[str, Any]) -> dict[str, Any]:
    require_settlement_access(user)
    selected_year = year or str(datetime.now(ZoneInfo(TIMEZONE)).year)
    if not re.fullmatch(r"\d{4}", selected_year):
        raise HTTPException(422, "年份格式不正确")
    visible_cities = (
        JIANGXI_CITIES
        if user["role"] == "admin"
        else [resolve_city(user, None)]
    )
    with connection() as conn:
        if user["role"] == "admin":
            records = conn.execute(
                """SELECT city,month,amount_cents FROM settlement_fees
                   WHERE month LIKE ? ORDER BY month,city""",
                (f"{selected_year}%",),
            ).fetchall()
        else:
            records = conn.execute(
                """SELECT city,month,amount_cents FROM settlement_fees
                   WHERE month LIKE ? AND city=? ORDER BY month""",
                (f"{selected_year}%", visible_cities[0]),
            ).fetchall()
    lookup = {(row["month"], row["city"]): row["amount_cents"] for row in records}
    rows: list[dict[str, Any]] = []
    city_totals = {city: 0 for city in visible_cities}
    for month_number in range(1, 13):
        month_key = f"{selected_year}{month_number:02d}"
        values: dict[str, float | None] = {}
        row_total = 0
        for city in visible_cities:
            cents = lookup.get((month_key, city))
            values[city] = cents / 100 if cents is not None else None
            if cents is not None:
                row_total += cents
                city_totals[city] += cents
        rows.append(
            {
                "month": f"{selected_year}年{month_number}月",
                "month_key": month_key,
                "values": values,
                "total": row_total / 100,
            }
        )
    return {
        "year": selected_year,
        "cities": visible_cities,
        "rows": rows,
        "city_totals": {city: cents / 100 for city, cents in city_totals.items()},
        "grand_total": sum(city_totals.values()) / 100,
        "unit": "元",
    }


def export_settlement_report(year: str | None, user: dict[str, Any]):
    if user["role"] != "admin":
        raise HTTPException(403, "仅管理员可以下载装维结算费用统计报表")
    report = settlement_report(year, user)
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "结算费用统计"
    headers = ["月份", *report["cities"], "月度合计"]
    sheet.append(headers)
    for row in report["rows"]:
        sheet.append(
            [
                row["month"],
                *[row["values"].get(city) for city in report["cities"]],
                row["total"],
            ]
        )
    sheet.append(
        [
            "年度合计",
            *[report["city_totals"].get(city, 0) for city in report["cities"]],
            report["grand_total"],
        ]
    )

    blue_fill = PatternFill("solid", fgColor="2563EB")
    light_fill = PatternFill("solid", fgColor="EFF6FF")
    for cell in sheet[1]:
        cell.fill = blue_fill
        cell.font = Font(color="FFFFFF", bold=True)
        cell.alignment = Alignment(horizontal="center", vertical="center")
    for cell in sheet[sheet.max_row]:
        cell.fill = light_fill
        cell.font = Font(bold=True)
    for row in sheet.iter_rows(min_row=2, min_col=2):
        for cell in row:
            cell.number_format = '#,##0.00'
    sheet.freeze_panes = "B2"
    sheet.auto_filter.ref = f"A1:{get_column_letter(sheet.max_column)}{sheet.max_row - 1}"
    sheet.column_dimensions["A"].width = 15
    for column in range(2, sheet.max_column + 1):
        sheet.column_dimensions[get_column_letter(column)].width = 16
    sheet.sheet_view.showGridLines = False

    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    path = EXPORT_DIR / f"装维结算费用统计_{report['year']}_{user['id']}.xlsx"
    workbook.save(path)
    return path
