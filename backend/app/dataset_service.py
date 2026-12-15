from __future__ import annotations

import csv
import io
import json
import re
import sqlite3
import uuid
from dataclasses import asdict
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable, Iterator

import openpyxl
import xlrd
from fastapi import HTTPException, UploadFile
from openpyxl import Workbook

from . import data_access
from .config import MAX_UPLOAD_BYTES, UPLOAD_DIR
from .data_scope import JIANGXI_CITIES, table_scope
from .formula_engine import quote_identifier
from .db import attach_work_order_registry, audit, connection, now_text


ALLOWED_EXTENSIONS = {".xlsx", ".xls", ".csv"}
TYPE_ORDER = ["boolean", "integer", "number", "datetime", "text"]


def serialize_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat(sep=" ") if isinstance(value, datetime) else value.isoformat()
    if isinstance(value, bool):
        return "是" if value else "否"
    return value


def infer_value_type(value: Any) -> str | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, (datetime, date)):
        return "datetime"
    text = str(value).strip()
    if text.lower() in {"true", "false", "是", "否", "yes", "no"}:
        return "boolean"
    if re.fullmatch(r"[-+]?\d+", text):
        return "integer"
    if re.fullmatch(r"[-+]?(?:\d+\.\d*|\d*\.\d+)", text):
        return "number"
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S", "%Y-%m-%d", "%Y/%m/%d"):
        try:
            datetime.strptime(text, fmt)
            return "datetime"
        except ValueError:
            pass
    return "text"


def infer_column(values: list[Any]) -> tuple[str, float]:
    detected = [kind for value in values if (kind := infer_value_type(value))]
    if not detected:
        return "text", 1.0
    counts = {kind: detected.count(kind) for kind in TYPE_ORDER}
    best = max(TYPE_ORDER, key=lambda item: counts[item])
    if best in {"integer", "number"} and counts["integer"] + counts["number"] == len(detected):
        best = "number" if counts["number"] else "integer"
        success = 1.0
    else:
        success = counts[best] / len(detected)
    return (best if success >= 0.8 else "text"), success


def normalize_headers(values: Iterable[Any]) -> tuple[list[str], list[dict[str, Any]]]:
    headers: list[str] = []
    warnings: list[dict[str, Any]] = []
    seen: dict[str, int] = {}
    for index, value in enumerate(values, start=1):
        base = str(value).strip() if value is not None else ""
        if not base:
            base = f"未命名字段{index}"
            warnings.append({"level": "warning", "message": f"第 {index} 列表头为空，已临时命名为“{base}”"})
        count = seen.get(base, 0) + 1
        seen[base] = count
        name = base if count == 1 else f"{base}_{count}"
        if count > 1:
            warnings.append({"level": "warning", "message": f"表头“{base}”重复，已临时命名为“{name}”"})
        headers.append(name)
    return headers, warnings


def read_csv_sample(path: Path, limit: int = 50) -> tuple[list[str], list[list[Any]], int, list[dict[str, Any]]]:
    raw = path.read_bytes()[:131072]
    encoding = "utf-8-sig"
    try:
        raw.decode(encoding)
    except UnicodeDecodeError:
        encoding = "gb18030"
    with path.open("r", encoding=encoding, newline="") as handle:
        reader = csv.reader(handle)
        first = next(reader, None)
        if not first:
            raise HTTPException(422, "CSV 文件为空或没有表头")
        headers, warnings = normalize_headers(first)
        sample = []
        count = 0
        for row in reader:
            count += 1
            if len(sample) < limit:
                sample.append([serialize_value(value) for value in row[: len(headers)]])
        return headers, sample, count, warnings


