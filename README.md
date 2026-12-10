# MikroPPPoE Manager

Aplikasi web sederhana untuk manajemen **user PPPoE MikroTik** melalui RouterOS API.
Cocok untuk ISP kecil / penyedia layanan yang ingin mengelola pelanggan PPPoE
dari dashboard web — tanpa harus buka Winbox.

## Fitur

- 📊 **Dashboard** — ringkasan total user, user online/offline, sesi aktif, statistik per service, user yang segera habis / sudah habis masa aktif.
- 👤 **Manajemen User PPPoE** — tambah, edit, aktifkan/nonaktifkan, reset password, hapus.
- 📡 **Sesi Aktif** — lihat user yang sedang online (IP, uptime, traffic) dan putuskan sesi.
- ⚙️ **Profile** — daftar profile/paket bandwidth yang tersedia.
- 📅 **Masa aktif otomatis** — set/perpanjang masa aktif per user; saat habis otomatis diisolir (ganti profile ke `ISOLIR`), dan otomatis pulih ketika diperpanjang.

## Masa Aktif Otomatis (Billing)

Setiap user bisa diberi tanggal berakhir masa aktif (tombol 📅 di halaman User).

Cara kerja:
1. Tanggal disimpan di database lokal `billing.db` (SQLite).
2. Scheduler berjalan di background tiap `EXPIRY_CHECK_INTERVAL` menit:
   - Jika `hari ini > tanggal berakhir` → user **diisolir** dan sesinya diputus.
     - `EXPIRY_ACTION=isolir` → profile diganti ke `ISOLIR_PROFILE` (default `ISOLIR`) — user tetap bisa konek tapi dibatasi.
     - `EXPIRY_ACTION=disable` → secret di-disable total.
   - Profile asli dicatat, sehingga saat masa aktif diperpanjang profile otomatis dikembalikan.
3. User yang dinonaktifkan **manual** oleh admin tidak ikut di-enable otomatis (hanya user yang diisolir sistem yang dipulihkan).
4. Pengecekan juga dijalankan langsung setiap kali admin menyimpan/memperpanjang masa aktif.

> Catatan: user tanpa data masa aktif (belum diset) **tidak akan disentuh** scheduler.

## Kebutuhan

- Python 3.8+
- RouterOS dengan service **API** aktif (port `8728`, atau forward dari penyedia).
  `ip service set api disabled=no`

## Instalasi

```bash
# 1. buat virtual environment (opsional tapi disarankan)
python3 -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate

# 2. install dependency
pip install -r requirements.txt

# 3. siapkan konfigurasi router
cp .env.example .env
# lalu isi ROUTER_HOST, ROUTER_API_PORT, ROUTER_USER, ROUTER_PASSWORD
```

> Catatan: bila tidak memakai `.env`, variabel bisa di-set langsung sebagai
> environment variable dengan nama yang sama.

## Menjalankan

```bash
python app.py
# ganti port bila perlu:
PORT=8080 python app.py
```

Config otomatis dibaca dari `.env` (via python-dotenv) — tidak perlu export manual.
Lalu buka **http://localhost:5000** (atau port yang dipilih).

### Variabel masa aktif (opsional, di `.env`)
| Variabel | Default | Keterangan |
|---|---|---|
| `EXPIRY_ACTION` | `isolir` | Aksi saat habis: `isolir` (ganti profile) atau `disable` |
| `ISOLIR_PROFILE` | `ISOLIR` | Nama profile isolir |
| `EXPIRY_CHECK_INTERVAL` | `60` | Interval cek otomatis (menit) |
| `AUTO_EXPIRY_ENABLED` | `1` | `0` untuk mematikan scheduler |
| `KICK_ON_ISOLIR` | `1` | Putuskan sesi saat diisolir |

## Keamanan

- Aplikasi ini **belum punya autentikasi** untuk halaman webnya. Jangan expose
  langsung ke internet tanpa dipasang reverse-proxy ber-login (contoh: Caddy
  basic-auth, Nginx + htpasswd, atau Auth0).
- Sebaiknya batasi akses ke port API MikroTik hanya dari IP server aplikasi:
  ```
  /ip service set api address=IP_SERVER
  ```
- Ganti password admin MikroTik dari default.

## Struktur

```
app.py            # route & API JSON
mikrotik.py       # wrapper RouterOS API (PPPoE)
billing.py        # logika masa aktif + scheduler isolir otomatis
database.py       # penyimpanan masa aktif (SQLite: billing.db)
config.py         # baca config dari env
templates/        # halaman web (Jinja2)
static/style.css  # styling
billing.db        # database masa aktif (dibuat otomatis, gitignored)
```