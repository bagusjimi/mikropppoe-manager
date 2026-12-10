"""Wrapper ringan untuk RouterOS API (manajemen PPPoE)."""
from contextlib import contextmanager

import routeros_api

from config import get_router_config


class MikroTikError(Exception):
    pass


@contextmanager
def api_connection():
    cfg = get_router_config()
    try:
        pool = routeros_api.RouterOsApiPool(
            host=cfg["host"],
            username=cfg["username"],
            password=cfg["password"],
            port=cfg["port"],
            plaintext_login=True,
            use_ssl=False,
            ssl_verify=False,
        )
        api = pool.get_api()
    except Exception as exc:  # noqa: BLE001
        raise MikroTikError(f"Gagal terhubung ke router: {exc}") from exc
    try:
        yield api
    finally:
        try:
            pool.disconnect()
        except Exception:
            pass


def _row(d):
    """Buat dict aman yang selalu berisi key yang dipakai template."""
    return {
        "id": d.get("id", ""),
        "name": d.get("name", ""),
        "service": d.get("service", ""),
        "profile": d.get("profile", ""),
        "password": d.get("password", ""),
        "disabled": d.get("disabled", "false") == "true",
        "comment": d.get("comment", ""),
        "remote_address": d.get("remote-address", ""),
        "local_address": d.get("local-address", ""),
        "routes": d.get("routes", ""),
        "address": d.get("address", ""),   # utk sesi aktif
        "uptime": d.get("uptime", ""),
        "bytes_in": d.get("bytes-in", ""),
        "bytes_out": d.get("bytes-out", ""),
    }


def get_dashboard():
    with api_connection() as api:
        secrets = api.get_resource("/ppp/secret").get()
        active = api.get_resource("/ppp/active").get()
        profiles = api.get_resource("/ppp/profile").get()

        active_names = {a.get("name") for a in active}
        enabled = sum(1 for s in secrets if s.get("disabled") != "true")
        service_count = {}
        for s in secrets:
            svc = s.get("service", "pppoe")
            service_count[svc] = service_count.get(svc, 0) + 1

        return {
            "total_users": len(secrets),
            "enabled_users": enabled,
            "disabled_users": len(secrets) - enabled,
            "active_sessions": len(active),
            "online_users": len(active_names),
            "offline_users": len(secrets) - len(active_names),
            "profiles": len(profiles),
            "service_count": service_count,
        }


def list_users(service="pppoe"):
    with api_connection() as api:
        secrets = api.get_resource("/ppp/secret").get()
        active = api.get_resource("/ppp/active").get()
        online = {a.get("name") for a in active}
        act_addr = {a.get("name"): a.get("address") for a in active}
        act_uptime = {a.get("name"): a.get("uptime") for a in active}

        users = []
        for s in secrets:
            svc = s.get("service", "pppoe")
            if service and svc != service:
                continue
            row = _row(s)
            row["online"] = row["name"] in online
            row["online_address"] = act_addr.get(row["name"], "")
            row["online_uptime"] = act_uptime.get(row["name"], "")
            users.append(row)
        return users


def get_user(user_id):
    with api_connection() as api:
        resource = api.get_resource("/ppp/secret")
        rows = resource.get(id=user_id)
        if not rows:
            raise MikroTikError(f"User dengan id {user_id} tidak ditemukan.")
        return _row(rows[0])


def get_secret(name):
    with api_connection() as api:
        rows = api.get_resource("/ppp/secret").get(name=name)
        return _row(rows[0]) if rows else None


def set_secret_profile(user_id, profile):
    with api_connection() as api:
        api.get_resource("/ppp/secret").set(id=user_id, profile=profile)


def kick_sessions_by_name(name):
    with api_connection() as api:
        res = api.get_resource("/ppp/active")
        for s in res.get(name=name):
            res.remove(id=s["id"])


def create_user(name, password, profile="5/2", service="pppoe", comment="", remote_address=""):
    params = {
        "name": name,
        "password": password,
        "profile": profile,
        "service": service,
    }
    if comment:
        params["comment"] = comment
    if remote_address:
        params["remote-address"] = remote_address
    with api_connection() as api:
        resource = api.get_resource("/ppp/secret")
        resource.add(**params)
        rows = resource.get(name=name)
        if rows:
            return rows[0].get("id", "")
        raise MikroTikError(
            f"User '{name}' berhasil dibuat tapi id tidak ditemukan saat verifikasi."
        )


def update_user(user_id, **fields):
    known = {
        "profile", "service", "comment", "remote-address",
        "local-address", "routes", "name",
    }
    params = {k: v for k, v in fields.items() if k in known and v not in (None, "")}
    if not params:
        return
    with api_connection() as api:
        api.get_resource("/ppp/secret").set(id=user_id, **params)


def delete_user(user_id):
    with api_connection() as api:
        api.get_resource("/ppp/secret").remove(id=user_id)


def set_user_enabled(user_id, enabled: bool):
    with api_connection() as api:
        resource = api.get_resource("/ppp/secret")
        command = "enable" if enabled else "disable"
        resource.call(command, {"id": user_id})


def reset_password(user_id, new_password):
    with api_connection() as api:
        api.get_resource("/ppp/secret").set(id=user_id, password=new_password)


def list_active_sessions():
    with api_connection() as api:
        active = api.get_resource("/ppp/active").get()
        sessions = []
        for a in active:
            row = _row(a)
            row["name"] = a.get("name", "")
            row["service"] = a.get("service", "")
            row["address"] = a.get("address", "")
            row["uptime"] = a.get("uptime", "")
            row["caller_id"] = a.get("caller-id", "")
            row["bytes_in"] = a.get("bytes-in", "")
            row["bytes_out"] = a.get("bytes-out", "")
            sessions.append(row)
        return sessions


def kick_session(session_id):
    with api_connection() as api:
        api.get_resource("/ppp/active").remove(id=session_id)


def list_profiles():
    with api_connection() as api:
        rows = api.get_resource("/ppp/profile").get()
        profiles = []
        for p in rows:
            profiles.append({
                "id": p.get("id", ""),
                "name": p.get("name", ""),
                "local_address": p.get("local-address", ""),
                "remote_address": p.get("remote-address", ""),
                "rate_limit": p.get("rate-limit", ""),
                "bridge": p.get("bridge", ""),
                "comment": p.get("comment", ""),
            })
        return profiles