from __future__ import annotations

import json
import re
import uuid
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from openpyxl import Workbook

from . import data_access
from .dataset_service import audit_table_rows, ensure_table_access, list_tables, safe_excel_value, table_data
from .db import attach_work_order_registry, audit, connection, now_text
from .formula_engine import FormulaError, compile_sql, quote_identifier


def ensure_report_access(conn, report: Any, user: dict[str, Any], require_design: bool = False) -> None:
    if user["role"] == "admin":
        return
    if user["role"] == "city_uploader":
        raise HTTPException(403, "地市填报员不能访问通用统计报表")
    if require_design:
        if user["role"] != "designer" or report["created_by"] != user["id"]:
            raise HTTPException(403, "无权编辑该报表")
        return
    allowed = conn.execute("SELECT 1 FROM report_permissions WHERE report_id=? AND department_id=?", (report["id"], user["department_id"])).fetchone()
    if not allowed:
        raise HTTPException(403, "无权查看该报表")


def list_reports(user: dict[str, Any], status: str | None = None) -> list[dict[str, Any]]:
    if user["role"] == "city_uploader":
        return []
    with connection() as conn:
        clauses = ["r.deleted_at IS NULL"]
        params: list[Any] = []
        if status:
            clauses.append("r.status=?")
            params.append(status)
        if user["role"] != "admin":
            clauses.append("(r.created_by=? OR EXISTS(SELECT 1 FROM report_permissions rp WHERE rp.report_id=r.id AND rp.department_id=?))")
            params.extend([user["id"], user["department_id"]])
        rows = conn.execute(f"SELECT r.*,u.display_name creator_name,d.name department_name FROM reports r LEFT JOIN users u ON u.id=r.created_by LEFT JOIN departments d ON d.id=r.owner_department_id WHERE {' AND '.join(clauses)} ORDER BY r.updated_at DESC", params).fetchall()
        return [dict(row) for row in rows]


def get_report(report_id: int, user: dict[str, Any], draft: bool = False) -> dict[str, Any]:
    with connection() as conn:
        report = conn.execute("SELECT * FROM reports WHERE id=? AND deleted_at IS NULL", (report_id,)).fetchone()
        if not report:
            raise HTTPException(404, "报表不存在")
        ensure_report_access(conn, report, user, require_design=draft)
        version_id = report["current_draft_version"] if draft else report["current_published_version"]
        if not version_id and report["current_draft_version"]:
            version_id = report["current_draft_version"]
        if not version_id:
            raise HTTPException(404, "报表还没有可用版本")
        version = conn.execute("SELECT * FROM report_versions WHERE id=?", (version_id,)).fetchone()
        config = json.loads(version["config_json"])
        table_data(conn, int(config["data_table_id"]), user, signature=[report_id, version_id])
        data_access.returned(1)
        return {**dict(report), "version": {**dict(version), "config": config}}


def save_report(payload: dict[str, Any], user: dict[str, Any], report_id: int | None = None) -> dict[str, Any]:
    if user["role"] not in {"admin", "designer"}:
        raise HTTPException(403, "只有管理员和报表设计者可以保存报表")
    name = str(payload.get("name") or "").strip()
    config = payload.get("config") or {}
    table_id = config.get("data_table_id")
    if not name or not table_id:
        raise HTTPException(422, "报表名称和主数据表不能为空")
    with connection() as conn:
        ensure_table_access(conn, int(table_id), user)
        now = now_text()
        if report_id:
            report = conn.execute("SELECT * FROM reports WHERE id=? AND deleted_at IS NULL", (report_id,)).fetchone()
            if not report:
                raise HTTPException(404, "报表不存在")
            ensure_report_access(conn, report, user, require_design=True)
            version_number = conn.execute("SELECT COALESCE(MAX(version_number),0)+1 FROM report_versions WHERE report_id=?", (report_id,)).fetchone()[0]
            conn.execute("UPDATE reports SET name=?,description=?,status='draft',updated_at=? WHERE id=?", (name, payload.get("description", ""), now, report_id))
        else:
            cursor = conn.execute("INSERT INTO reports(name,description,owner_department_id,created_by,status,created_at,updated_at) VALUES(?,?,?,?, 'draft',?,?)", (name, payload.get("description", ""), user["department_id"], user["id"], now, now))
            report_id = cursor.lastrowid
            version_number = 1
        version_cursor = conn.execute("INSERT INTO report_versions(report_id,version_number,status,config_json,created_by,created_at) VALUES(?,?,'draft',?,?,?)", (report_id, version_number, json.dumps(config, ensure_ascii=False), user["id"], now))
        conn.execute("UPDATE reports SET current_draft_version=? WHERE id=?", (version_cursor.lastrowid, report_id))
        audit(conn, user=user, action="report.save_draft", object_type="report", object_id=report_id, summary=f"保存报表草稿 {name}")
        return {"id": report_id, "version_id": version_cursor.lastrowid, "version_number": version_number, "status": "draft"}