def read_excel_sheets(path: Path, suffix: str) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    if suffix == ".xlsx":
        try:
            workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
        except Exception as exc:
            raise HTTPException(422, f"Excel 文件无法解析：{exc}") from exc
        for sheet in workbook.worksheets:
            iterator = sheet.iter_rows(values_only=True)
            first = next(iterator, None)
            if not first or not any(value not in (None, "") for value in first):
                result.append({"name": sheet.title, "rows": 0, "columns": 0, "fields": [], "preview": [], "issues": [{"level": "error", "message": "Sheet 为空或未检测到表头"}]})
                continue
            headers, warnings = normalize_headers(first)
            preview = []
            for row in iterator:
                if len(preview) >= 50:
                    break
                preview.append([serialize_value(value) for value in row[: len(headers)]])
            fields = []
            for index, name in enumerate(headers):
                kind, success_rate = infer_column([row[index] if index < len(row) else None for row in preview])
                fields.append({"name": name, "original_name": str(first[index] or ""), "type": kind, "success_rate": round(success_rate * 100, 1), "date_format": "YYYY-MM-DD HH:mm:ss" if kind == "datetime" else None})
            result.append({"name": sheet.title, "rows": max(sheet.max_row - 1, len(preview)), "columns": len(headers), "fields": fields, "preview": [dict(zip(headers, row)) for row in preview], "issues": warnings})
        workbook.close()
        return result
    try:
        workbook = xlrd.open_workbook(path, on_demand=True)
    except Exception as exc:
        raise HTTPException(422, f"XLS 文件无法解析：{exc}") from exc
    for sheet in workbook.sheets():
        if sheet.nrows == 0:
            result.append({"name": sheet.name, "rows": 0, "columns": 0, "fields": [], "preview": [], "issues": [{"level": "error", "message": "Sheet 为空或未检测到表头"}]})
            continue
        headers, warnings = normalize_headers(sheet.row_values(0))
        raw_rows = [sheet.row_values(index) for index in range(1, min(sheet.nrows, 51))]
        fields = []
        for index, name in enumerate(headers):
            kind, success_rate = infer_column([row[index] if index < len(row) else None for row in raw_rows])
            fields.append({"name": name, "original_name": str(sheet.cell_value(0, index) or ""), "type": kind, "success_rate": round(success_rate * 100, 1), "date_format": "YYYY-MM-DD HH:mm:ss" if kind == "datetime" else None})
        result.append({"name": sheet.name, "rows": max(0, sheet.nrows - 1), "columns": len(headers), "fields": fields, "preview": [dict(zip(headers, [serialize_value(value) for value in row])) for row in raw_rows], "issues": warnings})
    workbook.release_resources()
    return result


async def inspect_upload(file: UploadFile, user: dict[str, Any]) -> dict[str, Any]:
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise HTTPException(415, "仅支持 .xlsx、.xls 和 .csv 文件")
    upload_id = uuid.uuid4().hex
    destination = UPLOAD_DIR / f"{upload_id}{suffix}"
    size = 0
    with destination.open("wb") as handle:
        while chunk := await file.read(1024 * 1024):
            size += len(chunk)
            if size > MAX_UPLOAD_BYTES:
                destination.unlink(missing_ok=True)
                raise HTTPException(413, "文件不能超过 200MB")
            handle.write(chunk)
    if not size:
        destination.unlink(missing_ok=True)
        raise HTTPException(422, "文件为空")
    if suffix == ".csv":
        headers, sample, count, warnings = read_csv_sample(destination)
        fields = []
        for index, name in enumerate(headers):
            kind, rate = infer_column([row[index] if index < len(row) else None for row in sample])
            fields.append({"name": name, "original_name": name, "type": kind, "success_rate": round(rate * 100, 1), "date_format": "YYYY-MM-DD HH:mm:ss" if kind == "datetime" else None})
        sheets = [{"name": "CSV数据", "rows": count, "columns": len(headers), "fields": fields, "preview": [dict(zip(headers, row)) for row in sample], "issues": warnings}]
    else:
        sheets = read_excel_sheets(destination, suffix)
    inspection = {"upload_id": upload_id, "filename": file.filename, "size_bytes": size, "sheets": sheets, "blocking_errors": sum(1 for sheet in sheets for issue in sheet["issues"] if issue["level"] == "error"), "warnings": sum(1 for sheet in sheets for issue in sheet["issues"] if issue["level"] == "warning")}
    now = now_text()
    with connection() as conn:
        conn.execute("INSERT INTO imports(id,filename,stored_path,size_bytes,status,progress,inspection_json,created_by,created_at,updated_at) VALUES(?,?,?,?, 'inspected',20,?,?,?,?)", (upload_id, file.filename, str(destination), size, json.dumps(inspection, ensure_ascii=False), user["id"], now, now))
        audit(conn, user=user, action="import.inspect", object_type="import", object_id=upload_id, summary=f"检查文件 {file.filename}")
    return inspection


