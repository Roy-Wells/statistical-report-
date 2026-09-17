import json
import os
import shutil
import tempfile
import unittest
from datetime import date
from io import BytesIO

TEST_DATA_DIR = tempfile.mkdtemp(prefix="indicator-platform-test-")
os.environ["DATA_DIR"] = TEST_DATA_DIR

from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from app.formula_engine import validate_formula
from app.main import app
from app.payroll_service import PAYROLL_HEADERS


class PlatformSmokeTests(unittest.TestCase):
    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(TEST_DATA_DIR, ignore_errors=True)

    def setUp(self) -> None:
        self.client_context = TestClient(app)
        self.client = self.client_context.__enter__()
        response = self.client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "Admin@123"},
        )
        self.assertEqual(response.status_code, 200)
        self.headers = {
            "Authorization": f"Bearer {response.json()['access_token']}"
        }

    def tearDown(self) -> None:
        self.client_context.__exit__(None, None, None)

    def test_core_api_flow(self) -> None:
        dashboard = self.client.get("/api/dashboard", headers=self.headers)
        self.assertEqual(dashboard.status_code, 200)
        self.assertGreaterEqual(dashboard.json()["table_count"], 1)

        rows = self.client.get(
            "/api/datasets/1/rows?page=1&page_size=5", headers=self.headers
        )
        self.assertEqual(rows.status_code, 200)
        self.assertEqual(len(rows.json()["rows"]), 5)

        report = self.client.post(
            "/api/reports/1/query", headers=self.headers, json={}
        )
        self.assertEqual(report.status_code, 200)
        components = {item["id"]: item for item in report.json()["components"]}
        self.assertEqual(components["kpi-total"]["data"][0]["工单总数"], 12)

    def test_viewer_cannot_open_admin_api(self) -> None:
        response = self.client.post(
            "/api/auth/login",
            json={"username": "viewer", "password": "Viewer@123"},
        )
        viewer_headers = {
            "Authorization": f"Bearer {response.json()['access_token']}"
        }
        self.assertEqual(
            self.client.get("/api/admin/users", headers=viewer_headers).status_code,
            403,
        )

    def test_invalid_formula_is_rejected(self) -> None:
        fields = {"工单流水号": "text", "金额": "number"}
        for expression in (
            "COUNT_DISTINCT(工单流水号) /",
            "SUM()",
            "不存在字段 + + 金额",
            "DELETE FROM 工单",
        ):
            self.assertFalse(
                validate_formula(expression, fields, "number", "aggregate")[
                    "valid"
                ],
                expression,
            )

    def test_csv_inspection_import_and_query(self) -> None:
        csv_content = (
            "订单编号,地市,金额,创建日期\n"
            "A001,杭州市,100.5,2026-09-01\n"
            "A002,宁波市,88,2026-09-02\n"
        ).encode("utf-8")
        inspection = self.client.post(
            "/api/imports/inspect",
            headers=self.headers,
            files={"file": ("订单测试.csv", csv_content, "text/csv")},
        )
        self.assertEqual(inspection.status_code, 200)
        body = inspection.json()
        self.assertEqual(body["sheets"][0]["columns"], 4)
        config = {
            "sheets": [
                {
                    "sheet_name": "CSV数据",
                    "table_name": "订单测试",
                    "mode": "create",
                    "unique_field": "订单编号",
                    "fields": body["sheets"][0]["fields"],
                }
            ]
        }
        committed = self.client.post(
            f"/api/imports/{body['upload_id']}/commit",
            headers=self.headers,
            data={"config": json.dumps(config, ensure_ascii=False)},
        )
        self.assertEqual(committed.status_code, 200, committed.text)
        table_id = committed.json()["tables"][0]["table_id"]
        rows = self.client.get(
            f"/api/datasets/{table_id}/rows?page=1&page_size=20",
            headers=self.headers,
        )
        self.assertEqual(rows.status_code, 200)
        self.assertEqual(rows.json()["total"], 2)

    def payroll_file(
        self,
        *,
        bad_phone: bool = False,
        bad_y: bool = False,
        instruction_row: bool = False,
        city: str = "南昌市",
        month: str = "202609",
    ) -> bytes:
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Sheet1"
        sheet.append(PAYROLL_HEADERS)
        if instruction_row:
            sheet.append(["必填。上传前请删除本说明行。"] * len(PAYROLL_HEADERS))
        else:
            sheet.append(
                [
                    month,
                    city,
                    "东湖区",
                    "张三",
                    "DW001",
                    "123" if bad_phone else "13800138000",
                    "家客装维人员",
                    "片区维护",
                    "城区",
                    "在职",
                    date(2026, 1, 1),
                    None,
                    100,
                    20,
                    5,
                    12,
                    1000,
                    200,
                    50,
                    -10,
                    1240,
                    100,
                    50,
                    100,
                    9999 if bad_y else 1390,
                    20,
                    1270,
                    200,
                ]
            )
        stream = BytesIO()
        workbook.save(stream)
        return stream.getvalue()

    def payroll_headers(self) -> dict[str, str]:
        response = self.client.post(
            "/api/auth/login",
            json={"username": "nanchang_payroll", "password": "Payroll@123"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["user"]["city"], "南昌市")
        return {"Authorization": f"Bearer {response.json()['access_token']}"}

    def test_payroll_city_binding_and_successful_audit(self) -> None:
        payroll_headers = self.payroll_headers()
        context = self.client.get("/api/payroll/context", headers=payroll_headers)
        self.assertEqual(context.status_code, 200, context.text)
        self.assertEqual(context.json()["bound_city"], "南昌市")
        self.assertIn("赣州市", context.json()["cities"])
        self.assertNotIn("杭州市", context.json()["cities"])

        audit_response = self.client.post(
            "/api/payroll/audit",
            headers=payroll_headers,
            data={"month": "202609", "city": "南昌市"},
            files={
                "file": (
                    "南昌市装维薪酬明细_202609.xlsx",
                    self.payroll_file(),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
        )
        self.assertEqual(audit_response.status_code, 200, audit_response.text)
        self.assertEqual(audit_response.json()["status"], "passed")
        records = self.client.get(
            "/api/payroll/records?month=202609", headers=payroll_headers
        )
        self.assertEqual(records.status_code, 200, records.text)
        self.assertEqual(records.json()["total"], 1)
        self.assertEqual(records.json()["rows"][0]["应发工资"], 1390)

        reaudit = self.client.post(
            f"/api/admin/payroll/submissions/{audit_response.json()['submission_id']}/reaudit",
            headers=self.headers,
        )
        self.assertEqual(reaudit.status_code, 200, reaudit.text)
        self.assertEqual(reaudit.json()["status"], "passed")
        submissions = self.client.get(
            "/api/payroll/submissions?city=南昌市", headers=self.headers
        )
        self.assertEqual(
            sum(
                item["is_current"]
                for item in submissions.json()
                if item["month"] == "202609"
            ),
            1,
        )

        other_city = self.client.post(
            "/api/payroll/audit",
            headers=payroll_headers,
            data={"month": "202609", "city": "九江市"},
            files={"file": ("wrong.xlsx", self.payroll_file())},
        )
        self.assertEqual(other_city.status_code, 403)

    def test_payroll_failure_result_and_instruction_row_rejection(self) -> None:
        payroll_headers = self.payroll_headers()
        failed = self.client.post(
            "/api/payroll/audit",
            headers=payroll_headers,
            data={"month": "202609", "city": "南昌市"},
            files={"file": ("错误明细.xlsx", self.payroll_file(bad_phone=True, bad_y=True))},
        )
        self.assertEqual(failed.status_code, 200, failed.text)
        self.assertEqual(failed.json()["status"], "failed")
        reasons = "；".join(item["reason"] for item in failed.json()["issues"])
        self.assertIn("手机号", reasons)
        self.assertIn("应发工资", reasons)
        result = self.client.get(
            f"/api/payroll/results/{failed.json()['result_token']}/download",
            headers=payroll_headers,
        )
        self.assertEqual(result.status_code, 200, result.text)
        self.assertGreater(len(result.content), 1000)

        structural = self.client.post(
            "/api/payroll/audit",
            headers=payroll_headers,
            data={"month": "202609", "city": "南昌市"},
            files={"file": ("未删除说明行.xlsx", self.payroll_file(instruction_row=True))},
        )
        self.assertEqual(structural.status_code, 422)
        self.assertIn("删除第2行", structural.text)

    def test_admin_rejects_zhejiang_city_binding(self) -> None:
        response = self.client.post(
            "/api/admin/users",
            headers=self.headers,
            json={
                "username": "invalid_city_uploader",
                "display_name": "错误地市账号",
                "password": "Password@123",
                "role": "city_uploader",
                "department_id": 2,
                "city": "杭州市",
            },
        )
        self.assertEqual(response.status_code, 422)

    def test_settlement_fee_entry_and_matrix_report(self) -> None:
        payroll_headers = self.payroll_headers()
        submitted = self.client.put(
            "/api/settlement-fees",
            headers=payroll_headers,
            json={"month": "202609", "city": "南昌市", "amount": "123456.78"},
        )
        self.assertEqual(submitted.status_code, 200, submitted.text)
        self.assertEqual(submitted.json()["message"], "提交成功")
        self.assertEqual(submitted.json()["amount"], 123456.78)

        updated = self.client.put(
            "/api/settlement-fees",
            headers=payroll_headers,
            json={"month": "202609", "city": "南昌市", "amount": "120000"},
        )
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertTrue(updated.json()["updated"])

        current = self.client.get(
            "/api/settlement-fees/current?month=202609", headers=payroll_headers
        )
        self.assertEqual(current.status_code, 200, current.text)
        self.assertEqual(current.json()["amount"], 120000)

        report = self.client.get(
            "/api/settlement-fees/report?year=2026", headers=payroll_headers
        )
        self.assertEqual(report.status_code, 200, report.text)
        self.assertEqual(report.json()["cities"], ["南昌市"])
        september = next(
            row for row in report.json()["rows"] if row["month_key"] == "202609"
        )
        self.assertEqual(september["values"]["南昌市"], 120000)
        self.assertNotIn("九江市", september["values"])

        admin_report = self.client.get(
            "/api/settlement-fees/report?year=2026", headers=self.headers
        )
        self.assertEqual(admin_report.status_code, 200, admin_report.text)
        self.assertEqual(len(admin_report.json()["cities"]), 11)
        self.assertIn("九江市", admin_report.json()["cities"])

        wrong_city = self.client.put(
            "/api/settlement-fees",
            headers=payroll_headers,
            json={"month": "202609", "city": "九江市", "amount": "1"},
        )
        self.assertEqual(wrong_city.status_code, 403)

        too_precise = self.client.put(
            "/api/settlement-fees",
            headers=payroll_headers,
            json={"month": "202609", "city": "南昌市", "amount": "1.234"},
        )
        self.assertEqual(too_precise.status_code, 422)

        viewer_login = self.client.post(
            "/api/auth/login",
            json={"username": "viewer", "password": "Viewer@123"},
        )
        viewer_headers = {
            "Authorization": f"Bearer {viewer_login.json()['access_token']}"
        }
        self.assertEqual(
            self.client.get(
                "/api/settlement-fees/report?year=2026", headers=viewer_headers
            ).status_code,
            403,
        )

    def test_admin_can_export_settlement_report(self) -> None:
        submitted = self.client.put(
            "/api/settlement-fees",
            headers=self.headers,
            json={"month": "202610", "city": "九江市", "amount": "88888.66"},
        )
        self.assertEqual(submitted.status_code, 200, submitted.text)
        exported = self.client.get(
            "/api/settlement-fees/report/export?year=2026", headers=self.headers
        )
        self.assertEqual(exported.status_code, 200, exported.text)
        self.assertIn("spreadsheetml", exported.headers["content-type"])
        workbook = load_workbook(BytesIO(exported.content), data_only=True)
        sheet = workbook["结算费用统计"]
        city_column = list(sheet.values)[0].index("九江市") + 1
        self.assertEqual(sheet.cell(row=11, column=city_column).value, 88888.66)

        payroll_headers = self.payroll_headers()
        forbidden = self.client.get(
            "/api/settlement-fees/report/export?year=2026", headers=payroll_headers
        )
        self.assertEqual(forbidden.status_code, 403)

    def test_admin_can_edit_and_delete_any_account_type(self) -> None:
        created = self.client.post(
            "/api/admin/users",
            headers=self.headers,
            json={
                "username": "editable_viewer",
                "display_name": "待编辑账号",
                "password": "Initial@123",
                "role": "viewer",
                "department_id": 2,
            },
        )
        self.assertEqual(created.status_code, 200, created.text)
        user_id = created.json()["id"]
        updated = self.client.put(
            f"/api/admin/users/{user_id}",
            headers=self.headers,
            json={
                "username": "editable_uploader",
                "display_name": "南昌结算填报员",
                "password": "Changed@123",
                "role": "city_uploader",
                "department_id": 2,
                "city": "南昌市",
                "status": "active",
            },
        )
        self.assertEqual(updated.status_code, 200, updated.text)
        login = self.client.post(
            "/api/auth/login",
            json={"username": "editable_uploader", "password": "Changed@123"},
        )
        self.assertEqual(login.status_code, 200, login.text)
        self.assertEqual(login.json()["user"]["role"], "city_uploader")
        self.assertEqual(login.json()["user"]["city"], "南昌市")

        deleted = self.client.delete(
            f"/api/admin/users/{user_id}", headers=self.headers
        )
        self.assertEqual(deleted.status_code, 200, deleted.text)
        self.assertEqual(
            self.client.post(
                "/api/auth/login",
                json={"username": "editable_uploader", "password": "Changed@123"},
            ).status_code,
            401,
        )
        users = self.client.get("/api/admin/users", headers=self.headers)
        self.assertNotIn(user_id, [row["id"] for row in users.json()])

    def test_admin_cannot_delete_current_account(self) -> None:
        me = self.client.get("/api/auth/me", headers=self.headers).json()
        response = self.client.delete(
            f"/api/admin/users/{me['id']}", headers=self.headers
        )
        self.assertEqual(response.status_code, 409)

    def test_user_can_change_only_own_password_from_profile(self) -> None:
        created = self.client.post(
            "/api/admin/users",
            headers=self.headers,
            json={
                "username": "profile_password_user",
                "display_name": "个人中心测试账号",
                "password": "Initial@123",
                "role": "viewer",
                "department_id": 2,
            },
        )
        self.assertEqual(created.status_code, 200, created.text)
        login = self.client.post(
            "/api/auth/login",
            json={"username": "profile_password_user", "password": "Initial@123"},
        )
        user_headers = {
            "Authorization": f"Bearer {login.json()['access_token']}"
        }
        wrong_current = self.client.post(
            "/api/auth/change-password",
            headers=user_headers,
            json={"current_password": "Wrong@123", "new_password": "Changed@123"},
        )
        self.assertEqual(wrong_current.status_code, 422)
        changed = self.client.post(
            "/api/auth/change-password",
            headers=user_headers,
            json={"current_password": "Initial@123", "new_password": "Changed@123"},
        )
        self.assertEqual(changed.status_code, 200, changed.text)
        self.assertEqual(
            self.client.post(
                "/api/auth/login",
                json={"username": "profile_password_user", "password": "Initial@123"},
            ).status_code,
            401,
        )
        relogin = self.client.post(
            "/api/auth/login",
            json={"username": "profile_password_user", "password": "Changed@123"},
        )
        self.assertEqual(relogin.status_code, 200, relogin.text)
        profile = relogin.json()["user"]
        self.assertEqual(profile["display_name"], "个人中心测试账号")
        self.assertEqual(profile["role"], "viewer")

    def test_admin_can_selectively_delete_payroll_data(self) -> None:
        payroll_headers = self.payroll_headers()
        uploaded = self.client.post(
            "/api/payroll/audit",
            headers=payroll_headers,
            data={"month": "202609", "city": "南昌市"},
            files={"file": ("待清理薪酬.xlsx", self.payroll_file())},
        )
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        submission_id = uploaded.json()["submission_id"]
        forbidden = self.client.request(
            "DELETE",
            "/api/admin/payroll/submissions",
            headers=payroll_headers,
            json={"ids": [submission_id]},
        )
        self.assertEqual(forbidden.status_code, 403)
        deleted = self.client.request(
            "DELETE",
            "/api/admin/payroll/submissions",
            headers=self.headers,
            json={"ids": [submission_id]},
        )
        self.assertEqual(deleted.status_code, 200, deleted.text)
        self.assertEqual(deleted.json()["deleted_count"], 1)
        submissions = self.client.get(
            "/api/payroll/submissions?city=南昌市", headers=self.headers
        ).json()
        self.assertNotIn(submission_id, [item["id"] for item in submissions])
        records = self.client.get(
            "/api/payroll/records?city=南昌市&month=202609", headers=self.headers
        )
        self.assertEqual(records.json()["total"], 0)

    def test_admin_can_selectively_delete_settlement_data(self) -> None:
        first = self.client.put(
            "/api/settlement-fees",
            headers=self.headers,
            json={"month": "202611", "city": "上饶市", "amount": "100"},
        ).json()
        second = self.client.put(
            "/api/settlement-fees",
            headers=self.headers,
            json={"month": "202611", "city": "抚州市", "amount": "200"},
        ).json()
        entries = self.client.get(
            "/api/admin/settlement-fees?year=2026", headers=self.headers
        )
        self.assertEqual(entries.status_code, 200, entries.text)
        self.assertIn(first["id"], [item["id"] for item in entries.json()])

        payroll_headers = self.payroll_headers()
        forbidden = self.client.request(
            "DELETE",
            "/api/admin/settlement-fees",
            headers=payroll_headers,
            json={"ids": [first["id"]]},
        )
        self.assertEqual(forbidden.status_code, 403)
        deleted = self.client.request(
            "DELETE",
            "/api/admin/settlement-fees",
            headers=self.headers,
            json={"ids": [first["id"]]},
        )
        self.assertEqual(deleted.status_code, 200, deleted.text)
        report = self.client.get(
            "/api/settlement-fees/report?year=2026", headers=self.headers
        ).json()
        november = next(row for row in report["rows"] if row["month_key"] == "202611")
        self.assertIsNone(november["values"]["上饶市"])
        self.assertEqual(november["values"]["抚州市"], 200)
        self.assertNotEqual(first["id"], second["id"])

    def test_admin_payroll_history_defaults_to_all_cities(self) -> None:
        for city in ("南昌市", "九江市"):
            response = self.client.post(
                "/api/payroll/audit",
                headers=self.headers,
                data={"month": "202612", "city": city},
                files={
                    "file": (
                        f"{city}薪酬_202612.xlsx",
                        self.payroll_file(city=city, month="202612"),
                    )
                },
            )
            self.assertEqual(response.status_code, 200, response.text)
        november = self.client.post(
            "/api/payroll/audit",
            headers=self.headers,
            data={"month": "202611", "city": "宜春市"},
            files={
                "file": (
                    "宜春市薪酬_202611.xlsx",
                    self.payroll_file(city="宜春市", month="202611"),
                )
            },
        )
        self.assertEqual(november.status_code, 200, november.text)
        failed = self.client.post(
            "/api/payroll/audit",
            headers=self.headers,
            data={"month": "202612", "city": "九江市"},
            files={
                "file": (
                    "九江市失败薪酬_202612.xlsx",
                    self.payroll_file(city="九江市", month="202612", bad_phone=True),
                )
            },
        )
        self.assertEqual(failed.status_code, 200, failed.text)
        self.assertEqual(failed.json()["status"], "failed")
        province = self.client.get(
            "/api/payroll/submissions?month=202612", headers=self.headers
        )
        self.assertEqual(province.status_code, 200, province.text)
        province_cities = {item["city"] for item in province.json()}
        self.assertIn("南昌市", province_cities)
        self.assertIn("九江市", province_cities)
        nanchang_only = self.client.get(
            "/api/payroll/submissions?month=202612&city=南昌市", headers=self.headers
        )
        self.assertTrue(nanchang_only.json())
        self.assertEqual({item["city"] for item in nanchang_only.json()}, {"南昌市"})
        failed_only = self.client.get(
            "/api/payroll/submissions?month=202612&status=failed", headers=self.headers
        )
        self.assertTrue(failed_only.json())
        self.assertEqual({item["status"] for item in failed_only.json()}, {"failed"})
        current_only = self.client.get(
            "/api/payroll/submissions?month=202612&status=current", headers=self.headers
        )
        self.assertEqual(len(current_only.json()), 2)
        self.assertTrue(all(item["is_current"] for item in current_only.json()))
        self.assertEqual(
            self.client.get(
                "/api/payroll/submissions?month=202613", headers=self.headers
            ).status_code,
            422,
        )
        ranged = self.client.get(
            "/api/payroll/submissions?start_month=202611&end_month=202612",
            headers=self.headers,
        )
        self.assertEqual(ranged.status_code, 200, ranged.text)
        self.assertEqual({item["month"] for item in ranged.json()}, {"202611", "202612"})
        reversed_range = self.client.get(
            "/api/payroll/submissions?start_month=202612&end_month=202611",
            headers=self.headers,
        )
        self.assertEqual(reversed_range.status_code, 422)
        incomplete_range = self.client.get(
            "/api/payroll/submissions?start_month=202611",
            headers=self.headers,
        )
        self.assertEqual(incomplete_range.status_code, 422)


if __name__ == "__main__":
    unittest.main(verbosity=2)
