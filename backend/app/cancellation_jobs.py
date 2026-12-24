"""Durable, single-worker import queue for cancellation audit snapshots."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import sqlite3
import tempfile
import threading
from pathlib import Path

from fastapi import HTTPException

from . import cancellation_audit as audit, cancellation_import as importer, db

log = logging.getLogger(__name__)


def _directory(platform_path):
    return platform_path.with_name("cancellation-import-jobs")


def _public(row):
    return {k: row[k] for k in ("id", "filename", "status", "stage", "created_at", "finished_at", "error", "bytes")} | {
        "metadata": json.loads(row["metadata"]) if row["metadata"] else None}


def jobs(user):
    if user["role"] != "admin":
        raise HTTPException(403, "只有管理员可查看撤单稽核导入任务")
    with db.connection(path=audit.db_path()) as conn:
        return [_public(r) for r in conn.execute("SELECT * FROM cancellation_runs ORDER BY id DESC LIMIT 30")]


def enqueue(stream, filename, user):
    if user["role"] != "admin":
        raise HTTPException(403, "只有管理员可导入撤单稽核数据")
    label = Path(filename.replace("\\", "/")).name[:240]
    suffix = Path(label).suffix.lower()
    if suffix not in {".xls", ".xlsx"}:
        raise HTTPException(422, "请选择 .xls 或 .xlsx 工作簿")
    directory = _directory(db.DB_PATH)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix="cancel-", suffix=suffix, dir=directory)
    path = Path(temp)
    keep = False
    try:
        digest = hashlib.sha256()
        size = 0
        with os.fdopen(fd, "wb") as target:
            while chunk := stream.read(1024*1024):
                size += len(chunk)
                if size > audit.MAX_UPLOAD_BYTES:
                    raise HTTPException(413, f"文件超过撤单稽核 {audit.MAX_UPLOAD_BYTES//1024**2}MB 上传上限")
                digest.update(chunk)
                target.write(chunk)
            target.flush()
            os.fsync(target.fileno())
        if not size:
            raise HTTPException(422, "文件为空")
        checksum = digest.hexdigest()
        with db.connection(path=audit.db_path()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            duplicate = conn.execute("SELECT * FROM cancellation_runs WHERE digest=? AND status IN ('queued','running','succeeded')", (checksum,)).fetchone()
            if duplicate:
                return _public(duplicate) | {"duplicate_file": True}
            job = conn.execute("""INSERT INTO cancellation_runs(filename,digest,file_key,created_by,created_at,status,stage,bytes)
                VALUES(?,?,?,?,?,'queued','queued',?)""", (label, checksum, path.name, user["id"], db.now_text(), size)).lastrowid
            row = conn.execute("SELECT * FROM cancellation_runs WHERE id=?", (job,)).fetchone()
        keep = True
        return _public(row)
    finally:
        if not keep:
            path.unlink(missing_ok=True)


def process(platform_path, job):
    path = _directory(platform_path)/job["file_key"]
    run = job["id"]
    target = audit.db_path(platform_path)
    try:
        with db.connection(path=platform_path) as conn:
            owner = conn.execute("SELECT id FROM users WHERE id=? AND role='admin' AND status='active'", (job["created_by"],)).fetchone()
        if not owner:
            raise HTTPException(403, "提交账号已停用或失去导入权限")
        if not path.is_file():
            raise HTTPException(422, "暂存文件不存在，请重新上传")
        with db.connection(path=target) as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM cancellation_orders WHERE run_id=?", (run,))
            metadata = importer.inspect(path, lambda row,sheet,i: audit.insert_order(conn,run,row,sheet,i))
            metadata["months"] = [dict(r) for r in conn.execute("SELECT month,COUNT(*) count FROM cancellation_orders WHERE run_id=? GROUP BY month ORDER BY month", (run,))]
            metadata["distinct_numbers"] = conn.execute("SELECT COUNT(DISTINCT number) FROM cancellation_orders WHERE run_id=? AND number<>''", (run,)).fetchone()[0]
            metadata["maximum_number_frequency"] = conn.execute("SELECT COALESCE(MAX(n),0) FROM (SELECT COUNT(*) n FROM cancellation_orders WHERE run_id=? AND number<>'' GROUP BY number)", (run,)).fetchone()[0]
            for month in metadata["months"]:
                audit.publish_report(conn, run, month["month"])
            with db.connection(path=platform_path) as platform:
                if not platform.execute("SELECT 1 FROM users WHERE id=? AND role='admin' AND status='active'", (job["created_by"],)).fetchone():
                    raise HTTPException(403, "处理期间提交账号失去导入权限，批次未发布")
            conn.execute("UPDATE cancellation_runs SET status='succeeded',stage='succeeded',finished_at=?,metadata=?,error=NULL WHERE id=?",
                         (db.now_text(), audit.dump(metadata), run))
    except HTTPException as exc:
        with db.connection(path=target) as conn:
            conn.execute("UPDATE cancellation_runs SET status='failed',stage='failed',finished_at=?,error=? WHERE id=?",
                         (db.now_text(), str(exc.detail), run))
    except Exception:
        log.exception("Cancellation import %s failed", run)
        with db.connection(path=target) as conn:
            conn.execute("UPDATE cancellation_runs SET status='failed',stage='failed',finished_at=?,error=? WHERE id=?",
                         (db.now_text(), "工作簿无法读取或导入处理失败，请核对文件格式后重试", run))
    finally:
        path.unlink(missing_ok=True)


class Worker:
    def __init__(self, platform_path):
        self.path = platform_path
        self.stop = threading.Event()
        audit.initialize(platform_path)
        with db.connection(path=audit.db_path(platform_path)) as conn:
            for row in conn.execute("SELECT file_key FROM cancellation_runs WHERE status IN ('succeeded','failed')"):
                (_directory(platform_path)/row["file_key"]).unlink(missing_ok=True)
        self.thread = threading.Thread(target=self._run, name="cancellation-audit-import", daemon=True)
        self.thread.start()

    def close(self):
        self.stop.set()
        self.thread.join(timeout=2)

    def _run(self):
        while not self.stop.wait(0.7):
            try:
                with db.connection(path=audit.db_path(self.path)) as conn:
                    waiting = conn.execute("SELECT 1 FROM cancellation_runs WHERE status IN ('queued','running') LIMIT 1").fetchone()
                if waiting:
                    self._run_one()
            except Exception:
                log.exception("Cancellation import worker could not process queue")
                self.stop.wait(2)

    def _run_one(self):
        lease = sqlite3.connect(self.path.with_name("cancellation-worker-lock.db"), timeout=0)
        try:
            try:
                lease.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError as exc:
                if getattr(exc, "sqlite_errorcode", None) == sqlite3.SQLITE_BUSY:
                    return
                raise
            with db.connection(path=audit.db_path(self.path)) as conn:
                job = conn.execute("SELECT * FROM cancellation_runs WHERE status IN ('queued','running') ORDER BY id LIMIT 1").fetchone()
                if not job:
                    return
                conn.execute("UPDATE cancellation_runs SET status='running',stage='reading' WHERE id=?", (job["id"],))
            process(self.path, job)
        finally:
            lease.close()
