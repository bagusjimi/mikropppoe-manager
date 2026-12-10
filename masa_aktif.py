"""Logika masa aktif ala Mikhmon: data disimpan di comment PPP secret pada router.

Format comment:  expire=YYYY-MM-DD | <catatan>
Agent script di router yang menegakkan isolir/pulih. Server hanya baca/tulis.
"""
import os
from datetime import date, datetime, timedelta

import mikrotik

ISOLIR_PROFILE = os.environ.get("ISOLIR_PROFILE", "ISOLIR")
_MARK = "expire="


def today():
    return date.today()


def parse_expires(comment):
    if not comment:
        return None
    i = comment.find(_MARK)
    if i < 0:
        return None
    try:
        return datetime.strptime(comment[i + len(_MARK):i + len(_MARK) + 10], "%Y-%m-%d").date()
    except ValueError:
        return None


def parse_note(comment):
    if not comment:
        return ""
    i = comment.find(_MARK)
    if i < 0:
        return comment.strip()
    rest = comment[i + len(_MARK) + 10:]
    rest = rest.split(";")[0].strip()
    if rest.startswith("|"):
        rest = rest[1:].strip()
    return rest


def parse_original_profile(comment):
    if not comment:
        return ""
    i = comment.find("prof=")
    if i >= 0:
        return comment[i + 5:].split(";")[0].strip()
    # format lama: "... | original_profile=5/2 | ISOLATED on ..."
    j = comment.find("original_profile=")
    if j >= 0:
        val = comment[j + len("original_profile="):]
        return val.split("|")[0].split(";")[0].strip()
    return ""


def _fallback_profile():
    """Profil normal untuk pemulihan bila profil asli tidak tercatat.

    Urutan: env DEFAULT_PROFILE -> profil non-ISOLIR terbanyak di router.
    """
    env = os.environ.get("DEFAULT_PROFILE", "").strip()
    if env:
        return env
    try:
        users = mikrotik.list_users(service=None)
    except Exception:  # noqa: BLE001
        return ""
    counts = {}
    for u in users:
        p = u.get("profile", "")
        if p and p != ISOLIR_PROFILE:
            counts[p] = counts.get(p, 0) + 1
    if not counts:
        return ""
    return max(counts, key=counts.get)


def _restore_profile(secret):
    """Tentukan profil tujuan pemulihan bila user sedang ISOLIR."""
    original = parse_original_profile(secret.get("comment", ""))
    return original or _fallback_profile()


def build_comment(note, expires_date):
    base = f"{_MARK}{expires_date.isoformat()}"
    note = (note or "").strip()
    if note:
        base += f" | {note}"
    return base


def status(secret):
    comment = secret.get("comment", "")
    expires = parse_expires(comment)
    d = (expires - today()).days if expires else None
    return {
        "expires_at": expires.isoformat() if expires else "",
        "days_left": d,
        "expired": d is not None and d < 0,
        "isolated": secret.get("profile", "") == ISOLIR_PROFILE,
        "original_profile": parse_original_profile(comment),
        "note": parse_note(comment),
    }


def _try_run_agent():
    try:
        mikrotik.run_expiry_agent()
    except Exception as exc:  # noqa: BLE001
        print(f"[masa_aktif] agent belum terpasang / gagal jalan: {exc}")


def set_expiry(name, expires_date, note=None):
    secret = mikrotik.get_secret(name)
    if not secret:
        raise mikrotik.MikroTikError(f"User '{name}' tidak ditemukan di router.")
    old_comment = secret.get("comment", "")
    if note is None:
        note = parse_note(old_comment)
    if expires_date >= today() and secret.get("profile", "") == ISOLIR_PROFILE:
        restore_to = _restore_profile(secret)
        if restore_to:
            mikrotik.set_secret_profile(secret["id"], restore_to)
    mikrotik.set_secret_comment(secret["id"], build_comment(note, expires_date))
    _try_run_agent()
    # Sesi PPPoE yang sedang aktif masih memakai profil lama; putus agar restart dgn profil benar.
    mikrotik.kick_sessions_by_name(name)
    return status(mikrotik.get_secret(name))


def extend(name, days):
    secret = mikrotik.get_secret(name)
    if not secret:
        raise mikrotik.MikroTikError(f"User '{name}' tidak ditemukan di router.")
    cur = parse_expires(secret.get("comment", ""))
    base = today()
    if cur and cur > base:
        base = cur
    return set_expiry(name, base + timedelta(days=days))


def remove_expiry(name):
    secret = mikrotik.get_secret(name)
    if not secret:
        raise mikrotik.MikroTikError(f"User '{name}' tidak ditemukan di router.")
    note = parse_note(secret.get("comment", ""))
    if secret.get("profile", "") == ISOLIR_PROFILE:
        restore_to = _restore_profile(secret)
        if restore_to:
            mikrotik.set_secret_profile(secret["id"], restore_to)
    mikrotik.set_secret_comment(secret["id"], note)
    # Putus sesi lama supaya profil normal benar-benar berlaku (bukan sesi ISOLIR lama).
    mikrotik.kick_sessions_by_name(name)