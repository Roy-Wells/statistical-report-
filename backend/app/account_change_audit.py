"""Account-change snapshots, persisted audit results and permission-scoped queries."""
from __future__ import annotations

import csv
import hashlib
import json
import re
from contextlib import contextmanager
from dataclasses import asdict
from datetime import date, datetime, time
from functools import lru_cache
from pathlib import Path
from zipfile import BadZipFile

import xlrd
from fastapi import HTTPException

from . import data_access, db
from .account_change_input import (
    CHANGES, KINDS, ROOMS, UNKNOWN_COUNTY, identifier, inspect_input, ipv4,
)
from .data_scope import RowScope, table_scope
from .payroll_service import JIANGXI_CITIES
from .work_order_import import city_name, civil_time, key, text

PHYSICAL = db.ACCOUNT_CHANGE_REGISTRY
FIELDS = {"地市": "city", "区县": "county"}
RULE_VERSION = "1.1"
RULES = {"offline": "疑似线下移机", "drift": "疑似账号漂移",
         "crosssn": "不同地市使用同一SN登陆（需重点核查）", "lost": "疑似终端遗失"}
REGIONAL = {"offline", "drift"}
LEVELS = ("跨地市", "同市跨区县", "同市同区县")
MATCHES = {"matched": "已匹配", "missing": "IP为空或格式无效",
           "unmatched": "未匹配机房", "conflict": "同一IP对应多个机房"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS ac_schema(version TEXT PRIMARY KEY, applied_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ac_source(
  id INTEGER PRIMARY KEY, kind TEXT NOT NULL, month TEXT NOT NULL, snapshot TEXT NOT NULL,
  before_date TEXT NOT NULL, after_date TEXT NOT NULL, digest TEXT NOT NULL, filename TEXT NOT NULL,
  created_by INTEGER NOT NULL, created_at TEXT NOT NULL, meta TEXT NOT NULL,
  UNIQUE(kind,month,snapshot,before_date,after_date,digest)
);
CREATE UNIQUE INDEX IF NOT EXISTS ac_changes_month ON ac_source(month) WHERE kind='changes';
CREATE TABLE IF NOT EXISTS ac_row(
  id INTEGER PRIMARY KEY, source_id INTEGER NOT NULL REFERENCES ac_source(id), digest TEXT NOT NULL,
  account TEXT NOT NULL, city TEXT NOT NULL, county TEXT NOT NULL,
  ip TEXT NOT NULL, room TEXT NOT NULL, after_sn TEXT NOT NULL, raw TEXT NOT NULL,
  issues TEXT NOT NULL, valid INTEGER NOT NULL, UNIQUE(source_id,digest)
);
CREATE INDEX IF NOT EXISTS ac_row_ip ON ac_row(source_id,ip);
CREATE TABLE IF NOT EXISTS ac_line(
  row_id INTEGER NOT NULL REFERENCES ac_row(id), sheet TEXT NOT NULL, line INTEGER NOT NULL,
  PRIMARY KEY(row_id,sheet,line)
);
CREATE TABLE IF NOT EXISTS ac_review(
  change_id INTEGER NOT NULL REFERENCES ac_row(id), before_id INTEGER NOT NULL REFERENCES ac_source(id),
  after_id INTEGER NOT NULL REFERENCES ac_source(id), decision TEXT NOT NULL, reason TEXT NOT NULL,
  reviewed_at TEXT NOT NULL, reviewer INTEGER NOT NULL, PRIMARY KEY(change_id,before_id,after_id)
);
CREATE TABLE IF NOT EXISTS ac_result(
  id INTEGER PRIMARY KEY, combo TEXT NOT NULL, job_id INTEGER NOT NULL UNIQUE,
  manifest TEXT NOT NULL, created_at TEXT NOT NULL, created_by INTEGER NOT NULL, archived_at TEXT
);
CREATE INDEX IF NOT EXISTS ac_result_combo ON ac_result(combo,id);
CREATE TABLE IF NOT EXISTS ac_case(
  result_id INTEGER NOT NULL REFERENCES ac_result(id), row_id INTEGER NOT NULL REFERENCES ac_row(id),
  account TEXT NOT NULL, city TEXT NOT NULL, county TEXT NOT NULL, level INTEGER,
  room_before TEXT NOT NULL, room_after TEXT NOT NULL, match_before TEXT NOT NULL, match_after TEXT NOT NULL,
  before_room_id INTEGER, after_room_id INTEGER, room_decision TEXT NOT NULL, review TEXT NOT NULL,
  PRIMARY KEY(result_id,row_id)
);
CREATE INDEX IF NOT EXISTS ac_case_scope ON ac_case(result_id,city,county,account);
CREATE INDEX IF NOT EXISTS ac_case_account ON ac_case(result_id,account);
CREATE TABLE IF NOT EXISTS ac_hit(
  result_id INTEGER NOT NULL, row_id INTEGER NOT NULL, rule TEXT NOT NULL, detail TEXT NOT NULL,
  PRIMARY KEY(result_id,row_id,rule), FOREIGN KEY(result_id,row_id) REFERENCES ac_case(result_id,row_id)
);
CREATE INDEX IF NOT EXISTS ac_hit_rule ON ac_hit(result_id,rule,row_id);
CREATE TABLE IF NOT EXISTS ac_quality(
  result_id INTEGER NOT NULL, row_id INTEGER NOT NULL, kind TEXT NOT NULL, reason TEXT NOT NULL,
  PRIMARY KEY(result_id,row_id,kind,reason)
);
CREATE TABLE IF NOT EXISTS ac_order(
  result_id INTEGER NOT NULL, order_id INTEGER NOT NULL, account TEXT NOT NULL, city TEXT NOT NULL,
  county TEXT NOT NULL, kind TEXT NOT NULL, eligible INTEGER NOT NULL, raw TEXT NOT NULL,
  PRIMARY KEY(result_id,order_id)
);
CREATE INDEX IF NOT EXISTS ac_order_match ON ac_order(result_id,account,city,kind,eligible);
CREATE TABLE IF NOT EXISTS ac_sn_member(
  result_id INTEGER NOT NULL, sn TEXT NOT NULL, row_id INTEGER NOT NULL, account TEXT NOT NULL, city TEXT NOT NULL,
  PRIMARY KEY(result_id,sn,row_id)
);
CREATE TABLE IF NOT EXISTS ac_summary(
  result_id INTEGER NOT NULL, city TEXT NOT NULL, county TEXT NOT NULL,
  data TEXT NOT NULL, PRIMARY KEY(result_id,city,county)
);
"""


def dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def digest(value):
    return hashlib.sha256(dump(value).encode()).hexdigest()


def terminal_id(value):
    normalized = identifier(value)
    return "" if normalized.casefold() in {"0", "null", "none", "n/a", "无"} else normalized


def audit_path(platform=None):
    return (platform or db.DB_PATH).with_name("account-change-audit.db")


@contextmanager
def connect(platform=None):
    with db.connection(path=audit_path(platform)) as conn:
        yield conn


def initialize():
    with connect() as conn:
        conn.executescript(SCHEMA)
        conn.execute("INSERT OR IGNORE INTO ac_schema VALUES(?,?)", ("1", db.now_text()))
    with db.connection() as conn:
        conn.execute("""CREATE VIEW IF NOT EXISTS account_change_audit_registry AS
                     SELECT CAST(NULL AS TEXT) AS city, CAST(NULL AS TEXT) AS county WHERE 0""")
        now = db.now_text()
        conn.execute("""INSERT INTO data_tables(name,source_file,physical_table,column_count,status,created_at,updated_at)
                     SELECT ?,?,?,2,'ready',?,? WHERE NOT EXISTS
                     (SELECT 1 FROM data_tables WHERE physical_table=?)""",
                     ("账号变动异常稽核数据", "专项稽核权限入口", PHYSICAL, now, now, PHYSICAL))
        table = conn.execute("SELECT id FROM data_tables WHERE physical_table=?", (PHYSICAL,)).fetchone()[0]
        for index, (display, field) in enumerate(FIELDS.items()):
            conn.execute("""INSERT INTO table_fields(table_id,display_name,original_name,internal_name,data_type,ordinal)
                         SELECT ?,?,?,?,'text',? WHERE NOT EXISTS
                         (SELECT 1 FROM table_fields WHERE table_id=? AND internal_name=?)""",
                         (table, display, display, field, index, table, field))


def authority(conn, user):
    if user["role"] == "admin":
        return RowScope("admin")
    if user["role"] == "city_uploader":
        if user.get("city") in JIANGXI_CITIES:
            return RowScope("restricted", "地市", (user["city"],))
        raise HTTPException(403, "账号缺少有效的地市绑定")
    table = conn.execute("SELECT * FROM data_tables WHERE physical_table=? AND deleted_at IS NULL",
                         (PHYSICAL,)).fetchone()
    if not table:
        raise HTTPException(403, "无账号变动异常稽核权限")
    return table_scope(conn, table, user, FIELDS)


def can_access(conn, user):
    try:
        authority(conn, user)
        return True
    except HTTPException:
        return False


def user_scope(user):
    with db.connection() as conn:
        scope = authority(conn, user)
    data_access.set_scope(asdict(scope), {"mode": scope.mode, "cities": scope.cities, "counties": scope.counties})
    return scope


def clauses(scope, city="", county="", alias=""):
    filters, params = scope.conditions(FIELDS, alias)
    for field, value in (("city", city), ("county", county)):
        if value:
            filters.append(f"{alias}{field}=?")
            params.append(value)
    return " AND ".join(filters) or "1=1", params


def check_month(value):
    if not isinstance(value, str) or not re.fullmatch(r"20\d{2}-(0[1-9]|1[012])", value):
        raise HTTPException(422, "请选择有效的年月")
    return value


def check_day(value):
    try:
        parsed = date.fromisoformat(value)
        if value != parsed.isoformat() or not 2000 <= parsed.year <= 2099:
            raise ValueError
        return value
    except (ValueError, TypeError):
        raise HTTPException(422, "采集时间仅填写日期（YYYY-MM-DD），系统按北京时间00:00处理") from None


def midnight(value):
    return datetime.combine(date.fromisoformat(check_day(value)), time.min)


def months_between(start, end):
    check_month(start)
    check_month(end)
    first, last = date.fromisoformat(start + "-01"), date.fromisoformat(end + "-01")
    span = (last.year - first.year) * 12 + last.month - first.month
    if span < 0:
        raise HTTPException(422, "工单结束月份不能早于起始月份")
    return [f"{first.year+(first.month-1+i)//12:04d}-{(first.month-1+i)%12+1:02d}" for i in range(span+1)]


def input_parameters(kind, month, snapshot, before_date, after_date):
    if kind not in KINDS:
        raise HTTPException(422, "请选择源表类型")
    if kind == "changes":
        check_month(month)
        check_day(before_date)
        check_day(after_date)
        if before_date >= after_date:
            raise HTTPException(422, "变更后采集日期须晚于变更前采集日期")
        return {"kind": kind, "month": month, "snapshot": "",
                "before_date": before_date, "after_date": after_date}
    check_day(snapshot)
    return {"kind": kind, "month": snapshot[:7], "snapshot": snapshot, "before_date": "", "after_date": ""}


def import_source(path, filename, checksum, parameters, user, platform):
    kind = parameters["kind"]
    identity = tuple(parameters[field] for field in ("kind", "month", "snapshot", "before_date", "after_date"))
    with connect(platform) as conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute("""SELECT id,digest,meta FROM ac_source WHERE kind=? AND month=? AND snapshot=?
                                AND before_date=? AND after_date=? AND digest=?""",
                                (*identity, checksum)).fetchone()
        if existing:
            return {"source_id": existing["id"], **json.loads(existing["meta"]), "duplicate": True}
        if kind == "changes" and conn.execute("SELECT 1 FROM ac_source WHERE kind='changes' AND month=?",
                                               (parameters["month"],)).fetchone():
            raise HTTPException(409, "该月已有正式账号变化表，可直接用于稽核")
        source_id = conn.execute("""INSERT INTO ac_source(kind,month,snapshot,before_date,after_date,digest,
                                 filename,created_by,created_at,meta) VALUES(?,?,?,?,?,?,?,?,?,'{}')""",
                                 (*identity, checksum, filename, user["id"], db.now_text())).lastrowid
        read = 0

        def consume(sheet, line, raw):
            nonlocal read
            read += 1
            issues = []
            account = identifier(raw.get("account"))
            city = city_name(raw.get("city"))
            city = city if city in JIANGXI_CITIES else ""
            county = identifier(raw.get("county")) or UNKNOWN_COUNTY
            if kind == "changes":
                if not account or not city:
                    issues.append("账号或变更后地市缺失、无效")
                valid = bool(account and city)
                ip, room = "", ""
            else:
                ip, room = ipv4(raw.get("ip")), identifier(raw.get("room"))
                valid = bool(ip and room)
                if not valid:
                    issues.append("网元IP或机房名称缺失、无效")
            signature = digest(raw)
            inserted = conn.execute("""INSERT OR IGNORE INTO ac_row(source_id,digest,account,city,county,ip,
                                    room,after_sn,raw,issues,valid) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                                    (source_id, signature, account, city, county, ip, room,
                                     terminal_id(raw.get("after_sn")), dump(raw), dump(issues), valid))
            row_id = inserted.lastrowid if inserted.rowcount else conn.execute(
                "SELECT id FROM ac_row WHERE source_id=? AND digest=?", (source_id, signature)).fetchone()[0]
            conn.execute("INSERT INTO ac_line VALUES(?,?,?)", (row_id, sheet, line))

        try:
            sheets = inspect_input(path, kind, consume)
        except (csv.Error, ValueError, OSError, EOFError, KeyError, IndexError, BadZipFile, xlrd.XLRDError) as exc:
            raise HTTPException(422, "无法读取文件，检查格式、编码及表头") from exc
        unique, valid = conn.execute("SELECT COUNT(*),COALESCE(SUM(valid),0) FROM ac_row WHERE source_id=?",
                                     (source_id,)).fetchone()
        if not valid or any(sheet["status"] == "review" for sheet in sheets):
            names = "、".join(sheet["sheet"][:80] for sheet in sheets if sheet["status"] == "review")
            raise HTTPException(422, f"工作表需核实表头或续表结构：{names}" if names else "文件未找到可用明细")
        meta = {"read": read, "valid": valid, "duplicates": read-unique, "invalid": unique-valid, "sheets": sheets}
        conn.execute("UPDATE ac_source SET meta=? WHERE id=?", (dump(meta), source_id))
    return {"source_id": source_id, **meta}


def raw_versions(conn, start, end, *, schema="main"):
    wanted = months_between(start, end)
    versions = dict(conn.execute(f"SELECT month,revision FROM {schema}.wo_audit_source_revision WHERE month BETWEEN ? AND ?",
                                 (start, end)))
    missing = [month for month in wanted if month not in versions]
    if missing:
        raise HTTPException(422, "缺少可调用的原始工单月份："+"、".join(missing))
    return versions


def manifest(conn, parameters, platform):
    source_ids = {kind: parameters[field] for kind, field in
                  (("changes", "change_id"), ("before", "before_id"), ("after", "after_id"))}
    sources = {}
    for kind, source_id in source_ids.items():
        source = conn.execute("SELECT * FROM ac_source WHERE id=? AND kind=?", (source_id, kind)).fetchone()
        if not source:
            raise HTTPException(422, f"请选择已导入的{KINDS[kind]}")
        sources[kind] = dict(source)
    change, before, after = (sources[kind] for kind in ("changes", "before", "after"))
    if before["snapshot"] != change["before_date"] or after["snapshot"] != change["after_date"]:
        raise HTTPException(422, "前后机房版本的日期须分别对应账号变化表的前后采集日期")
    with db.connection(path=db.work_order_db_path(platform)) as orders:
        versions = raw_versions(orders, parameters["start"], parameters["end"])
    reviews = conn.execute("""SELECT change_id,decision,reason,reviewed_at,reviewer FROM ac_review r
                           JOIN ac_row i ON i.id=r.change_id WHERE i.source_id=?
                           AND r.before_id=? AND r.after_id=? ORDER BY r.change_id""",
                           (change["id"], before["id"], after["id"])).fetchall()
    return {
        **parameters, "month": change["month"], "before_date": change["before_date"],
        "after_date": change["after_date"], "timezone": "Asia/Shanghai",
        "work_versions": versions, "rule": RULE_VERSION,
        "reviews": digest([tuple(r) for r in reviews]),
        "sources": {kind: {k: row[k] for k in ("id", "filename", "snapshot", "digest", "created_at")}
                    for kind, row in sources.items()},
    }


SWAP_TYPES = {tuple(map(key, pair)) for pair in (
    ("有线宽带", "光猫活动换机"), ("有线宽带", "智能网关换机"),
    ("FTTR光猫换机", "FTTR主光猫故障换机"), ("有线宽带", "光猫赔付换机"),
    ("FTTR光猫换机", "FTTR改FTTH"), ("FTTR光猫换机", "FTTR主光猫换新换机"),
    ("有线宽带", "宽带FTTR光猫换机"), ("FTTR光猫换机", "FTTR主光猫赔付换机"),
)}


def _region_level(row, raw):
    before_city = city_name(raw.get("before_city"))
    if before_city not in JIANGXI_CITIES:
        return None
    if before_city != row["city"]:
        return 0
    before_county = identifier(raw.get("before_county"))
    if not before_county or row["county"] == UNKNOWN_COUNTY:
        return None
    return 1 if before_county != row["county"] else 2


def _match_room(conn, source_id, ip):
    if not ip:
        return "missing", "", None
    options = conn.execute("""SELECT MIN(id),room FROM ac_row WHERE source_id=? AND ip=? AND valid=1
                           GROUP BY room LIMIT 2""", (source_id, ip)).fetchall()
    if not options:
        return "unmatched", "", None
    if len(options) > 1:
        return "conflict", "", None
    return "matched", options[0]["room"], options[0][0]


def _create_cases(conn, run, spec):
    args = (spec["before_id"], spec["after_id"], spec["change_id"])
    reviews = {r["change_id"]: dict(r) for r in conn.execute("""SELECT r.change_id,r.decision,r.reason,
                        r.reviewed_at,r.reviewer FROM ac_review r JOIN ac_row i ON i.id=r.change_id
                        WHERE r.before_id=? AND r.after_id=? AND i.source_id=?""", args)}
    match_room = lru_cache(maxsize=32768)(lambda version, ip: _match_room(conn, version, ip))
    for row in conn.execute("SELECT * FROM ac_row WHERE source_id=? ORDER BY id", (spec["change_id"],)):
        row_id = row["id"]
        if not row["valid"]:
            _issue(conn, run, row_id, "quality", "账号或变更后地市缺失、无效")
            continue
        raw = json.loads(row["raw"])
        before_ip, after_ip = ipv4(raw["before_ip"]), ipv4(raw["after_ip"])
        match_before, room_before, before_id = match_room(spec["before_id"], before_ip)
        match_after, room_after, after_id = match_room(spec["after_id"], after_ip)
        review = reviews.get(row_id, {})
        level = _region_level(row, raw)
        if level is None:
            _issue(conn, run, row_id, "quality", "缺少地域字段，无法归类")
        if UNKNOWN_COUNTY == row["county"]:
            _issue(conn, run, row_id, "quality", "变更后区县待核实")
        if match_before != "matched":
            _issue(conn, run, row_id, "room", "变更前：" + MATCHES[match_before])
        if match_after != "matched":
            _issue(conn, run, row_id, "room", "变更后：" + MATCHES[match_after])
        if not (room_before and room_after):
            decision = "unresolved"
        elif key(room_before) == key(room_after):
            decision = "same"
        elif before_ip == after_ip:
            decision = review.get("decision", "review")
            if decision == "review":
                _issue(conn, run, row_id, "room", "同一IP机房名称变化，待核实是更名还是实际变更")
        else:
            decision = "changed"
        conn.execute("INSERT INTO ac_case VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (run, row_id, row["account"], row["city"], row["county"], level, room_before, room_after,
                      match_before, match_after, before_id, after_id, decision, dump(review)))
        if row["after_sn"]:
            conn.execute("INSERT INTO ac_sn_member VALUES(?,?,?,?,?)",
                         (run, row["after_sn"], row_id, row["account"], row["city"]))


