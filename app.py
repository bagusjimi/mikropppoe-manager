"""Aplikasi web manajemen user PPPoE MikroTik (kontroler tipis ala Mikhmon)."""
import os
import re
import sys
import traceback
from datetime import datetime

from flask import Flask, jsonify, redirect, render_template, request, url_for

import config
import hotspot
import masa_aktif
import mikrotik
from mikrotik import MikroTikError

BASE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
app = Flask(
    __name__,
    template_folder=os.path.join(BASE_DIR, "templates"),
    static_folder=os.path.join(BASE_DIR, "static"),
)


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


@app.before_request
def require_setup():
    # Selama konfigurasi router belum diisi, paksa ke halaman setup.
    if request.path.startswith("/static") or request.path == "/setup":
        return None
    if not config.is_setup_complete():
        return redirect(url_for("setup_page"))


@app.get("/setup")
def setup_page():
    return render_template("setup.html", cfg=config.get_router_config(), error="")


@app.post("/setup")
def setup_save():
    data = request.get_json(force=True, silent=True) or request.form
    host = (data.get("host") or data.get("ROUTER_HOST") or "").strip()
    try:
        port = int((data.get("port") or data.get("ROUTER_API_PORT") or "8728"))
        if not 1 <= port <= 65535:
            raise ValueError
    except (TypeError, ValueError):
        port = 0
    username = (data.get("username") or data.get("ROUTER_USER") or "").strip()
    password = data.get("password") or data.get("ROUTER_PASSWORD") or ""

    cfg = config.get_router_config()
    if host:
        cfg["host"] = host
    if port:
        cfg["port"] = port
    if username:
        cfg["username"] = username

    if not host or not username:
        return (
            render_template("setup.html", cfg=cfg, error="Alamat router dan username wajib diisi."),
            200,
        )
    if not 1 <= port <= 65535:
        return render_template("setup.html", cfg=cfg, error="Port harus angka antara 1–65535."), 200

    ok, message = mikrotik.test_connection(host, port, username, password)
    if not ok:
        return render_template("setup.html", cfg=cfg, error=message), 200

    config.save_env_config(host, port, username, password)
    return redirect(url_for("dashboard_page"))


@app.get("/users")
def users_page():
    return render_template("users.html")


@app.get("/sessions")
def sessions_page():
    return render_template("sessions.html")


@app.get("/profiles")
def profiles_page():
    return render_template("profiles.html")


@app.get("/hotspot")
def hotspot_page():
    return render_template("hotspot.html")


# ---------- API: dashboard ----------
@app.get("/api/dashboard")
def api_dashboard():
    data = mikrotik.get_dashboard()
    users = mikrotik.list_users(service=None)
    stats = [masa_aktif.status(u) for u in users]
    tracked = [s for s in stats if s["expires_at"]]
    data["tracked_subscriptions"] = len(tracked)
    data["expired_subscriptions"] = sum(1 for s in tracked if s["expired"])
    data["expiring_soon"] = sum(
        1 for s in tracked if s["days_left"] is not None and 0 <= s["days_left"] <= 3
    )
    data["isolated_users"] = sum(1 for s in stats if s["isolated"])

    # Ringkasan Hotspot (aman bila router tidak punya hotspot -> data kosong).
    try:
        data["hotspot"] = hotspot.get_dashboard()
        h_stats = [hotspot.status(u) for u in hotspot.list_users()]
        h_tracked = [s for s in h_stats if s["expires_at"]]
        data["hotspot"]["tracked_subscriptions"] = len(h_tracked)
        data["hotspot"]["expired_subscriptions"] = sum(1 for s in h_tracked if s["expired"])
        data["hotspot"]["isolated_users"] = sum(1 for s in h_stats if s["isolated"])
    except Exception:  # noqa: BLE001
        data["hotspot"] = {
            "total_users": 0,
            "enabled_users": 0,
            "disabled_users": 0,
            "active_sessions": 0,
            "tracked_subscriptions": 0,
            "expired_subscriptions": 0,
            "isolated_users": 0,
        }
    return ok(data)


