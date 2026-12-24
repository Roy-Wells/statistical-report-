"""Durable single-worker queue for uploads that outlive the HTTP request."""
from __future__ import annotations

import json
import logging
import os
import sqlite3
import tempfile
import threading
from pathlib import Path

from fastapi import HTTPException

from . import db, work_order_audit as work_orders

log=logging.getLogger(__name__)

SCHEMA="""
CREATE TABLE IF NOT EXISTS work_order_import_jobs (
    id INTEGER PRIMARY KEY,
    filename TEXT NOT NULL, file_key TEXT NOT NULL, digest TEXT NOT NULL, claimed TEXT NOT NULL,
    created_by INTEGER NOT NULL, ip TEXT, created_at TEXT NOT NULL, finished_at TEXT,
    status TEXT NOT NULL, stage TEXT NOT NULL, result TEXT, error TEXT
);
CREATE INDEX IF NOT EXISTS work_order_jobs_status ON work_order_import_jobs(status,id);
CREATE UNIQUE INDEX IF NOT EXISTS work_order_jobs_active_file
    ON work_order_import_jobs(digest,claimed) WHERE status IN ('queued','running');
"""


def _job_dir(path):
    return path.parent/"work-order-import-jobs"


def _public(row):
    return {"id":row["id"],"filename":row["filename"],"status":row["status"],"stage":row["stage"],
            "created_at":row["created_at"],"finished_at":row["finished_at"],"error":row["error"],
            "result":work_orders.present_import_metadata(json.loads(row["result"])) if row["result"] else None}


def list_jobs():
    with db.connection() as conn:
        rows=conn.execute("""SELECT * FROM work_order_import_jobs
                            ORDER BY status IN ('queued','running') DESC,id DESC LIMIT 30""")
        return [_public(row) for row in rows]


def enqueue(stream, filename, user, start, end, ip):
    name,suffix,claimed=work_orders.upload_parameters(filename,start,end)
    claim=work_orders.dump(claimed)
    directory=_job_dir(db.DB_PATH)
    directory.mkdir(mode=0o700,parents=True,exist_ok=True)
    keep=False
    with tempfile.NamedTemporaryFile(dir=directory,prefix="job-",suffix=suffix,delete=False) as destination:
        path=Path(destination.name)
        try:
            digest=work_orders.copy_upload(stream,destination)
            destination.flush()
            os.fsync(destination.fileno())
            with db.connection() as conn:
                conn.execute("BEGIN IMMEDIATE")
                active=conn.execute("""SELECT * FROM work_order_import_jobs WHERE digest=? AND claimed=?
                                       AND status IN ('queued','running')""",(digest,claim)).fetchone()
                if active:
                    return _public(active)
                job_id=conn.execute("""INSERT INTO work_order_import_jobs
                    (filename,file_key,digest,claimed,created_by,ip,created_at,status,stage)
                    VALUES (?,?,?,?,?,?,?,'queued','queued')""",
                    (name,path.name,digest,claim,user["id"],ip,db.now_text())).lastrowid
                result=_public(conn.execute("SELECT * FROM work_order_import_jobs WHERE id=?",(job_id,)).fetchone())
            keep=True
            return result
        finally:
            if not keep:
                path.unlink(missing_ok=True)


def _update(path, job_id, *, status, stage, result=None, error=None):
    finished=db.now_text() if status in ('succeeded','failed') else None
    with db.connection(path=path) as conn:
        conn.execute("""UPDATE work_order_import_jobs SET status=?,stage=?,result=?,error=?,finished_at=?
                        WHERE id=?""",(status,stage,work_orders.dump(result) if result is not None else None,
                                        error,finished,job_id))


def _process(path, job):
    file=_job_dir(path)/job["file_key"]
    job_id=job["id"]
    try:
        with db.connection(path=path) as conn:
            owner=conn.execute("SELECT id,department_id FROM users WHERE id=? AND role='admin' AND status='active'",
                               (job["created_by"],)).fetchone()
        if not owner:
            raise HTTPException(403,"提交账号已停用或失去导入权限")
        if not file.is_file():
            raise HTTPException(422,"待处理文件不存在，请重新上传")

        def progress(stage):
            _update(path,job_id,status="running",stage=stage)

        result=work_orders._import_path(file,job["filename"],job["digest"],dict(owner),json.loads(job["claimed"]),job["ip"],
                                        platform_path=path,progress=progress)
    except HTTPException as exc:
        _update(path,job_id,status="failed",stage="failed",error=str(exc.detail))
    except Exception:
        log.exception("Work-order import job %s failed",job_id)
        _update(path,job_id,status="failed",stage="failed",error="导入处理异常，请查看导入记录或联系管理员。")
    else:
        _update(path,job_id,status="succeeded",stage="succeeded",result=result)
    file.unlink(missing_ok=True)


class ImportWorker:
    def __init__(self, path):
        self.path=path
        self.stop=threading.Event()
        with db.connection(path=path) as conn:
            conn.executescript(SCHEMA)
            finished=conn.execute("SELECT file_key FROM work_order_import_jobs WHERE status IN ('succeeded','failed')")
            for row in finished:
                (_job_dir(path)/row["file_key"]).unlink(missing_ok=True)
        self.thread=threading.Thread(target=self._run,name="work-order-import",daemon=True)
        self.thread.start()

    def close(self):
        self.stop.set()
        self.thread.join(timeout=2)

    def _run(self):
        while not self.stop.wait(0.5):
            try:
                with db.connection(path=self.path) as conn:
                    waiting=conn.execute("SELECT 1 FROM work_order_import_jobs WHERE status IN ('queued','running') LIMIT 1").fetchone()
                if waiting:
                    self._run_one()
            except Exception:
                log.exception("Work-order import worker could not process the queue")
                self.stop.wait(2)

    def _run_one(self):
        # The lock lives in its own file, so competing service processes cannot both run a job.
        lease=sqlite3.connect(self.path.with_name("work-order-worker-lock.db"),timeout=0)
        try:
            try:
                lease.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError as exc:
                if getattr(exc,"sqlite_errorcode",None)==sqlite3.SQLITE_BUSY:
                    return
                raise
            with db.connection(path=self.path) as conn:
                job=conn.execute("""SELECT * FROM work_order_import_jobs WHERE status IN ('queued','running')
                                   ORDER BY id LIMIT 1""").fetchone()
                if not job:
                    return
                conn.execute("UPDATE work_order_import_jobs SET status='running',stage='reading' WHERE id=?",(job["id"],))
            # A running row here belongs to an interrupted worker. Its file digest makes retry idempotent.
            _process(self.path,job)
        finally:
            lease.close()
