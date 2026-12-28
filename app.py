"""Aplikasi web manajemen user PPPoE MikroTik (kontroler tipis ala Mikhmon)."""
import os
import re
import sys
import traceback
from datetime import datetime, timedelta

from flask import Flask, Response, g, jsonify, redirect, render_template, request, session, url_for

import config
import history
import hotspot
import masa_aktif
import mikrotik
import network
import voucher
from mikrotik import MikroTikError

BASE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
app = Flask(
    __name__,
    template_folder=os.path.join(BASE_DIR, "templates"),
    static_folder=os.path.join(BASE_DIR, "static"),
)
app.secret_key = config.secret_key()
app.permanent_session_lifetime = timedelta(hours=12)


def ok(data=None, message=None):
    payload = {"ok": True}
    if data is not None:
        payload["data"] = data
    if message:
        payload["message"] = message
    return jsonify(payload)


def fail(error, status=400):
    return jsonify({"ok": False, "error": str(error)}), status


def audit_target(service, user_id=None, name=None):
    """Resolve the display name before editing or deleting; never persist raw account."""
    try:
        if user_id is not None:
            account = (hotspot if service == "hotspot" else mikrotik).get_user(user_id)
            return history.customer_label(account.get("name"), account, service)
        if service == "hotspot":
            account = hotspot.get_user_by_name(name)
            return history.customer_label(name, account, service)
        return history.customer_label(name)
    except Exception:
        # Audit lookup alone must not alter existing customer operations.
        return f"ID {user_id}" if user_id is not None else history.customer_label(name, None, service)


def audit_ok(service, customer, action, data=None, message=None, detail=""):
    """Record confirmed mutations only. An audit failure must not encourage retrying
    an already-successful router mutation (e.g. voucher batch)."""
    try:
        if g.get("history_scope") != history.scope():
            raise RuntimeError("Router berubah di tengah operasi")
        history.record_change(g.history_scope, service, customer, action,
                              session.get("username", ""), detail)
    except Exception:
        app.logger.warning("Perubahan akun berhasil tetapi riwayat lokal gagal dicatat")
        message = (message or "Perubahan berhasil.") + " Peringatan: riwayat lokal gagal dicatat."
    return ok(data, message)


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
def require_login_and_setup():
    path = request.path
    if path.startswith("/static") or path == "/login":
        return None
    if not session.get("logged_in"):
        if path.startswith("/api/"):
            return fail("Silakan login terlebih dahulu.", 401)
        return redirect(url_for("login_page", next=path))
    # Selama konfigurasi router belum diisi, paksa ke halaman setup.
    if path == "/setup":
        return None
    if not config.is_setup_complete():
        return redirect(url_for("setup_page"))
    g.history_scope = history.scope()


@app.get("/vouchers")
def vouchers_page():
    return render_template("vouchers.html")


@app.get("/vouchers/print")
def vouchers_print_page():
    return render_template("voucher_print.html")


@app.get("/api/voucher/router")
def api_voucher_router():
    rows = []
    for user in hotspot.list_users():
        name = user.get("name", "")
        if name in ("default", "default-trial") or name.startswith("T-"):
            continue
        rows.append({"name": name, "profile": user.get("profile", ""),
                     "marked": hotspot.VOUCHER_MARK in user.get("comment", ""),
                     "disabled": user.get("disabled", False), "online": user.get("online", False),
                     "uptime": user.get("uptime", ""), "limit_uptime": user.get("limit_uptime", "")})
    return ok(rows)