# ---------- API: users ----------
@app.get("/api/users")
def api_list_users():
    service = request.args.get("service", "pppoe")
    users = mikrotik.list_users(service)
    for u in users:
        info = masa_aktif.status(u)
        u["expires_at"] = info["expires_at"]
        u["days_left"] = info["days_left"]
        u["expired"] = info["expired"]
        u["isolated"] = info["isolated"]
        u["original_profile"] = info["original_profile"]
        u["comment"] = info["note"]  # tampilkan catatan bersih (tanpa tag expire=)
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
    # Jangan menghapus tag expire= saat admin mengedit "Keterangan".
    if fields.get("comment") is not None:
        try:
            existing = mikrotik.get_user(user_id)
            exp = masa_aktif.parse_expires(existing["comment"])
            if exp:
                fields["comment"] = masa_aktif.build_comment(fields["comment"], exp)
        except Exception:  # noqa: BLE001
            pass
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


def _profile_fields(data):
    fields = {}
    if "rate_limit" in data:
        rate = (data.get("rate_limit") or "").strip()
        if rate and not ISOLIR_RATE_RE.match(rate):
            raise ValueError("Format rate-limit tidak valid. Contoh: 5M/5M atau 1M/1M.")
        fields["rate-limit"] = rate
    if "local_address" in data:
        fields["local-address"] = (data.get("local_address") or "").strip()
    if "remote_address" in data:
        fields["remote-address"] = (data.get("remote_address") or "").strip()
    if "comment" in data:
        fields["comment"] = (data.get("comment") or "").strip()
    return fields


@app.post("/api/profiles")
def api_create_profile():
    data = request.get_json(force=True, silent=True) or {}
    name = (data.get("name") or "").strip()
    if not name:
        return fail("Nama profile wajib diisi.")
    try:
        fields = _profile_fields(data)
    except ValueError as e:
        return fail(str(e))
    try:
        mikrotik.create_profile(
            name,
            rate_limit=fields.get("rate-limit", ""),
            local_address=fields.get("local-address", ""),
            remote_address=fields.get("remote-address", ""),
            comment=fields.get("comment", ""),
        )
    except mikrotik.MikroTikError as e:
        return fail(str(e))
    return ok(message=f"Profile '{name}' dibuat.")


@app.put("/api/profiles")
def api_update_profile():
    data = request.get_json(force=True, silent=True) or {}
    name = (data.get("name") or "").strip()
    if not name:
        return fail("Nama profile wajib diisi.")
    try:
        fields = _profile_fields(data)
    except ValueError as e:
        return fail(str(e))
    try:
        mikrotik.update_profile(name, fields)
    except mikrotik.MikroTikError as e:
        return fail(str(e))
    return ok(message=f"Profile '{name}' disimpan.")


@app.delete("/api/profiles")
def api_delete_profile():
    name = (request.args.get("name") or "").strip()
    if not name:
        return fail("Nama profile wajib diisi.")
    if name == masa_aktif.ISOLIR_PROFILE:
        return fail("Profile ISOLIR dipakai untuk penanganan jatuh tempo, tidak bisa dihapus.")
    try:
        mikrotik.delete_profile(name)
    except mikrotik.MikroTikError as e:
        return fail(str(e))
    return ok(message=f"Profile '{name}' dihapus.")


# ---------- API: masa aktif (ditulis ke comment router; ditagakkan oleh agent di router) ----------
@app.get("/api/subscriptions")
def api_list_subscriptions():
    users = mikrotik.list_users(service=None)
    out = []
    for u in users:
        info = masa_aktif.status(u)
        if info["expires_at"]:
            info["user_name"] = u["name"]
            info["profile"] = u["profile"]
            out.append(info)
    return ok(out)


@app.post("/api/subscriptions/<name>")
def api_set_subscription(name):
    data = request.get_json(force=True, silent=True) or {}
    expires_at = (data.get("expires_at") or "").strip()
    try:
        exp = datetime.strptime(expires_at[:10], "%Y-%m-%d").date()
    except ValueError:
        return fail("Tanggal tidak valid (format YYYY-MM-DD).")
    note = data.get("note") if "note" in data else None
    info = masa_aktif.set_expiry(name, exp, note=note)
    return ok(info, "Masa aktif disimpan (expire= ditulis ke router).")


@app.post("/api/subscriptions/<name>/extend")
def api_extend_subscription(name):
    data = request.get_json(force=True, silent=True) or {}
    try:
        days = int(data.get("days", 30))
    except (TypeError, ValueError):
        return fail("Jumlah hari tidak valid.")
    if days <= 0:
        return fail("Jumlah hari harus lebih dari 0.")
    info = masa_aktif.extend(name, days)
    return ok(info, f"Masa aktif diperpanjang {days} hari.")


