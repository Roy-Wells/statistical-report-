from __future__ import annotations

import hashlib
import json
import re
import secrets
from contextlib import nullcontext
from io import BytesIO
from collections import Counter
from pathlib import Path
from typing import Any

from fastapi import HTTPException, UploadFile
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from .config import EXPORT_DIR, FEEDBACK_DIR
from .db import connection, now_text, rows_to_dicts
from .payroll_service import JIANGXI_CITIES


ALLOWED_EXTENSIONS = {"jpg", "jpeg", "png", "pdf", "doc", "docx", "xls", "xlsx"}
MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_FILES = 5
STATUS_LABELS = {
    "pending_triage": "待研判",
    "processing": "处理中",
    "pending_validation": "待验证",
    "closed": "已闭环",
    "deferred": "暂缓处理",
    "not_adopted": "暂不采纳",
    "duplicate_linked": "重复关联",
}


def _permission(conn: Any, user: dict[str, Any]) -> dict[str, Any]:
    if user.get("_mini_feedback"):
        # This marker is only set by the server's scoped mini-program session dependency.
        row = conn.execute("SELECT city,can_submit FROM feedback_permissions WHERE user_id=?", (user["id"],)).fetchone()
        city = user.get("city") if user["role"] == "city_uploader" else (row["city"] if row and row["can_submit"] else None)
        allowed = city in JIANGXI_CITIES and user["role"] in {"admin", "designer", "viewer", "city_uploader"}
        return {"can_submit": allowed, "can_view": allowed, "can_validate": allowed,
                "can_export": False, "can_manage": False, "can_delete": False, "can_config": False,
                "view_all": False, "can_select_city": False, "city": city, "owner_id": user["id"]}
    if user["role"] == "admin":
        return {
            "can_submit": True,
            "can_view": True,
            "can_validate": True,
            "can_export": True,
            "can_manage": True,
            "can_delete": True,
            "can_config": True,
            "view_all": True,
            "can_select_city": True,
            "city": None,
        }
    if user["role"] == "designer":
        return {
            "can_submit": True,
            "can_view": True,
            "can_validate": True,
            "can_export": True,
            "can_manage": True,
            "can_delete": True,
            "can_config": False,
            "view_all": True,
            "can_select_city": True,
            "city": None,
        }
    if user["role"] == "city_uploader" and user.get("city"):
        return {
            "can_submit": True,
            "can_view": True,
            "can_validate": True,
            "can_export": False,
            "can_manage": False,
            "can_delete": False,
            "can_config": False,
            "view_all": True,
            "can_select_city": False,
            "city": user["city"],
        }
    if user["role"] == "viewer":
        row = conn.execute(
            "SELECT * FROM feedback_permissions WHERE user_id=?", (user["id"],)
        ).fetchone()
        bound_city = row["city"] if row else None
        return {
            "can_submit": True,
            "can_view": True,
            "can_validate": bool(row["can_validate"]) if row else False,
            "can_export": bool(row["can_export"]) if row else False,
            "can_manage": False,
            "can_delete": False,
            "can_config": False,
            "view_all": True,
            "can_select_city": not bool(bound_city),
            "city": bound_city,
        }
    row = conn.execute(
        "SELECT * FROM feedback_permissions WHERE user_id=?", (user["id"],)
    ).fetchone()
    if not row:
        return {
            "can_submit": False,
            "can_view": user["role"] == "viewer",
            "can_validate": False,
            "can_export": False,
            "can_manage": False,
            "can_delete": False,
            "can_config": False,
            "view_all": user["role"] == "viewer",
            "can_select_city": False,
            "city": None,
        }
    return {
        "can_submit": bool(row["can_submit"]),
        "can_view": bool(row["can_view"]) or user["role"] == "viewer",
        "can_validate": bool(row["can_validate"]),
        "can_export": bool(row["can_export"]),
        "can_manage": False,
        "can_delete": False,
        "can_config": False,
        "view_all": True,
        "can_select_city": False,
        "city": row["city"],
    }


def require_feedback_access(user: dict[str, Any], capability: str = "can_view") -> dict[str, Any]:
    with connection() as conn:
        permission = _permission(conn, user)
    if not permission.get(capability):
        raise HTTPException(403, "当前账号没有一线流程意见反馈的相应权限")
    return permission


def _option_map(conn: Any) -> dict[str, list[str]]:
    rows = conn.execute(
        "SELECT option_type,value FROM feedback_options WHERE enabled=1 ORDER BY option_type,ordinal,id"
    ).fetchall()
    result: dict[str, list[str]] = {}
    for row in rows:
        result.setdefault(row["option_type"], []).append(row["value"])
    return result