@app.post("/api/voucher/generate")
def api_voucher_generate():
    data = request.get_json(force=True, silent=True) or {}
    warning = ""
    uncertain = None
    unattempted = 0
    try:
        made = voucher.generate(
            count=data.get("count", 10),
            length=data.get("length", 6),
            prefix=data.get("prefix", ""),
            profile=data.get("profile", "default"),
            validity_days=data.get("validity_days", 0),
            price=data.get("price", 0),
            note=data.get("note", ""),
        )
    except ValueError as exc:
        return fail(str(exc))
    except voucher.BatchInterrupted as exc:
        made, uncertain, unattempted = exc.made, exc.uncertain, exc.unattempted
        warning = (
            f"Proses terhenti. Periksa kode {uncertain} di router sebelum membuat ulang. "
            f"{unattempted} voucher belum diproses."
        )
        if not made:
            return fail(warning, 502)
    try:
        hotspot.install_expiry_agent()
        agent_installed, agent_note = True, " Agent pembersih voucher terpasang di router."
    except Exception as exc:  # noqa: BLE001
        agent_installed = False
        agent_note = f" Peringatan: agent hotspot gagal dipasang ({exc})."
    return audit_ok(
        "hotspot", "Batch voucher", "buat_voucher",
        {"vouchers": made, "count": len(made), "agent_installed": agent_installed,
         "partial": bool(uncertain), "uncertain_code": uncertain,
         "unattempted": unattempted, "warning": warning},
        f"{len(made)} voucher berhasil dibuat. {warning}" + agent_note,
        detail=f"{len(made)} voucher terkonfirmasi" + (" (batch sebagian)" if uncertain else ""),
    )


@app.route("/login", methods=["GET", "POST"])
def login_page():
    if session.get("logged_in"):
        return redirect(url_for("dashboard_page"))
    error = ""
    username = ""
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        if config.verify_app_login(username, password):
            session.clear()
            session["logged_in"] = True
            session["username"] = username
            session.permanent = True
            nxt = request.args.get("next") or request.form.get("next") or ""
            if not nxt.startswith("/") or nxt.startswith("//"):
                nxt = url_for("dashboard_page")
            return redirect(nxt)
        error = "Username atau password salah."
    nxt = request.args.get("next") or request.form.get("next") or ""
    return render_template(
        "login.html",
        error=error,
        username=username,
        next=nxt,
        default_creds=config.app_auth_is_default(),
    )


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("login_page"))


HOTSPOT_TEMPLATE_PATH = os.path.join(BASE_DIR, "hotspot_template", "login.html")


def _hotspot_template_raw():
    with open(HOTSPOT_TEMPLATE_PATH, encoding="utf-8") as f:
        return f.read()


def _hotspot_template_preview(raw):
    return (
        raw.replace("$(if trial == 'yes')", "")
        .replace("$(endif)", "")
        .replace("$(link-orig-esc)", "")
        .replace("$(mac-esc)", "preview")
        .replace("$(link-login-only)", "#")
        .replace("$(link-orig)", "/")
        .replace("$(username)", "")
        .replace("$(error)", "")
    )


@app.get("/hotspot-template")
def hotspot_template_page():
    return render_template(
        "hotspot_template.html",
        preview=_hotspot_template_preview(_hotspot_template_raw()),
    )


@app.get("/hotspot-template/download")
def hotspot_template_download():
    raw = _hotspot_template_raw()
    return Response(
        raw,
        mimetype="text/html; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="login.html"'},
    )


@app.get("/api/hotspot/trial")
def hotspot_trial_get():
    name = request.args.get("server", "").strip()
    if not name:
        return fail("Pilih server Hotspot.")
    return ok(network.get_hotspot_trial(name))


@app.post("/api/hotspot/trial")
def hotspot_trial_set():
    data = request.get_json(silent=True) or {}
    if not isinstance(data.get("enabled"), bool):
        return fail("Status trial tidak valid.")
    profile = network.set_hotspot_trial(str(data.get("server", "")).strip(), data["enabled"],
        str(data.get("limit", "")).strip(), str(data.get("reset", "")).strip(),
        str(data.get("user_profile", "")).strip())
    return ok(message="Pengaturan trial tersimpan pada profil server " + profile)


