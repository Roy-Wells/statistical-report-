from __future__ import annotations

import json
import os
import secrets
import shutil
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterator
from zoneinfo import ZoneInfo

from .config import BASE_DIR, DB_PATH, PAYROLL_TEMPLATE_DIR, TIMEZONE, ensure_directories
from .security import hash_password


def now_text() -> str:
    return datetime.now(ZoneInfo(TIMEZONE)).isoformat(timespec="seconds")


@contextmanager
def connection(*, path: Path | None = None, timeout: float = 30) -> Iterator[sqlite3.Connection]:
    ensure_directories()
    conn = sqlite3.connect(path or DB_PATH, timeout=timeout, uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


WORK_ORDER_REGISTRY = "work_order_audit_registry"
ACCOUNT_CHANGE_REGISTRY = "account_change_audit_registry"


def work_order_db_path(platform_path: Path | None = None) -> Path:
    return (platform_path or DB_PATH).with_name("work-order-audit.db")


def attach_work_order_registry(conn: sqlite3.Connection, *physical_tables: str) -> None:
    if WORK_ORDER_REGISTRY in physical_tables and not any(r[1]=="wo_registry" for r in conn.execute("PRAGMA database_list")):
        conn.execute("ATTACH DATABASE ? AS wo_registry",(work_order_db_path().as_uri()+"?mode=ro",))
        conn.execute(f"CREATE TEMP VIEW {WORK_ORDER_REGISTRY} AS SELECT * FROM wo_registry.{WORK_ORDER_REGISTRY}")


def rows_to_dicts(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    return [dict(row) for row in rows]


SCHEMA = """
CREATE TABLE IF NOT EXISTS departments (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL UNIQUE,
  status TEXT NOT NULL DEFAULT 'active',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT NOT NULL UNIQUE,
  display_name TEXT NOT NULL,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL CHECK(role IN ('admin','designer','viewer','city_uploader','cutover_auditor')),
  department_id INTEGER NOT NULL REFERENCES departments(id),
  city TEXT,
  status TEXT NOT NULL DEFAULT 'active',
  must_change_password INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS data_tables (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL UNIQUE,
  source_file TEXT NOT NULL,
  source_sheet TEXT,
  physical_table TEXT NOT NULL UNIQUE,
  owner_department_id INTEGER REFERENCES departments(id),
  unique_field_id INTEGER,
  row_count INTEGER NOT NULL DEFAULT 0,
  column_count INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'ready',
  version INTEGER NOT NULL DEFAULT 1,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  deleted_at TEXT
);
CREATE TABLE IF NOT EXISTS table_fields (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  table_id INTEGER NOT NULL REFERENCES data_tables(id),
  display_name TEXT NOT NULL,
  original_name TEXT NOT NULL,
  internal_name TEXT NOT NULL,
  data_type TEXT NOT NULL,
  date_format TEXT,
  ordinal INTEGER NOT NULL,
  UNIQUE(table_id, internal_name),
  UNIQUE(table_id, display_name)
);
CREATE TABLE IF NOT EXISTS imports (
  id TEXT PRIMARY KEY,
  filename TEXT NOT NULL,
  stored_path TEXT NOT NULL,
  size_bytes INTEGER NOT NULL,
  status TEXT NOT NULL,
  progress INTEGER NOT NULL DEFAULT 0,
  inspection_json TEXT,
  result_json TEXT,
  error_message TEXT,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS table_permissions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  department_id INTEGER NOT NULL REFERENCES departments(id),
  table_id INTEGER NOT NULL REFERENCES data_tables(id),
  UNIQUE(department_id, table_id)
);
CREATE TABLE IF NOT EXISTS row_permissions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  department_id INTEGER NOT NULL REFERENCES departments(id),
  table_id INTEGER NOT NULL REFERENCES data_tables(id),
  city_field TEXT,
  cities_json TEXT NOT NULL DEFAULT '[]',
  county_field TEXT,
  counties_json TEXT NOT NULL DEFAULT '[]',
  full_table INTEGER NOT NULL DEFAULT 0 CHECK(full_table IN (0,1)),
  bound_city INTEGER NOT NULL DEFAULT 0 CHECK(bound_city IN (0,1)),
  UNIQUE(department_id, table_id)
);
CREATE TABLE IF NOT EXISTS relations (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  main_table_id INTEGER NOT NULL REFERENCES data_tables(id),
  related_table_id INTEGER NOT NULL REFERENCES data_tables(id),
  main_field_id INTEGER NOT NULL REFERENCES table_fields(id),
  related_field_id INTEGER NOT NULL REFERENCES table_fields(id),
  relation_type TEXT NOT NULL,
  join_type TEXT NOT NULL DEFAULT 'left',
  match_rate REAL NOT NULL DEFAULT 0,
  risk_level TEXT NOT NULL DEFAULT 'normal',
  status TEXT NOT NULL DEFAULT 'active',
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  deleted_at TEXT
);
CREATE TABLE IF NOT EXISTS formulas (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL UNIQUE,
  expression TEXT NOT NULL,
  ast_json TEXT NOT NULL,
  output_type TEXT NOT NULL,
  display_format TEXT NOT NULL,
  calculation_level TEXT NOT NULL,
  table_id INTEGER REFERENCES data_tables(id),
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  deleted_at TEXT
);
CREATE TABLE IF NOT EXISTS reports (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  owner_department_id INTEGER REFERENCES departments(id),
  created_by INTEGER REFERENCES users(id),
  status TEXT NOT NULL DEFAULT 'draft',
  current_draft_version INTEGER,
  current_published_version INTEGER,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  deleted_at TEXT
);
CREATE TABLE IF NOT EXISTS report_versions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  report_id INTEGER NOT NULL REFERENCES reports(id),
  version_number INTEGER NOT NULL,
  status TEXT NOT NULL,
  config_json TEXT NOT NULL,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL,
  published_at TEXT,
  UNIQUE(report_id, version_number)
);
CREATE TABLE IF NOT EXISTS report_permissions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  department_id INTEGER NOT NULL REFERENCES departments(id),
  report_id INTEGER NOT NULL REFERENCES reports(id),
  UNIQUE(department_id, report_id)
);
CREATE TABLE IF NOT EXISTS audit_logs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER,
  department_id INTEGER,
  action TEXT NOT NULL,
  object_type TEXT NOT NULL,
  object_id TEXT,
  result TEXT NOT NULL,
  ip_address TEXT,
  summary TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS recycle_bin (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  object_type TEXT NOT NULL,
  object_id INTEGER NOT NULL,
  object_name TEXT NOT NULL,
  deleted_by INTEGER REFERENCES users(id),
  deleted_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  UNIQUE(object_type, object_id)
);
CREATE TABLE IF NOT EXISTS ai_configs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL UNIQUE REFERENCES users(id),
  provider TEXT NOT NULL,
  base_url TEXT NOT NULL,
  model TEXT NOT NULL,
  encrypted_api_key TEXT NOT NULL,
  enabled INTEGER NOT NULL DEFAULT 1,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS payroll_templates (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  version TEXT NOT NULL UNIQUE,
  filename TEXT NOT NULL,
  stored_path TEXT NOT NULL,
  effective_date TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active',
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS payroll_submissions (
  id TEXT PRIMARY KEY,
  city TEXT NOT NULL,
  month TEXT NOT NULL,
  original_filename TEXT NOT NULL,
  original_path TEXT,
  status TEXT NOT NULL,
  total_rows INTEGER NOT NULL DEFAULT 0,
  error_rows INTEGER NOT NULL DEFAULT 0,
  issue_count INTEGER NOT NULL DEFAULT 0,
  template_id INTEGER REFERENCES payroll_templates(id),
  template_version TEXT NOT NULL,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL,
  completed_at TEXT NOT NULL,
  is_current INTEGER NOT NULL DEFAULT 0,
  summary_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_payroll_submissions_city_month
  ON payroll_submissions(city,month,created_at DESC);
CREATE TABLE IF NOT EXISTS payroll_records (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  submission_id TEXT NOT NULL REFERENCES payroll_submissions(id) ON DELETE CASCADE,
  month TEXT NOT NULL,
  city TEXT NOT NULL,
  maintenance_system_id TEXT NOT NULL,
  data_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE(submission_id,month,maintenance_system_id)
);
CREATE INDEX IF NOT EXISTS idx_payroll_records_city_month
  ON payroll_records(city,month);
CREATE TABLE IF NOT EXISTS payroll_permissions (
  user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  can_view INTEGER NOT NULL DEFAULT 1,
  can_export INTEGER NOT NULL DEFAULT 0,
  created_by INTEGER REFERENCES users(id),
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS salary_analysis_permissions (
  user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  city TEXT NOT NULL,
  created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settlement_fees (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  city TEXT NOT NULL,
  month TEXT NOT NULL,
  amount_cents INTEGER NOT NULL CHECK(amount_cents>=0),
  submitted_by INTEGER REFERENCES users(id),
  submitted_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(city,month)
);
CREATE INDEX IF NOT EXISTS idx_settlement_fees_month_city
  ON settlement_fees(month,city);
CREATE TABLE IF NOT EXISTS schema_migrations (
  version TEXT PRIMARY KEY,
  description TEXT NOT NULL,
  applied_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS feedback_options (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  option_type TEXT NOT NULL,
  value TEXT NOT NULL,
  ordinal INTEGER NOT NULL DEFAULT 0,
  enabled INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(option_type,value)
);
CREATE TABLE IF NOT EXISTS feedback_permissions (
  user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  city TEXT,
  can_submit INTEGER NOT NULL DEFAULT 0,
  can_view INTEGER NOT NULL DEFAULT 0,
  can_validate INTEGER NOT NULL DEFAULT 0,
  can_export INTEGER NOT NULL DEFAULT 0,
  updated_by INTEGER REFERENCES users(id),
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS feedback_common_issues (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  code TEXT NOT NULL UNIQUE,
  title TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'open',
  owner_id INTEGER REFERENCES users(id),
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  closed_at TEXT,
  deleted_at TEXT,
  deleted_by INTEGER REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS feedback_items (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  code TEXT NOT NULL UNIQUE,
  title TEXT NOT NULL,
  feedback_type TEXT NOT NULL CHECK(feedback_type IN ('problem','suggestion')),
  city TEXT NOT NULL,
  county TEXT,
  business_stage TEXT NOT NULL,
  problem_category TEXT NOT NULL,
  involved_system TEXT,
  description TEXT NOT NULL,
  impact_scope TEXT NOT NULL,
  impact_description TEXT,
  reproduction_steps TEXT,
  contact_name TEXT NOT NULL,
  contact_phone TEXT,
  status TEXT NOT NULL DEFAULT 'pending_triage',
  adoption_status TEXT NOT NULL DEFAULT 'pending',
  assignee_id INTEGER REFERENCES users(id),
  next_action TEXT,
  follow_up_at TEXT,
  due_at TEXT,
  duplicate_of_id INTEGER REFERENCES feedback_items(id),
  common_issue_id INTEGER REFERENCES feedback_common_issues(id),
  created_by INTEGER NOT NULL REFERENCES users(id),
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  closed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_feedback_items_city_status ON feedback_items(city,status,updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_feedback_items_created ON feedback_items(created_at DESC);
CREATE TABLE IF NOT EXISTS feedback_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  feedback_id INTEGER NOT NULL REFERENCES feedback_items(id) ON DELETE CASCADE,
  event_type TEXT NOT NULL,
  from_status TEXT,
  to_status TEXT,
  note TEXT NOT NULL DEFAULT '',
  next_action TEXT,
  operator_id INTEGER NOT NULL REFERENCES users(id),
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_feedback_events_item ON feedback_events(feedback_id,created_at,id);
CREATE TABLE IF NOT EXISTS feedback_attachments (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  feedback_id INTEGER NOT NULL REFERENCES feedback_items(id) ON DELETE CASCADE,
  event_id INTEGER REFERENCES feedback_events(id) ON DELETE CASCADE,
  original_filename TEXT NOT NULL,
  stored_path TEXT NOT NULL,
  content_type TEXT,
  size_bytes INTEGER NOT NULL,
  sha256 TEXT NOT NULL,
  uploaded_by INTEGER NOT NULL REFERENCES users(id),
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS feedback_settings (
  key TEXT PRIMARY KEY,
  value_json TEXT NOT NULL,
  updated_by INTEGER REFERENCES users(id),
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS notifications (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  category TEXT NOT NULL,
  title TEXT NOT NULL,
  body TEXT NOT NULL DEFAULT '',
  object_type TEXT,
  object_id TEXT,
  is_read INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_notifications_user ON notifications(user_id,is_read,created_at DESC);
"""


DEMO_FIELDS = [
    ("工单流水号", "text"),
    ("地市", "text"),
    ("区县", "text"),
    ("建单时间", "datetime"),
    ("归档时间", "datetime"),
    ("工单环节", "text"),
    ("工单状态", "text"),
    ("操作人", "text"),
    ("代维公司", "text"),
    ("操作人联系方式", "text"),
    ("建单人账号", "text"),
    ("建单人姓名", "text"),
    ("接单时间", "datetime"),
    ("接单时限", "datetime"),
    ("完成时限", "datetime"),
    ("是否超时", "boolean"),
    ("业务接入号(宽带上网账号)", "text"),
    ("受理号码", "text"),
    ("联系电话", "text"),
    ("安装地址", "text"),
    ("服务项目", "text"),
    ("服务小类", "text"),
]


def init_database() -> None:
    ensure_directories()
    _migrate_users_table()
    with connection() as conn:
        conn.executescript(SCHEMA)
        row_scope_fields = {row["name"] for row in conn.execute("PRAGMA table_info(row_permissions)")}
        if "full_table" not in row_scope_fields:
            conn.execute("ALTER TABLE row_permissions ADD COLUMN full_table INTEGER NOT NULL DEFAULT 0 CHECK(full_table IN (0,1))")
        if "bound_city" not in row_scope_fields:
            conn.execute("ALTER TABLE row_permissions ADD COLUMN bound_city INTEGER NOT NULL DEFAULT 0 CHECK(bound_city IN (0,1))")
        conn.execute("PRAGMA optimize")
        _seed(conn)
        _seed_payroll(conn)
        _migrate(conn)


def _migrate_users_table() -> None:
    """Expand the legacy user role check without losing existing accounts."""
    conn = sqlite3.connect(DB_PATH, timeout=30)
    try:
        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='users'"
        ).fetchone()
        if not row:
            return
        columns = {item[1] for item in conn.execute("PRAGMA table_info(users)")}
        if "city" in columns and "city_uploader" in (row[0] or "") and "cutover_auditor" in (row[0] or ""):
            return
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute(
            """CREATE TABLE users_new (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              username TEXT NOT NULL UNIQUE,
              display_name TEXT NOT NULL,
              password_hash TEXT NOT NULL,
              role TEXT NOT NULL CHECK(role IN ('admin','designer','viewer','city_uploader','cutover_auditor')),
              department_id INTEGER NOT NULL REFERENCES departments(id),
              city TEXT,
              status TEXT NOT NULL DEFAULT 'active',
              must_change_password INTEGER NOT NULL DEFAULT 0,
              created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL
            )"""
        )
        city_expr = "city" if "city" in columns else "NULL"
        conn.execute(
            f"""INSERT INTO users_new(
              id,username,display_name,password_hash,role,department_id,city,status,
              must_change_password,created_at,updated_at)
              SELECT id,username,display_name,password_hash,role,department_id,{city_expr},status,
              must_change_password,created_at,updated_at FROM users"""
        )
        conn.execute("DROP TABLE users")
        conn.execute("ALTER TABLE users_new RENAME TO users")
        conn.commit()
    finally:
        conn.close()


def _migrate(conn: sqlite3.Connection) -> None:
    """Apply small idempotent local-development migrations."""
    conn.execute("INSERT OR IGNORE INTO schema_migrations(version,description,applied_at) VALUES(?,?,?)",
                 ("20261127_001", "装维薪酬分析独立地市授权", now_text()))
    conn.execute(
        """CREATE TABLE IF NOT EXISTS material_management_state (
          id INTEGER PRIMARY KEY CHECK(id=1),
          state_json TEXT NOT NULL,
          updated_by INTEGER REFERENCES users(id),
          updated_at TEXT NOT NULL
        )"""
    )
    conn.execute(
        "INSERT OR IGNORE INTO schema_migrations(version,description,applied_at) VALUES(?,?,?)",
        ("20261106_001", "一线流程意见反馈模块基础表", now_text()),
    )
    feedback_columns = {row[1] for row in conn.execute("PRAGMA table_info(feedback_items)")}
    if "deleted_at" not in feedback_columns:
        conn.execute("ALTER TABLE feedback_items ADD COLUMN deleted_at TEXT")
    if "deleted_by" not in feedback_columns:
        conn.execute("ALTER TABLE feedback_items ADD COLUMN deleted_by INTEGER REFERENCES users(id)")
    if "source" not in feedback_columns:
        conn.execute("ALTER TABLE feedback_items ADD COLUMN source TEXT NOT NULL DEFAULT 'web'")
    conn.executescript("""
      CREATE INDEX IF NOT EXISTS idx_feedback_owner_source ON feedback_items(created_by,source,updated_at DESC);
      CREATE TABLE IF NOT EXISTS feedback_mini_bindings (
        id INTEGER PRIMARY KEY AUTOINCREMENT, app_id TEXT NOT NULL, open_id TEXT NOT NULL,
        user_id INTEGER NOT NULL REFERENCES users(id), created_at TEXT NOT NULL,
        UNIQUE(app_id,open_id), UNIQUE(app_id,user_id)
      );
      CREATE TABLE IF NOT EXISTS feedback_mini_sessions (
        token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
        binding_id INTEGER REFERENCES feedback_mini_bindings(id) ON DELETE CASCADE,
        login_mode TEXT NOT NULL, expires_at INTEGER NOT NULL, created_at TEXT NOT NULL
      );
      CREATE INDEX IF NOT EXISTS feedback_mini_sessions_user ON feedback_mini_sessions(user_id);
      CREATE TABLE IF NOT EXISTS web_sessions (
        token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
        channel TEXT NOT NULL CHECK(channel IN ('api','browser')), expires_at INTEGER NOT NULL
      );
      CREATE INDEX IF NOT EXISTS web_sessions_user ON web_sessions(user_id);
      CREATE INDEX IF NOT EXISTS web_sessions_expiry ON web_sessions(expires_at);
      CREATE TABLE IF NOT EXISTS auth_login_budgets (
        subject TEXT PRIMARY KEY, attempts INTEGER NOT NULL,
        expires_at INTEGER NOT NULL, blocked_until INTEGER NOT NULL
      );
      CREATE INDEX IF NOT EXISTS auth_login_budgets_expiry ON auth_login_budgets(expires_at);
      CREATE TABLE IF NOT EXISTS admin_totp (
        user_id INTEGER PRIMARY KEY REFERENCES users(id), encrypted_secret TEXT NOT NULL,
        last_counter INTEGER NOT NULL
      );
      CREATE TABLE IF NOT EXISTS admin_totp_pending (
        token_hash TEXT PRIMARY KEY REFERENCES web_sessions(token_hash) ON DELETE CASCADE,
        encrypted_secret TEXT NOT NULL, expires_at INTEGER NOT NULL
      );
      CREATE TABLE IF NOT EXISTS admin_recovery_codes (
        user_id INTEGER NOT NULL REFERENCES users(id), code_hash TEXT NOT NULL,
        PRIMARY KEY(user_id,code_hash)
      );
      CREATE TRIGGER IF NOT EXISTS revoke_changed_user_sessions
      AFTER UPDATE OF username,password_hash,role,department_id,city,status,must_change_password ON users
      WHEN OLD.username IS NOT NEW.username OR OLD.password_hash IS NOT NEW.password_hash
        OR OLD.role IS NOT NEW.role OR OLD.department_id IS NOT NEW.department_id
        OR OLD.city IS NOT NEW.city OR OLD.status IS NOT NEW.status
        OR OLD.must_change_password IS NOT NEW.must_change_password
      BEGIN
        DELETE FROM web_sessions WHERE user_id=NEW.id;
        DELETE FROM feedback_mini_sessions WHERE user_id=NEW.id;
      END;
      CREATE TABLE IF NOT EXISTS feedback_mini_uploads (
        id TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), upload_key TEXT NOT NULL,
        filename TEXT NOT NULL, content_type TEXT NOT NULL, content BLOB NOT NULL,
        digest TEXT NOT NULL, expires_at INTEGER NOT NULL, UNIQUE(user_id,upload_key)
      );
      CREATE TABLE IF NOT EXISTS feedback_mini_requests (
        user_id INTEGER NOT NULL REFERENCES users(id), operation TEXT NOT NULL, request_key TEXT NOT NULL,
        digest TEXT NOT NULL, response_json TEXT NOT NULL, created_at TEXT NOT NULL,
        PRIMARY KEY(user_id,operation,request_key)
      );
    """)
    conn.execute("INSERT OR IGNORE INTO schema_migrations(version,description,applied_at) VALUES(?,?,?)",
                 ("20261126_001", "微信小程序身份绑定、反馈来源及提交幂等", now_text()))
    conn.execute(
        "INSERT OR IGNORE INTO schema_migrations(version,description,applied_at) VALUES(?,?,?)",
        ("20261106_002", "一线反馈管理员批量软删除", now_text()),
    )
    option_defaults = {
        "business_stage": ["接单", "预约", "上门", "检测", "验收", "回单", "转派", "质检", "收费", "其他"],
        "problem_category": ["流程繁琐", "系统异常", "规则不清", "工具问题", "支撑协同", "培训操作", "其他"],
        "involved_system": ["智慧装维H5", "智慧装维PC端", "其他"],
    }
    for option_type, values in option_defaults.items():
        for ordinal, value in enumerate(values):
            conn.execute(
                """INSERT OR IGNORE INTO feedback_options(
                   option_type,value,ordinal,enabled,created_at,updated_at)
                   VALUES(?,?,?,1,?,?)""",
                (option_type, value, ordinal, now_text(), now_text()),
            )
    conn.execute(
        """INSERT OR IGNORE INTO feedback_settings(key,value_json,updated_at)
           VALUES('attachment_policy',?,?)""",
        (json.dumps({"max_files": 5, "max_file_mb": 10, "extensions": ["jpg", "jpeg", "png", "pdf", "doc", "docx", "xls", "xlsx"]}, ensure_ascii=False), now_text()),
    )
    conn.execute(
        """INSERT OR IGNORE INTO feedback_settings(key,value_json,updated_at)
           VALUES('sla_policy',?,?)""",
        (json.dumps({"enabled": False, "triage_hours": None, "processing_hours": None, "reminder_hours": None}, ensure_ascii=False), now_text()),
    )
    city_map = {
        "杭州市": ("南昌市", "东湖区"),
        "宁波市": ("九江市", "浔阳区"),
        "温州市": ("上饶市", "信州区"),
        "嘉兴市": ("抚州市", "临川区"),
        "绍兴市": ("宜春市", "袁州区"),
        "金华市": ("吉安市", "吉州区"),
    }
    if conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='dataset_1'"
    ).fetchone():
        for old_city, (new_city, new_county) in city_map.items():
            conn.execute(
                'UPDATE dataset_1 SET c_2=?,c_3=? WHERE c_2=?',
                (new_city, new_county, old_city),
            )

    report = conn.execute(
        "SELECT current_published_version FROM reports WHERE name='线下工单响应表'"
    ).fetchone()
    if not report or not report["current_published_version"]:
        return
    version = conn.execute(
        "SELECT id,config_json FROM report_versions WHERE id=?",
        (report["current_published_version"],),
    ).fetchone()
    config = json.loads(version["config_json"])
    formulas = {
        row["name"]: row["id"]
        for row in conn.execute(
            "SELECT id,name FROM formulas WHERE table_id=(SELECT id FROM data_tables WHERE name='线下工单')"
        )
    }
    changed = False
    for component in config.get("components", []):
        if component.get("id") == "chart-city":
            total_id = formulas.get("工单总数")
            if total_id and total_id not in component.get("formula_ids", []):
                component["formula_ids"] = [total_id, *component.get("formula_ids", [])]
                changed = True
    if changed:
        conn.execute(
            "UPDATE report_versions SET config_json=? WHERE id=?",
            (json.dumps(config, ensure_ascii=False), version["id"]),
        )


