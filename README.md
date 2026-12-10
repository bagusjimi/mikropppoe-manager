# MikroPPPoE Manager

Aplikasi web sederhana untuk manajemen **user PPPoE MikroTik** melalui RouterOS API.
Cocok untuk ISP kecil / penyedia layanan yang ingin mengelola pelanggan PPPoE
dari dashboard web — tanpa harus buka Winbox.

## Fitur

- 📊 **Dashboard** — ringkasan total user, user online/offline, sesi aktif, statistik per service.
- 👤 **Manajemen User PPPoE** — tambah, edit, aktifkan/nonaktifkan, reset password, hapus.
- 📡 **Sesi Aktif** — lihat user yang sedang online (IP, uptime, traffic) dan putuskan sesi.
- ⚙️ **Profile** — daftar profile/paket bandwidth yang tersedia.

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
# baca config dari .env / environment
export $(grep -v '^#' .env | xargs)   # sederhana, atau pakai tool dotenv

python app.py
```

Lalu buka **http://localhost:5000**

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
config.py         # baca config dari env
templates/        # halaman web (Jinja2)
static/style.css  # styling
```