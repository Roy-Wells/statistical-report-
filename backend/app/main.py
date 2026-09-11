from __future__ import annotations

import json
import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from .config import FRONTEND_ORIGINS, TIMEZONE
from .dataset_service import (
    export_table,
    distinct_values,
    get_table_detail,
    import_upload,
    inspect_upload,
    list_tables,
    query_rows,
)
from .db import audit, connection, init_database, now_text
from .formula_engine import FUNCTIONS, DISPLAY_FORMATS, validate_formula
from .report_service import (
    dashboard_summary,
    export_report,
    get_report,
    list_reports,
    publish_report,
    query_report,
    save_report,
)
from .security import (
    create_access_token,
    decode_access_token,
    decrypt_secret,
    encrypt_secret,
    hash_password,
    verify_password,
)


app = FastAPI(
    title="指标分析与快速报表平台 API",
    description="本地开发版接口服务，所有权限、导入、公式和报表查询均由服务端校验。",
    version="0.1.0",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=FRONTEND_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
security = HTTPBearer(auto_error=False)


@app.on_event("startup")
def startup() -> None:
    init_database()


class LoginPayload(BaseModel):
    username: str
    password: str


class FormulaPayload(BaseModel):
    name: str = "未命名指标"
    expression: str
    table_id: int
    display_format: str = "number"
    calculation_level: str = "aggregate"


class ReportPayload(BaseModel):
    name: str
    description: str = ""
    config: dict[str, Any]


class RelationPayload(BaseModel):
    name: str
    main_table_id: int
    related_table_id: int
    main_field_id: int
    related_field_id: int
    relation_type: str = "one_to_one"
    join_type: str = "left"


class DepartmentPayload(BaseModel):
    name: str


class UserPayload(BaseModel):
    username: str
    display_name: str
    password: str = Field(min_length=8)
    role: str
    department_id: int


class TablePermissionPayload(BaseModel):
    department_id: int
    table_id: int
    enabled: bool = True
    city_field: str | None = None
    cities: list[str] = []
    county_field: str | None = None
    counties: list[str] = []


class ReportPermissionPayload(BaseModel):
    department_id: int
    report_id: int
    enabled: bool = True


class AIConfigPayload(BaseModel):
    provider: str = "OpenAI兼容服务"
    base_url: str
    model: str
    api_key: str | None = None
    enabled: bool = True


class AIAdvicePayload(BaseModel):
    question: str
    table_id: int
    current_formula: str = ""


def public_user(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "username": row["username"],
        "display_name": row["display_name"],
        "role": row["role"],
        "department_id": row["department_id"],
        "department_name": row["department_name"] if "department_name" in row.keys() else None,
        "status": row["status"],
        "must_change_password": bool(row["must_change_password"]),
    }


def current_user(credentials: HTTPAuthorizationCredentials | None = Depends(security)) -> dict[str, Any]:
    if not credentials:
        raise HTTPException(401, "请先登录")
    user_id = decode_access_token(credentials.credentials)
    if not user_id:
        raise HTTPException(401, "登录已失效，请重新登录")
    with connection() as conn:
        row = conn.execute("SELECT u.*,d.name department_name FROM users u JOIN departments d ON d.id=u.department_id WHERE u.id=?", (user_id,)).fetchone()
        if not row or row["status"] != "active":
            raise HTTPException(401, "账号不存在或已停用")
        return public_user(row)


def require_roles(*roles: str):
    def dependency(user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
        if user["role"] not in roles:
            raise HTTPException(403, "当前账号没有执行此操作的权限")
        return user

    return dependency


def client_ip(request: Request) -> str:
    return request.client.host if request.client else ""


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "time": now_text(), "timezone": TIMEZONE}


@app.post("/api/auth/login")
def login(payload: LoginPayload, request: Request) -> dict[str, Any]:
    with connection() as conn:
        row = conn.execute("SELECT u.*,d.name department_name FROM users u JOIN departments d ON d.id=u.department_id WHERE u.username=?", (payload.username.strip(),)).fetchone()
        success = bool(row and row["status"] == "active" and verify_password(payload.password, row["password_hash"]))
        audit(conn, user=public_user(row) if row else None, action="auth.login", object_type="user", object_id=row["id"] if row else payload.username, result="success" if success else "failure", ip_address=client_ip(request), summary="账号登录")
        if not success:
            raise HTTPException(401, "账号或密码错误，或账号已停用")
        user = public_user(row)
        return {"access_token": create_access_token(row["id"]), "token_type": "bearer", "user": user}


@app.get("/api/auth/me")
def me(user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return user


@app.post("/api/auth/logout")
def logout(request: Request, user: dict[str, Any] = Depends(current_user)) -> dict[str, bool]:
    with connection() as conn:
        audit(conn, user=user, action="auth.logout", object_type="user", object_id=user["id"], ip_address=client_ip(request), summary="退出登录")
    return {"success": True}


@app.get("/api/dashboard")
def dashboard(user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return dashboard_summary(user)


@app.get("/api/datasets")
def datasets(user: dict[str, Any] = Depends(current_user)) -> list[dict[str, Any]]:
    return list_tables(user)


@app.get("/api/datasets/{table_id}")
def dataset_detail(table_id: int, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return get_table_detail(table_id, user)


@app.get("/api/datasets/{table_id}/rows")
def dataset_rows(
    table_id: int,
    page: int = 1,
    page_size: int = 20,
    search: str = "",
    sort_by: str | None = None,
    sort_dir: str = "asc",
    filters: str = "{}",
    user: dict[str, Any] = Depends(current_user),
) -> dict[str, Any]:
    try:
        parsed_filters = json.loads(filters)
    except json.JSONDecodeError as exc:
        raise HTTPException(422, "筛选条件格式错误") from exc
    return query_rows(table_id, user, page=page, page_size=page_size, search=search, sort_by=sort_by, sort_dir=sort_dir, filters=parsed_filters)


@app.get("/api/datasets/{table_id}/export")
def dataset_export(table_id: int, search: str = "", filters: str = "{}", user: dict[str, Any] = Depends(current_user)) -> FileResponse:
    try:
        parsed_filters = json.loads(filters)
    except json.JSONDecodeError as exc:
        raise HTTPException(422, "筛选条件格式错误") from exc
    path = export_table(table_id, user, search, parsed_filters)
    return FileResponse(path, filename=path.name, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.get("/api/datasets/{table_id}/values")
def dataset_values(
    table_id: int,
    field: str,
    parent_field: str | None = None,
    parent_value: str | None = None,
    user: dict[str, Any] = Depends(current_user),
) -> list[Any]:
    return distinct_values(table_id, field, user, parent_field, parent_value)


@app.post("/api/imports/inspect")
async def import_inspect(file: UploadFile = File(...), user: dict[str, Any] = Depends(require_roles("admin", "designer"))) -> dict[str, Any]:
    return await inspect_upload(file, user)


@app.post("/api/imports/{upload_id}/commit")
def import_commit(upload_id: str, config: str = Form(...), user: dict[str, Any] = Depends(require_roles("admin", "designer"))) -> dict[str, Any]:
    try:
        payload = json.loads(config)
    except json.JSONDecodeError as exc:
        raise HTTPException(422, "导入配置格式错误") from exc
    return import_upload(upload_id, payload.get("sheets", []), user)


@app.get("/api/imports")
def imports(user: dict[str, Any] = Depends(current_user)) -> list[dict[str, Any]]:
    with connection() as conn:
        params: list[Any] = []
        where = ""
        if user["role"] != "admin":
            where = " WHERE i.created_by=?"
            params.append(user["id"])
        rows = conn.execute(f"SELECT i.id,i.filename,i.size_bytes,i.status,i.progress,i.error_message,i.created_at,i.updated_at,u.display_name creator_name FROM imports i LEFT JOIN users u ON u.id=i.created_by{where} ORDER BY i.created_at DESC LIMIT 100", params).fetchall()
        return [dict(row) for row in rows]


@app.get("/api/formulas/catalog")
def formula_catalog(user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return {"functions": [{"code": name, **spec} for name, spec in FUNCTIONS.items()], "display_formats": sorted(DISPLAY_FORMATS)}


@app.get("/api/formulas")
def formulas(table_id: int | None = None, user: dict[str, Any] = Depends(current_user)) -> list[dict[str, Any]]:
    with connection() as conn:
        params: list[Any] = []
        where = " WHERE f.deleted_at IS NULL"
        if table_id:
            where += " AND f.table_id=?"
            params.append(table_id)
        rows = conn.execute(f"SELECT f.*,t.name table_name,u.display_name creator_name FROM formulas f LEFT JOIN data_tables t ON t.id=f.table_id LEFT JOIN users u ON u.id=f.created_by{where} ORDER BY f.updated_at DESC", params).fetchall()
        return [{**dict(row), "ast": json.loads(row["ast_json"])} for row in rows]


def field_types(conn, table_id: int) -> dict[str, str]:
    return {row["display_name"]: row["data_type"] for row in conn.execute("SELECT display_name,data_type FROM table_fields WHERE table_id=?", (table_id,))}


@app.post("/api/formulas/validate")
def formula_validate(payload: FormulaPayload, user: dict[str, Any] = Depends(require_roles("admin", "designer"))) -> dict[str, Any]:
    with connection() as conn:
        fields = field_types(conn, payload.table_id)
        if not fields:
            raise HTTPException(404, "数据表不存在或没有字段")
    return validate_formula(payload.expression, fields, payload.display_format, payload.calculation_level)


@app.post("/api/formulas")
def create_formula(payload: FormulaPayload, request: Request, user: dict[str, Any] = Depends(require_roles("admin", "designer"))) -> dict[str, Any]:
    with connection() as conn:
        fields = field_types(conn, payload.table_id)
        validation = validate_formula(payload.expression, fields, payload.display_format, payload.calculation_level)
        if not validation["valid"]:
            raise HTTPException(422, {"message": "公式校验未通过", "validation": validation})
        try:
            cursor = conn.execute("INSERT INTO formulas(name,expression,ast_json,output_type,display_format,calculation_level,table_id,created_by,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)", (payload.name.strip(), payload.expression.strip(), json.dumps(validation["ast"], ensure_ascii=False), validation["result_type"], payload.display_format, payload.calculation_level, payload.table_id, user["id"], now_text(), now_text()))
        except Exception as exc:
            raise HTTPException(409, "指标名称已经存在") from exc
        audit(conn, user=user, action="formula.create", object_type="formula", object_id=cursor.lastrowid, ip_address=client_ip(request), summary=f"创建指标 {payload.name}")
        return {"id": cursor.lastrowid, **validation}


@app.get("/api/relations")
def relations(user: dict[str, Any] = Depends(current_user)) -> list[dict[str, Any]]:
    with connection() as conn:
        rows = conn.execute("""SELECT r.*,mt.name main_table_name,rt.name related_table_name,
          mf.display_name main_field_name,rf.display_name related_field_name
          FROM relations r JOIN data_tables mt ON mt.id=r.main_table_id JOIN data_tables rt ON rt.id=r.related_table_id
          JOIN table_fields mf ON mf.id=r.main_field_id JOIN table_fields rf ON rf.id=r.related_field_id
          WHERE r.deleted_at IS NULL ORDER BY r.updated_at DESC""").fetchall()
        return [dict(row) for row in rows]


def relation_test(conn, payload: RelationPayload) -> dict[str, Any]:
    main_table = conn.execute("SELECT * FROM data_tables WHERE id=?", (payload.main_table_id,)).fetchone()
    related_table = conn.execute("SELECT * FROM data_tables WHERE id=?", (payload.related_table_id,)).fetchone()
    main_field = conn.execute("SELECT * FROM table_fields WHERE id=? AND table_id=?", (payload.main_field_id, payload.main_table_id)).fetchone()
    related_field = conn.execute("SELECT * FROM table_fields WHERE id=? AND table_id=?", (payload.related_field_id, payload.related_table_id)).fetchone()
    if not all((main_table, related_table, main_field, related_field)):
        raise HTTPException(422, "数据表或关联字段不存在")
    if main_field["data_type"] != related_field["data_type"] and {main_field["data_type"], related_field["data_type"]} != {"integer", "number"}:
        raise HTTPException(422, "关联字段类型不兼容，请先修改字段类型")
    main_col = '"' + main_field["internal_name"] + '"'
    related_col = '"' + related_field["internal_name"] + '"'
    main_physical = '"' + main_table["physical_table"] + '"'
    related_physical = '"' + related_table["physical_table"] + '"'
    total = conn.execute(f"SELECT COUNT(*) FROM {main_physical}").fetchone()[0]
    matched = conn.execute(f"SELECT COUNT(*) FROM {main_physical} m WHERE EXISTS(SELECT 1 FROM {related_physical} r WHERE r.{related_col}=m.{main_col})").fetchone()[0]
    duplicates = conn.execute(f"SELECT COUNT(*) FROM (SELECT {related_col} FROM {related_physical} WHERE {related_col} IS NOT NULL GROUP BY {related_col} HAVING COUNT(*)>1)").fetchone()[0]
    return {"match_rate": round(matched / total * 100, 2) if total else 0, "matched_rows": matched, "total_rows": total, "duplicate_keys": duplicates, "risk_level": "warning" if duplicates else "normal", "message": "检测到重复关联键，可能放大数据量" if duplicates else "关联字段匹配正常"}


@app.post("/api/relations/test")
def test_relation(payload: RelationPayload, user: dict[str, Any] = Depends(require_roles("admin", "designer"))) -> dict[str, Any]:
    with connection() as conn:
        return relation_test(conn, payload)


@app.post("/api/relations")
def create_relation(payload: RelationPayload, request: Request, user: dict[str, Any] = Depends(require_roles("admin", "designer"))) -> dict[str, Any]:
    with connection() as conn:
        result = relation_test(conn, payload)
        cursor = conn.execute("INSERT INTO relations(name,main_table_id,related_table_id,main_field_id,related_field_id,relation_type,join_type,match_rate,risk_level,status,created_by,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,'active',?,?,?)", (payload.name, payload.main_table_id, payload.related_table_id, payload.main_field_id, payload.related_field_id, payload.relation_type, payload.join_type, result["match_rate"], result["risk_level"], user["id"], now_text(), now_text()))
        audit(conn, user=user, action="relation.create", object_type="relation", object_id=cursor.lastrowid, ip_address=client_ip(request), summary=f"创建关联 {payload.name}")
        return {"id": cursor.lastrowid, **result}


@app.get("/api/reports")
def reports(status: str | None = None, user: dict[str, Any] = Depends(current_user)) -> list[dict[str, Any]]:
    return list_reports(user, status)


@app.get("/api/reports/{report_id}")
def report_detail(report_id: int, draft: bool = False, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return get_report(report_id, user, draft)


@app.post("/api/reports")
def create_report(payload: ReportPayload, user: dict[str, Any] = Depends(require_roles("admin", "designer"))) -> dict[str, Any]:
    return save_report(payload.model_dump(), user)


@app.put("/api/reports/{report_id}")
def update_report(report_id: int, payload: ReportPayload, user: dict[str, Any] = Depends(require_roles("admin", "designer"))) -> dict[str, Any]:
    return save_report(payload.model_dump(), user, report_id)


@app.post("/api/reports/{report_id}/publish")
def report_publish(report_id: int, user: dict[str, Any] = Depends(require_roles("admin", "designer"))) -> dict[str, Any]:
    return publish_report(report_id, user)


@app.post("/api/reports/{report_id}/query")
def report_query(report_id: int, filters: dict[str, Any] | None = None, draft: bool = False, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return query_report(report_id, user, filters, draft)


@app.get("/api/reports/{report_id}/export")
def report_export(report_id: int, filters: str = "{}", user: dict[str, Any] = Depends(current_user)) -> FileResponse:
    try:
        parsed_filters = json.loads(filters)
    except json.JSONDecodeError as exc:
        raise HTTPException(422, "筛选条件格式错误") from exc
    path = export_report(report_id, user, parsed_filters)
    return FileResponse(path, filename=path.name, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.get("/api/admin/departments")
def departments(user: dict[str, Any] = Depends(require_roles("admin"))) -> list[dict[str, Any]]:
    with connection() as conn:
        rows = conn.execute("SELECT d.*,(SELECT COUNT(*) FROM users u WHERE u.department_id=d.id AND u.status='active') user_count FROM departments d ORDER BY d.id").fetchall()
        return [dict(row) for row in rows]


@app.post("/api/admin/departments")
def create_department(payload: DepartmentPayload, request: Request, user: dict[str, Any] = Depends(require_roles("admin"))) -> dict[str, Any]:
    with connection() as conn:
        try:
            cursor = conn.execute("INSERT INTO departments(name,status,created_at,updated_at) VALUES(?,'active',?,?)", (payload.name.strip(), now_text(), now_text()))
        except Exception as exc:
            raise HTTPException(409, "部门名称已经存在") from exc
        audit(conn, user=user, action="department.create", object_type="department", object_id=cursor.lastrowid, ip_address=client_ip(request), summary=f"创建部门 {payload.name}")
        return {"id": cursor.lastrowid, "name": payload.name, "status": "active"}


@app.get("/api/admin/users")
def users(user: dict[str, Any] = Depends(require_roles("admin"))) -> list[dict[str, Any]]:
    with connection() as conn:
        rows = conn.execute("SELECT u.id,u.username,u.display_name,u.role,u.department_id,u.status,u.must_change_password,u.created_at,d.name department_name FROM users u JOIN departments d ON d.id=u.department_id ORDER BY u.id").fetchall()
        return [dict(row) for row in rows]


@app.post("/api/admin/users")
def create_user(payload: UserPayload, request: Request, user: dict[str, Any] = Depends(require_roles("admin"))) -> dict[str, Any]:
    if payload.role not in {"admin", "designer", "viewer"}:
        raise HTTPException(422, "角色只能是管理员、报表设计者或普通查看者")
    with connection() as conn:
        if not conn.execute("SELECT 1 FROM departments WHERE id=? AND status='active'", (payload.department_id,)).fetchone():
            raise HTTPException(422, "所属部门不存在或已停用")
        try:
            cursor = conn.execute("INSERT INTO users(username,display_name,password_hash,role,department_id,status,must_change_password,created_at,updated_at) VALUES(?,?,?,?,?,'active',1,?,?)", (payload.username.strip(), payload.display_name.strip(), hash_password(payload.password), payload.role, payload.department_id, now_text(), now_text()))
        except Exception as exc:
            raise HTTPException(409, "登录账号已经存在") from exc
        audit(conn, user=user, action="user.create", object_type="user", object_id=cursor.lastrowid, ip_address=client_ip(request), summary=f"创建用户 {payload.username}")
        return {"id": cursor.lastrowid, "username": payload.username, "status": "active"}


@app.patch("/api/admin/users/{user_id}/status")
def user_status(user_id: int, active: bool, request: Request, user: dict[str, Any] = Depends(require_roles("admin"))) -> dict[str, Any]:
    if user_id == user["id"] and not active:
        raise HTTPException(409, "不能停用当前登录账号")
    with connection() as conn:
        conn.execute("UPDATE users SET status=?,updated_at=? WHERE id=?", ("active" if active else "disabled", now_text(), user_id))
        audit(conn, user=user, action="user.status", object_type="user", object_id=user_id, ip_address=client_ip(request), summary="启用账号" if active else "停用账号")
        return {"id": user_id, "status": "active" if active else "disabled"}


@app.put("/api/admin/permissions/table")
def set_table_permission(payload: TablePermissionPayload, request: Request, user: dict[str, Any] = Depends(require_roles("admin"))) -> dict[str, bool]:
    with connection() as conn:
        if payload.enabled:
            conn.execute("INSERT OR IGNORE INTO table_permissions(department_id,table_id) VALUES(?,?)", (payload.department_id, payload.table_id))
            conn.execute("INSERT INTO row_permissions(department_id,table_id,city_field,cities_json,county_field,counties_json) VALUES(?,?,?,?,?,?) ON CONFLICT(department_id,table_id) DO UPDATE SET city_field=excluded.city_field,cities_json=excluded.cities_json,county_field=excluded.county_field,counties_json=excluded.counties_json", (payload.department_id, payload.table_id, payload.city_field, json.dumps(payload.cities, ensure_ascii=False), payload.county_field, json.dumps(payload.counties, ensure_ascii=False)))
        else:
            conn.execute("DELETE FROM table_permissions WHERE department_id=? AND table_id=?", (payload.department_id, payload.table_id))
            conn.execute("DELETE FROM row_permissions WHERE department_id=? AND table_id=?", (payload.department_id, payload.table_id))
        audit(conn, user=user, action="permission.table", object_type="data_table", object_id=payload.table_id, ip_address=client_ip(request), summary=f"部门 {payload.department_id} 数据表权限：{'授权' if payload.enabled else '撤销'}")
        return {"success": True}


@app.put("/api/admin/permissions/report")
def set_report_permission(payload: ReportPermissionPayload, request: Request, user: dict[str, Any] = Depends(require_roles("admin"))) -> dict[str, bool]:
    with connection() as conn:
        if payload.enabled:
            conn.execute("INSERT OR IGNORE INTO report_permissions(department_id,report_id) VALUES(?,?)", (payload.department_id, payload.report_id))
        else:
            conn.execute("DELETE FROM report_permissions WHERE department_id=? AND report_id=?", (payload.department_id, payload.report_id))
        audit(conn, user=user, action="permission.report", object_type="report", object_id=payload.report_id, ip_address=client_ip(request), summary=f"部门 {payload.department_id} 报表权限：{'授权' if payload.enabled else '撤销'}")
        return {"success": True}


@app.get("/api/admin/permissions")
def permissions(user: dict[str, Any] = Depends(require_roles("admin"))) -> dict[str, Any]:
    with connection() as conn:
        table_rows = conn.execute("SELECT p.department_id,p.table_id,d.name department_name,t.name table_name,r.city_field,r.cities_json,r.county_field,r.counties_json FROM table_permissions p JOIN departments d ON d.id=p.department_id JOIN data_tables t ON t.id=p.table_id LEFT JOIN row_permissions r ON r.department_id=p.department_id AND r.table_id=p.table_id ORDER BY d.id,t.id").fetchall()
        report_rows = conn.execute("SELECT p.department_id,p.report_id,d.name department_name,r.name report_name FROM report_permissions p JOIN departments d ON d.id=p.department_id JOIN reports r ON r.id=p.report_id ORDER BY d.id,r.id").fetchall()
        return {"table_permissions": [{**dict(row), "cities": json.loads(row["cities_json"] or "[]"), "counties": json.loads(row["counties_json"] or "[]")} for row in table_rows], "report_permissions": [dict(row) for row in report_rows]}


@app.get("/api/admin/audit-logs")
def audit_logs(page: int = 1, page_size: int = 50, user: dict[str, Any] = Depends(require_roles("admin"))) -> dict[str, Any]:
    with connection() as conn:
        total = conn.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0]
        rows = conn.execute("SELECT a.*,u.display_name,d.name department_name FROM audit_logs a LEFT JOIN users u ON u.id=a.user_id LEFT JOIN departments d ON d.id=a.department_id ORDER BY a.id DESC LIMIT ? OFFSET ?", (min(page_size, 200), (max(page, 1) - 1) * min(page_size, 200))).fetchall()
        return {"rows": [dict(row) for row in rows], "total": total, "page": page}


@app.delete("/api/datasets/{table_id}")
def delete_dataset(table_id: int, request: Request, user: dict[str, Any] = Depends(require_roles("admin"))) -> dict[str, Any]:
    with connection() as conn:
        table = conn.execute("SELECT * FROM data_tables WHERE id=? AND deleted_at IS NULL", (table_id,)).fetchone()
        if not table:
            raise HTTPException(404, "数据表不存在")
        dependencies = [dict(row) for row in conn.execute("SELECT id,name,'relation' type FROM relations WHERE (main_table_id=? OR related_table_id=?) AND deleted_at IS NULL UNION ALL SELECT id,name,'formula' type FROM formulas WHERE table_id=? AND deleted_at IS NULL", (table_id, table_id, table_id))]
        if dependencies:
            raise HTTPException(409, {"message": "数据表仍被关联或指标引用，请先处理依赖", "dependencies": dependencies})
        deleted_at = now_text()
        expires_at = (datetime.fromisoformat(deleted_at) + timedelta(days=30)).isoformat(timespec="seconds")
        conn.execute("UPDATE data_tables SET deleted_at=?,status='deleted' WHERE id=?", (deleted_at, table_id))
        conn.execute("INSERT INTO recycle_bin(object_type,object_id,object_name,deleted_by,deleted_at,expires_at) VALUES('data_table',?,?,?,?,?)", (table_id, table["name"], user["id"], deleted_at, expires_at))
        audit(conn, user=user, action="dataset.delete", object_type="data_table", object_id=table_id, ip_address=client_ip(request), summary=f"移入回收站 {table['name']}")
        return {"id": table_id, "status": "deleted", "recoverable_until": expires_at}


@app.delete("/api/reports/{report_id}")
def delete_report(report_id: int, request: Request, user: dict[str, Any] = Depends(require_roles("admin", "designer"))) -> dict[str, Any]:
    with connection() as conn:
        report = conn.execute("SELECT * FROM reports WHERE id=? AND deleted_at IS NULL", (report_id,)).fetchone()
        if not report:
            raise HTTPException(404, "报表不存在")
        if user["role"] != "admin" and report["created_by"] != user["id"]:
            raise HTTPException(403, "无权删除该报表")
        deleted_at = now_text()
        expires_at = (datetime.fromisoformat(deleted_at) + timedelta(days=30)).isoformat(timespec="seconds")
        conn.execute("UPDATE reports SET deleted_at=?,status='deleted' WHERE id=?", (deleted_at, report_id))
        conn.execute("INSERT INTO recycle_bin(object_type,object_id,object_name,deleted_by,deleted_at,expires_at) VALUES('report',?,?,?,?,?)", (report_id, report["name"], user["id"], deleted_at, expires_at))
        audit(conn, user=user, action="report.delete", object_type="report", object_id=report_id, ip_address=client_ip(request), summary=f"移入回收站 {report['name']}")
        return {"id": report_id, "status": "deleted", "recoverable_until": expires_at}


@app.get("/api/admin/recycle-bin")
def recycle_bin(user: dict[str, Any] = Depends(require_roles("admin"))) -> list[dict[str, Any]]:
    with connection() as conn:
        return [dict(row) for row in conn.execute("SELECT r.*,u.display_name deleted_by_name FROM recycle_bin r LEFT JOIN users u ON u.id=r.deleted_by ORDER BY r.deleted_at DESC")]


@app.post("/api/admin/recycle-bin/{item_id}/restore")
def restore_item(item_id: int, request: Request, user: dict[str, Any] = Depends(require_roles("admin"))) -> dict[str, Any]:
    with connection() as conn:
        item = conn.execute("SELECT * FROM recycle_bin WHERE id=?", (item_id,)).fetchone()
        if not item:
            raise HTTPException(404, "回收站记录不存在")
        table_name = "data_tables" if item["object_type"] == "data_table" else "reports"
        status = "ready" if item["object_type"] == "data_table" else "draft"
        conn.execute(f"UPDATE {table_name} SET deleted_at=NULL,status=?,updated_at=? WHERE id=?", (status, now_text(), item["object_id"]))
        conn.execute("DELETE FROM recycle_bin WHERE id=?", (item_id,))
        audit(conn, user=user, action="recycle.restore", object_type=item["object_type"], object_id=item["object_id"], ip_address=client_ip(request), summary=f"恢复 {item['object_name']}")
        return {"success": True, "object_type": item["object_type"], "object_id": item["object_id"]}


@app.get("/api/ai/config")
def get_ai_config(user: dict[str, Any] = Depends(current_user)) -> dict[str, Any] | None:
    with connection() as conn:
        row = conn.execute("SELECT * FROM ai_configs WHERE user_id=?", (user["id"],)).fetchone()
        if not row:
            return None
        return {"provider": row["provider"], "base_url": row["base_url"], "model": row["model"], "enabled": bool(row["enabled"]), "api_key_masked": "••••••••" + decrypt_secret(row["encrypted_api_key"])[-4:]}


@app.put("/api/ai/config")
def set_ai_config(payload: AIConfigPayload, request: Request, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    if not payload.base_url.startswith(("https://", "http://localhost", "http://127.0.0.1")):
        raise HTTPException(422, "API 地址必须使用 HTTPS；本地地址可以使用 HTTP")
    with connection() as conn:
        existing = conn.execute("SELECT encrypted_api_key FROM ai_configs WHERE user_id=?", (user["id"],)).fetchone()
        if not payload.api_key and not existing:
            raise HTTPException(422, "首次设置时必须填写 API Key")
        encrypted = encrypt_secret(payload.api_key) if payload.api_key else existing["encrypted_api_key"]
        conn.execute("INSERT INTO ai_configs(user_id,provider,base_url,model,encrypted_api_key,enabled,updated_at) VALUES(?,?,?,?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET provider=excluded.provider,base_url=excluded.base_url,model=excluded.model,encrypted_api_key=excluded.encrypted_api_key,enabled=excluded.enabled,updated_at=excluded.updated_at", (user["id"], payload.provider, payload.base_url.rstrip("/"), payload.model, encrypted, int(payload.enabled), now_text()))
        audit(conn, user=user, action="ai.config", object_type="user", object_id=user["id"], ip_address=client_ip(request), summary="更新个人公式助手配置（未记录密钥）")
        return {"success": True}


@app.post("/api/ai/formula-advice")
async def ai_formula_advice(payload: AIAdvicePayload, user: dict[str, Any] = Depends(require_roles("admin", "designer"))) -> dict[str, Any]:
    with connection() as conn:
        config = conn.execute("SELECT * FROM ai_configs WHERE user_id=? AND enabled=1", (user["id"],)).fetchone()
        if not config:
            raise HTTPException(409, "请先配置并启用个人 API")
        fields = [{"name": row["display_name"], "type": row["data_type"]} for row in conn.execute("SELECT display_name,data_type FROM table_fields WHERE table_id=? ORDER BY ordinal", (payload.table_id,))]
        api_key = decrypt_secret(config["encrypted_api_key"])
    system_prompt = "你是企业报表平台的公式设计助手。只能使用给定字段和白名单函数，输出中文说明、推荐公式与注意事项。不要索要或推测原始明细数据。白名单函数：" + ", ".join(FUNCTIONS.keys())
    user_prompt = f"字段结构：{json.dumps(fields, ensure_ascii=False)}\n当前公式：{payload.current_formula}\n用户问题：{payload.question}"
    url = config["base_url"].rstrip("/")
    if not url.endswith("/chat/completions"):
        url += "/chat/completions"
    try:
        async with httpx.AsyncClient(timeout=45) as client:
            response = await client.post(url, headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}, json={"model": config["model"], "messages": [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}], "temperature": 0.2})
            response.raise_for_status()
            data = response.json()
            answer = data["choices"][0]["message"]["content"]
            return {"answer": answer, "shared_data": "仅字段名称、字段类型、当前公式和问题；未发送原始数据"}
    except Exception as exc:
        raise HTTPException(502, f"智能公式助手调用失败：{exc}") from exc
