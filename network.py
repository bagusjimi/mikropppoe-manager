"""Setup jaringan RouterOS: interface, bridge, IP pool, IP address, server Hotspot & PPPoE."""
from functools import wraps

import ipaddress

from mikrotik import MikroTikError, api_connection


def guard(fn):
    """Ubah exception router jadi MikroTikError agar pesan error ramah."""
    @wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except MikroTikError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise MikroTikError(f"RouterOS: {exc}") from exc
    return wrapper



def router_info():
    with api_connection() as api:
        rows = api.get_resource("/system/resource").get()
        idents = api.get_resource("/system/identity").get()
    if not rows:
        return {}
    r = rows[0]
    return {
        "identity": idents[0].get("name") if idents else "",
        "version": r.get("version", ""),
        "uptime": r.get("uptime", ""),
        "cpu_load": r.get("cpu-load", ""),
        "model": r.get("board-name", ""),
    }


# ------------------------- Interface -------------------------
def list_interfaces():
    with api_connection() as api:
        ifs = api.get_resource("/interface").get()
        addrs = api.get_resource("/ip/address").get()
        bridge_ports = api.get_resource("/interface/bridge/port").get()
    addr_by_if = {}
    for a in addrs:
        addr_by_if.setdefault(a.get("interface", ""), []).append(a.get("address", ""))
    bridge_by_if = {}
    for p in bridge_ports:
        bridge_by_if[p.get("interface", "")] = p.get("bridge", "")
    out = []
    for it in ifs:
        nm = it.get("name", "")
        out.append({
            "id": it.get("id", ""),
            "name": nm,
            "type": it.get("type", ""),
            "running": it.get("running") == "true",
            "disabled": it.get("disabled") == "true",
            "mac_address": it.get("mac-address", ""),
            "addresses": addr_by_if.get(nm, []),
            "bridge": bridge_by_if.get(nm, ""),
        })
    return out


# ------------------------- IP Address -------------------------
def list_addresses():
    with api_connection() as api:
        rows = api.get_resource("/ip/address").get()
    return [
        {
            "id": a.get("id", ""),
            "address": a.get("address", ""),
            "network": a.get("network", ""),
            "interface": a.get("interface", ""),
            "disabled": a.get("disabled") == "true",
        }
        for a in rows
    ]


@guard
def add_address(interface, address):
    with api_connection() as api:
        api.get_resource("/ip/address").add(address=address, interface=interface)
        return True


@guard
def remove_address(address_id):
    with api_connection() as api:
        api.get_resource("/ip/address").remove(id=address_id)


# ------------------------- Bridge -------------------------
def list_bridges():
    with api_connection() as api:
        bridges = api.get_resource("/interface/bridge").get()
        ports = api.get_resource("/interface/bridge/port").get()
    grouped = {}
    for p in ports:
        grouped.setdefault(p.get("bridge", ""), []).append(p)
    out = []
    for b in bridges:
        out.append({
            "id": b.get("id", ""),
            "name": b.get("name", ""),
            "ports": [
                {"interface": p.get("interface", ""), "id": p.get("id", "")}
                for p in grouped.get(b.get("name", ""), [])
            ],
            "disabled": b.get("disabled") == "true",
        })
    return out


@guard
def create_bridge(name):
    with api_connection() as api:
        res = api.get_resource("/interface/bridge")
        if res.get(name=name):
            raise MikroTikError(f"Bridge '{name}' sudah ada.")
        res.add(name=name)
        return name


@guard
def delete_bridge(name):
    with api_connection() as api:
        res = api.get_resource("/interface/bridge")
        rows = res.get(name=name)
        if not rows:
            raise MikroTikError(f"Bridge '{name}' tidak ditemukan.")
        res.remove(id=rows[0]["id"])


@guard
def add_bridge_port(bridge, interface):
    with api_connection() as api:
        ports = api.get_resource("/interface/bridge/port")
        rows = ports.get(interface=interface)
        if rows:
            raise MikroTikError(
                f"Interface '{interface}' sudah menjadi port bridge '{rows[0].get('bridge')}'."
            )
        ports.add(bridge=bridge, interface=interface)
        return True


