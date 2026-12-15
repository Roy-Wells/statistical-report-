"""Audit and enforce the signed-in data access boundary for sensitive read routes."""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Callable
from uuid import uuid4
from zoneinfo import ZoneInfo

import anyio
from fastapi import HTTPException, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from starlette.concurrency import run_in_threadpool
from starlette.responses import FileResponse, JSONResponse

from . import auth_sessions, db
from .config import TIMEZONE

log = logging.getLogger(__name__)
ZONE = ZoneInfo(TIMEZONE)
LEASE_SECONDS = 3600
SCHEMA = """
CREATE TABLE IF NOT EXISTS access_events (
    id INTEGER PRIMARY KEY, request_id TEXT NOT NULL, created_at TEXT NOT NULL,
    user_id INTEGER, role TEXT, department_id INTEGER, operation TEXT NOT NULL,
    object_id TEXT, status INTEGER NOT NULL, phase TEXT NOT NULL,
    export_id TEXT, row_count INTEGER, elapsed_ms INTEGER NOT NULL, details TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS access_by_user ON access_events(user_id,created_at);
CREATE INDEX IF NOT EXISTS access_by_request ON access_events(request_id,id);
CREATE TABLE IF NOT EXISTS access_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS access_usage (
    user_id INTEGER NOT NULL, kind TEXT NOT NULL, bucket INTEGER NOT NULL, n INTEGER NOT NULL,
    PRIMARY KEY (user_id,kind,bucket)
);
CREATE INDEX IF NOT EXISTS access_usage_expiry ON access_usage(kind,bucket);
CREATE TABLE IF NOT EXISTS access_objects (
    user_id INTEGER NOT NULL, day TEXT NOT NULL, object_key TEXT NOT NULL,
    PRIMARY KEY (user_id,day,object_key)
);
CREATE INDEX IF NOT EXISTS access_objects_expiry ON access_objects(day);
CREATE TABLE IF NOT EXISTS access_leases (
    request_id TEXT PRIMARY KEY, user_id INTEGER NOT NULL,
    kind TEXT NOT NULL, expires_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS access_lease_expiry ON access_leases(expires_at);
CREATE TABLE IF NOT EXISTS export_approvals (
    user_id INTEGER NOT NULL, operation TEXT NOT NULL, object_id TEXT NOT NULL,
    max_rows INTEGER NOT NULL, expires_at TEXT NOT NULL, approved_by INTEGER NOT NULL,
    reference TEXT NOT NULL, PRIMARY KEY (user_id,operation,object_id)
);
"""


def limit(name: str, default: int) -> int:
    value = int(os.getenv("DATA_ACCESS_" + name, default))
    if value < 1:
        raise ValueError(f"DATA_ACCESS_{name} 须为正整数")
    return value


def enforce() -> bool:
    return os.getenv("DATA_ACCESS_BUDGET_MODE", "shadow") == "enforce"


def seconds_until_tomorrow(now: datetime) -> int:
    tomorrow = datetime.combine(now.date() + timedelta(days=1), datetime.min.time(), ZONE)
    return max(1, int((tomorrow - now).total_seconds()) + 1)


def private_dir() -> Path:
    return db.DB_PATH.with_name("data-access")


@contextmanager
def connect(*, timeout=5):
    conn = sqlite3.connect(private_dir() / "events.db", timeout=timeout)
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def initialize():
    mode = os.getenv("DATA_ACCESS_BUDGET_MODE", "shadow")
    if mode not in {"shadow", "enforce"}:
        raise ValueError("DATA_ACCESS_BUDGET_MODE 须为 shadow 或 enforce")
    for name, default in (("READ_PER_MINUTE", 60), ("READ_CONCURRENT", 3), ("DAILY_OBJECTS", 500),
                          ("EXPORT_PER_DAY", 3), ("EXPORT_ROWS", 5000)):
        limit(name, default)
    if limit("EXPORT_ROWS", 5000) > 50_000:
        raise ValueError("DATA_ACCESS_EXPORT_ROWS 不得超过 50000")
    directory = private_dir()
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with connect() as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(SCHEMA)
        conn.execute("INSERT OR IGNORE INTO access_meta VALUES('object_key',?)", (secrets.token_hex(32),))
    sweep_files()


