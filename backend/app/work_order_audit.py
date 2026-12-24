"""Import provenance, persisted audit results and permission-scoped read APIs."""
from __future__ import annotations

import hashlib
import json
import logging
import re
import sqlite3
import tempfile
from collections import Counter, defaultdict
from contextlib import contextmanager
from dataclasses import asdict
from datetime import date, timedelta
from itertools import groupby
from pathlib import Path
from typing import BinaryIO
from zipfile import BadZipFile

import xlrd
from fastapi import HTTPException
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .config import EXPORT_DIR, MAX_UPLOAD_BYTES, UPLOAD_DIR
from .data_scope import RowScope, table_scope
from . import data_access, db
from .db import audit, connection, now_text, work_order_db_path
from .payroll_service import JIANGXI_CITIES
from .work_order_import import HEADERS, SUPPLEMENTAL_FIELDS, city_name, civil_time, fingerprint, inspect_workbook, text
from .work_order_rules import (
    RULES, SCHOOL_EXEMPT_RULES, UNKNOWN, UNKNOWN_SCHOOL, evaluate, exclusion_reason, is_replacement,
    school_address_fields, school_name,
)

PHYSICAL = db.WORK_ORDER_REGISTRY
log=logging.getLogger(__name__)
AUDIT_DATABASE_MIGRATION = "work_order_dedicated_database_v1"
AUDIT_SCOPE_MIGRATION = "work_order_broadband_install_scope_v1"
AUDIT_RULES_MIGRATION = "work_order_seven_rules_v1"
AUDIT_GENERIC_TERMINAL_SCOPE_MIGRATION = "work_order_exclude_generic_terminal_install_v1"
_LEGACY_RULE_NUMBERS = {
    "R02": "R01", "R03": "R02", "R04": "R03", "R05": "R04",
    "R08": "R05", "R09": "R06", "R10": "R07",
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_migrations (
  version TEXT PRIMARY KEY, description TEXT NOT NULL, applied_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS wo_audit_import (
  id INTEGER PRIMARY KEY, digest TEXT NOT NULL UNIQUE, filename TEXT NOT NULL,
  created_at TEXT NOT NULL, created_by INTEGER,
  metadata TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS wo_audit_row (
  id INTEGER PRIMARY KEY, serial TEXT NOT NULL, fingerprint TEXT NOT NULL,
  city TEXT NOT NULL, county TEXT NOT NULL, month TEXT NOT NULL, raw TEXT NOT NULL,
  UNIQUE(serial,fingerprint)
);
CREATE INDEX IF NOT EXISTS wo_audit_row_scope ON wo_audit_row(city,month,county);
CREATE TABLE IF NOT EXISTS wo_audit_source (
  import_id INTEGER NOT NULL REFERENCES wo_audit_import(id), sheet TEXT NOT NULL,
  source_row INTEGER NOT NULL, row_id INTEGER NOT NULL REFERENCES wo_audit_row(id),
  PRIMARY KEY(import_id,sheet,source_row)
);
CREATE INDEX IF NOT EXISTS wo_audit_source_row ON wo_audit_source(row_id);
CREATE TABLE IF NOT EXISTS wo_audit_case (
  serial TEXT PRIMARY KEY, row_id INTEGER REFERENCES wo_audit_row(id)
);
CREATE UNIQUE INDEX IF NOT EXISTS wo_audit_case_row ON wo_audit_case(row_id);
CREATE TABLE IF NOT EXISTS wo_audit_evidence (
  id INTEGER PRIMARY KEY, values_json TEXT NOT NULL, orders_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS wo_audit_hit (
  id INTEGER PRIMARY KEY, month TEXT NOT NULL, city TEXT NOT NULL, county TEXT NOT NULL,
  rule TEXT NOT NULL, serial TEXT NOT NULL, reason TEXT NOT NULL, values_json TEXT NOT NULL,
  evidence_id INTEGER NOT NULL REFERENCES wo_audit_evidence(id),
  row_id INTEGER NOT NULL REFERENCES wo_audit_row(id),
  UNIQUE(month,rule,serial)
);
CREATE INDEX IF NOT EXISTS wo_audit_hit_scope ON wo_audit_hit(month,city,county,rule);
CREATE TABLE IF NOT EXISTS wo_audit_quality (
  id INTEGER PRIMARY KEY, month TEXT NOT NULL, city TEXT NOT NULL, county TEXT NOT NULL,
  serial TEXT NOT NULL, fields TEXT NOT NULL, reason TEXT NOT NULL, rules TEXT NOT NULL,
  row_id INTEGER NOT NULL REFERENCES wo_audit_row(id)
);
CREATE INDEX IF NOT EXISTS wo_audit_quality_scope ON wo_audit_quality(month,city,county);
CREATE TABLE IF NOT EXISTS wo_audit_coverage (
  month TEXT NOT NULL, city TEXT NOT NULL, county TEXT NOT NULL, counts TEXT NOT NULL,
  PRIMARY KEY(month,city,county)
);
CREATE TABLE IF NOT EXISTS wo_audit_school_exemption (
  row_id INTEGER PRIMARY KEY REFERENCES wo_audit_row(id),
  month TEXT NOT NULL, city TEXT NOT NULL, county TEXT NOT NULL, serial TEXT NOT NULL,
  address_fields TEXT NOT NULL, school_name TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS wo_audit_school_scope ON wo_audit_school_exemption(month,city,county,serial);
CREATE TABLE IF NOT EXISTS wo_audit_month_summary (
  month TEXT NOT NULL, city TEXT NOT NULL, county TEXT NOT NULL,
  coverage TEXT NOT NULL, hits TEXT NOT NULL, abnormal_count INTEGER NOT NULL,
  PRIMARY KEY(month,city,county)
);
CREATE TABLE IF NOT EXISTS wo_audit_month_staff (
  month TEXT NOT NULL, city TEXT NOT NULL, county TEXT NOT NULL, account TEXT NOT NULL,
  order_count INTEGER NOT NULL, hits TEXT NOT NULL,
  PRIMARY KEY(month,city,county,account)
);
CREATE TABLE IF NOT EXISTS wo_audit_month_schools (
  month TEXT NOT NULL, city TEXT NOT NULL, county TEXT NOT NULL, school_name TEXT NOT NULL, count INTEGER NOT NULL,
  PRIMARY KEY(month,city,county,school_name)
);
CREATE TABLE IF NOT EXISTS wo_audit_month_revision (
  month TEXT PRIMARY KEY, revision INTEGER NOT NULL, published_at TEXT NOT NULL, confirmed TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS wo_audit_source_revision (
  month TEXT PRIMARY KEY, revision INTEGER NOT NULL
);
CREATE VIEW IF NOT EXISTS work_order_audit_registry AS
  SELECT r.id AS _row_id,r.serial,r.city,r.county,r.month
  FROM wo_audit_case c JOIN wo_audit_row r ON r.id=c.row_id;
"""


def dump(value):
    return json.dumps(value,ensure_ascii=False,separators=(",",":"))


@contextmanager
def _audit_connection(platform_path=None, *, permissions=False, timeout=30):
    platform_path=platform_path or db.DB_PATH
    with connection(path=work_order_db_path(platform_path),timeout=timeout) as conn:
        if permissions:
            conn.execute("ATTACH DATABASE ? AS platform",(platform_path.as_uri()+"?mode=ro",))
        yield conn


def _migrate_audit_data(conn):
    conn.execute("ATTACH DATABASE ? AS legacy",(db.DB_PATH.as_uri()+"?mode=ro",))
    conn.execute("BEGIN IMMEDIATE")
    version=AUDIT_DATABASE_MIGRATION
    if conn.execute("SELECT 1 FROM main.schema_migrations WHERE version=?",(version,)).fetchone():
        return
    names={r[0] for r in conn.execute("SELECT name FROM legacy.sqlite_master WHERE type='table'")}
    tables=("import","row","source","case","evidence","hit","quality","coverage","school_exemption",
            "month_summary","month_staff","month_schools","month_revision")
    for suffix in tables:
        table=f"wo_audit_{suffix}"
        if table not in names:
            continue
        old={r[1] for r in conn.execute(f"PRAGMA legacy.table_info({table})")}
        columns=",".join(r[1] for r in conn.execute(f"PRAGMA main.table_info({table})") if r[1] in old)
        conn.execute(f"INSERT INTO main.{table}({columns}) SELECT {columns} FROM legacy.{table}")
    conn.execute("""INSERT INTO main.schema_migrations SELECT * FROM legacy.schema_migrations
                    WHERE version GLOB 'work_order_*' OR version='20261209_work_order_audit'""")
    conn.execute("INSERT INTO main.schema_migrations VALUES(?,?,?)",(version,"工单稽核迁移到独立数据库",now_text()))


def initialize():
    with connection() as conn:
        registered=conn.execute("SELECT 1 FROM schema_migrations WHERE version=?",(AUDIT_DATABASE_MIGRATION,)).fetchone()
        if registered and not work_order_db_path().is_file():
            raise RuntimeError("工单稽核数据库缺失，请从备份恢复 work-order-audit.db")
        now=now_text()
        entry=conn.execute("SELECT id FROM data_tables WHERE physical_table=?",(PHYSICAL,)).fetchone()
        if entry is None:
            cursor=conn.execute("""INSERT INTO data_tables(name,source_file,physical_table,column_count,status,created_at,updated_at)
                                    VALUES(?,?,?,4,'ready',?,?)""",
                                ("工单异常稽核数据","工单异常稽核导入",PHYSICAL,now,now))
            table_id=cursor.lastrowid
            for i,(label,field) in enumerate((("工单流水号","serial"),("地市","city"),("区县","county"),("归档月份","month"))):
                conn.execute("""INSERT INTO table_fields(table_id,display_name,original_name,internal_name,data_type,ordinal)
                                VALUES(?,?,?,?,?,?)""",(table_id,label,label,field,"text",i))
    with _audit_connection() as conn:
        conn.executescript(SCHEMA)
        _migrate_audit_data(conn)
        conn.execute("INSERT OR IGNORE INTO schema_migrations VALUES(?,?,?)",
                     ("20261209_work_order_audit","工单异常稽核 V1.1",now))
        updated = conn.execute("INSERT OR IGNORE INTO schema_migrations VALUES(?,?,?)",
                               ("work_order_scope_and_terminal_v2","换机剔除及R05/R08/R09/R10口径调整",now)).rowcount
        updated |= conn.execute("INSERT OR IGNORE INTO schema_migrations VALUES(?,?,?)",
                                ("work_order_school_address_v1","学校地址不参与R03/R06/R08/R09/R10",now)).rowcount
        updated |= conn.execute("INSERT OR IGNORE INTO schema_migrations VALUES(?,?,?)",
                                (AUDIT_SCOPE_MIGRATION,"11项稽核仅适用非9开头、非学校宿舍地址的有线宽带新装",now)).rowcount
        updated |= conn.execute("INSERT OR IGNORE INTO schema_migrations VALUES(?,?,?)",
                                (AUDIT_GENERIC_TERMINAL_SCOPE_MIGRATION,"全部稽核剔除业务类型包含泛终端新装的工单",now)).rowcount
        r05_changed = conn.execute("INSERT OR IGNORE INTO schema_migrations VALUES(?,?,?)",
                                   ("work_order_r05_order_count_v2","R05按接入号码、订单类型和产品类型统计工单",now)).rowcount
        renumbered = conn.execute("INSERT OR IGNORE INTO schema_migrations VALUES(?,?,?)",
                                  (AUDIT_RULES_MIGRATION,"剔除原R01、R06、R07、R11，剩余指标顺序编号R01至R07",now)).rowcount
        school_index = conn.execute("INSERT OR IGNORE INTO schema_migrations VALUES(?,?,?)",
                                    ("work_order_school_statistics_v1","学校地址豁免统计与明细",now)).rowcount
        if "school_name" not in {row["name"] for row in conn.execute("PRAGMA table_info(wo_audit_school_exemption)")}:
            conn.execute("ALTER TABLE wo_audit_school_exemption ADD COLUMN school_name TEXT NOT NULL DEFAULT ''")
        school_index |= conn.execute("INSERT OR IGNORE INTO schema_migrations VALUES(?,?,?)",
                                     ("work_order_school_names_v1","按学校归集豁免工单",now)).rowcount
        month_index = conn.execute("INSERT OR IGNORE INTO schema_migrations VALUES(?,?,?)",
                                    ("work_order_month_snapshot_v1","按归档月份保存稽核统计结果",now)).rowcount
        if conn.execute("SELECT 1 FROM schema_migrations WHERE version='work_order_quality_skip'").fetchone():
            restored = conn.execute("INSERT OR IGNORE INTO schema_migrations VALUES(?,?,?)",
                                    ("work_order_quality_restore","恢复按指标判定数据质量的稽核口径",now))
            updated |= restored.rowcount
        if (updated or (renumbered and r05_changed)) and conn.execute("SELECT 1 FROM wo_audit_row LIMIT 1").fetchone():
            _recompute(conn)
        else:
            if renumbered:
                _renumber_legacy_results(conn)
            elif r05_changed:
                _recompute_same_type(conn)
            if school_index:
                _rebuild_school_exemptions(conn)
        if updated or r05_changed or renumbered or school_index or month_index:
            _publish_months(conn,_stored_months(conn))
        source_index = conn.execute("INSERT OR IGNORE INTO schema_migrations VALUES(?,?,?)",
                                    ("work_order_source_revision_v1","原始工单月份版本",now)).rowcount
        if source_index:
            conn.execute("""INSERT OR IGNORE INTO wo_audit_source_revision
                SELECT j.key,1 FROM wo_audit_import, json_each(wo_audit_import.metadata,'$.months') j
                WHERE j.key<>''""")
    with connection() as conn:
        conn.execute("INSERT OR IGNORE INTO schema_migrations VALUES(?,?,?)",
                     (AUDIT_DATABASE_MIGRATION,"工单稽核独立数据库已启用",now_text()))


_SCOPE_FIELDS = {"地市":"city", "区县":"county"}


def work_scope(conn, user, *, schema="platform"):
    if user["role"] == "admin":
        return RowScope("admin")
    if user["role"] == "city_uploader" and user.get("city") in JIANGXI_CITIES:
        return RowScope("restricted", "地市", (user["city"],))
    table = conn.execute(f"SELECT * FROM {schema}.data_tables WHERE physical_table=? AND deleted_at IS NULL",
                         (PHYSICAL,)).fetchone()
    if table is None:
        raise HTTPException(403, "当前账号没有工单异常稽核数据权限")
    return table_scope(conn, table, user, _SCOPE_FIELDS, schema=schema)


def can_access(conn, user):
    try:
        work_scope(conn, user, schema="main")
    except HTTPException as exc:
        if exc.status_code == 403:
            return False
        raise
    return True


def _scope(conn, user, city="", county=""):
    scope = work_scope(conn, user)
    data_access.set_scope(asdict(scope), {
        "mode": scope.mode, "cities": scope.cities, "counties": scope.counties,
    })
    if user["role"] == "city_uploader" and city and city != user["city"]:
        raise HTTPException(403, "只能查看本地市工单")
    clauses, args = scope.conditions(_SCOPE_FIELDS)
    for field, value in (("city", city), ("county", county)):
        if value:
            clauses.append(f"{field}=?")
            args.append(value)
    return clauses, args


def verify_export_scope(user):
    with _audit_connection(permissions=True) as conn:
        conn.execute("BEGIN")
        _scope(conn, user)


def _observe_rows(rows, month="", *, related=(), extra_count=0):
    values = [(row, "main") for row in rows]
    values.extend((row, "related") for row in related)
    regions = []
    objects = []
    for row, category in values:
        region_month = row["month"] if "month" in row.keys() else month
        regions.append((region_month, row["city"], row["county"]))
        if "serial" in row.keys():
            objects.append((category, "work_order", row["serial"]))
    data_access.returned(len(values) + extra_count, regions, objects)


def _where(clauses):
    return " AND ".join(clauses) or "1=1"


def _enriched_cases(conn, affected_only=False):
    """Accept a more complete copy when the original audit fields agree."""
    scope=" JOIN audit_changed_serial t ON t.serial=c.serial" if affected_only else ""
    rows = conn.execute(f"""SELECT r.id,r.serial,r.raw FROM wo_audit_case c
                            JOIN wo_audit_row r ON r.serial=c.serial{scope}
                            WHERE c.row_id IS NULL ORDER BY c.serial,r.id""")
    for serial, copies in groupby(rows, key=lambda row: row["serial"]):
        candidates = [(row["id"], json.loads(row["raw"])) for row in copies]
        if len({fingerprint(raw, legacy=True) for _, raw in candidates}) > 1:
            continue
        fields = [{key: text(raw[key]) for key in SUPPLEMENTAL_FIELDS & raw.keys()} for _, raw in candidates]
        # Prefer values over blanks and keep explicitly present columns on ties.
        best = max(range(len(fields)), key=lambda i: (sum(bool(v) for v in fields[i].values()), len(fields[i])))
        if all(not value or fields[best].get(key) == value for values in fields for key, value in values.items()):
            yield candidates[best][0], serial


def _rebuild_school_exemptions(conn, *, affected_only=False):
    where=" WHERE serial IN (SELECT serial FROM audit_changed_case)" if affected_only else ""
    scope=" JOIN audit_changed_case t ON t.serial=c.serial" if affected_only else ""
    conn.execute("DELETE FROM wo_audit_school_exemption"+where)
    rows=conn.execute(f"""SELECT r.id,r.month,r.city,r.county,r.serial,r.raw FROM wo_audit_case c
                          JOIN wo_audit_row r ON r.id=c.row_id{scope} WHERE r.month<>'' AND r.city<>''""")

    def exemptions():
        for row in rows:
            raw=json.loads(row["raw"])
            if text(raw.get("result")) in {"安装成功", "安装失败"} and exclusion_reason(raw) == "剔除学校宿舍":
                fields=school_address_fields(raw)
                yield (row["id"],row["month"],row["city"],row["county"],row["serial"],dump(fields),school_name(raw,fields))

    conn.executemany("""INSERT INTO wo_audit_school_exemption(row_id,month,city,county,serial,address_fields,school_name)
                     VALUES (?,?,?,?,?,?,?)""",exemptions())


def _resolve_cases(conn, import_id):
    scope=""
    if import_id is not None:
        conn.execute("CREATE TEMP TABLE audit_changed_serial (serial TEXT PRIMARY KEY)")
        conn.execute("""INSERT OR IGNORE INTO audit_changed_serial
                        SELECT r.serial FROM wo_audit_source s JOIN wo_audit_row r ON r.id=s.row_id
                        WHERE s.import_id=? AND r.serial<>''""",(import_id,))
        conn.execute("""CREATE TEMP TABLE audit_previous_case AS
                        SELECT t.serial,c.row_id FROM audit_changed_serial t LEFT JOIN wo_audit_case c ON c.serial=t.serial""")
        conn.execute("DELETE FROM wo_audit_case WHERE serial IN (SELECT serial FROM audit_changed_serial)")
        scope=" JOIN audit_changed_serial t ON t.serial=r.serial"
    else:
        conn.execute("DELETE FROM wo_audit_case")
    conn.execute(f"""INSERT INTO wo_audit_case(serial,row_id)
                     SELECT r.serial,CASE WHEN COUNT(*)=1 THEN MIN(r.id) END FROM wo_audit_row r{scope}
                     WHERE r.serial<>'' GROUP BY r.serial""")
    enriched=list(_enriched_cases(conn,affected_only=import_id is not None))
    conn.executemany("UPDATE wo_audit_case SET row_id=? WHERE serial=?",enriched)
    if import_id is None:
        return {r[0]:"" for r in conn.execute("SELECT DISTINCT city FROM wo_audit_row WHERE city<>''")}

    conn.execute("""CREATE TEMP TABLE audit_changed_case AS
                    SELECT p.serial,p.row_id AS previous,c.row_id AS current
                    FROM audit_previous_case p JOIN wo_audit_case c ON c.serial=p.serial
                    WHERE p.row_id IS NOT c.row_id""")
    return dict(conn.execute("""SELECT r.city,MIN(r.month) FROM wo_audit_row r
                                JOIN (SELECT previous AS id FROM audit_changed_case UNION SELECT current FROM audit_changed_case) c
                                  ON c.id=r.id WHERE r.city<>'' AND r.month<>'' GROUP BY r.city"""))


def _rebuild_base_quality(conn):
    conn.execute("""DELETE FROM wo_audit_quality WHERE reason IN
                   ('同流水号关键字段冲突，待核实','流水号、地市或归档时间缺失或无效，无法归集')""")
    conn.execute("""INSERT INTO wo_audit_quality(month,city,county,serial,fields,reason,rules,row_id)
                    SELECT month,city,county,r.serial,raw,'同流水号关键字段冲突，待核实',?,r.id
                    FROM wo_audit_row r JOIN wo_audit_case c ON c.serial=r.serial WHERE c.row_id IS NULL""",
                 (dump(tuple(RULES)),))
    for row in conn.execute("""SELECT id,month,city,county,serial,raw FROM wo_audit_row
                               WHERE serial='' OR city='' OR month=''"""):
        reasons = []
        raw = json.loads(row["raw"])
        if is_replacement(raw):
            continue
        for k,v in (("serial",row["serial"]),("city",row["city"]),("archived",row["month"])):
            if not v:
                reasons.append(k)
        conn.execute("""INSERT INTO wo_audit_quality(month,city,county,serial,fields,reason,rules,row_id)
                        VALUES(?,?,?,?,?,?,?,?)""",
                     (row["month"],row["city"],row["county"],row["serial"],
                      dump({HEADERS[k][0]:raw.get(k,"") for k in reasons}),
                      "流水号、地市或归档时间缺失或无效，无法归集",dump(tuple(RULES)),row["id"]))


def _city_records(conn, city):
    records = []
    ids = {}
    rows = conn.execute("""SELECT r.id,r.serial,r.month,r.raw FROM wo_audit_row r
                           JOIN wo_audit_case c ON c.row_id=r.id
                           WHERE r.city=? AND r.month<>'' ORDER BY r.month,r.serial""",(city,))
    for row in rows:
        records.append((row["serial"],city,row["month"],json.loads(row["raw"])))
        ids[row["serial"]] = row["id"]
    return records,ids


def _save_city_result(conn, month, city, result, ids):
    evidence_ids = {}
    for rule,hits in result.hits.items():
        inserts = []
        for serial,hit in hits.items():
            identity = id(hit.evidence)
            if identity not in evidence_ids:
                evidence_ids[identity] = conn.execute(
                    "INSERT INTO wo_audit_evidence(values_json,orders_json) VALUES(?,?)",
                    (dump(hit.evidence.values),dump(hit.evidence.members))).lastrowid
            inserts.append((month,city,hit.order.county,rule,serial,hit.reason,dump(hit.values),
                            evidence_ids[identity],ids[serial]))
        conn.executemany("""INSERT INTO wo_audit_hit(month,city,county,rule,serial,reason,values_json,evidence_id,row_id)
                            VALUES(?,?,?,?,?,?,?,?,?)""",inserts)
    conn.executemany("""INSERT INTO wo_audit_quality(month,city,county,serial,fields,reason,rules,row_id)
                        VALUES(?,?,?,?,?,?,?,?)""",
                     ((month,city,serial_county,serial,dump(fields),reason,dump(rules),ids[serial])
                      for serial,serial_county,fields,reason,rules in result.quality))


def _renumber_legacy_results(conn):
    # Retained rules have the same input scope and evidence. Move their original
    # rows to the new numbers before republishing the deduplicated summaries.
    conn.execute("CREATE TEMP TABLE audit_rule_numbers (old TEXT PRIMARY KEY, new TEXT NOT NULL)")
    conn.executemany("INSERT INTO audit_rule_numbers VALUES(?,?)", _LEGACY_RULE_NUMBERS.items())
    conn.execute("DELETE FROM wo_audit_hit WHERE rule NOT IN (SELECT old FROM audit_rule_numbers)")
    conn.execute("UPDATE wo_audit_hit SET rule='old-'||rule")
    conn.execute("""UPDATE wo_audit_hit SET rule=(
                    SELECT new FROM audit_rule_numbers WHERE old=substr(wo_audit_hit.rule,5))""")
    conn.execute("""UPDATE wo_audit_quality SET rules=(
                    SELECT json_group_array(n.new) FROM json_each(wo_audit_quality.rules) j
                    JOIN audit_rule_numbers n ON n.old=j.value)""")
    conn.execute("DELETE FROM wo_audit_quality WHERE rules='[]'")
    for row in conn.execute("SELECT month,city,county,counts FROM wo_audit_coverage").fetchall():
        counts = {}
        for key, value in json.loads(row["counts"]).items():
            prefix, separator, suffix = key.partition("_")
            if separator and re.fullmatch(r"R\d{2}", prefix):
                if prefix in _LEGACY_RULE_NUMBERS:
                    counts[_LEGACY_RULE_NUMBERS[prefix] + separator + suffix] = value
            else:
                counts[key] = value
        conn.execute("UPDATE wo_audit_coverage SET counts=? WHERE month=? AND city=? AND county=?",
                     (dump(counts), row["month"], row["city"], row["county"]))
    conn.execute("DELETE FROM wo_audit_evidence WHERE id NOT IN (SELECT evidence_id FROM wo_audit_hit)")
    conn.execute("DROP TABLE audit_rule_numbers")


def _recompute_same_type(conn):
    # If removing the terminal check resolves a previously disputed order, every
    # rule must be evaluated against the newly available order.
    if next(_enriched_cases(conn), None) is not None:
        _recompute(conn)
        return
    conn.execute("DELETE FROM wo_audit_hit WHERE rule='R04'")
    conn.execute("DELETE FROM wo_audit_quality WHERE rules=?",(dump(("R04",)),))
    conn.execute("""UPDATE wo_audit_quality SET rules=(
                       SELECT json_group_array(value) FROM json_each(wo_audit_quality.rules) WHERE value<>'R04'
                   ) WHERE instr(rules,'"R04"')>0 AND rules<>?""",(dump(tuple(RULES)),))
    conn.execute("""UPDATE wo_audit_coverage SET counts=json_remove(counts,
                    '$.R05_终端缺失','$.R04_分组字段缺失','$.R04_可参与')""")
    cities = [row[0] for row in conn.execute("SELECT DISTINCT city FROM wo_audit_coverage")]
    for city in cities:
        records,ids = _city_records(conn,city)
        for month in sorted({record[2] for record in records}):
            result = evaluate((record for record in records if record[2]<=month),month,same_type_only=True)
            _save_city_result(conn,month,city,result,ids)
            conn.executemany("""UPDATE wo_audit_coverage SET counts=json_patch(counts,?)
                               WHERE month=? AND city=? AND county=?""",
                             ((dump(counts),month,city,county) for county,counts in result.coverage.items()))
    conn.execute("DELETE FROM wo_audit_evidence WHERE id NOT IN (SELECT evidence_id FROM wo_audit_hit)")


def _recompute(conn, import_id=None):
    if import_id is None:
        for table in ("wo_audit_hit","wo_audit_quality","wo_audit_evidence","wo_audit_coverage"):
            conn.execute(f"DELETE FROM {table}")
    starts=_resolve_cases(conn,import_id)
    affected_months=set()
    if starts or import_id is None:
        _rebuild_school_exemptions(conn,affected_only=import_id is not None)
    for city,start in starts.items():
        if import_id is not None:
            affected_months.update(row[0] for row in conn.execute(
                "SELECT DISTINCT month FROM wo_audit_coverage WHERE city=? AND month>=?",(city,start)))
            for table in ("wo_audit_hit","wo_audit_quality","wo_audit_coverage"):
                conn.execute(f"DELETE FROM {table} WHERE city=? AND month>=?",(city,start))
        records,ids = _city_records(conn,city)
        # Earlier archives may participate in later rolling windows and construction overlaps.
        months=sorted({r[2] for r in records if r[2]>=start})
        affected_months.update(months)
        for month in months:
            result=evaluate((r for r in records if r[2]<=month),month)
            _save_city_result(conn,month,city,result,ids)
            conn.executemany("INSERT INTO wo_audit_coverage VALUES(?,?,?,?)",
                             ((month,city,county,dump(counts)) for county,counts in result.coverage.items()))
    if starts and import_id is not None:
        conn.execute("DELETE FROM wo_audit_evidence WHERE id NOT IN (SELECT evidence_id FROM wo_audit_hit)")
    _rebuild_base_quality(conn)
    return affected_months


def _date_range(start,end):
    if not (start or end):
        return None
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}",start) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}",end):
            raise ValueError
        a,b=date.fromisoformat(start),date.fromisoformat(end)
        if a>b:
            raise ValueError
        return [a.isoformat(),(b+timedelta(days=1)).isoformat()]
    except (ValueError,OverflowError):
        raise HTTPException(422,"请选择有效的完整归档数据起止日期") from None


def upload_parameters(filename, start, end):
    name=Path(filename).name
    suffix=Path(name).suffix.lower()
    if suffix not in {".xlsx",".xls"}:
        raise HTTPException(422,"请选择 .xlsx 或 .xls 工作簿")
    return name,suffix,_date_range(start,end)


def copy_upload(stream: BinaryIO, destination: BinaryIO):
    checksum=hashlib.sha256()
    length=0
    while chunk:=stream.read(1024*1024):
        length+=len(chunk)
        if length>MAX_UPLOAD_BYTES:
            raise HTTPException(413,"文件超过平台200MB导入上限")
        checksum.update(chunk)
        destination.write(chunk)
    return checksum.hexdigest()


def import_excel(stream: BinaryIO, filename: str, user, start="", end="", ip=None):
    name,suffix,claimed=upload_parameters(filename,start,end)
    UPLOAD_DIR.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=UPLOAD_DIR,suffix=suffix) as temp:
        digest=copy_upload(stream,temp)
        temp.flush()
        return _import_path(Path(temp.name),name,digest,user,claimed,ip)


def _import_path(path, filename, digest, user, claimed, ip, *, platform_path=None, progress=None):
    with _audit_connection(platform_path,timeout=600) as conn:
        conn.execute("BEGIN IMMEDIATE")
        result,action,valid_count=_apply_import(conn,path,filename,digest,user,claimed,progress)

    try:
        with connection(path=platform_path) as conn:
            conn.execute("UPDATE data_tables SET row_count=?,updated_at=? WHERE physical_table=? AND row_count<>?",
                         (valid_count,now_text(),PHYSICAL,valid_count))
            if action:
                summary=(f"读取{result['rows_read']}条工单，合并{result['unique_total']}个流水号"
                         if action=="work_order_audit.import" else "登记按归档时间的完整覆盖范围")
                actor=user if conn.execute("SELECT 1 FROM users WHERE id=?",(user["id"],)).fetchone() else None
                audit(conn,user=actor,action=action,object_type="work_order_import",object_id=result["id"],
                      ip_address=ip,summary=summary)
    except sqlite3.Error:
        # The audit batch is already committed. A platform-side logging error must not report it as failed.
        log.exception("Audit batch %s committed but could not update the platform log",result["id"])
    return result


def _apply_import(conn, path, filename, digest, user, claimed, progress):
    existing=conn.execute("SELECT id,metadata FROM wo_audit_import WHERE digest=?",(digest,)).fetchone()
    if existing:
        meta=json.loads(existing["metadata"])
        action=None
        if claimed and meta["can_confirm_coverage"] and meta["verified_range"]!=claimed:
            meta["verified_range"]=claimed
            conn.execute("UPDATE wo_audit_import SET metadata=? WHERE id=?",(dump(meta),existing["id"]))
            _publish_months(conn,set())
            action="work_order_audit.coverage"
        total,valid=conn.execute("SELECT COUNT(*),COUNT(row_id) FROM wo_audit_case").fetchone()
        return {**present_import_metadata(meta),"duplicate_file":True,"unique_total":total},action,valid
    cursor=conn.execute("""INSERT INTO wo_audit_import(digest,filename,created_at,created_by,metadata)
                           VALUES(?,?,?,?,?)""",(digest,filename,now_text(),user["id"],"{}"))
    identifier=cursor.lastrowid
    affected=Counter()
    months=Counter()
    valid_cities=set()
    batch=[]

    def flush():
        conn.executemany("""INSERT OR IGNORE INTO wo_audit_row(serial,fingerprint,city,county,month,raw)
                            VALUES(?,?,?,?,?,?)""",(r[3:] for r in batch))
        conn.executemany("""INSERT INTO wo_audit_source
                            SELECT ?,?,?,id FROM wo_audit_row WHERE serial=? AND fingerprint=?""",
                         (r[:5] for r in batch))
        batch.clear()

    def consume(sheet, i, raw):
        serial=text(raw.get("serial"))
        city=city_name(raw.get("city"))
        county=text(raw.get("county")) or UNKNOWN
        when=civil_time(raw.get("archived"))
        month=when.strftime("%Y-%m") if when else ""
        if city not in JIANGXI_CITIES:
            affected["unassigned_city"]+=1
            city=""
        if not month:
            affected["unassigned_month"]+=1
        if not serial:
            affected["missing_serial"]+=1
        if city:
            valid_cities.add(city)
        if month:
            months[month]+=1
        identity=fingerprint(raw) if serial else f"{identifier}:{sheet}:{i}"
        batch.append((identifier,sheet,i,serial,identity,city,county,month,dump(raw)))
        if len(batch)>=2048:
            flush()
    if progress:
        progress("reading")
    try:
        sheets=inspect_workbook(path,consume)
    except (ValueError, OSError, EOFError, KeyError, IndexError, BadZipFile, xlrd.XLRDError) as exc:
        raise HTTPException(422,"无法读取Excel结构，请确认文件格式和完整性") from exc
    flush()
    extent=Counter(s["status"] for s in sheets)
    rows_read=sum(s["rows"] for s in sheets)
    if progress:
        progress("auditing")
    changed_months=_recompute(conn,identifier) if rows_read else set()
    total,conflicts=conn.execute("SELECT COUNT(*),COALESCE(SUM(row_id IS NULL),0) FROM wo_audit_case").fetchone()
    imported_unique=conn.execute("""SELECT COUNT(DISTINCT r.serial) FROM wo_audit_source s
                                     JOIN wo_audit_row r ON r.id=s.row_id
                                     WHERE s.import_id=? AND r.serial<>''""",(identifier,)).fetchone()[0]
    missing_fields=any(s["status"]=="imported" and s.get("affected_rules") for s in sheets)
    can_confirm=bool(rows_read and not extent["review"] and not missing_fields and not affected and not conflicts)
    meta={"id":identifier,"filename":filename,"rows_read":rows_read,"unique_in_file":imported_unique,
          "unique_total":total,"conflicts":conflicts,"sheets":sheets,"sheet_count":len(sheets),
          "sheet_counts":{k:extent[k] for k in ("imported","skipped","review")},
          "state":"empty" if not rows_read else "partial" if extent["review"] or missing_fields else "imported",
          "can_confirm_coverage":can_confirm,"verified_range":claimed if can_confirm else None,
          "cities":sorted(valid_cities),"months":dict(months),"unassigned":dict(affected),
          "rule_catalog":AUDIT_RULES_MIGRATION}
    conn.execute("UPDATE wo_audit_import SET metadata=? WHERE id=?",(dump(meta),identifier))
    if progress:
        progress("publishing")
    _publish_months(conn,changed_months)
    source_months = set(months)
    if rows_read:
        source_months.update(row[0] for row in conn.execute("""SELECT DISTINCT r.month FROM wo_audit_row r
            JOIN (SELECT previous AS id FROM audit_changed_case UNION SELECT current FROM audit_changed_case) c
                ON c.id=r.id WHERE r.month<>''"""))
    conn.executemany("""INSERT INTO wo_audit_source_revision VALUES(?,1)
        ON CONFLICT(month) DO UPDATE SET revision=revision+1""",((month,) for month in source_months))
    return meta,"work_order_audit.import",total-conflicts


def present_import_metadata(meta):
    if meta.get("rule_catalog") == AUDIT_RULES_MIGRATION:
        return meta
    return {**meta, "rule_catalog": AUDIT_RULES_MIGRATION, "sheets": [
        {**sheet, "affected_rules": [_LEGACY_RULE_NUMBERS[rule] for rule in sheet.get("affected_rules", [])
                                     if rule in _LEGACY_RULE_NUMBERS]}
        for sheet in meta.get("sheets", [])
    ]}


def imports(user):
    if user["role"]!="admin":
        raise HTTPException(403,"只有管理员可查看导入记录")
    with _audit_connection(permissions=True) as conn:
        return [dict(present_import_metadata(json.loads(r[0])),created_at=r[1]) for r in conn.execute(
            "SELECT metadata,created_at FROM wo_audit_import ORDER BY id DESC LIMIT 30")]


def context(user):
    with _audit_connection(permissions=True) as conn:
        conn.execute("BEGIN")
        clauses,args=_scope(conn,user)
        rows=conn.execute(f"""SELECT a.month,a.n,v.revision,v.published_at FROM (
                        SELECT month,COALESCE(SUM(json_extract(coverage,'$.工单')),0) n
                        FROM wo_audit_month_summary WHERE {_where(clauses)} GROUP BY month) a
                        JOIN wo_audit_month_revision v ON v.month=a.month ORDER BY a.month DESC""",args)
        months=[dict(r) for r in rows]
        data_access.returned(len(months), ((m["month"], "", "") for m in months))
        current=now_text()[:7]
        default=next((r["month"] for r in months if r["month"]<current),
                     months[0]["month"] if months else "")
        is_admin = user["role"] == "admin"
        return {"months":months,"default_month":default,"rules":RULES,
                "can_import":is_admin,"can_view_quality":is_admin,"can_export_details":is_admin,
                "query_scope":hashlib.sha256(dump([user.get("id"),user["role"],clauses,args]).encode()).hexdigest()}


def _check_month(month):
    if not re.fullmatch(r"\d{4}-\d{2}",month):
        raise HTTPException(422,"请选择有效的归档月份")
    try:
        first=date.fromisoformat(month+"-01")
        if not 1900 <= first.year <= 2199:
            raise ValueError
        next_month=(first.replace(day=28)+timedelta(days=4)).replace(day=1)
        return first,next_month
    except (ValueError,OverflowError):
        raise HTTPException(422,"请选择有效的归档月份") from None


def _coverage_ranges(conn):
    ranges=defaultdict(list)
    for r in conn.execute("SELECT metadata FROM wo_audit_import"):
        info=json.loads(r[0])
        if info["verified_range"]:
            a,b=map(date.fromisoformat,info["verified_range"])
            for city in info["cities"]:
                ranges[city].append((a,b))
    return ranges


def _confirmed(conn,month,cities,ranges):
    first,end=_check_month(month)
    start=first-timedelta(days=30)
    result={}
    for c in cities:
        reached=start
        for left,right in sorted(ranges[c]):
            if left<=reached<right:
                reached=right
        result[c]=reached>=end and not conn.execute("""SELECT 1 FROM wo_audit_quality
                                 WHERE city=? AND month>=? AND month<=? AND reason LIKE '同流水号%' LIMIT 1""",
                              (c,start.strftime("%Y-%m"),month)).fetchone()
    return result


def _stored_months(conn):
    return {r[0] for r in conn.execute("SELECT month FROM wo_audit_coverage UNION SELECT month FROM wo_audit_month_revision")}


def _publish_months(conn, months):
    """Replace derived rows and their revision inside the same transaction as the data import."""
    rule_counts=",".join(f"'{rule}', COUNT(*) FILTER (WHERE rule='{rule}')" for rule in RULES)
    for month in sorted(months):
        for table in ("wo_audit_month_summary","wo_audit_month_staff","wo_audit_month_schools"):
            conn.execute(f"DELETE FROM {table} WHERE month=?",(month,))
        conn.execute(f"""WITH totals AS (
                       SELECT city,county,COUNT(DISTINCT serial) AS abnormal_count,json_object({rule_counts}) AS hits
                       FROM wo_audit_hit WHERE month=? GROUP BY city,county)
                       INSERT INTO wo_audit_month_summary
                       SELECT c.month,c.city,c.county,c.counts,COALESCE(t.hits,'{{}}'),COALESCE(t.abnormal_count,0)
                       FROM wo_audit_coverage c LEFT JOIN totals t USING(city,county) WHERE c.month=?""",(month,month))
        conn.execute(f"""WITH staff_hits AS (
                       SELECT h.month,h.city,h.county,h.serial,h.rule,
                         TRIM(json_extract(r.raw,'$.account'), ' ' || CHAR(9,10,13) || '　') AS account
                       FROM wo_audit_hit h JOIN wo_audit_row r ON r.id=h.row_id WHERE h.month=?)
                       INSERT INTO wo_audit_month_staff
                       SELECT month,city,county,account,COUNT(DISTINCT serial),json_object({rule_counts})
                       FROM staff_hits WHERE account NOT IN ('','#单元格错误') GROUP BY month,city,county,account""",(month,))
        conn.execute("""INSERT INTO wo_audit_month_schools
                         SELECT month,city,county,school_name,COUNT(*) FROM wo_audit_school_exemption
                         WHERE month=? GROUP BY month,city,county,school_name""",(month,))

    ranges=_coverage_ranges(conn)
    recorded={row['month']:row['confirmed'] for row in conn.execute("SELECT month,confirmed FROM wo_audit_month_revision")}
    for month in sorted(_stored_months(conn)|set(months)):
        confirmed=dump(_confirmed(conn,month,JIANGXI_CITIES,ranges))
        if month in months or recorded.get(month)!=confirmed:
            conn.execute("""INSERT INTO wo_audit_month_revision VALUES(?,1,?,?) ON CONFLICT(month) DO UPDATE SET
                            revision=revision+1,published_at=excluded.published_at,confirmed=excluded.confirmed""",
                         (month,now_text(),confirmed))


def summary(user,month,city=""):
    _check_month(month)
    with _audit_connection(permissions=True) as conn:
        conn.execute("BEGIN")
        data = _summary(conn,user,month,city,by_county=bool(city))
        data_access.returned(len(data["rows"]) + 1)
        return data


def _summary(conn, user, month, city="", *, by_county=False, county=""):
    clauses,args=_scope(conn,user,city,county)
    where=_where([*clauses,"month=?"])
    args.append(month)
    group=("city","county") if by_county else ("city",)
    found={}

    def region(name, region_city):
        return {"name":name,"city":region_city,"hits":dict.fromkeys(RULES,0),
                "coverage":Counter(),"abnormal_count":0}

    regions = []
    for row in conn.execute(f"SELECT city,county,coverage,hits,abnormal_count FROM wo_audit_month_summary WHERE {where}",args):
        regions.append((month,row["city"],row["county"]))
        key=tuple(row[c] for c in group)
        item=found.setdefault(key,region(key[-1],row["city"]))
        item["coverage"].update(json.loads(row["coverage"]))
        for rule,count in json.loads(row["hits"]).items():
            item["hits"][rule]+=count
        item["abnormal_count"]+=row["abnormal_count"]
    if not by_county:
        expected=([city] if city else JIANGXI_CITIES) if user["role"]=="admin" else (
            [city_name(user["city"])] if user["role"]=="city_uploader" else [])
        for name in expected:
            found.setdefault((name,),region(name,name))
    data_access.returned(len(found) + 1, regions)
    snapshot=conn.execute("SELECT confirmed FROM wo_audit_month_revision WHERE month=?",(month,)).fetchone()
    confirmed=json.loads(snapshot[0]) if snapshot else {}
    rows=sorted(found.values(),key=lambda r:(r['city'],r['name']==UNKNOWN,r['name']))
    total=region("区县合计" if by_county else "全省总计" if user["role"]=="admin" else "可见范围合计",city)
    for row in rows:
        coverage=row["coverage"]
        row["complete"]=confirmed.get(row["city"],False) and not (coverage["R04_分组字段缺失"] or coverage["稽核类型缺失"])
        archived=coverage["工单"]
        row["abnormal_rate"]=row["abnormal_count"]/archived if archived else None
        total["coverage"].update(coverage)
        for rule,count in row["hits"].items():
            total["hits"][rule]+=count
        # A serial belongs to one city/county after import deduplication.
        total["abnormal_count"]+=row["abnormal_count"]
    total["complete"]=bool(rows) and all(r["complete"] for r in rows)
    archived=total["coverage"]["工单"]
    total["abnormal_rate"]=total["abnormal_count"]/archived if archived else None
    return {"month":month,"city":city,"rows":rows,"total":total,"complete":total["complete"]}


def _audit_regions(conn, user, month, city, *, by_county, county=""):
    clauses,args=_scope(conn,user,city,county)
    where=_where([*clauses,"month=?"])
    params=[*args,month]
    columns="city,county" if by_county else "city"
    scope_rows = list(conn.execute(f"SELECT DISTINCT city,county FROM wo_audit_month_summary WHERE {where}", params))
    data_access.returned(len(scope_rows), ((month, row["city"], row["county"]) for row in scope_rows))
    areas = {tuple(row) if by_county else (row["city"],): 0 for row in scope_rows}
    if not by_county:
        for expected in (([city] if city else JIANGXI_CITIES) if user["role"]=="admin" else [city_name(user["city"])] if user["role"]=="city_uploader" else []):
            areas.setdefault((expected,),0)
    return areas,columns,where,params


def _region_count_rows(areas):
    return [{"city":key[0],"name":key[-1],"count":count}
            for key,count in sorted(areas.items(),key=lambda item:(item[0][0],item[0][-1]==UNKNOWN,item[0][-1]))]


def _school_summary(conn, user, month, city="", *, by_county=False, county=""):
    areas,columns,where,params=_audit_regions(conn,user,month,city,by_county=by_county,county=county)
    for row in conn.execute(f"SELECT {columns},SUM(count) FROM wo_audit_month_schools WHERE {where} GROUP BY {columns}",params):
        areas[tuple(row)[:-1]]=row[-1]
    return {"rows":_region_count_rows(areas),"total":sum(areas.values())}


def _schools(conn, user, month, city="", county=""):
    clauses,args=_scope(conn,user,city,county)
    where=_where([*clauses,"month=?"])
    return [dict(row) for row in conn.execute(
        f"""SELECT city,county,school_name AS name,count FROM wo_audit_month_schools
            WHERE {where}
            ORDER BY city,county,school_name=?,count DESC,school_name""",[*args,month,UNKNOWN_SCHOOL])]


def school_summary(user, month, city="", county=""):
    _check_month(month)
    with _audit_connection(permissions=True) as conn:
        conn.execute("BEGIN")
        if county:
            rows=_schools(conn,user,month,city,county)
            _observe_rows(rows, month)
            return {"rows":rows,"total":sum(row["count"] for row in rows)}
        data = _school_summary(conn,user,month,city,by_county=bool(city))
        data_access.returned(len(data["rows"]))
        return data


def _school_records(conn, where, params, *, page=None, size=None):
    limit="" if page is None else " LIMIT ? OFFSET ?"
    values=params if page is None else [*params,size,(page-1)*size]
    return conn.execute(f"""SELECT e.*,r.raw FROM (SELECT * FROM wo_audit_school_exemption WHERE {where}) e
                            JOIN wo_audit_row r ON r.id=e.row_id ORDER BY e.city,e.county,e.serial{limit}""",values)


def _school_addresses(row, raw):
    return {HEADERS[field][0]:raw[field] for field in json.loads(row["address_fields"])}


def school_details(user, month, city, county, page, size, school=""):
    _check_month(month)
    with _audit_connection(permissions=True) as conn:
        conn.execute("BEGIN")
        clauses,args=_scope(conn,user,city,county)
        if school:
            clauses.append("school_name=?")
            args.append(school)
        where=_where([*clauses,"month=?"])
        params=[*args,month]
        total=conn.execute(f"SELECT COUNT(*) FROM wo_audit_school_exemption WHERE {where}",params).fetchone()[0]
        rows=[]
        for row in _school_records(conn,where,params,page=page,size=size):
            raw=json.loads(row["raw"])
            addresses=_school_addresses(row,raw)
            rows.append({"id":row["row_id"],"serial":row["serial"],"city":row["city"],"county":row["county"],
                         "archived":raw["archived"],"school":row["school_name"],"rules":SCHOOL_EXEMPT_RULES,
                         "addresses":addresses if user["role"]=="admin" else _mask_details(addresses)})
    _observe_rows(rows, month)
    return {"total":total,"rows":rows}


def _staff_scope(conn, user, month, city, county=""):
    clauses,args=_scope(conn,user,city,county)
    return _where([*clauses,"month=?"]),[*args,month]


def staff_summary(user, month, city=""):
    _check_month(month)
    with _audit_connection(permissions=True) as conn:
        conn.execute("BEGIN")
        data = _staff_summary(conn,user,month,city,by_county=bool(city))
        data_access.returned(len(data["rows"]))
        return data


def _staff_summary(conn, user, month, city="", *, by_county=False, county=""):
    scopes,group,where,args=_audit_regions(conn,user,month,city,by_county=by_county,county=county)
    for row in conn.execute(f"""SELECT {group},COUNT(DISTINCT account) FROM wo_audit_month_staff
                                 WHERE {where} GROUP BY {group}""",args):
        scopes[tuple(row)[:-1]]=row[-1]
    total=conn.execute(f"SELECT COUNT(DISTINCT account) FROM wo_audit_month_staff WHERE {where}",args).fetchone()[0]
    return {"rows":_region_count_rows(scopes),"total":total}


def _staff_rank_rows(conn, where, args, *, page=1, size=None):
    counts=", ".join(f"SUM(json_extract(hits,'$.{rule}')) AS {rule}" for rule in RULES)
    limit="" if size is None else " LIMIT ? OFFSET ?"
    values=args if size is None else [*args,size,(page-1)*size]
    # One work-order serial belongs to exactly one city and county.
    rows=conn.execute(f"""SELECT account,GROUP_CONCAT(DISTINCT city) AS cities,
                GROUP_CONCAT(DISTINCT county) AS counties,
                GROUP_CONCAT(DISTINCT city || char(31) || county) AS regions,SUM(order_count) AS order_count,{counts}
                FROM wo_audit_month_staff WHERE {where} GROUP BY account ORDER BY order_count DESC,account{limit}""",values)
    for row in rows:
        yield {"regions": [tuple(region.split(chr(31), 1)) for region in row["regions"].split(",")],
               "account":row["account"],"cities":sorted(row["cities"].split(",")),
               "counties":sorted(row["counties"].split(",")),"order_count":row["order_count"],
               "hits":{rule:row[rule] for rule in RULES}}


def staff_rank(user, month, city, county, page, size):
    _check_month(month)
    with _audit_connection(permissions=True) as conn:
        conn.execute("BEGIN")
        where,args=_staff_scope(conn,user,month,city,county)
        total=conn.execute(f"SELECT COUNT(DISTINCT account) FROM wo_audit_month_staff WHERE {where}",args).fetchone()[0]
        rows = list(_staff_rank_rows(conn,where,args,page=page,size=size))
        regions = [(month, *region) for row in rows for region in row.pop("regions")]
        data_access.returned(len(rows), regions, (("main", "work_order_staff", row["account"]) for row in rows))
        return {"rows":rows,"total":total}


def _sources(conn, row_ids):
    if not row_ids:
        return {}
    rows=conn.execute(f"""SELECT row_id,i.filename,s.sheet,s.source_row FROM wo_audit_source s
                         JOIN wo_audit_import i ON i.id=s.import_id
                         WHERE row_id IN ({','.join('?' for _ in row_ids)})
                         ORDER BY s.import_id,s.sheet,s.source_row""",row_ids)
    result=defaultdict(list)
    for r in rows:
        result[r["row_id"]].append({"file":r["filename"],"sheet":r["sheet"],"row":r["source_row"]})
    return result


def _mask_access_number(value):
    number = str(value)
    if len(number) <= 4:
        return "****"
    start = (len(number) - 4) // 2
    return number[:start] + "****" + number[start+4:]


def _mask_details(value):
    """Redact sensitive fields throughout a response, including nested evidence."""
    if isinstance(value,list):
        return [_mask_details(item) for item in value]
    if not isinstance(value,dict):
        return value
    result = {}
    for key, item in value.items():
        if item is None or item == "":
            result[key] = item
        elif key in {"接入号码", "接入账号"}:
            result[key] = _mask_access_number(item)
        elif ("地址" in key and key != "地址来源") or key in {"小区","识别楼栋"}:
            address = str(item)
            result[key] = address[:7] + ("****" if len(address)>7 else "")
        elif key in {"经度","纬度","维度","坐标","本单经纬度","关联单经纬度",
                     "光猫","机顶盒","组网","终端标识","终端编号","终端序列号","备注"}:
            result[key] = "****"
        else:
            result[key] = _mask_details(item)
    return result


def hits(user,month,city,county,rule,page,size):
    _check_month(month)
    if rule not in RULES:
        raise HTTPException(422,"未知稽核指标")
    with _audit_connection(permissions=True) as conn:
        conn.execute("BEGIN")
        clauses,args=_scope(conn,user,city,county)
        clauses+=["month=?","rule=?"]
        args+=[month,rule]
        where=_where(clauses)
        total=conn.execute(f"SELECT COUNT(*) FROM wo_audit_hit WHERE {where}",args).fetchone()[0]
        records=conn.execute(f"""SELECT h.id,h.rule,h.serial,h.city,h.county,h.reason,h.row_id,
                                        h.values_json AS local_values,e.values_json AS shared_values
                                 FROM wo_audit_hit h JOIN wo_audit_evidence e ON e.id=h.evidence_id
                                 WHERE {where} ORDER BY h.serial LIMIT ? OFFSET ?""",
                             args+[size,(page-1)*size]).fetchall()
        sources=_sources(conn,[r["row_id"] for r in records])
        output=[]
        for r in records:
            values=json.loads(r["shared_values"])|json.loads(r["local_values"])
            key_fields=("起始时间","结束时间","跨度秒","报钟时间","有效工单数","最大相容组工单数",
                        "距离米","不同接入号码数","不同楼栋数","不同工单数",
                        "重叠时段","调度次数")
            item={k:r[k] for k in ("id","rule","serial","city","county","reason")}
            output.append(dict(item,sources=sources[r["row_id"]] if user["role"]=="admin" else [],basis={k:values[k] for k in key_fields if k in values}))
        _observe_rows(output, month)
        result = {"total":total,"rows":output}
        return result if user["role"] == "admin" else _mask_details(result)


def _visible_members(conn,user,city,members):
    clauses,args=_scope(conn,user,city)
    visible={}
    for offset in range(0,len(members),400):
        group=members[offset:offset+400]
        ph=','.join('?' for _ in group)
        rows=conn.execute(f"""SELECT r.id,r.serial,r.city,r.county,r.month FROM wo_audit_case c
                              JOIN wo_audit_row r ON r.id=c.row_id
                              WHERE {_where(clauses)} AND c.serial IN ({ph})""",args+group)
        visible.update((r["serial"],r) for r in rows)
    return visible


def _display_raw_fields(raw):
    return {HEADERS[field][0]:value for field,value in raw.items()}


def _restrict_evidence(values, serial, visible):
    if "双方工单" in values:
        values["双方工单"]=[r for r in values["双方工单"] if r["工单"]==serial or r["工单"] in visible]
    if "参照组流水号" in values:
        values["参照组流水号"]=[r for r in values["参照组流水号"] if r==serial or r in visible]
    if values.get("超限关联流水号") and values["超限关联流水号"] not in visible:
        values.pop("超限关联流水号")
        values.pop("关联单经纬度",None)


_DETAIL_COLUMNS = {
    "archived":"归档时间", "number":"接入号码", "access_account":"接入账号", "account":"装维账号",
    "product":"产品类型", "order_type":"PBOSS订单类型", "business_type":"PBOSS业务类型",
    "address":"安装地址", "standard":"人工干预标准地址",
}
_DETAIL_FIELD_KEYS = ("lon", "lat", "clock")
_DETAIL_SHEET_LIMIT = 1_048_575  # Reserve the first row for the column headings.


def _excel_cell(sheet, value):
    if not isinstance(value,str):
        return value
    cleaned=ILLEGAL_CHARACTERS_RE.sub("",value)
    if len(cleaned)>32767:
        cleaned=cleaned[:32759]+"…（已截断）"
    cell=WriteOnlyCell(sheet,value=cleaned)
    cell.data_type="s"  # Source text must stay literal, including Excel formula prefixes.
    return cell


def _append_audit_header(sheet, headers):
    header=[]
    for value in headers:
        cell=_excel_cell(sheet,value)
        cell.font=Font(bold=True,color="FFFFFF")
        cell.fill=PatternFill("solid",fgColor="174A83")
        cell.alignment=Alignment(wrap_text=True,vertical="center")
        header.append(cell)
    sheet.append(header)


def _audit_sheet(workbook, title, headers, widths):
    sheet=workbook.create_sheet(title)
    sheet.freeze_panes="D2"
    for index,width in enumerate(widths,1):
        sheet.column_dimensions[get_column_letter(index)].width=width
    sheet.row_dimensions[1].height=30
    _append_audit_header(sheet,headers)
    return sheet


def _export_summary(workbook, month, data, *, by_county):
    location=["地市","区县"] if by_county else ["地市"]
    sheet=_audit_sheet(workbook,"区县汇总" if by_county else "地市汇总",
                       ["归档月份",*location,"归档工单","覆盖状态",*(f"{r} {name}" for r,name in RULES.items()),
                        "异常工单总计","异常工单占比","符合稽核范围工单"],
                       [13,*([20]*len(location)),14,14,*([17]*len(RULES)),16,17,20])
    for row in [*data["rows"],data["total"]]:
        archived=row["coverage"]["工单"]
        coverage="覆盖已确认" if row["complete"] else "试算" if archived else "暂无归档数据"
        area=[row["city"],row["name"]] if by_county else [row["name"]]
        rate=WriteOnlyCell(sheet,value=row["abnormal_rate"])
        rate.number_format="0.00%"
        sheet.append([*(_excel_cell(sheet,v) for v in (month,*area,archived,coverage)),
                      *(row["hits"][r] for r in RULES),row["abnormal_count"],rate,row["coverage"].get("参与稽核",0)])
    _record_sheet(sheet, len(data["rows"]) + 1)


def _export_reference_scope(conn, where, args, city, county):
    visible = set()
    checked = set()
    evidence = conn.execute(f"""SELECT e.orders_json FROM wo_audit_evidence e JOIN (
        SELECT DISTINCT evidence_id FROM wo_audit_hit WHERE {where}
        ) h ON h.evidence_id=e.id""", args)
    region = [(field, value) for field, value in (("city", city), ("county", county)) if value]
    clause = "".join(f" AND r.{field}=?" for field, _ in region)
    filters = [value for _, value in region]
    for group in evidence:
        orders = [serial for serial in json.loads(group[0]) if serial not in checked]
        for start in range(0, len(orders), 400):
            batch = orders[start:start+400]
            checked.update(batch)
            markers = ",".join("?" for _ in batch)
            rows = conn.execute(f"""SELECT r.serial FROM wo_audit_case c
                JOIN wo_audit_row r ON r.id=c.row_id WHERE c.serial IN ({markers}){clause}""",
                [*batch,*filters])
            visible.update(row["serial"] for row in rows)
    return visible


def _export_hits(workbook, conn, month, where, args, visible):
    records=conn.execute(f"""SELECT h.*, r.raw, e.values_json AS shared, e.orders_json AS related
                             FROM (SELECT * FROM wo_audit_hit WHERE {where}) h
                             JOIN wo_audit_row r ON r.id=h.row_id JOIN wo_audit_evidence e ON e.id=h.evidence_id
                             ORDER BY h.city,h.county,h.rule,h.serial""",args)
    headers=["归档月份","地市","区县","规则编号","指标","工单流水号",*_DETAIL_COLUMNS.values(),
             "命中原因","计算依据","关联工单号","数据来源",*(HEADERS[key][0] for key in _DETAIL_FIELD_KEYS)]
    widths=[13,14,16,11,22,26,21,18,18,17,17,18,18,38,38,36,50,36,36,19,19,21]
    sheet=_audit_sheet(workbook,"命中工单明细",headers,widths)
    count=0
    first_on_sheet = 0
    while batch:=records.fetchmany(400):
        _observe_rows(batch, month)
        origins=_sources(conn,list({row["row_id"] for row in batch}))
        for row in batch:
            if count and count % _DETAIL_SHEET_LIMIT == 0:
                _record_sheet(sheet, count - first_on_sheet)
                first_on_sheet = count
                sheet=_audit_sheet(workbook,f"命中工单明细（{count//_DETAIL_SHEET_LIMIT+1}）",headers,widths)
            raw=json.loads(row["raw"])
            fields={label:raw.get(key,"") for key,label in _DETAIL_COLUMNS.items()}
            evidence=json.loads(row["shared"])|json.loads(row["values_json"])
            related=json.loads(row["related"])
            if visible is not None:
                related = [serial for serial in related if serial in visible]
                _restrict_evidence(evidence, row["serial"], visible)
            references = "、".join(serial for serial in related if serial != row["serial"])
            source="\n".join(f"{s['file']} / {s['sheet']} / 第{s['row']}行" for s in origins[row["row_id"]])
            basis="\n".join(f"{label}：{dump(value) if isinstance(value,(list,dict)) else value}" for label,value in evidence.items())
            values=(month,row["city"],row["county"],row["rule"],RULES[row["rule"]],row["serial"],
                    *fields.values(),row["reason"],basis,references,source,
                    *(raw.get(key, "") for key in _DETAIL_FIELD_KEYS))
            sheet.append([_excel_cell(sheet,v) for v in values])
            count+=1
    _record_sheet(sheet, count - first_on_sheet)
    return count


def _export_school(workbook, conn, user, month, cities, counties, schools, where, args):
    widths=[13,16,18,26,32,36,38,34,30]
    sheet=_audit_sheet(workbook,"学校地址豁免",["归档月份","地市","区县","豁免工单数","学校名称"],widths)
    rows=[(month,r["city"],"地市小计",r["count"]) for r in cities["rows"]]
    rows.extend((month,r["city"],r["name"],r["count"]) for r in counties["rows"])
    rows.extend((month,r["city"],r["county"],r["count"],r["name"]) for r in schools)
    rows.append((month,"范围合计","",cities["total"]))
    for row in rows:
        sheet.append([_excel_cell(sheet,v) for v in row])
    if user["role"]!="admin":
        _record_sheet(sheet, len(rows))
        return

    sheet.append([])
    headers=["归档月份","地市","区县","工单流水号","归档时间","命中的安装地址","命中的人工干预标准地址","豁免规则","学校名称"]
    _append_audit_header(sheet,headers)
    rule_text="、".join(SCHOOL_EXEMPT_RULES)
    row_number=len(rows)+3
    part=1
    data_rows = len(rows)
    for row in _school_records(conn,where,args):
        if row_number>_DETAIL_SHEET_LIMIT:
            _record_sheet(sheet, data_rows)
            data_rows = 0
            part+=1
            sheet=_audit_sheet(workbook,f"学校地址豁免（{part}）",headers,widths)
            row_number=1
        raw=json.loads(row["raw"])
        addresses=_school_addresses(row,raw)
        values=(month,row["city"],row["county"],row["serial"],raw["archived"],
                addresses.get(HEADERS["address"][0],""),addresses.get(HEADERS["standard"][0],""),rule_text,row["school_name"])
        sheet.append([_excel_cell(sheet,v) for v in values])
        row_number+=1
        data_rows += 1
        _observe_rows([row], month)
    _record_sheet(sheet, data_rows)


def _export_staff(workbook, conn, user, month, cities, counties, where, args):
    sheet=_audit_sheet(workbook,"人员汇总",["归档月份","汇总层级","地市","区县","涉及装维人数"],
                       [13,15,16,18,17])
    rows=[(month,"地市",r["city"],None,r["count"]) for r in cities["rows"]]
    rows.extend((month,"区县",r["city"],r["name"],r["count"]) for r in counties["rows"])
    rows.append((month,"范围合计",None,None,cities["total"]))
    for row in rows:
        sheet.append([_excel_cell(sheet,v) for v in row])

    _record_sheet(sheet, len(rows))
    if user["role"]!="admin":
        return
    title="装维个人稽核情况"
    headers=["归档月份","装维工号","地市","区县","命中工单总数",*(f"{rule} {label}" for rule,label in RULES.items())]
    widths=[13,22,18,25,18,*([18]*len(RULES))]
    sheet=_audit_sheet(workbook,title,headers,widths)
    data_rows = 0
    for index,row in enumerate(_staff_rank_rows(conn,where,args)):
        if index and index % _DETAIL_SHEET_LIMIT == 0:
            _record_sheet(sheet, data_rows)
            data_rows = 0
            sheet=_audit_sheet(workbook,f"{title}（{index//_DETAIL_SHEET_LIMIT+1}）",headers,widths)
        values=(month,row["account"],"、".join(row["cities"]),"、".join(row["counties"]),row["order_count"],
                *(row["hits"][rule] for rule in RULES))
        sheet.append([_excel_cell(sheet,v) for v in values])
        data_rows += 1
    _record_sheet(sheet, data_rows)


def _record_sheet(sheet, count):
    if event := data_access.state.get():
        event.sheets[sheet.title] = count


def export_workbook(user, month, ip=None, city="", county=""):
    _check_month(month)
    path = None
    try:
        with _audit_connection(permissions=True) as conn:
            conn.execute("BEGIN")
            where, args = _staff_scope(conn, user, month, city, county)
            cities = _summary(conn,user,month,city,county=county)
            counties = _summary(conn,user,month,city,by_county=True,county=county)
            school_city = _school_summary(conn,user,month,city,county=county)
            school_county = _school_summary(conn,user,month,city,by_county=True,county=county)
            staff_city = _staff_summary(conn,user,month,city,county=county)
            staff_county = _staff_summary(conn,user,month,city,by_county=True,county=county)
            schools = _schools(conn,user,month,city,county)
            total = sum(len(summary["rows"]) for summary in (
                cities, counties, school_city, school_county, staff_city, staff_county,
            )) + len(schools) + 4
            data_access.check_export_rows(total, data_access.export_limit(user))
            workbook=Workbook(write_only=True)
            _export_summary(workbook,month,cities,by_county=False)
            _export_summary(workbook,month,counties,by_county=True)
            count = 0
            if user["role"] == "admin":
                visible = _export_reference_scope(conn,where,args,city,county) if city or county else None
                count = _export_hits(workbook,conn,month,where,args,visible)
            _export_school(workbook,conn,user,month,school_city,school_county,schools,where,args)
            _export_staff(workbook,conn,user,month,staff_city,staff_county,where,args)
            if event := data_access.state.get():
                data_access.returned(sum(event.sheets.values()))
            path = data_access.save_workbook(workbook)
        with connection() as conn:
            audit(conn,user=user,action="work_order_audit.export",object_type="work_order_audit",object_id=month,ip_address=ip,
                  summary=f"导出{month}工单异常稽核，{count}条命中明细")
    except BaseException:
        if path is not None:
            path.unlink(missing_ok=True)
        raise
    return path, f"工单异常稽核_{month}.xlsx"


def detail(user,hit_id,page,size):
    with _audit_connection(permissions=True) as conn:
        conn.execute("BEGIN")
        clauses,args=_scope(conn,user)
        row=conn.execute(f"SELECT * FROM wo_audit_hit WHERE {_where(clauses)} AND id=?",args+[hit_id]).fetchone()
        if not row:
            raise HTTPException(404,"工单明细不存在或无访问权限")
        evidence=conn.execute("SELECT * FROM wo_audit_evidence WHERE id=?",(row["evidence_id"],)).fetchone()
        values=json.loads(evidence["values_json"])|json.loads(row["values_json"])
        ids=list(dict.fromkeys(json.loads(evidence["orders_json"])))
        ids=[i for i in ids if i!=row["serial"]]
        visible=_visible_members(conn,user,row["city"],ids)
        visible_ids=[i for i in ids if i in visible]
        selected=[visible[i] for i in visible_ids[(page-1)*size:page*size]]
        _restrict_evidence(values, row["serial"], {item["serial"] for item in selected})
        row_ids = [row["row_id"], *(item["id"] for item in selected)]
        sources = _sources(conn, row_ids)
        raw_rows = {item["id"]: json.loads(item["raw"]) for item in conn.execute(
            f"SELECT id, raw FROM wo_audit_row WHERE id IN ({','.join('?' for _ in row_ids)})", row_ids
        )}
        raw = raw_rows[row["row_id"]]
        related=[]
        for item in selected:
            member_raw = raw_rows[item["id"]]
            item_values={HEADERS[k][0]:member_raw.get(k,"") for k in
                         ("archived","clock","ended","number","modem","stb","mesh","lat","lon")}
            related.append({"serial":item["serial"],"city":item["city"],"county":item["county"],
                            "month":item["month"],"values":item_values,"raw":_display_raw_fields(member_raw),
                            "sources":sources[item["id"]] if user["role"]=="admin" else []})
        result = {"id":row["id"],"rule":row["rule"],"serial":row["serial"],"city":row["city"],"county":row["county"],
                  "month":row["month"],"reason":row["reason"],"values":values,
                  "raw":_display_raw_fields(raw),"sources":sources[row["row_id"]] if user["role"]=="admin" else [],
                  "related":related,"related_total":len(visible_ids),"restricted_related":len(visible_ids)!=len(ids)}
        _observe_rows([row], related=related)
        return result if user["role"] == "admin" else _mask_details(result)


def quality(user,month,city,county,page,size,unassigned):
    if user["role"] != "admin":
        raise HTTPException(403,"只有管理员可查看数据质量异常")
    _check_month(month)
    with _audit_connection(permissions=True) as conn:
        conn.execute("BEGIN")
        clauses,args=_scope(conn,user,city,county)
        current_where=_where(clauses+["month=?"])
        coverage=Counter()
        for r in conn.execute(f"SELECT counts FROM wo_audit_coverage WHERE {current_where}",args+[month]):
            coverage.update(json.loads(r[0]))
        where=_where(clauses+["month=?" if not unassigned else "(month=? OR city='')"])
        args+=["" if unassigned else month]
        total=conn.execute(f"SELECT COUNT(*) FROM wo_audit_quality WHERE {where}",args).fetchone()[0]
        rows=conn.execute(f"SELECT * FROM wo_audit_quality WHERE {where} ORDER BY serial,id LIMIT ? OFFSET ?",
                          args+[size,(page-1)*size]).fetchall()
        sources=_sources(conn,[r["row_id"] for r in rows])
        output=[]
        for r in rows:
            fields=json.loads(r["fields"])
            if r["reason"].startswith("同流水号"):
                fields={HEADERS[k][0]:v for k,v in fields.items()}
            output.append(dict(r,fields=fields,rules=json.loads(r["rules"]),sources=sources[r["row_id"]]))
        _observe_rows(rows, month)
        return {"total":total,"rows":output,"coverage":coverage}