@app.delete("/api/subscriptions/<name>")
def api_delete_subscription(name):
    masa_aktif.remove_expiry(name)
    return ok(message="Masa aktif dihapus.")


# ---------- API: agent expiry di router (gaya Mikhmon) ----------
@app.get("/api/agent/status")
def api_agent_status():
    return ok(mikrotik.get_expiry_agent())


@app.post("/api/agent/install")
def api_agent_install():
    data = request.get_json(force=True, silent=True) or {}
    interval = (data.get("interval") or os.environ.get("EXPIRY_INTERVAL", "10m")).strip()
    res = mikrotik.install_expiry_agent(interval=interval)
    return ok(res, "Script + scheduler isolir dipasang/diperbarui di router.")


@app.post("/api/agent/run")
def api_agent_run():
    mikrotik.run_expiry_agent()
    return ok(message="Script cek masa aktif dijalankan di router.")


# ---------- API: profile ISOLIR (pembatasan saat jatuh tempo) ----------
ISOLIR_RATE_RE = re.compile(r"^(\d+[kKmMgG]?)(/\d+[kKmMgG]?)?$")


@app.get("/api/isolir/profile")
def api_isolir_profile():
    name = masa_aktif.ISOLIR_PROFILE
    p = mikrotik.get_profile(name)
    if not p:
        return ok({"exists": False, "name": name, "rate_limit": "",
                   "remote_address": "", "local_address": ""})
    return ok({
        "exists": True,
        "name": name,
        "rate_limit": p["rate_limit"] or "",
        "remote_address": p["remote_address"] or "",
        "local_address": p["local_address"] or "",
    })


@app.post("/api/isolir/profile")
def api_set_isolir_profile():
    data = request.get_json(force=True, silent=True) or {}
    name = masa_aktif.ISOLIR_PROFILE
    fields = {}
    if "rate_limit" in data:
        rate = (data.get("rate_limit") or "").strip()
        if rate and not ISOLIR_RATE_RE.match(rate):
            return fail("Format rate-limit tidak valid. Contoh: 64k/64k atau 128k.")
        fields["rate-limit"] = rate
    if "remote_address" in data:
        fields["remote-address"] = (data.get("remote_address") or "").strip()
    if "local_address" in data:
        fields["local-address"] = (data.get("local_address") or "").strip()
    mikrotik.update_profile(name, fields)
    return ok(message=f"Pengaturan profil {name} disimpan.")


# ---------- API: Hotspot ----------
@app.get("/api/hotspot/users")
def api_hotspot_list_users():
    users = hotspot.list_users()
    for u in users:
        info = hotspot.status(u)
        u["expires_at"] = info["expires_at"]
        u["days_left"] = info["days_left"]
        u["expired"] = info["expired"]
        u["isolated"] = info["isolated"]
        u["comment"] = info["note"]
    return ok(users)


@app.post("/api/hotspot/users")
def api_hotspot_create_user():
    data = request.get_json(force=True, silent=True) or {}
    name = (data.get("name") or "").strip()
    password = (data.get("password") or "").strip()
    if not name:
        return fail("Nama user hotspot wajib diisi.")
    if not password:
        return fail("Password wajib diisi.")
    new_id = hotspot.create_user(
        name,
        password,
        profile=data.get("profile") or "default",
        comment=data.get("comment") or "",
        limit_uptime=(data.get("limit_uptime") or "").strip(),
        limit_bytes_total=(data.get("limit_bytes_total") or "").strip(),
    )
    return ok({"id": new_id}, "User hotspot berhasil dibuat.")


@app.put("/api/hotspot/users/<user_id>")
def api_hotspot_update_user(user_id):
    data = request.get_json(force=True, silent=True) or {}
    fields = {
        "name": data.get("name"),
        "profile": data.get("profile"),
        "comment": data.get("comment"),
        "limit-uptime": data.get("limit_uptime"),
        "limit-bytes-total": data.get("limit_bytes_total"),
    }
    # Jangan menghapus tag expire= saat admin mengedit "Keterangan".
    if fields.get("comment") is not None:
        try:
            existing = hotspot.get_user(user_id)
            exp = masa_aktif.parse_expires(existing["comment"])
            if exp:
                fields["comment"] = masa_aktif.build_comment(fields["comment"], exp)
        except Exception:  # noqa: BLE001
            pass
    hotspot.update_user(user_id, **fields)
    return ok(message="Perubahan tersimpan.")


