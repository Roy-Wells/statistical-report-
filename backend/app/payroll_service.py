from __future__ import annotations

import io
import json
import re
import shutil
import uuid
import zipfile
from calendar import monthrange
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import xlrd
from fastapi import HTTPException, UploadFile
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill

from .config import (
    MAX_UPLOAD_BYTES,
    PAYROLL_CURRENT_DIR,
    PAYROLL_TEMP_DIR,
    PAYROLL_TEMPLATE_DIR,
    TIMEZONE,
)
from .db import audit, connection, now_text


JIANGXI_CITIES = [
    "南昌市",
    "九江市",
    "上饶市",
    "抚州市",
    "宜春市",
    "吉安市",
    "赣州市",
    "景德镇市",
    "萍乡市",
    "新余市",
    "鹰潭市",
]

PAYROLL_HEADERS = [
    "月份",
    "地市",
    "区县",
    "姓名",
    "代维系统ID",
    "手机号",
    "人员类别",
    "职位",
    "维护区域",
    "在职状态",
    "入职时间",
    "离职时间（非必填）",
    "包干片区用户数（城区）",
    "包干片区用户数（乡镇）",
    "包干片区用户数（HDICT）",
    "装移机工单总数",
    "存量底薪",
    "按次绩效",
    "当月补贴",
    "当月奖惩",
    "维护实际收入",
    "随销收入",
    "看护收入",
    "个人应缴保险费（元）",
    "应发工资",
    "个人所得税（元）",
    "实发工资（银行流水）",
    "公司应缴保险费（元）",
]

CATEGORIES = {"家客装维人员", "集客装维人员", "驻地网人员", "管理员", "后台人员"}
POSITIONS = {
    "家客装维人员": {"片区维护", "机动人员"},
    "驻地网人员": {"驻地网抢修"},
    "管理员": {"市主管", "市班长", "县经理", "县主管", "县班长"},
    "后台人员": {"市综调", "县综调", "县仓管", "数据组", "综资组", "外呼组"},
}
AREAS = {"城区", "乡镇", "城乡结合"}
EMPLOYMENT_STATUSES = {"实习期", "在职", "离职"}
COUNT_COLUMNS = range(12, 16)
MONEY_COLUMNS = range(16, 28)
TOLERANCE = Decimal("0.01")
PHONE_FIELD = "手机号"


def _header_key(value: Any) -> str:
    return re.sub(r"\s+", "", str(value or "")).replace("（非必填）", "（非必填）")


def _blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _text(value: Any) -> str:
    if _blank(value):
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _month(value: Any) -> str:
    text = _text(value)
    if text.endswith(".0"):
        text = text[:-2]
    return text


def _decimal(value: Any) -> Decimal | None:
    if _blank(value) or isinstance(value, bool):
        return None
    try:
        result = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None
    return result if result.is_finite() else None


def _two_decimals(value: Decimal) -> bool:
    return abs(value.as_tuple().exponent) <= 2