def context(user: dict[str, Any]) -> dict[str, Any]:
    with connection() as conn:
        permission = _permission(conn, user)
        if not permission["can_view"] and not permission["can_submit"]:
            raise HTTPException(403, "当前账号未开通一线流程意见反馈")
        handlers = []
        if permission["can_manage"]:
            handlers = rows_to_dicts(
                conn.execute(
                    """SELECT u.id,u.display_name,u.username,d.name department_name
                       FROM users u JOIN departments d ON d.id=u.department_id
                       WHERE u.role='admin' AND u.status='active' ORDER BY u.display_name"""
                ).fetchall()
            )
        settings = {
            row["key"]: json.loads(row["value_json"])
            for row in conn.execute("SELECT key,value_json FROM feedback_settings")
        }
        return {
            "permissions": permission,
            "options": _option_map(conn),
            "cities": JIANGXI_CITIES,
            "handlers": handlers,
            "settings": settings,
            "status_labels": STATUS_LABELS,
        }


def _scope_sql(permission: dict[str, Any], alias: str = "f") -> tuple[str, list[Any]]:
    if permission.get("owner_id") is not None:
        return f"{alias}.created_by=?", [permission["owner_id"]]
    if permission["view_all"]:
        return "1=1", []
    if not permission.get("city"):
        return "1=0", []
    return f"{alias}.city=?", [permission["city"]]


def _validate_option(conn: Any, option_type: str, value: str, required: bool = True) -> str:
    value = (value or "").strip()
    if not value and not required:
        return ""
    row = conn.execute(
        "SELECT 1 FROM feedback_options WHERE option_type=? AND value=? AND enabled=1",
        (option_type, value),
    ).fetchone()
    if not row:
        raise HTTPException(422, f"{value or '空值'}不是有效的{option_type}选项")
    return value


def _new_code(conn: Any) -> str:
    date = now_text()[:10].replace("-", "")
    prefix = f"FK-{date}-"
    row = conn.execute(
        "SELECT code FROM feedback_items WHERE code LIKE ? ORDER BY CAST(substr(code,13) AS INTEGER) DESC LIMIT 1",
        (prefix + "%",),
    ).fetchone()
    sequence = int(row["code"].rsplit("-", 1)[-1]) + 1 if row else 1
    return f"{prefix}{sequence:04d}"


async def _save_files(
    conn: Any,
    feedback_id: int,
    event_id: int | None,
    files: list[UploadFile],
    user_id: int,
    written_paths: list[Path] | None = None,
) -> list[dict[str, Any]]:
    if len(files) > MAX_FILES:
        raise HTTPException(422, f"每次最多上传{MAX_FILES}个附件")
    directory = FEEDBACK_DIR / str(feedback_id)
    directory.mkdir(parents=True, exist_ok=True)
    saved: list[dict[str, Any]] = []
    for upload in files:
        if not upload.filename:
            continue
        extension = Path(upload.filename).suffix.lower().lstrip(".")
        if extension not in ALLOWED_EXTENSIONS:
            raise HTTPException(422, f"附件 {upload.filename} 的文件类型不支持")
        content = await upload.read(MAX_FILE_BYTES + 1)
        if len(content) > MAX_FILE_BYTES:
            raise HTTPException(422, f"附件 {upload.filename} 超过10MB")
        digest = hashlib.sha256(content).hexdigest()
        stored = directory / f"{secrets.token_hex(16)}.{extension}"
        stored.write_bytes(content)
        if written_paths is not None:
            written_paths.append(stored)
        cursor = conn.execute(
            """INSERT INTO feedback_attachments(
               feedback_id,event_id,original_filename,stored_path,content_type,size_bytes,
               sha256,uploaded_by,created_at) VALUES(?,?,?,?,?,?,?,?,?)""",
            (
                feedback_id,
                event_id,
                Path(upload.filename).name,
                str(stored),
                upload.content_type,
                len(content),
                digest,
                user_id,
                now_text(),
            ),
        )
        saved.append({"id": cursor.lastrowid, "filename": Path(upload.filename).name})
    return saved


async def _buffer_files(files: list[UploadFile]) -> list[UploadFile]:
    """Read request files before taking a SQLite write lock."""
    if len(files) > MAX_FILES:
        raise HTTPException(422, f"每次最多上传{MAX_FILES}个附件")
    prepared = []
    for upload in files:
        if not upload.filename:
            continue
        data = await upload.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            raise HTTPException(422, f"附件 {upload.filename} 超过10MB")
        stream = BytesIO(data)
        stream._rolled = False
        prepared.append(UploadFile(stream, filename=upload.filename, headers=upload.headers))
    return prepared