def publish_report(report_id: int, user: dict[str, Any]) -> dict[str, Any]:
    if user["role"] not in {"admin", "designer"}:
        raise HTTPException(403, "无权发布报表")
    with connection() as conn:
        report = conn.execute("SELECT * FROM reports WHERE id=? AND deleted_at IS NULL", (report_id,)).fetchone()
        if not report:
            raise HTTPException(404, "报表不存在")
        ensure_report_access(conn, report, user, require_design=True)
        version_id = report["current_draft_version"]
        if not version_id:
            raise HTTPException(409, "没有待发布的草稿版本")
        config = json.loads(conn.execute("SELECT config_json FROM report_versions WHERE id=?", (version_id,)).fetchone()[0])
        validate_report_dependencies(conn, config, user)
        now = now_text()
        conn.execute("UPDATE report_versions SET status='published',published_at=? WHERE id=?", (now, version_id))
        if report["current_published_version"]:
            conn.execute("UPDATE report_versions SET status='superseded' WHERE id=?", (report["current_published_version"],))
        conn.execute("UPDATE reports SET status='published',current_published_version=?,current_draft_version=NULL,updated_at=? WHERE id=?", (version_id, now, report_id))
        audit(conn, user=user, action="report.publish", object_type="report", object_id=report_id, summary=f"发布报表 {report['name']}")
        return {"id": report_id, "status": "published", "published_at": now}


def validate_report_dependencies(conn, config: dict[str, Any], user: dict[str, Any]) -> None:
    table_id = config.get("data_table_id")
    ensure_table_access(conn, int(table_id), user)
    valid_formula_ids = {row[0] for row in conn.execute("SELECT id FROM formulas WHERE table_id=? AND deleted_at IS NULL", (table_id,))}
    fields = {row[0] for row in conn.execute("SELECT display_name FROM table_fields WHERE table_id=?", (table_id,))}
    for component in config.get("components", []):
        formula_ids = component.get("formula_ids", []) + ([component["formula_id"]] if component.get("formula_id") else [])
        if any(int(formula_id) not in valid_formula_ids for formula_id in formula_ids):
            raise HTTPException(422, f"组件“{component.get('title', '未命名')}”引用了不存在的指标")
        dimensions = component.get("dimensions", [])
        for dimension in dimensions:
            name = dimension.get("field") if isinstance(dimension, dict) else dimension
            if name not in fields:
                raise HTTPException(422, f"组件引用了不存在的维度“{name}”")


def _dimension_sql(dimension: str | dict[str, Any], field_map: dict[str, str]) -> tuple[str, str]:
    if isinstance(dimension, dict):
        name = dimension.get("field")
        granularity = dimension.get("granularity")
    else:
        name = dimension
        granularity = None
    if name not in field_map:
        raise FormulaError(f"维度字段“{name}”不存在")
    column = quote_identifier(field_map[name])
    alias = name
    if granularity == "year":
        return f"strftime('%Y', {column})", f"{name}（年）"
    if granularity == "quarter":
        return f"strftime('%Y', {column}) || '-Q' || ((CAST(strftime('%m', {column}) AS INTEGER)-1)/3+1)", f"{name}（季度）"
    if granularity == "month":
        return f"strftime('%Y-%m', {column})", f"{name}（月）"
    if granularity == "day":
        return f"date({column})", f"{name}（日）"
    return column, alias


