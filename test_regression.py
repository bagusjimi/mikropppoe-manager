"""Uji lokal tanpa menghubungi router."""
import os
import re
import tempfile
import unittest
from datetime import date, timedelta
from unittest.mock import patch

import app
import fake_router
import hotspot
import masa_aktif
import mikrotik


class RouterTests(unittest.TestCase):
    def setUp(self):
        self.router = fake_router.FakeApi()
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        for change in (patch.dict(os.environ, DEMO_MODE="1", HISTORY_DB_PATH=os.path.join(temp.name, "history.sqlite3")),
                       patch.object(fake_router, "_instance", self.router)):
            change.start()
            self.addCleanup(change.stop)
        self.client = app.app.test_client()
        with self.client.session_transaction() as session:
            session["logged_in"] = True

    def edit(self, route, note):
        response = self.client.put("/api/" + route + "users/*1", json={"comment": note})
        self.assertEqual(response.status_code, 200, response.data)

    def test_ppp_restore(self):
        mikrotik.install_expiry_agent()
        mikrotik.update_user("*1", profile="ISOLIR", comment="expire=2020-01-01 | old;prof=Gold")
        self.edit("", "Budi; rumah")
        self.assertEqual(mikrotik.get_user("*1")["comment"], "expire=2020-01-01 | Budi; rumah;prof=Gold")
        masa_aktif.set_expiry("tone1", date.today() - timedelta(days=1))
        masa_aktif.extend("tone1", 30)
        user = mikrotik.get_user("*1")
        self.assertEqual(user["profile"], "Gold")
        self.assertNotIn(";prof=", user["comment"])
        self.assertEqual(masa_aktif.parse_note(user["comment"]), "Budi; rumah")

    def test_legacy_profile(self):
        old = "expire=2020-01-01 | rumah | original_profile=5/2 | ISOLATED on 2020-01-02"
        self.assertEqual(masa_aktif.parse_note(old), "rumah")
        new = masa_aktif.rewrite_comment(old, "baru", date(2020, 1, 1))
        self.assertEqual(new, "expire=2020-01-01 | baru;prof=5/2")

    def test_hotspot_restore(self):
        hotspot.install_expiry_agent()
        self.router.get_resource("/ip/hotspot/user").set(
            id="*1", disabled="true", comment="expire=2020-01-01 | x;voucher=1;hs_iso=1")
        self.edit("hotspot/", "Andi")
        self.assertTrue(hotspot.status(hotspot.get_user("*1"))["isolated"])
        hotspot.extend("tamu1", 30)
        user = hotspot.get_user("*1")
        self.assertFalse(user["disabled"])
        self.assertTrue(user["comment"].endswith("Andi;voucher=1"))
        hotspot.remove_expiry("tamu1")
        self.assertEqual(hotspot.get_user("*1")["comment"], "Andi;voucher=1")

    def test_voucher_without_expiry(self):
        hotspot.update_user("*1", comment="lama;voucher=1")
        self.edit("hotspot/", "")
        self.assertEqual(hotspot.get_user("*1")["comment"], ";voucher=1")

    def test_failed_read_cancels_edit(self):
        with patch.object(mikrotik, "get_user", side_effect=mikrotik.MikroTikError("offline")), \
                patch.object(mikrotik, "update_user") as write:
            response = self.client.put("/api/users/*1", json={"comment": "x"})
            self.assertEqual(response.status_code, 400)
            write.assert_not_called()

    def test_partial_batch(self):
        with patch.object(hotspot, "create_user", side_effect=["*3", "*4", TimeoutError()]) as create:
            result = self.client.post("/api/voucher/generate", json={"count": 5}).get_json()["data"]
        codes = [call.args[0] for call in create.call_args_list]
        self.assertEqual([v["code"] for v in result["vouchers"]], codes[:2])
        self.assertEqual(result["uncertain_code"], codes[2])
        self.assertTrue(result["partial"])
        self.assertEqual(result["unattempted"], 2)
        self.assertIn(codes[2], result["warning"])

    def test_first_failure(self):
        with patch.object(hotspot, "create_user", side_effect=TimeoutError()):
            response = self.client.post("/api/voucher/generate", json={"count": 3})
        self.assertEqual(response.status_code, 502)
        self.assertIn("2 voucher", response.get_json()["error"])

    def test_complete_batch(self):
        response = self.client.post("/api/voucher/generate", json={"count": 3})
        data = response.get_json()["data"]
        self.assertFalse(data["partial"])
        self.assertEqual(data["count"], 3)
        for item in data["vouchers"]:
            self.assertTrue(hotspot.status(hotspot.get_user_by_name(item["code"]))["voucher"])

    def test_agent_date_slices(self):
        # Periksa tabel dan indeks :pick di source aktual, tanpa VM RouterOS.
        for module in (mikrotik, hotspot):
            module.install_expiry_agent()
            scripts = self.router.get_resource("/system/script")
            source = scripts.get(name=module.EXPIRY_SCRIPT)[0]["source"]
            months = dict(re.findall(r'"([a-z]{3})"="(\d\d)"', source))
            iso, legacy = [line for line in source.splitlines() if ":set today " in line]
            for i, name in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1):
                expected = f"2024{i:02}09"
                for fmt, line in [(f"2024-{i:02}-09", iso), (f"{name}/09/2024", legacy)]:
                    parts = re.findall(r'\$mon|\[:pick \$ds \d+ \d+\]', line)
                    def read(part):
                        if part == "$mon":
                            return months[fmt[:3]]
                        a, b = map(int, re.findall(r'\d+', part))
                        return fmt[a:b]
                    self.assertEqual("".join(map(read, parts)), expected)
