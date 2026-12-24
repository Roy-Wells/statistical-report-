"""All fixtures are synthetic; no production/customer workbook is used."""
from __future__ import annotations

import tempfile
import unittest
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from app import cancellation_audit as audit, cancellation_import as parser, cancellation_jobs, data_access, db
from app.data_scope import RowScope

MONTH = "2026-11"
ADMIN = {"id": 1, "role": "admin", "department_id": 1}
CITY = {"id": 2, "role": "city_uploader", "city": "南昌市", "department_id": 2}


def order(serial, **changes):
    record = dict(serial=serial, city="南昌", county="东湖区", number="TEST-"+serial,
                  product="有线宽带", order_type="新装", result="失败", archived="2026-11-05 12:00:00",
                  created="2026-11-03 12:00:00", ended="2026-11-05 11:00:00", deadline="2026-11-05 13:00:00",
                  reason="用户原因", address="合成实验地址"+serial, access="FTTH接入", hall="测试营业厅",
                  staff="测试装维甲", account="TEST-A")
    record.update(changes)
    return record


def workbook(path, rows, conflicting_column=False, include_summary=True):
    wb = Workbook()
    ws = wb.active
    ws.title = "合成工单明细"
    fields = [k for k in parser.HEADERS if k != "business_type"]
    header = [parser.HEADERS[k][0] for k in fields]+["pboss订单类型"]
    ws.append(header)
    for i, raw in enumerate(rows):
        if i == 2:
            ws.append(header)  # the real template also contains repeated header rows
        ws.append([raw.get(k) for k in fields]+["不一致" if conflicting_column else raw["order_type"]])
    if include_summary:
        wb.create_sheet("统计辅助表").append(["地市", "合计"])
    wb.save(path)


