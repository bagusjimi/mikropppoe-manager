"""Riwayat lokal pelanggan. Tidak ada modifikasi router atau rekaman trafik web."""
from contextlib import contextmanager
import hashlib
import hmac
import logging
import os
import re
import sqlite3
import threading
import time

import config
import mikrotik

POLL_SECONDS = 60
SERVICES = ("pppoe", "hotspot")
LOG = logging.getLogger(__name__)
_worker_lock = threading.Lock()
_worker = None


def db_path():
    # Sejajar dengan .env, termasuk versi exe yang menjalankan chdir di launcher.
    return os.environ.get("HISTORY_DB_PATH", os.path.join(os.path.dirname(config.ENV_PATH), "customer_history.sqlite3"))


def scope():
    if config.demo_mode():
        return "demo"
    cfg = config.get_router_config()
    return hashlib.sha256(f"{cfg['host'].strip().lower()}:{cfg['port']}".encode()).hexdigest()


def _fingerprint(value):
    return hmac.new(config.secret_key().encode(), str(value).encode(), hashlib.sha256).hexdigest()


def customer_label(name, account=None, service="pppoe"):
    """Kode voucher bisa berfungsi sebagai password; jangan simpan kode mentah."""
    name = str(name or "")
    # Untuk akun hotspot tanpa metadata (mis. RADIUS), gunakan label tersamarkan.
    secret_like = account is None and service == "hotspot"
    if account is not None:
        secret_like = (";voucher=1" in str(account.get("comment", ""))
                       or (name and name == account.get("password")))
    return "Akun tersamarkan #" + _fingerprint(name)[:12] if secret_like else name


SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY,
    scope TEXT NOT NULL,
    service TEXT NOT NULL CHECK(service IN ('pppoe','hotspot')),
    session_key TEXT NOT NULL,
    customer TEXT NOT NULL,
    started_at INTEGER NOT NULL,
    first_seen INTEGER NOT NULL,
    last_seen INTEGER NOT NULL,
    ended_at INTEGER,
    start_estimated INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_session_open
