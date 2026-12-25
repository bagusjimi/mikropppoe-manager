"""Wrapper ringan untuk RouterOS API (manajemen PPPoE)."""
from contextlib import contextmanager

import routeros_api

from config import demo_mode, get_router_config


class MikroTikError(Exception):
    pass


@contextmanager
def api_connection():
    if demo_mode():
        from fake_router import fake_connection
        with fake_connection() as api:
            yield api
        return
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


def test_connection(host, port, username, password):
    """Uji koneksi + autentikasi ke RouterOS (dipakai form setup).

    Mengembalikan tuple (ok: bool, pesan: str).
    """
    if demo_mode():
        return True, "Mode Demo aktif — koneksi disimulasikan, router tidak disentuh."
    try:
        pool = routeros_api.RouterOsApiPool(
            host=host,
            username=username,
            password=password,
            port=port,
            plaintext_login=True,
            use_ssl=False,
            ssl_verify=False,
        )
        api = pool.get_api()
        try:
            api.get_resource("/system/resource").get()
        finally:
            pool.disconnect()
        return True, "Koneksi ke router berhasil."
    except Exception as exc:  # noqa: BLE001
        return False, f"Gagal terhubung ke router: {exc}"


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
    params = {k: v for k, v in fields.items() if k in known and v is not None and (v != "" or k == "comment")}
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


def _interface_traffic_map(api):
    """Peta nama-user -> (rx_byte, tx_byte) dari interface dinamis PPP.

    /ppp/active tidak mengisi bytes-in/out di RouterOS 6.x, jadi trafik
    diambil dari /interface (mis. <pppoe-tone1> -> user 'tone1').
    """
    traffic = {}
    for it in api.get_resource("/interface").get():
        nm = it.get("name", "")
        if nm.startswith("<") and nm.endswith(">"):
            inner = nm[1:-1]
            key = inner.split("-", 1)[1] if "-" in inner else inner
            try:
                rx = int(it.get("rx-byte") or 0)
                tx = int(it.get("tx-byte") or 0)
            except (TypeError, ValueError):
                rx = tx = 0
            traffic[key] = (rx, tx)
    return traffic


def list_active_sessions():
    with api_connection() as api:
        active = api.get_resource("/ppp/active").get()
        traffic = _interface_traffic_map(api)
        sessions = []
        for a in active:
            row = _row(a)
            name = a.get("name", "")
            rx, tx = traffic.get(name, (0, 0))
            row["name"] = name
            row["service"] = a.get("service", "")
            row["address"] = a.get("address", "")
            row["uptime"] = a.get("uptime", "")
            row["caller_id"] = a.get("caller-id", "")
            row["rx_byte"] = rx   # data masuk ke router = upload client
            row["tx_byte"] = tx   # data keluar ke client = download client
            sessions.append(row)
        return sessions


def kick_session(session_id):
    with api_connection() as api:
        api.get_resource("/ppp/active").remove(id=session_id)


def list_profiles():
    with api_connection() as api:
        rows = api.get_resource("/ppp/profile").get()
        secrets = api.get_resource("/ppp/secret").get()
        counts = {}
        for s in secrets:
            pn = s.get("profile", "")
            counts[pn] = counts.get(pn, 0) + 1
        profiles = []
        for p in rows:
            name = p.get("name", "")
            profiles.append({
                "id": p.get("id", ""),
                "name": name,
                "local_address": p.get("local-address", ""),
                "remote_address": p.get("remote-address", ""),
                "rate_limit": p.get("rate-limit", ""),
                "bridge": p.get("bridge", ""),
                "comment": p.get("comment", ""),
                "users": counts.get(name, 0),
            })
        return profiles

# ===================== Router-side expiry agent (gaya Mikhmon) =====================
# Server hanya memasang/memperbarui script + scheduler ini ke router.
# Penegakan expiry (isolir & pulih) dijalankan SEPENUHNYA oleh router.

EXPIRY_SCRIPT = "app-pppoe-exp-check"
EXPIRY_SCHEDULER = "app-run-pppoe-exp-check"

# RouterOS 6 dan 7 lama memakai mmm/dd/yyyy, 7.10+ memakai yyyy-mm-dd.
CLOCK_SOURCE = r'''
:local ds [/system clock get date]
:local today 0
:if (([:len $ds] = 10) && ([:pick $ds 4 5] = "-") && ([:pick $ds 7 8] = "-")) do={
  :set today [:tonum ([:pick $ds 0 4] . [:pick $ds 5 7] . [:pick $ds 8 10])]
} else={
  :local ml {"jan"="01";"feb"="02";"mar"="03";"apr"="04";"may"="05";"jun"="06";"jul"="07";"aug"="08";"sep"="09";"oct"="10";"nov"="11";"dec"="12"}
  :local mon ($ml->[:pick $ds 0 3])
  :if (([:len $ds] = 11) && ([:typeof $mon] = "str") && ([:pick $ds 3 4] = "/") && ([:pick $ds 6 7] = "/")) do={
    :set today [:tonum ([:pick $ds 7 11] . $mon . [:pick $ds 4 6])]
  }
}
:if (([:typeof $today] != "num") || ($today < 19700101) || ($today > 99991231)) do={ :error "Invalid router date" }
'''

