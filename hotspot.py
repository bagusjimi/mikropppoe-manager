"""Manajemen Hotspot RouterOS (user, profile, sesi, masa aktif & isolir).

Masa aktif disimpan di comment user hotspot (`expire=YYYY-MM-DD`), mirip
mekanisme PPPoE di masa_aktif.py. Karena profil hotspot pada RouterOS 6.4x
tidak punya rate-limit, isolir dilakukan dengan MENONAKTIFKAN user + memutus
sesi-nya; saat diperpanjang user otomatis diaktifkan kembali oleh agent.
"""
from datetime import date, timedelta

from mikrotik import MikroTikError, api_connection
from masa_aktif import build_comment, parse_expires, parse_note

HS_ISO_MARK = ";hs_iso=1"
VOUCHER_MARK = ";voucher=1"
EXPIRY_SCRIPT = "app-hotspot-exp-check"
EXPIRY_SCHEDULER = "app-run-hotspot-exp-check"
_SYSTEM_USERS = {"default", "default-trial"}


def _hrow(d, active=None):
    row = {
        "id": d.get("id", ""),
        "name": d.get("name", ""),
        "profile": d.get("profile", ""),
        "password": d.get("password", ""),
        "disabled": d.get("disabled", "false") == "true",
        "comment": d.get("comment", ""),
        "limit_uptime": d.get("limit-uptime", ""),
        "limit_bytes_total": d.get("limit-bytes-total", ""),
        "bytes_in": d.get("bytes-in", ""),
        "bytes_out": d.get("bytes-out", ""),
        "uptime": d.get("uptime", ""),
        "online": False,
        "online_address": "",
        "online_uptime": "",
    }
    if d.get("name") in (active or {}):
        a = active[d["name"]][0]
        row["online"] = True
        row["online_address"] = a.get("address", "")
        row["online_uptime"] = a.get("uptime", "")
        row["online_bytes_in"] = a.get("bytes-in", "")
        row["online_bytes_out"] = a.get("bytes-out", "")
    return row


def list_users():
    with api_connection() as api:
        rows = api.get_resource("/ip/hotspot/user").get()
        actives = api.get_resource("/ip/hotspot/active").get()
    active = {}
    for a in actives:
        active.setdefault(a.get("user", ""), []).append(a)
    return [_hrow(r, active) for r in rows]


def get_user(user_id):
    with api_connection() as api:
        rows = api.get_resource("/ip/hotspot/user").get(id=user_id)
        if not rows:
            raise MikroTikError(f"User hotspot dengan id {user_id} tidak ditemukan.")
        return _hrow(rows[0])


def get_user_by_name(name):
    with api_connection() as api:
        rows = api.get_resource("/ip/hotspot/user").get(name=name)
        return _hrow(rows[0]) if rows else None


def create_user(name, password, profile="default", comment="",
                limit_uptime="", limit_bytes_total=""):
    params = {"name": name, "password": password, "profile": profile}
    if comment:
        params["comment"] = comment
    if limit_uptime:
        params["limit-uptime"] = limit_uptime
    if limit_bytes_total:
        params["limit-bytes-total"] = limit_bytes_total
    with api_connection() as api:
        resource = api.get_resource("/ip/hotspot/user")
        if resource.get(name=name):
            raise MikroTikError(f"User hotspot '{name}' sudah ada.")
        resource.add(**params)
        rows = resource.get(name=name)
        if rows:
            return rows[0].get("id", "")
        raise MikroTikError(
            f"User hotspot '{name}' berhasil dibuat tapi id tidak ditemukan saat verifikasi."
        )


def update_user(user_id, **fields):
    known = {
        "name", "profile", "password", "comment",
        "limit-uptime", "limit-bytes-total", "mac-address",
    }
    params = {k: v for k, v in fields.items() if k in known and v not in (None, "")}
    if not params:
        return
    with api_connection() as api:
        api.get_resource("/ip/hotspot/user").set(id=user_id, **params)


