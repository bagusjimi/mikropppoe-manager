"""Simulator RouterOS untuk Mode Demo — semua data di memori, TANPA menyentuh router.

Mimic sebagian kecil API routeros_api yang dipakai aplikasi:
resource.get(**filter) / add(**params) / set(id=, **params) / remove(id=)
/ call("enable"|"disable"|..., {"id": ...} atau {"number": ...}).
"""
from contextlib import contextmanager


class FakeMikroTikError(Exception):
    pass


class FakeResource:
    def __init__(self, store, path):
        self._store = store
        self._path = path

    def _rows(self):
        return self._store.get(self._path, [])

    def get(self, **params):
        rows = self._rows()
        if not params:
            return [dict(r) for r in rows]
        out = []
        for r in rows:
            ok = True
            for key, val in params.items():
                if val is None:
                    continue
                if r.get(key) != val:
                    ok = False
                    break
            if ok:
                out.append(dict(r))
        return out

    def add(self, **params):
        rows = self._rows()
        row = dict(params)
        row["id"] = self._next_id(rows)
        rows.append(row)
        return {"ret": row["id"]}

    @staticmethod
    def _next_id(rows):
        used = {r.get("id", "") for r in rows}
        i = 1
        while f"*{i}" in used:
            i += 1
        return f"*{i}"

    def set(self, id=None, number=None, **params):
        if id is None and number is None:
            # Resource nilai tunggal (mis. /ip/dns, /system/identity).
            for r in self._rows():
                for k, v in params.items():
                    r[k] = v
            return {"ret": []}
        key = id or number
        for r in self._rows():
            if r.get("id") == key or (number and r.get("name") == number):
                for k, v in params.items():
                    r[k] = v
                return {"ret": []}
        raise FakeMikroTikError(f"no such item ({key})")

    def remove(self, id=None, number=None):
        key = id or number
        rows = self._rows()
        for i, r in enumerate(rows):
            if r.get("id") == key or (number and r.get("name") == number):
                del rows[i]
                return {"ret": []}
        raise FakeMikroTikError(f"no such item ({key})")

    def call(self, name, params=None):
        params = params or {}
        key = params.get("id") or params.get("number")
        for r in self._rows():
            if r.get("id") == key or r.get("name") == key:
                if name in ("enable", "disable"):
                    r["disabled"] = "true" if name == "disable" else "false"
                return {"ret": []}
        raise FakeMikroTikError(f"no such item ({key})")