EXPIRY_AGENT_SOURCE = CLOCK_SOURCE + r'''
:local iso "ISOLIR"
:foreach s in=[/ppp secret find] do={
  :local c [/ppp secret get $s comment]
  :local pos [:find $c "expire="]
  :if ([:typeof $pos] = "num") do={
    :local dstr [:pick $c ($pos + 7) ($pos + 17)]
    :local exp [:tonum ([:pick $dstr 0 4] . [:pick $dstr 5 7] . [:pick $dstr 8 10])]
    :local prof [/ppp secret get $s profile]
    :local nm [/ppp secret get $s name]
    :if ($exp > 0) do={
      :if ($today > $exp) do={
        :if ($prof != $iso) do={
          :if ([:typeof [:find $c ";prof="]] != "num") do={ /ppp secret set $s comment=($c . ";prof=" . $prof) }
          /ppp secret set $s profile=$iso
          :foreach a in=[/ppp active find name=$nm] do={ /ppp active remove $a }
          :log warning "isolir $nm ($dstr)"
        }
      } else={
        :if ($prof = $iso) do={
          :local pp [:find $c ";prof="]
          :if ([:typeof $pp] = "num") do={
            :local orig [:pick $c ($pp + 6) [:len $c]]
            :local sc [:find $orig ";"]
            :if ([:typeof $sc] = "num") do={ :set orig [:pick $orig 0 $sc] }
            /ppp secret set $s profile=$orig comment=([:pick $c 0 $pp])
            :foreach a in=[/ppp active find name=$nm] do={ /ppp active remove $a }
            :log info "pulihkan $nm -> $orig (sesi diputus)"
          }
        }
      }
    }
  }
}
'''


def set_secret_comment(user_id, comment):
    with api_connection() as api:
        api.get_resource("/ppp/secret").set(id=user_id, comment=comment)


def install_expiry_agent(interval="10m"):
    """Pasang/perbarui script + scheduler cek masa aktif di router (idempotent)."""
    with api_connection() as api:
        scripts = api.get_resource("/system/script")
        existing = scripts.get(name=EXPIRY_SCRIPT)
        if existing:
            scripts.set(
                id=existing[0]["id"],
                source=EXPIRY_AGENT_SOURCE,
                policy="read,write,policy,test,password,sensitive",
            )
        else:
            scripts.add(
                name=EXPIRY_SCRIPT,
                source=EXPIRY_AGENT_SOURCE,
                policy="read,write,policy,test,password,sensitive",
            )
        sched = api.get_resource("/system/scheduler")
        ex = sched.get(name=EXPIRY_SCHEDULER)
        if ex:
            sched.set(id=ex[0]["id"], interval=interval, **{"on-event": EXPIRY_SCRIPT})
        else:
            sched.add(name=EXPIRY_SCHEDULER, interval=interval, **{"on-event": EXPIRY_SCRIPT})
        return {"script": EXPIRY_SCRIPT, "scheduler": EXPIRY_SCHEDULER, "interval": interval}


def get_expiry_agent():
    with api_connection() as api:
        scripts = api.get_resource("/system/script").get(name=EXPIRY_SCRIPT)
        sched = api.get_resource("/system/scheduler").get(name=EXPIRY_SCHEDULER)
        return {
            "installed": bool(scripts) and bool(sched),
            "script_exists": bool(scripts),
            "scheduler_exists": bool(sched),
            "interval": sched[0].get("interval") if sched else None,
            "run_count": sched[0].get("run-count") if sched else None,
            "on_event": sched[0].get("on-event") if sched else None,
        }


def run_expiry_agent():
    with api_connection() as api:
        api.get_resource("/system/script").call("run", {"number": EXPIRY_SCRIPT})


# ===================== Pengaturan profile ISOLIR (throttle saat jatuh tempo) =====================
def get_profile(name):
    with api_connection() as api:
        rows = api.get_resource("/ppp/profile").get(name=name)
        if not rows:
            return None
        p = rows[0]
        return {
            "id": p.get("id", ""),
            "name": p.get("name", ""),
            "rate_limit": p.get("rate-limit", ""),
            "remote_address": p.get("remote-address", ""),
            "local_address": p.get("local-address", ""),
        }


def set_profile_rate_limit(name, rate_limit):
    with api_connection() as api:
        res = api.get_resource("/ppp/profile")
        rows = res.get(name=name)
        if not rows:
            raise MikroTikError(f"Profile '{name}' tidak ditemukan di router.")
        res.set(id=rows[0]["id"], **{"rate-limit": rate_limit or ""})
        return rate_limit or ""


def update_profile(name, fields):
    """Set beberapa field profile sekaligus (kunci pakai nama asli RouterOS, mis. 'remote-address')."""
    with api_connection() as api:
        res = api.get_resource("/ppp/profile")
        rows = res.get(name=name)
        if not rows:
            raise MikroTikError(f"Profile '{name}' tidak ditemukan di router.")
        params = {k: v for k, v in fields.items() if v is not None}
        if params:
            res.set(id=rows[0]["id"], **params)


def create_profile(name, rate_limit="", local_address="", remote_address="", comment=""):
    with api_connection() as api:
        res = api.get_resource("/ppp/profile")
        if res.get(name=name):
            raise MikroTikError(f"Profile '{name}' sudah ada.")
        params = {"name": name}
        if rate_limit:
            params["rate-limit"] = rate_limit
        if local_address:
            params["local-address"] = local_address
        if remote_address:
            params["remote-address"] = remote_address
        if comment:
            params["comment"] = comment
        res.add(**params)
        return get_profile(name)


def delete_profile(name):
    with api_connection() as api:
        res = api.get_resource("/ppp/profile")
        rows = res.get(name=name)
        if not rows:
            raise MikroTikError(f"Profile '{name}' tidak ditemukan di router.")
        used = api.get_resource("/ppp/secret").get(profile=name)
        if used:
            raise MikroTikError(
                f"Profile '{name}' masih dipakai {len(used)} user. Pindahkan dulu user-nya."
            )
        res.remove(id=rows[0]["id"])