def iter_sheet_rows(path: Path, sheet_name: str) -> Iterator[list[Any]]:
    suffix = path.suffix.lower()
    if suffix == ".csv":
        raw = path.read_bytes()[:131072]
        encoding = "utf-8-sig"
        try:
            raw.decode(encoding)
        except UnicodeDecodeError:
            encoding = "gb18030"
        with path.open("r", encoding=encoding, newline="") as handle:
            yield from csv.reader(handle)
        return
    if suffix == ".xlsx":
        workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            sheet = workbook[sheet_name]
            for row in sheet.iter_rows(values_only=True):
                yield [serialize_value(value) for value in row]
        finally:
            workbook.close()
        return
    workbook = xlrd.open_workbook(path, on_demand=True)
    try:
        sheet = workbook.sheet_by_name(sheet_name)
        for index in range(sheet.nrows):
            yield [serialize_value(value) for value in sheet.row_values(index)]
    finally:
        workbook.release_resources()


def import_upload(upload_id: str, sheets_config: list[dict[str, Any]], user: dict[str, Any]) -> dict[str, Any]:
    with connection() as conn:
        record = conn.execute("SELECT * FROM imports WHERE id=?", (upload_id,)).fetchone()
        if not record:
            raise HTTPException(404, "上传任务不存在")
        if record["created_by"] != user["id"] and user["role"] != "admin":
            raise HTTPException(403, "无权操作该上传任务")
        inspection = json.loads(record["inspection_json"])
        known_sheets = {sheet["name"]: sheet for sheet in inspection["sheets"]}
        results = []
        conn.execute("UPDATE imports SET status='importing',progress=30,updated_at=? WHERE id=?", (now_text(), upload_id))
        for config in sheets_config:
            sheet_name = config.get("sheet_name")
            table_name = str(config.get("table_name") or sheet_name).strip()
            mode = config.get("mode", "create")
            unique_field = config.get("unique_field")
            if sheet_name not in known_sheets:
                raise HTTPException(422, f"Sheet“{sheet_name}”不存在")
            sheet_info = known_sheets[sheet_name]
            if any(issue["level"] == "error" for issue in sheet_info["issues"]):
                raise HTTPException(422, f"Sheet“{sheet_name}”存在严重错误，不能导入")
            fields_config = config.get("fields") or sheet_info["fields"]
            existing = conn.execute("SELECT * FROM data_tables WHERE name=? AND deleted_at IS NULL", (table_name,)).fetchone()
            if existing and mode == "new":
                table_name = f"{table_name}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
                existing = None
            if existing and existing["physical_table"] == "work_order_audit_registry":
                raise HTTPException(409, "请在工单异常稽核页面导入工单明细")
            if existing and mode == "create":
                raise HTTPException(409, f"数据表“{table_name}”已存在，请选择覆盖、追加或更换名称")
            rows = iter_sheet_rows(Path(record["stored_path"]), sheet_name)
            original_headers = next(rows, None)
            if not original_headers:
                raise HTTPException(422, f"Sheet“{sheet_name}”没有表头")
            headers, _ = normalize_headers(original_headers)
            selected_names = [field["name"] for field in fields_config]
            if selected_names != headers:
                # 字段可改显示类型，但第一期导入仍保持原列顺序和名称，避免错列。
                selected_names = headers
            if existing and mode == "replace":
                dependencies = find_missing_dependencies(conn, existing["id"], set(headers))
                if dependencies:
                    raise HTTPException(409, {"message": "覆盖文件缺少正在使用的字段", "dependencies": dependencies})
                physical = existing["physical_table"]
                conn.execute(f'DROP TABLE IF EXISTS "{physical}"')
                conn.execute("DELETE FROM table_fields WHERE table_id=?", (existing["id"],))
                table_id = existing["id"]
                version = existing["version"] + 1
            elif existing and mode == "append":
                table_id = existing["id"]
                physical = existing["physical_table"]
                current_fields = conn.execute("SELECT * FROM table_fields WHERE table_id=? ORDER BY ordinal", (table_id,)).fetchall()
                if [field["display_name"] for field in current_fields] != headers:
                    raise HTTPException(409, "追加文件的字段名称或顺序与现有数据表不一致")
                inserted, updated = append_rows(conn, physical, rows, current_fields, unique_field)
                conn.execute("UPDATE data_tables SET row_count=(SELECT COUNT(*) FROM \"" + physical + "\"),version=version+1,source_file=?,updated_at=? WHERE id=?", (record["filename"], now_text(), table_id))
                results.append({"table_id": table_id, "table_name": table_name, "inserted": inserted, "updated": updated, "mode": mode})
                continue
            else:
                physical = f"dataset_{uuid.uuid4().hex[:12]}"
                cursor = conn.execute("INSERT INTO data_tables(name,source_file,source_sheet,physical_table,owner_department_id,row_count,column_count,status,created_by,created_at,updated_at) VALUES(?,?,?,?,?,0,?,'importing',?,?,?)", (table_name, record["filename"], sheet_name, physical, user["department_id"], len(headers), user["id"], now_text(), now_text()))
                table_id = cursor.lastrowid
                version = 1
            sql_columns = []
            field_ids: dict[str, int] = {}
            for index, name in enumerate(headers):
                field_config = fields_config[index] if index < len(fields_config) else {"type": "text"}
                kind = field_config.get("type", "text")
                sqlite_type = "REAL" if kind == "number" else "INTEGER" if kind == "integer" else "TEXT"
                internal = f"c_{index + 1}"
                sql_columns.append(f'"{internal}" {sqlite_type}')
                cursor = conn.execute("INSERT INTO table_fields(table_id,display_name,original_name,internal_name,data_type,date_format,ordinal) VALUES(?,?,?,?,?,?,?)", (table_id, name, str(original_headers[index] or ""), internal, kind, field_config.get("date_format"), index))
                field_ids[name] = cursor.lastrowid
            conn.execute(f'CREATE TABLE "{physical}" (_row_id INTEGER PRIMARY KEY AUTOINCREMENT,{",".join(sql_columns)})')
            inserted = insert_rows(conn, physical, rows, len(headers))
            if unique_field and unique_field in field_ids:
                conn.execute("UPDATE data_tables SET unique_field_id=? WHERE id=?", (field_ids[unique_field], table_id))
                internal = f"c_{headers.index(unique_field) + 1}"
                try:
                    conn.execute(f'CREATE UNIQUE INDEX "ux_{physical}_{internal}" ON "{physical}"("{internal}") WHERE "{internal}" IS NOT NULL')
                except sqlite3.IntegrityError:
                    pass
            conn.execute("UPDATE data_tables SET row_count=?,column_count=?,status='ready',version=?,updated_at=? WHERE id=?", (inserted, len(headers), version, now_text(), table_id))
            conn.execute("INSERT OR IGNORE INTO table_permissions(department_id,table_id) VALUES(?,?)", (user["department_id"], table_id))
            results.append({"table_id": table_id, "table_name": table_name, "inserted": inserted, "updated": 0, "mode": mode})
        result = {"tables": results}
        conn.execute("UPDATE imports SET status='completed',progress=100,result_json=?,updated_at=? WHERE id=?", (json.dumps(result, ensure_ascii=False), now_text(), upload_id))
        audit(conn, user=user, action="import.commit", object_type="import", object_id=upload_id, summary=f"导入 {len(results)} 张数据表")
        return result