def _notify(conn: Any, user_id: int | None, title: str, body: str, feedback_id: int) -> None:
    if not user_id:
        return
    conn.execute(
        """INSERT INTO notifications(user_id,category,title,body,object_type,object_id,created_at)
           VALUES(?,'feedback',?,?, 'feedback',?,?)""",
        (user_id, title, body, str(feedback_id), now_text()),
    )


async def create_feedback(
    payload: dict[str, Any], files: list[UploadFile], user: dict[str, Any], *,
    db_conn: Any = None, source: str = "web", written_paths: list[Path] | None = None,
) -> dict[str, Any]:
    if db_conn is None:
        files = await _buffer_files(files)
    with (connection() if db_conn is None else nullcontext(db_conn)) as conn:
        if db_conn is None:
            conn.execute("BEGIN IMMEDIATE")
        permission = _permission(conn, user)
        if not permission["can_submit"]:
            raise HTTPException(403, "当前账号没有提交反馈的权限")
        title = str(payload.get("title", "")).strip()
        description = str(payload.get("description", "")).strip()
        if not title or len(title) > 100:
            raise HTTPException(422, "反馈标题必填且不能超过100字")
        if not description:
            raise HTTPException(422, "请填写问题或建议描述")
        feedback_type = payload.get("feedback_type")
        if feedback_type not in {"problem", "suggestion"}:
            raise HTTPException(422, "反馈类型不正确")
        city = str(payload.get("city", "")).strip()
        if permission["can_select_city"]:
            if city not in JIANGXI_CITIES:
                raise HTTPException(422, "请选择有效地市")
        else:
            if not permission.get("city"):
                raise HTTPException(422, "当前账号未配置反馈提交地市，请联系管理员")
            city = permission["city"]
        impact_scope = payload.get("impact_scope")
        if impact_scope not in {"individual", "county", "city", "common"}:
            raise HTTPException(422, "请选择影响范围")
        business_stage = _validate_option(conn, "business_stage", payload.get("business_stage", ""))
        category = _validate_option(conn, "problem_category", payload.get("problem_category", ""))
        involved = _validate_option(conn, "involved_system", payload.get("involved_system", ""), False)
        code = _new_code(conn)
        now = now_text()
        cursor = conn.execute(
            """INSERT INTO feedback_items(
               code,title,feedback_type,city,county,business_stage,problem_category,
               involved_system,description,impact_scope,impact_description,reproduction_steps,
               contact_name,contact_phone,status,adoption_status,created_by,created_at,updated_at,source)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,'pending_triage','pending',?,?,?,?)""",
            (
                code,
                title,
                feedback_type,
                city,
                str(payload.get("county", "")).strip() or None,
                business_stage,
                category,
                involved or None,
                description,
                impact_scope,
                str(payload.get("impact_description", "")).strip() or None,
                str(payload.get("reproduction_steps", "")).strip() or None,
                str(payload.get("contact_name", "")).strip() or user["display_name"],
                str(payload.get("contact_phone", "")).strip() or None,
                user["id"],
                now,
                now,
                source,
            ),
        )
        feedback_id = cursor.lastrowid
        event = conn.execute(
            """INSERT INTO feedback_events(feedback_id,event_type,to_status,note,operator_id,created_at)
               VALUES(?,'submitted','pending_triage','提交一线流程意见反馈',?,?)""",
            (feedback_id, user["id"], now),
        )
        attachments = await _save_files(conn, feedback_id, event.lastrowid, files, user["id"], written_paths)
        for admin in conn.execute("SELECT id FROM users WHERE role='admin' AND status='active'"):
            _notify(conn, admin["id"], "收到新的一线反馈", f"{code} {title}", feedback_id)
        return {"id": feedback_id, "code": code, "status": "pending_triage", "attachments": attachments}


