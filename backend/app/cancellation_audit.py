"""Cancellation-audit snapshots, scoped reports, evidence and exports."""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from collections import defaultdict
from pathlib import Path

from fastapi import HTTPException
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill

from . import cancellation_import as parser, data_access, db, work_order_audit
from .data_scope import RowScope

MAX_UPLOAD_BYTES = int(os.getenv("CANCELLATION_MAX_UPLOAD_BYTES", str(512 * 1024**2)))
REPORT_VERSION = 1
MATCH_METRICS = ("recovered", "grab", "transfer", "resource")
RANK_SPECS = (
    ("counties", "county", 10, 25, 1, None), ("halls", "hall", 10, 30, 1, None),
    ("staff", "account", 20, 30, 10, None),
    *((reason, "account", 10, 0, 10, reason) for reason in ("前台原因", "用户原因", "网络原因", "建设原因")),
)
FIELDS = ("serial city county number product order_type business_type result month archived created ended deadline "
          "reason address address_key access hall staff account product_mask reason_category").split()
METRICS = {
    "repeat2": "同账号同业务类型撤单2次",
    "repeat3": "同账号同业务类型撤单3次及以上",
    "recovered": "撤单回捞成功数",
    "near_deadline": "疑似规避超时撤单",
    "grab": "疑似抢单撤单",
    "transfer": "应转派但撤单数量",
    "resource": "资源原因不规范撤单数",
}
DEFINITIONS = {
    "repeat2": "同地市（下钻时同区县）、同接入号码、同产品及订单类型，归档月内恰好2张失败工单，按组合计数。",
    "repeat3": "同地市（下钻时同区县）、同接入号码、同产品及订单类型，归档月内至少3张失败工单，按组合计数。",
    "recovered": "撤单归档后存在同接入号码、同产品、同订单类型的成功归档工单，按接入号码去重计数。",
    "near_deadline": "最后一次上门安装结束时间处于完成时限前1小时内（含边界）。",
    "grab": "在同地市内，撤单归档后48小时内（含边界）存在同接入号码、同产品类型、同订单类型的成功归档工单，且两单受理营业厅名称均有值、名称不同。按撤单流水号去重，区县按原撤单归属统计。",
    "transfer": "满足疑似抢单撤单条件，且原单、成功单的有效装维账号不同，按撤单流水号去重。",
    "resource": "建设或网络原因撤单前，在同安装地址、同产品、同接入方式已有安装成功工单，按撤单流水号去重。成功单的最后一次上门安装结束时间须早于撤单的该时间。",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS cancellation_runs (
  id INTEGER PRIMARY KEY, filename TEXT NOT NULL, digest TEXT NOT NULL,
  file_key TEXT NOT NULL, created_by INTEGER NOT NULL, created_at TEXT NOT NULL,
  finished_at TEXT, status TEXT NOT NULL, stage TEXT NOT NULL,
  metadata TEXT, error TEXT, bytes INTEGER NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS cancellation_active_digest ON cancellation_runs(digest)
  WHERE status IN ('queued','running','succeeded');
CREATE TABLE IF NOT EXISTS cancellation_orders (
  id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL REFERENCES cancellation_runs(id),
  serial TEXT NOT NULL, city TEXT NOT NULL, county TEXT NOT NULL,
  number TEXT NOT NULL, product TEXT NOT NULL, order_type TEXT NOT NULL, business_type TEXT NOT NULL,
  result INTEGER NOT NULL CHECK(result IN (0,1)), month TEXT NOT NULL,
  archived INTEGER NOT NULL, created INTEGER, ended INTEGER, deadline INTEGER,
  reason TEXT NOT NULL, address TEXT NOT NULL, address_key TEXT NOT NULL, access TEXT NOT NULL,
  hall TEXT NOT NULL, staff TEXT NOT NULL, account TEXT NOT NULL,
  product_mask INTEGER NOT NULL, reason_category INTEGER NOT NULL,
  sheet TEXT NOT NULL, source_row INTEGER NOT NULL,
  UNIQUE(run_id, serial)
);
CREATE INDEX IF NOT EXISTS cancellation_region ON cancellation_orders(run_id,month,city,county,result);
CREATE INDEX IF NOT EXISTS cancellation_business ON cancellation_orders(run_id,city,number,product,business_type,result,archived);
CREATE INDEX IF NOT EXISTS cancellation_order ON cancellation_orders(run_id,city,number,product,order_type,result,archived);
CREATE INDEX IF NOT EXISTS cancellation_address ON cancellation_orders(run_id,city,address_key,product,access,result,ended);
CREATE TABLE IF NOT EXISTS cancellation_report_months (
  run_id INTEGER NOT NULL, month TEXT NOT NULL, version INTEGER NOT NULL,
  PRIMARY KEY(run_id,month)
);
CREATE TABLE IF NOT EXISTS cancellation_report_regions (
  run_id INTEGER NOT NULL, month TEXT NOT NULL, city TEXT NOT NULL, county TEXT NOT NULL,
  total INTEGER NOT NULL, report TEXT NOT NULL, PRIMARY KEY(run_id,month,city,county)
);
CREATE TABLE IF NOT EXISTS cancellation_report_ranks (
  run_id INTEGER NOT NULL, month TEXT NOT NULL, kind TEXT NOT NULL, city TEXT NOT NULL, county TEXT NOT NULL,
  name TEXT NOT NULL, total INTEGER NOT NULL, failed INTEGER NOT NULL,
  PRIMARY KEY(run_id,month,kind,city,county,name)
);
CREATE TABLE IF NOT EXISTS cancellation_report_repeats (
  run_id INTEGER NOT NULL, month TEXT NOT NULL, city TEXT NOT NULL, county TEXT NOT NULL,
  number TEXT NOT NULL, product TEXT NOT NULL, order_type TEXT NOT NULL, n INTEGER NOT NULL,
  PRIMARY KEY(run_id,month,city,county,number,product,order_type)
);
CREATE TABLE IF NOT EXISTS cancellation_report_matches (
  run_id INTEGER NOT NULL, month TEXT NOT NULL, city TEXT NOT NULL, county TEXT NOT NULL,
  metric TEXT NOT NULL, subject TEXT NOT NULL, evidence_county TEXT NOT NULL,
  PRIMARY KEY(run_id,month,city,county,metric,subject,evidence_county)
);
"""


def db_path(platform_path=None):
    return (platform_path or db.DB_PATH).with_name("cancellation-audit.db")


def initialize(platform_path=None):
    with db.connection(path=db_path(platform_path), timeout=120) as conn:
        conn.executescript(SCHEMA)
        pending = conn.execute("""SELECT DISTINCT o.run_id,o.month FROM cancellation_orders o
            JOIN cancellation_runs r ON r.id=o.run_id AND r.status='succeeded'
            LEFT JOIN cancellation_report_months p ON p.run_id=o.run_id AND p.month=o.month
            WHERE COALESCE(p.version,0)<>? ORDER BY o.run_id,o.month""", (REPORT_VERSION,)).fetchall()
        for run, month in pending:
            conn.execute("BEGIN IMMEDIATE")
            published = conn.execute("SELECT version FROM cancellation_report_months WHERE run_id=? AND month=?",
                                     (run, month)).fetchone()
            if not published or published[0] != REPORT_VERSION:
                publish_report(conn, run, month)
            conn.commit()


def dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def scope_for(user):
    # Same explicit row-level authorization as the adjacent work-order audit.
    # The new module is not exposed as a generic raw table.
    with db.connection() as conn:
        scope = work_order_audit.work_scope(conn, user, schema="main")
    data_access.set_scope({"mode": scope.mode, "cities": scope.cities, "counties": scope.counties},
                          {"mode": scope.mode, "cities": scope.cities, "counties": scope.counties})
    return scope


def authorize_region(scope, city="", county=""):
    if county and not city:
        raise HTTPException(422, "请选择区县所属地市")
    if city and scope.cities and city not in scope.cities:
        raise HTTPException(403, "当前账号无权查看该地市")
    if county and scope.counties and county not in scope.counties:
        raise HTTPException(403, "当前账号无权查看该区县")


def _filter(scope, run, city="", county="", month="", alias=""):
    authorize_region(scope, city, county)
    prefix = alias + "." if alias else ""
    clauses, args = scope.conditions({"地市": "city", "区县": "county"}, alias=prefix)
    clauses.insert(0, prefix + "run_id=?")
    args.insert(0, run)
    for k, v in (("city", city), ("county", county), ("month", month)):
        if v:
            clauses.append(prefix + k + "=?")
            args.append(v)
    return " AND ".join(clauses), args


def _ready(conn, scope, run, month):
    work_order_audit._check_month(month)
    if not conn.execute("SELECT 1 FROM cancellation_runs WHERE id=? AND status='succeeded'", (run,)).fetchone():
        raise HTTPException(404, "该批次不存在或尚未完成分析")
    where, args = _filter(scope, run, month=month)
    if not conn.execute(f"SELECT 1 FROM cancellation_report_regions WHERE {where} AND county<>'' LIMIT 1", args).fetchone():
        raise HTTPException(404, "该批次及月份没有授权范围内的数据")


def context(user):
    scope = scope_for(user)
    with db.connection(path=db_path()) as conn:
        # No filename, import totals or unfiltered metadata for a restricted user.
        clauses, args = scope.conditions({"地市": "city", "区县": "county"}, alias="o.")
        where = " AND ".join(["r.status='succeeded'", *clauses])
        rows = conn.execute(f"""SELECT r.id,r.filename,r.finished_at,o.month,SUM(o.total) count
            FROM cancellation_runs r JOIN cancellation_report_regions o ON o.run_id=r.id
            WHERE {where} AND o.county<>'' GROUP BY r.id,o.month ORDER BY r.id DESC,o.month DESC""", args)
        runs = {}
        for r in rows:
            entry = runs.setdefault(r["id"], {"id": r["id"],
                "label": r["filename"] if user["role"] == "admin" else f"分析批次 #{r['id']}",
                "finished_at": r["finished_at"], "months": []})
            entry["months"].append({"month": r["month"], "count": r["count"]})
        data_access.returned(len(runs))
        return {"runs": list(runs.values()), "can_import": user["role"] == "admin",
                "scope_label": "全省" if scope.mode == "admin" else "授权范围",
                "max_upload_bytes": MAX_UPLOAD_BYTES, "metrics": METRICS, "definitions": DEFINITIONS}


def insert_order(conn, run, record, sheet, source_row):
    values = tuple(record[f] for f in FIELDS)
    columns = ",".join(["run_id", *FIELDS, "sheet", "source_row"])
    marks = ",".join("?" for _ in range(len(FIELDS) + 3))
    cur = conn.execute(f"INSERT OR IGNORE INTO cancellation_orders({columns}) VALUES({marks})",
                       (run, *values, sheet, source_row))
    if cur.rowcount:
        return True
    old = conn.execute(f"SELECT {','.join(FIELDS)} FROM cancellation_orders WHERE run_id=? AND serial=?",
                       (run, record["serial"])).fetchone()
    if old is None or tuple(old) != values:
        raise HTTPException(422, f"工作表 {sheet} 第{source_row}行存在重复流水号但字段不一致，请核对源文件")
    return False


def _rate(n, d):
    return n / d if d else None


def _empty(city, county=""):
    return {"city": city, "county": county, "total": 0, "success": 0, "failed": 0,
            "products": [{"name": name, "total": 0, "failed": 0} for name in parser.PRODUCTS],
            "reasons": [{"name": name, "failed": 0} for name in parser.REASONS],
            "anomalies": dict.fromkeys(METRICS, 0)}


def _finish(row):
    row["rate"] = _rate(row["failed"], row["total"])
    for p in row["products"]:
        p["rate"] = _rate(p["failed"], p["total"])
    for r in row["reasons"]:
        r["rate"] = _rate(r["failed"], row["failed"])
    return row


def _sum(rows, label):
    total = _empty(label)
    for row in rows:
        for k in ("total", "success", "failed"):
            total[k] += row[k]
        for i, p in enumerate(row["products"]):
            for k in ("total", "failed"):
                total["products"][i][k] += p[k]
        for i, r in enumerate(row["reasons"]):
            total["reasons"][i]["failed"] += r["failed"]
        for k, v in row["anomalies"].items():
            total["anomalies"][k] += v
    return _finish(total)


def _cte(scope, run, month, city="", county=""):
    authorize_region(scope, city, county)
    where, args = _filter(scope, run, city)
    # All months in this upload are available for historical / subsequent matches.
    # County drill-down limits the original cancellation, not the citywide search for a later order.
    main_county = " AND county=?" if county else ""
    return (f"WITH eligible AS NOT MATERIALIZED (SELECT * FROM cancellation_orders WHERE {where}), "
            f"current_rows AS NOT MATERIALIZED (SELECT * FROM eligible WHERE month=?{main_county}), "
            "failed AS NOT MATERIALIZED (SELECT * FROM current_rows WHERE result=0) ",
            [*args, month, *([county] if county else [])])


def _pair_conditions(metric, by_county):
    region = "s.city=f.city" + (" AND s.county=f.county" if by_county else "")
    valid_number = "f.number<>'' AND s.number=f.number AND s.product=f.product"
    if metric == "recovered":
        return f"{region} AND {valid_number} AND s.order_type=f.order_type AND s.archived>f.archived"
    if metric in {"grab", "transfer"}:
        condition = (f"s.city=f.city AND {valid_number} AND s.order_type=f.order_type "
                     "AND s.archived>f.archived AND s.archived<=f.archived+172800 "
                     "AND f.hall<>'' AND s.hall<>'' AND s.hall<>f.hall")
        if metric == "transfer":
            condition += " AND f.account<>'' AND s.account<>'' AND s.account<>f.account"
        return condition
    if metric == "resource":
        return (f"{region} AND f.reason IN ('建设原因','网络原因') AND f.address_key<>'' AND s.address_key=f.address_key "
                "AND s.product=f.product AND f.access<>'' AND s.access=f.access AND s.ended<f.ended")
    raise ValueError(metric)


def _predicate(metric, by_county):
    if metric == "near_deadline":
        return "f.deadline-f.ended BETWEEN 0 AND 3600"
    return f"EXISTS (SELECT 1 FROM eligible s WHERE s.result=1 AND {_pair_conditions(metric, by_county)})"


def _calculate_regions(conn, scope, run, month, *, by_county=False):
    cte, args = _cte(scope, run, month)
    region = "city,county" if by_county else "city,'' AS county"
    group = "city,county" if by_county else "city"
    exprs = []
    for i in range(6):
        cond = f"product_mask & {1<<i} <> 0" if i<5 else "product_mask=0"
        exprs.extend([f"SUM(CASE WHEN {cond} THEN 1 ELSE 0 END) p{i}",
                      f"SUM(CASE WHEN ({cond}) AND result=0 THEN 1 ELSE 0 END) pf{i}"])
    exprs.extend(f"SUM(CASE WHEN result=0 AND reason_category={i} THEN 1 ELSE 0 END) r{i}" for i in range(5))
    rows = {}
    for raw in conn.execute(cte + f"SELECT {region},COUNT(*) total,SUM(result) success,SUM(1-result) failed,{','.join(exprs)} FROM current_rows GROUP BY {group}", args):
        row = _empty(raw["city"], raw["county"])
        row.update(total=raw["total"], success=raw["success"], failed=raw["failed"])
        for i, p in enumerate(row["products"]):
            p.update(total=raw[f"p{i}"], failed=raw[f"pf{i}"])
        for i, r in enumerate(row["reasons"]):
            r["failed"] = raw[f"r{i}"]
        rows[(row["city"], row["county"])] = row
    for raw in conn.execute(cte + f"SELECT {group},SUM(n=2) repeat2,SUM(n>=3) repeat3 FROM (SELECT {group},number,product,order_type,COUNT(*) n FROM failed WHERE number<>'' GROUP BY {group},number,product,order_type HAVING n>=2) GROUP BY {group}", args):
        row = rows[(raw["city"], raw["county"] if by_county else "")]
        row["anomalies"].update(repeat2=raw["repeat2"], repeat3=raw["repeat3"])
    for metric in ("near_deadline", *MATCH_METRICS):
        count = "COUNT(DISTINCT f.number)" if metric == "recovered" else "COUNT(*)"
        for raw in conn.execute(cte + f"SELECT {group},{count} n FROM failed f WHERE {_predicate(metric, by_county)} GROUP BY {group}", args):
            row = rows[(raw["city"], raw["county"] if by_county else "")]
            row["anomalies"][metric] = raw["n"]
    return [_finish(r) for r in rows.values()]


def _save_rankings(conn, run, month, cte, args):
    for kind, field, _, min_rate, min_orders, reason in RANK_SPECS:
        group = f"city,county,{field}" if field != "county" else "city,county"
        flag = "result=0" if reason is None else "result=0 AND reason=?"
        params = [] if reason is None else [reason]
        conn.execute(cte + f"""INSERT INTO cancellation_report_ranks
            SELECT ?,?,?,city,county,{field},COUNT(*) total,SUM(CASE WHEN {flag} THEN 1 ELSE 0 END) failed
            FROM current_rows WHERE {field}<>'' GROUP BY {group}
            HAVING total>=? AND failed>0 AND failed*100>=total*?""",
            (*args, run, month, kind, *params, min_orders, min_rate))


def publish_report(conn, run, month):
    for table in ("regions", "ranks", "repeats", "matches"):
        conn.execute(f"DELETE FROM cancellation_report_{table} WHERE run_id=? AND month=?", (run, month))
    scope = RowScope("admin")
    for by_county in (False, True):
        rows = _calculate_regions(conn, scope, run, month, by_county=by_county)
        conn.executemany("INSERT INTO cancellation_report_regions VALUES(?,?,?,?,?,?)",
                         ((run, month, r["city"], r["county"], r["total"], dump(r)) for r in rows))
    cte, args = _cte(scope, run, month)
    _save_rankings(conn, run, month, cte, args)
    # County grants can cover any subset. Save the geography of the matching
    # evidence and the repeat groups, so reads can apply the current grant.
    conn.execute(cte + """INSERT INTO cancellation_report_repeats
        SELECT ?,?,city,county,number,product,order_type,n FROM (
          SELECT *,SUM(n) OVER (PARTITION BY city,number,product,order_type) city_n FROM (
            SELECT city,county,number,product,order_type,COUNT(*) n FROM failed
            WHERE number<>'' GROUP BY city,county,number,product,order_type
          )
        ) WHERE city_n>=2""", (*args, run, month))
    for metric in MATCH_METRICS:
        subject = "f.number" if metric == "recovered" else "CAST(f.id AS TEXT)"
        conn.execute(cte + f"""INSERT INTO cancellation_report_matches
            SELECT DISTINCT ?,?,f.city,f.county,?,{subject},s.county
            FROM failed f JOIN eligible s ON s.result=1 AND {_pair_conditions(metric, False)}""",
            (*args, run, month, metric))
    conn.execute("INSERT OR REPLACE INTO cancellation_report_months VALUES(?,?,?)", (run, month, REPORT_VERSION))


def _scoped_counts(conn, run, month, scope, city, county, rows):
    where, args = _filter(scope, run, city, county, month)
    group = "city,county" if city else "city"
    # Repeats and account recovery must be deduplicated at the displayed level.
    if not city:
        for repeat in conn.execute(f"""SELECT city,SUM(n=2) repeat2,SUM(n>=3) repeat3 FROM (
            SELECT city,SUM(n) n FROM cancellation_report_repeats WHERE {where}
            GROUP BY city,number,product,order_type HAVING SUM(n)>=2
          ) GROUP BY city""", args):
            rows[repeat["city"], ""]["anomalies"].update(repeat2=repeat["repeat2"], repeat3=repeat["repeat3"])
    criteria, evidence_args = scope.conditions({"地市":"city", "区县":"evidence_county"})
    evidence_filter = " AND " + " AND ".join(criteria)
    level_filter = " AND (metric IN ('grab','transfer') OR evidence_county=county)" if city else ""
    for row in rows.values():
        row["anomalies"].update(dict.fromkeys(MATCH_METRICS, 0))
    for result in conn.execute(f"""SELECT {group},metric,COUNT(DISTINCT subject) n
          FROM cancellation_report_matches WHERE {where}{evidence_filter}{level_filter}
          GROUP BY {group},metric""", (*args, *evidence_args)):
        rows[result["city"], result["county"] if city else ""]["anomalies"][result["metric"]] = result["n"]


def _region_reports(conn, scope, run, month, city="", county=""):
    where, args = _filter(scope, run, city, county, month)
    level_filter = "county<>''" if city or scope.county_field else "county=''"
    rows = {}
    for item in conn.execute(f"SELECT report FROM cancellation_report_regions WHERE {where} AND {level_filter} ORDER BY city,county", args):
        row = json.loads(item["report"])
        key = (row["city"], row["county"] if city else "")
        if not city and scope.county_field:
            rows.setdefault(key, []).append(row)
        else:
            rows[key] = row
    if scope.county_field:
        if not city:
            rows = {key: _sum(items, key[0]) for key, items in rows.items()}
            for row in rows.values():
                row["anomalies"].update(repeat2=0, repeat3=0)
        _scoped_counts(conn, run, month, scope, city, county, rows)
    result = list(rows.values())
    for row in sorted(result, key=lambda r: (-r["rate"], -r["failed"], r["city"], r["county"]))[:3]:
        row["highlight"] = True
    label = (city + (county or "汇总")) if city else ("全省汇总" if scope.mode == "admin" else "授权范围汇总")
    return result, _sum(result, label)


def _rankings(conn, scope, run, month):
    where, args = _filter(scope, run, month=month)
    boards = {kind: [dict(r) | {"rate": _rate(r["failed"], r["total"])} for r in conn.execute(
        f"""SELECT city,county,name,total,failed FROM cancellation_report_ranks WHERE {where} AND kind=?
            ORDER BY failed*1.0/total DESC,failed DESC,city,county,name LIMIT ?""", (*args, kind, limit))]
        for kind, _, limit, _, _, _ in RANK_SPECS}
    return {**{k:boards.pop(k) for k in ("counties", "halls", "staff")}, "staff_causes": boards}


def summary(user, run, month, city="", county=""):
    scope = scope_for(user)
    with db.connection(path=db_path()) as conn:
        conn.execute("BEGIN")
        _ready(conn, scope, run, month)
        rows, total = _region_reports(conn, scope, run, month, city, county)
        rankings = _rankings(conn, scope, run, month)
        data_access.returned(len(rows)+1+sum(len(rankings[k]) for k in ("counties", "halls", "staff")) + sum(map(len, rankings["staff_causes"].values())),
                             ((month, r["city"], r["county"]) for r in rows))
        return {"rows": rows, "total": total, "rankings": rankings, "city": city, "county": county,
                "scope_label": "全省" if scope.mode == "admin" else "授权范围", "metrics": METRICS}


def _detail_base(metric, by_county):
    group = "f.city,f.county" if by_county else "f.city"
    if metric in ("repeat2", "repeat3"):
        threshold = "=2" if metric == "repeat2" else ">=3"
        return (f"SELECT MIN(f.id) id,COUNT(*) group_count FROM failed f WHERE f.number<>'' "
                f"GROUP BY {group},f.number,f.product,f.order_type HAVING COUNT(*){threshold}")
    if metric == "recovered":
        return (f"SELECT MIN(f.id) id,COUNT(*) group_count FROM failed f WHERE {_predicate(metric, by_county)} "
                f"GROUP BY {group},f.number")
    return f"SELECT f.id,1 group_count FROM failed f WHERE {_predicate(metric, by_county)}"


def _display_order(row, *, mask=False):
    fields = ("serial", "city", "county", "number", "product", "order_type", "business_type", "staff", "account",
              "reason", "address", "access", "hall", "sheet", "source_row")
    out = {f: row[f] for f in fields}
    out.update({f: parser.stamp(row[f]) for f in ("archived", "created", "ended", "deadline")})
    out["result"] = "成功" if row["result"] == 1 else "失败"
    if mask:
        if out["number"]:
            out["number"] = work_order_audit._mask_access_number(out["number"])
        if out["address"]:
            out["address"] = out["address"][:7] + ("****" if len(out["address"]) > 7 else "")
    return out


def hits(user, run, month, metric, city="", county="", page=1, size=20):
    if metric not in METRICS:
        raise HTTPException(422, "无效的撤单稽核指标")
    scope = scope_for(user)
    by_county = bool(county)
    with db.connection(path=db_path()) as conn:
        conn.execute("BEGIN")
        _ready(conn, scope, run, month)
        cte, args = _cte(scope, run, month, city, county)
        select = _detail_base(metric, by_county)
        count = conn.execute(cte + f"SELECT COUNT(*) FROM ({select})", args).fetchone()[0]
        rows = conn.execute(cte + f"SELECT e.*,h.group_count FROM ({select}) h JOIN current_rows e ON e.id=h.id ORDER BY e.city,e.county,e.archived,e.id LIMIT ? OFFSET ?",
                            [*args, size, (page-1)*size]).fetchall()
        items, regions, objects = [], [], []
        for row in rows:
            item = _display_order(row, mask=user["role"] != "admin") | {"group_count": row["group_count"], "related": []}
            regions.append((month, row["city"], row["county"]))
            objects.append(("main", "work_order", row["serial"]))
            if metric in ("repeat2", "repeat3"):
                region = "s.city=f.city" + (" AND s.county=f.county" if by_county else "")
                sql = (cte + f"SELECT s.* FROM failed s JOIN failed f ON f.id=? WHERE {region} AND s.number=f.number "
                       "AND s.product=f.product AND s.order_type=f.order_type AND s.id<>f.id ORDER BY s.archived,s.id LIMIT 10")
                related = conn.execute(sql, [*args, row["id"]]).fetchall()
            elif metric != "near_deadline":
                order = "s.ended DESC,s.id" if metric == "resource" else "s.archived,s.id"
                sql = (cte + f"SELECT s.* FROM eligible s JOIN failed f ON f.id=? WHERE s.result=1 AND {_pair_conditions(metric, by_county)} ORDER BY {order} LIMIT 1")
                related = conn.execute(sql, [*args, row["id"]]).fetchall()
            else:
                related = []
            for s in related:
                item["related"].append(_display_order(s, mask=user["role"] != "admin"))
                regions.append((s["month"], s["city"], s["county"]))
                objects.append(("related", "work_order", s["serial"]))
            items.append(item)
        data_access.returned(len(rows)+sum(len(i["related"]) for i in items), regions, objects)
        return {"items": items, "total": count, "page": page, "size": size, "metric": metric}


def _excel_cell(sheet, value, *, percent=False, header=False, highlight=False):
    if isinstance(value, str):
        value = ILLEGAL_CHARACTERS_RE.sub("", value)[:32767]
    c = WriteOnlyCell(sheet, value=value)
    c.alignment = Alignment(horizontal="center", vertical="center")
    if isinstance(value, str):
        c.data_type = "s"  # user-supplied strings must never become Excel formulas
    if header:
        c.fill = PatternFill("solid", fgColor="E6EFFB")
        c.font = Font(bold=True, color="23466D")
    if percent:
        c.number_format = "0.00%"
    if highlight:
        c.font = Font(color="C00000", bold=True)
    return c


def _write_table(wb, title, headers, rows, percentages=(), highlights=()):
    ws = wb.create_sheet(title)
    ws.freeze_panes = "B2"
    for i in range(len(headers)):
        from openpyxl.utils import get_column_letter
        ws.column_dimensions[get_column_letter(i+1)].width = 20 if i == 0 else 17
    ws.append([_excel_cell(ws, v, header=True) for v in headers])
    for j, row in enumerate(rows):
        ws.append([_excel_cell(ws, v, percent=i in percentages, highlight=j in highlights and i in percentages) for i, v in enumerate(row)])


def export_workbook(user, run, month, city="", county=""):
    original_scope = scope_for(user)
    report = summary(user, run, month, city, county)
    regions = [*report["rows"], report["total"]]
    rankings = report["rankings"]
    count = len(regions)*4+sum(len(rankings[k]) for k in ("counties", "halls", "staff"))+sum(map(len, rankings["staff_causes"].values()))
    data_access.check_export_rows(count, data_access.export_limit(user))
    wb = Workbook(write_only=True)
    def region_name(r):
        return r["county"] or r["city"]
    _write_table(wb, "整体撤单情况", ["地市/区县", "装移机工单总量", "安装成功工单量", "安装失败工单量", "撤单率"],
                 [[region_name(r), r["total"], r["success"], r["failed"], r["rate"]] for r in regions], (4,),
                 [i for i,r in enumerate(regions) if r.get("highlight")])
    headers = ["地市/区县"]+[name+"·"+k for name in parser.PRODUCTS for k in ("总工单量","安装失败工单量","撤单率")]
    _write_table(wb, "分产品撤单情况", headers,
                 [[region_name(r)]+[p[k] for p in r["products"] for k in ("total","failed","rate")] for r in regions], tuple(range(3,len(headers),3)))
    _write_table(wb, "撤单异常情况", ["地市/区县", *METRICS.values()],
                 [[region_name(r), *[r["anomalies"][k] for k in METRICS]] for r in regions])
    headers = ["地市/区县"]+[name+"·"+k for name in parser.REASONS for k in ("撤单数","占比")]
    _write_table(wb, "分原因撤单情况", headers,
                 [[region_name(r)]+[p[k] for p in r["reasons"] for k in ("failed","rate")] for r in regions], tuple(range(2,len(headers),2)))
    for k, title in (("counties","冒高区县TOP10"),("halls","冒高营业厅TOP10"),("staff","冒高装维TOP20")):
        extra = [] if k == "counties" else ["营业厅" if k == "halls" else "装维账号"]
        _write_table(wb, title, ["排行","地市","区县",*extra,"工单总量","撤单量","撤单率"],
                     [[i+1,r["city"],r["county"],*([r["name"]] if extra else []),r["total"],r["failed"],r["rate"]] for i,r in enumerate(rankings[k])], (5+len(extra),))
    causes = rankings["staff_causes"]
    cause_fields = ("city", "county", "name", "total", "failed", "rate")
    cause_columns = ("地市", "区县", "装维账号", "工单总量", "撤单量", "撤单率")
    headers = [reason+"·"+h for reason in causes for h in cause_columns]
    _write_table(wb, "各类撤单原因装维TOP10", headers,
                 [[value for items in causes.values() for value in
                   ([items[i][k] for k in cause_fields] if i<len(items) else [None]*len(cause_fields))]
                  for i in range(max((len(x) for x in causes.values()),default=0))],
                 tuple(range(len(cause_fields)-1, len(headers), len(cause_fields))))
    _write_table(wb, "稽核口径", ["指标", "统计说明"], [
        ["基础范围", "排除产品或订单类型含换机、改的工单；流水号去重；安装结果为失败即撤单。"],
        ["归档月份", "跨月关联仅限同一上传批次；相邻月份需合并上传。"],
        ["区域下钻", "疑似抢单撤单和应转派但撤单在同一地市的授权范围内匹配，按原撤单区县统计。其他关联指标按当前地市或区县层级匹配。"],
        ["产品统计", "各产品独立统计，融合工单可能计入多个产品。"],
        ["TOP排名", "区县撤单率≥25%。营业厅撤单率≥30%。装维榜按地市、区县和装维账号统计，总工单量须≥10单，账号为空的工单不参与装维榜。装维冒高榜要求撤单率≥30%。各原因装维榜的撤单量为对应原因撤单数，撤单率为该数量除以账号总工单量。"],
        *[[METRICS[k], v] for k,v in DEFINITIONS.items()]])
    data_access.returned(count)
    path = data_access.save_workbook(wb)
    return path, f"异常撤单稽核_{month}.xlsx", original_scope


def verify_export_scope(user, original_scope):
    if scope_for(user) != original_scope:
        raise HTTPException(403, "导出期间数据权限发生变化，请重新生成")
