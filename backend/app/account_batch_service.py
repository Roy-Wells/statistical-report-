from __future__ import annotations

import re
import secrets
from io import BytesIO
from pathlib import Path
from random import SystemRandom
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.worksheet.datavalidation import DataValidation

from .config import EXPORT_DIR, ensure_directories
from .db import audit, connection, now_text
from .payroll_service import JIANGXI_CITIES
from .security import hash_password


ACCOUNT_HEADERS = ["登录账号", "姓名", "角色", "部门", "绑定地市"]
ROLE_LABELS = {
    "管理员": "admin",
    "报表设计者": "designer",
    "普通查看者": "viewer",
    "地市填报员": "city_uploader",
    "割接审核员": "cutover_auditor",
}
ROLE_CODES = {value: value for value in ROLE_LABELS.values()}
MAX_BATCH_ROWS = 500
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9._-]{3,50}$")


class BatchAccountValidationError(ValueError):
    def __init__(self, errors: list[dict[str, Any]]):
        super().__init__("批量账号模板校验未通过")
        self.errors = errors


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value)).strip()
    return str(value).strip()


def _new_password(length: int = 14) -> str:
    upper = "ABCDEFGHJKLMNPQRSTUVWXYZ"
    lower = "abcdefghijkmnopqrstuvwxyz"
    digits = "23456789"
    symbols = "@#$%"
    alphabet = upper + lower + digits + symbols
    characters = [
        secrets.choice(upper),
        secrets.choice(lower),
        secrets.choice(digits),
        secrets.choice(symbols),
    ]
    characters.extend(secrets.choice(alphabet) for _ in range(length - len(characters)))
    SystemRandom().shuffle(characters)
    return "".join(characters)


def build_account_template() -> Path:
    ensure_directories()
    with connection() as conn:
        departments = [
            row["name"]
            for row in conn.execute(
                "SELECT name FROM departments WHERE status='active' ORDER BY id"
            ).fetchall()
        ]

    workbook = Workbook()
    data_sheet = workbook.active
    data_sheet.title = "账号导入"
    data_sheet.append(ACCOUNT_HEADERS)
    data_sheet.freeze_panes = "A2"
    data_sheet.auto_filter.ref = "A1:E501"
    data_sheet.row_dimensions[1].height = 28
    widths = {"A": 24, "B": 18, "C": 20, "D": 22, "E": 18}
    for column, width in widths.items():
        data_sheet.column_dimensions[column].width = width
    for cell in data_sheet[1]:
        cell.fill = PatternFill("solid", fgColor="1677FF")
        cell.font = Font(color="FFFFFF", bold=True)
        cell.alignment = Alignment(horizontal="center", vertical="center")

    instructions = workbook.create_sheet("填写说明")
    instructions.append(["项目", "填写要求"])
    instruction_rows = [
        ("登录账号", "必填；3—50位，仅支持英文字母、数字、点、下划线和短横线；不能与现有账号重复。"),
        ("姓名", "必填；填写账号使用人的姓名或岗位名称。"),
        ("角色", "必填；请从下拉选项中选择：管理员、报表设计者、普通查看者、地市填报员、割接审核员。"),
        ("部门", "必填；请从系统当前启用的部门中选择。"),
        ("绑定地市", "仅地市填报员必填；其他角色请留空。"),
        ("导入规则", "单次最多500个账号。系统会先校验整份文件，存在任何错误时不会创建账号。"),
        ("初始密码", "无需填写。导入成功后系统为每个账号生成独立随机密码，并下载开通结果表。账号首次登录必须修改密码。"),
    ]
    for row in instruction_rows:
        instructions.append(row)
    instructions.column_dimensions["A"].width = 18
    instructions.column_dimensions["B"].width = 92
    instructions.freeze_panes = "A2"
    for cell in instructions[1]:
        cell.fill = PatternFill("solid", fgColor="1677FF")
        cell.font = Font(color="FFFFFF", bold=True)
        cell.alignment = Alignment(horizontal="center")
    for row in instructions.iter_rows(min_row=2):
        row[0].font = Font(bold=True, color="334155")
        row[1].alignment = Alignment(wrap_text=True, vertical="top")

    options = workbook.create_sheet("_选项")
    options.append(["角色", "部门", "地市"])
    option_count = max(len(ROLE_LABELS), len(departments), len(JIANGXI_CITIES))
    role_names = list(ROLE_LABELS)
    for index in range(option_count):
        options.append(
            [
                role_names[index] if index < len(role_names) else None,
                departments[index] if index < len(departments) else None,
                JIANGXI_CITIES[index] if index < len(JIANGXI_CITIES) else None,
            ]
        )
    options.sheet_state = "hidden"

    workbook.defined_names.add(
        DefinedName("BatchRoleOptions", attr_text=f"'_选项'!$A$2:$A${len(role_names) + 1}")
    )
    workbook.defined_names.add(
        DefinedName(
            "BatchDepartmentOptions",
            attr_text=f"'_选项'!$B$2:$B${max(2, len(departments) + 1)}",
        )
    )
    workbook.defined_names.add(
        DefinedName(
            "BatchCityOptions",
            attr_text=f"'_选项'!$C$2:$C${len(JIANGXI_CITIES) + 1}",
        )
    )

    role_validation = DataValidation(
        type="list", formula1="=BatchRoleOptions", allow_blank=False
    )
    department_validation = DataValidation(
        type="list", formula1="=BatchDepartmentOptions", allow_blank=False
    )
    city_validation = DataValidation(
        type="list", formula1="=BatchCityOptions", allow_blank=True
    )
    for validation, target in (
        (role_validation, "C2:C501"),
        (department_validation, "D2:D501"),
        (city_validation, "E2:E501"),
    ):
        data_sheet.add_data_validation(validation)
        validation.add(target)

    data_sheet.conditional_formatting.add(
        "E2:E501",
        FormulaRule(
            formula=['AND($C2="地市填报员",$E2="")'],
            fill=PatternFill("solid", fgColor="FEE2E2"),
        ),
    )

    path = EXPORT_DIR / "批量开通账号模板.xlsx"
    workbook.save(path)
    return path