def list_feedback(
    user: dict[str, Any], *, page: int = 1, page_size: int = 10, city: str | None = None,
    business_stage: str | None = None, problem_category: str | None = None,
    status: str | None = None, feedback_type: str | None = None, assignee_id: int | None = None,
    start_date: str | None = None, end_date: str | None = None, keyword: str | None = None,
    sort: str = "updated_desc", source: str | None = None,
) -> dict[str, Any]:
    with connection() as conn:
        permission = _permission(conn, user)
        if not permission["can_view"]:
            raise HTTPException(403, "当前账号没有查看反馈的权限")
        scope, params = _scope_sql(permission)
        where = [scope, "f.deleted_at IS NULL"]
        if city and permission["view_all"]:
            where.append("f.city=?"); params.append(city)
        filters = [
            (business_stage, "f.business_stage=?"),
            (problem_category, "f.problem_category=?"),
            (status, "f.status=?"),
            (feedback_type, "f.feedback_type=?"),
            (assignee_id, "f.assignee_id=?"),
            (source, "f.source=?"),
        ]
        for value, sql in filters:
            if value not in (None, ""):
                where.append(sql); params.append(value)
        if start_date:
            where.append("substr(f.created_at,1,10)>=?"); params.append(start_date)
        if end_date:
            where.append("substr(f.created_at,1,10)<=?"); params.append(end_date)
        if keyword:
            where.append("(f.code LIKE ? OR f.title LIKE ? OR f.description LIKE ? OR f.business_stage LIKE ?)")
            like = f"%{keyword.strip()}%"; params.extend([like, like, like, like])
        where_sql = " AND ".join(where)
        total = conn.execute(f"SELECT COUNT(*) FROM feedback_items f WHERE {where_sql}", params).fetchone()[0]
        order = {
            "created_asc": "f.created_at ASC",
            "created_desc": "f.created_at DESC",
            "updated_asc": "f.updated_at ASC",
            "updated_desc": "f.updated_at DESC",
        }.get(sort, "f.updated_at DESC")
        limit = max(1, min(page_size, 100)); offset = (max(page, 1) - 1) * limit
        rows = conn.execute(
            f"""SELECT f.*,creator.display_name creator_name,assignee.display_name assignee_name,
               (SELECT note FROM feedback_events e WHERE e.feedback_id=f.id ORDER BY e.id DESC LIMIT 1) latest_progress,
               (SELECT COUNT(*) FROM feedback_attachments a WHERE a.feedback_id=f.id) attachment_count
               FROM feedback_items f
               JOIN users creator ON creator.id=f.created_by
               LEFT JOIN users assignee ON assignee.id=f.assignee_id
               WHERE {where_sql} ORDER BY {order} LIMIT ? OFFSET ?""",
            [*params, limit, offset],
        ).fetchall()
        return {"items": rows_to_dicts(rows), "total": total, "page": max(page, 1), "page_size": limit}


def overview(user: dict[str, Any]) -> dict[str, Any]:
    with connection() as conn:
        permission = _permission(conn, user)
        if not permission["can_view"]:
            raise HTTPException(403, "当前账号没有查看反馈的权限")
        scope, params = _scope_sql(permission)
        scope = f"({scope}) AND f.deleted_at IS NULL"
        rows = conn.execute(
            f"SELECT status,COUNT(*) count FROM feedback_items f WHERE {scope} GROUP BY status", params
        ).fetchall()
        counts = {row["status"]: row["count"] for row in rows}
        new_count = conn.execute(
            f"SELECT COUNT(*) FROM feedback_items f WHERE {scope} AND substr(created_at,1,7)=substr(?,1,7)",
            [*params, now_text()],
        ).fetchone()[0]
        type_rows = rows_to_dicts(conn.execute(
            f"SELECT feedback_type name,COUNT(*) value FROM feedback_items f WHERE {scope} GROUP BY feedback_type ORDER BY value DESC", params
        ).fetchall())
        stage_rows = rows_to_dicts(conn.execute(
            f"SELECT business_stage name,COUNT(*) value FROM feedback_items f WHERE {scope} GROUP BY business_stage ORDER BY value DESC LIMIT 6", params
        ).fetchall())
        category_rows = rows_to_dicts(conn.execute(
            f"SELECT problem_category name,COUNT(*) value FROM feedback_items f WHERE {scope} GROUP BY problem_category ORDER BY value DESC LIMIT 6", params
        ).fetchall())
        recent = rows_to_dicts(conn.execute(
            f"""SELECT e.id,e.feedback_id,e.event_type,e.note,e.created_at,f.code,f.title,u.display_name operator_name
                FROM feedback_events e JOIN feedback_items f ON f.id=e.feedback_id
                JOIN users u ON u.id=e.operator_id WHERE {scope}
                ORDER BY e.id DESC LIMIT 8""", params
        ).fetchall())
        sla = json.loads(conn.execute("SELECT value_json FROM feedback_settings WHERE key='sla_policy'").fetchone()[0])
        overdue = None
        if sla.get("enabled"):
            overdue = conn.execute(
                f"""SELECT COUNT(*) FROM feedback_items f WHERE {scope} AND f.due_at IS NOT NULL
                    AND f.due_at<? AND f.status NOT IN ('closed','not_adopted','duplicate_linked')""",
                [*params, now_text()],
            ).fetchone()[0]
        return {
            "new_count": new_count,
            "counts": counts,
            "overdue_count": overdue,
            "type_distribution": type_rows,
            "stage_distribution": stage_rows,
            "category_distribution": category_rows,
            "recent_events": recent,
            "raw_count": sum(counts.values()),
            "deduplicated_count": sum(counts.values()) - counts.get("duplicate_linked", 0),
        }


