import json
import os
import shutil
import tempfile
import unittest

TEST_DATA_DIR = tempfile.mkdtemp(prefix="indicator-platform-test-")
os.environ["DATA_DIR"] = TEST_DATA_DIR

from fastapi.testclient import TestClient

from app.formula_engine import validate_formula
from app.main import app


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


if __name__ == "__main__":
    unittest.main(verbosity=2)
