import json
import os
import secrets
import sqlite3
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from io import BytesIO
from pathlib import Path
from threading import Event
from unittest.mock import patch

from fastapi.testclient import TestClient
from starlette.responses import FileResponse
from openpyxl import Workbook, load_workbook

from app import data_access, db, work_order_audit, work_order_rules
from app.main import app
from app.work_order_import import HEADERS
from app.work_order_rules import UNKNOWN_SCHOOL, evaluate, is_school_address, school_address_fields, school_name

FIELDS = (
    "serial city county number created archived result lat lon deadline access standard "
    "address clock account product order_type ended dispatch modem stb mesh terminal_category terminal_id"
).split()
MONTH = "2026-11"


def order(serial, archived="2026-11-20 12:00:00", **changes):
    raw = {"serial":serial,"city":"南昌","county":"东湖区","archived":archived,
           "created": archived,"result":"安装成功","number":serial.removeprefix("JX-"),
           "lat":"28.1","lon":"115.1","product":"有线宽带","order_type":"新装",
           "clock":"2026-11-20 09:00:00","ended":"2026-11-20 09:25:00",
           "dispatch":0,"account":"账号-"+serial,"modem":serial,"terminal_category":"宽带终端","terminal_id":serial,
           "address":"幸福小区1栋101室","standard":"幸福小区1栋101室"}
    raw.update(changes)
    return raw


def records(rows):
    return [(r["serial"],r["city"],r["archived"][:7],r) for r in rows]


def upload_file(sheets):
    wb=Workbook()
    wb.remove(wb.active)
    for name,fields,rows in sheets:
        sheet=wb.create_sheet(name)
        if fields:
            sheet.append([HEADERS[k][0] for k in fields])
        for row in rows:
            if isinstance(row,dict):
                sheet.append([row.get(field) for field in (fields or FIELDS)])
            else:
                sheet.append(row)
    f=BytesIO()
    wb.save(f)
    return f.getvalue()


class WorkOrderRules(unittest.TestCase):
    def test_individual_thresholds_and_remote_scope(self):
        a=order("JX-1",created="2026-11-13 12:00:00",clock="2026-11-20 00:00:00",ended="2026-11-20 00:10:00")
        b=order("JX-2",created="2026-11-13 12:00:01",clock="2026-11-20 06:00:00",ended="2026-11-20 05:59:59")
        c=order("JX-3",order_type="宽带远程销户",dispatch=5,clock="2026-11-20 05:00:00",ended="2026-11-20 05:00:00")
        d=order("JX-4",result="安装失败",dispatch=5)
        z=order("JX-5",clock="2026-11-20 06:00:00",ended="2026-11-20 06:00:00")
        result=evaluate(records([a,b,c,d,z]),MONTH)
        self.assertEqual(set(result.hits["R03"]),{"JX-1"})
        self.assertEqual(set(result.hits["R06"]),{"JX-1","JX-5"})
        self.assertTrue(any(q[0]=="JX-2" and "早于" in q[3] for q in result.quality))

    def test_60_minutes_720_hours_and_overlap(self):
        rows=[
            order("JX-1",archived="2026-10-31 12:00:00",number="00001",account="装维1",
                  clock="2026-10-31 09:00:00",ended="2026-10-31 09:30:00"),
            order("JX-2",archived="2026-11-01 11:00:00",number="00002",account="装维1",county="西湖区",
                  clock="2026-10-31 09:30:00",ended="2026-10-31 10:01:00"),
            order("JX-3",archived="2026-11-01 11:00:00",number="00003",account="装维1",
                  clock="2026-10-31 10:00:00",ended="2026-10-31 10:30:00",
                  address="幸福小区1栋102室",standard="幸福小区1栋102室"),
            order("JX-4",archived="2026-11-01 11:00:00",number="00003",account="装维1",
                  clock="2026-10-31 10:30:00",ended="2026-10-31 11:00:00",
                  address="幸福小区1栋103室",standard="幸福小区1栋103室"),
            order("JX-5",archived="2026-11-30 12:00:00",number="00004"),
            order("JX-6",archived="2026-11-29 12:00:00",number="00004"),
            order("JX-7",archived="2026-11-28 12:00:00",number="00004"),
            order("JX-8",archived="2026-11-27 12:00:00",number="00004"),
        ]
        result=evaluate(records(rows),MONTH)
        self.assertEqual(set(result.hits["R02"]),{"JX-2","JX-3"})
        self.assertIn("JX-1",result.hits["R02"]["JX-2"].evidence.members)
        self.assertEqual(set(result.hits["R07"]),{"JX-2","JX-3"})
        self.assertEqual(set(result.hits["R05"]),{"JX-5","JX-6","JX-7","JX-8"})
        self.assertIn("JX-1",result.hits["R05"]["JX-5"].evidence.members)

    def test_coordinates_majority_exact_threshold_and_tie(self):
        rows=[order(f"JX-{i}",archived=f"2026-11-20 12:0{i}:00",
                    lat="28.12" if i==0 else "28.1",lon="115.1") for i in range(5)]
        rows[1]["address"]=rows[1]["standard"]="幸福小区2栋101室"
        rows[2]["address"]=rows[2]["standard"]="幸福小区1栋102室"
        rows[-1]["lon"]="115.1000000001"
        result=evaluate(records(rows),MONTH)
        self.assertEqual(set(result.hits["R01"]),{"JX-0"})
        with patch("app.work_order_rules.distance",return_value=1000):
            result=evaluate(records(rows[:2]),MONTH)
            self.assertEqual(set(result.hits["R01"]),{"JX-0","JX-1"})
        tied=[order(f"JX-{i}",lat="28.10" if i<3 else "28.12") for i in range(6)]
        self.assertEqual(len(evaluate(records(tied),MONTH).hits["R01"]),6)
        chain=[order(f"JX-{i}",lat=str(28.1+i*0.007)) for i in range(3)]
        self.assertEqual(set(evaluate(records(chain),MONTH).hits["R01"]),{"JX-0","JX-2"})
        tied[-1]["order_type"]="宽带远程销户"
        self.assertEqual(set(evaluate(records(tied),MONTH).hits["R01"]),{"JX-3","JX-4"})

    def test_r05_counts_distinct_orders_with_the_same_number_and_types(self):
        rows=[order(f"JX-{i}",number="001",product="自定义产品",order_type="有线宽带",
                    business_type="家庭新装") for i in range(5)]
        for row in rows:
            row.pop("modem")
            row.pop("terminal_category")
            row.pop("terminal_id")
        self.assertFalse(evaluate(records([*rows[:4],rows[0]]),MONTH).hits["R04"])
        for change in ({"order_type":"移机"},{"product":"另一产品"},{"number":"002"},{"city":"九江"},
                       {"result":"安装失败"},{"number":""},{"product":"#单元格错误"}):
            with self.subTest(change=change):
                self.assertFalse(evaluate(records([*rows[:4],dict(rows[-1],**change)]),MONTH).hits["R04"])
        result=evaluate(records(rows),MONTH)
        self.assertEqual(len(result.hits["R04"]),5)
        self.assertEqual(result.hits["R04"]["JX-4"].evidence.values["不同工单数"],5)
        self.assertEqual(result.coverage["东湖区"]["R04_可参与"],5)

    def test_r05_excludes_replacements_and_counts_only_hits_in_the_target_month(self):
        # Five matching orders of any of these types must still be excluded.
        for types in ({"order_type":"有线宽带换机"},{"business_type":"上门换机"},
                      {"product":"光猫换机","business_type":"新装"}):
            with self.subTest(types=types):
                rows=[order(f"JX-{i}",number="001",**types) for i in range(5)]
                self.assertFalse(evaluate(records(rows),MONTH).hits["R04"])
        rows=[order("JX-0",archived="2026-10-20 12:00:00",number="001")]
        rows.extend(order(f"JX-{i}",archived="2026-11-19 12:00:00",number="001") for i in range(1,5))
        self.assertEqual(set(evaluate(records(rows),MONTH).hits["R04"]),{"JX-1","JX-2","JX-3","JX-4"})
        rows[-1]["archived"]="2026-11-19 12:00:01"
        self.assertFalse(evaluate(records(rows),MONTH).hits["R04"])

    def test_retired_indicators_do_not_create_anomalies(self):
        rows = [
            order("LONG", created="2026-11-01 08:00:00", dispatch=5, number="001"),
            order("SHARED-ADDRESS", number="002"),
            order("SAME-COORDS", number="003", address="幸福小区2栋201室", standard="幸福小区2栋201室"),
            order("FAILED", result="安装失败", dispatch=6),
        ]
        result = evaluate(records(rows), MONTH)
        self.assertEqual(list(result.hits), [f"R{i:02}" for i in range(1, 8)])
        self.assertTrue(all(not hits for hits in result.hits.values()))
        self.assertEqual(result.coverage["东湖区"]["工单"], 4)

    def test_broadband_install_and_replacement_filters(self):
        opts = {"order_type":"有线宽带","business_type":"家庭新装","ended":"2026-11-20 09:10:00","dispatch":5}
        eligible = [order(f"JX-{i}", **opts) for i in range(1,6)]
        cases = [
            order("JX-6", **(opts | {"business_type":"千里眼新装"})),
            order("JX-7", **(opts | {"business_type":"移机"})),
            order("JX-8", **(opts | {"order_type":"IPTV业务"})),
            order("JX-9", **(opts | {"business_type":"新装+换机"})),
            order("JX-10", **(opts | {"order_type":"网关换机"})),
            order("JX-11", **(opts | {"business_type":""})),
        ]
        self.assertFalse(evaluate(records(eligible[:4]+cases),MONTH).hits["R05"])
        result = evaluate(records(eligible+cases),MONTH)
        self.assertEqual(result.coverage["东湖区"]["工单"],9)
        self.assertEqual(result.coverage["东湖区"]["剔除换机"],2)
        self.assertEqual(result.coverage["东湖区"]["参与稽核"],5)
        for rule in ("R05", "R06"):
            self.assertEqual(set(result.hits[rule]),{row["serial"] for row in eligible})
        self.assertFalse({"JX-9","JX-10"} & set(result.hits["R05"]["JX-1"].evidence.members))
        legacy = order("JX-12", order_type="宽带千里眼新装", ended=opts["ended"])
        self.assertFalse(evaluate(records([legacy]),MONTH).hits["R06"])

    def test_overlap_requires_distinct_access_accounts_and_addresses(self):
        common = {"account":"装维1","clock":"2026-11-20 09:00:00","ended":"2026-11-20 10:00:00"}
        first = order("JX-1", access_account="00123", **common)
        location = {"address":"幸福小区1栋102室","standard":"幸福小区1栋102室"}
        same_access = order("JX-2", access_account="00123", **(common | location))
        same_address = order("JX-3", access_account="00456", **common)
        both_distinct = order("JX-4", access_account="00456", **(common | location))
        touching = order("JX-5", access_account="00789", **(common | location | {
            "clock":"2026-11-20 10:00:00", "ended":"2026-11-20 10:30:00"}))
        for other in (same_access,same_address,touching):
            self.assertFalse(evaluate(records([first,other]),MONTH).hits["R07"])
        result = evaluate(records([first,both_distinct]),MONTH)
        self.assertEqual(set(result.hits["R07"]),{"JX-1","JX-4"})
        self.assertEqual([case["接入账号"] for case in result.hits["R07"]["JX-1"].evidence.values["双方工单"]],
                         ["00123","00456"])

    def test_school_and_dormitory_addresses_are_exempt_from_all_rules(self):
        school="职业技术学院南校区1栋101室"
        homes=["幸福小区1栋101室","阳光小区1栋202室"]
        common={"account":"装维1","clock":"2026-11-20 00:01:00","ended":"2026-11-20 00:08:00"}
        schools=[order(f"JX-{i}",address=school,standard=school,**common) for i in range(1,6)]
        schools[0]["standard"]="幸福小区1栋101室"
        schools[1]["address"]="幸福小区1栋101室"
        schools[2]["dispatch"]=5
        schools[3]["address"]="单位宿舍楼2栋602室"
        schools[3]["standard"]="阳光小区2栋602室"
        ordinary=[order(f"JX-{i}",address=address,standard=address,**common) for i,address in enumerate(homes,10)]
        result=evaluate(records(schools+ordinary),MONTH)
        self.assertEqual(result.coverage["东湖区"]["工单"],7)
        self.assertEqual(result.coverage["东湖区"]["参与稽核"],2)
        self.assertEqual(result.coverage["东湖区"]["剔除学校宿舍"],5)
        self.assertTrue(all(set(hits) <= {"JX-10","JX-11"} for hits in result.hits.values()))
        for rule in ("R02","R05"):
            self.assertFalse(result.hits[rule],rule)
        for rule in ("R06","R07"):
            self.assertEqual(set(result.hits[rule]),{"JX-10","JX-11"})
        self.assertEqual(len(result.hits["R03"]),2)
        for address in ("某技校学生宿舍1栋501室","某幼儿园教学楼","某学校东门","某大学校园宿舍"):
            self.assertTrue(is_school_address(address),address)
        for address in ("大学路幸福小区1栋101室","某学校(东门)对面1栋","学生公寓3栋"):
            self.assertTrue(is_school_address(address),address)
        for address in homes:
            self.assertFalse(is_school_address(address),address)

    def test_common_filter_applies_before_cross_month_windows(self):
        settings = {"account":"装维1","clock":"2026-10-31 23:50:00","dispatch":5}
        current = [order("JX-1",number="001",**settings), order("JX-2",number="002",**settings)]
        control = order("HISTORY",archived="2026-10-31 23:51:00",number="003",**settings)
        self.assertEqual(set(evaluate(records([*current, control]), MONTH).hits["R02"]), {"JX-1","JX-2"})
        for change in ({"number":"9003"}, {"number":"９003"}, {"standard":"职工宿舍2栋"},
                       {"order_type":"IPTV"}, {"order_type":"有线宽带","business_type":"千里眼新装"},
                       {"order_type":"有线宽带","business_type":"家庭宽带+泛终端新装+安装"},
                       {"order_type":"家庭宽带+泛终端新装+安装"}):
            with self.subTest(change=change):
                history = dict(control, **change)
                self.assertFalse(evaluate(records([*current, history]), MONTH).hits["R02"])
                excluded = dict(history, archived="2026-11-20 12:00:00")
                outcome = evaluate(records([*current, excluded]), MONTH)
                self.assertTrue(all("HISTORY" not in hits for hits in outcome.hits.values()))
                self.assertTrue(all("HISTORY" not in hit.evidence.members
                                    for hits in outcome.hits.values() for hit in hits.values()))

    def test_extract_school_name_with_location_and_campus_variations(self):
        addresses=["前进东路启明职业技术学院(南校区)3栋501室","明德街道学府大道02启明职业技术学院北校区学生宿舍"]
        for address in addresses:
            raw={"address":address}
            self.assertEqual(school_name(raw,school_address_fields(raw)),"启明职业技术学院")
        raw={"address":"景德镇陶瓷大学南校区","standard":"技校1栋"}
        self.assertEqual(school_name(raw,school_address_fields(raw)),"景德镇陶瓷大学")
        self.assertEqual(school_name({"standard":"校区1栋"},("standard",)),UNKNOWN_SCHOOL)

    def test_quality_issues_do_not_block_unaffected_rules(self):
        rows=[
            order("JX-1",number="001",account="装维1",lat="",dispatch=5,
                  clock="2026-11-20 00:00:00",ended="2026-11-20 00:10:00"),
            order("JX-2",number="002",account="装维1",clock="2026-11-20 00:05:00",ended="2026-11-20 00:30:00"),
            order("JX-3",number="003",account="装维1",clock="2026-11-20 00:10:00",ended="2026-11-20 00:40:00",
                  archived="2026-10-31 11:00:00",county=""),
        ]
        result=evaluate(records(rows),MONTH)
        self.assertEqual(result.coverage["东湖区"]["工单"],2)
        self.assertEqual(result.coverage["东湖区"]["R01_缺失"],1)
        self.assertEqual({q[0] for q in result.quality},{"JX-1"})
        for rule in ("R02","R03"):
            self.assertEqual(set(result.hits[rule]),{"JX-1","JX-2"})
        self.assertEqual(set(result.hits["R06"]),{"JX-1"})