@guard
def remove_bridge_port(port_id):
    with api_connection() as api:
        api.get_resource("/interface/bridge/port").remove(id=port_id)


# ------------------------- IP Pool -------------------------
def list_pools():
    with api_connection() as api:
        rows = api.get_resource("/ip/pool").get()
    return [
        {
            "id": p.get("id", ""),
            "name": p.get("name", ""),
            "ranges": p.get("ranges", ""),
            "next_pool": p.get("next-pool", ""),
            "comment": p.get("comment", ""),
        }
        for p in rows
    ]


@guard
def create_pool(name, ranges):
    with api_connection() as api:
        res = api.get_resource("/ip/pool")
        if res.get(name=name):
            raise MikroTikError(f"Pool '{name}' sudah ada.")
        res.add(name=name, ranges=ranges)
        return name


@guard
def delete_pool(name):
    with api_connection() as api:
        res = api.get_resource("/ip/pool")
        rows = res.get(name=name)
        if not rows:
            raise MikroTikError(f"Pool '{name}' tidak ditemukan.")
        res.remove(id=rows[0]["id"])


# ------------------------- Hotspot Server -------------------------
def list_hotspot_servers():
    with api_connection() as api:
        rows = api.get_resource("/ip/hotspot").get()
    return [
        {
            "id": s.get("id", ""),
            "name": s.get("name", ""),
            "interface": s.get("interface", ""),
            "profile": s.get("profile", ""),
            "addresses_per_mac": s.get("addresses-per-mac", ""),
            "disabled": s.get("disabled") == "true",
        }
        for s in rows
    ]


@guard
def create_hotspot_server(name, interface, address_pool=""):
    params = {"name": name, "interface": interface}
    if address_pool:
        params["address-pool"] = address_pool
    with api_connection() as api:
        res = api.get_resource("/ip/hotspot")
        if res.get(name=name):
            raise MikroTikError(f"Server hotspot '{name}' sudah ada.")
        res.add(**params)
        return name


@guard
def delete_hotspot_server(server_id):
    with api_connection() as api:
        api.get_resource("/ip/hotspot").remove(id=server_id)


# ------------------------- PPPoE Server -------------------------
def list_pppoe_servers():
    with api_connection() as api:
        rows = api.get_resource("/interface/pppoe-server/server").get()
    out = []
    for s in rows:
        svc = s.get("service-name", "")
        out.append({
            "id": s.get("id", ""),
            "name": svc or "(tanpa nama)",
            "interface": s.get("interface", ""),
            "service_name": svc,
            "disabled": s.get("disabled") == "true",
        })
    return out


@guard
def create_pppoe_server(service_name, interface):
    # Server PPPoE di RouterOS 6.x tidak punya field 'name';
    # identitasnya memakai service-name.
    params = {"interface": interface, "service-name": service_name}
    with api_connection() as api:
        res = api.get_resource("/interface/pppoe-server/server")
        rows = res.get(**{"service-name": service_name})
        if rows:
            raise MikroTikError(f"Server PPPoE dengan service-name '{service_name}' sudah ada.")
        res.add(**params)
        return service_name


@guard
def delete_pppoe_server(server_id):
    with api_connection() as api:
        api.get_resource("/interface/pppoe-server/server").remove(id=server_id)

# ===================== DHCP Server =====================
def list_dhcp_servers():
    with api_connection() as api:
        rows = api.get_resource("/ip/dhcp-server").get()
    return [
        {
            "id": d.get("id", ""),
            "name": d.get("name", ""),
            "interface": d.get("interface", ""),
            "address_pool": d.get("address-pool", ""),
            "disabled": d.get("disabled") == "true",
        }
        for d in rows
    ]


