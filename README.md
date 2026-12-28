# MikroPPPoE Manager

Aplikasi web sederhana untuk manajemen **user PPPoE MikroTik** melalui RouterOS API.
Cocok untuk ISP kecil / penyedia layanan yang ingin mengelola pelanggan PPPoE
dari dashboard web — tanpa harus buka Winbox.

## Fitur

- 🚀 **Wizard setup pertama kali** — isi alamat, port API, username & password router langsung dari halaman web; tidak perlu mengedit file konfigurasi apa pun.
- 📊 **Dashboard** — ringkasan total user, user online/offline, sesi aktif, statistik per service, user yang segera habis / sudah habis masa aktif.
- 👤 **Manajemen User PPPoE** — tambah, edit, aktifkan/nonaktifkan, reset password, hapus.
- 📶 **Manajemen Hotspot** — satu aplikasi untuk Hotspot & PPPoE: user hotspot (CRUD), profile, batas waktu/kuota, sesi aktif + putus, masa aktif & isolir otomatis.
- 📡 **Sesi Aktif** — lihat user yang sedang online (IP, uptime, traffic) dan putuskan sesi.
- ⚙️ **Profile** — daftar profile/paket bandwidth yang tersedia.
- 📅 **Masa aktif otomatis** — set/perpanjang masa aktif per user; saat habis otomatis diisolir (ganti profile ke `ISOLIR`), dan otomatis pulih ketika diperpanjang.
- 🔐 **Login admin aplikasi** — halaman login ringan, ganti password lewat halaman Pengaturan, semua halaman & API terlindungi.
- 🖧 **Setup Jaringan / Quick Setup** — wizard konfigurasi router kosong (WAN DHCP atau IP statis, DHCP client, DNS, NAT) ala Winbox.
- 🎨 **Template Login Hotspot** — unduh `login.html` modern & ringan (satu file, dua tab: Username & Voucher) lengkap dengan pratinjau.
- 🎟 **Generator Voucher Hotspot** — buat 1–100 voucher sekaligus (username = password = kode acak), profile, masa aktif (mulai login pertama via `limit-uptime`), harga; lalu **cetak siap PDF (A4)** dengan pengaturan kolom, baris, margin, dan jarak kartu. Voucher yang batas waktu online-nya habis **dihapus otomatis** oleh agent router (sekali pakai).

## Riwayat Pelanggan (lokal)

Menu **Riwayat Pelanggan** mencakup dua tab, difilter berdasarkan layanan, periode, dan nama pelanggan:
- **Riwayat Sesi**: PPPoE dan Hotspot, mulai/perkiraan mulai dari uptime, terakhir terlihat, putus terdeteksi, durasi minimal, serta status pemantauan. Aplikasi mengambil snapshot sesi aktif melalui API router setiap 60 detik selama server berjalan, menggunakan satu koneksi per putaran. Ini bukan accounting RADIUS: sesi yang seluruhnya terjadi di antara dua snapshot atau saat aplikasi mati mungkin terlewat; kegagalan koneksi tidak dianggap logout. Status lama ditandai tidak diketahui.
- **Perubahan Akun**: tindakan administrasi yang berhasil melalui MikroManager (buat/ubah/hapus, aktif/nonaktif, reset password tanpa nilainya, masa aktif, putus sesi berdasarkan ID sesi dan jumlah voucher yang terkonfirmasi). Aktivitas dari Winbox, agent router yang berjalan sendiri, atau aplikasi lain tidak tercatat sebagai perubahan admin.
- Penyimpanan SQLite otomatis di `customer_history.sqlite3` di samping .env, terpisah menurut endpoint router (host/port) dan mode Demo. Jika router diganti tetapi host/port tetap sama, gunakan file berbeda dengan `HISTORY_DB_PATH`. Ubah lokasi database dengan variabel tersebut bila folder aplikasi tidak dapat ditulis. File riwayat tidak diunggah ke Cloudflare dan diabaikan Git; simpan dan cadangkan secara aman (tutup aplikasi sebelum menyalin file). Riwayat belum dihapus otomatis, sehingga pemilik dapat menentukan kebijakan retensinya.
- Tidak menyimpan password, isi browsing, IP/MAC, atau catatan pelanggan. Nama akun Hotspot yang merupakan kode voucher (atau tidak dapat diverifikasi) diberi label tersamarkan; pencatatan batch hanya menyimpan jumlah yang berhasil, bukan kode. Username biasa dan nama admin tetap tercatat; gunakan hanya untuk administrasi pelanggan yang sah.
- Mulai merekam saat versi ini dijalankan. Tidak menarik atau merekonstruksi riwayat sebelum versi ini. Tidak perlu memasang/mengubah script, firewall, scheduler, atau konfigurasi RouterOS.

## Masa Aktif Otomatis (gaya Mikhmon — ditegakkan di ROUTER)