class WorkOrderAPI(unittest.TestCase):
    def setUp(self):
        temp=self.enterContext(tempfile.TemporaryDirectory(prefix="wo-audit-test-"))
        self.enterContext(patch("app.db.DB_PATH",Path(temp)/"audit.db"))
        self.enterContext(patch("app.work_order_audit.UPLOAD_DIR",Path(temp)/"upload"))
        self.enterContext(patch("app.work_order_audit.EXPORT_DIR",Path(temp)/"exports"))
        self.secret=secrets.token_urlsafe(24)
        self.enterContext(patch.dict(os.environ,{"SEED_INITIAL_PASSWORD":self.secret}))
        self.client=self.enterContext(TestClient(app))
        self.admin=self.auth("admin")

    def auth(self, username):
        response=self.client.post("/api/auth/login",json={"username":username,"password":self.secret})
        self.assertEqual(response.status_code,200,response.text)
        return {"Authorization":"Bearer "+response.json()["access_token"]}

    def upload(self, filename, contents, claim=None):
        response=self.client.post("/api/work-order-audit/imports",headers=self.admin,
                                  files={"file":(filename,contents)},data=claim)
        self.assertEqual(response.status_code,200,response.text)
        return response.json()

    def get(self, path, **params):
        result=self.client.get("/api/work-order-audit/"+path,headers=self.admin,params=params)
        self.assertEqual(result.status_code,200,result.text)
        return result.json()

    def enqueue(self, name, contents):
        response=self.client.post("/api/work-order-audit/import-jobs",headers=self.admin,files={"file":(name,contents)})
        self.assertEqual(response.status_code,202,response.text)
        return response.json()

    def wait_job(self, job_id, status):
        deadline=time.monotonic()+8
        while time.monotonic()<deadline:
            row=next(job for job in self.get("import-jobs") if job["id"]==job_id)
            if row["status"] in (status,"failed","succeeded"):
                self.assertEqual(row["status"],status,row)
                return row
            time.sleep(.05)
        self.fail(f"导入任务 {job_id} 未进入 {status}")

    def scoped_viewer(self):
        with db.connection() as conn:
            department = conn.execute("SELECT department_id FROM users WHERE username='viewer'").fetchone()[0]
            registry = conn.execute("SELECT id FROM data_tables WHERE physical_table=?", (work_order_audit.PHYSICAL,)).fetchone()[0]
        grant = {"department_id": department, "table_id": registry, "enabled": True,
                 "city_field": "地市", "cities": ["南昌"], "county_field": "区县", "counties": ["东湖区"]}
        response = self.client.put("/api/admin/permissions/table", headers=self.admin, json=grant)
        self.assertEqual(response.status_code, 200, response.text)
        return self.auth("viewer"), grant

    def access_log(self, response, headers=None):
        records = self.client.get("/api/admin/data-access/events", headers=headers or self.admin,
                                  params={"request_id": response.headers["x-request-id"]})
        self.assertEqual(records.status_code, 200, records.text)
        return records.json()["rows"][::-1]

    def test_legacy_grants_fail_closed_across_generic_exits(self):
        viewer = self.auth("viewer")
        self.assertEqual(self.client.get("/api/datasets", headers=viewer).json(), [])
        with db.connection() as conn:
            report_id = conn.execute("SELECT id FROM reports WHERE name='线下工单响应表'").fetchone()["id"]
            table_id = conn.execute("""SELECT json_extract(v.config_json,'$.data_table_id')
                FROM reports r JOIN report_versions v ON v.id=r.current_published_version WHERE r.id=?""",
                (report_id,)).fetchone()[0]
            department = conn.execute("SELECT department_id FROM users WHERE username='viewer'").fetchone()[0]
        for route in ("rows", "values?field=地市", "export"):
            response = self.client.get(f"/api/datasets/{table_id}/{route}", headers=viewer)
            self.assertEqual(response.status_code, 403, response.text)
            self.assertEqual(self.access_log(response)[0]["phase"], "rejected")
        report = f"/api/reports/{report_id}"
        self.assertEqual(self.client.post(report + "/query", headers=viewer, json={}).status_code, 403)
        self.assertEqual(self.client.get(report + "/export", headers=viewer).status_code, 403)
        grant = {"department_id": department, "table_id": table_id, "enabled": True}
        for invalid in ({}, {"city_field":"不存在字段","cities":["南昌市"]}, {"full_table":True}):
            response = self.client.put("/api/admin/permissions/table", headers=self.admin, json=grant | invalid)
            self.assertEqual(response.status_code, 422, response.text)
        scoped = grant | {"city_field":"地市","cities":["南昌市"],"county_field":"区县","counties":["东湖区"]}
        self.assertEqual(self.client.put("/api/admin/permissions/table", headers=self.admin, json=scoped).status_code, 200)
        rows = self.client.get(f"/api/datasets/{table_id}/rows", headers=viewer).json()
        self.assertGreater(rows["total"], 0)
        self.assertEqual(rows["table"]["row_count"], rows["total"])
        self.assertTrue(all(row["区县"] == "东湖区" for row in rows["rows"]))
        self.assertEqual(self.client.get(f"/api/datasets/{table_id}/values", headers=viewer,
                                         params={"field":"区县"}).json(), ["东湖区"])
        exported = self.client.get(f"/api/datasets/{table_id}/export", headers=viewer, params={
            "filters":json.dumps({"区县":["西湖区"]}),
        })
        self.assertEqual(exported.status_code, 200, exported.text[:200] if exported.status_code != 200 else "")
        self.assertEqual(self.access_log(exported)[0]["row_count"], 0)
        self.assertEqual(self.client.post(report + "/query", headers=viewer, json={}).status_code, 200)
        with db.connection() as conn:
            conn.execute("UPDATE row_permissions SET counties_json='invalid' WHERE department_id=? AND table_id=?",
                         (department,table_id))
        self.assertEqual(self.client.get(f"/api/datasets/{table_id}/rows", headers=viewer).status_code, 403)

    def test_explicit_full_table_requires_approved_reference_table(self):
        viewer = self.auth("viewer")
        with db.connection() as conn:
            now = db.now_text()
            table = conn.execute("""INSERT INTO data_tables(name,source_file,physical_table,column_count,status,created_at,updated_at)
                VALUES('合成说明表','synthetic','reference_data',1,'ready',?,?)""", (now, now)).lastrowid
            conn.execute("CREATE TABLE reference_data(_row_id INTEGER PRIMARY KEY, note TEXT)")
            conn.execute("INSERT INTO reference_data(note) VALUES ('虚构说明')")
            conn.execute("""INSERT INTO table_fields(table_id,display_name,original_name,internal_name,data_type,ordinal)
                VALUES (?,'说明','说明','note','text',0)""", (table,))
            department = conn.execute("SELECT department_id FROM users WHERE username='viewer'").fetchone()[0]
        grant = {"table_id":table,"department_id":department,"full_table":True}
        with patch.dict(os.environ, {"DATA_FULL_TABLE_IDS":str(table)}):
            self.assertEqual(self.client.put("/api/admin/permissions/table",json=grant,headers=self.admin).status_code,200)
            rows = self.client.get(f"/api/datasets/{table}/rows", headers=viewer).json()["rows"]
            self.assertEqual([row["说明"] for row in rows], ["虚构说明"])
        self.assertEqual(self.client.get(f"/api/datasets/{table}/rows", headers=viewer).status_code,403)

    def test_bound_dataset_only_returns_the_actors_city(self):
        with db.connection() as conn:
            now = db.now_text()
            department = conn.execute("SELECT department_id FROM users WHERE username='viewer'").fetchone()[0]
            table_id = conn.execute("""INSERT INTO data_tables(name,source_file,physical_table,column_count,status,created_at,updated_at)
                VALUES('合成账号表','synthetic','bound_accounts',2,'ready',?,?)""", (now,now)).lastrowid
            conn.execute("CREATE TABLE bound_accounts(_row_id INTEGER PRIMARY KEY, city TEXT, label TEXT)")
            conn.executemany("INSERT INTO bound_accounts(city,label) VALUES (?,?)",
                             [("南昌","合成甲"),("南昌市","合成乙"),("九江市","合成丙"),("", "未分配")])
            conn.executemany("""INSERT INTO table_fields(table_id,display_name,original_name,internal_name,data_type,ordinal)
                VALUES (?,?,?,?, 'text',?)""", [(table_id,"绑定地市","绑定地市","city",0),(table_id,"测试名称","测试名称","label",1)])
        account = self.client.post("/api/admin/users", headers=self.admin, json={
            "username":"synthetic-city-member","display_name":"合成地市成员","password":self.secret,
            "role":"city_uploader","city":"南昌市","department_id":department,
        })
        self.assertEqual(account.status_code,200)
        member = self.auth("synthetic-city-member")
        viewer = self.auth("viewer")
        url = f"/api/datasets/{table_id}"
        grant = {"table_id":table_id,"department_id":department,"bound_city":True,"city_field":"绑定地市"}
        invalid = self.client.put("/api/admin/permissions/table", json=grant|{"cities":["九江市"]}, headers=self.admin)
        self.assertEqual(invalid.status_code,422)
        self.assertEqual(self.client.put("/api/admin/permissions/table", json=grant, headers=self.admin).status_code,200)
        self.assertTrue(self.client.get("/api/auth/me",headers=member).json()["bound_data_access"])
        self.assertEqual([t["id"] for t in self.client.get("/api/datasets",headers=member).json()], [table_id])
        self.assertIsNone(self.client.get(url,headers=member).json()["row_count"])
        local = self.client.get(url+"/rows",headers=member).json()["rows"]
        self.assertEqual({row["测试名称"] for row in local},{"合成甲","合成乙"})
        self.assertEqual(self.client.get(url+"/values",headers=member,params={"field":"绑定地市"}).json(),["南昌","南昌市"])
        self.assertEqual(self.client.get(url+"/export",headers=member).status_code,403)
        self.assertEqual(self.client.get(url+"/rows",headers=viewer).status_code,403)
        self.assertEqual(self.client.get(url+"/rows",headers=self.admin).json()["total"],4)
        with db.connection() as conn:
            conn.execute("UPDATE users SET city='九江市' WHERE id=?", (account.json()["id"],))
        self.assertEqual(self.client.get(url+"/rows",headers=member).status_code,401)
        refreshed = self.auth("synthetic-city-member")
        self.assertEqual([r["测试名称"] for r in self.client.get(url+"/rows",headers=refreshed).json()["rows"]],["合成丙"])

    def test_cross_county_evidence_is_redacted_before_audit_and_export(self):
        viewer, _ = self.scoped_viewer()
        local = order("LOCAL-SYNTHETIC", access_account="00123456789", modem="PRIVATE-LOCAL-ONT",
                      account="合成装维员", dispatch=5)
        foreign = order("FOREIGN-SYNTHETIC", county="西湖区", access_account="00765432109",
                        address="虚构外区地址9栋501室", standard="虚构外区地址9栋501室",
                        number="899881111", lat="28.19", lon="115.18", modem="PRIVATE-FOREIGN-ONT",
                        account="合成装维员")
        fixture = upload_file([("合成工单", [*FIELDS, "access_account"], [local, foreign])])
        self.upload("仅虚构工单.xlsx", fixture)
        base = "/api/work-order-audit/"
        params = {"month":MONTH,"city":"南昌市","rule":"R07"}
        admin = self.get("hits", **params)
        self.assertEqual(admin["total"], 2)
        response = self.client.get(base + "hits", headers=viewer, params=params)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["total"], 1)
        hit_id = response.json()["rows"][0]["id"]
        detail = self.client.get(base + f"hits/{hit_id}", headers=viewer)
        self.assertEqual(detail.status_code, 200, detail.text)
        self.assertTrue(detail.json()["restricted_related"])
        self.assertIn("重叠时段", detail.json()["values"])
        self.assertEqual(detail.json()["related_total"], 0)
        for hidden in (foreign["serial"], foreign["address"], foreign["access_account"], foreign["number"],
                       foreign["lat"], foreign["modem"], local["modem"], "仅虚构工单.xlsx"):
            self.assertNotIn(hidden, detail.text)
        self.assertEqual(detail.headers["cache-control"], "private, no-store")
        record = self.access_log(detail)[0]
        self.assertEqual(record["row_count"], 1)
        self.assertEqual(record["details"]["regions"], [[MONTH, "南昌市", "东湖区"]])
        self.assertEqual(record["details"]["object_counts"], {"main": 1})
        self.assertNotIn(local["serial"], json.dumps(record))
        foreign_id = next(item["id"] for item in admin["rows"] if item["serial"] == foreign["serial"])
        rejected = self.client.get(base + f"hits/{foreign_id:04d}", headers=viewer)
        self.assertEqual(rejected.status_code, 404)
        self.assertEqual(self.access_log(rejected)[0]["status"], 404)
        self.assertEqual(self.client.get("/api/admin/data-access/events", headers=viewer).status_code, 403)
        exported = self.client.get(base + "export", headers=viewer, params={"month": MONTH})
        self.assertEqual(exported.status_code, 200)
        book = load_workbook(BytesIO(exported.content), read_only=True)
        self.addCleanup(book.close)
        self.assertNotIn("命中工单明细", book.sheetnames)
        self.assertNotIn(foreign["serial"], str([list(sheet.values) for sheet in book]))
        self.assertEqual([row["phase"] for row in self.access_log(exported)],
                         ["generated", "delivery_started", "delivery_complete", "file_cleaned"])

    def test_bound_city_access_is_independent_and_inactive_bindings_are_rejected(self):
        self.upload("双地市.xlsx", upload_file([("虚构", FIELDS, [
            order("NC-SYNTHETIC", clock="2026-11-20 05:00:00"),
            order("JJ-SYNTHETIC", city="九江", county="浔阳区", clock="2026-11-20 05:00:00"),
        ])]))
        api = "/api/work-order-audit/"
        with db.connection() as conn:
            department = conn.execute("SELECT department_id FROM users WHERE username='admin'").fetchone()[0]
        account = self.client.post("/api/admin/users", headers=self.admin, json={
            "username":"bound-city-test","display_name":"地市测试","password":self.secret,
            "role":"city_uploader","city":"南昌市","department_id":department,
        })
        self.assertEqual(account.status_code, 200, account.text)
        headers = self.auth("bound-city-test")
        data = self.client.get(api + "hits", headers=headers, params={"month":MONTH,"city":"南昌市","rule":"R03"})
        self.assertEqual(data.status_code, 200, data.text)
        self.assertEqual([row["serial"] for row in data.json()["rows"]], ["NC-SYNTHETIC"])
        self.assertEqual(self.client.get(api + "summary",headers=headers,
                                         params={"month":MONTH,"city":"九江市"}).status_code,403)
        with db.connection() as conn:
            conn.execute("UPDATE users SET city='无效绑定' WHERE id=?", (account.json()["id"],))
        self.assertEqual(self.client.get(api + "context",headers=headers).status_code,401)
        headers = self.auth("bound-city-test")
        self.assertEqual(self.client.get(api + "context",headers=headers).status_code,403)
        with db.connection() as conn:
            conn.execute("UPDATE users SET status='disabled' WHERE id=?", (account.json()["id"],))
        inactive = self.client.get(api + "context",headers=headers)
        self.assertEqual(inactive.status_code,401)
        self.assertEqual(self.access_log(inactive)[0]["status"], 401)

    def test_admin_filtered_workbook_omits_outside_related_orders(self):
        shared = {"account":"合成装维员","clock":"2026-11-20 09:00:00","ended":"2026-11-20 09:25:00"}
        self.upload("隔离地市范围.xlsx", upload_file([("虚构", [*FIELDS, "access_account"], [
            order("EAST-SYNTHETIC", access_account="12345678", **shared),
            order("WEST-SYNTHETIC", access_account="87654321", county="西湖区",
                  address="虚构工单地址7栋205", standard="虚构工单地址7栋205", **shared),
        ])]))
        exported = self.client.get("/api/work-order-audit/export", headers=self.admin,
                                   params={"month":MONTH,"city":"南昌市","county":"东湖区"})
        self.assertEqual(exported.status_code, 200)
        book = load_workbook(BytesIO(exported.content), read_only=True)
        self.addCleanup(book.close)
        text = str(list(book["命中工单明细"].values))
        self.assertIn("EAST-SYNTHETIC", text)
        self.assertNotIn("WEST-SYNTHETIC", text)
        self.assertNotIn("87654321", text)
        generated = self.access_log(exported)[0]
        self.assertEqual(generated["details"]["regions"], [[MONTH,"南昌市","东湖区"]])

    def test_read_budget_deduplicates_and_blocks_new_objects_only_in_enforce_mode(self):
        self.upload("双工单.xlsx", upload_file([("虚构工单", FIELDS, [
            order("SYNTHETIC-A", clock="2026-11-20 05:00:00"), order("SYNTHETIC-B", clock="2026-11-20 05:00:00"),
        ])]))
        viewer, _ = self.scoped_viewer()
        url = "/api/work-order-audit/hits"
        params = {"month":MONTH,"city":"南昌市","rule":"R03","size":1}
        with patch.dict(os.environ, {"DATA_ACCESS_BUDGET_MODE":"enforce","DATA_ACCESS_DAILY_OBJECTS":"1"}):
            first = self.client.get(url, headers=viewer, params=params)
            repeat = self.client.get(url, headers=viewer, params=params)
            self.assertEqual(first.status_code, 200, first.text)
            self.assertEqual(repeat.status_code, 200, repeat.text)
            self.assertEqual(self.access_log(repeat)[0]["details"]["daily_distinct_projected"], 1)
            second = self.client.get(url, headers=viewer, params=params | {"page":2})
            self.assertEqual(second.status_code, 429, second.text)
            self.assertIn("retry-after", second.headers)
            denied = self.access_log(second)[0]
            self.assertEqual(denied["status"], 429)
            self.assertIsNone(denied["row_count"])
            self.assertNotIn("SYNTHETIC-B", second.text)
        with patch.dict(os.environ, {"DATA_ACCESS_BUDGET_MODE":"shadow","DATA_ACCESS_DAILY_OBJECTS":"1"}):
            shadow = self.client.get(url, headers=viewer, params=params | {"page":2})
            self.assertEqual(shadow.status_code, 200, shadow.text)
            self.assertEqual(self.access_log(shadow)[0]["details"]["flags"], ["daily_distinct_objects"])

    def test_export_limit_approval_lifecycle_and_file_measurement(self):
        self.upload("单区县.xlsx", upload_file([("合成", FIELDS, [order("APPROVAL", clock="2026-11-20 05:00:00")])]))
        viewer, _ = self.scoped_viewer()
        account_id = self.client.get("/api/auth/me", headers=viewer).json()["id"]
        uri = "/api/admin/data-access/export-approval"
        export = "/api/work-order-audit/export"
        params = {"month":MONTH,"city":"南昌市","county":"东湖区"}
        with patch.dict(os.environ, {"DATA_ACCESS_EXPORT_ROWS":"2"}):
            reject = self.client.get(export, headers=viewer, params=params)
            self.assertEqual(reject.status_code, 413, reject.text)
            self.assertEqual(self.access_log(reject)[0]["details"]["flags"], ["export_row_limit"])
            self.assertEqual(list(data_access.private_dir().glob("delivery-*")), [])
            approval = {"user_id":account_id,"operation":"work_audit_export","object_id":MONTH,
                        "max_rows":100,"expires_at":(datetime.now(data_access.ZONE)+timedelta(minutes=30)).isoformat(),
                        "reference":"TEST-20261214"}
            self.assertEqual(self.client.put(uri, headers=viewer, json=approval).status_code, 403)
            self.assertEqual(self.client.put(uri, headers=self.admin, json=approval).status_code, 200)
            allowed = self.client.get(export, headers=viewer, params=params | {"month":"2026-12"})
            self.assertEqual(allowed.status_code, 413)
            allowed = self.client.get(export, headers=viewer, params=params)
            self.assertEqual(allowed.status_code, 200)
            gen, start, complete, clean = self.access_log(allowed)
            self.assertEqual(gen["details"]["approval"]["reference"], "TEST-20261214")
            self.assertEqual(gen["row_count"], sum(gen["details"]["sheets"].values()))
            self.assertEqual(complete["details"]["sent_bytes"], len(allowed.content))
            self.assertEqual(complete["export_id"], gen["export_id"])
            self.assertEqual(clean["phase"], "file_cleaned")
            self.assertEqual(list(data_access.private_dir().glob("delivery-*")), [])
            revoke_params = {key: approval[key] for key in ("user_id","operation","object_id")}
            self.assertEqual(self.client.delete(uri, headers=self.admin, params=revoke_params).status_code, 200)
            self.assertEqual(self.client.get(export, headers=viewer, params=params).status_code, 413)

    def test_admin_full_exports_pass_strict_ordinary_limits_and_keep_associated_orders(self):
        self.upload("整月虚构工单.xlsx", upload_file([("合成", FIELDS, [
            order("ADMIN-EXPORT-01", clock="2026-11-20 05:00:00"), order("ADMIN-EXPORT-02", clock="2026-11-20 05:00:00", county="西湖区"),
        ])]))
        related = [f"SYNTHETIC-REFERENCE-{index:03d}" for index in range(120)]
        with work_order_audit._audit_connection() as conn:
            conn.execute("""UPDATE wo_audit_evidence SET orders_json=? WHERE id=(
                SELECT evidence_id FROM wo_audit_hit WHERE rule='R03' AND serial='ADMIN-EXPORT-01'
            )""", (json.dumps(related),))
        with db.connection() as conn:
            report_id, table_id = conn.execute("""SELECT r.id,json_extract(v.config_json,'$.data_table_id')
                FROM reports r JOIN report_versions v ON v.id=r.current_published_version
                WHERE r.name='线下工单响应表'""").fetchone()
        base = "/api/work-order-audit/export"
        params = {"month":MONTH}
        with patch.dict(os.environ, {"DATA_ACCESS_BUDGET_MODE":"enforce",
                                    "DATA_ACCESS_EXPORT_ROWS":"1","DATA_ACCESS_EXPORT_PER_DAY":"1"}):
            work = self.client.get(base, headers=self.admin, params=params)
            book = load_workbook(BytesIO(work.content), read_only=True)
            self.addCleanup(book.close)
            rows = list(book["命中工单明细"].values)
            self.assertIn("ADMIN-EXPORT-02", {row[5] for row in rows[1:]})
            item = next(row for row in rows[1:] if row[5] == "ADMIN-EXPORT-01" and row[3] == "R03")
            self.assertEqual(item[17].split("、"), related)
            for response in (work,
                             self.client.get(f"/api/datasets/{table_id}/export",headers=self.admin),
                             self.client.get(f"/api/reports/{report_id}/export",headers=self.admin)):
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.content.startswith(b"PK"))
                gen, start, complete, clean = self.access_log(response)
                self.assertGreater(gen["row_count"], 1)
                self.assertEqual(gen["details"]["mode"], "admin_audit")
                self.assertEqual(gen["row_count"], sum(gen["details"]["sheets"].values()))
                self.assertEqual(complete["details"]["sent_bytes"], len(response.content))
                self.assertEqual(clean["phase"], "file_cleaned")
            partial = self.client.get(base, headers={**self.admin, "Range":"bytes=0-1"}, params=params)
            self.assertEqual(partial.status_code, 206)
            self.assertEqual(partial.content, b"PK")
            self.assertEqual(self.access_log(partial)[2]["status"], 206)
            self.assertEqual(self.access_log(partial)[2]["details"]["sent_bytes"], 2)

    def test_admin_concurrent_exports_and_audit_storage_outage(self):
        entered = Event()
        finish = Event()
        original = work_order_audit.export_workbook

        def pause(*args):
            artifact = original(*args)
            if not entered.is_set():
                entered.set()
                if not finish.wait(10):
                    raise RuntimeError("并发测试超时")
            return artifact

        url = "/api/work-order-audit/export"
        params = {"month":MONTH}
        with ThreadPoolExecutor() as pool, patch.object(work_order_audit, "export_workbook", side_effect=pause):
            pending = pool.submit(self.client.get, url, headers=self.admin, params=params)
            try:
                self.assertTrue(entered.wait(6))
                parallel = self.client.get(url, headers=self.admin, params=params)
                self.assertEqual(parallel.status_code, 200)
            finally:
                finish.set()
            self.assertEqual(pending.result(timeout=10).status_code, 200)

        viewer, _ = self.scoped_viewer()
        with patch.object(data_access.Access, "record", side_effect=sqlite3.OperationalError("synthetic audit outage")):
            with self.assertLogs("app.data_access", level="ERROR") as notices:
                admin = self.client.get(url, headers=self.admin, params=params)
                limited = self.client.get(url, headers=viewer, params=params)
            self.assertEqual(admin.status_code, 200)
            self.assertTrue(admin.content.startswith(b"PK"))
            self.assertTrue(any("administrator export audit unavailable" in item for item in notices.output))
            self.assertEqual(limited.status_code, 503)
        self.assertEqual(list(data_access.private_dir().glob("delivery-*")), [])

    def test_parallel_export_and_revocation_after_generation(self):
        viewer, grant = self.scoped_viewer()
        entered = Event()
        finish = Event()
        original = work_order_audit.export_workbook

        def pause(*args):
            artifact = original(*args)
            entered.set()
            if not finish.wait(10):
                raise RuntimeError("并发测试超时")
            return artifact

        url = "/api/work-order-audit/export"
        params = {"month":MONTH}
        with ThreadPoolExecutor() as pool, patch.object(work_order_audit, "export_workbook", side_effect=pause):
            pending = pool.submit(self.client.get, url, headers=viewer, params=params)
            try:
                self.assertTrue(entered.wait(6))
                retry = self.client.get(url, headers=viewer, params=params)
                self.assertEqual(retry.status_code, 429, retry.text)
                self.assertEqual(self.access_log(retry)[0]["details"]["flags"], ["export_concurrent"])
                revoke = self.client.put("/api/admin/permissions/table", headers=self.admin,
                                         json=grant | {"enabled":False})
                self.assertEqual(revoke.status_code, 200, revoke.text)
            finally:
                finish.set()
            result = pending.result(timeout=10)
        self.assertEqual(result.status_code, 403, result.text)
        self.assertEqual([row["phase"] for row in self.access_log(result)],
                         ["generated", "delivery_denied", "file_cleaned"])
        self.assertEqual(list(data_access.private_dir().glob("delivery-*")), [])

    def test_interrupted_delivery_is_not_counted_complete_and_stale_files_are_removed(self):
        target = data_access.private_dir() / "delivery-stale.xlsx"
        target.write_bytes(b"synthetic")
        past = time.time() - data_access.LEASE_SECONDS * 3
        os.utime(target, (past,past))
        async def interrupted(response, scope, receive, send):
            await send({"type":"http.response.start","status":200,"headers":response.raw_headers})
            await send({"type":"http.response.body","body":b"PK", "more_body":True})
            raise OSError("synthetic client disconnect")

        with patch.object(FileResponse, "__call__", interrupted):
            with self.assertRaises(ExceptionGroup) as raised:
                self.client.get("/api/work-order-audit/export", headers=self.admin, params={"month":MONTH})
        self.assertTrue(any(isinstance(exc, OSError) for exc in raised.exception.exceptions))
        with data_access.connect() as conn:
            records = conn.execute("""SELECT phase,details FROM access_events
                WHERE operation='work_audit_export' ORDER BY id""").fetchall()
        self.assertEqual([row["phase"] for row in records],
                         ["generated", "delivery_started", "delivery_interrupted", "file_cleaned"])
        self.assertEqual(json.loads(records[2]["details"])["sent_bytes"], 2)
        self.assertEqual(list(data_access.private_dir().glob("delivery-*")), [])

    def test_async_import_releases_http_and_preserves_platform_writes_and_old_report(self):
        self.upload("原记录.xlsx",upload_file([("明细",FIELDS,[order("JX-OLD",clock="2026-11-20 05:00:00")])]))
        during_audit=Event()
        allow_finish=Event()

        def pause_audit(records,month):
            during_audit.set()
            if not allow_finish.wait(8):
                raise RuntimeError("并发验证未及时释放计算")
            return evaluate(records,month)

        workbook=upload_file([("明细",FIELDS,[order("JX-NEW",clock="2026-11-20 05:00:00")])])
        with patch("app.work_order_audit.evaluate",side_effect=pause_audit):
            task=self.enqueue("后台导入.xlsx",workbook)
            self.assertEqual(task["status"],"queued")
            try:
                self.assertTrue(during_audit.wait(6))
                self.assertEqual(self.get("import-jobs")[0]["stage"],"auditing")
                self.assertEqual(self.enqueue("重试.xlsx",workbook)["id"],task["id"])
                self.auth("admin")
                self.assertEqual(self.get("summary",month=MONTH)["total"]["coverage"]["工单"],1)
                tables=self.client.get("/api/datasets",headers=self.admin).json()
                registry=next(t for t in tables if t["name"]=="工单异常稽核数据")
                with db.connection() as conn:
                    db.attach_work_order_registry(conn,registry["physical_table"])
                    self.assertEqual(conn.execute("SELECT COUNT(*) FROM work_order_audit_registry").fetchone()[0],1)
            finally:
                allow_finish.set()
            completed=self.wait_job(task["id"],"succeeded")
        self.assertEqual(completed["result"]["rows_read"],1)
        self.assertEqual(self.get("summary",month=MONTH)["total"]["coverage"]["工单"],2)
        viewer=self.auth("viewer")
        self.assertEqual(self.client.get("/api/work-order-audit/import-jobs",headers=viewer).status_code,403)

    def test_async_import_recovers_a_running_job_and_reports_failed_files(self):
        # Simulate an interrupted worker whose durable job and source file remain.
        lease=sqlite3.connect(db.DB_PATH.with_name("work-order-worker-lock.db"))
        try:
            lease.execute("BEGIN IMMEDIATE")
            task=self.enqueue("恢复导入.xlsx",upload_file([("明细",FIELDS,[order("JX-RECOVER",clock="2026-11-20 05:00:00")])]))
            with db.connection() as conn:
                conn.execute("UPDATE work_order_import_jobs SET status='running',stage='auditing' WHERE id=?",(task["id"],))
        finally:
            lease.close()
        self.assertEqual(self.wait_job(task["id"],"succeeded")["result"]["unique_total"],1)
        failed=self.enqueue("无效.xlsx",b"not a workbook")
        self.assertIn("无法读取Excel",self.wait_job(failed["id"],"failed")["error"])
        self.assertEqual(self.get("summary",month=MONTH)["total"]["coverage"]["工单"],1)

    def snapshot(self):
        city=next(r["hits"] for r in self.get("summary",month=MONTH)["rows"] if r["name"]=="南昌市")
        county=self.get("summary",month=MONTH,city="南昌市")["rows"]
        return city,{r["name"]:r["hits"] for r in county},{
            k:{r["serial"] for r in self.get("hits",month=MONTH,city="南昌市",rule=k)["rows"]} for k in city
        }

    def test_month_snapshots_republish_only_when_inputs_or_dependencies_change(self):
        def versions():
            return {row["month"]:row["revision"] for row in self.get("context")["months"]}

        september=order("JX-SEP",archived="2026-09-20 12:00:00",clock="2026-11-20 05:00:00")
        october=order("JX-OCT",archived="2026-10-31 23:30:00",account="装维X",
                      clock="2026-10-31 23:00:00",ended="2026-10-31 23:20:00")
        november=[order("JX-NOV1",archived="2026-11-01 01:00:00",account="装维X",
                        clock="2026-10-31 23:30:00",ended="2026-10-31 23:55:00"),
                  order("JX-NOV2",archived="2026-11-01 01:00:01",account="装维X",
                        clock="2026-11-01 00:00:00",ended="2026-11-01 00:30:00")]
        december=order("JX-DEC",archived="2026-12-01 12:00:00",clock="2026-11-20 05:00:00",
                       city="九江市",county="浔阳区")
        self.upload("初始.xlsx",upload_file([("明细",FIELDS,[september,*november])]))
        initial=versions()
        self.assertEqual(initial,{"2026-09":1,"2026-11":1})
        untouched_hit=self.get("hits",month="2026-09",city="南昌市",rule="R03")["rows"][0]["id"]
        self.assertEqual(self.get("summary",month=MONTH)["total"]["hits"]["R02"],0)
        self.upload("12月.xlsx",upload_file([("明细",FIELDS,[december])]))
        self.assertEqual(versions(),{**initial,"2026-12":1})

        older=upload_file([("明细",FIELDS,[october])])
        self.upload("补录10月.xlsx",older)
        expected={"2026-09":1,"2026-10":1,"2026-11":2,"2026-12":1}
        self.assertEqual(versions(),expected)
        self.assertEqual(self.get("summary",month=MONTH)["total"]["hits"]["R02"],2)
        self.assertEqual(self.get("staff/rank",month=MONTH,city="南昌市")["rows"][0]["hits"]["R02"],2)
        self.assertEqual(self.get("hits",month="2026-09",city="南昌市",rule="R03")["rows"][0]["id"],untouched_hit)
        self.assertTrue(self.upload("相同文件.xlsx",older)["duplicate_file"])
        self.upload("相同工单不同文件.xlsx",upload_file([("重新排列",FIELDS[::-1],[october,*november])]))
        self.assertEqual(versions(),expected)

        replacement=upload_file([("导入到一半失败",FIELDS,[order("JX-ROLLBACK",clock="2026-11-20 05:00:00")])])
        with patch("app.work_order_audit._publish_months",side_effect=RuntimeError("测试回滚")):
            with self.assertRaisesRegex(RuntimeError,"测试回滚"):
                self.upload("回滚.xlsx",replacement)
        self.assertEqual(versions(),expected)
        self.assertEqual(self.get("summary",month=MONTH)["total"]["coverage"]["工单"],2)

    def test_sheets_dedup_conflicts_history_and_scope(self):
        a=order("JX-1",archived="2026-10-31 23:30:00",clock="2026-10-31 23:00:00",
                ended="2026-10-31 23:20:00",account="装维X")
        b=order("JX-2",archived="2026-11-01 01:00:00",clock="2026-10-31 23:30:00",
                ended="2026-10-31 23:55:00",county="西湖区",account="装维X")
        c=order("JX-3",archived="2026-11-01 01:00:01",clock="2026-11-01 00:00:00",
                ended="2026-11-01 00:30:00",account="装维X")
        octo=self.upload("当月.xlsx",upload_file([("独立表",FIELDS,[b,c])]))
        self.assertEqual(octo["unique_total"],2)
        self.assertEqual(self.snapshot()[0]["R02"],0)
        sheets=[("汇总",None,[["地市","汇总量"],["南昌",3]]),("第二个表",None,[a]),
                ("主表",FIELDS,[b,c]),("重复",FIELDS[::-1],[c]),("空表",None,[])]
        blob=upload_file(sheets)
        report=self.upload("混合结构.xlsx",blob)
        self.assertEqual(report["sheet_counts"],{"imported":3,"skipped":2,"review":0})
        self.assertEqual(report["rows_read"],4)
        self.assertEqual(report["unique_total"],3)
        expected=self.snapshot()
        self.assertEqual(expected[0]["R02"],2)
        self.assertEqual(expected[1]["东湖区"]["R02"],1)
        self.assertEqual(expected[1]["西湖区"]["R02"],1)
        self.assertEqual(expected[2]["R02"],{"JX-2","JX-3"})
        self.assertTrue(self.upload("重复文件.xlsx",blob)["duplicate_file"])
        for sheets in ([("全表",FIELDS,[a,b,c])],[("甲",FIELDS,[a]),("乙",FIELDS[::-1],[b,c])]):
            self.assertEqual(self.upload("一致性.xlsx",upload_file(sheets))["unique_total"],3)
            self.assertEqual(self.snapshot(),expected)
        matched=self.get("hits",month=MONTH,city="南昌市",rule="R02")["rows"]
        hit=self.get("hits/"+str(matched[0]["id"]))
        ref=next(x for x in hit["related"] if x["serial"]=="JX-1")
        self.assertEqual(ref["month"],"2026-10")
        self.assertEqual(ref["raw"]["工单流水号"],"JX-1")
        self.assertEqual(ref["raw"]["创建时间"],"2026-10-31 23:30:00")
        self.assertEqual(ref["raw"]["安装结果"],"安装成功")
        self.assertTrue(any(x["sheet"]=="第二个表" and x["row"]==1 for x in ref["sources"]))
        departments=self.client.get("/api/admin/departments",headers=self.admin).json()
        dept=departments[-1]["id"]
        r=self.client.post("/api/admin/users",headers=self.admin,json={
            "username":"audit-county","display_name":"区县验收","password":self.secret,
            "department_id":dept,"role":"viewer"})
        self.assertEqual(r.status_code,200,r.text)
        tables=self.client.get("/api/datasets",headers=self.admin).json()
        table=next(x for x in tables if x["name"]=="工单异常稽核数据")
        r=self.client.put("/api/admin/permissions/table",headers=self.admin,json={
            "department_id":dept,"table_id":table["id"],"enabled":True,
            "city_field":"地市","cities":["南昌市"],"county_field":"区县","counties":["东湖区"]})
        self.assertEqual(r.status_code,200,r.text)
        scoped=self.auth("audit-county")
        url="/api/work-order-audit/"
        report=self.client.get(url+"summary",headers=scoped,params={"month":MONTH}).json()
        self.assertEqual(report["total"]["name"],"可见范围合计")
        self.assertEqual(report["total"]["coverage"]["工单"],1)
        self.assertEqual(report["total"]["abnormal_count"],1)
        rows=self.client.get(url+"hits",headers=scoped,params={"month":MONTH,"city":"南昌市","rule":"R02"}).json()["rows"]
        self.assertEqual([x["serial"] for x in rows],["JX-3"])
        hit=self.client.get(url+"hits/"+str(rows[0]["id"]),headers=scoped).json()
        self.assertTrue(hit["restricted_related"])
        self.assertNotIn("JX-2",{x["serial"] for x in hit["related"]})
        foreign=next(x["id"] for x in matched if x["serial"]=="JX-2")
        self.assertEqual(self.client.get(url+"hits/"+str(foreign),headers=scoped).status_code,404)

        different={**a,"number":"conflicting"}
        partial=self.upload("冲突.xlsx",upload_file([("未确认",None,[["JX-999","任意内容"]]),
                                                      ("缺报钟时间",[f for f in FIELDS if f!="clock"],[different])]))
        self.assertEqual(partial["state"],"partial")
        self.assertEqual(partial["sheet_counts"]["review"],1)
        self.assertIn("R03",partial["sheets"][1]["affected_rules"])
        self.assertEqual(partial["conflicts"],1)
        self.assertEqual(self.snapshot()[0]["R02"],0)
        quality=self.get("quality",month="2026-10",city="南昌市")
        self.assertEqual(sum("关键字段冲突" in row["reason"] for row in quality["rows"]),2)

    def test_confirmed_coverage_can_show_a_genuine_zero(self):
        rows=[order("JX-1",result="安装失败")]
        self.upload("归档完整.xlsx",upload_file([("明细",FIELDS,rows)]),
                    {"complete_start":"2026-10-02","complete_end":"2026-11-30"})
        report=self.get("summary",month=MONTH,city="南昌市")
        self.assertTrue(report["complete"])
        self.assertTrue(all(value==0 for value in report["rows"][0]["hits"].values()))

    def test_same_type_import_works_without_terminal_columns_and_deduplicates_work_orders(self):
        rows = [order(f"JX-{i}",number="00001",modem=f"设备{i}") for i in range(1,6)]
        base_fields = [f for f in FIELDS if f not in {"modem","stb","mesh","terminal_category","terminal_id"}]
        legacy=self.upload("旧表.xlsx",upload_file([("明细",base_fields,rows)]))
        self.assertNotIn("R04",legacy["sheets"][0]["affected_rules"])
        report=self.get("summary",month=MONTH,city="南昌市")["total"]
        self.assertEqual(report["coverage"]["R04_可参与"],5)
        self.assertEqual(report["hits"]["R04"],5)
        updated=self.upload("终端字段.xlsx",upload_file([("明细",[*base_fields,"modem"],rows)]))
        self.assertNotIn("R04",updated["sheets"][0]["affected_rules"])
        self.assertNotIn("终端类别",updated["sheets"][0]["missing"])
        self.assertNotIn("终端标识",updated["sheets"][0]["missing"])
        self.assertEqual(updated["conflicts"],0)
        self.assertEqual(updated["unique_total"],5)
        report=self.get("summary",month=MONTH,city="南昌市")["total"]
        self.assertEqual(report["coverage"]["工单"],5)
        self.assertEqual(report["hits"]["R04"],5)
        rows[0]["modem"]="另一编号"
        duplicate=self.upload("不同设备编号.xlsx",upload_file([("明细",[*base_fields,"modem"],rows)]))
        self.assertEqual(duplicate["conflicts"],0)
        self.assertEqual(self.get("hits",month=MONTH,city="南昌市",rule="R04")["total"],5)

    def test_same_type_migration_refreshes_existing_results_without_replacing_other_rule_hits(self):
        rows = [order(f"JX-{i}",number="00001",clock="2026-11-20 05:00:00") for i in range(5)]
        rows.append(order("JX-MISSING",number=""))
        self.upload("旧稽核结果.xlsx",upload_file([("明细",FIELDS,rows)]))
        with db.connection(path=db.work_order_db_path()) as conn:
            conn.execute("DELETE FROM schema_migrations WHERE version='work_order_r05_order_count_v2'")
            conn.execute("DELETE FROM wo_audit_hit WHERE rule='R04'")
            conn.execute("""UPDATE wo_audit_coverage SET counts=json_set(counts,'$.R05_终端缺失',5)""")
        before = self.get("hits",month=MONTH,city="南昌市",rule="R03")["rows"]
        work_order_audit.initialize()
        report = self.get("summary",month=MONTH,city="南昌市")["total"]
        self.assertEqual(report["hits"]["R04"],5)
        self.assertEqual(report["coverage"]["R04_可参与"],5)
        self.assertEqual(report["coverage"]["R04_分组字段缺失"],1)
        self.assertNotIn("R05_终端缺失",report["coverage"])
        self.assertEqual(self.get("hits",month=MONTH,city="南昌市",rule="R03")["rows"],before)

    def test_seven_rule_upgrade_republishes_history_and_renumbers_evidence(self):
        self.upload("旧版月份.xlsx", upload_file([("明细", FIELDS, [
            order("KEPT", clock="2026-11-20 05:00:00"), order("RETIRED"),
        ])]))
        with work_order_audit._audit_connection() as conn:
            kept = conn.execute("SELECT id,evidence_id FROM wo_audit_hit WHERE serial='KEPT' AND rule='R03'").fetchone()
            retired = conn.execute("SELECT id FROM wo_audit_row WHERE serial='RETIRED'").fetchone()[0]
            conn.execute("UPDATE wo_audit_hit SET rule='R04' WHERE id=?", (kept["id"],))
            conn.executemany("""INSERT INTO wo_audit_hit
                (month,city,county,rule,serial,reason,values_json,evidence_id,row_id)
                VALUES(?, '南昌市','东湖区', ?, 'RETIRED','旧规则命中','{}',?,?)""",
                ((MONTH, rule, kept["evidence_id"], retired) for rule in ("R01","R06","R07","R11")))
            conn.execute("""INSERT INTO wo_audit_quality(month,city,county,serial,fields,reason,rules,row_id)
                VALUES(?,'南昌市','东湖区','RETIRED','{}','仅影响旧规则','["R06","R07","R11"]',?)""", (MONTH,retired))
            conn.execute("DELETE FROM schema_migrations WHERE version=?", (work_order_audit.AUDIT_RULES_MIGRATION,))
            work_order_audit._publish_months(conn,{MONTH})
        revision = self.get("context")["months"][0]["revision"]
        work_order_audit.initialize()
        self.assertGreater(self.get("context")["months"][0]["revision"], revision)
        data = self.get("summary",month=MONTH)["total"]
        self.assertEqual(data["coverage"]["工单"],2)
        self.assertEqual(data["abnormal_count"],1)
        self.assertEqual(sum(data["hits"].values()),1)
        restored = self.get(f"hits/{kept['id']}")
        self.assertEqual((restored["serial"], restored["rule"]),("KEPT","R03"))
        self.assertFalse(any(row["reason"]=="仅影响旧规则" for row in self.get("quality",month=MONTH)["rows"]))

    def test_generic_terminal_scope_upgrade_republishes_existing_month(self):
        common = {"order_type":"有线宽带", "clock":"2026-11-20 05:00:00"}
        rows = [order("NORMAL", business_type="家庭新装", **common),
                order("GENERIC", business_type="套餐+泛终端新装", **common)]
        current_filter = work_order_rules._new_broadband

        def legacy_filter(raw, order_type, product):
            return current_filter({**raw, "business_type":raw["business_type"].replace("泛终端新装", "新装")},
                                  order_type, product)

        with patch.object(work_order_rules, "_new_broadband", side_effect=legacy_filter):
            self.upload("旧口径.xlsx", upload_file([("明细", [*FIELDS, "business_type"], rows)]))
        self.assertEqual(self.get("hits", month=MONTH, city="南昌市", rule="R03")["total"], 2)
        with work_order_audit._audit_connection() as conn:
            conn.execute("DELETE FROM schema_migrations WHERE version=?",
                         (work_order_audit.AUDIT_GENERIC_TERMINAL_SCOPE_MIGRATION,))
            sources = [tuple(r) for r in conn.execute("SELECT * FROM wo_audit_source_revision")]
        revision = self.get("context")["months"][0]["revision"]
        work_order_audit.initialize()
        self.assertGreater(self.get("context")["months"][0]["revision"], revision)
        report = self.get("summary", month=MONTH)["total"]
        self.assertEqual(report["coverage"]["工单"], 2)
        self.assertEqual(report["coverage"]["参与稽核"], 1)
        self.assertEqual(report["abnormal_count"], 1)
        hits = self.get("hits", month=MONTH, city="南昌市", rule="R03")["rows"]
        self.assertEqual([r["serial"] for r in hits], ["NORMAL"])
        with work_order_audit._audit_connection() as conn:
            self.assertEqual([tuple(r) for r in conn.execute("SELECT * FROM wo_audit_source_revision")], sources)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM wo_audit_row").fetchone()[0], 2)

    def test_school_statistics_and_admin_only_workbook_details(self):
        phone="00123456789"
        address="幸福花园住宅小区1栋101室"
        school="启明职业技术学院南校区1栋101室"
        second_school="启明职业技术学院北校区2栋202室"
        rows=[
            order("JX-1", number=phone, account="装维1", address=address, standard=address,
                  lat="28.1010000000000", lon="115.1000000000000", ended=""),
            order("HIDDEN-2", number="00123456782", account="装维1", county="西湖区"),
            order("HIDDEN-3", number="00123456783", account="装维1", county="西湖区"),
            order("HIDDEN-4", city="九江市", county="浔阳区", clock="2026-11-20 05:00:00"),
            order("HIDDEN-5", archived="2026-12-01 12:00:00", clock="2026-12-01 05:00:00", lat="", lon=""),
            order("SCHOOL-1",address=address,standard=school,lat="28.102"),
            order("SCHOOL-2",address=second_school,standard=second_school,county="西湖区",lat="28.103"),
            order("SCHOOL-3",address=school,standard=school,city="九江市",county="浔阳区",lat="29.12"),
            order("SCHOOL-FAILED",address=school,standard=school,result="安装失败"),
            order("SCHOOL-REPLACED",address=school,standard=school,order_type="光猫换机"),
        ]
        self.upload("导出验收.xlsx",upload_file([("明细",FIELDS,rows)]))
        department=self.client.get("/api/admin/departments",headers=self.admin).json()[-1]["id"]
        response=self.client.post("/api/admin/users",headers=self.admin,json={
            "username":"audit-export","display_name":"区县导出验收","password":self.secret,
            "department_id":department,"role":"viewer"})
        self.assertEqual(response.status_code,200,response.text)
        url="/api/work-order-audit/export"
        scoped=self.auth("audit-export")
        self.assertEqual(self.client.get(url,headers=scoped,params={"month":MONTH}).status_code,403)
        datasets=self.client.get("/api/datasets",headers=self.admin).json()
        table=next(t for t in datasets if t["name"]=="工单异常稽核数据")
        granted=self.client.put("/api/admin/permissions/table",headers=self.admin,json={
            "department_id":department,"table_id":table["id"],"enabled":True,"city_field":"地市",
            "cities":["南昌市"],"county_field":"区县","counties":["东湖区"]})
        self.assertEqual(granted.status_code,200,granted.text)

        def export(headers, month=MONTH):
            response=self.client.get(url,headers=headers,params={"month":month})
            self.assertEqual(response.status_code,200,response.text if not response.is_success else "")
            self.assertIn(f"_{month}.xlsx",response.headers["Content-Disposition"])
            book=load_workbook(BytesIO(response.content),read_only=True)
            self.addCleanup(book.close)
            details=["命中工单明细"] if headers==self.admin else []
            staff_details=["装维个人稽核情况"] if headers==self.admin else []
            self.assertEqual(book.sheetnames,["地市汇总","区县汇总",*details,"学校地址豁免","人员汇总",*staff_details])
            return book

        def entries(book,sheet):
            values=book[sheet].values
            columns=next(values)
            return [dict(zip(columns,row,strict=True)) for row in values]

        limited=export(scoped)
        cities=entries(limited,"地市汇总")
        self.assertEqual([(r["地市"],r["归档工单"]) for r in cities],[("南昌市",3),("可见范围合计",3)])
        counties=entries(limited,"区县汇总")
        self.assertEqual([r["区县"] for r in counties],["东湖区","区县合计"])
        self.assertEqual(list(limited["人员汇总"].values),[
            ("归档月份","汇总层级","地市","区县","涉及装维人数"),
            (MONTH,"地市","南昌市",None,1),
            (MONTH,"区县","南昌市","东湖区",1),
            (MONTH,"范围合计",None,None,1),
        ])
        limited_schools=list(limited["学校地址豁免"].values)
        self.assertEqual([row[:4] for row in limited_schools],[
            ("归档月份","地市","区县","豁免工单数"),
            (MONTH,"南昌市","地市小计",2),(MONTH,"南昌市","东湖区",2),
            (MONTH,"南昌市","东湖区",2),(MONTH,"范围合计",None,2)])
        self.assertEqual(limited_schools[0][4],"学校名称")
        self.assertEqual(limited_schools[3][4],"启明职业技术学院")
        self.assertFalse(self.client.get("/api/work-order-audit/context",headers=scoped).json()["can_export_details"])
        scoped_summary=self.client.get("/api/work-order-audit/school/summary",headers=scoped,params={"month":MONTH,"city":"南昌市"}).json()
        self.assertEqual(scoped_summary,{"rows":[{"city":"南昌市","name":"东湖区","count":2}],"total":2})
        scoped_params={"month":MONTH,"city":"南昌市","county":"东湖区"}
        scoped_details=self.client.get("/api/work-order-audit/school/details",headers=scoped,params=scoped_params).json()
        self.assertEqual(scoped_details["total"],2)
        self.assertEqual(scoped_details["rows"][0]["serial"],"SCHOOL-1")
        self.assertEqual(scoped_details["rows"][0]["addresses"],{"人工干预标准地址":school[:7]+"****"})
        self.assertEqual(scoped_details["rows"][0]["rules"],list(work_order_audit.RULES))
        self.assertEqual(scoped_details["rows"][0]["school"],"启明职业技术学院")
        schools=self.get("school/summary",**scoped_params)
        self.assertEqual(schools,{"rows":[{"city":"南昌市","county":"东湖区","name":"启明职业技术学院","count":2}],"total":2})
        self.assertEqual(self.get("school/details",**scoped_params,school="启明职业技术学院")["total"],2)
        self.assertEqual(self.get("school/details",**scoped_params,school="其他学院")["total"],0)
        staff=self.client.get("/api/work-order-audit/staff/rank",headers=scoped,params={"month":MONTH}).json()
        self.assertEqual([(r["account"],r["counties"],r["order_count"]) for r in staff["rows"]],[("装维1",["东湖区"],1)])
        self.assertEqual(self.get("school/summary",month=MONTH)["total"],4)
        self.assertEqual(self.get("school/summary",month=MONTH,city="南昌市")["total"],3)
        self.assertEqual(self.get("school/details",**scoped_params)["rows"][0]["addresses"],{"人工干预标准地址":school})

        full=export(self.admin)
        full_hits=entries(full,"命中工单明细")
        first=next(r for r in full_hits if r["工单流水号"]=="JX-1")
        self.assertEqual(first["接入号码"],phone)
        self.assertEqual(first["安装地址"],address)
        self.assertEqual(
            [first[key] for key in ("经度", "纬度", "报钟时间", "归档时间")],
            ["115.1000000000000", "28.1010000000000", "2026-11-20 09:00:00", "2026-11-20 12:00:00"],
        )
        self.assertIn("HIDDEN-2",first["关联工单号"])
        self.assertEqual({r["工单流水号"] for r in full_hits},{"JX-1","HIDDEN-2","HIDDEN-3","HIDDEN-4"})
        school_sheet=list(full["学校地址豁免"].values)
        detail_index=next(i for i,r in enumerate(school_sheet) if len(r)>3 and r[3]=="工单流水号")
        school_rows={r[3]:r for r in school_sheet[detail_index+1:]}
        self.assertEqual(set(school_rows),{"SCHOOL-1","SCHOOL-2","SCHOOL-3","SCHOOL-FAILED"})
        self.assertIsNone(school_rows["SCHOOL-1"][5])
        self.assertEqual(school_rows["SCHOOL-1"][6:],(school,"、".join(work_order_audit.RULES),"启明职业技术学院"))
        self.assertEqual(school_rows["SCHOOL-2"][5:7],(second_school,second_school))
        december = entries(export(self.admin,"2026-12"), "命中工单明细")
        self.assertEqual({r["工单流水号"] for r in december}, {"HIDDEN-5"})
        self.assertTrue(all(r[key] is None for r in december for key in ("经度", "纬度")))
        rank=self.get("staff/rank",month=MONTH)["rows"]
        staff_details=entries(full,"装维个人稽核情况")
        self.assertEqual([(r["装维工号"],r["命中工单总数"]) for r in staff_details],
                         [(r["account"],r["order_count"]) for r in rank])
        self.assertTrue(all(r["归档月份"]==MONTH and "R03 凌晨报钟" in r for r in staff_details))

    def test_staff_rollups_count_people_and_rank_unique_orders(self):
        orders=[
            order("JX-1",account="001",created="2026-11-13 12:00:00",dispatch=5,
                  clock="2026-11-20 00:00:00",ended="2026-11-20 00:08:00"),
            order("JX-2",account="001",county="西湖区",clock="2026-11-20 05:00:00"),
            order("JX-3",account="002",clock="2026-11-20 05:00:00"),
            order("JX-4",account="",clock="2026-11-20 05:00:00"),
            order("JX-5",account="003",clock="2026-11-20 05:00:00",archived="2026-12-01 00:00:00"),
        ]
        self.upload("人员稽核.xlsx",upload_file([("明细",FIELDS,orders)]))
        cities=self.get("staff/summary",month=MONTH)
        self.assertEqual(cities["total"],2)
        self.assertEqual(next(r["count"] for r in cities["rows"] if r["name"]=="南昌市"),2)
        districts=self.get("staff/summary",month=MONTH,city="南昌市")
        self.assertEqual({r["name"]:r["count"] for r in districts["rows"]},{"东湖区":2,"西湖区":1})
        self.assertEqual(districts["total"],2)
        rank=self.get("staff/rank",month=MONTH,city="南昌市",size=1)
        self.assertEqual(rank["total"],2)
        first=rank["rows"][0]
        self.assertEqual((first["account"],first["order_count"]),("001",2))
        self.assertEqual(first["counties"],["东湖区","西湖区"])
        self.assertEqual(first["hits"]["R03"],2)
        self.assertEqual(first["hits"]["R06"],1)
        self.assertEqual(sum(first["hits"].values()),3)
        self.assertEqual(self.get("staff/rank",month=MONTH,city="南昌市",page=2,size=1)["rows"][0]["account"],"002")
        west=self.get("staff/rank",month=MONTH,city="南昌市",county="西湖区")["rows"]
        self.assertEqual([(r["account"],r["order_count"],r["hits"]["R06"]) for r in west],[("001",1,0)])
        response=self.client.get("/api/work-order-audit/export",headers=self.admin,params={"month":MONTH})
        self.assertEqual(response.status_code,200)
        book=load_workbook(BytesIO(response.content),read_only=True)
        self.addCleanup(book.close)
        records=book["装维个人稽核情况"].values
        headers=next(records)
        first_export=dict(zip(headers,next(records),strict=True))
        self.assertEqual(first_export["装维工号"],"001")
        self.assertEqual(first_export["命中工单总数"],2)
        self.assertEqual(first_export["R03 凌晨报钟"],2)
        district_counts=[r[-1] for r in book["人员汇总"].values if r[1]=="区县"]
        self.assertEqual(sum(district_counts),3)
        self.assertEqual(list(book["人员汇总"].values)[-1][-1],2)

    def test_quality_is_admin_only_and_sensitive_fields_are_masked_at_source(self):
        number = "13812345678"
        other_number = "13943218765"
        first_address = "幸福花园住宅小区1栋101室"
        second_address = "幸福花园住宅小区2栋201室"
        rows = [
            order(f"JX-{i}",number=number,modem=f"MODEM{i:03}",account="装维甲",
                  address=first_address,standard=first_address,community="幸福花园住宅小区")
            for i in range(1,6)
        ]
        rows.extend([
            order("JX-6",number=other_number,address=first_address,standard=first_address),
            order("JX-7",number=other_number,account="装维甲",address=second_address,standard=second_address),
            order("JX-8",lat=""),
        ])
        self.upload("隐私验收.xlsx",upload_file([("明细",FIELDS,rows)]))
        dept = self.client.get("/api/admin/departments",headers=self.admin).json()[0]["id"]
        response = self.client.post("/api/admin/users",headers=self.admin,json={
            "username":"audit-city-mask","display_name":"地市脱敏验收","password":self.secret,
            "department_id":dept,"role":"city_uploader","city":"南昌市"})
        self.assertEqual(response.status_code,200,response.text)
        scoped = self.auth("audit-city-mask")
        url = "/api/work-order-audit/"
        self.assertTrue(self.get("context")["can_view_quality"])
        self.assertFalse(self.client.get(url+"context",headers=scoped).json()["can_view_quality"])
        self.assertGreater(self.get("quality",month=MONTH)["total"],0)
        self.assertEqual(self.client.get(url+"quality",headers=scoped,params={"month":MONTH}).status_code,403)

        def detail_pair(rule):
            items = self.get("hits",month=MONTH,city="南昌市",rule=rule)["rows"]
            path = "hits/"+str(next(row["id"] for row in items if row["serial"]=="JX-1"))
            result = self.client.get(url+path,headers=scoped)
            self.assertEqual(result.status_code,200,result.text)
            for sensitive in (number,other_number,first_address,second_address):
                self.assertNotIn(sensitive,result.text)
            return self.get(path),result.json()

        full, masked = detail_pair("R04")
        self.assertEqual(full["values"]["接入号码"],number)
        self.assertEqual(masked["values"]["接入号码"],"138****5678")
        self.assertEqual(masked["raw"]["接入号码"],"138****5678")
        self.assertEqual(masked["related"][0]["values"]["接入号码"],"138****5678")
        related_serial = full["related"][0]["serial"]
        related_raw = next(item["raw"] for item in masked["related"] if item["serial"]==related_serial)
        self.assertEqual(full["related"][0]["raw"]["接入号码"],number)
        self.assertEqual(full["related"][0]["raw"]["安装地址"],first_address)
        self.assertEqual(related_raw["接入号码"],"138****5678")
        self.assertEqual(related_raw["安装地址"],first_address[:7]+"****")
        self.assertEqual(related_raw["人工干预标准地址"],first_address[:7]+"****")
        self.assertEqual(related_raw["纬度"],"****")
        self.assertEqual(related_raw["产品类型"],"有线宽带")
        self.assertEqual(masked["raw"]["安装地址"],first_address[:7]+"****")
        self.assertEqual(masked["raw"]["人工干预标准地址"],first_address[:7]+"****")
        self.assertEqual(masked["raw"]["纬度"],"****")
        full, masked = detail_pair("R05")
        self.assertEqual(full["values"]["具体地址"],first_address)
        self.assertEqual(masked["values"]["具体地址"],first_address[:7]+"****")
        full, masked = detail_pair("R07")
        for clear, hidden in zip(full["values"]["双方工单"],masked["values"]["双方工单"],strict=True):
            self.assertEqual(hidden["地址"],clear["地址"][:7]+"****")
            self.assertEqual(hidden["地址来源"],clear["地址来源"])

    def test_province_total_deduplicates_rules_and_weights_rate_by_archived_orders(self):
        rows=[
            order("JX-1",created="2026-11-13 12:00:00",clock="2026-11-20 01:00:00",
                  ended="2026-11-20 01:10:00",dispatch=5),
            order("JX-2",result="安装失败"),
            order("JX-3",city="九江市",county="浔阳区",result="安装失败"),
        ]
        self.upload("异常合计.xlsx",upload_file([("明细",FIELDS,rows)]))
        report=self.get("summary",month=MONTH)
        total=report["total"]
        self.assertEqual(total["name"],"全省总计")
        self.assertEqual(total["coverage"]["工单"],3)
        self.assertEqual(sum(total["hits"].values()),2)
        self.assertEqual(total["abnormal_count"],1)
        self.assertAlmostEqual(total["abnormal_rate"],1/3)
        by_city={r["name"]:r for r in report["rows"]}
        self.assertEqual(by_city["南昌市"]["abnormal_rate"],0.5)
        self.assertEqual(by_city["九江市"]["abnormal_rate"],0)
        self.assertIsNone(by_city["宜春市"]["abnormal_rate"])

    def test_denominator_excludes_records_without_a_reliable_archive_assignment(self):
        rows=[
            order("JX-1",clock="2026-11-20 05:00:00"),
            order("JX-2",lat="",clock="2026-11-20 05:00:00"),
            order("JX-3",dispatch=5),
            order("JX-3",dispatch=6),
            order("",dispatch=5),
            order("JX-4",city="",dispatch=5),
            order("JX-5",archived="",dispatch=5),
        ]
        self.upload("数据质量.xlsx",upload_file([("明细",FIELDS,rows)]))
        report=self.get("summary",month=MONTH)
        self.assertEqual(report["total"]["coverage"]["工单"],2)
        self.assertEqual(report["total"]["abnormal_count"],2)
        self.assertEqual(report["total"]["abnormal_rate"],1)
        city=self.get("summary",month=MONTH,city="南昌市")
        self.assertEqual(city["total"]["coverage"]["工单"],2)
        self.assertEqual([hit["serial"] for hit in self.get("hits",month=MONTH,city="南昌市",rule="R03")["rows"]],["JX-1","JX-2"])

    def test_three_sheet_layouts_in_independent_databases(self):
        rows=[order(f"JX-{i}",account="测试装维",number=f"0{i}",county="西湖区" if i==2 else "东湖区")
              for i in range(1,4)]
        formats=[
            [("一张",FIELDS,rows)],
            [("甲",FIELDS,rows[:1]),("乙",FIELDS[::-1],rows[1:])],
            [("首表",FIELDS,rows[:1]),("续表",None,rows[1:])],
        ]
        snapshots=[]
        for i,sheets in enumerate(formats):
            with tempfile.TemporaryDirectory(prefix="wo-audit-layout-") as temp, patch(
                "app.db.DB_PATH",Path(temp)/"audit.db"
            ), TestClient(app) as client:
                old_client,old_admin=self.client,self.admin
                self.client=client
                self.admin=self.auth("admin")
                try:
                    audit=self.upload(f"布局{i}.xlsx",upload_file(sheets))
                    self.assertEqual(audit["rows_read"],3)
                    self.assertEqual(audit["unique_total"],3)
                    snapshots.append(self.snapshot())
                finally:
                    self.client,self.admin=old_client,old_admin
        self.assertEqual(snapshots[0],snapshots[1])
        self.assertEqual(snapshots[1],snapshots[2])
        self.assertEqual(snapshots[0][2]["R02"],{"JX-1","JX-2","JX-3"})


if __name__=="__main__":
    unittest.main()