@guard
def create_dhcp_server(name, interface, address_pool):
    with api_connection() as api:
        res = api.get_resource("/ip/dhcp-server")
        if res.get(name=name):
            raise MikroTikError(f"DHCP server '{name}' sudah ada.")
        res.add(name=name, interface=interface, **{"address-pool": address_pool})
        return name


@guard
def set_dhcp_enabled(name, enabled):
    with api_connection() as api:
        res = api.get_resource("/ip/dhcp-server")
        rows = res.get(name=name)
        if not rows:
            raise MikroTikError(f"DHCP server '{name}' tidak ditemukan.")
        res.call("enable" if enabled else "disable", {"id": rows[0]["id"]})


@guard
def delete_dhcp_server(name):
    with api_connection() as api:
        res = api.get_resource("/ip/dhcp-server")
        rows = res.get(name=name)
        if not rows:
            raise MikroTikError(f"DHCP server '{name}' tidak ditemukan.")
        res.remove(id=rows[0]["id"])


@guard
def add_dhcp_network(network_subnet, gateway, dns_server=""):
    """/ip dhcp-server network — syarat DHCP bisa membagikan alamat."""
    with api_connection() as api:
        res = api.get_resource("/ip/dhcp-server/network")
        if res.get(address=network_subnet):
            raise MikroTikError(f"DHCP network {network_subnet} sudah ada.")
        params = {"address": network_subnet, "gateway": gateway}
        if dns_server:
            params["dns-server"] = dns_server
        res.add(**params)
        return network_subnet


# ===================== Hotspot user profile =====================
@guard
def update_hotspot_user_profile(name, address_pool=None, shared_users=None):
    with api_connection() as api:
        res = api.get_resource("/ip/hotspot/user/profile")
        rows = res.get(name=name)
        if not rows:
            raise MikroTikError(f"Profile hotspot '{name}' tidak ditemukan.")
        params = {}
        if address_pool is not None:
            params["address-pool"] = address_pool
        if shared_users is not None:
            params["shared-users"] = str(shared_users)
        if params:
            res.set(id=rows[0]["id"], **params)
        return name


# ===================== PPPoE server =====================
@guard
def update_pppoe_server(server_id, default_profile=None):
    with api_connection() as api:
        res = api.get_resource("/interface/pppoe-server/server")
        params = {}
        if default_profile is not None:
            params["default-profile"] = default_profile
        if params:
            res.set(id=server_id, **params)


# ===================== DNS =====================
def get_dns():
    with api_connection() as api:
        rows = api.get_resource("/ip/dns").get()
    if not rows:
        return {}
    r = rows[0]
    return {"servers": r.get("servers", ""), "dynamic_servers": r.get("dynamic-servers", "")}


@guard
def set_dns(servers):
    with api_connection() as api:
        api.get_resource("/ip/dns").set(servers=servers)
        return servers


# ===================== Service (keamanan) =====================
def list_services():
    with api_connection() as api:
        rows = api.get_resource("/ip/service").get()
    return [
        {
            "name": s.get("name", ""),
            "port": s.get("port", ""),
            "disabled": s.get("disabled") == "true",
            "address": s.get("address", ""),
        }
        for s in rows
    ]


@guard
def set_service_disabled(name, disabled):
    with api_connection() as api:
        res = api.get_resource("/ip/service")
        rows = res.get(name=name)
        if not rows:
            raise MikroTikError(f"Layanan '{name}' tidak ditemukan.")
        res.call("disable" if disabled else "enable", {"id": rows[0]["id"]})


# ===================== Quick Setup: blank router -> Hotspot + PPPoE =====================
def _net(ipnet, base):
    n = ipaddress.ip_network(ipnet, strict=False)
    return n.network_address + base


def _try(fn):
    try:
        fn()
        return "ok"
    except MikroTikError as exc:
        m = str(exc).lower()
        if "sudah ada" in m or "already" in m or "sudah menjadi" in m:
            return "ok (sudah ada sebelumnya)"
        raise


