"""Durable queue for source ingestion, account-change calculation and workbook export."""
from __future__ import annotations

import json
import logging
import os
import shutil
import sqlite3
import tempfile
import threading
import time
from dataclasses import asdict
from pathlib import Path

from fastapi import HTTPException

from . import account_change_audit as audit, account_change_export, data_access, db
from .work_order_audit import copy_upload

log = logging.getLogger(__name__)
SCHEMA = """
CREATE TABLE IF NOT EXISTS account_change_jobs(
    id INTEGER PRIMARY KEY, kind TEXT NOT NULL, job_key TEXT NOT NULL, payload TEXT NOT NULL,
    filename TEXT NOT NULL, file_key TEXT NOT NULL, created_by INTEGER NOT NULL, ip TEXT,
    status TEXT NOT NULL, stage TEXT NOT NULL, created_at TEXT NOT NULL,
    finished_at TEXT, result TEXT, error TEXT, dismissed_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS ac_jobs_active ON account_change_jobs(kind,job_key)
    WHERE status IN ('queued','running');
CREATE INDEX IF NOT EXISTS ac_jobs_status ON account_change_jobs(status,id);
"""


def directory(platform):
    path = platform.parent / "account-change-jobs"
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def public(row):
    return {"id": row["id"],"kind":row["kind"],"filename":row["filename"],"status":row["status"],
            "stage":row["stage"],"created_at":row["created_at"],"finished_at":row["finished_at"],
            "error":row["error"],"result":json.loads(row["result"]) if row["result"] else None}


def enqueue(kind, payload, job_key, user, ip, filename="", file_key=""):
    with db.connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        active = conn.execute("""SELECT * FROM account_change_jobs WHERE kind=? AND job_key=?
                              AND status IN ('queued','running')""", (kind,job_key)).fetchone()
        if active:
            return public(active), False
        job = conn.execute("""INSERT INTO account_change_jobs(kind,job_key,payload,filename,file_key,created_by,ip,
                            status,stage,created_at) VALUES(?,?,?,?,?,?,?,'queued','等待处理',?)""",
                           (kind,job_key,audit.dump(payload),filename,file_key,user["id"],ip,db.now_text())).lastrowid
        db.audit(conn,user=user,action=f"account_change.{kind}.enqueue",object_type="account_change_job",
                 object_id=job,ip_address=ip,summary="已发起专项稽核任务")
        return public(conn.execute("SELECT * FROM account_change_jobs WHERE id=?",(job,)).fetchone()), True


def upload(stream, filename, params, user, ip):
    name = Path(filename.replace("\\","/")).name
    suffix = Path(name).suffix.lower()
    if suffix not in {".xls",".xlsx",".csv"}:
        raise HTTPException(422,"仅支持 XLS、XLSX 或 CSV")
    keep = False
    with tempfile.NamedTemporaryFile(dir=directory(db.DB_PATH),prefix="source-",suffix=suffix,delete=False) as file:
        path = Path(file.name)
        try:
            checksum = copy_upload(stream,file)
            file.flush()
            os.fsync(file.fileno())
            payload = {"params":params,"checksum":checksum}
            result,keep = enqueue("upload",payload,audit.digest(payload),user,ip,name,path.name)
            return result
        finally:
            if not keep:
                path.unlink(missing_ok=True)


def run(params, user, ip):
    with audit.connect() as conn:
        spec = audit.manifest(conn,params,db.DB_PATH)
        combo = audit.digest(spec)
        existing = conn.execute("SELECT * FROM ac_result WHERE combo=? AND archived_at IS NULL ORDER BY id DESC LIMIT 1",
                                (combo,)).fetchone()
        if existing:
            return {"result":audit._public_result(existing,True),"job":None}
    job,_ = enqueue("run",spec,combo,user,ip)
    return {"result":None,"job":job}


def request_export(params, user, ip):
    scope = audit.user_scope(user)
    account_change_export.verify_kind(scope,params["kind"])
    with audit.connect() as conn:
        audit.result_row(conn,params["result_id"],scope)
    audit.selector(params["metric"])
    payload = {"params":params,"scope":asdict(scope),"role":user["role"]}
    key = audit.digest({"owner":user["id"],**payload})
    job,_ = enqueue("export",payload,key,user,ip)
    return job