def delete_user(user_id):
    with api_connection() as api:
        resource = api.get_resource("/ip/hotspot/user")
        rows = resource.get(id=user_id)
        if rows and rows[0].get("name") in _SYSTEM_USERS:
            raise MikroTikError(f"User sistem '{rows[0]['name']}' tidak bisa dihapus.")
        resource.remove(id=user_id)


def set_user_enabled(user_id, enabled):
    with api_connection() as api:
        api.get_resource("/ip/hotspot/user").call(
            "enable" if enabled else "disable", {"id": user_id}
        )


def reset_password(user_id, new_password):
    with api_connection() as api:
        api.get_resource("/ip/hotspot/user").set(id=user_id, password=new_password)


def _set_comment(user_id, comment):
    with api_connection() as api:
        api.get_resource("/ip/hotspot/user").set(id=user_id, comment=comment)


def _enable_user(user_id):
    with api_connection() as api:
        api.get_resource("/ip/hotspot/user").call("enable", {"id": user_id})


def list_profiles():
    with api_connection() as api:
        rows = api.get_resource("/ip/hotspot/user/profile").get()
        users = api.get_resource("/ip/hotspot/user").get()
    counts = {}
    for u in users:
        pn = u.get("profile", "")
        counts[pn] = counts.get(pn, 0) + 1
    out = []
    for p in rows:
        out.append({
            "id": p.get("id", ""),
            "name": p.get("name", ""),
            "shared_users": p.get("shared-users", ""),
            "address_pool": p.get("address-pool", ""),
            "idle_timeout": p.get("idle-timeout", ""),
            "keepalive_timeout": p.get("keepalive-timeout", ""),
            "status_autorefresh": p.get("status-autorefresh", ""),
            "address_list": p.get("address-list", ""),
            "users": counts.get(p.get("name", ""), 0),
        })
    return out


def list_sessions():
    with api_connection() as api:
        rows = api.get_resource("/ip/hotspot/active").get()
    out = []
    for a in rows:
        out.append({
            "id": a.get("id", ""),
            "user": a.get("user", ""),
            "server": a.get("server", ""),
            "address": a.get("address", ""),
            "mac_address": a.get("mac-address", ""),
            "uptime": a.get("uptime", ""),
            "idle_time": a.get("idle-time", ""),
            "bytes_in": a.get("bytes-in", ""),
            "bytes_out": a.get("bytes-out", ""),
        })
    return out


def kick_session(session_id):
    with api_connection() as api:
        api.get_resource("/ip/hotspot/active").remove(id=session_id)


def kick_sessions_by_user(name):
    with api_connection() as api:
        res = api.get_resource("/ip/hotspot/active")
        for a in res.get(user=name):
            res.remove(id=a["id"])


def get_dashboard():
    with api_connection() as api:
        users = api.get_resource("/ip/hotspot/user").get()
        actives = api.get_resource("/ip/hotspot/active").get()
    enabled = sum(1 for s in users if s.get("disabled") != "true")
    return {
        "total_users": len(users),
        "enabled_users": enabled,
        "disabled_users": len(users) - enabled,
        "active_sessions": len(actives),
    }


# ===================== Masa aktif (comment user hotspot) =====================
def status(user):
    comment = user.get("comment", "")
    expires = parse_expires(comment)
    d = (expires - date.today()).days if expires else None
    isolated = bool(user.get("disabled")) and HS_ISO_MARK in comment
    note = parse_note(comment).replace(VOUCHER_MARK, "").strip()
    return {
        "expires_at": expires.isoformat() if expires else "",
        "days_left": d,
        "expired": d is not None and d < 0,
        "isolated": isolated,
        "note": note,
        "voucher": VOUCHER_MARK in comment,
    }


def _try_run_agent():
    try:
        run_expiry_agent()
    except Exception as exc:  # noqa: BLE001
        print(f"[hotspot] agent belum terpasang / gagal jalan: {exc}")