Aplikasi ini **kontroler tipis** seperti Mikhmon: **server tidak menyimpan/menegakkan masa aktif.**
Server hanya **menulis `expire=YYYY-MM-DD` ke `comment` user PPPoE di router**, lalu memasang
**script + scheduler** ke RouterOS. Penegakan (isolir & pulih) jalan **sepenuhnya di router**,
sehingga tetap bekerja walau aplikasi/server mati.

Cara pakai:
1. Klik **📅** pada user → set tanggal / `+7/+30/+90 hari`. Aplikasi menulis ke comment router, mis.
   `expire=2026-12-31 | catatan`.
2. Buka **Dashboard → "Script Isolir di Router" → Pasang / Update Script** (sekali saja).
   Ini memasang:
   - `/system script` **`app-pppoe-exp-check`** (cek semua secret)
   - `/system scheduler` **`app-run-pppoe-exp-check`** (interval `EXPIRY_INTERVAL`, default `10m`)
3. Setiap interval, script di router:
   - `hari ini > expire` → set profile ke `ISOLIR` + simpan `;prof=<profile asli>` + putus sesi.
   - tanggal diperpanjang tapi masih `ISOLIR` → **pulih otomatis** ke profile asli.
4. Atur dari **Dashboard → "Penanganan Jatuh Tempo (Isolir)"**:
   - **rate-limit** (mis. `64k/64k`, tombol cepat 64k/128k/256k),
   - **Pool IP** (`remote-address`, mis. `pool-pppoe`) dan **Gateway** (`local-address`, mis. `50.50.50.1`)
     — **wajib diisi** agar user isolir tetap mendapat IP (sama seperti profil normal).
   Nilai disimpan ke profil `ISOLIR` di router.

> Saat **hapus masa aktif / perpanjang / set**, user yang sedang `ISOLIR` otomatis dikembalikan ke profil normalnya
> (dari `;prof=` atau `original_profile=`; jika tak tercatat pakai `DEFAULT_PROFILE` / profil non-ISOLIR terbanyak).
> **Sesi aktif diputus sekali** agar client reconnect dengan profil yang benar — sesi PPPoE tidak otomatis
> berganti profil saat secret diubah, jadi tanpa kick client akan tetap terlihat di `ISOLIR`/64k.
>
> User tanpa `expire=` di comment **tidak disentuh**.
> Profile `ISOLIR` harus ada di router (aplikasi mengelola `rate-limit`/pool/gateway-nya dari dashboard).

## Kebutuhan