def _visible_jobs(user):
    condition = "(kind='export' AND created_by=?)"
    if user["role"] == "admin":
        condition += " OR kind IN ('upload','run')"
    return f"dismissed_at IS NULL AND ({condition})"


def list_jobs(user):
    with db.connection() as conn:
        rows = conn.execute(f"""SELECT * FROM account_change_jobs WHERE {_visible_jobs(user)}
            ORDER BY status IN ('queued','running') DESC,id DESC LIMIT 30""",(user["id"],))
        return [public(row) for row in rows]


def dismiss_jobs(user, ip, job_id=None):
    conditions = _visible_jobs(user)
    args = [user["id"]]
    if job_id is not None:
        conditions += " AND id=?"
        args.append(job_id)
    with db.connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if job_id is not None:
            job = conn.execute(f"SELECT status FROM account_change_jobs WHERE {conditions}", args).fetchone()
            if job is None:
                raise HTTPException(404, "未找到可删除的后台任务")
            if job["status"] not in {"succeeded", "failed"}:
                raise HTTPException(409, "任务正在等待或执行，结束后才能删除")
        dismissed = conn.execute(f"""UPDATE account_change_jobs SET dismissed_at=?
            WHERE {conditions} AND status IN ('succeeded','failed') RETURNING id,kind""",
            (db.now_text(), *args)).fetchall()
        if dismissed:
            db.audit(conn, user=user, action="account_change.jobs.dismiss", object_type="account_change_job",
                     object_id=job_id, ip_address=ip, summary=f"从后台任务移除 {len(dismissed)} 条已结束记录")
    for row in dismissed:
        if row["kind"] == "export":
            try:
                (directory(db.DB_PATH) / f"export-{row['id']}.xlsx").unlink(missing_ok=True)
            except OSError:
                log.exception("Unable to remove dismissed account-change export id=%s", row["id"])
    return {"removed": len(dismissed)}


def _scope_matches(scope, payload, user):
    return user["role"] == payload["role"] and audit.dump(asdict(scope)) == audit.dump(payload["scope"])


def deliver(job_id, user):
    scope = audit.user_scope(user)
    with db.connection() as conn:
        job = conn.execute("""SELECT * FROM account_change_jobs WHERE id=? AND created_by=? AND kind='export'
                           AND status='succeeded' AND dismissed_at IS NULL""",(job_id,user["id"])).fetchone()
    if not job:
        raise HTTPException(404,"未找到当前账号的可下载结果")
    payload = json.loads(job["payload"])
    if not _scope_matches(scope,payload,user):
        raise HTTPException(403,"导出后权限已变化，请重新发起导出")
    with audit.connect() as conn:
        audit.result_row(conn,payload["params"]["result_id"],scope)
    original = directory(db.DB_PATH)/f"export-{job_id}.xlsx"
    if not original.is_file():
        raise HTTPException(404,"导出文件已过期，请重新发起导出")
    count = json.loads(job["result"])["rows"]
    data_access.check_export_rows(count,data_access.export_limit(user))
    data_access.returned(count)
    with tempfile.NamedTemporaryFile(dir=data_access.private_dir(),prefix="delivery-account-change-",
                                     suffix=".xlsx",delete=False) as file:
        delivery = Path(file.name)
    try:
        delivery.unlink()
        try:
            os.link(original,delivery)
        except OSError:
            shutil.copyfile(original,delivery)
    except FileNotFoundError:
        delivery.unlink(missing_ok=True)
        raise HTTPException(404,"导出文件已过期，请重新发起导出") from None

    def recheck():
        current = audit.user_scope(user)
        if not _scope_matches(current,payload,user):
            raise HTTPException(403,"导出后权限已变化")
        with db.connection() as conn:
            if not conn.execute("SELECT 1 FROM account_change_jobs WHERE id=? AND dismissed_at IS NULL",
                                (job_id,)).fetchone():
                raise HTTPException(404, "导出文件已删除，请重新发起导出")
        with audit.connect() as conn:
            audit.result_row(conn,payload["params"]["result_id"],current)

    return data_access.download(delivery,f"账号变动异常稽核-{payload['params']['result_id']}.xlsx",recheck)