def _get_item(conn: Any, item_id: int, user: dict[str, Any]) -> tuple[Any, dict[str, Any]]:
    permission = _permission(conn, user)
    if not permission["can_view"]:
        raise HTTPException(403, "当前账号没有查看反馈的权限")
    scope, params = _scope_sql(permission)
    row = conn.execute(
        f"""SELECT f.*,creator.display_name creator_name,assignee.display_name assignee_name,
            common.code common_issue_code,common.title common_issue_title,
            duplicate.code duplicate_code,duplicate.title duplicate_title
            FROM feedback_items f JOIN users creator ON creator.id=f.created_by
            LEFT JOIN users assignee ON assignee.id=f.assignee_id
            LEFT JOIN feedback_common_issues common ON common.id=f.common_issue_id
            LEFT JOIN feedback_items duplicate ON duplicate.id=f.duplicate_of_id
            WHERE f.id=? AND f.deleted_at IS NULL AND {scope}""",
        [item_id, *params],
    ).fetchone()
    if not row:
        raise HTTPException(404, "反馈不存在或无权访问")
    return row, permission


def detail(item_id: int, user: dict[str, Any]) -> dict[str, Any]:
    with connection() as conn:
        row, permission = _get_item(conn, item_id, user)
        events = rows_to_dicts(conn.execute(
            """SELECT e.*,u.display_name operator_name FROM feedback_events e
               JOIN users u ON u.id=e.operator_id WHERE e.feedback_id=? ORDER BY e.id""",
            (item_id,),
        ).fetchall())
        attachments = rows_to_dicts(conn.execute(
            """SELECT a.id,a.event_id,a.original_filename,a.content_type,a.size_bytes,a.created_at,
               u.display_name uploader_name FROM feedback_attachments a JOIN users u ON u.id=a.uploaded_by
               WHERE a.feedback_id=? ORDER BY a.id""", (item_id,)
        ).fetchall())
        duplicate_candidates: list[dict[str, Any]] = []
        common_issues: list[dict[str, Any]] = []
        if permission["can_manage"]:
            duplicate_candidates = rows_to_dicts(conn.execute(
                """SELECT id,code,title,city,status FROM feedback_items
                   WHERE id<>? AND deleted_at IS NULL AND status!='duplicate_linked' ORDER BY updated_at DESC LIMIT 80""",
                (item_id,),
            ).fetchall())
            common_issues = rows_to_dicts(conn.execute(
                """SELECT c.id,c.code,c.title,c.status,
                   COUNT(f.id) linked_count,COUNT(DISTINCT f.city) city_count
                   FROM feedback_common_issues c LEFT JOIN feedback_items f ON f.common_issue_id=c.id AND f.deleted_at IS NULL
                   WHERE c.status='open' GROUP BY c.id ORDER BY c.updated_at DESC LIMIT 80"""
            ).fetchall())
        detail_permission = dict(permission)
        detail_permission["can_write_item"] = bool(
            permission["can_manage"] or row["created_by"] == user["id"]
        )
        return {
            "item": dict(row),
            "events": events,
            "attachments": attachments,
            "permissions": detail_permission,
            "duplicate_candidates": duplicate_candidates,
            "common_issues": common_issues,
        }


async def supplement(item_id: int, note: str, files: list[UploadFile], user: dict[str, Any], *, db_conn: Any = None, written_paths: list[Path] | None = None) -> dict[str, Any]:
    if not note.strip() and not files:
        raise HTTPException(422, "请填写补充说明或上传附件")
    if db_conn is None:
        files = await _buffer_files(files)
    with (connection() if db_conn is None else nullcontext(db_conn)) as conn:
        row, permission = _get_item(conn, item_id, user)
        if not permission["can_manage"] and row["created_by"] != user["id"]:
            raise HTTPException(403, "只能补充自己账号提交的反馈")
        event = conn.execute(
            """INSERT INTO feedback_events(feedback_id,event_type,from_status,to_status,note,operator_id,created_at)
               VALUES(?,'supplement',?,?,?,?,?)""",
            (item_id, row["status"], row["status"], note.strip() or "补充附件", user["id"], now_text()),
        )
        saved = await _save_files(conn, item_id, event.lastrowid, files, user["id"], written_paths)
        conn.execute("UPDATE feedback_items SET updated_at=? WHERE id=?", (now_text(), item_id))
        _notify(conn, row["assignee_id"], "反馈收到补充材料", f"{row['code']} {row['title']}", item_id)
        return {"success": True, "attachments": saved}


