import csv
import io
import os
import secrets
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from app import db
from app.account_change_audit import PHYSICAL, _order_kind, midnight
from app.main import app
from app.work_order_import import HEADERS

BASE = "/api/account-change-audit"
A = "13900000001"
B = "00100000002"
C = "ALPHA000003"
D = "13900000004"
START = "2026-10-25"
END = "2026-11-25"
ACCOUNT_HEADERS = ["账号","变更前地市","变更前区县","变更前OLTIP","变更前SN",
                   "变更后地市","变更后区县","变更后OLTIP","变更后SN"]
ROOM_HEADERS = ["网元IPV4地址","机房名称"]


def csv_bytes(rows):
    buf = io.StringIO()
    csv.writer(buf).writerows(rows)
    return buf.getvalue().encode("utf-8-sig")


def workbook(sheets):
    wb = Workbook()
    wb.remove(wb.active)
    for title, rows in sheets:
        sheet = wb.create_sheet(title)
        for row in rows:
            sheet.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def order(serial, account, city="南昌市", county="东湖区", ended="2026-11-25 00:00:00", **changes):
    row = {"serial":serial,"number":"18611111111","access_account":account,"city":city,"county":county,
           "created":"2026-10-23 00:00:00","archived":"2026-11-27 12:00:00","ended":ended,
           "result":"安装成功","product":"有线宽带","order_type":"移机","business_type":"宽带移机"}
    row.update(changes)
    return row


class AccountChangeAuditTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="account-change-test-")))
        self.enterContext(patch("app.db.DB_PATH",root/"platform.db"))
        self.enterContext(patch("app.work_order_audit.UPLOAD_DIR",root/"uploads"))
        self.secret = secrets.token_urlsafe(24)
        self.enterContext(patch.dict(os.environ,{"SEED_INITIAL_PASSWORD":self.secret}))
        self.client = self.enterContext(TestClient(app))
        self.admin = self.login("admin")

    def login(self, user):
        response = self.client.post("/api/auth/login",json={"username":user,"password":self.secret})
        self.assertEqual(response.status_code,200,response.text)
        return {"Authorization":"Bearer "+response.json()["access_token"]}

    def get(self, path, headers=None, **params):
        r = self.client.get(BASE+path,headers=headers or self.admin,params=params)
        self.assertEqual(r.status_code,200,r.text)
        return r.json()

    def wait_for(self, job_id, status="succeeded", headers=None):
        stop = time.monotonic()+12
        while time.monotonic()<stop:
            row = next((j for j in self.get("/jobs",headers) if j["id"]==job_id),None)
            if row and row["status"] in {"succeeded","failed"}:
                self.assertEqual(row["status"],status,row)
                return row
            time.sleep(.1)
        self.fail(f"任务 {job_id} 未完成")

    def source(self, kind, name, content, fail=False):
        meta = {"kind":kind}
        if kind == "changes":
            meta.update(month="2026-11",before_date=START,after_date=END)
        else:
            meta["snapshot"] = START if kind=="before" else END
        result = self.client.post(BASE+"/imports",headers=self.admin,data=meta,files={"file":(name,content)})
        self.assertEqual(result.status_code,202,result.text)
        return self.wait_for(result.json()["id"],"failed" if fail else "succeeded")

    def wo(self, rows, filename="原始工单.xlsx"):
        columns = list(dict.fromkeys(k for row in rows for k in row))
        payload = workbook([("工单",[[HEADERS[k][0] for k in columns],*
                                    ([row.get(k,"") for k in columns] for row in rows)])])
        result=self.client.post("/api/work-order-audit/imports",headers=self.admin,files={"file":(filename,payload)})
        self.assertEqual(result.status_code,200,result.text)
        return result.json()

    def fixture(self):
        before = self.source("before","前机房.xlsx",workbook([
            ("独立表头",[ROOM_HEADERS,["192.0.2.1","南昌甲"]]),
            ("续表",[["192.0.2.9","原机房名"]]),
            ("换列",[["机房名称","网元IPV4地址"],["跨市前","192.0.2.8"]]),
            ("说明",[["模拟说明"]]),
        ]))["result"]
        self.assertEqual(before["valid"],3)
        self.assertEqual(before["sheets"][1]["status"],"imported")
        after = self.source("after","后机房.csv",csv_bytes([ROOM_HEADERS,["192.0.2.2","南昌乙"],
                    ["192.0.2.3","南昌甲"],["192.0.2.4","九江甲"],["192.0.2.9","新机房名"]]))["result"]
        changes_rows = [ACCOUNT_HEADERS,
            [A,"南昌市","西湖区","192.0.2.1","A0","南昌市","东湖区","192.0.2.2","A1"],
            [B,"南昌市","西湖区","192.0.2.1","SHARED","南昌市","西湖区","192.0.2.3","SHARED"],
            [C,"南昌市","东湖区","192.0.2.8","C0","九江市","浔阳区","192.0.2.4","SHARED"],
            [D,"南昌市","东湖区","192.0.2.9","D0","南昌市","东湖区","192.0.2.9","D0"],
        ]
        contents = csv_bytes([*changes_rows,changes_rows[1]])
        change = self.source("changes","账号变化.csv",contents)["result"]
        self.assertEqual((change["valid"],change["duplicates"]),(4,1))
        self.assertTrue(self.source("changes","账号重复.csv",contents)["result"]["duplicate"])
        self.assertIn("已有正式",self.source("changes","不同内容.csv",csv_bytes(changes_rows),fail=True)["error"])
        self.wo([
            order("A-START",A,ended=START+" 00:00:00"),
            order("A-AFTER",A,ended=END+" 00:00:01"),
            order("A-FAIL",A,ended=END+" 00:00:00",result="安装失败"),
            order("A-PREV",A,city="上饶市",county="信州区"),
            order("C-MOVE",C,city="九江市",county="浔阳区",ended=END+" 00:00:00"),
            order("C-SWAP",C,city="九江市",county="浔阳区",order_type="光猫活动换机",business_type="换机",modem="OTHER"),
            order("C-FAILED-SWAP",C,city="九江市",county="浔阳区",order_type="光猫活动换机",modem="SHARED",result="安装失败"),
        ])
        return {"change_id":change["source_id"],"before_id":before["source_id"],"after_id":after["source_id"],
                "start":"2026-11","end":"2026-11"}

    def run_job(self, params):
        response = self.client.post(BASE+"/runs",headers=self.admin,json=params)
        self.assertEqual(response.status_code,202,response.text)
        result = response.json()
        return result["result"]["id"] if result["result"] else self.wait_for(result["job"]["id"])["result"]["result_id"]

    def test_dates_rules_history_and_review(self):
        self.assertEqual(midnight(END).isoformat(),"2026-11-25T00:00:00")
        rejected = self.client.post(BASE+"/imports",headers=self.admin,files={"file":("bad.csv",b"a")},
                                    data={"kind":"before","snapshot":END+"T09:00"})
        self.assertEqual(rejected.status_code,422)
        params = self.fixture()
        result = self.run_job(params)
        self.assertEqual(self.run_job(params),result)
        prefix = f"/results/{result}"
        total = self.get(prefix+"/summary")["total"]
        self.assertEqual({k:total[k] for k in ("accounts","offline","drift","crosssn","lost","abnormal")},
                         {"accounts":4,"offline":1,"drift":2,"crosssn":2,"lost":1,"abnormal":3})
        hit = self.get(prefix+"/hits",metric="offline",city="南昌市")["rows"][0]
        self.assertEqual(hit["account"],A)
        evidence = self.get(prefix+f"/hits/{hit['row_id']}",city="南昌市")
        by_serial = {o["serial"]:o for o in evidence["orders"]}
        self.assertFalse(by_serial["A-START"]["within"])
        self.assertFalse(by_serial["A-AFTER"]["within"])
        self.assertTrue(by_serial["A-FAIL"]["within"])
        self.assertEqual(evidence["records"][0]["room_sources"]["before"][0]["filename"],"前机房.xlsx")
        pending = self.get(prefix+"/quality",kind="room")["rows"][0]
        self.assertEqual(pending["account"],D)
        saved = self.client.post(BASE+prefix+f"/review/{pending['row_id']}",headers=self.admin,
                                 json={"decision":"changed","reason":"人工确认发生机房变化"})
        self.assertEqual(saved.status_code,200,saved.text)
        stale = self.client.post(BASE+"/find",headers=self.admin,json=params).json()
        self.assertTrue(stale["stale"])
        refreshed = self.run_job(params)
        self.assertNotEqual(refreshed,result)
        self.assertEqual(self.get(f"/results/{refreshed}/summary")["total"]["offline"],2)
        self.assertEqual(self.get(prefix+"/summary")["total"]["offline"],1)

    def test_move_order_product_types(self):
        for product, business, expected in (
            ("有线宽带", "宽带移机", "move"),
            ("有线宽带", "宽带新装", ""),
            ("移机", "", "move"),
            ("IPTV业务", "新装", "move"),
            ("iptv 业务", "", "move"),
            ("IPTV", "移机", ""),
        ):
            with self.subTest(product=product, business=business):
                self.assertEqual(_order_kind({"product": product, "business_type": business}), expected)

        params = self.fixture()
        original = self.run_job(params)
        self.assertEqual(self.get(f"/results/{original}/summary")["total"]["offline"], 1)
        self.wo([order("A-IPTV", A, product="IPTV业务", order_type="新装", business_type="新装")],
                filename="IPTV原始工单.xlsx")
        refreshed = self.run_job(params)
        self.assertNotEqual(refreshed, original)
        summary = self.get(f"/results/{refreshed}/summary")
        self.assertEqual(summary["result"]["rule"], "1.1")
        self.assertEqual(summary["total"]["offline"], 0)
        self.assertEqual(self.get(f"/results/{refreshed}/hits", metric="offline")["total"], 0)

    def test_explicit_scope_masking_and_export(self):
        result = self.run_job(self.fixture())
        prefix = f"/results/{result}"
        viewer = self.login("viewer")
        self.assertEqual(self.client.get(BASE+prefix+"/summary",headers=viewer).status_code,403)
        with db.connection() as conn:
            dept = conn.execute("SELECT department_id FROM users WHERE username='viewer'").fetchone()[0]
            table = conn.execute("SELECT id FROM data_tables WHERE physical_table=?",(PHYSICAL,)).fetchone()[0]
        grant={"department_id":dept,"table_id":table,"enabled":True,"city_field":"地市","cities":["南昌"]}
        applied = self.client.put("/api/admin/permissions/table",headers=self.admin,json=grant)
        self.assertEqual(applied.status_code,200,applied.text)
        viewer = self.login("viewer")
        self.assertEqual(self.get(prefix+"/summary",viewer)["total"]["accounts"],3)
        self.assertEqual(self.get(prefix+"/summary",viewer,city="九江市")["rows"],[])
        hit = self.get(prefix+"/hits",viewer,metric="offline")["rows"][0]
        self.assertEqual(hit["account"],"139****0001")
        self.assertEqual(hit["room_after"],"****")
        details = self.get(prefix+f"/hits/{hit['row_id']}",viewer)
        content = str(details)
        for value in (A,"192.0.2.1","192.0.2.2","南昌甲","南昌乙","A0","A1","A-PREV"):
            self.assertNotIn(value,content)
        record = details["records"][0]
        self.assertEqual((record["room_before"], record["room_after"]), ("****", "****"))
        self.assertEqual((record["raw"]["before_ip"], record["raw"]["after_ip"]), ("****", "****"))
        self.assertEqual(self.get(prefix+"/hits",viewer,metric="all",keyword=A)["total"],0)
        self.assertEqual(self.get(prefix+"/hits",viewer,metric="all",keyword="南昌乙")["total"],0)
        self.assertGreater(self.get(prefix+"/hits",metric="all",keyword="南昌乙")["total"],0)
        admin_details = self.get(prefix+f"/hits/{hit['row_id']}")["records"][0]
        self.assertEqual((admin_details["room_before"], admin_details["room_after"]), ("南昌甲", "南昌乙"))
        self.assertEqual(admin_details["raw"]["after_ip"], "192.0.2.2")
        self.assertEqual(self.client.post(BASE+"/exports",headers=viewer,json={"result_id":result,"kind":"hits"}).status_code,403)
        task = self.client.post(BASE+"/exports",headers=viewer,json={"result_id":result,"kind":"summary"})
        self.assertEqual(task.status_code,202,task.text)
        delivered=self.wait_for(task.json()["id"],headers=viewer)
        file=self.client.get(BASE+f"/exports/{delivered['id']}/download",headers=viewer)
        self.assertEqual(file.status_code,200,file.text[:200] if file.status_code!=200 else "")
        wb=load_workbook(io.BytesIO(file.content),read_only=True)
        self.assertEqual(wb.sheetnames,["导出说明","地市汇总","区县汇总"])
        self.assertNotIn("九江市",[c for r in wb["地市汇总"].values for c in r])
        wb.close()
        self.assertEqual(self.client.get(BASE+f"/exports/{delivered['id']}/download",headers=self.admin).status_code,404)
        # Admin exports read the published summary snapshots even for a county selection.
        with patch("app.account_change_audit._statistics", side_effect=AssertionError("unexpected recompute")):
            task = self.client.post(BASE+"/exports",headers=self.admin,json={
                "result_id":result,"kind":"summary","city":"南昌市","county":"东湖区",
            })
            self.assertEqual(task.status_code,202,task.text)
            job = self.wait_for(task.json()["id"])
            file = self.client.get(BASE+f"/exports/{job['id']}/download",headers=self.admin)
            self.assertEqual(file.status_code,200)
        with io.BytesIO(file.content) as content:
            wb = load_workbook(content, read_only=True)
            self.assertEqual(wb.sheetnames, ["导出说明","地市汇总","区县汇总","异常账号明细"])
            city_rows = list(wb["地市汇总"].values)
            county_rows = list(wb["区县汇总"].values)
            detail_rows = list(wb["异常账号明细"].values)
            self.assertEqual([row[:2] for row in city_rows[1:]], [("南昌市",None),("范围合计","东湖区")])
            self.assertEqual([row[:2] for row in county_rows[1:]], [("南昌市","东湖区"),("范围合计","东湖区")])
            self.assertEqual(city_rows[1][2:], county_rows[1][2:])
            self.assertEqual(len({row[1] for row in detail_rows[1:]}), city_rows[1][13])
            self.assertIn(A, {row[1] for row in detail_rows[1:]})
            wb.close()
        nonstandard = next(row for row in self.get(prefix+"/hits",metric="lost")["rows"] if row["account"]==C)
        self.assertEqual(self.client.get(BASE+prefix+f"/hits/{nonstandard['row_id']}",headers=viewer).status_code,404)
        admin_job = job["id"]
        viewer_job = delivered["id"]
        self.assertEqual(self.client.delete(BASE+f"/jobs/{admin_job}",headers=viewer).status_code,404)
        self.assertEqual(self.client.delete(BASE+f"/jobs/{viewer_job}",headers=self.admin).status_code,404)
        cleared = self.client.delete(BASE+f"/jobs/{viewer_job}",headers=viewer)
        self.assertEqual(cleared.json(), {"removed": 1})
        self.assertEqual(self.client.get(BASE+f"/exports/{viewer_job}/download",headers=viewer).status_code,404)
        self.assertFalse((db.DB_PATH.parent/"account-change-jobs"/f"export-{viewer_job}.xlsx").exists())
        with sqlite3.connect(db.DB_PATH.with_name("work-order-worker-lock.db")) as lease:
            lease.execute("BEGIN IMMEDIATE")
            queued = self.client.post(BASE+"/exports",headers=viewer,json={"result_id":result}).json()
            self.assertEqual(self.client.delete(BASE+f'/jobs/{queued["id"]}',headers=viewer).status_code,409)
            self.assertEqual(self.client.delete(BASE+"/jobs",headers=viewer).json(), {"removed": 0})
        self.wait_for(queued["id"],headers=viewer)
        self.assertGreater(self.client.delete(BASE+"/jobs",headers=self.admin).json()["removed"],0)
        self.assertEqual(self.get("/jobs"), [])
        self.assertIn(queued["id"], {item["id"] for item in self.get("/jobs",viewer)})
        self.assertEqual(self.get(prefix+"/summary")["total"]["accounts"],4)