def insert_rows(conn: sqlite3.Connection, physical: str, rows: Iterator[list[Any]], column_count: int) -> int:
    placeholders = ",".join("?" for _ in range(column_count))
    names = ",".join(f'"c_{index + 1}"' for index in range(column_count))
    sql = f'INSERT INTO "{physical}" ({names}) VALUES({placeholders})'
    batch: list[list[Any]] = []
    count = 0
    for row in rows:
        values = [serialize_value(row[index]) if index < len(row) else None for index in range(column_count)]
        batch.append(values)
        if len(batch) >= 2000:
            conn.executemany(sql, batch)
            count += len(batch)
            batch.clear()
    if batch:
        conn.executemany(sql, batch)
        count += len(batch)
    return count


def append_rows(conn: sqlite3.Connection, physical: str, rows: Iterator[list[Any]], fields: list[sqlite3.Row], unique_field: str | None) -> tuple[int, int]:
    count = len(fields)
    names = [field["internal_name"] for field in fields]
    display_names = [field["display_name"] for field in fields]
    if unique_field and unique_field not in display_names:
        raise HTTPException(422, f"唯一字段“{unique_field}”不存在")
    inserted = 0
    updated = 0
    for row in rows:
        values = [serialize_value(row[index]) if index < len(row) else None for index in range(count)]
        if unique_field:
            key_index = display_names.index(unique_field)
            existing = conn.execute(f'SELECT _row_id FROM "{physical}" WHERE "{names[key_index]}"=?', (values[key_index],)).fetchone()
            if existing:
                assignments = ",".join(f'"{name}"=?' for name in names)
                conn.execute(f'UPDATE "{physical}" SET {assignments} WHERE _row_id=?', values + [existing["_row_id"]])
                updated += 1
                continue
        placeholders = ",".join("?" for _ in names)
        conn.execute(f'INSERT INTO "{physical}" ({",".join(f"\"{name}\"" for name in names)}) VALUES({placeholders})', values)
        inserted += 1
    return inserted, updated