def action(item_id: int, payload: dict[str, Any], user: dict[str, Any], *, db_conn: Any = None) -> dict[str, Any]:
    action_name = str(payload.get("action", ""))
    note = str(payload.get("note", "")).strip()
    next_action = str(payload.get("next_action") or "").strip() or None
    with (connection() if db_conn is None else nullcontext(db_conn)) as conn:
        row, permission = _get_item(conn, item_id, user)
        old = row["status"]
        validation_actions = {"validate_pass", "validate_fail"}
        if action_name in validation_actions:
            if (
                not permission["can_validate"]
                or old != "pending_validation"
                or (not permission["can_manage"] and row["created_by"] != user["id"])
            ):
                raise HTTPException(403, "当前记录不能由该账号验证")
        elif not permission["can_manage"]:
            raise HTTPException(403, "仅省级管理员可以执行该处理操作")

        updates: dict[str, Any] = {"updated_at": now_text()}
        new_status = old
        if action_name == "triage":
            if old != "pending_triage": raise HTTPException(422, "只有待研判反馈可以受理")
            assignee_id = int(payload.get("assignee_id") or 0)
            handler = conn.execute("SELECT id FROM users WHERE id=? AND role='admin' AND status='active'", (assignee_id,)).fetchone()
            if not handler: raise HTTPException(422, "处理责任人必须是启用的管理员账号")
            new_status = "processing"; updates["assignee_id"] = assignee_id
            adoption = payload.get("adoption_status", "pending")
            if adoption not in {"pending", "adopted", "not_applicable"}: raise HTTPException(422, "采纳结论不正确")
            updates["adoption_status"] = adoption
        elif action_name == "progress":
            if old not in {"processing", "deferred"}: raise HTTPException(422, "当前状态不能更新处理进展")
            if not note: raise HTTPException(422, "请填写处理进展")
        elif action_name == "complete":
            if old != "processing": raise HTTPException(422, "只有处理中的反馈可以提交结果")
            if not note: raise HTTPException(422, "请填写处理结果和验证说明")
            new_status = "pending_validation"
        elif action_name == "validate_pass":
            if not note: note = "地市验证通过"
            new_status = "closed"; updates["closed_at"] = now_text()
        elif action_name == "validate_fail":
            if not note: raise HTTPException(422, "验证不通过时必须填写原因")
            new_status = "processing"; updates["closed_at"] = None
        elif action_name == "defer":
            if old not in {"pending_triage", "processing"}: raise HTTPException(422, "当前状态不能暂缓")
            if not note or not payload.get("follow_up_at"): raise HTTPException(422, "暂缓必须填写原因和后续跟踪时间")
            new_status = "deferred"; updates["follow_up_at"] = payload["follow_up_at"]
        elif action_name == "resume":
            if old != "deferred": raise HTTPException(422, "只有暂缓事项可以恢复")
            new_status = "processing"
        elif action_name == "not_adopt":
            if old not in {"pending_triage", "processing"}: raise HTTPException(422, "当前状态不能暂不采纳")
            if not note: raise HTTPException(422, "暂不采纳必须填写原因")
            new_status = "not_adopted"; updates["adoption_status"] = "not_adopted"
        elif action_name == "reopen":
            if old not in {"closed", "not_adopted"}: raise HTTPException(422, "当前状态不能重新打开")
            if not note: raise HTTPException(422, "重新打开必须填写原因")
            new_status = "pending_triage"; updates["closed_at"] = None
        elif action_name == "link_duplicate":
            target_id = int(payload.get("target_id") or 0)
            target = conn.execute("SELECT id FROM feedback_items WHERE id=? AND id<>?", (target_id, item_id)).fetchone()
            if not target: raise HTTPException(422, "请选择有效的主反馈")
            if not note: raise HTTPException(422, "请填写重复关联说明")
            new_status = "duplicate_linked"; updates["duplicate_of_id"] = target_id
        elif action_name == "create_common":
            if not note: raise HTTPException(422, "请填写共性问题说明")
            common_title = str(payload.get("common_title") or row["title"]).strip()
            common_code = f"GX-{now_text()[:10].replace('-', '')}-{secrets.token_hex(2).upper()}"
            common = conn.execute(
                """INSERT INTO feedback_common_issues(code,title,description,owner_id,created_by,created_at,updated_at)
                   VALUES(?,?,?,?,?,?,?)""",
                (common_code, common_title, note, user["id"], user["id"], now_text(), now_text()),
            )
            updates["common_issue_id"] = common.lastrowid
        elif action_name == "link_common":
            common_issue_id = int(payload.get("common_issue_id") or 0)
            common = conn.execute(
                "SELECT id FROM feedback_common_issues WHERE id=? AND status='open'",
                (common_issue_id,),
            ).fetchone()
            if not common: raise HTTPException(422, "请选择有效的共性问题")
            if not note: raise HTTPException(422, "请填写关联共性问题说明")
            updates["common_issue_id"] = common_issue_id
        else:
            raise HTTPException(422, "不支持的处理操作")

        updates["status"] = new_status; updates["next_action"] = next_action
        assignments = ",".join(f"{key}=?" for key in updates)
        conn.execute(f"UPDATE feedback_items SET {assignments} WHERE id=?", [*updates.values(), item_id])
        conn.execute(
            """INSERT INTO feedback_events(feedback_id,event_type,from_status,to_status,note,next_action,operator_id,created_at)
               VALUES(?,?,?,?,?,?,?,?)""",
            (item_id, action_name, old, new_status, note, next_action, user["id"], now_text()),
        )
        if action_name == "triage":
            _notify(conn, updates.get("assignee_id"), "收到一线反馈处理任务", f"{row['code']} {row['title']}", item_id)
        if action_name not in validation_actions:
            _notify(conn, row["created_by"], "一线反馈状态已更新", f"{row['code']} {STATUS_LABELS.get(new_status, new_status)}", item_id)
        if action_name in validation_actions:
            _notify(conn, row["assignee_id"], "地市已完成结果验证", f"{row['code']} {STATUS_LABELS.get(new_status, new_status)}", item_id)
        return {"success": True, "status": new_status}