def _issue(conn, run, row_id, kind, reason):
    conn.execute("INSERT OR IGNORE INTO ac_quality VALUES(?,?,?,?)", (run, row_id, kind, reason))


def _hit(conn, run, row_id, rule, detail):
    conn.execute("INSERT INTO ac_hit VALUES(?,?,?,?)", (run, row_id, rule, detail))


def _order_kind(raw):
    product, order = key(raw.get("product")), key(raw.get("order_type"))
    if (product, order) in SWAP_TYPES:
        return "swap"
    business = key(raw["business_type"]) if "business_type" in raw else order
    if product in {"移机", "iptv业务"} or (product == "有线宽带" and "移机" in business):
        return "move"
    return ""


def _work_source_map(conn, ids):
    if not ids:
        return {}
    values = {value: [] for value in ids}
    for row in conn.execute(f"""SELECT s.row_id,i.filename,s.sheet,s.source_row AS line
                             FROM orders.wo_audit_source s JOIN orders.wo_audit_import i ON i.id=s.import_id
                             WHERE s.row_id IN ({','.join('?' for _ in ids)}) ORDER BY i.id,s.sheet,s.source_row""", ids):
        values[row["row_id"]].append({k: row[k] for k in ("filename", "sheet", "line")})
    return values


def _project_orders(conn, run, spec):
    start, end = midnight(spec["before_date"]), midnight(spec["after_date"])
    sql = """WITH candidate AS (
        SELECT w.id,w.serial,w.city,w.county,w.month,w.raw,c.row_id AS canonical_id,
            CASE WHEN COALESCE(TRIM(JSON_EXTRACT(w.raw,'$.access_account')),'')
                      IN ('','#单元格错误','-','--') THEN TRIM(JSON_EXTRACT(w.raw,'$.number'))
                 ELSE TRIM(JSON_EXTRACT(w.raw,'$.access_account')) END AS acct
        FROM orders.wo_audit_row w JOIN orders.wo_audit_case c ON c.serial=w.serial
        WHERE w.month BETWEEN ? AND ? AND (w.id=c.row_id OR c.row_id IS NULL)
    ) SELECT * FROM candidate WHERE EXISTS
        (SELECT 1 FROM ac_case a WHERE a.result_id=? AND a.account=candidate.acct)"""
    cursor = conn.execute(sql, (spec["start"], spec["end"], run))
    while batch := cursor.fetchmany(256):
        records = []
        for order in batch:
            raw = json.loads(order["raw"])
            kind = _order_kind(raw)
            if not kind:
                continue
            ended = civil_time(raw.get("ended"))
            when = ended or civil_time(raw.get("archived"))
            timing = bool(when and start < when <= end)
            eligible = bool(timing and order["canonical_id"] and text(raw.get("result")) == "安装成功")
            evidence = {name: raw.get(name, "") for name in ("created", "archived", "ended", "result",
                        "product", "order_type", "business_type", "modem")}
            evidence.update(serial=order["serial"], month=order["month"], city=order["city"], county=order["county"],
                            match_on="接入账号" if identifier(raw.get("access_account")) else "接入号码",
                            time_field="最后一次上门安装结束时间" if ended else "归档时间",
                            used_time=when.isoformat(sep=" ") if when else "", within=timing,
                            disputed=order["canonical_id"] is None, kind=kind)
            records.append((order, evidence, eligible))
        sources = _work_source_map(conn, [order["id"] for order, _, _ in records])
        for order, evidence, eligible in records:
            evidence["sources"] = sources[order["id"]]
            conn.execute("INSERT INTO ac_order VALUES(?,?,?,?,?,?,?,?)",
                         (run, order["id"], order["acct"], order["city"], order["county"],
                          evidence["kind"], eligible, dump(evidence)))


