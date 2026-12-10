"""Aplikasi web manajemen user PPPoE MikroTik."""
import os
import traceback
from datetime import date, timedelta

from flask import Flask, jsonify, render_template, request

import billing
import database
import mikrotik
from mikrotik import MikroTikError

app = Flask(__name__)
database.init_db()
billing.start_scheduler()


def ok(data=None, message=None):
    payload = {"ok": True}
    if data is not None:
        payload["data"] = data
    if message:
        payload["message"] = message
    return jsonify(payload)


def fail(error, status=400):
    return jsonify({"ok": False, "error": str(error)}), status


@app.errorhandler(MikroTikError)
def handle_mikrotik_error(exc):
    return fail(exc)


@app.errorhandler(Exception)
def handle_unhandled(exc):
    traceback.print_exc()
    return fail(f"Kesalahan internal: {exc}", 500)


@app.get("/")
def dashboard_page():
    return render_template("dashboard.html")


@app.get("/users")
def users_page():
    return render_template("users.html")


@app.get("/sessions")
def sessions_page():
    return render_template("sessions.html")


@app.get("/profiles")
def profiles_page():
    return render_template("profiles.html")


# ---------- API: dashboard ----------
@app.get("/api/dashboard")
def api_dashboard():
    data = mikrotik.get_dashboard()
    subs = [billing.enrich(s) for s in database.list_subscriptions().values()]
    data["tracked_subscriptions"] = len(subs)
    data["expired_subscriptions"] = sum(1 for s in subs if s["expired"])
    data["expiring_soon"] = sum(
        1 for s in subs if s["days_left"] is not None and 0 <= s["days_left"] <= 3
    )
    return ok(data)


# ---------- API: users ----------
@app.get("/api/users")
def api_list_users():
    service = request.args.get("service", "pppoe")
    users = mikrotik.list_users(service)
    subs = database.list_subscriptions()
    for u in users:
        info = billing.enrich(subs.get(u["name"]))
        u["expires_at"] = info["expires_at"] if info else ""
        u["days_left"] = info["days_left"] if info else None
        u["expired"] = info["expired"] if info else False
        u["isolated"] = info["isolated"] if info else False
    return ok(users)


@app.post("/api/users")
def api_create_user():
    data = request.get_json(force=True, silent=True) or {}
    name = (data.get("name") or "").strip()
    password = (data.get("password") or "").strip()
    if not name:
        return fail("Nama user wajib diisi.")
    if not password:
        return fail("Password wajib diisi.")
    profile = data.get("profile") or "5/2"
    service = data.get("service") or "pppoe"
    comment = data.get("comment") or ""
    remote = data.get("remote_address") or ""
    new_id = mikrotik.create_user(
        name, password, profile=profile, service=service,
        comment=comment, remote_address=remote,
    )
    return ok({"id": new_id}, "User berhasil dibuat.")


@app.put("/api/users/<user_id>")
def api_update_user(user_id):
    data = request.get_json(force=True, silent=True) or {}
    fields = {
        "name": data.get("name"),
        "profile": data.get("profile"),
        "service": data.get("service"),
        "comment": data.get("comment"),
        "remote-address": data.get("remote_address"),
    }
    mikrotik.update_user(user_id, **fields)
    return ok(message="Perubahan tersimpan.")


@app.delete("/api/users/<user_id>")
def api_delete_user(user_id):
    try:
        user = mikrotik.get_user(user_id)
        database.delete_subscription(user["name"])
    except Exception:  # noqa: BLE001
        pass
    mikrotik.delete_user(user_id)
    return ok(message="User dihapus.")


@app.post("/api/users/<user_id>/enable")
def api_enable_user(user_id):
    mikrotik.set_user_enabled(user_id, True)
    return ok(message="User diaktifkan.")


@app.post("/api/users/<user_id>/disable")
def api_disable_user(user_id):
    mikrotik.set_user_enabled(user_id, False)
    return ok(message="User dinonaktifkan.")