def find_missing_dependencies(conn: sqlite3.Connection, table_id: int, new_fields: set[str]) -> list[dict[str, str]]:
    missing: list[dict[str, str]] = []
    for formula in conn.execute("SELECT id,name,ast_json FROM formulas WHERE table_id=? AND deleted_at IS NULL", (table_id,)):
        ast_text = formula["ast_json"]
        for field in conn.execute("SELECT display_name FROM table_fields WHERE table_id=?", (table_id,)):
            if field["display_name"] not in new_fields and field["display_name"] in ast_text:
                missing.append({"type": "公式", "name": formula["name"], "field": field["display_name"]})
    for relation in conn.execute("SELECT r.name, f.display_name FROM relations r JOIN table_fields f ON f.id IN (r.main_field_id,r.related_field_id) WHERE (r.main_table_id=? OR r.related_table_id=?) AND r.deleted_at IS NULL", (table_id, table_id)):
        if relation["display_name"] not in new_fields:
            missing.append({"type": "表关联", "name": relation["name"], "field": relation["display_name"]})
    return missing


def accessible_table_clause(user: dict[str, Any]) -> tuple[str, list[Any]]:
    if user["role"] == "admin":
        return "1=1", []
    if user["role"] == "city_uploader":
        return """EXISTS(SELECT 1 FROM table_permissions p JOIN row_permissions r
            ON r.table_id=p.table_id AND r.department_id=p.department_id
            WHERE p.table_id=t.id AND p.department_id=? AND r.bound_city=1)""", [user["department_id"]]
    return "EXISTS(SELECT 1 FROM table_permissions p WHERE p.table_id=t.id AND p.department_id=?)", [user["department_id"]]


def has_bound_table_access(conn, user: dict[str, Any]) -> bool:
    if user["role"] != "city_uploader" or user.get("city") not in JIANGXI_CITIES:
        return False
    clause, params = accessible_table_clause(user)
    return conn.execute(f"SELECT 1 FROM data_tables t WHERE t.deleted_at IS NULL AND {clause} LIMIT 1", params).fetchone() is not None


def list_tables(user: dict[str, Any]) -> list[dict[str, Any]]:
    clause, params = accessible_table_clause(user)
    with connection() as conn:
        rows = conn.execute(f"""SELECT t.*,d.name department_name,
            (SELECT display_name FROM table_fields WHERE id=t.unique_field_id) unique_field
            FROM data_tables t LEFT JOIN departments d ON d.id=t.owner_department_id
            WHERE t.deleted_at IS NULL AND {clause} ORDER BY t.updated_at DESC""", params).fetchall()
        visible = []
        for table in rows:
            fields = {row[0]: row[1] for row in conn.execute(
                "SELECT display_name,internal_name FROM table_fields WHERE table_id=?", (table["id"],)
            )}
            try:
                scope = table_scope(conn, table, user, fields)
            except HTTPException as exc:
                if exc.status_code != 403:
                    raise
                continue
            visible.append({**dict(table), "row_count": None if scope.city_field else table["row_count"]})
        return visible