@app.delete("/api/hotspot/users/<user_id>")
def api_hotspot_delete_user(user_id):
    hotspot.delete_user(user_id)
    return ok(message="User hotspot dihapus.")


@app.post("/api/hotspot/users/<user_id>/enable")
def api_hotspot_enable_user(user_id):
    hotspot.set_user_enabled(user_id, True)
    return ok(message="User hotspot diaktifkan.")


@app.post("/api/hotspot/users/<user_id>/disable")
def api_hotspot_disable_user(user_id):
    hotspot.set_user_enabled(user_id, False)
    return ok(message="User hotspot dinonaktifkan.")


@app.post("/api/hotspot/users/<user_id>/reset-password")
def api_hotspot_reset_password(user_id):
    data = request.get_json(force=True, silent=True) or {}
    password = (data.get("password") or "").strip()
    if not password:
        return fail("Password baru wajib diisi.")
    hotspot.reset_password(user_id, password)
    return ok(message="Password berhasil direset.")


@app.get("/api/hotspot/profiles")
def api_hotspot_profiles():
    return ok(hotspot.list_profiles())


@app.get("/api/hotspot/sessions")
def api_hotspot_sessions():
    return ok(hotspot.list_sessions())


@app.post("/api/hotspot/sessions/<session_id>/kick")
def api_hotspot_kick_session(session_id):
    hotspot.kick_session(session_id)
    return ok(message="Sesi hotspot diputuskan.")


@app.get("/api/hotspot/subscriptions")
def api_hotspot_subscriptions():
    out = []
    for u in hotspot.list_users():
        info = hotspot.status(u)
        if info["expires_at"]:
            info["user_name"] = u["name"]
            out.append(info)
    return ok(out)


@app.post("/api/hotspot/subscriptions/<name>")
def api_hotspot_set_subscription(name):
    data = request.get_json(force=True, silent=True) or {}
    expires_at = (data.get("expires_at") or "").strip()
    try:
        exp = datetime.strptime(expires_at[:10], "%Y-%m-%d").date()
    except ValueError:
        return fail("Tanggal tidak valid (format YYYY-MM-DD).")
    note = data.get("note") if "note" in data else None
    return ok(hotspot.set_expiry(name, exp, note=note), "Masa aktif hotspot disimpan.")


@app.post("/api/hotspot/subscriptions/<name>/extend")
def api_hotspot_extend_subscription(name):
    data = request.get_json(force=True, silent=True) or {}
    try:
        days = int(data.get("days", 30))
    except (TypeError, ValueError):
        return fail("Jumlah hari tidak valid.")
    if days <= 0:
        return fail("Jumlah hari harus lebih dari 0.")
    return ok(hotspot.extend(name, days), f"Masa aktif hotspot diperpanjang {days} hari.")


@app.delete("/api/hotspot/subscriptions/<name>")
def api_hotspot_delete_subscription(name):
    hotspot.remove_expiry(name)
    return ok(message="Masa aktif hotspot dihapus.")


@app.get("/api/hotspot/agent/status")
def api_hotspot_agent_status():
    return ok(hotspot.get_expiry_agent())


@app.post("/api/hotspot/agent/install")
def api_hotspot_agent_install():
    data = request.get_json(force=True, silent=True) or {}
    interval = (data.get("interval") or os.environ.get("EXPIRY_INTERVAL", "10m")).strip()
    res = hotspot.install_expiry_agent(interval=interval)
    return ok(res, "Script + scheduler isolir hotspot dipasang/diperbarui di router.")


@app.post("/api/hotspot/agent/run")
def api_hotspot_agent_run():
    hotspot.run_expiry_agent()
    return ok(message="Script cek masa aktif hotspot dijalankan di router.")


def run_server():
    port = int(os.environ.get("PORT", "5000"))
    if os.environ.get("OPEN_BROWSER", "0") == "1":
        import threading
        import webbrowser

        threading.Timer(1.5, lambda: webbrowser.open(f"http://localhost:{port}/")).start()
    app.run(host="0.0.0.0", port=port, debug=False)


if __name__ == "__main__":
    run_server()