def _calculate_hits(conn, run):
    for case in conn.execute("""SELECT c.*,r.raw FROM ac_case c JOIN ac_row r ON r.id=c.row_id
                             WHERE c.result_id=? ORDER BY c.row_id""", (run,)):
        raw = json.loads(case["raw"])
        account, city, row_id = case["account"], case["city"], case["row_id"]
        if case["room_decision"] == "changed" and case["level"] is not None:
            explain = conn.execute("""SELECT 1 FROM ac_order WHERE result_id=? AND account=? AND city=?
                                     AND kind='move' AND eligible=1 LIMIT 1""", (run, account, city)).fetchone()
            if not explain:
                disputed = conn.execute("""SELECT 1 FROM ac_order WHERE result_id=? AND account=? AND city=?
                    AND kind='move' AND json_extract(raw,'$.disputed')=1 AND json_extract(raw,'$.within')=1
                    AND json_extract(raw,'$.result')='安装成功' LIMIT 1""", (run, account, city)).fetchone()
                if disputed:
                    _issue(conn, run, row_id, "quality", "存在待核实的移机工单来源冲突")
                else:
                    _hit(conn, run, row_id, "offline", "机房名称变化，期间未找到变更后地市的合格成功移机工单")
        before_sn, after_sn = terminal_id(raw["before_sn"]), terminal_id(raw["after_sn"])
        if not (before_sn and after_sn):
            _issue(conn, run, row_id, "quality", "前后SN缺失或无效，终端比对待核实")
        elif before_sn != after_sn:
            qualifying = conn.execute("""SELECT raw FROM ac_order WHERE result_id=? AND account=? AND city=?
                                        AND kind='swap' AND eligible=1""", (run, account, city))
            numbers = {terminal_id(json.loads(row["raw"]).get("modem")) for row in qualifying} - {""}
            if numbers and after_sn not in numbers:
                disputed = conn.execute("""SELECT 1 FROM ac_order WHERE result_id=? AND account=? AND city=?
                    AND kind='swap' AND json_extract(raw,'$.disputed')=1 AND json_extract(raw,'$.within')=1
                    AND json_extract(raw,'$.result')='安装成功' LIMIT 1""", (run, account, city)).fetchone()
                if disputed:
                    _issue(conn, run, row_id, "quality", "存在待核实的换机工单来源冲突")
                else:
                    _hit(conn, run, row_id, "lost", "前后SN变化，所有可比对的成功换机工单光猫编号均与变更后SN不同")
            elif not numbers:
                _issue(conn, run, row_id, "quality", "没有含有效光猫编号的合格成功换机工单")
    conn.execute("""CREATE TEMP TABLE drift_groups AS SELECT sn,COUNT(DISTINCT account) AS accounts,
                    COUNT(DISTINCT city) AS cities FROM ac_sn_member WHERE result_id=? GROUP BY sn
                    HAVING COUNT(DISTINCT account)>=2""", (run,))
    conn.execute("""INSERT INTO ac_hit SELECT m.result_id,m.row_id,'drift','同一变更后SN对应至少两个不同账号'
                    FROM ac_sn_member m JOIN drift_groups g USING(sn) JOIN ac_case c USING(result_id,row_id)
                    WHERE m.result_id=? AND c.level IS NOT NULL""", (run,))
    conn.execute("""INSERT INTO ac_hit SELECT m.result_id,m.row_id,'crosssn','不同账号同SN且变更后地市不同，需重点核查'
                    FROM ac_sn_member m JOIN drift_groups g USING(sn) JOIN ac_case c USING(result_id,row_id)
                    WHERE m.result_id=? AND g.cities>=2 AND c.level IS NOT NULL""", (run,))


