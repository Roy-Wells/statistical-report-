"""One-time migration for the approved customer response center consolidation."""
from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

OLD = ("数据管理部", "网络运营部", "客户服务部")
TARGET = "客户响应中心"
EXPECTED_TABLES = {1: "线下工单", 2: "账号导入", 3: "填写说明", 4: "_选项", 5: "工单异常稽核数据"}
REPORT_ID = 1
REPORT_NAME = "线下工单响应表"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def migrate(db_path: Path, expected_accounts: int, apply: bool) -> dict:
    with sqlite3.connect(db_path.resolve().as_uri() + "?mode=rw", uri=True, timeout=10) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("BEGIN IMMEDIATE" if apply else "BEGIN")
        departments = {r["name"]: r["id"] for r in conn.execute(
            "SELECT id,name FROM departments WHERE status='active'"
        )}
        require(set(departments) == {*OLD, TARGET}, "当前部门与已核验基线不一致")
        target = departments[TARGET]
        old = tuple(departments[name] for name in OLD)
        marks = ",".join("?" for _ in old)
        catalog = {r["id"]: r["name"] for r in conn.execute(
            "SELECT id,name FROM data_tables WHERE id BETWEEN 1 AND 5 AND deleted_at IS NULL"
        )}
        require(catalog == EXPECTED_TABLES, "数据表编号或状态与已核验基线不一致")
        require(conn.execute("SELECT row_count=12 FROM data_tables WHERE id=1").fetchone()[0],
                "线下工单已偏离 12 行测试基线")
        require(conn.execute(
            "SELECT 1 FROM table_fields WHERE table_id=2 AND display_name='绑定地市'"
        ).fetchone(), "账号导入缺少绑定地市字段")
        require(not conn.execute("""SELECT 1 FROM relations WHERE (main_table_id=1 OR related_table_id=1)
            AND deleted_at IS NULL LIMIT 1""").fetchone(), "测试工单新增了表关联，须另行核对")
        refs = {tuple(r) for r in conn.execute("""SELECT DISTINCT r.id,r.name FROM reports r
            JOIN report_versions v ON v.id IN (r.current_published_version,r.current_draft_version)
            WHERE r.deleted_at IS NULL AND CAST(json_extract(v.config_json,'$.data_table_id') AS INTEGER)=1""")}
        require(refs == {(REPORT_ID, REPORT_NAME)}, "测试报表的当前依赖与已核验基线不一致")
        other_versions = conn.execute("""SELECT 1 FROM reports r JOIN report_versions v
            ON v.id IN (r.current_published_version,r.current_draft_version)
            WHERE r.id=? AND COALESCE(CAST(json_extract(v.config_json,'$.data_table_id') AS INTEGER),-1)<>1""",
            (REPORT_ID,)).fetchone()
        require(not other_versions, "配套报表另有引用其他数据的当前版本")
        moved = conn.execute(f"SELECT COUNT(*) FROM users WHERE department_id IN ({marks})", old).fetchone()[0]
        require(moved == expected_accounts, "待迁账号数量已变化")
        other_grants = conn.execute(f"""SELECT
            EXISTS(SELECT 1 FROM table_permissions WHERE department_id IN ({marks}) AND table_id<>1)
            OR EXISTS(SELECT 1 FROM report_permissions WHERE department_id IN ({marks}) AND report_id<>?)""",
            (*old, *old, REPORT_ID)).fetchone()[0]
        require(not other_grants, "旧部门还有测试数据以外的授权，须另行核对")
        require(not conn.execute("SELECT 1 FROM reports WHERE id=? AND deleted_at IS NOT NULL",
                                 (REPORT_ID,)).fetchone(), "配套报表状态已变化")
        before_admin = conn.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND status='active'").fetchone()[0]
        require(before_admin > 0, "当前无有效管理员")
        summary = {"department": TARGET, "accounts_moved": moved, "retired_departments": len(old),
                   "recycled_table_id": 1, "recycled_report_id": REPORT_ID,
                   "bound_city_table_id": 2, "reference_table_ids": [3, 4], "active_admins": before_admin}
        if not apply:
            return {"applied": False, **summary}

        columns = {r["name"] for r in conn.execute("PRAGMA table_info(row_permissions)")}
        if "full_table" not in columns:
            conn.execute("ALTER TABLE row_permissions ADD COLUMN full_table INTEGER NOT NULL DEFAULT 0 CHECK(full_table IN (0,1))")
        if "bound_city" not in columns:
            conn.execute("ALTER TABLE row_permissions ADD COLUMN bound_city INTEGER NOT NULL DEFAULT 0 CHECK(bound_city IN (0,1))")
        now = datetime.now(ZoneInfo("Asia/Shanghai"))
        stamp = now.isoformat(timespec="seconds")
        expiry = (now + timedelta(days=30)).isoformat(timespec="seconds")
        conn.execute(f"UPDATE users SET department_id=?,updated_at=? WHERE department_id IN ({marks})",
                     (target, stamp, *old))
        for table in ("data_tables", "reports"):
            conn.execute(f"UPDATE {table} SET owner_department_id=? WHERE owner_department_id IN ({marks})",
                         (target, *old))
        conn.execute(f"DELETE FROM row_permissions WHERE table_id=1 OR department_id IN ({marks})", old)
        conn.execute("DELETE FROM table_permissions WHERE table_id=1")
        conn.execute("DELETE FROM report_permissions WHERE report_id=?", (REPORT_ID,))
        for table_id in (2, 3, 4):
            conn.execute("INSERT OR IGNORE INTO table_permissions(department_id,table_id) VALUES(?,?)", (target,table_id))
        conn.executemany("""INSERT INTO row_permissions(department_id,table_id,city_field,cities_json,
            county_field,counties_json,full_table,bound_city) VALUES(?,?,?,'[]',NULL,'[]',?,?)
            ON CONFLICT(department_id,table_id) DO UPDATE SET city_field=excluded.city_field,cities_json='[]',
            county_field=NULL,counties_json='[]',full_table=excluded.full_table,bound_city=excluded.bound_city""",
            [(target,2,"绑定地市",0,1),(target,3,None,1,0),(target,4,None,1,0)])
        conn.execute("UPDATE data_tables SET deleted_at=?,status='deleted',updated_at=? WHERE id=1", (stamp,stamp))
        conn.execute("UPDATE reports SET deleted_at=?,status='deleted',updated_at=? WHERE id=?", (stamp,stamp,REPORT_ID))
        conn.executemany("""INSERT INTO recycle_bin(object_type,object_id,object_name,deleted_at,expires_at)
            VALUES(?,?,?,?,?)""",
            [("data_table",1,EXPECTED_TABLES[1],stamp,expiry),("report",REPORT_ID,REPORT_NAME,stamp,expiry)])
        conn.execute(f"DELETE FROM departments WHERE id IN ({marks})", old)
        affected = ("users", "data_tables", "reports", "table_permissions", "row_permissions", "report_permissions")
        require(all(conn.execute(f"PRAGMA foreign_key_check({table})").fetchone() is None for table in affected),
                "迁移后的相关表外键检查失败")
        require(conn.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND status='active'").fetchone()[0] == before_admin,
                "迁移后管理员数量变化")
        conn.execute("""INSERT INTO audit_logs(department_id,action,object_type,object_id,result,summary,created_at)
            VALUES(?,'department.consolidate','department',?,'success',?,?)""",
            (target,str(target),f"经批准迁入 {moved} 个账号，来源部门 {list(zip(OLD,old))}，测试数据及报表移入回收站",stamp))
        return {"applied": True, **summary, "recoverable_until": expiry}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("--expected-accounts", type=int, required=True)
    parser.add_argument("--apply", action="store_true")
    options = parser.parse_args()
    print(json.dumps(migrate(options.database, options.expected_accounts, options.apply),ensure_ascii=False))