def sweep_files():
    cutoff = time.time() - LEASE_SECONDS * 2
    for path in private_dir().glob("delivery-*.xlsx"):
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink(missing_ok=True)
        except FileNotFoundError:
            continue


@dataclass
class Access:
    operation: str
    request_id: str = field(default_factory=lambda: uuid4().hex)
    started: float = field(default_factory=time.monotonic)
    actor: dict | None = None
    object_id: str | None = None
    month: str | None = None
    export_id: str | None = None
    scope: dict | None = None
    scope_version: str | None = None
    row_count: int | None = None
    regions: set[tuple[str, str, str]] = field(default_factory=set)
    objects: set[tuple[str, str, str]] = field(default_factory=set)
    sheets: dict[str, int] = field(default_factory=dict)
    flags: list[str] = field(default_factory=list)
    file_bytes: int | None = None
    approval: dict | None = None
    reserved: bool = False
    export_limit: int = 0
    preflight_rows: int | None = None
    pagination: dict[str, int] = field(default_factory=dict)
    session_hash: str | None = None

    @property
    def administrator_export(self) -> bool:
        return self.export_id is not None and (self.actor or {}).get("role") == "admin"

    def bind(self, actor, *, reserve=True):
        self.actor = actor
        if not reserve or self.operation == "access_events" or self.administrator_export:
            return
        now = datetime.now(ZONE)
        second = int(now.timestamp())
        export = self.export_id is not None
        kind = "export" if export else "read"
        bucket = (second // 60 if not export else now.date().toordinal())
        with connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM access_leases WHERE expires_at<=?", (second,))
            conn.execute("DELETE FROM access_usage WHERE kind='read' AND bucket<?", (second // 60 - 1,))
            conn.execute("DELETE FROM access_usage WHERE kind='export' AND bucket<?", (now.date().toordinal() - 1,))
            conn.execute("DELETE FROM access_objects WHERE day<?", ((now.date()-timedelta(days=1)).isoformat(),))
            concurrent = conn.execute("SELECT COUNT(*) FROM access_leases WHERE user_id=? AND kind=?",
                                      (actor["id"], kind)).fetchone()[0]
            if concurrent >= (1 if export else limit("READ_CONCURRENT", 3)):
                self.flags.append(f"{kind}_concurrent")
                if export or enforce():
                    raise HTTPException(429, "当前账号有其他数据请求正在处理，请稍后重试",
                                        headers={"Retry-After": "5"})
            usage = conn.execute("SELECT n FROM access_usage WHERE user_id=? AND kind=? AND bucket=?",
                                 (actor["id"], kind, bucket)).fetchone()
            threshold = limit("EXPORT_PER_DAY", 3) if export else limit("READ_PER_MINUTE", 60)
            if usage and usage["n"] >= threshold:
                self.flags.append(f"{kind}_frequency")
                if enforce():
                    retry = seconds_until_tomorrow(now) if export else 60 - second % 60
                    raise HTTPException(429, "当前账号已达到数据访问频次上限", headers={"Retry-After": str(retry)})
            conn.execute("""INSERT INTO access_usage VALUES(?,?,?,1)
                         ON CONFLICT(user_id,kind,bucket) DO UPDATE SET n=n+1""", (actor["id"], kind, bucket))
            conn.execute("INSERT INTO access_leases VALUES(?,?,?,?)",
                         (self.request_id, actor["id"], kind, second + LEASE_SECONDS))
        self.reserved = True

    def release(self):
        if self.reserved:
            with connect() as conn:
                conn.execute("DELETE FROM access_leases WHERE request_id=?", (self.request_id,))
            self.reserved = False

    def record_event(self, status: int, phase: str, *, sent_bytes=None) -> bool:
        try:
            return self.record(status, phase, sent_bytes=sent_bytes)
        except sqlite3.Error:
            if not self.administrator_export:
                raise
            log.exception("administrator export audit unavailable request_id=%s user_id=%s phase=%s status=%s",
                          self.request_id, self.actor["id"], phase, status)
            return True

    def record(self, status: int, phase: str, *, sent_bytes=None) -> bool:
        """Persist before disclosure. Return False when the daily object budget denies a read."""
        actor = self.actor or {}
        now = db.now_text()
        successful = status < 400 and phase in {"response", "generated"}
        with connect(timeout=0.25 if self.administrator_export else 5) as conn:
            conn.execute("BEGIN IMMEDIATE")
            object_keys: dict[str, set[str]] = {}
            if successful and self.objects:
                key = bytes.fromhex(conn.execute("SELECT value FROM access_meta WHERE key='object_key'").fetchone()[0])
                for category, namespace, value in self.objects:
                    digest = hmac.digest(key, f"{namespace}\x1f{value}".encode(), "sha256").hex()
                    object_keys.setdefault(category, set()).add(digest)
            daily = None
            denied = False
            if phase == "response" and object_keys:
                day = now[:10]
                old = conn.execute("SELECT COUNT(*) FROM access_objects WHERE user_id=? AND day=?",
                                   (actor["id"], day)).fetchone()[0]
                conn.execute("SAVEPOINT budget")
                distinct = set().union(*object_keys.values())
                conn.executemany("INSERT OR IGNORE INTO access_objects VALUES(?,?,?)",
                                 ((actor["id"], day, digest) for digest in distinct))
                daily = conn.execute("SELECT COUNT(*) FROM access_objects WHERE user_id=? AND day=?",
                                     (actor["id"], day)).fetchone()[0]
                if daily > limit("DAILY_OBJECTS", 500):
                    self.flags.append("daily_distinct_objects")
                    if enforce() and daily > old:
                        conn.execute("ROLLBACK TO budget")
                        status = 429
                        successful = False
                        denied = True
                conn.execute("RELEASE budget")
            details = {
                "month": self.month, "scope": self.scope, "scope_version": self.scope_version,
                "regions": sorted(self.regions) if successful else [],
                "object_counts": {kind: len(keys) for kind, keys in object_keys.items()} if successful else {},
                "object_keys": {kind: sorted(keys) for kind, keys in object_keys.items()} if successful else {},
                "sheets": self.sheets, "file_bytes": self.file_bytes, "sent_bytes": sent_bytes,
                "preflight_rows": self.preflight_rows, "page": self.pagination,
                "daily_distinct_projected": daily, "flags": self.flags,
                "mode": "admin_audit" if self.administrator_export else "enforce" if enforce() else "shadow",
                "approval": self.approval,
            }
            conn.execute("""INSERT INTO access_events(request_id,created_at,user_id,role,department_id,
                         operation,object_id,status,phase,export_id,row_count,elapsed_ms,details)
                         VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                         (self.request_id,now,actor.get("id"),actor.get("role"),actor.get("department_id"),
                          self.operation,self.object_id,status,phase,self.export_id,
                          self.row_count if successful else None,
                          int((time.monotonic()-self.started)*1000),json.dumps(details,ensure_ascii=False)))
        return not denied


state: ContextVar[Access | None] = ContextVar("data_access", default=None)


def bind(actor, *, reserve=True):
    if event := state.get():
        event.bind(actor, reserve=reserve)


def bind_session(token_hash: str):
    if event := state.get():
        event.session_hash = token_hash


def set_scope(signature: object, public: dict):
    if event := state.get():
        event.scope_version = hashlib.sha256(json.dumps(signature, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        event.scope = public


def returned(count: int, regions=(), objects=()):
    if event := state.get():
        event.row_count = count
        event.regions.update(tuple(region) for region in regions)
        if not event.administrator_export:
            event.objects.update((category, str(namespace), str(value)) for category, namespace, value in objects)


def export_limit(user: dict) -> int | None:
    if user["role"] == "admin":
        return None
    event = state.get()
    max_rows = limit("EXPORT_ROWS", 5000)
    if not event or not event.export_id:
        return max_rows
    if event.export_limit:
        return event.export_limit
    with connect() as conn:
        approval = conn.execute("""SELECT max_rows,expires_at,approved_by,reference FROM export_approvals
            WHERE user_id=? AND operation=? AND object_id=? AND expires_at>?""",
            (event.actor["id"], event.operation, event.object_id, db.now_text())).fetchone()
    if approval and approval["max_rows"] > max_rows:
        event.approval = dict(approval)
        max_rows = approval["max_rows"]
    event.export_limit = max_rows
    return max_rows


def check_export_rows(rows: int, cap: int | None):
    if cap is None:
        return
    if event := state.get():
        event.preflight_rows = max(rows, event.preflight_rows or 0)
        if rows > cap:
            event.flags.append("export_row_limit")
    if rows > cap:
        raise HTTPException(413, "导出行数超过当前额度，请缩小范围或申请临时导出额度")


def save_workbook(workbook) -> Path:
    sweep_files()
    event = state.get()
    prefix = f"delivery-{event.export_id}-" if event and event.export_id else "delivery-"
    with NamedTemporaryFile(dir=private_dir(), prefix=prefix, suffix=".xlsx", delete=False) as destination:
        path = Path(destination.name)
    try:
        workbook.save(path)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return path


class AccessRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def audited(request: Request):
            event = Access(self.name)
            event.object_id = next((str(value) for value in request.path_params.values()
                                    if len(str(value)) <= 18 and str(value).isascii() and str(value).isdigit()), None)
            raw_month = request.query_params.get("month", "")
            if len(raw_month) == 7 and raw_month[4] == "-" and (raw_month[:4] + raw_month[5:]).isascii() and (
                raw_month[:4] + raw_month[5:]
            ).isdigit():
                event.month = raw_month
            if self.name.endswith("_export"):
                event.export_id = event.request_id
                if event.object_id is None:
                    event.object_id = event.month
            for name in ("page", "size", "page_size"):
                value = request.query_params.get(name, "")
                if len(value) <= 10 and value.isascii() and value.isdigit():
                    event.pagination[name] = int(value)
            token = state.set(event)
            response = None
            transferred = False
            headers = {"Cache-Control": "private, no-store", "X-Request-ID": event.request_id}
            try:
                try:
                    response = await handler(request)
                except HTTPException as exc:
                    await run_in_threadpool(event.record_event, exc.status_code, "rejected")
                    raise HTTPException(exc.status_code, exc.detail, headers={**(exc.headers or {}), **headers}) from exc
                except RequestValidationError as exc:
                    await run_in_threadpool(event.record_event, 422, "rejected")
                    validation = await request_validation_exception_handler(request, exc)
                    validation.headers.update(headers)
                    return validation
                except Exception:
                    await run_in_threadpool(event.record_event, 500, "rejected")
                    raise
                phase = "generated" if isinstance(response, AuditedDownload) else "response"
                allowed = await run_in_threadpool(event.record_event, response.status_code, phase)
                if not allowed:
                    retry = seconds_until_tomorrow(datetime.now(ZONE))
                    return JSONResponse({"detail": "当前账号已达到当日新增明细读取额度"}, 429,
                                        headers={**headers, "Retry-After": str(retry)})
                response.headers.update(headers)
                transferred = isinstance(response, AuditedDownload)
                return response
            except sqlite3.Error:
                log.exception("data access journal or database failed request_id=%s operation=%s", event.request_id, event.operation)
                return JSONResponse({"detail": "数据访问审计暂不可用，请稍后重试"}, 503, headers=headers)
            finally:
                state.reset(token)
                if not transferred:
                    if isinstance(response, AuditedDownload):
                        await run_in_threadpool(response.path.unlink, missing_ok=True)
                    await release(event)

        return audited


async def release(event: Access):
    with anyio.CancelScope(shield=True):
        try:
            await run_in_threadpool(event.release)
        except sqlite3.Error:
            log.exception("data access lease release failed request_id=%s", event.request_id)


class AuditedDownload(FileResponse):
    def __init__(self, path: Path, filename: str, recheck: Callable[[], None]):
        self.event = state.get()
        self.event.file_bytes = path.stat().st_size
        self.recheck = recheck
        super().__init__(path, filename=filename,
                         media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                         headers=None if self.event.administrator_export else {"Accept-Ranges": "none"})

    async def __call__(self, scope, receive, send):
        event = self.event
        sent_bytes = 0
        complete = False
        ready = False
        transfer_status = 200
        promised_bytes = event.file_bytes
        try:
            try:
                await run_in_threadpool(self.recheck)
                await run_in_threadpool(event.record_event, 200, "delivery_started")
                ready = True
            except HTTPException as exc:
                await run_in_threadpool(event.record_event, exc.status_code, "delivery_denied")
                await JSONResponse({"detail": exc.detail}, exc.status_code, headers={
                    "Cache-Control": "private, no-store", "X-Request-ID": event.request_id,
                })(scope, receive, send)
                return
            except sqlite3.Error:
                log.exception("data export pre-delivery check failed request_id=%s", event.request_id)
                await JSONResponse({"detail": "交付审计暂不可用，请稍后重试"}, 503, headers={
                    "Cache-Control": "private, no-store", "X-Request-ID": event.request_id,
                })(scope, receive, send)
                return

            async def track(message):
                nonlocal sent_bytes, complete, transfer_status, promised_bytes
                await send(message)
                if message["type"] == "http.response.start":
                    transfer_status = message["status"]
                    length = dict(message["headers"]).get(b"content-length")
                    if length is not None:
                        promised_bytes = int(length)
                elif message["type"] == "http.response.body":
                    sent_bytes += len(message.get("body", b""))
                    complete = not message.get("more_body", False) and sent_bytes == promised_bytes

            transfer_scope = {**scope, "extensions": {}}
            if not event.administrator_export:
                transfer_scope["headers"] = [pair for pair in scope["headers"] if pair[0] not in {b"range", b"if-range"}]
            remaining = None if event.administrator_export else LEASE_SECONDS - max(1, int(time.monotonic() - event.started))
            with anyio.move_on_after(remaining):
                async with anyio.create_task_group() as tasks:
                    async def disconnect():
                        while (await receive())["type"] != "http.disconnect":
                            pass
                        tasks.cancel_scope.cancel()

                    tasks.start_soon(disconnect)
                    await super().__call__(transfer_scope, receive, track)
                    tasks.cancel_scope.cancel()
        finally:
            with anyio.CancelScope(shield=True):
                try:
                    if ready:
                        if complete:
                            phase = "delivery_complete" if transfer_status < 400 else "delivery_denied"
                        else:
                            phase = "delivery_interrupted"
                        await run_in_threadpool(event.record_event, transfer_status if complete else 499, phase,
                                                sent_bytes=sent_bytes)
                except sqlite3.Error:
                    log.exception("data export completion audit failed request_id=%s", event.request_id)
                finally:
                    try:
                        await run_in_threadpool(self.path.unlink, missing_ok=True)
                        await run_in_threadpool(event.record_event, 200, "file_cleaned")
                    except (OSError, sqlite3.Error):
                        log.exception("data export file cleanup audit failed request_id=%s", event.request_id)
                    finally:
                        await release(event)


def download(path: Path, filename: str, verify_scope: Callable[[], None]) -> AuditedDownload:
    event = state.get()
    actor = event.actor
    expected = event.scope_version

    def recheck():
        with db.connection() as conn:
            row = conn.execute("SELECT role,department_id,city,status FROM users WHERE id=?",
                               (actor["id"],)).fetchone()
            if not event.session_hash or not auth_sessions.live(conn, event.session_hash, actor["id"]):
                raise HTTPException(401, "登录已失效，请重新登录")
        authority_fields = ("role",) if event.administrator_export else ("role", "department_id", "city")
        if not row or row["status"] != "active" or any(row[field] != actor[field] for field in authority_fields):
            raise HTTPException(403, "账号授权已变化，请重新发起导出")
        probe = Access(event.operation)
        token = state.set(probe)
        try:
            verify_scope()
            if not expected or expected != probe.scope_version:
                raise HTTPException(403, "数据授权已变化，请重新发起导出")
            if event.approval:
                with connect() as conn:
                    approval = conn.execute("""SELECT max_rows,expires_at,approved_by,reference FROM export_approvals
                        WHERE user_id=? AND operation=? AND object_id=? AND expires_at>?""",
                        (actor["id"], event.operation, event.object_id, db.now_text())).fetchone()
                if not approval or dict(approval) != event.approval:
                    raise HTTPException(403, "临时导出审批已失效")
        finally:
            state.reset(token)

    try:
        return AuditedDownload(path, filename, recheck)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