def attachment_path(attachment_id: int, user: dict[str, Any]) -> tuple[Path, str, str | None]:
    with connection() as conn:
        attachment = conn.execute("SELECT * FROM feedback_attachments WHERE id=?", (attachment_id,)).fetchone()
        if not attachment:
            raise HTTPException(404, "附件不存在")
        _get_item(conn, attachment["feedback_id"], user)
        path = Path(attachment["stored_path"])
        if not path.is_file(): raise HTTPException(404, "附件文件不存在")
        return path, attachment["original_filename"], attachment["content_type"]


def export_feedback(user: dict[str, Any], filters: dict[str, Any]) -> Path:
    permission = require_feedback_access(user, "can_export")
    result = list_feedback(user, page=1, page_size=100, **filters)
    # Export all matching rows in bounded batches rather than only the first page.
    items = result["items"]
    for page in range(2, (result["total"] + 99) // 100 + 1):
        items.extend(list_feedback(user, page=page, page_size=100, **filters)["items"])
    workbook = Workbook(); sheet = workbook.active; sheet.title = "一线反馈"
    headers = ["编号", "标题", "反馈类型", "地市", "区县", "业务环节", "问题类别", "状态", "责任人", "提交人", "提交时间", "最近进展", "来源"]
    sheet.append(headers)
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF"); cell.fill = PatternFill("solid", fgColor="2475E9")
    for item in items:
        sheet.append([
            item["code"], item["title"], "问题反馈" if item["feedback_type"] == "problem" else "优化建议",
            item["city"], item.get("county") or "", item["business_stage"], item["problem_category"],
            STATUS_LABELS.get(item["status"], item["status"]), item.get("assignee_name") or "待分派",
            item.get("creator_name") or "", item["created_at"], item.get("latest_progress") or "", "微信小程序" if item.get("source") == "mini_program" else "网页",
        ])
    for column in sheet.columns:
        sheet.column_dimensions[column[0].column_letter].width = min(max(len(str(c.value or "")) for c in column) + 2, 40)
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    scope_name = "全省" if permission["view_all"] else permission.get("city") or "授权范围"
    path = EXPORT_DIR / f"一线流程意见反馈_{scope_name}_{now_text()[:10]}.xlsx"
    workbook.save(path)
    return path


def list_notifications(user: dict[str, Any], limit: int = 20) -> dict[str, Any]:
    with connection() as conn:
        rows = rows_to_dicts(conn.execute(
            "SELECT * FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT ?", (user["id"], min(limit, 50))
        ).fetchall())
        unread = conn.execute("SELECT COUNT(*) FROM notifications WHERE user_id=? AND is_read=0", (user["id"],)).fetchone()[0]
        return {"items": rows, "unread": unread}


def read_notification(notification_id: int, user: dict[str, Any]) -> dict[str, bool]:
    with connection() as conn:
        conn.execute("UPDATE notifications SET is_read=1 WHERE id=? AND user_id=?", (notification_id, user["id"]))
    return {"success": True}


def admin_config(user: dict[str, Any]) -> dict[str, Any]:
    if user["role"] != "admin": raise HTTPException(403, "仅管理员可维护反馈配置")
    with connection() as conn:
        users = rows_to_dicts(conn.execute(
            """SELECT u.id,u.username,u.display_name,u.role,u.city,d.name department_name,
               p.city permission_city,p.can_submit,p.can_view,p.can_validate,p.can_export,
               EXISTS(SELECT 1 FROM feedback_mini_bindings b WHERE b.user_id=u.id) mini_bound
               FROM users u JOIN departments d ON d.id=u.department_id
               LEFT JOIN feedback_permissions p ON p.user_id=u.id
               WHERE u.status='active' AND u.role!='cutover_auditor' ORDER BY u.id"""
        ).fetchall())
        return {"options": _option_map(conn), "users": users, "cities": JIANGXI_CITIES}


def save_permission(payload: dict[str, Any], user: dict[str, Any]) -> dict[str, bool]:
    if user["role"] != "admin": raise HTTPException(403, "仅管理员可配置权限")
    user_id = int(payload.get("user_id") or 0); city = payload.get("city")
    with connection() as conn:
        target = conn.execute("SELECT role,status FROM users WHERE id=?", (user_id,)).fetchone()
        if not target or target["status"] != "active" or target["role"] == "cutover_auditor":
            raise HTTPException(422, "该账号不能配置一线反馈权限")
        if target["role"] != "city_uploader" and city not in JIANGXI_CITIES:
            raise HTTPException(422, "普通账号授权时必须指定地市")
        conn.execute(
            """INSERT INTO feedback_permissions(user_id,city,can_submit,can_view,can_validate,can_export,updated_by,updated_at)
               VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET city=excluded.city,
               can_submit=excluded.can_submit,can_view=excluded.can_view,can_validate=excluded.can_validate,
               can_export=excluded.can_export,updated_by=excluded.updated_by,updated_at=excluded.updated_at""",
            (user_id, city, int(bool(payload.get("can_submit"))), int(bool(payload.get("can_view"))),
             int(bool(payload.get("can_validate"))), int(bool(payload.get("can_export"))), user["id"], now_text()),
        )
    return {"success": True}


def save_options(payload: dict[str, Any], user: dict[str, Any]) -> dict[str, bool]:
    if user["role"] != "admin": raise HTTPException(403, "仅管理员可维护选项")
    allowed_types = {"business_stage", "problem_category", "involved_system"}
    with connection() as conn:
        for option_type, values in payload.items():
            if option_type not in allowed_types or not isinstance(values, list): continue
            cleaned = list(dict.fromkeys(str(value).strip() for value in values if str(value).strip()))
            if not cleaned: raise HTTPException(422, "每类配置至少保留一个选项")
            conn.execute("UPDATE feedback_options SET enabled=0,updated_at=? WHERE option_type=?", (now_text(), option_type))
            for ordinal, value in enumerate(cleaned):
                conn.execute(
                    """INSERT INTO feedback_options(option_type,value,ordinal,enabled,created_at,updated_at)
                       VALUES(?,?,?,1,?,?) ON CONFLICT(option_type,value) DO UPDATE SET
                       ordinal=excluded.ordinal,enabled=1,updated_at=excluded.updated_at""",
                    (option_type, value, ordinal, now_text(), now_text()),
                )
    return {"success": True}


def delete_feedback(ids: list[int], user: dict[str, Any]) -> dict[str, Any]:
    if user["role"] not in {"admin", "designer"}:
        raise HTTPException(403, "仅管理员和编辑账号可以删除反馈记录")
    unique_ids = list(dict.fromkeys(int(item) for item in ids if int(item) > 0))
    if not unique_ids:
        raise HTTPException(422, "请选择需要删除的反馈")
    if len(unique_ids) > 200:
        raise HTTPException(422, "一次最多删除200条反馈")
    placeholders = ",".join("?" for _ in unique_ids)
    with connection() as conn:
        rows = conn.execute(
            f"SELECT id,code FROM feedback_items WHERE id IN ({placeholders}) AND deleted_at IS NULL",
            unique_ids,
        ).fetchall()
        if not rows:
            raise HTTPException(404, "所选反馈不存在或已被删除")
        actual_ids = [row["id"] for row in rows]
        actual_placeholders = ",".join("?" for _ in actual_ids)
        conn.execute(
            f"UPDATE feedback_items SET deleted_at=?,deleted_by=?,updated_at=? WHERE id IN ({actual_placeholders})",
            [now_text(), user["id"], now_text(), *actual_ids],
        )
        return {"success": True, "deleted": len(actual_ids), "codes": [row["code"] for row in rows]}