@app.post("/api/hotspot-template/install")
def hotspot_template_install():
    data = request.form if request.mimetype == "multipart/form-data" else (request.get_json(silent=True) or {})
    name = str(data.get("server") or "").strip()
    if not name:
        return fail("Pilih server Hotspot.")
    try:
        port = int(data.get("ftp_port", 21))
        if not 1 <= port <= 65535:
            raise ValueError
    except (ValueError, TypeError):
        return fail("Port FTP harus antara 1 dan 65535.")
    upload = request.files.get("login_file")
    content = None
    if upload and upload.filename:
        if not upload.filename.lower().endswith((".html", ".htm")):
            return fail("Pilih file HTML.")
        content = upload.stream.read(1024 * 1024 + 1)
        if not content or len(content) > 1024 * 1024:
            return fail("File HTML harus berisi data dan maksimal 1 MB.")
    return ok(message=network.install_hotspot_login(name, port, content))


@app.post("/api/account/password")
def api_account_password():
    data = request.get_json(force=True, silent=True) or {}
    old_password = data.get("old_password") or ""
    new_password = data.get("new_password") or ""
    if not config.verify_app_login(session.get("username", ""), old_password):
        return fail("Password lama salah.")
    if len(new_password) < 4:
        return fail("Password baru minimal 4 karakter.")
    if new_password == old_password:
        return fail("Password baru harus berbeda dari password lama.")
    config.set_app_credentials(session.get("username") or config.app_username(), new_password)
    return ok(message="Password aplikasi berhasil diganti. Gunakan password baru saat login berikutnya.")


@app.get("/setup")
def setup_page():
    return render_template(
        "setup.html", cfg=config.get_router_config(), error="", demo=config.demo_mode()
    )


@app.context_processor
def inject_demo_mode():
    return {"demo_mode": config.demo_mode(), "current_user": session.get("username", "")}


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

    want_demo = str(data.get("demo") or "").strip().lower() in ("1", "on", "true", "yes")
    if want_demo:
        config.set_demo_mode(True)
        return redirect(url_for("dashboard_page"))
    config.set_demo_mode(False)

    cfg = config.get_router_config()
    if host:
        cfg["host"] = host
    if port:
        cfg["port"] = port
    if username:
        cfg["username"] = username

    if not host or not username:
        return (
            render_template(
                "setup.html",
                cfg=cfg,
                error="Alamat router dan username wajib diisi.",
                demo=False,
            ),
            200,
        )
    if not 1 <= port <= 65535:
        return (
            render_template(
                "setup.html",
                cfg=cfg,
                error="Port harus angka antara 1–65535.",
                demo=False,
            ),
            200,
        )

    ok, message = mikrotik.test_connection(host, port, username, password)
    if not ok:
        return render_template("setup.html", cfg=cfg, error=message, demo=False), 200

    config.save_env_config(host, port, username, password)
    return redirect(url_for("dashboard_page"))


@app.get("/users")
def users_page():
    return render_template("users.html")


@app.get("/sessions")
def sessions_page():
    return render_template("sessions.html")


@app.get("/history")
def history_page():
    return render_template("history.html")


@app.get("/api/history")
def api_customer_history():
    try:
        data = history.read_history(
            g.history_scope, request.args.get("kind", "sessions"),
            request.args.get("service", ""), request.args.get("q", ""),
            int(request.args.get("days", 30)), int(request.args.get("page", 1)),
        )
    except ValueError:
        return fail("Filter riwayat tidak valid.")
    except Exception:
        return fail("Riwayat lokal belum dapat dibaca.", 503)
    response = ok(data)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/profiles")
def profiles_page():
    return render_template("profiles.html")


@app.get("/hotspot")
def hotspot_page():
    return render_template("hotspot.html")


@app.get("/network")
def network_page():
    return render_template("network.html")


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
    return audit_ok("pppoe", history.customer_label(name, {**data, "password": password}), "buat_akun",
                    {"id": new_id}, "User berhasil dibuat.")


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
    if fields["comment"] is not None:
        old = mikrotik.get_user(user_id)["comment"]
        fields["comment"] = masa_aktif.rewrite_comment(
            old, fields["comment"], masa_aktif.parse_expires(old)
        )
    customer = audit_target("pppoe", user_id=user_id)
    mikrotik.update_user(user_id, **fields)
    return audit_ok("pppoe", customer, "ubah_akun", message="Perubahan tersimpan.",
                    detail=", ".join(key for key, value in fields.items() if value is not None))