def _statistics(conn, result_id, scope, city="", county="", *, group=""):
    where, values = clauses(scope, city, county, "c.")
    geo = {"": ("''", "''"), "city": ("c.city", "''"), "county": ("c.city", "c.county")}[group]
    counts = conn.execute(f"""WITH account_counts AS (
        SELECT {geo[0]} AS gcity,{geo[1]} AS gcounty,c.account,
        MIN(CASE WHEN h.rule='offline' THEN c.level END) AS offline,
        MIN(CASE WHEN h.rule='drift' THEN c.level END) AS drift,
        MAX(h.rule='lost') AS lost,MAX(h.rule='crosssn') AS crosssn
        FROM ac_case c LEFT JOIN (
            SELECT result_id,row_id,rule FROM ac_hit WHERE result_id=?
        ) h ON h.result_id=c.result_id AND h.row_id=c.row_id AND h.rule IN ('offline','drift','lost','crosssn')
        WHERE c.result_id=? AND {where}
        GROUP BY gcity,gcounty,c.account
    ), record_counts AS (
        SELECT {geo[0]} AS gcity,{geo[1]} AS gcounty,COUNT(*) AS records,
          SUM(c.match_before='matched' AND c.match_after='matched') AS matched,
          SUM(c.match_before='matched') AS matched_before,SUM(c.match_after='matched') AS matched_after
        FROM ac_case c WHERE c.result_id=? AND {where} GROUP BY gcity,gcounty
    ) SELECT a.gcity AS city,a.gcounty AS county,COUNT(*) AS accounts,r.records,r.matched,r.matched_before,r.matched_after,
        SUM(a.offline IS NOT NULL) AS offline,SUM(a.drift IS NOT NULL) AS drift,
        COALESCE(SUM(a.lost),0) AS lost,COALESCE(SUM(a.crosssn),0) AS crosssn,
        SUM(a.offline IS NOT NULL OR a.drift IS NOT NULL OR COALESCE(a.lost,0)) AS abnormal,
        COALESCE(SUM(a.offline=0),0) AS offline0,COALESCE(SUM(a.offline=1),0) AS offline1,
        COALESCE(SUM(a.offline=2),0) AS offline2,COALESCE(SUM(a.drift=0),0) AS drift0,
        COALESCE(SUM(a.drift=1),0) AS drift1,COALESCE(SUM(a.drift=2),0) AS drift2
        FROM account_counts a JOIN record_counts r USING(gcity,gcounty)
        GROUP BY a.gcity,a.gcounty ORDER BY a.gcity,a.gcounty""",
        (result_id, result_id, *values, result_id, *values))
    return [dict(row) for row in counts]