- Python 3.8+
- RouterOS **6.44 atau lebih baru** (6.4x, 6.49.x, dan semua **7.x**) — lihat
  [Kompatibilitas RouterOS](#kompatibilitas-routeros).
- Service **API** di router aktif (port `8728`, atau hasil forward dari penyedia):
  `ip service set api disabled=no`

## Kompatibilitas RouterOS

Target dukungan mencakup **RouterOS 6.44–6.49.x dan 7.x**. Agent PPPoE dan
Hotspot membaca tanggal seperti `jan/09/2025` (6.x dan 7 lama) atau `2025-01-09`
(7.10+). Bila format jam router tidak dikenali, agent berhenti sebelum mengubah akun.

### Memperbarui dan memeriksa agent

1. Cadangkan konfigurasi router dan pertahankan file lokal `.env`. Periksa tanggal,
   zona waktu router dan server, serta ketersediaan profil ISOLIR.
2. Setelah aplikasi diperbarui, buka Dashboard dan klik **Pasang / Update Script**
   untuk PPPoE dan Hotspot masing-masing. Pemasangan mengatur interval ke 10 menit
   secara default. Periksa kembali interval jika sebelumnya memakai jadwal khusus.
3. Uji di router lab untuk setiap versi yang dipakai. Agent memproses seluruh akun.
   Gunakan akun uji yang kedaluwarsa kemarin dan akun yang berakhir hari ini.
   Jalankan kedua agent dan periksa log. Hanya akun kemarin yang seharusnya
   diisolir. Edit catatan lalu perpanjang akun itu. Pastikan profil PPPoE kembali
   seperti semula dan Hotspot aktif kembali. Periksa juga setelah satu siklus scheduler.
4. Edit catatan voucher uji dan pastikan `;voucher=1` tetap ada. Periksa bahwa
   voucher dihapus setelah batas uptime tercapai. Jika pembuatan terputus,
   cetak hanya hasil terkonfirmasi dan periksa kode yang ditandai di router
   sebelum mengganti sisanya.

Jalankan `python -m unittest -v` untuk menguji API dengan simulator dan memeriksa
indeks tanggal dalam source agent. Simulator tidak mengeksekusi bahasa RouterOS.

| Fitur | Resource yang dipakai |
|---|---|
| Manajemen user PPPoE (CRUD, aktif/nonaktif, reset password) | `/ppp secret` |
| Profile & rate-limit (termasuk profil `ISOLIR`) | `/ppp profile` |
| Sesi aktif (daftar, trafik, putus sesi) | `/ppp active`, `/interface` |
| Agent isolir otomatis (script + scheduler) | `/system script`, `/system scheduler` |

**Kenapa minimal 6.44?** Script isolir yang dipasang di router menggunakan sintaks
**dictionary + operator `->`** (mis. `$ml->["jan"]`), yang baru tersedia sejak **RouterOS 6.44**.

Catatan tambahan:
- Di RouterOS **6.x**, `/ppp active` **tidak mengisi** kolom `bytes-in/bytes-out`, sehingga aplikasi
  menghitung trafik sesi dari `/interface` (sudah ditangani di kode — tab **Sesi** tetap menampilkan trafik).
- Di **7.x** pastikan service `api` aktif (bukan hanya `api-ssl`), lalu sesuaikan `ROUTER_API_PORT` bila perlu.
- RouterOS **di bawah 6.44** tidak didukung langsung untuk agent isolir (script memakai sintaks lama).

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

## Menjalankan di Windows (paling mudah)

1. Install **Python 3** dari <https://www.python.org/downloads/> — saat instalasi **centang “Add Python to PATH”**.
2. Unduh proyek ini (klik **Code → Download ZIP**, ekstrak) atau `git clone`.
3. **Klik dua kali `start.bat`**. Pertama kali dijalankan, skrip otomatis:
   - membuat `venv` dan memasang dependency,
   - menyalin `.env.example` → `.env` (jika belum ada).
4. Browser otomatis terbuka di **http://localhost:5000**. Di **halaman pertama (setup)** isi
   **alamat router, port API, username, dan password** router kamu, lalu klik **Simpan & Masuk**.
5. Selesai — aplikasi langsung masuk dashboard. Tutup jendela CMD untuk menghentikan server.

> Ganti port: `set PORT=8080` lalu jalankan `start.bat`.
> Jika perintah `python` membuka Microsoft Store, install Python dari python.org dan centang “Add to PATH”.
> Mengubah koneksi router di kemudian hari: menu **🔧 Pengaturan Router** di sidebar.

## Versi .exe (tanpa install Python)

Build `.exe` dibuat **otomatis oleh GitHub Actions** di runner Windows — komputer user tidak perlu install Python.

Cara mendapatkan:
1. Buka tab **Actions** repo → workflow **“Build Windows EXE”** → pilih run terbaru (centang hijau).
2. Unduh artifact **`MikroPPPoE-windows`** (zip berisi `MikroPPPoE.exe`), lalu ekstrak.
3. Atau unduh langsung dari tab **Releases** (rilis bertag `v*` melampirkan `MikroPPPoE.exe`).
4. **Klik dua kali `MikroPPPoE.exe`** — browser otomatis terbuka. Bila `.env` belum ada, aplikasi
   menampilkan **halaman setup**: isi alamat router, port API, username, dan password → **Simpan & Masuk**.
5. Selesai — aplikasi langsung masuk dashboard. **Tidak perlu mengedit file apa pun.**

Untuk rilis: buat tag `v1.0.0` (`git tag v1.0.0 && git push origin v1.0.0`) → `.exe` otomatis dilampirkan ke **Releases**.

> Windows SmartScreen bisa memperingatkan karena exe belum ditandatangani digital: pilih **More info → Run anyway**.

## Menjalankan (Linux/macOS/CLI)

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
| `ISOLIR_PROFILE` | `ISOLIR` | Nama profile isolir di router |
| `EXPIRY_INTERVAL` | `10m` | Interval scheduler di router (format RouterOS) |

> Server **tidak** menjalankan scheduler. Penegakan ada di router (lihat bagian di atas).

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
app.py            # route & API JSON (kontroler tipis)
mikrotik.py       # wrapper RouterOS API + pemasang script agent isolir
masa_aktif.py     # baca/tulis expire= di comment router (tanpa DB/scheduler)
hotspot.py        # manajemen hotspot + agent isolir
voucher.py        # generator voucher hotspot (limit-uptime, username = password = kode)
network.py        # setup jaringan / quick setup WAN
config.py         # baca config + kredensial login aplikasi dari env
launcher.py       # entry point untuk build .exe (PyInstaller)
start.bat         # peluncur sekali-klik untuk Windows
templates/        # halaman web (Jinja2)
hotspot_template/ # template login hotspot siap unggah ke router
static/style.css  # styling
.github/workflows # build otomatis .exe (GitHub Actions)
```

Di router dipasang oleh aplikasi (gaya Mikhmon):
```
/system script     app-pppoe-exp-check        # cek expire & isolir/pulih
/system scheduler  app-run-pppoe-exp-check    # pemicu berkala (EXPIRY_INTERVAL)
```
## Kontribusi

Kontribusi terbuka untuk siapa saja:

1. Fork repo ini, lalu buat branch fitur (`git checkout -b fitur/nama-fitur`).
2. Commit perubahan dan push ke branch tersebut.
3. Buat Pull Request.

Untuk laporan bug atau usulan fitur, silakan buka **Issue**.

## Lisensi

Dirilis di bawah lisensi **MIT** — bebas digunakan, diubah, dan didistribusikan.
Lihat berkas [LICENSE](LICENSE) untuk detail.