def report_source(conn, report_id, user, draft=False):
    report = conn.execute("SELECT * FROM reports WHERE id=? AND deleted_at IS NULL", (report_id,)).fetchone()
    if not report:
        raise HTTPException(404, "报表不存在")
    ensure_report_access(conn, report, user, require_design=draft)
    version_id = report["current_draft_version"] if draft else report["current_published_version"]
    if not version_id:
        raise HTTPException(404, "报表没有可查询的版本")
    version = conn.execute("SELECT * FROM report_versions WHERE id=?", (version_id,)).fetchone()
    config = json.loads(version["config_json"])
    table, _, fields, scope = table_data(conn, int(config["data_table_id"]), user,
                                         signature=[report_id, version_id])
    return report, version, config, table, fields, scope


def verify_report_scope(report_id, user):
    with connection() as conn:
        conn.execute("BEGIN")
        report_source(conn, report_id, user)


def query_report(report_id: int, user: dict[str, Any], filters: dict[str, Any] | None = None, draft: bool = False) -> dict[str, Any]:
    filters = filters or {}
    with connection() as conn:
        conn.execute("BEGIN")
        report, version, config, table, field_map, scope = report_source(conn, report_id, user, draft)
        table_id = table["id"]
        clauses, base_params = scope.conditions(field_map)
        for name, value in filters.items():
            if name not in field_map or value in (None, "", []):
                continue
            column = quote_identifier(field_map[name])
            if isinstance(value, dict) and (value.get("start") or value.get("end")):
                if value.get("start"):
                    clauses.append(f"{column} >= ?")
                    base_params.append(value["start"])
                if value.get("end"):
                    clauses.append(f"{column} <= ?")
                    base_params.append(value["end"])
            elif isinstance(value, list):
                placeholders = ",".join("?" for _ in value)
                clauses.append(f"{column} IN ({placeholders})")
                base_params.extend(value)
            else:
                clauses.append(f"{column}=?")
                base_params.append(value)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        formula_rows = {row["id"]: row for row in conn.execute("SELECT * FROM formulas WHERE table_id=? AND deleted_at IS NULL", (table_id,))}
        components = []
        for component in config.get("components", []):
            dimensions = component.get("dimensions", [])
            dimension_parts = [_dimension_sql(dimension, field_map) for dimension in dimensions]
            formula_ids = component.get("formula_ids", []) + ([component["formula_id"]] if component.get("formula_id") else [])
            metric_parts: list[tuple[str, str, list[Any], str]] = []
            for formula_id in formula_ids:
                formula = formula_rows.get(int(formula_id))
                if not formula:
                    continue
                sql, formula_params = compile_sql(json.loads(formula["ast_json"]), field_map)
                metric_parts.append((sql, formula["name"], formula_params, formula["display_format"]))
            select_parts = [f'{sql} AS {quote_identifier(alias)}' for sql, alias in dimension_parts]
            select_parts += [f'{sql} AS {quote_identifier(name)}' for sql, name, _, _ in metric_parts]
            if not select_parts:
                components.append({**component, "data": [], "error": "组件没有配置维度或指标"})
                continue
            query_params = [value for _, _, params, _ in metric_parts for value in params]
            query_params.extend(base_params)
            group = " GROUP BY " + ",".join(str(index + 1) for index in range(len(dimension_parts))) if dimension_parts else ""
            order = " ORDER BY 1" if dimension_parts else ""
            attach_work_order_registry(conn,table["physical_table"])
            sql = f'SELECT {",".join(select_parts)} FROM {quote_identifier(table["physical_table"])}{where}{group}{order} LIMIT 500'
            try:
                rows = [dict(row) for row in conn.execute(sql, query_params).fetchall()]
                formatted = []
                formats = {name: display_format for _, name, _, display_format in metric_parts}
                for row in rows:
                    formatted.append({key: value for key, value in row.items()})
                components.append({**component, "data": formatted, "formats": formats, "error": None})
            except Exception as exc:
                components.append({**component, "data": [], "error": f"组件计算失败：{exc}"})
        audit_table_rows(table, [row for component in components for row in component["data"]])
        return {"id": report_id, "name": report["name"], "description": report["description"], "status": report["status"], "version_number": version["version_number"], "updated_at": report["updated_at"], "filters": config.get("global_filters", []), "components": components}