def calculate(spec, user, platform, job_id, progress):
    with connect(platform) as conn:
        conn.execute("ATTACH DATABASE ? AS orders", (db.work_order_db_path(platform).as_uri()+"?mode=ro",))
        conn.execute("BEGIN")
        previous = conn.execute("SELECT id FROM ac_result WHERE job_id=?", (job_id,)).fetchone()
        if previous:
            return {"result_id": previous["id"]}
        live = manifest(conn, {k: spec[k] for k in ("change_id", "before_id", "after_id", "start", "end")}, platform)
        if live != spec or raw_versions(conn, spec["start"], spec["end"], schema="orders") != spec["work_versions"]:
            raise HTTPException(409, "计算依据已更新，请重新选择数据并发起稽核")
        run = conn.execute("""INSERT INTO ac_result(combo,job_id,manifest,created_at,created_by)
                           VALUES(?,?,?,?,?)""", (digest(spec), job_id, dump(spec), db.now_text(), user["id"])).lastrowid
        progress("匹配前后机房")
        _create_cases(conn, run, spec)
        progress("提取和关联原始工单")
        _project_orders(conn, run, spec)
        progress("计算异常和生成汇总")
        _calculate_hits(conn, run)
        for group in ("", "city", "county"):
            for row in _statistics(conn, run, RowScope("admin"), group=group):
                conn.execute("INSERT INTO ac_summary VALUES(?,?,?,?)",
                             (run, row["city"], row["county"], dump(row)))
        conn.execute("UPDATE ac_result SET created_at=? WHERE id=?", (db.now_text(), run))
        return {"result_id": run}