def ensure_address_on(interface, cidr):
    with api_connection() as api:
        if api.get_resource("/ip/address").get(address=cidr):
            return "sudah ada"
    add_address(interface, cidr)
    return cidr


def fix_hotspot_profile_pool(pool):
    with api_connection() as api:
        res = api.get_resource("/ip/hotspot/user/profile")
        rows = res.get(name="default")
        if rows:
            res.set(id=rows[0]["id"], **{"address-pool": pool})
            return "default -> " + pool
        return "profil default tidak ada"


def ensure_dhcp_client(interface):
    with api_connection() as api:
        rows = api.get_resource("/ip/dhcp-client").get(interface=interface)
        if rows:
            row = rows[0]
            if str(row.get("disabled", "false")).lower() in ("true", "yes"):
                api.get_resource("/ip/dhcp-client").set(id=row["id"], disabled="no")
                return "diaktifkan"
            return "sudah ada"
    with api_connection() as api:
        api.get_resource("/ip/dhcp-client").add(interface=interface, disabled="no")
        return interface


def ensure_default_route(gateway):
    with api_connection() as api:
        rows = api.get_resource("/ip/route").get(**{"dst-address": "0.0.0.0/0"})
        if any(r.get("gateway") == gateway for r in rows):
            return "sudah ada"
    with api_connection() as api:
        api.get_resource("/ip/route").add(**{"dst-address": "0.0.0.0/0"}, gateway=gateway)
        return gateway


def ensure_masquerade(wan):
    with api_connection() as api:
        rows = api.get_resource("/ip/firewall/nat").get(
            chain="srcnat", action="masquerade", **{"out-interface": wan}
        )
        if rows:
            return "sudah ada"
    with api_connection() as api:
        api.get_resource("/ip/firewall/nat").add(
            chain="srcnat", action="masquerade", **{"out-interface": wan}
        )
        return wan


def mikrotik_create_ppp_profile(name, rate_limit, local_address, remote_address):
    """Buat profile PPPoE pakai fungsi mikrotik.create_profile (skip bila sudah ada)."""
    import mikrotik
    try:
        mikrotik.create_profile(name, rate_limit=rate_limit,
                                local_address=local_address, remote_address=remote_address)
        return name
    except mikrotik.MikroTikError as exc:
        if "sudah ada" in str(exc).lower():
            return "sudah ada"
        raise


def get_hotspot_trial(server_name):
    with api_connection() as api:
        servers = api.get_resource("/ip/hotspot").get(name=server_name)
        if not servers:
            raise MikroTikError("Server Hotspot tidak ditemukan.")
        profile_name = servers[0].get("profile", "default")
        profiles = api.get_resource("/ip/hotspot/profile").get(name=profile_name)
        if not profiles:
            raise MikroTikError("Profil server Hotspot tidak ditemukan.")
        profile = profiles[0]
        methods = profile.get("login-by", "").split(",")
        users = api.get_resource("/ip/hotspot/user/profile").get()
        return {"server_profile": profile_name, "enabled": "trial" in methods,
                "limit": profile.get("trial-uptime-limit", "15m"),
                "reset": profile.get("trial-uptime-reset", "1d"),
                "user_profile": profile.get("trial-user-profile", "default"),
                "profiles": [x.get("name") for x in users if x.get("name")]}