def table_data(conn, table_id, user, *, signature=None):
    table = conn.execute("SELECT * FROM data_tables WHERE id=? AND deleted_at IS NULL", (table_id,)).fetchone()
    if not table:
        raise HTTPException(404, "数据表不存在")
    fields = conn.execute("SELECT * FROM table_fields WHERE table_id=? ORDER BY ordinal", (table_id,)).fetchall()
    field_map = {field["display_name"]: field["internal_name"] for field in fields}
    scope = table_scope(conn, table, user, field_map)
    audit_scope = {"table_id": table_id, "mode": scope.mode}
    if scope.mode == "bound_city":
        audit_scope["city"] = user["city"]
    data_access.set_scope([table_id, table["physical_table"], asdict(scope), signature], audit_scope)
    return table, fields, field_map, scope


def get_table_detail(table_id: int, user: dict[str, Any]) -> dict[str, Any]:
    with connection() as conn:
        conn.execute("BEGIN")
        table, fields, _, scope = table_data(conn, table_id, user)
        data_access.returned(1)
        return {**dict(table), "row_count": None if scope.city_field else table["row_count"],
                "fields": [dict(row) for row in fields]}


def ensure_table_access(conn: sqlite3.Connection, table_id: int, user: dict[str, Any]) -> None:
    table_data(conn, table_id, user)


def table_filters(scope, field_map, search, filters):
    clauses, params = scope.conditions(field_map)
    if search and field_map:
        clauses.append("(" + " OR ".join(f"CAST({quote_identifier(field)} AS TEXT) LIKE ?"
                                         for field in field_map.values()) + ")")
        params.extend([f"%{search}%"] * len(field_map))
    for name, value in (filters or {}).items():
        if name not in field_map or value in (None, "", []):
            continue
        column = quote_identifier(field_map[name])
        if isinstance(value, list):
            placeholders = ",".join("?" for _ in value)
            clauses.append(f"{column} IN ({placeholders})")
            params.extend(value)
        else:
            clauses.append(f"CAST({column} AS TEXT) LIKE ?")
            params.append(f"%{value}%")
    return (" WHERE " + " AND ".join(clauses) if clauses else ""), params


def audit_table_rows(table, rows, *, category="main"):
    regions = []
    objects = []
    for row in rows:
        month = str(row.get("归档月份") or row.get("归档时间") or "")[:7]
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}", month):
            month = ""
        city, county = (str(row.get(name) or "") for name in ("地市", "区县"))
        if not re.fullmatch(r"[\u4e00-\u9fff]{1,15}(市|县|区|旗)", city):
            city = ""
        if not re.fullmatch(r"[\u4e00-\u9fff]{1,15}(市|县|区|旗)", county):
            county = ""
        if month or city or county:
            regions.append((month, city, county))
        if table["physical_table"] == "work_order_audit_registry":
            if row.get("工单流水号"):
                objects.append((category, "work_order", row["工单流水号"]))
        elif row.get("_row_id") is not None:
            objects.append((category, f"dataset:{table['id']}", row["_row_id"]))
    data_access.returned(len(rows), regions, objects)