@app.delete("/api/users/<user_id>")
def api_delete_user(user_id):
    customer = audit_target("pppoe", user_id=user_id)
    mikrotik.delete_user(user_id)
    return audit_ok("pppoe", customer, "hapus_akun", message="User dihapus.")


@app.post("/api/users/<user_id>/enable")
def api_enable_user(user_id):
    customer = audit_target("pppoe", user_id=user_id)
    mikrotik.set_user_enabled(user_id, True)
    return audit_ok("pppoe", customer, "aktifkan", message="User diaktifkan.")


@app.post("/api/users/<user_id>/disable")
def api_disable_user(user_id):
    customer = audit_target("pppoe", user_id=user_id)
    mikrotik.set_user_enabled(user_id, False)
    return audit_ok("pppoe", customer, "nonaktifkan", message="User dinonaktifkan.")


@app.post("/api/users/<user_id>/reset-password")
def api_reset_password(user_id):
    data = request.get_json(force=True, silent=True) or {}
    password = (data.get("password") or "").strip()
    if not password:
        return fail("Password baru wajib diisi.")
    customer = audit_target("pppoe", user_id=user_id)
    mikrotik.reset_password(user_id, password)
    return audit_ok("pppoe", customer, "reset_password", message="Password berhasil direset.")


# ---------- API: sessions ----------
@app.get("/api/sessions")
def api_list_sessions():
    return ok(mikrotik.list_active_sessions())


@app.post("/api/sessions/<session_id>/kick")
def api_kick_session(session_id):
    mikrotik.kick_session(session_id)
    return audit_ok("pppoe", f"ID sesi {session_id}", "putus_sesi", message="Sesi diputuskan.")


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
    customer = audit_target("pppoe", name=name)
    info = masa_aktif.set_expiry(name, exp, note=note)
    return audit_ok("pppoe", customer, "set_masa_aktif", info,
                    "Masa aktif disimpan (expire= ditulis ke router).", detail=exp.isoformat())


@app.post("/api/subscriptions/<name>/extend")
def api_extend_subscription(name):
    data = request.get_json(force=True, silent=True) or {}
    try:
        days = int(data.get("days", 30))
    except (TypeError, ValueError):
        return fail("Jumlah hari tidak valid.")
    if days <= 0:
        return fail("Jumlah hari harus lebih dari 0.")
    customer = audit_target("pppoe", name=name)
    info = masa_aktif.extend(name, days)
    return audit_ok("pppoe", customer, "perpanjang", info,
                    f"Masa aktif diperpanjang {days} hari.", detail=f"{days} hari")


@app.delete("/api/subscriptions/<name>")
def api_delete_subscription(name):
    customer = audit_target("pppoe", name=name)
    masa_aktif.remove_expiry(name)
    return audit_ok("pppoe", customer, "hapus_masa_aktif", message="Masa aktif dihapus.")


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
    return audit_ok("hotspot", history.customer_label(name, {**data, "password": password}, "hotspot"), "buat_akun",
                    {"id": new_id}, "User hotspot berhasil dibuat.")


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
    if fields["comment"] is not None:
        old = hotspot.get_user(user_id)["comment"]
        fields["comment"] = masa_aktif.rewrite_comment(
            old, fields["comment"], masa_aktif.parse_expires(old)
        )
    customer = audit_target("hotspot", user_id=user_id)
    hotspot.update_user(user_id, **fields)
    return audit_ok("hotspot", customer, "ubah_akun", message="Perubahan tersimpan.",
                    detail=", ".join(key for key, value in fields.items() if value is not None))


@app.delete("/api/hotspot/users/<user_id>")
def api_hotspot_delete_user(user_id):
    customer = audit_target("hotspot", user_id=user_id)
    hotspot.delete_user(user_id)
    return audit_ok("hotspot", customer, "hapus_akun", message="User hotspot dihapus.")


