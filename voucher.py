"""Generator voucher hotspot: user dengan username = password = kode voucher.

Masa aktif voucher memakai limit-uptime RouterOS sehingga baru dihitung
setelah client login pertama kali (bukan sejak voucher dibuat).
"""
import secrets

import hotspot

# Tanpa karakter mirip: I, O, 0, 1 supaya mudah dibaca/diketik.
CHARSET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _generate_codes(count, length, prefix, existing):
    codes = []
    max_attempts = count * 100 + 1000
    for _ in range(max_attempts):
        if len(codes) == count:
            break
        code = prefix + "".join(secrets.choice(CHARSET) for _ in range(length))
        if code not in existing and code not in codes:
            codes.append(code)
    if len(codes) < count:
        raise ValueError(
            "Kode unik tidak cukup. Perbesar panjang kode atau kurangi jumlah voucher."
        )
    return codes


class BatchInterrupted(Exception):
    def __init__(self, made, uncertain, requested):
        super().__init__("Pembuatan voucher terhenti.")
        self.made = made
        self.uncertain = uncertain
        self.unattempted = requested - len(made) - 1


def generate(count=10, length=6, prefix="", profile="default", validity_days=0,
             price=0, note=""):
    try:
        count = int(count)
        length = int(length)
        validity_days = int(validity_days or 0)
        price = int(price or 0)
    except (TypeError, ValueError):
        raise ValueError("Jumlah, panjang kode, masa aktif, dan harga harus berupa angka.")

    if not 1 <= count <= 100:
        raise ValueError("Jumlah voucher harus 1–100.")
    if not 3 <= length <= 16:
        raise ValueError("Panjang kode harus 3–16 karakter.")
    prefix = (prefix or "").strip().upper()
    if prefix and not prefix.isalnum():
        raise ValueError("Prefix hanya boleh huruf atau angka.")
    if len(prefix) > 8:
        raise ValueError("Prefix maksimal 8 karakter.")
    profile = (profile or "default").strip()
    if not profile:
        raise ValueError("Profile hotspot wajib dipilih.")
    if not 0 <= validity_days <= 3650:
        raise ValueError("Masa aktif harus 0–3650 hari (0 = tanpa batas).")
    if price < 0:
        raise ValueError("Harga tidak boleh negatif.")
    note = (note or "").strip()

    existing = {u.get("name", "") for u in hotspot.list_users()}
    codes = _generate_codes(count, length, prefix, existing)

    limit_uptime = f"{validity_days}d" if validity_days > 0 else ""
    comment = (note + hotspot.VOUCHER_MARK) if note else hotspot.VOUCHER_MARK
    made = []
    for code in codes:
        try:
            hotspot.create_user(
                code, code, profile=profile, comment=comment, limit_uptime=limit_uptime,
            )
        except Exception as exc:
            # Router mungkin sudah menerima add sebelum koneksi terputus.
            raise BatchInterrupted(made, code, count) from exc
        made.append({
            "code": code,
            "profile": profile,
            "validity_days": validity_days,
            "limit_uptime": limit_uptime,
            "price": price,
            "note": note,
        })
    return made