def _public_result(row, admin):
    spec = json.loads(row["manifest"])
    public = {field: spec[field] for field in ("month", "start", "end", "before_date", "after_date", "timezone", "rule")}
    public.update(id=row["id"], created_at=row["created_at"], archived=bool(row["archived_at"]))
    if admin:
        public["sources"] = spec["sources"]
        public["work_versions"] = spec["work_versions"]
    return public


def context(user):
    scope = user_scope(user)
    data_access.returned(0)
    out = {"admin": scope.mode == "admin", "cities": scope.cities, "rules": RULES, "levels": LEVELS}
    if out["admin"]:
        with connect() as conn:
            out["sources"] = [
                {**{k: r[k] for k in ("id", "kind", "month", "snapshot", "before_date", "after_date",
                                      "filename", "created_at", "created_by")}, **json.loads(r["meta"])}
                for r in conn.execute("SELECT * FROM ac_source ORDER BY created_at DESC,id DESC")
            ]
        with db.connection(path=db.work_order_db_path()) as orders:
            out["work_months"] = [r[0] for r in orders.execute("SELECT month FROM wo_audit_source_revision ORDER BY month")]
    return out


def _history_where(scope):
    if scope.mode == "admin":
        return "1=1", []
    where, args = clauses(scope, alias="c.")
    return f"r.archived_at IS NULL AND EXISTS (SELECT 1 FROM ac_case c WHERE c.result_id=r.id AND {where})", args


def history(user, page, size, month=""):
    scope = user_scope(user)
    where, args = _history_where(scope)
    if month:
        where += " AND json_extract(r.manifest,'$.month')=?"
        args.append(check_month(month))
    with connect() as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM ac_result r WHERE {where}", args).fetchone()[0]
        rows = conn.execute(f"SELECT r.* FROM ac_result r WHERE {where} ORDER BY r.id DESC LIMIT ? OFFSET ?",
                            (*args, size, (page-1)*size))
        result = [_public_result(r, scope.mode=="admin") for r in rows]
    data_access.returned(len(result))
    return {"rows": result, "total": total}


def result_row(conn, result_id, scope):
    where, args = _history_where(scope)
    row = conn.execute(f"SELECT r.* FROM ac_result r WHERE r.id=? AND {where}", (result_id, *args)).fetchone()
    if not row:
        raise HTTPException(404, "稽核结果不存在或不在当前授权范围")
    return row


def find_result(parameters):
    with connect() as conn:
        spec = manifest(conn, parameters, db.DB_PATH)
        row = conn.execute("SELECT * FROM ac_result WHERE combo=? AND archived_at IS NULL ORDER BY id DESC LIMIT 1",
                           (digest(spec),)).fetchone()
        if row:
            return {"result": _public_result(row, True), "stale": False}
        for old in conn.execute("SELECT * FROM ac_result WHERE archived_at IS NULL ORDER BY id DESC"):
            saved = json.loads(old["manifest"])
            if all(saved.get(k) == v for k, v in parameters.items()):
                return {"result": _public_result(old, True), "stale": True}
    return {"result": None, "stale": False}