def batch_create_accounts(
    *,
    content: bytes,
    filename: str,
    operator: dict[str, Any],
    ip_address: str,
) -> dict[str, Any]:
    if not filename.lower().endswith(".xlsx"):
        raise BatchAccountValidationError(
            [{"row": 0, "field": "文件", "message": "仅支持 .xlsx 模板文件"}]
        )
    try:
        workbook = load_workbook(BytesIO(content), read_only=True, data_only=True)
    except Exception as exc:
        raise BatchAccountValidationError(
            [{"row": 0, "field": "文件", "message": "Excel 文件无法读取或已经损坏"}]
        ) from exc
    if "账号导入" not in workbook.sheetnames:
        raise BatchAccountValidationError(
            [{"row": 0, "field": "工作表", "message": "缺少“账号导入”工作表，请使用最新模板"}]
        )

    sheet = workbook["账号导入"]
    headers = [_text(sheet.cell(1, index).value) for index in range(1, len(ACCOUNT_HEADERS) + 1)]
    if headers != ACCOUNT_HEADERS:
        raise BatchAccountValidationError(
            [{"row": 1, "field": "表头", "message": "模板表头或字段顺序不正确，请重新下载最新模板"}]
        )

    raw_rows: list[dict[str, str | int]] = []
    for row_number, values in enumerate(
        sheet.iter_rows(min_row=2, max_col=len(ACCOUNT_HEADERS), values_only=True), start=2
    ):
        texts = [_text(value) for value in values]
        if not any(texts):
            continue
        raw_rows.append(
            {
                "row": row_number,
                "username": texts[0],
                "display_name": texts[1],
                "role_text": texts[2],
                "department_name": texts[3],
                "city": texts[4],
            }
        )
    workbook.close()

    errors: list[dict[str, Any]] = []
    if not raw_rows:
        errors.append({"row": 0, "field": "数据", "message": "模板中没有可导入的账号数据"})
    if len(raw_rows) > MAX_BATCH_ROWS:
        errors.append(
            {"row": 0, "field": "数据", "message": f"单次最多开通 {MAX_BATCH_ROWS} 个账号"}
        )

    with connection() as conn:
        department_map = {
            row["name"]: row["id"]
            for row in conn.execute(
                "SELECT id,name FROM departments WHERE status='active'"
            ).fetchall()
        }
        existing_usernames = {
            row["username"]
            for row in conn.execute("SELECT username FROM users").fetchall()
        }

    seen_usernames: set[str] = set()
    normalized: list[dict[str, Any]] = []
    for raw in raw_rows:
        row_number = int(raw["row"])
        username = str(raw["username"])
        display_name = str(raw["display_name"])
        role_text = str(raw["role_text"])
        department_name = str(raw["department_name"])
        city = str(raw["city"])
        role = ROLE_LABELS.get(role_text) or ROLE_CODES.get(role_text)
        row_errors: list[tuple[str, str]] = []
        if not username:
            row_errors.append(("登录账号", "不能为空"))
        elif not USERNAME_PATTERN.fullmatch(username):
            row_errors.append(("登录账号", "须为3—50位英文字母、数字、点、下划线或短横线"))
        elif username in seen_usernames:
            row_errors.append(("登录账号", "在本次模板中重复"))
        elif username in existing_usernames:
            row_errors.append(("登录账号", "系统中已经存在"))
        if not display_name:
            row_errors.append(("姓名", "不能为空"))
        if not role:
            row_errors.append(("角色", "不是系统支持的角色"))
        if not department_name:
            row_errors.append(("部门", "不能为空"))
        elif department_name not in department_map:
            row_errors.append(("部门", "部门不存在或已停用"))
        if role == "city_uploader" and city not in JIANGXI_CITIES:
            row_errors.append(("绑定地市", "地市填报员必须选择一个江西省地市"))
        if role != "city_uploader" and city:
            row_errors.append(("绑定地市", "仅地市填报员可以填写绑定地市"))
        for field, message in row_errors:
            errors.append({"row": row_number, "field": field, "message": message})
        seen_usernames.add(username)
        if not row_errors:
            normalized.append(
                {
                    "username": username,
                    "display_name": display_name,
                    "role": role,
                    "role_name": role_text if role_text in ROLE_LABELS else next(
                        label for label, code in ROLE_LABELS.items() if code == role
                    ),
                    "department_id": department_map[department_name],
                    "department_name": department_name,
                    "city": city if role == "city_uploader" else None,
                }
            )
    if errors:
        raise BatchAccountValidationError(errors[:200])

    created: list[dict[str, Any]] = []
    created_at = now_text()
    with connection() as conn:
        for item in normalized:
            password = _new_password()
            cursor = conn.execute(
                """INSERT INTO users(
                   username,display_name,password_hash,role,department_id,city,
                   status,must_change_password,created_at,updated_at
                   ) VALUES(?,?,?,?,?,?,'active',1,?,?)""",
                (
                    item["username"],
                    item["display_name"],
                    hash_password(password),
                    item["role"],
                    item["department_id"],
                    item["city"],
                    created_at,
                    created_at,
                ),
            )
            created.append(
                {
                    "id": cursor.lastrowid,
                    "username": item["username"],
                    "display_name": item["display_name"],
                    "initial_password": password,
                    "role": item["role"],
                    "role_name": item["role_name"],
                    "department_name": item["department_name"],
                    "city": item["city"] or "",
                }
            )
        audit(
            conn,
            user=operator,
            action="user.batch_create",
            object_type="user",
            object_id=f"batch:{created_at}",
            ip_address=ip_address,
            summary=f"批量开通账号 {len(created)} 个",
        )
    return {"created_count": len(created), "accounts": created}