def _random_password() -> str:
    """生成随机初始密码。

    安全要求：源码中不得出现任何硬编码默认口令（避免已知默认凭证风险），
    初始密码改为运行时随机生成，并强制首次登录修改。

    自动化测试/本地开发可通过环境变量 SEED_INITIAL_PASSWORD 指定固定初始密码，
    注意：生产环境不要设置该变量，否则会退回可预测的初始密码。
    """
    override = os.environ.get("SEED_INITIAL_PASSWORD")
    if override:
        return override
    return "Rp" + secrets.token_urlsafe(14)


def _seed_payroll(conn: sqlite3.Connection) -> None:
    now = now_text()
    admin = conn.execute("SELECT id FROM users WHERE username='admin'").fetchone()
    # 注意：不再自动创建 nanchang_payroll 等填报账号（安全整改：避免默认/弱口令账号被反复重建），
    # 各地市填报账号统一由管理员在「用户管理」中创建。
    if admin and not conn.execute("SELECT 1 FROM payroll_templates LIMIT 1").fetchone():
        source = BASE_DIR / "assets" / "薪酬收集表模板_V2.1.xlsx"
        target = PAYROLL_TEMPLATE_DIR / "薪酬收集表模板_V2.1.xlsx"
        if source.exists():
            shutil.copy2(source, target)
            conn.execute(
                """INSERT INTO payroll_templates(version,filename,stored_path,effective_date,status,
                   created_by,created_at,updated_at) VALUES(?,?,?,?, 'active',?,?,?)""",
                (
                    "V2.1",
                    target.name,
                    str(target),
                    now[:10],
                    admin["id"],
                    now,
                    now,
                ),
            )