ON sessions(scope, service, session_key) WHERE ended_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_session_history ON sessions(scope, service, started_at DESC);
CREATE TABLE IF NOT EXISTS changes (
    id INTEGER PRIMARY KEY,
    scope TEXT NOT NULL,
    service TEXT NOT NULL,
    customer TEXT NOT NULL,
    action TEXT NOT NULL,
    actor TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_change_history ON changes(scope, service, created_at DESC);
CREATE TABLE IF NOT EXISTS poll_status (
    scope TEXT NOT NULL,
    service TEXT NOT NULL,
    attempted_at INTEGER NOT NULL,
    last_success INTEGER,
    ok INTEGER NOT NULL,
    PRIMARY KEY(scope, service)
);
"""


@contextmanager
def _db():
    path = db_path()
    # On POSIX create with owner-only permissions. Windows inherits directory ACLs.
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        pass
    else:
        os.close(fd)
    conn = sqlite3.connect(path, timeout=5)
    conn.row_factory = sqlite3.Row
    try:
        # WAL permits history reads during background observations.
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(SCHEMA)
        with conn:
            yield conn
    finally:
        conn.close()


def uptime_seconds(value):
    """RouterOS duration formats: 1w2d3h4m5s or 1d02:03:04 / 02:03:04."""
    text = str(value or "").strip()
    if not text:
        return None
    m = re.fullmatch(r"(?:(\d+)w)?(?:(\d+)d)?(\d+):(\d{2}):(\d{2})", text)
    if m:
        weeks, days, hours, minutes, seconds = (int(x or 0) for x in m.groups())
        return weeks * 604800 + days * 86400 + hours * 3600 + minutes * 60 + seconds
    if not re.fullmatch(r"(?:(?:\d+)w)?(?:(?:\d+)d)?(?:(?:\d+)h)?(?:(?:\d+)m)?(?:(?:\d+)s)?", text):
        return None
    factors = {"w": 604800, "d": 86400, "h": 3600, "m": 60, "s": 1}
    return sum(int(n) * factors[unit] for n, unit in re.findall(r"(\d+)([wdhms])", text))


def record_snapshot(router_scope, service, active, now=None):
    """Only a successful, complete snapshot can mark sessions as absent.
    ended_at is the first observation of absence, not an exact logout time.
    """
    when = int(time.time() if now is None else now)
    if service not in SERVICES:
        raise ValueError("Layanan tidak valid.")
    # Reject incomplete/corrupt records rather than falsely marking users offline.
    seen = {}
    for row in active:
        sid, name = str(row.get("id") or ""), str(row.get("name") or "")
        if not sid or not name:
            raise ValueError("Snapshot sesi tidak lengkap.")
        key = _fingerprint(f"{sid}\0{name}")
        if key in seen:
            raise ValueError("Snapshot sesi ganda.")
        seen[key] = (row["customer"], uptime_seconds(row.get("uptime")))
    with _db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        last = conn.execute("SELECT last_success FROM poll_status WHERE scope=? AND service=?",
                            (router_scope, service)).fetchone()
        if last and last["last_success"] is not None and when < last["last_success"]:
            return
        opened = {row["session_key"]: row for row in conn.execute(
            "SELECT * FROM sessions WHERE scope=? AND service=? AND ended_at IS NULL",
            (router_scope, service))}
        for key, (label, uptime) in seen.items():
            start = max(0, when - uptime) if uptime is not None else when
            previous = opened.pop(key, None)
            # RouterOS may reuse an ID after logout/reboot. A reset in the
            # estimated start detects that without falsely bridging both sessions.
            if previous and uptime is not None and start > previous["started_at"] + 5:
                conn.execute("UPDATE sessions SET ended_at=? WHERE id=?", (when, previous["id"]))
                previous = None
            if previous:
                conn.execute("UPDATE sessions SET last_seen=?, customer=? WHERE id=?",
                             (when, label, previous["id"]))
            else:
                conn.execute(
                    """INSERT INTO sessions(scope,service,session_key,customer,started_at,first_seen,last_seen,start_estimated)
                       VALUES (?,?,?,?,?,?,?,?)""",
                    (router_scope, service, key, label, start, when, when, int(uptime is not None)),
                )
        for row in opened.values():
            conn.execute("UPDATE sessions SET ended_at=? WHERE id=?", (when, row["id"]))
        conn.execute("""INSERT INTO poll_status(scope,service,attempted_at,last_success,ok)
                        VALUES (?,?,?,?,1) ON CONFLICT(scope,service) DO UPDATE SET
                        attempted_at=excluded.attempted_at,last_success=excluded.last_success,ok=1""",
                     (router_scope, service, when, when))


def record_failure(router_scope, service, now=None):
    when = int(time.time() if now is None else now)
    with _db() as conn:
        conn.execute("""INSERT INTO poll_status(scope,service,attempted_at,last_success,ok)
                        VALUES (?,?,?,NULL,0) ON CONFLICT(scope,service) DO UPDATE SET
                        attempted_at=excluded.attempted_at,ok=0""", (router_scope, service, when))


def poll_once():
    if not config.is_setup_complete():
        return
    router_scope = scope()
    results = {}
    try:
        # One connection per poll; no writing to the router. No interface stats.
        with mikrotik.api_connection() as api:
            try:
                rows = api.get_resource("/ppp/active").get()
                results["pppoe"] = [
                    {"id": r.get("id"), "name": r.get("name"), "uptime": r.get("uptime"),
                     "customer": customer_label(r.get("name"))} for r in rows
                ]
            except Exception:
                results["pppoe"] = None
            try:
                # Check actual account metadata to mask voucher codes / usernames
                # equal to passwords. No passwords/comments are written to SQLite.
                accounts = {r.get("name"): r for r in api.get_resource("/ip/hotspot/user").get()}
                rows = api.get_resource("/ip/hotspot/active").get()
                results["hotspot"] = [
                    {"id": r.get("id"), "name": r.get("user"), "uptime": r.get("uptime"),
                     "customer": customer_label(r.get("user"), accounts.get(r.get("user")), "hotspot")}
                    for r in rows
                ]
            except Exception:
                results["hotspot"] = None
    except Exception:
        pass
    if router_scope != scope():
        return  # router/mode changed during poll; don't mix histories
    for service in SERVICES:
        rows = results.get(service)
        try:
            if rows is None:
                record_failure(router_scope, service)
            else:
                record_snapshot(router_scope, service, rows)
        except Exception:
            # Never print exceptions potentially containing private router data.
            LOG.warning("Pencatatan sesi %s gagal", service)
            try:
                record_failure(router_scope, service)
            except Exception:
                LOG.warning("Status riwayat tidak dapat disimpan")


def _loop():
    while True:
        try:
            poll_once()
        except Exception:
            LOG.warning("Pemantau riwayat belum dapat berjalan")
        time.sleep(POLL_SECONDS)


def start_monitor():
    """One daemon per application process, not per UI tab or HTTP request."""
    global _worker
    with _worker_lock:
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_loop, name="customer-history", daemon=True)
            _worker.start()


def record_change(router_scope, service, customer, action, actor, detail=""):
    with _db() as conn:
        conn.execute("""INSERT INTO changes(scope,service,customer,action,actor,detail,created_at)
                        VALUES (?,?,?,?,?,?,?)""",
                     (router_scope, service, customer, action, actor, detail, int(time.time())))


def read_history(router_scope, kind, service="", query="", days=30, page=1, limit=50):
    if kind not in ("sessions", "changes") or service not in ("", *SERVICES):
        raise ValueError("Jenis riwayat atau layanan tidak valid.")
    if not 1 <= limit <= 100 or not 1 <= page <= 10000 or days not in (0, 7, 30, 90):
        raise ValueError("Filter riwayat tidak valid.")
    fields = ("id,service,customer,started_at,first_seen,last_seen,ended_at,start_estimated"
              if kind == "sessions" else "id,service,customer,action,actor,detail,created_at")
    stamp = "last_seen" if kind == "sessions" else "created_at"
    criteria, values = ["scope=?"], [router_scope]
    if service:
        criteria.append("service=?")
        values.append(service)
    if query:
        criteria.append("instr(lower(customer), lower(?)) > 0")
        values.append(query[:200])
    if days:
        criteria.append(stamp + ">=?")
        values.append(int(time.time()) - days * 86400)
    sql = f"SELECT {fields} FROM {kind} WHERE {' AND '.join(criteria)} ORDER BY {stamp} DESC,id DESC LIMIT ? OFFSET ?"
    with _db() as conn:
        rows = [dict(r) for r in conn.execute(sql, (*values, limit + 1, (page - 1) * limit))]
        status = [dict(r) for r in conn.execute(
            "SELECT service,attempted_at,last_success,ok FROM poll_status WHERE scope=?", (router_scope,))]
    return {"items": rows[:limit], "has_more": len(rows) > limit, "page": page,
            "poll_status": status, "poll_interval": POLL_SECONDS}