class Worker:
    def __init__(self, platform):
        self.platform = platform
        self.stopped = threading.Event()
        with db.connection(path=platform) as conn:
            conn.executescript(SCHEMA)
            conn.execute("BEGIN IMMEDIATE")
            if "dismissed_at" not in {column["name"] for column in conn.execute("PRAGMA table_info(account_change_jobs)")}:
                conn.execute("ALTER TABLE account_change_jobs ADD COLUMN dismissed_at TEXT")
            left = conn.execute("SELECT file_key FROM account_change_jobs WHERE kind='upload' AND status IN ('succeeded','failed')")
            for job in left:
                if job["file_key"]:
                    (directory(platform)/job["file_key"]).unlink(missing_ok=True)
        self.thread = threading.Thread(target=self.loop,name="account-change-audit",daemon=True)
        self.thread.start()

    def close(self):
        self.stopped.set()
        self.thread.join(timeout=2)

    def update(self, job, status, stage, result=None, error=None):
        with db.connection(path=self.platform) as conn:
            conn.execute("""UPDATE account_change_jobs SET status=?,stage=?,result=?,error=?,finished_at=?
                         WHERE id=?""",(status,stage,audit.dump(result) if result is not None else None,error,
                                        db.now_text() if status in {"succeeded","failed"} else None,job["id"]))

    def loop(self):
        prune_at = 0
        while not self.stopped.wait(.6):
            try:
                if time.time()-prune_at > 3600:
                    prune_at = time.time()
                    for file in directory(self.platform).glob("export-*.xlsx"):
                        if prune_at-file.stat().st_mtime > 86400:
                            file.unlink(missing_ok=True)
                with db.connection(path=self.platform) as conn:
                    waiting = conn.execute("SELECT 1 FROM account_change_jobs WHERE status IN ('queued','running') LIMIT 1").fetchone()
                if waiting:
                    self.run_one()
            except Exception:
                log.exception("Account-change worker loop failed")
                self.stopped.wait(2)

    def run_one(self):
        # Both large audit workers use the existing lease, keeping memory bounded.
        with sqlite3.connect(self.platform.with_name("work-order-worker-lock.db"),timeout=.1) as lease:
            try:
                lease.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError as exc:
                if exc.sqlite_errorcode == sqlite3.SQLITE_BUSY:
                    return
                raise
            with db.connection(path=self.platform) as conn:
                job = conn.execute("""SELECT * FROM account_change_jobs WHERE status IN ('queued','running')
                                   ORDER BY id LIMIT 1""").fetchone()
            if job:
                self.process(job)

    def process(self, job):
        file = directory(self.platform)/job["file_key"] if job["file_key"] else None
        temp = directory(self.platform)/f"export-{job['id']}.tmp"
        output = temp.with_suffix(".xlsx")
        try:
            payload = json.loads(job["payload"])
            with db.connection(path=self.platform) as conn:
                row = conn.execute("SELECT id,role,city,department_id,status FROM users WHERE id=?",(job["created_by"],)).fetchone()
                if not row or row["status"] != "active":
                    raise HTTPException(403,"提交账号已停用")
                user = dict(row)
                scope = audit.authority(conn,user)
            progress = lambda stage: self.update(job,"running",stage)
            progress("准备数据")
            if job["kind"] in {"upload","run"} and user["role"] != "admin":
                raise HTTPException(403,"提交人已失去管理员权限")
            if job["kind"] == "upload":
                if not file or not file.is_file():
                    raise HTTPException(422,"待处理文件已不存在，请重新上传")
                progress("读取并检查工作表")
                result = audit.import_source(file,job["filename"],payload["checksum"],payload["params"],user,self.platform)
            elif job["kind"] == "run":
                result = audit.calculate(payload,user,self.platform,job["id"],progress)
            else:
                if not _scope_matches(scope,payload,user):
                    raise HTTPException(403,"授权已变化，请重新发起导出")
                count = account_change_export.make_file(payload["params"],user,scope,temp,self.platform,progress)
                os.replace(temp,output)
                result = {"rows":count,"download":True}
        except HTTPException as exc:
            self.update(job,"failed","未完成",error=exc.detail)
        except Exception:
            log.exception("Account-change job failed id=%s",job["id"])
            self.update(job,"failed","未完成",error="处理失败，请核对导入记录或联系管理员")
        else:
            self.update(job,"succeeded","已完成",result=result)
        finally:
            if file:
                file.unlink(missing_ok=True)
            temp.unlink(missing_ok=True)