def _seed(conn: sqlite3.Connection) -> None:
    if conn.execute("SELECT COUNT(*) FROM departments").fetchone()[0]:
        return
    now = now_text()
    departments = ["数据管理部", "网络运营部", "客户服务部"]
    conn.executemany(
        "INSERT INTO departments(name,status,created_at,updated_at) VALUES(?,?,?,?)",
        [(name, "active", now, now) for name in departments],
    )
    dept_ids = {
        row["name"]: row["id"] for row in conn.execute("SELECT id,name FROM departments")
    }
    users = [
        ("admin", "系统管理员", "admin", "数据管理部", None),
        ("designer", "报表设计员", "designer", "网络运营部", None),
        ("viewer", "运营查看员", "viewer", "客户服务部", None),
    ]
    for username, display_name, role, dept, city in users:
        password = _random_password()
        conn.execute(
            """INSERT INTO users(username,display_name,password_hash,role,department_id,status,
               city,must_change_password,created_at,updated_at) VALUES(?,?,?,?,?,'active',?,1,?,?)""",
            (username, display_name, hash_password(password), role, dept_ids[dept], city, now, now),
        )
        print(f"[init] 已创建初始账号 {username}，初始密码：{password}（首次登录必须修改）")
    admin_id = conn.execute("SELECT id FROM users WHERE username='admin'").fetchone()[0]
    physical = "dataset_1"
    conn.execute(
        """INSERT INTO data_tables(name,source_file,source_sheet,physical_table,
           owner_department_id,row_count,column_count,status,created_by,created_at,updated_at)
           VALUES(?,?,?,?,?,12,22,'ready',?,?,?)""",
        ("线下工单", "线下工单示例.xlsx", "工单明细", physical, dept_ids["网络运营部"], admin_id, now, now),
    )
    table_id = conn.execute("SELECT id FROM data_tables WHERE name='线下工单'").fetchone()[0]
    for ordinal, (name, data_type) in enumerate(DEMO_FIELDS):
        cursor = conn.execute(
            """INSERT INTO table_fields(table_id,display_name,original_name,internal_name,
               data_type,date_format,ordinal) VALUES(?,?,?,?,?,?,?)""",
            (table_id, name, name, f"c_{ordinal + 1}", data_type, "YYYY-MM-DD HH:mm:ss" if data_type == "datetime" else None, ordinal),
        )
        if name == "工单流水号":
            conn.execute("UPDATE data_tables SET unique_field_id=? WHERE id=?", (cursor.lastrowid, table_id))
    columns = ",".join(f'"c_{i + 1}" TEXT' for i in range(len(DEMO_FIELDS)))
    conn.execute(f'CREATE TABLE IF NOT EXISTS "{physical}" (_row_id INTEGER PRIMARY KEY AUTOINCREMENT,{columns})')
    base = datetime.now(ZoneInfo(TIMEZONE)).replace(minute=0, second=0, microsecond=0)
    cities = [("南昌市", "东湖区"), ("南昌市", "西湖区"), ("九江市", "浔阳区"), ("上饶市", "信州区")]
    demo_rows: list[list[Any]] = []
    for index in range(12):
        city, county = cities[index % len(cities)]
        created = base - timedelta(days=72 - index * 6)
        deadline = created + timedelta(hours=24)
        archived = None if index in (2, 9) else deadline + timedelta(hours=(-5 if index % 4 else 3))
        is_overdue = (archived or base) > deadline
        demo_rows.append([
            f"WO2026{index + 1:04d}", city, county, created.isoformat(sep=" ", timespec="seconds"),
            archived.isoformat(sep=" ", timespec="seconds") if archived else None,
            "归档" if archived else "处理中", "已完成" if archived else "处理中",
            ["张伟", "李娜", "王强"][index % 3], ["启明代维", "卓越网络"][index % 2],
            f"1380000{index:04d}", f"u{100 + index}", ["陈晨", "周宁", "何敏"][index % 3],
            (created + timedelta(hours=1)).isoformat(sep=" ", timespec="seconds"),
            (created + timedelta(hours=2)).isoformat(sep=" ", timespec="seconds"),
            deadline.isoformat(sep=" ", timespec="seconds"), "是" if is_overdue else "否",
            f"KD{880000 + index}", f"SL{660000 + index}", f"1390000{index:04d}",
            f"{city}{county}示例路{index + 1}号", "家庭宽带", "故障处理",
        ])
    placeholders = ",".join("?" for _ in DEMO_FIELDS)
    conn.executemany(
        f'INSERT INTO "{physical}" ({",".join(f"c_{i + 1}" for i in range(len(DEMO_FIELDS)))}) VALUES({placeholders})',
        demo_rows,
    )
    for department_id in dept_ids.values():
        conn.execute(
            "INSERT INTO table_permissions(department_id,table_id) VALUES(?,?)",
            (department_id, table_id),
        )
    formula_specs = [
        (
            "工单总数", "COUNT_DISTINCT(工单流水号)",
            {"type": "function", "name": "COUNT_DISTINCT", "args": [{"type": "field", "name": "工单流水号"}]},
            "number", "number",
        ),
        (
            "线下工单超时数", "COUNT_DISTINCT(工单流水号, COALESCE(归档时间, NOW()) > 完成时限)",
            {"type": "function", "name": "COUNT_DISTINCT", "args": [{"type": "field", "name": "工单流水号"}, {"type": "binary", "op": ">", "left": {"type": "function", "name": "COALESCE", "args": [{"type": "field", "name": "归档时间"}, {"type": "function", "name": "NOW", "args": []}]}, "right": {"type": "field", "name": "完成时限"}}]},
            "number", "number",
        ),
        (
            "线下工单及时率", "COUNT_DISTINCT(工单流水号, COALESCE(归档时间, NOW()) <= 完成时限) / COUNT_DISTINCT(工单流水号)",
            {"type": "binary", "op": "/", "left": {"type": "function", "name": "COUNT_DISTINCT", "args": [{"type": "field", "name": "工单流水号"}, {"type": "binary", "op": "<=", "left": {"type": "function", "name": "COALESCE", "args": [{"type": "field", "name": "归档时间"}, {"type": "function", "name": "NOW", "args": []}]}, "right": {"type": "field", "name": "完成时限"}}]}, "right": {"type": "function", "name": "COUNT_DISTINCT", "args": [{"type": "field", "name": "工单流水号"}]}},
            "number", "percent",
        ),
    ]
    formula_ids: dict[str, int] = {}
    for name, expression, ast, output_type, display_format in formula_specs:
        cursor = conn.execute(
            """INSERT INTO formulas(name,expression,ast_json,output_type,display_format,
               calculation_level,table_id,created_by,created_at,updated_at)
               VALUES(?,?,?,?,?,'aggregate',?,?,?,?)""",
            (name, expression, json.dumps(ast, ensure_ascii=False), output_type, display_format, table_id, admin_id, now, now),
        )
        formula_ids[name] = cursor.lastrowid
    report_config = {
        "data_table_id": table_id,
        "global_filters": ["建单时间", "地市", "区县", "工单状态"],
        "components": [
            {"id": "kpi-total", "type": "metric", "title": "工单总数", "formula_id": formula_ids["工单总数"], "x": 0, "y": 0, "w": 3, "h": 2},
            {"id": "kpi-rate", "type": "metric", "title": "线下工单及时率", "formula_id": formula_ids["线下工单及时率"], "x": 3, "y": 0, "w": 3, "h": 2},
            {"id": "kpi-overdue", "type": "metric", "title": "线下工单超时数", "formula_id": formula_ids["线下工单超时数"], "x": 6, "y": 0, "w": 3, "h": 2},
            {"id": "chart-city", "type": "bar", "title": "各地市及时率", "dimensions": ["地市"], "formula_ids": [formula_ids["工单总数"], formula_ids["线下工单及时率"], formula_ids["线下工单超时数"]], "x": 0, "y": 2, "w": 6, "h": 4},
            {"id": "table-month", "type": "table", "title": "月度响应统计", "dimensions": [{"field": "建单时间", "granularity": "month"}], "formula_ids": list(formula_ids.values()), "x": 6, "y": 2, "w": 6, "h": 4},
        ],
    }
    report_cursor = conn.execute(
        """INSERT INTO reports(name,description,owner_department_id,created_by,status,
           created_at,updated_at) VALUES(?,?,?,?, 'published',?,?)""",
        ("线下工单响应表", "按月份、地市和区县分析工单响应及时情况", dept_ids["网络运营部"], admin_id, now, now),
    )
    report_id = report_cursor.lastrowid
    version_cursor = conn.execute(
        """INSERT INTO report_versions(report_id,version_number,status,config_json,
           created_by,created_at,published_at) VALUES(?,1,'published',?,?,?,?)""",
        (report_id, json.dumps(report_config, ensure_ascii=False), admin_id, now, now),
    )
    conn.execute(
        "UPDATE reports SET current_published_version=? WHERE id=?",
        (version_cursor.lastrowid, report_id),
    )
    for department_id in dept_ids.values():
        conn.execute(
            "INSERT INTO report_permissions(department_id,report_id) VALUES(?,?)",
            (department_id, report_id),
        )
    conn.execute(
        """INSERT INTO audit_logs(user_id,department_id,action,object_type,object_id,
           result,ip_address,summary,created_at) VALUES(?,?, 'system.initialize','system','1',
           'success','127.0.0.1','初始化演示数据',?)""",
        (admin_id, dept_ids["数据管理部"], now),
    )


def audit(
    conn: sqlite3.Connection,
    *,
    user: dict[str, Any] | None,
    action: str,
    object_type: str,
    object_id: str | int | None,
    result: str = "success",
    ip_address: str | None = None,
    summary: str = "",
) -> None:
    conn.execute(
        """INSERT INTO audit_logs(user_id,department_id,action,object_type,object_id,
           result,ip_address,summary,created_at) VALUES(?,?,?,?,?,?,?,?,?)""",
        (
            user.get("id") if user else None,
            user.get("department_id") if user else None,
            action,
            object_type,
            str(object_id) if object_id is not None else None,
            result,
            ip_address,
            summary,
            now_text(),
        ),
    )