def set_hotspot_trial(server_name, enabled, limit, reset, user_profile):
    import re
    for label, value in (("Durasi", limit), ("Jeda reset", reset)):
        if not (re.fullmatch(r"[1-9][0-9]{0,4}[mhd]", value) or re.fullmatch(r"(?:[0-9]+d)?[0-9]{1,3}:[0-5][0-9]:[0-5][0-9]", value)) or value in ("00:00:00", "0:00:00") :
            raise MikroTikError(label + " harus berupa angka positif diikuti m, h, atau d (contoh 15m, 1d).")
    with api_connection() as api:
        servers = api.get_resource("/ip/hotspot").get(name=server_name)
        if not servers:
            raise MikroTikError("Server Hotspot tidak ditemukan.")
        resource = api.get_resource("/ip/hotspot/profile")
        rows = resource.get(name=servers[0].get("profile", "default"))
        if not rows:
            raise MikroTikError("Profil server Hotspot tidak ditemukan.")
        if not api.get_resource("/ip/hotspot/user/profile").get(name=user_profile):
            raise MikroTikError("Profil pengguna trial tidak ditemukan.")
        row = rows[0]
        methods = [x for x in row.get("login-by", "").split(",") if x and x != "trial"]
        if enabled:
            methods.append("trial")
        if not methods:
            raise MikroTikError("Minimal satu metode login harus tetap aktif.")
        resource.set(id=row["id"], **{"login-by": ",".join(methods), "trial-uptime-limit": limit,
                                      "trial-uptime-reset": reset, "trial-user-profile": user_profile})
        return row.get("name", "default")


def install_hotspot_login(server_name, ftp_port=21, html_content=None):
    """Upload template melalui FTP, dengan cadangan di direktori router."""
    from ftplib import FTP
    from io import BytesIO
    from pathlib import Path
    from datetime import datetime
    import sys
    import uuid
    import config

    if config.demo_mode():
        return "Mode demo: unggah disimulasikan."
    port = int(ftp_port)
    if not 1 <= port <= 65535:
        raise MikroTikError("Port FTP harus antara 1 dan 65535.")
    with api_connection() as api:
        servers = api.get_resource("/ip/hotspot").get(name=server_name)
        if not servers:
            raise MikroTikError("Server Hotspot tidak ditemukan; template tidak dipasang.")
        profiles = api.get_resource("/ip/hotspot/profile").get(name=servers[0].get("profile", "default"))
        if not profiles:
            raise MikroTikError("Profil server Hotspot tidak ditemukan.")
        directory = profiles[0].get("html-directory", "hotspot")
    if not directory or any(part in ("", ".", "..") for part in directory.strip("/").split("/")):
        raise MikroTikError("Direktori HTML Hotspot tidak valid.")
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    template = base / "hotspot_template" / "login.html"
    settings = config.get_router_config()
    ftp = FTP()
    original_moved = False
    temp = ".login-new-" + uuid.uuid4().hex + ".html"
    backup = "login-backup-" + datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:8] + ".html"
    try:
        ftp.connect(settings["host"], port, timeout=12)
        ftp.login(settings["username"], settings["password"])
        ftp.cwd(directory)
        names = ftp.nlst()
        exists = any(name.rsplit("/", 1)[-1] == "login.html" for name in names)
        content = html_content if html_content is not None else template.read_bytes()
        ftp.storbinary("STOR " + temp, BytesIO(content))
        if exists:
            ftp.rename("login.html", backup)
            original_moved = True
        try:
            ftp.rename(temp, "login.html")
        except Exception:
            if original_moved:
                try:
                    ftp.rename(backup, "login.html")
                except Exception:
                    raise MikroTikError("Upload gagal dan pemulihan otomatis gagal; pulihkan " + backup + " secara manual.")
            raise
        return "Terpasang di " + directory + "/login.html" + ("; cadangan: " + backup if exists else "")
    except MikroTikError:
        raise
    except Exception as exc:
        raise MikroTikError("Upload FTP gagal; pastikan FTP dapat diakses dan akun memiliki izin. " + str(exc)) from exc
    finally:
        try:
            ftp.quit()
        except Exception:
            ftp.close()