def dashboard_summary(user: dict[str, Any]) -> dict[str, Any]:
    with connection() as conn:
        if user["role"] == "city_uploader":
            current_count = conn.execute(
                "SELECT COUNT(*) FROM payroll_submissions WHERE city=? AND is_current=1",
                (user.get("city"),),
            ).fetchone()[0]
            return {
                "table_count": current_count,
                "report_count": 0,
                "row_count": conn.execute(
                    "SELECT COUNT(*) FROM payroll_records WHERE city=?",
                    (user.get("city"),),
                ).fetchone()[0],
                "imports": [],
                "recent_reports": [],
            }
        visible = list_tables(user)
        if user["role"] == "admin":
            imports = [dict(row) for row in conn.execute(
                "SELECT id,filename,status,progress,created_at FROM imports ORDER BY created_at DESC LIMIT 5")]
        else:
            imports = []
        reports = list_reports(user, "published")
        row_count = 0
        for visible_table in visible:
            if visible_table["row_count"] is not None:
                row_count += visible_table["row_count"]
                continue
            try:
                table, _, fields, scope = table_data(conn, visible_table["id"], user)
            except HTTPException as exc:
                if exc.status_code not in {403, 404}:
                    raise
                continue
            clauses, params = scope.conditions(fields)
            where = " WHERE " + " AND ".join(clauses) if clauses else ""
            attach_work_order_registry(conn, table["physical_table"])
            row_count += conn.execute(f'SELECT COUNT(*) FROM {quote_identifier(table["physical_table"])}{where}', params).fetchone()[0]
        return {"table_count": len(visible), "report_count": len(reports), "row_count": row_count,
                "imports": imports, "recent_reports": reports[:5]}


def export_report(report_id: int, user: dict[str, Any], filters: dict[str, Any] | None = None) -> tuple[Path, str]:
    data = query_report(report_id, user, filters)
    data_access.check_export_rows(
        sum(len(component.get("data", [])) for component in data["components"]), data_access.export_limit(user),
    )
    workbook = Workbook(write_only=True)
    used_names: set[str] = set()
    if not data["components"]:
        workbook.create_sheet(title="报表").append(["当前报表没有组件"])
    for index, component in enumerate(data["components"], start=1):
        base_name = re.sub(r"[\\*?:/\[\]]", "_", str(component.get("title") or f"组件{index}"))[:31]
        sheet_name = base_name
        suffix = 2
        while sheet_name in used_names:
            suffix_text = f"-{suffix}"
            sheet_name = base_name[: 31 - len(suffix_text)] + suffix_text
            suffix += 1
        used_names.add(sheet_name)
        sheet = workbook.create_sheet(title=sheet_name)
        rows = component.get("data", [])
        if event := data_access.state.get():
            event.sheets[sheet.title] = len(rows)
        if component.get("error"):
            sheet.append(["错误", component["error"]])
        elif not rows:
            sheet.append(["当前筛选范围没有数据"])
        else:
            headers = list(rows[0].keys())
            sheet.append(headers)
            for row in rows:
                sheet.append([safe_excel_value(row.get(header)) for header in headers])
    return data_access.save_workbook(workbook), f"{data['name']}-{uuid.uuid4().hex[:8]}.xlsx"
