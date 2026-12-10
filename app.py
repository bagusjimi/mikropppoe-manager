"""Aplikasi web manajemen user PPPoE MikroTik."""
import os
import traceback

from flask import Flask, jsonify, render_template, request

import mikrotik
from mikrotik import MikroTikError

app = Flask(__name__)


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
    return ok(mikrotik.get_dashboard())


# ---------- API: users ----------
@app.get("/api/users")
def api_list_users():
    service = request.args.get("service", "pppoe")
    return ok(mikrotik.list_users(service))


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


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, debug=False)