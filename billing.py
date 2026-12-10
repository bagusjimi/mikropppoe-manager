"""Logika masa aktif (billing) + scheduler isolir otomatis."""
import os
import threading
import time
from datetime import date, datetime

import database
from mikrotik import api_connection


def _cfg():
    return {
        "isolir_profile": os.environ.get("ISOLIR_PROFILE", "ISOLIR"),
        "action": os.environ.get("EXPIRY_ACTION", "isolir").lower(),  # isolir | disable
        "interval": int(os.environ.get("EXPIRY_CHECK_INTERVAL", "60")),
        "enabled": os.environ.get("AUTO_EXPIRY_ENABLED", "1").lower() in ("1", "true", "yes"),
        "kick": os.environ.get("KICK_ON_ISOLIR", "1").lower() in ("1", "true", "yes"),
    }


def parse_expiry(value):
    if not value:
        return None
    value = str(value)[:10]
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return None


def days_left(value):
    d = parse_expiry(value)
    if d is None:
        return None
    return (d - date.today()).days


def enrich(sub):
    """Lengkapi data subscription dengan status untuk UI."""
    if not sub:
        return None
    dl = days_left(sub.get("expires_at"))
    expired = dl is not None and dl < 0
    return {
        "user_name": sub.get("user_name"),
        "expires_at": sub.get("expires_at"),
        "days_left": dl,
        "expired": expired,
        "isolated": sub.get("isolated", 0) == 1,
        "original_profile": sub.get("original_profile", ""),
    }


def run_expiry_check():
    """Satu putaran pengecekan: isolir yang habis, pulihkan yang sudah dibayar."""
    cfg = _cfg()
    subs = database.list_subscriptions()
    if not subs:
        return 0

    changed = 0
    today = date.today()
    with api_connection() as api:
        secret_res = api.get_resource("/ppp/secret")
        active_res = api.get_resource("/ppp/active")
        secrets = {s.get("name"): s for s in secret_res.get()}

        for name, sub in subs.items():
            secret = secrets.get(name)
            if not secret:
                continue
            exp = parse_expiry(sub.get("expires_at"))
            if exp is None:
                continue
            expired = today > exp
            is_isolated = sub.get("isolated", 0) == 1

            if expired and not is_isolated:
                current_profile = secret.get("profile", "")
                original = sub.get("original_profile") or ""
                if current_profile and current_profile != cfg["isolir_profile"]:
                    original = current_profile
                if cfg["action"] == "disable":
                    secret_res.call("disable", {"id": secret["id"]})
                else:
                    secret_res.set(id=secret["id"], profile=cfg["isolir_profile"])
                database.set_isolated(name, True, original_profile=original)
                if cfg["kick"]:
                    for a in active_res.get(name=name):
                        active_res.remove(id=a["id"])
                changed += 1

            elif not expired and is_isolated:
                orig = sub.get("original_profile") or ""
                if cfg["action"] == "disable":
                    secret_res.call("enable", {"id": secret["id"]})
                elif orig:
                    secret_res.set(id=secret["id"], profile=orig)
                database.set_isolated(name, False)
                changed += 1
    return changed


_scheduler_started = False


def start_scheduler():
    global _scheduler_started
    if _scheduler_started:
        return
    cfg = _cfg()
    if not cfg["enabled"]:
        print("[billing] scheduler NONAKTIF (AUTO_EXPIRY_ENABLED=0)")
        _scheduler_started = True
        return
    _scheduler_started = True
    interval = max(1, cfg["interval"]) * 60

    def loop():
        time.sleep(10)  # beri waktu server siap
        while True:
            try:
                n = run_expiry_check()
                if n:
                    print(f"[billing] {n} user diperbarui (isolir/pulih).")
            except Exception as exc:  # noqa: BLE001
                print(f"[billing] error cek masa aktif: {exc}")
            time.sleep(interval)

    threading.Thread(target=loop, daemon=True, name="billing-scheduler").start()
    print(f"[billing] scheduler aktif, cek tiap {cfg['interval']} menit, aksi={cfg['action']}")