@app.post("/api/hotspot/users/<user_id>/enable")
def api_hotspot_enable_user(user_id):
    customer = audit_target("hotspot", user_id=user_id)
    hotspot.set_user_enabled(user_id, True)
    return audit_ok("hotspot", customer, "aktifkan", message="User hotspot diaktifkan.")


@app.post("/api/hotspot/users/<user_id>/disable")
def api_hotspot_disable_user(user_id):
    customer = audit_target("hotspot", user_id=user_id)
    hotspot.set_user_enabled(user_id, False)
    return audit_ok("hotspot", customer, "nonaktifkan", message="User hotspot dinonaktifkan.")


@app.post("/api/hotspot/users/<user_id>/reset-password")
def api_hotspot_reset_password(user_id):
    data = request.get_json(force=True, silent=True) or {}
    password = (data.get("password") or "").strip()
    if not password:
        return fail("Password baru wajib diisi.")
    customer = audit_target("hotspot", user_id=user_id)
    hotspot.reset_password(user_id, password)
    return audit_ok("hotspot", customer, "reset_password", message="Password berhasil direset.")


@app.get("/api/hotspot/profiles")
def api_hotspot_profiles():
    return ok(hotspot.list_profiles())


@app.get("/api/hotspot/sessions")
def api_hotspot_sessions():
    return ok(hotspot.list_sessions())


@app.post("/api/hotspot/sessions/<session_id>/kick")
def api_hotspot_kick_session(session_id):
    hotspot.kick_session(session_id)
    return audit_ok("hotspot", f"ID sesi {session_id}", "putus_sesi", message="Sesi hotspot diputuskan.")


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
    customer = audit_target("hotspot", name=name)
    info = hotspot.set_expiry(name, exp, note=note)
    return audit_ok("hotspot", customer, "set_masa_aktif", info,
                    "Masa aktif hotspot disimpan.", detail=exp.isoformat())


@app.post("/api/hotspot/subscriptions/<name>/extend")
def api_hotspot_extend_subscription(name):
    data = request.get_json(force=True, silent=True) or {}
    try:
        days = int(data.get("days", 30))
    except (TypeError, ValueError):
        return fail("Jumlah hari tidak valid.")
    if days <= 0:
        return fail("Jumlah hari harus lebih dari 0.")
    customer = audit_target("hotspot", name=name)
    info = hotspot.extend(name, days)
    return audit_ok("hotspot", customer, "perpanjang", info,
                    f"Masa aktif hotspot diperpanjang {days} hari.", detail=f"{days} hari")


@app.delete("/api/hotspot/subscriptions/<name>")
def api_hotspot_delete_subscription(name):
    customer = audit_target("hotspot", name=name)
    hotspot.remove_expiry(name)
    return audit_ok("hotspot", customer, "hapus_masa_aktif", message="Masa aktif hotspot dihapus.")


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


# ---------- API: Setup Jaringan (interface/bridge/pool/hotspot/pppoe) ----------
@app.get("/api/network/info")
def api_network_info():
    return ok(network.router_info())


@app.get("/api/network/interfaces")
def api_network_interfaces():
    return ok({"interfaces": network.list_interfaces(), "addresses": network.list_addresses()})


@app.post("/api/network/addresses")
def api_network_add_address():
    data = request.get_json(force=True, silent=True) or {}
    interface = (data.get("interface") or "").strip()
    address = (data.get("address") or "").strip()
    if not interface or not address:
        return fail("Interface dan alamat IP wajib diisi.")
    network.add_address(interface, address)
    return ok(message=f"Alamat {address} dipasang di {interface}.")


@app.delete("/api/network/addresses/<address_id>")
def api_network_remove_address(address_id):
    network.remove_address(address_id)
    return ok(message="Alamat IP dihapus.")


@app.get("/api/network/bridges")
def api_network_bridges():
    return ok(network.list_bridges())


@app.post("/api/network/bridges")
def api_network_create_bridge():
    data = request.get_json(force=True, silent=True) or {}
    name = (data.get("name") or "").strip()
    if not name:
        return fail("Nama bridge wajib diisi.")
    network.create_bridge(name)
    return ok(message=f"Bridge '{name}' dibuat.")