def query_rows(table_id: int, user: dict[str, Any], *, page: int = 1, page_size: int = 20,
               search: str = "", sort_by: str | None = None, sort_dir: str = "asc",
               filters: dict[str, Any] | None = None) -> dict[str, Any]:
    page = max(page, 1)
    page_size = min(max(page_size, 1), 100)
    with connection() as conn:
        conn.execute("BEGIN")
        table, fields, field_map, scope = table_data(conn, table_id, user)
        where, params = table_filters(scope, field_map, search, filters)
        order = "_row_id"
        if sort_by and sort_by in field_map:
            direction = "DESC" if sort_dir.lower() == "desc" else "ASC"
            order = f"{quote_identifier(field_map[sort_by])} {direction}, _row_id"
        attach_work_order_registry(conn, table["physical_table"])
        physical = quote_identifier(table["physical_table"])
        total = conn.execute(f"SELECT COUNT(*) FROM {physical}{where}", params).fetchone()[0]
        selected = "".join(f",{quote_identifier(internal)} AS {quote_identifier(name)}"
                           for name, internal in field_map.items())
        offset = min((page - 1) * page_size, total)
        rows = [dict(row) for row in conn.execute(
            f"SELECT _row_id{selected} FROM {physical}{where} ORDER BY {order} LIMIT ? OFFSET ?",
            [*params, page_size, offset],
        )]
        audit_table_rows(table, rows)
        visible_table = {**dict(table), "row_count": total if scope.city_field else table["row_count"]}
        return {"table": visible_table, "fields": [dict(field) for field in fields], "rows": rows,
                "page": page, "page_size": page_size, "total": total, "total_pages": max(1, (total + page_size - 1) // page_size)}


def safe_excel_value(value: Any) -> Any:
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def verify_table_scope(table_id: int, user: dict[str, Any]) -> None:
    with connection() as conn:
        conn.execute("BEGIN")
        table_data(conn, table_id, user)


def export_table(table_id: int, user: dict[str, Any], search: str = "",
                 filters: dict[str, Any] | None = None) -> tuple[Path, str]:
    if user["role"] == "city_uploader":
        raise HTTPException(403, "地市填报员可查看授权数据表")
    with connection() as conn:
        conn.execute("BEGIN")
        table, _, field_map, scope = table_data(conn, table_id, user)
        where, params = table_filters(scope, field_map, search, filters)
        attach_work_order_registry(conn, table["physical_table"])
        physical = quote_identifier(table["physical_table"])
        cap = data_access.export_limit(user)
        if cap is not None:
            count = conn.execute(f"SELECT COUNT(*) FROM (SELECT 1 FROM {physical}{where} LIMIT ?)",
                                 [*params, cap + 1]).fetchone()[0]
            data_access.check_export_rows(count, cap)
        selected = "".join(f",{quote_identifier(internal)} AS {quote_identifier(name)}"
                           for name, internal in field_map.items())
        records = conn.execute(f"SELECT _row_id{selected} FROM {physical}{where} ORDER BY _row_id", params)
        workbook = Workbook(write_only=True)
        sheet = workbook.create_sheet(title=re.sub(r"[\\*?:/\[\]]", "_", table["name"])[:31])
        sheet.append(list(field_map))
        count = 0
        while batch := records.fetchmany(400):
            audit_table_rows(table, [dict(row) for row in batch])
            for row in batch:
                sheet.append([safe_excel_value(row[name]) for name in field_map])
            count += len(batch)
        data_access.returned(count)
        if event := data_access.state.get():
            event.sheets[sheet.title] = count
        return data_access.save_workbook(workbook), f"{table['name']}-{uuid.uuid4().hex[:8]}.xlsx"


def distinct_values(
    table_id: int,
    field_name: str,
    user: dict[str, Any],
    parent_field: str | None = None,
    parent_value: str | None = None,
) -> list[Any]:
    with connection() as conn:
        conn.execute("BEGIN")
        table, _, field_map, scope = table_data(conn, table_id, user)
        if field_name not in field_map:
            raise HTTPException(422, f"字段“{field_name}”不存在")
        clauses, params = scope.conditions(field_map)
        if parent_field and parent_value:
            if parent_field not in field_map:
                raise HTTPException(422, f"父级字段“{parent_field}”不存在")
            clauses.append(f"{quote_identifier(field_map[parent_field])}=?")
            params.append(parent_value)
        column = quote_identifier(field_map[field_name])
        clauses.extend([f"{column} IS NOT NULL", f"TRIM(CAST({column} AS TEXT)) != ''"])
        where = " WHERE " + " AND ".join(clauses)
        attach_work_order_registry(conn,table["physical_table"])
        rows = conn.execute(
            f"SELECT DISTINCT {column} value FROM {quote_identifier(table['physical_table'])}{where} ORDER BY value LIMIT 500",
            params,
        ).fetchall()
        data_access.returned(len(rows), objects=(
            ("candidate", f"dataset:{table_id}:{field_name}", row["value"]) for row in rows
        ))
        return [row["value"] for row in rows]