def _summary(conn, result_id, scope, city="", county=""):
    if scope.mode == "admin":
        overall = conn.execute("SELECT data FROM ac_summary WHERE result_id=? AND city=? AND county=?",
                               (result_id, city, county)).fetchone()
        geography = "city=? AND county<>''" if city else "city<>'' AND county=''"
        rows = conn.execute(f"SELECT data FROM ac_summary WHERE result_id=? AND {geography} ORDER BY city,county",
                            (result_id, city) if city else (result_id,))
        return [json.loads(r[0]) for r in rows] if not county else [], json.loads(overall[0]) if overall else {}
    subtotal = _statistics(conn, result_id, scope, city, county)
    return (_statistics(conn, result_id, scope, city, county, group="county" if city else "city")
            if not county else []), subtotal[0] if subtotal else {}


def summary(user, result_id, city="", county=""):
    scope = user_scope(user)
    with connect() as conn:
        row = result_row(conn, result_id, scope)
        rows, total = _summary(conn, result_id, scope, city, county)
        spec = _public_result(row, scope.mode=="admin")
    data_access.returned(len(rows), [(spec["month"], r["city"], r["county"]) for r in rows])
    return {"result": spec, "rows": rows, "total": total}


def mask(account):
    return account[:3] + "****" + account[-4:] if re.fullmatch(r"[0-9]{11}", account) else "****"


def mask_asset(value):
    return "****" if value else ""


MASK_SQL = """CASE WHEN LENGTH(c.account)=11 AND c.account NOT GLOB '*[^0-9]*'
                           THEN SUBSTR(c.account,1,3)||'****'||SUBSTR(c.account,-4) ELSE '****' END"""


def selector(metric):
    name, _, suffix = metric.partition(":")
    if name not in {"all", "abnormal", *RULES} or (suffix and (name not in REGIONAL or suffix not in {"0","1","2"})):
        raise HTTPException(422, "请选择有效的稽核指标")
    return name, int(suffix) if suffix else None


def _candidate_sql(scope, result_id, city, county, metric, keyword):
    rule, level = selector(metric)
    where, args = clauses(scope, city, county, "c.")
    parameters = [result_id, *args]
    match = ""
    if rule == "abnormal":
        match = " AND EXISTS(SELECT 1 FROM ac_hit h WHERE h.result_id=c.result_id AND h.row_id=c.row_id AND h.rule<>'crosssn')"
    elif rule != "all":
        match = " AND EXISTS(SELECT 1 FROM ac_hit h WHERE h.result_id=c.result_id AND h.row_id=c.row_id AND h.rule=?)"
        parameters.append(rule)
    representative = "SELECT account,MIN(level) level,COUNT(*) records,MIN(row_id) first_id FROM candidate GROUP BY account"
    combined = f"""WITH candidate AS (SELECT c.* FROM ac_case c WHERE c.result_id=? AND {where}{match}),
                grouped AS ({representative})"""
    tests = ["1=1"]
    if level is not None:
        tests.append("g.level=?")
        parameters.append(level)
    if keyword:
        admin = scope.mode == "admin"
        account = "c.account" if admin else f"({MASK_SQL})"
        room_search = (" OR instr(lower(c.room_before),lower(?))>0"
                       " OR instr(lower(c.room_after),lower(?))>0") if admin else ""
        tests.append(f"""EXISTS (SELECT 1 FROM candidate c WHERE c.account=g.account AND (
            instr(lower({account}),lower(?))>0{room_search} OR CAST(c.row_id AS TEXT)=?))""")
        parameters.append(keyword)
        if admin:
            parameters.extend((keyword, keyword))
        parameters.append(keyword.removeprefix("AC-"))
    return combined, " AND ".join(tests), parameters


def listing(user, result_id, metric, city, county, keyword, page, size):
    scope = user_scope(user)
    with connect() as conn:
        row = result_row(conn, result_id, scope)
        common, where, args = _candidate_sql(scope, result_id, city, county, metric, keyword)
        total = conn.execute(f"{common} SELECT COUNT(*) FROM grouped g WHERE {where}", args).fetchone()[0]
        rows = conn.execute(f"""{common} SELECT c.row_id,c.account,c.city,c.county,c.room_after,g.records
                            FROM grouped g JOIN candidate c ON c.row_id=g.first_id WHERE {where}
                            ORDER BY g.first_id LIMIT ? OFFSET ?""", (*args, size, (page-1)*size)).fetchall()
    month = json.loads(row["manifest"])["month"]
    _observe(rows, month)
    return {"total": total, "rows": [dict(r) for r in rows] if scope.mode == "admin" else [
        {**dict(r), "account": mask(r["account"]), "room_after": mask_asset(r["room_after"])} for r in rows
    ]}


def _observe(rows, month):
    data_access.returned(len(rows), ((month, r["city"], r["county"]) for r in rows),
                         (("main", "account_change", r["account"]) for r in rows if r["account"]))


def _origins(conn, row_id, admin):
    rows = conn.execute("""SELECT a.line,a.sheet,s.filename,s.id AS version FROM ac_line a
                        JOIN ac_row i ON i.id=a.row_id JOIN ac_source s ON s.id=i.source_id
                        WHERE a.row_id=? ORDER BY a.sheet,a.line""", (row_id,))
    return [dict(r) if admin else {"line": r["line"], "version": r["version"]} for r in rows]