class CancellationAudit(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.platform = self.root/"platform.db"
        self.addCleanup(patch.stopall)
        patch.object(db,"DB_PATH",self.platform).start()
        patch.object(db,"ensure_directories",lambda: None).start()
        with db.connection() as conn:
            conn.execute("CREATE TABLE users(id INTEGER PRIMARY KEY,role TEXT,status TEXT)")
            conn.execute("INSERT INTO users VALUES(1,'admin','active')")
        audit.initialize()
        data_access.initialize()

    def upload(self, rows, *, conflict=False):
        path = self.root/"synthetic.xlsx"
        workbook(path, rows, conflict)
        with path.open("rb") as src:
            job = cancellation_jobs.enqueue(src, path.name, ADMIN)
        if job["status"] == "succeeded":
            return job
        with db.connection(path=audit.db_path()) as conn:
            pending = conn.execute("SELECT * FROM cancellation_runs WHERE id=?",(job["id"],)).fetchone()
        cancellation_jobs.process(self.platform,pending)
        return next(j for j in cancellation_jobs.jobs(ADMIN) if j["id"]==job["id"])

    def fixture(self):
        return [
            order("F1",number="TEST-N1",order_type="新装+HITV",archived="2026-11-05 12:00:00",ended="2026-11-05 11:00:00",deadline="2026-11-05 12:00:00"),
            order("F2",number="TEST-N1",order_type="新装+HITV",archived="2026-11-06 12:00:00",ended="2026-11-06 12:01:00",deadline="2026-11-06 12:00:00"),
            order("S1",number="TEST-N1",order_type="新装+HITV",result="成功",archived="2026-11-07 12:00:00",hall="测试营业厅乙",account="TEST-B",staff="测试装维乙"),
            order("F3",number="TEST-N2",product="FTTR光猫新装",order_type="FTTR主从光猫新装"),
            order("F4",number="TEST-N2",product="FTTR光猫新装",order_type="FTTR主从光猫新装"),
            order("F5",number="TEST-N2",product="FTTR光猫新装",order_type="FTTR主从光猫新装"),
            order("R1",reason="网络原因",address="合成地址 1栋102室",ended="2026-11-08 10:00:00",archived="2026-11-08 11:00:00"),
            order("S2",result="安装成功",address="合成地址1栋102室",ended="2026-11-04 10:00:00",archived="2026-11-04 11:00:00"),
            order("R2",reason="建设原因",address="合成地址 2栋102室",ended="2026-11-08 10:00:00",archived="2026-11-08 11:00:00"),
            order("S3",result="成功",address="合成地址2栋102室",ended="2026-11-08 11:00:00",archived="2026-11-08 12:00:00"),
            order("R3",reason="FTTB小区待改造"),
            order("X1",order_type="换机"),
            order("X2",product="光改业务"),
            order("OTHER",city="九江",county="浔阳区",number="TEST-N1",order_type="新装+HITV",result="成功",archived="2026-11-05 13:00:00",account="TEST-C"),
            order("LATE",number="TEST-TIME",archived="2026-11-30 23:59:59"),
            order("NEXT",number="TEST-TIME",archived="2026-12-03 00:00:00",result="成功",account="TEST-B"),
        ]

    def test_upload_reports_details_export_and_permissions(self):
        rows = self.fixture()
        job=self.upload(rows+[rows[0]])
        self.assertEqual(job["status"],"succeeded",job.get("error"))
        run=job["id"]
        counts=job["metadata"]["counts"]
        self.assertEqual(counts["valid"],14)
        self.assertEqual(counts["excluded"],2)
        self.assertEqual(counts["duplicates"],1)
        self.assertEqual(counts["repeated_headers"],1)
        report=audit.summary(ADMIN,run,MONTH)
        self.assertEqual(report["total"]["total"],13)
        self.assertEqual(report["total"]["failed"],9)
        self.assertEqual(report["total"]["anomalies"],dict(repeat2=1,repeat3=1,recovered=2,near_deadline=1,grab=2,transfer=2,resource=1))
        nc=next(r for r in report["rows"] if r["city"]=="南昌市")
        # Fusion orders contribute independently to both product totals.
        self.assertEqual(nc["products"][1]["total"],3)
        self.assertEqual(nc["products"][4]["total"],3)
        self.assertEqual(nc["reasons"][0]["failed"],2)  # includes FTTB in reason report only
        self.assertEqual(sum(r["failed"] for r in nc["reasons"]),nc["failed"])
        drill=audit.summary(CITY,run,MONTH,"南昌市")
        self.assertEqual(len(drill["rows"]),1)
        self.assertEqual(drill["total"]["total"],12)
        self.assertEqual(audit.hits(ADMIN,run,MONTH,"repeat2","南昌市")["total"],1)
        self.assertEqual(len(audit.hits(ADMIN,run,MONTH,"repeat2","南昌市")["items"][0]["related"]),1)
        self.assertEqual(audit.hits(ADMIN,run,MONTH,"grab","南昌市")["total"],2)
        resource=audit.hits(ADMIN,run,MONTH,"resource","南昌市")["items"]
        self.assertEqual(resource[0]["serial"],"R1")
        self.assertEqual(resource[0]["related"][0]["serial"],"S2")
        masked=audit.hits(CITY,run,MONTH,"resource","南昌市")["items"][0]
        self.assertIn("****",masked["number"])
        self.assertIn("****",masked["address"])
        self.assertIn("****",masked["related"][0]["address"])
        with self.assertRaises(HTTPException) as exc:
            audit.summary(CITY,run,MONTH,"九江市")
        self.assertEqual(exc.exception.status_code,403)
        with self.assertRaises(HTTPException):
            cancellation_jobs.jobs(CITY)
        ctx=audit.context(CITY)
        self.assertNotIn("synthetic.xlsx",str(ctx))
        path,filename,_=audit.export_workbook(ADMIN,run,MONTH)
        try:
            book=load_workbook(BytesIO(path.read_bytes()),read_only=True)
            self.assertEqual(len(book.sheetnames),9)
            self.assertEqual(book["整体撤单情况"].cell(4,2).value,13)
            anomalies = list(book["撤单异常情况"].values)
            self.assertEqual(anomalies[-1][anomalies[0].index("疑似抢单撤单")], 2)
            definitions = dict(book["稽核口径"].values)
            self.assertIn("受理营业厅名称均有值、名称不同", definitions["疑似抢单撤单"])
            book.close()
        finally:
            path.unlink(missing_ok=True)

    def test_staff_rankings_group_by_account_and_export_counts(self):
        rows = []
        for i in range(10):
            rows.extend([
                order(f"FIRST-{i}", account="00012",
                      staff="同名装维" if i < 3 else "曾用姓名" if i < 6 else "",
                      result="失败" if i < 4 else "成功", reason="网络原因" if i < 2 else "用户原因"),
                order(f"SECOND-{i}", account="00013", staff="同名装维",
                      result="失败" if i < 3 else "成功", reason="网络原因"),
                order(f"EMPTY-{i}", account="", staff="同名装维", reason="网络原因"),
            ])
        job = self.upload(rows)
        self.assertEqual(job["status"], "succeeded", job.get("error"))
        report = audit.summary(ADMIN, job["id"], MONTH)
        self.assertEqual(report["total"]["total"], 30)
        rankings = report["rankings"]
        self.assertEqual([(r["name"], r["total"], r["failed"]) for r in rankings["staff"]],
                         [("00012", 10, 4), ("00013", 10, 3)])
        self.assertEqual([(r["name"], r["total"], r["failed"], r["rate"])
                          for r in rankings["staff_causes"]["网络原因"]],
                         [("00013", 10, 3, .3), ("00012", 10, 2, .2)])

        path, _, _ = audit.export_workbook(ADMIN, job["id"], MONTH)
        try:
            with path.open("rb") as stream:
                book = load_workbook(stream, read_only=True)
                try:
                    high = list(book["冒高装维TOP20"].values)
                    self.assertEqual(high[0][3:6], ("装维账号", "工单总量", "撤单量"))
                    self.assertEqual(high[1][3:6], ("00012", 10, 4))
                    causes = list(book["各类撤单原因装维TOP10"].values)
                    account = causes[0].index("网络原因·装维账号")
                    self.assertEqual(causes[0][account:account+4],
                                     ("网络原因·装维账号", "网络原因·工单总量", "网络原因·撤单量", "网络原因·撤单率"))
                    self.assertEqual(causes[2][account:account+4], ("00012", 10, 2, .2))
                finally:
                    book.close()
        finally:
            path.unlink(missing_ok=True)

    def test_conflicting_duplicate_columns_and_records(self):
        result=self.upload([order("A")],conflict=True)
        self.assertEqual(result["status"],"failed")
        self.assertIn("同名字段",result["error"])
        result=self.upload([order("B"),order("B",reason="网络原因")])
        self.assertEqual(result["status"],"failed")
        self.assertIn("重复流水号",result["error"])
        self.assertEqual(audit.context(ADMIN)["runs"],[])

    def test_county_scope_blocks_cross_county_evidence(self):
        job=self.upload([order("A",number="TEST-1"),order("B",number="TEST-1",county="西湖区",result="成功",archived="2026-11-06 12:00:00",hall="测试营业厅乙",account="TEST-B")])
        self.assertEqual(job["status"],"succeeded")
        drill = audit.hits(CITY, job["id"], MONTH, "grab", "南昌市", "东湖区")
        self.assertEqual(drill["total"], 1)
        self.assertEqual(drill["items"][0]["related"][0]["county"], "西湖区")
        with patch.object(audit,"scope_for",return_value=RowScope("restricted","地市",("南昌市",),"区县",("东湖区",))):
            report=audit.summary({"role":"viewer"},job["id"],MONTH)
            self.assertEqual(report["total"]["anomalies"]["grab"],0)
            self.assertEqual(audit.hits({"role":"viewer"},job["id"],MONTH,"grab")["total"],0)

    def test_published_reports_read_only_saved_data_with_current_county_scope(self):
        rows = [
            order("EAST", number="SAME", reason="网络原因", address="合成共享地址"),
            order("WEST", number="SAME", county="西湖区"),
            order("THIRD", number="SAME", county="青山湖区"),
            order("LATER", number="SAME", county="西湖区", result="成功", hall="测试营业厅乙",
                  archived="2026-11-06 12:00:00"),
            order("EARLIER", county="西湖区", result="成功", address="合成共享地址",
                  archived="2026-11-04 12:00:00", ended="2026-11-04 11:00:00"),
        ]
        job = self.upload(rows)
        self.assertEqual(job["status"], "succeeded", job.get("error"))
        run = job["id"]
        # Simulate a batch published before fixed summaries existed.
        with db.connection(path=audit.db_path()) as conn:
            for name in ("months", "regions", "ranks", "repeats", "matches"):
                conn.execute(f"DELETE FROM cancellation_report_{name} WHERE run_id=?", (run,))
        audit.initialize()
        connection = db.connection

        @contextmanager
        def report_connection(**options):
            with connection(**options) as conn:
                if options.get("path") == audit.db_path():
                    conn.set_authorizer(lambda action, table, *_:
                        sqlite3.SQLITE_DENY if action==sqlite3.SQLITE_READ and table=="cancellation_orders" else sqlite3.SQLITE_OK)
                yield conn

        viewer = {"role":"viewer"}
        with patch.object(db,"connection",report_connection):
            self.assertEqual(audit.summary(ADMIN,run,MONTH)["total"]["anomalies"]["repeat3"], 1)
            for counties, expected in [(("东湖区",), (0,0,0,0)), (("东湖区","西湖区"), (1,1,2,1))]:
                with self.subTest(counties=counties), patch.object(audit,"scope_for",return_value=RowScope(
                        "restricted","地市",("南昌市",),"区县",counties)):
                    current = audit.summary(viewer,run,MONTH)["total"]["anomalies"]
                    self.assertEqual(tuple(current[key] for key in ("repeat2","recovered","grab","resource")), expected)
                    city = audit.summary(viewer,run,MONTH,"南昌市")
                    self.assertEqual({r["county"] for r in city["rows"]}, set(counties))
                    self.assertEqual(audit.context(viewer)["runs"][0]["months"][0]["count"], 1 if len(counties)==1 else 4)
            path, _, _ = audit.export_workbook(ADMIN,run,MONTH)
            try:
                with path.open("rb") as stream:
                    book = load_workbook(stream,read_only=True)
                    try:
                        sample = book["整体撤单情况"]["B2"]
                        self.assertEqual((sample.alignment.horizontal,sample.alignment.vertical), ("center","center"))
                    finally:
                        book.close()
            finally:
                path.unlink()

    def test_grab_matches_different_halls_in_same_city_within_48_hours(self):
        rows = [
            order("MATCH", number="TEST-MATCH", archived="2026-11-30 12:00:00"),
            order("SAME-HALL", number="TEST-MATCH", result="成功", archived="2026-11-30 14:00:00"),
            order("GOOD", number="TEST-MATCH", county="西湖区", result="成功", hall="测试营业厅乙",
                  archived="2026-12-02 12:00:00"),
            order("GOOD-2", number="TEST-MATCH", result="成功", hall="测试营业厅丙", account="TEST-B",
                  archived="2026-12-02 12:00:00"),
        ]
        cases = [
            ({}, {"hall":"测试营业厅"}),
            ({}, {"hall":""}),
            ({"hall":""}, {}),
            ({}, {"city":"九江", "county":"浔阳区"}),
            ({}, {"archived":"2026-12-02 12:00:01"}),
            ({}, {"archived":"2026-11-30 12:00:00"}),
            ({}, {"order_type":"移机"}),
            ({}, {"product":"IPTV业务"}),
            ({"order_type":"新装换机"}, {"order_type":"新装换机"}),
            ({"product":"光改业务"}, {"product":"光改业务"}),
        ]
        for i, (failed_fields, success_fields) in enumerate(cases):
            number = f"TEST-NONMATCH-{i}"
            rows.append(order(f"FAIL-{i}", number=number, archived="2026-11-30 12:00:00", **failed_fields))
            success = {"result":"成功", "hall":"测试营业厅乙", "archived":"2026-12-01 12:00:00"}
            rows.append(order(f"SUCCESS-{i}", number=number, **(success | success_fields)))
        job = self.upload(rows)
        self.assertEqual(job["status"], "succeeded", job.get("error"))
        self.assertEqual(job["metadata"]["counts"]["excluded"], 4)
        run = job["id"]
        for city, county in (("", ""), ("南昌市", ""), ("南昌市", "东湖区")):
            with self.subTest(city=city, county=county):
                summary = audit.summary(ADMIN, run, MONTH, city, county)["total"]["anomalies"]
                self.assertEqual((summary["grab"], summary["transfer"]), (1, 1))
                grab = audit.hits(ADMIN, run, MONTH, "grab", city, county)
                self.assertEqual(grab["total"], 1)
                self.assertEqual(grab["items"][0]["serial"], "MATCH")
                self.assertEqual(grab["items"][0]["related"][0]["serial"], "GOOD")
                transfer = audit.hits(ADMIN, run, MONTH, "transfer", city, county)
                self.assertEqual(transfer["items"][0]["related"][0]["serial"], "GOOD-2")

    def test_rank_threshold_and_repeat_four(self):
        rows=[order(f"TH-{i}", result="失败" if i<3 else "成功", hall="阈值测试厅") for i in range(10)]
        rows += [order(f"FOUR-{i}",number="FOUR-TEST",county="西湖区",hall="重复测试厅") for i in range(4)]
        job=self.upload(rows)
        report=audit.summary(ADMIN,job["id"],MONTH)
        rank=next(r for r in report["rankings"]["counties"] if r["county"]=="东湖区")
        self.assertEqual(rank["rate"],.3)
        self.assertEqual(report["total"]["anomalies"]["repeat2"],0)
        self.assertEqual(report["total"]["anomalies"]["repeat3"],1)
        self.assertEqual(audit.hits(ADMIN,job["id"],MONTH,"repeat3")["items"][0]["group_count"],4)

    def test_ranking_thresholds_and_minimum_staff_workload(self):
        causes = ["前台原因", "用户原因", "网络原因", "建设原因"]

        def orders(code, county, total, failures):
            return [order(f"{code}-{i}", county=county, hall=code, staff=code, account=code,
                          result="失败" if i < len(failures) else "成功",
                          reason=failures[i] if i < len(failures) else "") for i in range(total)]

        rows = [*orders("COUNTY-25", "区县25%", 4, ["用户原因"]),
                *orders("COUNTY-24", "区县24%", 25, ["用户原因"] * 6),
                *orders("STAFF-9", "装维测试区", 9, causes),
                *orders("STAFF-10", "装维测试区", 10, causes),
                *orders("HALL-30", "装维测试区", 10, ["用户原因"] * 3),
                *orders("CAUSE-20", "装维测试区", 10, ["建设原因"] * 2)]
        job = self.upload(rows)
        self.assertEqual(job["status"], "succeeded", job.get("error"))
        run = job["id"]
        rankings = audit.summary(ADMIN, run, MONTH)["rankings"]
        counties = {row["county"]: row["rate"] for row in rankings["counties"]}
        self.assertEqual(counties["区县25%"], .25)
        self.assertNotIn("区县24%", counties)
        self.assertEqual({row["name"] for row in rankings["halls"]}, {"STAFF-9", "STAFF-10", "HALL-30"})
        self.assertEqual({row["name"]: (row["total"], row["rate"]) for row in rankings["staff"]},
                         {"STAFF-10": (10, .4), "HALL-30": (10, .3)})
        for cause in causes:
            with self.subTest(cause=cause):
                ranked = {row["name"]: (row["total"], row["rate"]) for row in rankings["staff_causes"][cause]}
                self.assertEqual(ranked["STAFF-10"], (10, .1))
                self.assertNotIn("STAFF-9", ranked)
        self.assertIn("CAUSE-20", {row["name"] for row in rankings["staff_causes"]["建设原因"]})

        path, _, _ = audit.export_workbook(ADMIN, run, MONTH)
        try:
            with path.open("rb") as stream:
                book = load_workbook(stream, read_only=True)
                try:
                    self.assertIn("区县25%", [row[2] for row in book["冒高区县TOP10"].values])
                    self.assertNotIn("STAFF-9", [row[3] for row in book["冒高装维TOP20"].values])
                    self.assertNotIn("STAFF-9", {value for row in book["各类撤单原因装维TOP10"].values for value in row})
                    self.assertIn("区县撤单率≥25%", dict(book["稽核口径"].values)["TOP排名"])
                finally:
                    book.close()
        finally:
            path.unlink(missing_ok=True)


class CancellationAPI(unittest.TestCase):
    def test_auth_upload_background_report_export(self):
        from app.main import app
        with tempfile.TemporaryDirectory(prefix="cancellation-api-test-") as tmp:
            root=Path(tmp)
            password=secrets.token_urlsafe(24)
            with patch("app.db.DB_PATH",root/"platform.db"), patch.dict(os.environ,{"SEED_INITIAL_PASSWORD":password}), TestClient(app) as client:
                root_url="/api/cancellation-audit"
                self.assertEqual(client.get(root_url+"/context").status_code,401)
                def login(username):
                    r=client.post("/api/auth/login",json={"username":username,"password":password})
                    self.assertEqual(r.status_code,200,r.text)
                    return {"Authorization":"Bearer "+r.json()["access_token"]}
                admin=login("admin")
                viewer=login("viewer")
                self.assertEqual(client.get(root_url+"/context",headers=viewer).status_code,403)
                source=root/"synthetic_api.xlsx"
                workbook(source,[order("API-01")])
                r=client.post(root_url+"/import-jobs",headers=admin,files={"file":(source.name,source.read_bytes())})
                self.assertEqual(r.status_code,202,r.text)
                run=r.json()["id"]
                deadline=time.monotonic()+10
                while time.monotonic()<deadline:
                    jobs=client.get(root_url+"/import-jobs",headers=admin)
                    self.assertEqual(jobs.status_code,200,jobs.text)
                    job=next(j for j in jobs.json() if j["id"]==run)
                    if job["status"] in ("succeeded","failed"):
                        break
                    time.sleep(.08)
                self.assertEqual(job["status"],"succeeded",job)
                result=client.get(f"{root_url}/runs/{run}/summary",params={"month":MONTH},headers=admin)
                self.assertEqual(result.status_code,200,result.text)
                self.assertEqual(result.json()["total"]["failed"],1)
                export=client.get(f"{root_url}/runs/{run}/export",params={"month":MONTH},headers=admin)
                self.assertEqual(export.status_code,200,export.text[:200])
                book=load_workbook(BytesIO(export.content),read_only=True)
                self.assertEqual(len(book.sheetnames),9)
                book.close()


if __name__=="__main__":
    unittest.main()