@app.delete("/api/network/bridges/<name>")
def api_network_delete_bridge(name):
    network.delete_bridge(name)
    return ok(message=f"Bridge '{name}' dihapus.")


@app.post("/api/network/bridges/ports")
def api_network_add_port():
    data = request.get_json(force=True, silent=True) or {}
    bridge = (data.get("bridge") or "").strip()
    interface = (data.get("interface") or "").strip()
    if not bridge or not interface:
        return fail("Bridge dan interface wajib diisi.")
    network.add_bridge_port(bridge, interface)
    return ok(message=f"Interface '{interface}' masuk bridge '{bridge}'.")


@app.delete("/api/network/bridges/ports/<port_id>")
def api_network_remove_port(port_id):
    network.remove_bridge_port(port_id)
    return ok(message="Port bridge dihapus.")


@app.get("/api/network/pools")
def api_network_pools():
    return ok(network.list_pools())


@app.post("/api/network/pools")
def api_network_create_pool():
    data = request.get_json(force=True, silent=True) or {}
    name = (data.get("name") or "").strip()
    ranges = (data.get("ranges") or "").strip()
    if not name:
        return fail("Nama pool wajib diisi.")
    if not ranges:
        return fail("Rentang IP (ranges) wajib diisi. Contoh: 192.168.10.10-192.168.10.200")
    try:
        network.create_pool(name, ranges)
    except network.MikroTikError as e:
        return fail(str(e))
    return ok(message=f"Pool '{name}' dibuat.")


@app.delete("/api/network/pools/<name>")
def api_network_delete_pool(name):
    try:
        network.delete_pool(name)
    except network.MikroTikError as e:
        return fail(str(e))
    return ok(message=f"Pool '{name}' dihapus.")


@app.get("/api/network/hotspot")
def api_network_hotspot():
    return ok(network.list_hotspot_servers())


@app.post("/api/network/hotspot")
def api_network_create_hotspot():
    data = request.get_json(force=True, silent=True) or {}
    name = (data.get("name") or "").strip()
    interface = (data.get("interface") or "").strip()
    address_pool = (data.get("address_pool") or "").strip()
    if not name:
        return fail("Nama server hotspot wajib diisi.")
    if not interface:
        return fail("Interface/bridge wajib diisi.")
    try:
        network.create_hotspot_server(name, interface, address_pool)
    except network.MikroTikError as e:
        return fail(str(e))
    return ok(message=f"Server hotspot '{name}' dibuat.")


@app.delete("/api/network/hotspot/<server_id>")
def api_network_delete_hotspot(server_id):
    network.delete_hotspot_server(server_id)
    return ok(message="Server hotspot dihapus.")


@app.get("/api/network/pppoe")
def api_network_pppoe():
    return ok(network.list_pppoe_servers())


@app.post("/api/network/pppoe")
def api_network_create_pppoe():
    data = request.get_json(force=True, silent=True) or {}
    service_name = (data.get("name") or data.get("service_name") or "").strip()
    interface = (data.get("interface") or "").strip()
    if not service_name:
        return fail("Service name wajib diisi.")
    if not interface:
        return fail("Interface/bridge wajib diisi.")
    try:
        network.create_pppoe_server(service_name, interface)
    except network.MikroTikError as e:
        return fail(str(e))
    return ok(message=f"Server PPPoE '{service_name}' dibuat.")


@app.delete("/api/network/pppoe/<server_id>")
def api_network_delete_pppoe(server_id):
    network.delete_pppoe_server(server_id)
    return ok(message="Server PPPoE dihapus.")


# ---------- API: Setup Jaringan lanjutan (DHCP/profile hotspot/DNS/layanan/quick-setup) ----------
@app.get("/api/network/dhcp")
def api_network_dhcp():
    return ok(network.list_dhcp_servers())