def _date_value(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            return xlrd.xldate_as_datetime(value, 0).date()
        except Exception:
            return None
    text = _text(value)
    for pattern in ("%Y/%m/%d", "%Y-%m-%d", "%Y.%m.%d"):
        try:
            return datetime.strptime(text, pattern).date()
        except ValueError:
            continue
    return None


def _json_value(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return value


def _active_template(conn) -> Any:
    today = datetime.now(ZoneInfo(TIMEZONE)).date().isoformat()
    row = conn.execute(
        """SELECT * FROM payroll_templates
           WHERE status IN ('active','scheduled') AND effective_date<=?
           ORDER BY effective_date DESC,id DESC LIMIT 1""",
        (today,),
    ).fetchone()
    if not row:
        row = conn.execute(
            "SELECT * FROM payroll_templates ORDER BY effective_date DESC,id DESC LIMIT 1"
        ).fetchone()
    if not row:
        raise HTTPException(503, "系统尚未配置薪酬明细模板")
    return row


def can_use_payroll(user: dict[str, Any], *, export: bool = False) -> bool:
    if user["role"] in {"admin", "city_uploader"}:
        return True
    if not user.get("payroll_access"):
        return False
    return bool(user.get("payroll_export")) if export else True


def require_payroll_access(user: dict[str, Any], *, export: bool = False) -> None:
    if not can_use_payroll(user, export=export):
        raise HTTPException(403, "当前账号未获得装维薪酬数据权限")


def resolve_city(user: dict[str, Any], requested_city: str | None) -> str:
    if user["role"] == "city_uploader":
        city = user.get("city") or ""
        if not city:
            raise HTTPException(409, "当前账号尚未绑定地市，请联系管理员")
        if requested_city and requested_city != city:
            raise HTTPException(403, f"当前账号只能提交{city}的数据")
        return city
    city = (requested_city or "").strip()
    if city not in JIANGXI_CITIES:
        raise HTTPException(422, "请选择江西省地市")
    return city


def _read_rows(filename: str, content: bytes) -> tuple[list[Any], list[list[Any]], Workbook | None]:
    suffix = Path(filename).suffix.lower()
    if suffix == ".xlsx":
        try:
            workbook = load_workbook(io.BytesIO(content), data_only=True)
        except Exception as exc:
            raise HTTPException(422, "Excel文件无法读取，请确认文件未损坏或加密") from exc
        if "Sheet1" not in workbook.sheetnames:
            raise HTTPException(422, "模板结构不正确：必须包含Sheet1")
        sheet = workbook["Sheet1"]
        headers = [sheet.cell(1, column).value for column in range(1, 29)]
        rows = [
            [sheet.cell(row, column).value for column in range(1, 29)]
            for row in range(2, sheet.max_row + 1)
        ]
        return headers, rows, workbook
    if suffix == ".xls":
        try:
            book = xlrd.open_workbook(file_contents=content)
            if "Sheet1" not in book.sheet_names():
                raise HTTPException(422, "模板结构不正确：必须包含Sheet1")
            sheet = book.sheet_by_name("Sheet1")
            headers = [sheet.cell_value(0, column) if column < sheet.ncols else None for column in range(28)]
            rows = [
                [sheet.cell_value(row, column) if column < sheet.ncols else None for column in range(28)]
                for row in range(1, sheet.nrows)
            ]
            return headers, rows, None
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(422, "Excel文件无法读取，请确认文件未损坏或加密") from exc
    raise HTTPException(422, "仅支持.xlsx和.xls格式，不支持CSV")


def _add_issue(
    issues: list[dict[str, Any]],
    error_columns: dict[int, set[int]],
    row_number: int,
    column: int,
    reason: str,
    value: Any,
) -> None:
    item = {
        "row": row_number,
        "column": column + 1,
        "field": PAYROLL_HEADERS[column],
        "reason": reason,
        "value": _text(value),
    }
    if item not in issues:
        issues.append(item)
        error_columns.setdefault(row_number, set()).add(column + 1)


def _validate_rows(
    rows: list[list[Any]], selected_month: str, selected_city: str
) -> tuple[list[list[Any]], list[dict[str, Any]], dict[int, set[int]], dict[int, list[str]]]:
    data_rows = [row for row in rows if any(not _blank(value) for value in row)]
    issues: list[dict[str, Any]] = []
    error_columns: dict[int, set[int]] = {}
    reasons_by_row: dict[int, list[str]] = {}
    seen_ids: dict[str, int] = {}
    rows_by_number: dict[int, list[Any]] = {}

    def add(row_number: int, column: int, reason: str, value: Any) -> None:
        before = len(issues)
        _add_issue(issues, error_columns, row_number, column, reason, value)
        if len(issues) > before and reason not in reasons_by_row.setdefault(row_number, []):
            reasons_by_row[row_number].append(reason)

    for offset, row in enumerate(data_rows, start=2):
        rows_by_number[offset] = row
        row_month = _month(row[0])
        if not re.fullmatch(r"\d{6}", row_month):
            add(offset, 0, "月份必须是6位YYYYMM", row[0])
        else:
            try:
                year, month = int(row_month[:4]), int(row_month[4:])
                monthrange(year, month)
            except ValueError:
                add(offset, 0, "月份不是有效年月", row[0])
            if row_month != selected_month:
                add(offset, 0, f"月份须与页面选择的{selected_month}一致", row[0])

        row_city = _text(row[1])
        if row_city != selected_city:
            add(offset, 1, f"地市须与当前提交地市{selected_city}一致", row[1])
        if _blank(row[2]):
            add(offset, 2, "区县不能为空", row[2])
        if _blank(row[3]):
            add(offset, 3, "姓名不能为空", row[3])

        category = _text(row[6])
        system_id = _text(row[4])
        if category == "家客装维人员":
            if not system_id:
                add(offset, 4, "家客装维人员的代维系统ID不能为空", row[4])
            elif system_id in seen_ids:
                previous = seen_ids[system_id]
                add(offset, 4, f"同一月份代维系统ID重复（首次出现在第{previous}行）", row[4])
                previous_row = rows_by_number[previous]
                add(previous, 4, f"同一月份代维系统ID重复（再次出现在第{offset}行）", previous_row[4])
            else:
                seen_ids[system_id] = offset

        phone = re.sub(r"\.0$", "", _text(row[5]))
        if not re.fullmatch(r"1[3-9]\d{9}", phone):
            add(offset, 5, "手机号必须是11位中国大陆手机号", row[5])

        position = _text(row[7])
        if category not in CATEGORIES:
            add(offset, 6, "人员类别不在允许范围内", row[6])
        elif category != "集客装维人员" and position not in POSITIONS.get(category, set()):
            add(offset, 7, f"职位与人员类别“{category}”不匹配", row[7])
        elif category == "集客装维人员" and not position:
            add(offset, 7, "职位不能为空", row[7])

        area = _text(row[8])
        if area and area not in AREAS:
            add(offset, 8, "维护区域只能填写城区、乡镇或城乡结合", row[8])
        if category == "家客装维人员" and position == "片区维护" and not area:
            add(offset, 8, "家客片区维护人员必须填写维护区域", row[8])

        status = _text(row[9])
        if status not in EMPLOYMENT_STATUSES:
            add(offset, 9, "在职状态只能填写实习期、在职或离职", row[9])

        entry = _date_value(row[10])
        departure = _date_value(row[11]) if not _blank(row[11]) else None
        if not entry:
            add(offset, 10, "入职时间必填，格式为Excel日期或YYYY/MM/DD", row[10])
        elif re.fullmatch(r"\d{6}", selected_month):
            year, month = int(selected_month[:4]), int(selected_month[4:])
            if 1 <= month <= 12 and entry > date(year, month, monthrange(year, month)[1]):
                add(offset, 10, "入职时间不能晚于填报月份最后一天", row[10])
        if status == "离职":
            if not departure:
                add(offset, 11, "离职人员必须填写离职时间", row[11])
            elif entry and departure < entry:
                add(offset, 11, "离职时间不得早于入职时间", row[11])
        elif not _blank(row[11]):
            add(offset, 11, "非离职人员的离职时间必须留空", row[11])

        for column in COUNT_COLUMNS:
            value = row[column]
            required = category == "家客装维人员"
            number = _decimal(value)
            if required and number is None:
                add(offset, column, "家客装维人员必须填写大于或等于0的整数", value)
            elif not _blank(value) and (number is None or number < 0 or number != number.to_integral_value()):
                add(offset, column, "须为大于或等于0的整数", value)

        money: dict[int, Decimal | None] = {}
        for column in MONEY_COLUMNS:
            value = row[column]
            number = _decimal(value)
            money[column] = number
            if number is None:
                add(offset, column, "薪酬字段必填且必须为数字", value)
                continue
            if not _two_decimals(number):
                add(offset, column, "薪酬金额最多保留两位小数", value)
            if column != 19 and number < 0:
                add(offset, column, "除当月奖惩外，其他薪酬金额不得为负数", value)

        formula_specs = [
            (20, [16, 17, 18, 19], "维护实际收入应等于存量底薪+按次绩效+当月补贴+当月奖惩"),
            (24, [20, 21, 22], "应发工资应等于维护实际收入+随销收入+看护收入"),
            (26, [20, 21, 22, 23, 25], "实发工资应等于维护实际收入+随销收入+看护收入-个人应缴保险费-个人所得税"),
        ]
        for target, operands, reason in formula_specs:
            if money.get(target) is None or any(money.get(column) is None for column in operands):
                continue
            expected = sum((money[column] for column in operands[:3]), Decimal("0"))
            if target == 20:
                expected += money[19]
            elif target == 26:
                expected -= money[23] + money[25]
            if abs(money[target] - expected) > TOLERANCE:
                add(offset, target, f"{reason}，允许误差0.01元", row[target])

    return data_rows, issues, error_columns, reasons_by_row


def _result_workbook(
    filename: str,
    content: bytes,
    rows: list[list[Any]],
    error_columns: dict[int, set[int]],
    reasons_by_row: dict[int, list[str]],
) -> Workbook:
    if Path(filename).suffix.lower() == ".xlsx":
        workbook = load_workbook(io.BytesIO(content))
        sheet = workbook["Sheet1"]
    else:
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Sheet1"
        for column, header in enumerate(PAYROLL_HEADERS, start=1):
            sheet.cell(1, column, header)
        for row_number, row in enumerate(rows, start=2):
            for column, value in enumerate(row, start=1):
                sheet.cell(row_number, column, value)
    sheet.cell(1, 29, "稽核结果")
    red_fill = PatternFill("solid", fgColor="FEE2E2")
    red_font = Font(color="B91C1C")
    green_fill = PatternFill("solid", fgColor="ECFDF5")
    for row_number, row in enumerate(rows, start=2):
        reasons = reasons_by_row.get(row_number, [])
        result_cell = sheet.cell(row_number, 29)
        if reasons:
            result_cell.value = "；".join(reasons)
            result_cell.fill = red_fill
            result_cell.font = red_font
            for column in error_columns.get(row_number, set()):
                sheet.cell(row_number, column).fill = red_fill
                sheet.cell(row_number, column).font = red_font
        else:
            result_cell.value = "通过"
            result_cell.fill = green_fill
    sheet.column_dimensions["AC"].width = 80
    return workbook


def _record_submission(
    *,
    submission_id: str,
    city: str,
    month: str,
    filename: str,
    user: dict[str, Any],
    template: Any,
    status: str,
    total_rows: int,
    error_rows: int,
    issue_count: int,
    original_path: str | None = None,
    summary: dict[str, Any] | None = None,
) -> None:
    with connection() as conn:
        conn.execute(
            """INSERT INTO payroll_submissions(
               id,city,month,original_filename,original_path,status,total_rows,error_rows,
               issue_count,template_id,template_version,created_by,created_at,completed_at,
               is_current,summary_json)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                submission_id,
                city,
                month,
                filename,
                original_path,
                status,
                total_rows,
                error_rows,
                issue_count,
                template["id"],
                template["version"],
                user["id"],
                now_text(),
                now_text(),
                int(status == "passed"),
                json.dumps(summary or {}, ensure_ascii=False),
            ),
        )
        audit(
            conn,
            user=user,
            action="payroll.audit",
            object_type="payroll_submission",
            object_id=submission_id,
            result="success" if status == "passed" else "failure",
            summary=f"{city}{month}薪酬附件稽核{status}",
        )


async def audit_upload(
    file: UploadFile, month: str, requested_city: str | None, user: dict[str, Any]
) -> dict[str, Any]:
    if user["role"] not in {"admin", "city_uploader"}:
        raise HTTPException(403, "只有管理员和地市填报员可以上传薪酬明细")
    if not re.fullmatch(r"\d{6}", month or ""):
        raise HTTPException(422, "请选择有效的填报月份")
    try:
        year, month_number = int(month[:4]), int(month[4:])
        monthrange(year, month_number)
    except ValueError as exc:
        raise HTTPException(422, "请选择有效的填报月份") from exc
    city = resolve_city(user, requested_city)
    filename = Path(file.filename or "薪酬明细.xlsx").name
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    if not content:
        raise HTTPException(422, "上传文件为空")
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "文件超过200MB上传上限")
    with connection() as conn:
        template = _active_template(conn)

    submission_id = uuid.uuid4().hex
    try:
        headers, raw_rows, _ = _read_rows(filename, content)
        if [_header_key(value) for value in headers] != [
            _header_key(value) for value in PAYROLL_HEADERS
        ]:
            raise HTTPException(422, "模板结构不正确：28个字段的名称或顺序与当前模板不一致")
        second_row_text = " ".join(_text(value) for value in (raw_rows[0] if raw_rows else []))
        instruction_hits = sum(second_row_text.count(word) for word in ("必填", "上传前", "允许误差"))
        if instruction_hits >= 2:
            raise HTTPException(422, "检测到模板第2行填写说明，请删除第2行后再上传")
    except HTTPException as exc:
        _record_submission(
            submission_id=submission_id,
            city=city,
            month=month,
            filename=filename,
            user=user,
            template=template,
            status="failed",
            total_rows=0,
            error_rows=0,
            issue_count=1,
            summary={"structural_error": str(exc.detail)},
        )
        raise

    rows, issues, error_columns, reasons_by_row = _validate_rows(raw_rows, month, city)
    if not rows:
        issues.append({"row": 0, "column": 0, "field": "文件", "reason": "文件没有可稽核的数据行", "value": ""})
    error_rows = len(reasons_by_row) or (1 if not rows else 0)
    if issues:
        result_path = PAYROLL_TEMP_DIR / f"{submission_id}.xlsx"
        workbook = _result_workbook(filename, content, rows, error_columns, reasons_by_row)
        workbook.save(result_path)
        _record_submission(
            submission_id=submission_id,
            city=city,
            month=month,
            filename=filename,
            user=user,
            template=template,
            status="failed",
            total_rows=len(rows),
            error_rows=error_rows,
            issue_count=len(issues),
            summary={"issue_preview": issues[:100]},
        )
        cleanup_temporary_results()
        return {
            "status": "failed",
            "submission_id": submission_id,
            "city": city,
            "month": month,
            "total_rows": len(rows),
            "error_rows": error_rows,
            "issue_count": len(issues),
            "issues": issues[:200],
            "result_token": submission_id,
            "template_version": template["version"],
        }

    suffix = Path(filename).suffix.lower()
    stored_path = PAYROLL_CURRENT_DIR / f"{city}_{month}_{submission_id}{suffix}"
    stored_path.write_bytes(content)
    old_paths: list[Path] = []
    with connection() as conn:
        previous = conn.execute(
            "SELECT id,original_path FROM payroll_submissions WHERE city=? AND month=? AND is_current=1",
            (city, month),
        ).fetchall()
        for record in previous:
            if record["original_path"]:
                old_paths.append(Path(record["original_path"]))
            conn.execute("DELETE FROM payroll_records WHERE submission_id=?", (record["id"],))
            conn.execute(
                "UPDATE payroll_submissions SET is_current=0,original_path=NULL,status='replaced' WHERE id=?",
                (record["id"],),
            )
        conn.execute(
            """INSERT INTO payroll_submissions(
               id,city,month,original_filename,original_path,status,total_rows,error_rows,
               issue_count,template_id,template_version,created_by,created_at,completed_at,
               is_current,summary_json)
               VALUES(?,?,?,?,?,'passed',?,0,0,?,?,?,?,?,1,'{}')""",
            (
                submission_id,
                city,
                month,
                filename,
                str(stored_path),
                len(rows),
                template["id"],
                template["version"],
                user["id"],
                now_text(),
                now_text(),
            ),
        )
        for row_index, row in enumerate(rows, start=1):
            data = {header: _json_value(value) for header, value in zip(PAYROLL_HEADERS, row)}
            data["月份"] = month
            data["地市"] = city
            data["手机号"] = re.sub(r"\.0$", "", _text(row[5]))
            category = _text(row[6])
            stored_system_id = (
                _text(row[4])
                if category == "家客装维人员"
                else f"__optional_non_home__{row_index}"
            )
            conn.execute(
                """INSERT INTO payroll_records(
                   submission_id,month,city,maintenance_system_id,data_json,created_at)
                   VALUES(?,?,?,?,?,?)""",
                (
                    submission_id,
                    month,
                    city,
                    stored_system_id,
                    json.dumps(data, ensure_ascii=False),
                    now_text(),
                ),
            )
        audit(
            conn,
            user=user,
            action="payroll.audit",
            object_type="payroll_submission",
            object_id=submission_id,
            result="success",
            summary=f"{city}{month}薪酬附件稽核通过，共{len(rows)}行",
        )
    for old_path in old_paths:
        old_path.unlink(missing_ok=True)
    return {
        "status": "passed",
        "submission_id": submission_id,
        "city": city,
        "month": month,
        "total_rows": len(rows),
        "error_rows": 0,
        "issue_count": 0,
        "issues": [],
        "template_version": template["version"],
    }


def cleanup_temporary_results() -> None:
    cutoff = datetime.now().timestamp() - 3600
    for pattern in ("*.xlsx", "*.zip"):
        for path in PAYROLL_TEMP_DIR.glob(pattern):
            try:
                if path.stat().st_mtime < cutoff:
                    path.unlink(missing_ok=True)
            except OSError:
                continue


def payroll_context(user: dict[str, Any], city: str | None = None) -> dict[str, Any]:
    require_payroll_access(user)
    selected_city = user.get("city") if user["role"] == "city_uploader" else city
    with connection() as conn:
        template = _active_template(conn)
        current = None
        if selected_city in JIANGXI_CITIES:
            row = conn.execute(
                """SELECT s.*,u.display_name creator_name FROM payroll_submissions s
                   LEFT JOIN users u ON u.id=s.created_by
                   WHERE s.city=? AND s.is_current=1 ORDER BY s.created_at DESC LIMIT 1""",
                (selected_city,),
            ).fetchone()
            current = dict(row) if row else None
        return {
            "cities": JIANGXI_CITIES,
            "bound_city": user.get("city"),
            "selected_city": selected_city,
            "can_upload": user["role"] in {"admin", "city_uploader"},
            "can_manage_templates": user["role"] == "admin",
            "can_export": can_use_payroll(user, export=True),
            "template": {
                "id": template["id"],
                "version": template["version"],
                "filename": template["filename"],
                "effective_date": template["effective_date"],
            },
            "current": current,
        }


def list_submissions(
    user: dict[str, Any],
    city: str | None,
    year: str | None,
    month: str | None = None,
    status: str | None = None,
    start_month: str | None = None,
    end_month: str | None = None,
) -> list[dict[str, Any]]:
    require_payroll_access(user)
    clauses: list[str] = []
    params: list[Any] = []
    if user["role"] == "city_uploader":
        clauses.append("s.city=?")
        params.append(user["city"])
    elif city:
        if city not in JIANGXI_CITIES:
            raise HTTPException(422, "地市不在江西省地市范围内")
        clauses.append("s.city=?")
        params.append(city)
    def checked_month(value: str, label: str) -> str:
        if not re.fullmatch(r"\d{6}", value):
            raise HTTPException(422, f"{label}格式不正确")
        try:
            monthrange(int(value[:4]), int(value[4:]))
        except ValueError as exc:
            raise HTTPException(422, f"{label}格式不正确") from exc
        return value

    if month:
        checked_month(month, "月份")
        clauses.append("s.month=?")
        params.append(month)
    elif start_month or end_month:
        if not start_month or not end_month:
            raise HTTPException(422, "月份范围必须同时选择开始月份和结束月份")
        checked_month(start_month, "开始月份")
        checked_month(end_month, "结束月份")
        if start_month > end_month:
            raise HTTPException(422, "开始月份不能晚于结束月份")
        clauses.append("s.month BETWEEN ? AND ?")
        params.extend([start_month, end_month])
    elif year:
        if not re.fullmatch(r"\d{4}", year):
            raise HTTPException(422, "年份格式不正确")
        clauses.append("s.month LIKE ?")
        params.append(f"{year}%")
    if status and status != "all":
        if status == "current":
            clauses.append("s.is_current=1")
        elif status in {"failed", "replaced"}:
            clauses.append("s.status=?")
            params.append(status)
        else:
            raise HTTPException(422, "稽核状态筛选值不正确")
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    with connection() as conn:
        rows = conn.execute(
            f"""SELECT s.id,s.city,s.month,s.original_filename,s.status,s.total_rows,
               s.error_rows,s.issue_count,s.template_version,s.created_at,s.completed_at,
               s.is_current,s.original_path,u.display_name creator_name
               FROM payroll_submissions s LEFT JOIN users u ON u.id=s.created_by
               {where} ORDER BY s.created_at DESC LIMIT 300""",
            params,
        ).fetchall()
        return [
            {
                **dict(row),
                "downloadable": bool(row["is_current"] and row["original_path"]),
                "original_path": None,
            }
            for row in rows
        ]


def delete_submissions(submission_ids: list[str], user: dict[str, Any]) -> dict[str, Any]:
    if user["role"] != "admin":
        raise HTTPException(403, "仅管理员可以删除薪酬稽核数据")
    ids = list(dict.fromkeys(item.strip() for item in submission_ids if item.strip()))
    if not ids:
        raise HTTPException(422, "请至少选择一条提交记录")
    if len(ids) > 300:
        raise HTTPException(422, "单次最多删除300条提交记录")
    placeholders = ",".join("?" for _ in ids)
    stored_paths: list[Path] = []
    result_paths: list[Path] = []
    with connection() as conn:
        rows = conn.execute(
            f"SELECT id,original_path FROM payroll_submissions WHERE id IN ({placeholders})",
            ids,
        ).fetchall()
        if not rows:
            raise HTTPException(404, "所选提交记录不存在或已删除")
        found_ids = [row["id"] for row in rows]
        stored_paths = [Path(row["original_path"]) for row in rows if row["original_path"]]
        result_paths = [PAYROLL_TEMP_DIR / f"{row['id']}.xlsx" for row in rows]
        found_placeholders = ",".join("?" for _ in found_ids)
        conn.execute(
            f"DELETE FROM payroll_submissions WHERE id IN ({found_placeholders})",
            found_ids,
        )
        audit(
            conn,
            user=user,
            action="payroll.submission.delete",
            object_type="payroll_submission",
            object_id=",".join(found_ids),
            summary=f"批量删除{len(found_ids)}条薪酬稽核提交记录及关联明细",
        )
    for path in [*stored_paths, *result_paths]:
        path.unlink(missing_ok=True)
    return {"success": True, "deleted_count": len(found_ids)}


def _visible_payroll_data(data_json: str, user: dict[str, Any]) -> dict[str, Any]:
    data = json.loads(data_json)
    if user["role"] != "admin" and not _blank(data.get(PHONE_FIELD)):
        data[PHONE_FIELD] = "***********"
    return data


def _payroll_workbook(rows, user: dict[str, Any], *, sheet_name: str) -> Workbook:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = sheet_name
    sheet.append(PAYROLL_HEADERS)
    for row_index, row in enumerate(rows, start=2):
        data = _visible_payroll_data(row["data_json"], user)
        values = []
        for header in PAYROLL_HEADERS:
            value = data.get(header)
            if header in {"入职时间", "离职时间（非必填）"} and value:
                try:
                    value = date.fromisoformat(str(value)[:10])
                except ValueError:
                    pass
            values.append(value)
        sheet.append(values)
        cells = sheet[row_index]
        for cell in cells:
            if isinstance(cell.value, str):
                cell.data_type = "s"
        for index in (0, 4, 5):
            cells[index].number_format = "@"
        for index in (10, 11):
            cells[index].number_format = "yyyy/mm/dd"
        for index in COUNT_COLUMNS:
            cells[index].number_format = "#,##0"
        for index in MONEY_COLUMNS:
            cells[index].number_format = "#,##0.00"
    if sheet.max_row == 1:
        raise HTTPException(422, "当前筛选结果没有可汇总的有效薪酬明细")
    header_fill = PatternFill("solid", fgColor="1677FF")
    for cell in sheet[1]:
        cell.fill = header_fill
        cell.font = Font(color="FFFFFF", bold=True)
        cell.alignment = Alignment(horizontal="center", vertical="center")
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = f"A1:AB{sheet.max_row}"
    sheet.sheet_view.showGridLines = False
    sheet.row_dimensions[1].height = 28
    widths = [12, 12, 14, 12, 18, 16, 18, 16, 14, 14, 14, 18] + [20] * 16
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[chr(64 + index) if index <= 26 else f"A{chr(64 + index - 26)}"].width = width
    return workbook


def _submission_workbook(conn, user: dict[str, Any], submission_id: str) -> Workbook:
    # Rebuild from validated data so hidden tabs, comments and cached data from
    # the submitted file cannot carry the original phone number into the download.
    rows = conn.execute("SELECT data_json FROM payroll_records WHERE submission_id=? ORDER BY id", (submission_id,))
    return _payroll_workbook(rows, user, sheet_name="Sheet1")


def _masked_filename(city: str, month: str) -> str:
    return f"{city}_{month}_装维薪酬明细_手机号脱敏.xlsx"


def prepare_submission_download(user: dict[str, Any], submission_id: str) -> tuple[Path, str, bool]:
    require_payroll_access(user, export=True)
    with connection() as conn:
        row = conn.execute(
            "SELECT * FROM payroll_submissions WHERE id=?", (submission_id,)
        ).fetchone()
        if not row:
            raise HTTPException(404, "提交记录不存在")
        if user["role"] == "city_uploader" and row["city"] != user.get("city"):
            raise HTTPException(403, "无权下载其他地市的薪酬附件")
        if not row["is_current"] or not row["original_path"]:
            raise HTTPException(410, "该历史附件已按版本规则删除")
        path = Path(row["original_path"])
        if not path.exists():
            raise HTTPException(404, "当前有效附件不存在")
        if user["role"] == "admin":
            return path, path.name, False
        workbook = _submission_workbook(conn, user, submission_id)
    output_path = PAYROLL_TEMP_DIR / f"payroll_masked_{uuid.uuid4().hex}.xlsx"
    try:
        workbook.save(output_path)
    except BaseException:
        output_path.unlink(missing_ok=True)
        raise
    return output_path, _masked_filename(row["city"], row["month"]), True


def build_submission_archive(
    user: dict[str, Any], submission_ids: list[str]
) -> tuple[Path, str]:
    """将用户勾选的当前有效附件打包，每份月度数据仍保持为独立文件。"""
    require_payroll_access(user, export=True)
    ids = list(dict.fromkeys(item.strip() for item in submission_ids if item.strip()))
    if not ids:
        raise HTTPException(422, "请至少选择一条可下载的提交记录")
    if len(ids) > 300:
        raise HTTPException(422, "单次最多批量下载300条提交记录")
    placeholders = ",".join("?" for _ in ids)
    with connection() as conn:
        rows = conn.execute(
            f"""SELECT id,city,month,original_filename,original_path,is_current
                FROM payroll_submissions WHERE id IN ({placeholders})""",
            ids,
        ).fetchall()
        rows_by_id = {row["id"]: row for row in rows}
        if len(rows_by_id) != len(ids):
            raise HTTPException(404, "部分所选提交记录不存在或已删除")
        ordered_rows = [rows_by_id[item_id] for item_id in ids]
        if user["role"] == "city_uploader" and any(
            row["city"] != user.get("city") for row in ordered_rows
        ):
            raise HTTPException(403, "无权下载其他地市的薪酬附件")
        unavailable = [
            row
            for row in ordered_rows
            if not row["is_current"]
            or not row["original_path"]
            or not Path(row["original_path"]).exists()
        ]
        if unavailable:
            raise HTTPException(422, "批量下载仅支持“当前有效”且附件仍存在的记录")

        archive_name = f"装维薪酬批量下载_{datetime.now().strftime('%Y%m%d_%H%M%S')}.zip"
        archive_path = PAYROLL_TEMP_DIR / f"payroll_batch_{uuid.uuid4().hex}.zip"
        used_names: set[str] = set()
        try:
            with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as archive:
                for row in ordered_rows:
                    original_name = Path(row["original_filename"]).name
                    entry_name = (f"{row['city']}_{row['month']}_{original_name}" if user["role"] == "admin"
                                  else _masked_filename(row["city"], row["month"]))
                    if entry_name in used_names:
                        stem = Path(entry_name).stem
                        suffix = Path(entry_name).suffix
                        entry_name = f"{stem}_{row['id'][:8]}{suffix}"
                    used_names.add(entry_name)
                    if user["role"] == "admin":
                        archive.write(Path(row["original_path"]), arcname=entry_name)
                    else:
                        with archive.open(entry_name, "w") as destination:
                            _submission_workbook(conn, user, row["id"]).save(destination)
        except BaseException:
            archive_path.unlink(missing_ok=True)
            raise
        audit(
            conn,
            user=user,
            action="payroll.submission.batch_export",
            object_type="payroll_submission",
            object_id=",".join(ids),
            summary=f"批量下载{len(ids)}份薪酬明细附件",
        )
    return archive_path, archive_name


def export_filtered_records(
    user: dict[str, Any],
    city: str | None,
    year: str | None,
    month: str | None = None,
    status: str | None = None,
    start_month: str | None = None,
    end_month: str | None = None,
) -> tuple[Path, str]:
    """把当前筛选结果中仍有效的薪酬明细汇总到一张工作表。"""
    require_payroll_access(user, export=True)
    submissions = list_submissions(
        user, city, year, month, status, start_month, end_month
    )
    current_ids = [row["id"] for row in submissions if row["downloadable"]]
    if not current_ids:
        raise HTTPException(422, "当前筛选结果没有可汇总的有效薪酬明细")

    placeholders = ",".join("?" for _ in current_ids)
    with connection() as conn:
        rows = conn.execute(
            f"""SELECT r.data_json FROM payroll_records r
                JOIN payroll_submissions s ON s.id=r.submission_id
                WHERE r.submission_id IN ({placeholders}) AND s.is_current=1
                ORDER BY r.month,r.city,r.id""",
            current_ids,
        ).fetchall()
        workbook = _payroll_workbook(rows, user, sheet_name="装维薪酬明细")

        scope = user.get("city") if user["role"] == "city_uploader" else city
        scope_label = scope or "全省"
        if month:
            period_label = month
        elif start_month and end_month:
            period_label = f"{start_month}-{end_month}"
        elif year:
            period_label = year
        else:
            period_label = "全部月份"
        filename = f"{scope_label}装维薪酬明细汇总_{period_label}.xlsx"
        output_path = PAYROLL_TEMP_DIR / f"payroll_export_{uuid.uuid4().hex}.xlsx"
        workbook.save(output_path)
        audit(
            conn,
            user=user,
            action="payroll.records.export",
            object_type="payroll_record",
            object_id=",".join(current_ids),
            summary=f"导出{scope_label}{period_label}薪酬明细{len(rows)}条",
        )
    return output_path, filename


def get_result_file(user: dict[str, Any], token: str) -> Path:
    with connection() as conn:
        row = conn.execute(
            "SELECT city,created_by,status FROM payroll_submissions WHERE id=?", (token,)
        ).fetchone()
        if not row or row["status"] != "failed":
            raise HTTPException(404, "稽核结果不存在或已失效")
        if user["role"] != "admin" and row["created_by"] != user["id"]:
            raise HTTPException(403, "无权下载该稽核结果")
    path = PAYROLL_TEMP_DIR / f"{token}.xlsx"
    if not path.exists():
        raise HTTPException(410, "稽核结果已过期，请重新上传稽核")
    return path


async def reaudit_submission(submission_id: str, user: dict[str, Any]) -> dict[str, Any]:
    with connection() as conn:
        row = conn.execute(
            "SELECT * FROM payroll_submissions WHERE id=? AND is_current=1",
            (submission_id,),
        ).fetchone()
        if not row or not row["original_path"]:
            raise HTTPException(404, "当前有效提交不存在")
        path = Path(row["original_path"])
        if not path.exists():
            raise HTTPException(404, "当前有效附件不存在")
        month = row["month"]
        city = row["city"]
        filename = row["original_filename"]
    upload = UploadFile(filename=filename, file=io.BytesIO(path.read_bytes()))
    return await audit_upload(upload, month, city, user)


def list_records(
    user: dict[str, Any], city: str | None, month: str | None, page: int, page_size: int
) -> dict[str, Any]:
    require_payroll_access(user)
    clauses: list[str] = ["s.is_current=1"]
    params: list[Any] = []
    if user["role"] == "city_uploader":
        clauses.append("r.city=?")
        params.append(user["city"])
    elif city:
        clauses.append("r.city=?")
        params.append(city)
    if month:
        clauses.append("r.month=?")
        params.append(month)
    page = max(page, 1)
    page_size = min(max(page_size, 1), 200)
    where = " AND ".join(clauses)
    with connection() as conn:
        total = conn.execute(
            f"""SELECT COUNT(*) FROM payroll_records r
               JOIN payroll_submissions s ON s.id=r.submission_id WHERE {where}""",
            params,
        ).fetchone()[0]
        rows = conn.execute(
            f"""SELECT r.id,r.data_json FROM payroll_records r
               JOIN payroll_submissions s ON s.id=r.submission_id WHERE {where}
               ORDER BY r.id LIMIT ? OFFSET ?""",
            [*params, page_size, (page - 1) * page_size],
        ).fetchall()
        return {
            "headers": PAYROLL_HEADERS,
            "rows": [{"_row_id": row["id"], **_visible_payroll_data(row["data_json"], user)} for row in rows],
            "page": page,
            "page_size": page_size,
            "total": total,
            "total_pages": max(1, (total + page_size - 1) // page_size),
        }


def save_template(
    file: UploadFile,
    content: bytes,
    version: str,
    effective_date: str,
    user: dict[str, Any],
) -> dict[str, Any]:
    if Path(file.filename or "").suffix.lower() != ".xlsx":
        raise HTTPException(422, "模板管理仅支持.xlsx格式")
    try:
        headers, _, _ = _read_rows(file.filename or "template.xlsx", content)
    except HTTPException:
        raise
    if [_header_key(value) for value in headers] != [_header_key(value) for value in PAYROLL_HEADERS]:
        raise HTTPException(422, "模板结构不正确：28个字段的名称或顺序不一致")
    try:
        date.fromisoformat(effective_date)
    except ValueError as exc:
        raise HTTPException(422, "启用日期格式必须为YYYY-MM-DD") from exc
    safe_version = re.sub(r"[^0-9A-Za-z._-]", "_", version.strip())
    if not safe_version:
        raise HTTPException(422, "模板版本不能为空")
    target = PAYROLL_TEMPLATE_DIR / f"薪酬收集表模板_{safe_version}.xlsx"
    target.write_bytes(content)
    with connection() as conn:
        try:
            cursor = conn.execute(
                """INSERT INTO payroll_templates(version,filename,stored_path,effective_date,status,
                   created_by,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)""",
                (
                    version.strip(),
                    target.name,
                    str(target),
                    effective_date,
                    "active" if effective_date <= date.today().isoformat() else "scheduled",
                    user["id"],
                    now_text(),
                    now_text(),
                ),
            )
        except Exception as exc:
            target.unlink(missing_ok=True)
            raise HTTPException(409, "模板版本已经存在") from exc
        audit(
            conn,
            user=user,
            action="payroll.template.create",
            object_type="payroll_template",
            object_id=cursor.lastrowid,
            summary=f"新增薪酬模板 {version}",
        )
        return {"id": cursor.lastrowid, "version": version, "effective_date": effective_date}


def active_template_path() -> tuple[Path, str]:
    with connection() as conn:
        row = _active_template(conn)
        path = Path(row["stored_path"])
        if not path.exists():
            raise HTTPException(404, "当前模板文件不存在")
        return path, row["filename"]
