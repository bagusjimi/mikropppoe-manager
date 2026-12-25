"""Regression tests for the local-only history; never contact a real router."""
import os
import tempfile
import time
import unittest
from unittest.mock import patch

import app
import fake_router
import history
import mikrotik


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = os.path.join(self.temp.name, "history.sqlite3")
        self.router = fake_router.FakeApi()
        for change in (
            patch.dict(os.environ, DEMO_MODE="1", HISTORY_DB_PATH=self.path,
                       SECRET_KEY="test-history-key"),
            patch.object(fake_router, "_instance", self.router),
        ):
            change.start()
            self.addCleanup(change.stop)
        self.client = app.app.test_client()
        with self.client.session_transaction() as session:
            session["logged_in"] = True
            session["username"] = "tester"

    def snapshot(self, rows, when, service="pppoe"):
        history.record_snapshot("demo", service, rows, when)

    def rows(self, kind="sessions", service=""):
        return history.read_history("demo", kind, service, days=0)["items"]

    def test_uptime_formats(self):
        self.assertEqual(history.uptime_seconds("1w2d3h4m5s"), 788645)
        self.assertEqual(history.uptime_seconds("1d02:03:04"), 93784)
        self.assertEqual(history.uptime_seconds("02:03:04"), 7384)
        self.assertEqual(history.uptime_seconds("0s"), 0)
        self.assertIsNone(history.uptime_seconds("invalid"))

    def test_observed_login_logout_and_id_reuse(self):
        a = {"id": "*A", "name": "bob", "customer": "bob", "uptime": "10s"}
        self.snapshot([a], 1000)
        self.snapshot([{**a, "uptime": "1m10s"}], 1060)
        self.assertEqual(len(self.rows()), 1)
        self.assertEqual(self.rows()[0]["started_at"], 990)
        self.assertEqual(self.rows()[0]["last_seen"], 1060)
        self.snapshot([{**a, "uptime": "4s"}], 1120)
        self.assertEqual(len(self.rows()), 2)
        self.assertEqual(self.rows()[1]["ended_at"], 1120)
        self.assertEqual(self.rows()[0]["started_at"], 1116)
        self.snapshot([], 1180)
        self.assertEqual(self.rows()[0]["ended_at"], 1180)

    def test_failure_is_not_logout_and_services_are_independent(self):
        a = {"id": "*A", "name": "bob", "customer": "bob", "uptime": "10s"}
        self.snapshot([a], 1000)
        self.snapshot([a], 1000, "hotspot")
        history.record_failure("demo", "pppoe", 1060)
        self.assertIsNone(self.rows(service="pppoe")[0]["ended_at"])
        self.assertIsNone(self.rows(service="hotspot")[0]["ended_at"])
        self.snapshot([], 1120, "pppoe")
        self.assertEqual(self.rows(service="pppoe")[0]["ended_at"], 1120)
        self.assertIsNone(self.rows(service="hotspot")[0]["ended_at"])
        self.assertEqual(history.read_history("other-router","sessions",days=0)["items"], [])

    def test_missing_session_id_fails_closed(self):
        a = {"id": "*A", "name": "bob", "customer": "bob", "uptime": "10s"}
        self.snapshot([a], 1000)
        with self.assertRaises(ValueError):
            self.snapshot([{**a, "id": ""}], 1060)
        self.assertIsNone(self.rows()[0]["ended_at"])

    def test_real_route_with_demo_router(self):
        history.poll_once()
        result = self.client.get("/api/history?kind=sessions&days=0").get_json()
        self.assertTrue(result["ok"])
        self.assertGreater(len(result["data"]["items"]), 0)
        self.assertNotIn("session_key", result["data"]["items"][0])
        self.assertNotIn("password", result["data"]["items"][0])
        self.assertEqual(self.client.get("/history").status_code, 200)
        self.assertEqual(self.client.get("/api/history?days=abc").status_code, 400)
        self.assertEqual(app.app.test_client().get("/api/history").status_code, 401)
        self.assertEqual(self.client.get("/api/history").headers["Cache-Control"], "no-store")

    def test_admin_changes_only_success_and_no_password(self):
        r = self.client.post("/api/users", json={"name":"testcustomer", "password":"top-secret"})
        self.assertEqual(r.status_code, 200)
        ident = r.get_json()["data"]["id"]
        r = self.client.post(f"/api/users/{ident}/reset-password", json={"password":"new-secret"})
        self.assertEqual(r.status_code, 200)
        r = self.client.post(f"/api/users/{ident}/reset-password", json={"password":""})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.client.delete(f"/api/users/{ident}").status_code, 200)
        data = self.rows("changes")
        self.assertEqual({x["action"] for x in data}, {"buat_akun","reset_password","hapus_akun"})
        self.assertEqual(len(data), 3)
        self.assertTrue(all(x["actor"] == "tester" and x["customer"] == "testcustomer" for x in data))
        self.assertNotIn("top-secret", str(data))
        self.assertNotIn("new-secret", str(data))
        self.assertEqual(len(history.read_history("demo","changes",query="testcustomer",days=0,limit=1)["items"]),1)
        self.assertTrue(history.read_history("demo","changes",days=0,limit=1)["has_more"])

    def test_hotspot_account_lifecycle(self):
        response = self.client.post("/api/hotspot/users", json={"name":"hotspot-customer", "password":"private-value"})
        self.assertEqual(response.status_code, 200)
        ident = response.get_json()["data"]["id"]
        self.assertEqual(self.client.post(f"/api/hotspot/users/{ident}/disable").status_code, 200)
        self.assertEqual(self.client.post(f"/api/hotspot/users/{ident}/enable").status_code, 200)
        self.assertEqual(self.client.post("/api/hotspot/subscriptions/hotspot-customer", json={"expires_at":"2030-01-01"}).status_code, 200)
        self.assertEqual(self.client.post("/api/hotspot/subscriptions/hotspot-customer/extend", json={"days":7}).status_code, 200)
        self.assertEqual(self.client.delete("/api/hotspot/subscriptions/hotspot-customer").status_code, 200)
        data = self.rows("changes", "hotspot")
        self.assertEqual({x["action"] for x in data}, {"buat_akun","aktifkan","nonaktifkan","set_masa_aktif","perpanjang","hapus_masa_aktif"})
        self.assertTrue(all(x["customer"] == "hotspot-customer" for x in data))
        self.assertNotIn("private-value", str(data))

    def test_voucher_identity_masked_and_batch_log_only_count(self):
        secret = "voucher-password"
        self.assertNotIn(secret, history.customer_label(secret, {"password":secret}, "hotspot"))
        self.assertNotIn(secret, history.customer_label(secret, {"comment":";voucher=1"}, "hotspot"))
        self.assertNotIn(secret, history.customer_label(secret, None, "hotspot"))
        response = self.client.post("/api/voucher/generate", json={"count":2})
        self.assertEqual(response.status_code, 200)
        codes = [x["code"] for x in response.get_json()["data"]["vouchers"]]
        data = self.rows("changes", "hotspot")
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]["action"], "buat_voucher")
        self.assertTrue(all(code not in str(data) for code in codes))

    def test_audit_failure_does_not_falsely_fail_mutation(self):
        with patch.object(history, "record_change", side_effect=OSError("disk full")):
            result = self.client.post("/api/users", json={"name":"customer", "password":"secret"})
        self.assertEqual(result.status_code, 200)
        self.assertIn("riwayat lokal gagal", result.get_json()["message"])
        self.assertTrue(any(r["name"] == "customer" for r in mikrotik.list_users()))


if __name__ == "__main__":
    unittest.main()