@app.post("/api/users/<user_id>/reset-password")
def api_reset_password(user_id):
    data = request.get_json(force=True, silent=True) or {}
    password = (data.get("password") or "").strip()
    if not password:
        return fail("Password baru wajib diisi.")
    mikrotik.reset_password(user_id, password)
    return ok(message="Password berhasil direset.")


# ---------- API: sessions ----------
@app.get("/api/sessions")
def api_list_sessions():
    return ok(mikrotik.list_active_sessions())


@app.post("/api/sessions/<session_id>/kick")
def api_kick_session(session_id):
    mikrotik.kick_session(session_id)
    return ok(message="Sesi diputuskan.")


# ---------- API: profiles ----------
@app.get("/api/profiles")
def api_list_profiles():
    return ok(mikrotik.list_profiles())


# ---------- API: masa aktif (billing) ----------
def _isolir_profile():
    return os.environ.get("ISOLIR_PROFILE", "ISOLIR")


def _sync_now():
    try:
        billing.run_expiry_check()
    except Exception as exc:  # noqa: BLE001
        print(f"[billing] sinkron gagal: {exc}")


@app.get("/api/subscriptions")
def api_list_subscriptions():
    subs = database.list_subscriptions()
    return ok([billing.enrich(s) for s in subs.values()])


@app.post("/api/subscriptions/<name>")
def api_set_subscription(name):
    data = request.get_json(force=True, silent=True) or {}
    expires_at = (data.get("expires_at") or "").strip()
    if not billing.parse_expiry(expires_at):
        return fail("Tanggal tidak valid (format YYYY-MM-DD).")
    secret = mikrotik.get_secret(name)
    if not secret:
        return fail(f"User '{name}' tidak ditemukan di router.", 404)
    existing = database.get_subscription(name)
    original = None
    if not existing or not existing.get("original_profile"):
        if secret["profile"] and secret["profile"] != _isolir_profile():
            original = secret["profile"]
    database.upsert_subscription(name, expires_at, original_profile=original)
    _sync_now()
    return ok(message="Masa aktif disimpan.")


@app.post("/api/subscriptions/<name>/extend")
def api_extend_subscription(name):
    data = request.get_json(force=True, silent=True) or {}
    try:
        days = int(data.get("days", 30))
    except (TypeError, ValueError):
        return fail("Jumlah hari tidak valid.")
    if days <= 0:
        return fail("Jumlah hari harus lebih dari 0.")
    secret = mikrotik.get_secret(name)
    if not secret:
        return fail(f"User '{name}' tidak ditemukan di router.", 404)
    sub = database.get_subscription(name)
    base = date.today()
    if sub:
        d = billing.parse_expiry(sub["expires_at"])
        if d and d > base:
            base = d
    new_expiry = (base + timedelta(days=days)).isoformat()
    original = None
    if not sub or not sub.get("original_profile"):
        if secret["profile"] and secret["profile"] != _isolir_profile():
            original = secret["profile"]
    database.upsert_subscription(name, new_expiry, original_profile=original)
    _sync_now()
    return ok({"expires_at": new_expiry}, f"Masa aktif diperpanjang {days} hari.")


@app.delete("/api/subscriptions/<name>")
def api_delete_subscription(name):
    sub = database.get_subscription(name)
    if sub and sub.get("isolated"):
        secret = mikrotik.get_secret(name)
        if secret:
            action = os.environ.get("EXPIRY_ACTION", "isolir").lower()
            if action == "disable":
                mikrotik.set_user_enabled(secret["id"], True)
            elif sub.get("original_profile"):
                mikrotik.set_secret_profile(secret["id"], sub["original_profile"])
    database.delete_subscription(name)
    return ok(message="Masa aktif dihapus.")


@app.post("/api/expiry/run")
def api_run_expiry():
    changed = billing.run_expiry_check()
    return ok({"changed": changed}, f"{changed} user diperbarui.")


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, debug=False)