def detail(user, result_id, row_id, city, county, page, size, order_page):
    scope = user_scope(user)
    admin = scope.mode == "admin"
    with connect() as conn:
        result = result_row(conn, result_id, scope)
        where, args = clauses(scope, city, county, "c.")
        chosen = conn.execute(f"""SELECT * FROM ac_case c WHERE c.result_id=? AND c.row_id=? AND {where}""",
                              (result_id, row_id, *args)).fetchone()
        if not chosen:
            raise HTTPException(404, "未找到授权范围内的账号变动")
        rows = conn.execute(f"""SELECT c.*,r.raw FROM ac_case c JOIN ac_row r ON r.id=c.row_id
            WHERE c.result_id=? AND c.account=? AND {where} ORDER BY c.row_id LIMIT ? OFFSET ?""",
            (result_id, chosen["account"], *args, size, (page-1)*size)).fetchall()
        record_total = conn.execute(f"SELECT COUNT(*) FROM ac_case c WHERE c.result_id=? AND c.account=? AND {where}",
                                    (result_id, chosen["account"], *args)).fetchone()[0]
        records = []
        for r in rows:
            raw = json.loads(r["raw"])
            if not admin:
                raw["account"] = mask(raw["account"])
                for key in ("before_sn", "after_sn", "before_ip", "after_ip"):
                    raw[key] = mask_asset(raw.get(key))
            hits = conn.execute("SELECT rule,detail FROM ac_hit WHERE result_id=? AND row_id=? ORDER BY rule",
                                (result_id, r["row_id"])).fetchall()
            problems = conn.execute("SELECT kind,reason FROM ac_quality WHERE result_id=? AND row_id=?",
                                    (result_id, r["row_id"])).fetchall()
            records.append({**{k: r[k] for k in ("row_id","city","county","level","match_before",
                                                "match_after","room_decision")}, "raw": raw,
                            "room_before": r["room_before"] if admin else mask_asset(r["room_before"]),
                            "room_after": r["room_after"] if admin else mask_asset(r["room_after"]),
                            "review": json.loads(r["review"]) if admin else {},
                            "sources": _origins(conn, r["row_id"], admin),
                            "room_sources": {side: _origins(conn, r[f"{side}_room_id"], admin)
                                             for side in ("before", "after") if r[f"{side}_room_id"]},
                            "hits": [dict(hit) for hit in hits], "problems": [dict(p) for p in problems]})
        order_where, order_args = clauses(scope, alias="o.")
        order_params = (result_id, chosen["account"], *order_args)
        order_total = conn.execute(f"""SELECT COUNT(*) FROM ac_order o WHERE result_id=? AND account=?
                                   AND {order_where}""", order_params).fetchone()[0]
        orders = [json.loads(o[0]) for o in conn.execute(f"""SELECT raw FROM ac_order o WHERE result_id=?
                  AND account=? AND {order_where} ORDER BY eligible DESC,order_id LIMIT ? OFFSET ?""",
                  (*order_params, size, (order_page-1)*size))]
        if not admin:
            for order in orders:
                order["modem"] = "****" if order["modem"] else ""
                order["sources"] = [{"line": s["line"]} for s in order["sources"]]
        sn = conn.execute("SELECT after_sn FROM ac_row WHERE id=?", (row_id,)).fetchone()[0]
        peer_scope, peer_args = clauses(scope,alias="c.")
        peers = conn.execute(f"""SELECT m.row_id,m.city,c.county,m.account FROM ac_sn_member m
            JOIN ac_case c USING(result_id,row_id,account,city)
            WHERE m.result_id=? AND m.sn=? AND m.account<>? AND {peer_scope} LIMIT 30""",
            (result_id, sn, chosen["account"], *peer_args)).fetchall() if sn else []
    people = [*rows, *peers]
    month = json.loads(result["manifest"])["month"]
    data_access.returned(len(people)+len(orders),
        [*((month,r["city"],r["county"]) for r in people), *((o["month"],o["city"],o["county"]) for o in orders)],
        [*(("main","account_change",r["account"]) for r in people),
         *(("related","work_order",o["serial"]) for o in orders)])
    account = chosen["account"]
    return {"account": account if admin else mask(account), "records": records, "record_total": record_total,
            "orders": orders, "order_total": order_total, "selected": row_id,
            "peers": [{**dict(p), "account": p["account"] if admin else mask(p["account"])} for p in peers]}


def quality(user, result_id, kind, page, size):
    if user["role"] != "admin":
        raise HTTPException(403, "仅管理员可查看稽核待核实明细")
    scope = user_scope(user)
    if kind not in {"quality", "room"}:
        raise HTTPException(422, "请选择异常分类")
    with connect() as conn:
        result = result_row(conn, result_id, scope)
        total = conn.execute("SELECT COUNT(*) FROM ac_quality WHERE result_id=? AND kind=?",(result_id,kind)).fetchone()[0]
        rows = conn.execute("""SELECT q.row_id,q.reason,r.account,r.city,r.county,r.raw,c.room_decision,
                            c.room_before,c.room_after,c.match_before,c.match_after
                            FROM ac_quality q JOIN ac_row r ON r.id=q.row_id
                            LEFT JOIN ac_case c USING(result_id,row_id) WHERE q.result_id=? AND q.kind=?
                            ORDER BY q.row_id,q.reason LIMIT ? OFFSET ?""",
                            (result_id, kind, size, (page-1)*size)).fetchall()
        records = [{**dict(row), "raw": json.loads(row["raw"]), "sources": _origins(conn,row["row_id"],True)}
                   for row in rows]
    _observe(rows, json.loads(result["manifest"])["month"])
    return {"rows": records, "total": total}


def review(user, result_id, row_id, decision, reason):
    scope = user_scope(user)
    with connect() as conn:
        row = result_row(conn, result_id, scope)
        case = conn.execute("SELECT * FROM ac_case WHERE result_id=? AND row_id=?", (result_id,row_id)).fetchone()
        if not case or case["room_decision"] != "review":
            raise HTTPException(422, "该记录无需核实同IP更名")
        spec = json.loads(row["manifest"])
        conn.execute("""INSERT INTO ac_review VALUES(?,?,?,?,?,?,?) ON CONFLICT(change_id,before_id,after_id)
                     DO UPDATE SET decision=excluded.decision,reason=excluded.reason,
                     reviewed_at=excluded.reviewed_at,reviewer=excluded.reviewer""",
                     (row_id, spec["before_id"], spec["after_id"], decision, reason, db.now_text(), user["id"]))


def archive(user, result_id):
    scope = user_scope(user)
    with connect() as conn:
        result_row(conn, result_id, scope)
        conn.execute("UPDATE ac_result SET archived_at=? WHERE id=? AND archived_at IS NULL", (db.now_text(),result_id))