def quick_setup(cfg):
    """Provision router kosong menjadi server Hotspot + PPPoE (idempotent)."""
    logs = []

    def run(step, fn):
        try:
            logs.append({"step": step, "ok": True, "detail": fn()})
        except Exception as exc:  # noqa: BLE001
            logs.append({"step": step, "ok": False, "detail": str(exc)})

    bridge = (cfg.get("bridge_name") or "bridge-lan").strip()
    pppoe_sub = cfg.get("pppoe_subnet") or "50.50.50.0/24"
    hot_sub = cfg.get("hotspot_subnet") or "192.168.88.0/24"
    wan = (cfg.get("wan_interface") or "ether1").strip()
    lan = cfg.get("lan_interfaces") or []
    if wan in lan:
        raise MikroTikError("Interface WAN tidak boleh dipilih sebagai LAN.")
    pppoe_pool = (cfg.get("pppoe_pool") or "pool-pppoe").strip()
    hot_pool = (cfg.get("hotspot_pool") or "pool-hotspot").strip()
    dns = (cfg.get("dns_server") or "1.1.1.1,8.8.8.8").strip()

    if cfg.get("identity"):
        with api_connection() as api:
            api.get_resource("/system/identity").set(name=cfg["identity"])

    wan_mode = (cfg.get("wan_mode") or "dhcp").strip().lower()
    if wan_mode == "static":
        wan_ip = (cfg.get("wan_ip") or "").strip()
        wan_gw = (cfg.get("wan_gateway") or "").strip()
        if wan_ip:
            cidr = wan_ip if "/" in wan_ip else f"{wan_ip}/24"
            run("IP WAN (statis)", lambda: ensure_address_on(wan, cidr))
        if wan_gw:
            run("Route default (WAN)", lambda: ensure_default_route(wan_gw))
    else:
        run("DHCP client WAN", lambda: ensure_dhcp_client(wan))

    run("Bridge", lambda: _try(lambda: create_bridge(bridge)))
    for itf in lan:
        run(f"Bridge port: {itf}", lambda itf=itf: _try(lambda: add_bridge_port(bridge, itf)))

    pppoe_mask = ipaddress.ip_network(pppoe_sub, strict=False).prefixlen
    hot_mask = ipaddress.ip_network(hot_sub, strict=False).prefixlen
    pppoe_ip = str(_net(pppoe_sub, 1))
    hot_ip = str(_net(hot_sub, 1))

    run("IP bridge (PPPoE)", lambda: ensure_address_on(bridge, f"{pppoe_ip}/{pppoe_mask}"))
    run("Pool PPPoE", lambda: _try(lambda: create_pool(
        pppoe_pool, f"{_net(pppoe_sub, 2)}-{ipaddress.ip_network(pppoe_sub, strict=False).broadcast_address - 1}")))
    for pname, rate in (("5/2", "5M/5M"), ("1M/1M", "1M/1M"), ("ISOLIR", "64k/64k")):
        run(f"Profile PPPoE: {pname}", lambda pname=pname, rate=rate: _try(
            lambda: mikrotik_create_ppp_profile(pname, rate, pppoe_ip, pppoe_pool)))

    pppoe_svc = (cfg.get("pppoe_service") or "PPPoE").strip()
    run("Server PPPoE", lambda: _try(lambda: create_pppoe_server(pppoe_svc, bridge)))

    run("IP bridge (Hotspot)", lambda: ensure_address_on(bridge, f"{hot_ip}/{hot_mask}"))
    run("Pool Hotspot", lambda: _try(lambda: create_pool(
        hot_pool, f"{_net(hot_sub, 10)}-{ipaddress.ip_network(hot_sub, strict=False).broadcast_address - 1}")))
    run("DHCP server (Hotspot)", lambda: _try(lambda: create_dhcp_server("dhcp-hotspot", bridge, hot_pool)))
    run("DHCP network (Hotspot)", lambda: _try(lambda: add_dhcp_network(hot_sub, hot_ip, dns)))

    hs_name = (cfg.get("hotspot_name") or "hotspot1").strip()
    run("Server Hotspot", lambda: _try(lambda: create_hotspot_server(hs_name, bridge, hot_pool)))
    run("Profile hotspot -> pool", lambda: fix_hotspot_profile_pool(hot_pool))

    run("NAT masquerade (WAN)", lambda: ensure_masquerade(wan))
    run("DNS global", lambda: set_dns(dns))
    return logs