@app.post("/api/network/dhcp")
def api_network_create_dhcp():
    data = request.get_json(force=True, silent=True) or {}
    name = (data.get("name") or "").strip()
    interface = (data.get("interface") or "").strip()
    address_pool = (data.get("address_pool") or "").strip()
    if not name or not interface or not address_pool:
        return fail("Nama, interface, dan address-pool wajib diisi.")
    try:
        network.create_dhcp_server(name, interface, address_pool)
    except network.MikroTikError as e:
        return fail(str(e))
    return ok(message=f"DHCP server '{name}' dibuat.")


@app.post("/api/network/dhcp/<name>/enable")
def api_network_dhcp_enable(name):
    network.set_dhcp_enabled(name, True)
    return ok(message=f"DHCP '{name}' diaktifkan.")


@app.post("/api/network/dhcp/<name>/disable")
def api_network_dhcp_disable(name):
    network.set_dhcp_enabled(name, False)
    return ok(message=f"DHCP '{name}' dinonaktifkan.")


@app.delete("/api/network/dhcp/<name>")
def api_network_delete_dhcp(name):
    try:
        network.delete_dhcp_server(name)
    except network.MikroTikError as e:
        return fail(str(e))
    return ok(message=f"DHCP '{name}' dihapus.")


@app.put("/api/network/hotspot/profile")
def api_network_update_hotspot_profile():
    data = request.get_json(force=True, silent=True) or {}
    name = (data.get("name") or "").strip()
    if not name:
        return fail("Nama profile hotspot wajib diisi.")
    try:
        network.update_hotspot_user_profile(
            name,
            address_pool=(data.get("address_pool") or "").strip() or None,
            shared_users=data.get("shared_users"),
        )
    except network.MikroTikError as e:
        return fail(str(e))
    return ok(message=f"Profile hotspot '{name}' diperbarui.")


@app.put("/api/network/pppoe/<server_id>")
def api_network_update_pppoe(server_id):
    data = request.get_json(force=True, silent=True) or {}
    default_profile = data.get("default_profile")
    try:
        network.update_pppoe_server(server_id, default_profile=default_profile)
    except network.MikroTikError as e:
        return fail(str(e))
    return ok(message="Server PPPoE diperbarui.")


@app.get("/api/network/dns")
def api_network_dns():
    return ok(network.get_dns())


@app.post("/api/network/dns")
def api_network_set_dns():
    data = request.get_json(force=True, silent=True) or {}
    servers = (data.get("servers") or "").strip()
    if not servers:
        return fail("Daftar DNS wajib diisi (mis. 1.1.1.1,8.8.8.8).")
    network.set_dns(servers)
    return ok(message=f"DNS diset: {servers}")


@app.get("/api/network/services")
def api_network_services():
    return ok(network.list_services())


@app.post("/api/network/services/<name>/enable")
def api_network_service_enable(name):
    network.set_service_disabled(name, False)
    return ok(message=f"Layanan {name} diaktifkan.")


@app.post("/api/network/services/<name>/disable")
def api_network_service_disable(name):
    network.set_service_disabled(name, True)
    return ok(message=f"Layanan {name} dinonaktifkan.")


@app.post("/api/network/quick-setup")
def api_network_quick_setup():
    data = request.get_json(force=True, silent=True) or {}
    try:
        logs = network.quick_setup(data)
    except network.MikroTikError as e:
        return fail(str(e))
    ok_count = sum(1 for x in logs if x["ok"])
    if ok_count == len(logs) and logs:
        msg = "Setup selesai — semua langkah berhasil."
    else:
        msg = "Setup selesai dengan beberapa catatan."
    return ok({"logs": logs, "ok_count": ok_count, "total": len(logs)}, msg)


def run_server():
    port = int(os.environ.get("PORT", "5000"))
    if os.environ.get("OPEN_BROWSER", "0") == "1":
        import threading
        import webbrowser

        threading.Timer(1.5, lambda: webbrowser.open(f"http://localhost:{port}/")).start()
    history.start_monitor()
    app.run(host="0.0.0.0", port=port, debug=False)


if __name__ == "__main__":
    run_server()