def set_expiry(name, expires_date, note=None):
    user = get_user_by_name(name)
    if not user:
        raise MikroTikError(f"User hotspot '{name}' tidak ditemukan di router.")
    comment = user.get("comment", "")
    if note is None:
        note = parse_note(comment)
    # Diperpanjang ke masa depan & sedang terisolir oleh script -> aktifkan kembali.
    if expires_date >= date.today() and user.get("disabled") and HS_ISO_MARK in comment:
        _enable_user(user["id"])
    _set_comment(user["id"], build_comment(note, expires_date))
    _try_run_agent()
    kick_sessions_by_user(name)
    return status(get_user_by_name(name))


def extend(name, days):
    user = get_user_by_name(name)
    if not user:
        raise MikroTikError(f"User hotspot '{name}' tidak ditemukan di router.")
    cur = parse_expires(user.get("comment", ""))
    base = date.today()
    if cur and cur > base:
        base = cur
    return set_expiry(name, base + timedelta(days=days))


def remove_expiry(name):
    user = get_user_by_name(name)
    if not user:
        raise MikroTikError(f"User hotspot '{name}' tidak ditemukan di router.")
    comment = user.get("comment", "")
    note = parse_note(comment)
    if user.get("disabled") and HS_ISO_MARK in comment:
        _enable_user(user["id"])
    _set_comment(user["id"], note)
    kick_sessions_by_user(name)


# ===================== Router-side expiry agent (hotspot) =====================
# Saat masa aktif habis: user dinonaktifkan + sesi diputus (isolir).
# Saat diperpanjang ke masa depan: user diaktifkan kembali oleh scheduler router.
EXPIRY_AGENT_SOURCE = r'''
:local ml {"jan"="01";"feb"="02";"mar"="03";"apr"="04";"may"="05";"jun"="06";"jul"="07";"aug"="08";"sep"="09";"oct"="10";"nov"="11";"dec"="12"}
:local ds [/system clock get date]
:local tY [:pick $ds 7 11]
:local tM ($ml->[:pick $ds 0 3])
:local tD [:pick $ds 4 6]
:if ([:len $tD] = 1) do={ :set tD ("0" . $tD) }
:local today [:tonum ($tY . $tM . $tD)]
:foreach s in=[/ip hotspot user find] do={
  :local c [/ip hotspot user get $s comment]
  :local pos [:find $c "expire="]
  :if ([:typeof $pos] = "num") do={
    :local dstr [:pick $c ($pos + 7) ($pos + 17)]
    :local exp [:tonum ([:pick $dstr 0 4] . [:pick $dstr 5 7] . [:pick $dstr 8 10])]
    :local nm [/ip hotspot user get $s name]
    :local dis [/ip hotspot user get $s disabled]
    :if ($exp > 0) do={
      :if ($today > $exp) do={
        :if ($dis != true) do={
          :if ([:typeof [:find $c "hs_iso=1"]] = "nil") do={ /ip hotspot user set $s comment=($c . ";hs_iso=1") }
          /ip hotspot user disable $s
          :foreach a in=[/ip hotspot active find user=$nm] do={ /ip hotspot active remove $a }
          :log warning "hotspot isolir $nm ($dstr)"
        }
      } else={
        :if ($dis = true) do={
          :local pp [:find $c ";hs_iso=1"]
          :if ([:typeof $pp] = "num") do={
            /ip hotspot user enable $s
            /ip hotspot user set $s comment=[:pick $c 0 $pp]
            :log info "hotspot pulihkan $nm"
          }
        }
      }
    }
  }
}
:foreach s in=[/ip hotspot user find] do={
  :local c [/ip hotspot user get $s comment]
  :if ([:typeof [:find $c ";voucher=1"]] = "num") do={
    :local lim [/ip hotspot user get $s limit-uptime]
    :if ($lim > 0s) do={
      :local up [/ip hotspot user get $s uptime]
      :if ($up >= $lim) do={
        :local nm [/ip hotspot user get $s name]
        :foreach a in=[/ip hotspot active find user=$nm] do={ /ip hotspot active remove $a }
        /ip hotspot user remove $s
        :log info "voucher habis dihapus $nm"
      }
    }
  }
}
'''


def install_expiry_agent(interval="10m"):
    """Pasang/perbarui script + scheduler cek masa aktif hotspot (idempotent)."""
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