class FakeApi:
    def __init__(self):
        self._store = {}
        self.seed()

    def get_resource(self, path):
        if path not in self._store:
            self._store[path] = []
        return FakeResource(self._store, path)

    def disconnect(self):
        pass

    def seed(self):
        S = self._store
        setlist = lambda p, lst: S.setdefault(p, list(lst))

        setlist("/system/resource", [{
            "id": "*1", "version": "7.99 (demo)", "cpu-load": "3",
            "uptime": "1d2h3m", "board-name": "CHR Demo",
        }])
        setlist("/system/identity", [{"id": "*1", "name": "DemoRouter"}])

        setlist("/interface", [
            {"id": "*1", "name": "ether1", "type": "ether", "running": "true", "disabled": "false", "mac-address": "AA:BB:01"},
            {"id": "*2", "name": "ether2", "type": "ether", "running": "true", "disabled": "false", "mac-address": "AA:BB:02"},
            {"id": "*3", "name": "ether3", "type": "ether", "running": "true", "disabled": "false", "mac-address": "AA:BB:03"},
            {"id": "*4", "name": "bridge-lan", "type": "bridge", "running": "true", "disabled": "false", "mac-address": "AA:BB:04"},
            {"id": "*5", "name": "wlan1", "type": "wlan", "running": "true", "disabled": "false", "mac-address": "AA:BB:05"},
        ])
        setlist("/interface/bridge", [{"id": "*1", "name": "bridge-lan", "disabled": "false"}])
        setlist("/interface/bridge/port", [
            {"id": "*1", "interface": "ether2", "bridge": "bridge-lan", "disabled": "false"},
            {"id": "*2", "interface": "ether3", "bridge": "bridge-lan", "disabled": "false"},
        ])

        setlist("/ip/address", [
            {"id": "*1", "address": "192.168.1.3/24", "network": "192.168.1.0", "interface": "ether1", "disabled": "false"},
            {"id": "*2", "address": "50.50.50.1/24", "network": "50.50.50.0", "interface": "bridge-lan", "disabled": "false"},
            {"id": "*3", "address": "192.168.88.1/24", "network": "192.168.88.0", "interface": "bridge-lan", "disabled": "false"},
        ])

        setlist("/ip/pool", [
            {"id": "*1", "name": "pool-pppoe", "ranges": "50.50.50.2-50.50.50.254", "next-pool": ""},
            {"id": "*2", "name": "pool-hotspot", "ranges": "192.168.88.10-192.168.88.254", "next-pool": ""},
        ])

        setlist("/ppp/profile", [
            {"id": "*1", "name": "default", "rate-limit": "", "local-address": "", "remote-address": "", "comment": ""},
            {"id": "*2", "name": "5/2", "rate-limit": "5M/5M", "local-address": "50.50.50.1", "remote-address": "pool-pppoe", "comment": ""},
            {"id": "*3", "name": "1M/1M", "rate-limit": "1M/1M", "local-address": "50.50.50.1", "remote-address": "pool-pppoe", "comment": ""},
            {"id": "*4", "name": "ISOLIR", "rate-limit": "64k/64k", "local-address": "50.50.50.1", "remote-address": "pool-pppoe", "comment": ""},
        ])

        setlist("/ppp/secret", [
            {"id": "*1", "name": "tone1", "password": "rahasia123", "profile": "5/2", "service": "pppoe", "disabled": "false", "comment": "expire=2026-12-20 | langganan tone1", "remote-address": ""},
            {"id": "*2", "name": "tone2", "password": "rahasia456", "profile": "1M/1M", "service": "pppoe", "disabled": "false", "comment": "expire=2026-12-12 | langganan tone2", "remote-address": ""},
            {"id": "*3", "name": "bagusjimi", "password": "admin1", "profile": "5/2", "service": "pppoe", "disabled": "false", "comment": "pemilik", "remote-address": ""},
        ])

        setlist("/ppp/active", [
            {"id": "*1", "name": "tone1", "service": "pppoe", "address": "50.50.50.5", "uptime": "3h10m", "caller-id": "DE:AD:BE:EF:00:01"},
        ])

        setlist("/ip/hotspot", [{
            "id": "*1", "name": "hotspot1", "interface": "bridge-lan", "profile": "default",
            "addresses-per-mac": "unlimited", "disabled": "false", "idle-timeout": "5m",
        }])
        setlist("/ip/hotspot/user/profile", [
            {"id": "*1", "name": "default", "address-pool": "pool-hotspot", "shared-users": "3", "rate-limit": "", "idle-timeout": "none"},
            {"id": "*2", "name": "1-HARI", "address-pool": "pool-hotspot", "shared-users": "1", "rate-limit": "2M/2M", "idle-timeout": "none"},
        ])
        setlist("/ip/hotspot/user", [
            {"id": "*1", "name": "tamu1", "password": "1111", "profile": "default", "disabled": "false", "comment": "expire=2026-12-15 | trial", "limit-uptime": "1d", "limit-bytes-total": "1G"},
            {"id": "*2", "name": "tamu2", "password": "2222", "profile": "1-HARI", "disabled": "false", "comment": "expire=2026-12-18 | paket", "limit-uptime": "", "limit-bytes-total": ""},
        ])
        setlist("/ip/hotspot/active", [
            {"id": "*1", "user": "tamu1", "server": "hotspot1", "address": "192.168.88.11", "mac-address": "AA:BB:CC:DD:11", "uptime": "1h2m", "bytes-in": "102400", "bytes-out": "512000"},
        ])

        setlist("/interface/pppoe-server/server", [
            {"id": "*1", "interface": "bridge-lan", "service-name": "PPPoE", "default-profile": "5/2", "disabled": "false"},
        ])

        setlist("/ip/dhcp-server", [
            {"id": "*1", "name": "dhcp-hotspot", "interface": "bridge-lan", "address-pool": "pool-hotspot", "disabled": "false"},
            {"id": "*2", "name": "dhcp3", "interface": "bridge-lan", "address-pool": "pool-pppoe", "disabled": "true"},
        ])
        setlist("/ip/dhcp-server/network", [
            {"id": "*1", "address": "192.168.88.0/24", "gateway": "192.168.88.1", "dns-server": "1.1.1.1"},
        ])

        setlist("/ip/dns", [{"id": "*1", "servers": "1.1.1.1,8.8.8.8", "dynamic-servers": "192.168.1.1"}])
        setlist("/ip/service", [
            {"id": "*1", "name": "telnet", "port": "23", "disabled": "false", "address": ""},
            {"id": "*2", "name": "ftp", "port": "21", "disabled": "false", "address": ""},
            {"id": "*3", "name": "www", "port": "80", "disabled": "true", "address": ""},
            {"id": "*4", "name": "ssh", "port": "22", "disabled": "false", "address": ""},
            {"id": "*5", "name": "api", "port": "8728", "disabled": "false", "address": ""},
            {"id": "*6", "name": "winbox", "port": "8291", "disabled": "false", "address": ""},
        ])
        setlist("/ip/firewall/nat", [
            {"id": "*1", "chain": "srcnat", "action": "masquerade", "out-interface": "ether1", "src-address": "", "comment": ""},
        ])

        setlist("/system/script", [])
        setlist("/system/scheduler", [])


_instance = None


def get_fake_api():
    """Singleton: data simulator bertahan antar-request (satu proses)."""
    global _instance
    if _instance is None:
        _instance = FakeApi()
    return _instance


@contextmanager
def fake_connection():
    api = get_fake_api()
    try:
        yield api
    finally:
        api.disconnect()