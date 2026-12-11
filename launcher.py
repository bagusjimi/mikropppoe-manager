"""Entry point untuk build .exe (PyInstaller).

Menjalankan server. Bila .env belum ada, dibuat dari .env.example; pengaturan
router diisi lewat halaman web (/setup) saat pertama kali dibuka.
"""
import os
import shutil
import sys


def exe_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def resource_dir():
    if getattr(sys, "frozen", False):
        return sys._MEIPASS
    return os.path.dirname(os.path.abspath(__file__))


def main():
    base = exe_dir()
    os.chdir(base)

    env_path = os.path.join(base, ".env")
    if not os.path.exists(env_path):
        example = os.path.join(resource_dir(), ".env.example")
        if os.path.exists(example):
            shutil.copyfile(example, env_path)
        print("[SETUP] Pengaturan router akan diisi lewat browser.")

    os.environ.setdefault("PORT", "5000")
    os.environ.setdefault("OPEN_BROWSER", "1")

    port = os.environ["PORT"]
    print("=" * 50)
    print(f" Server: http://localhost:{port}")
    print(" Browser akan terbuka otomatis. Tutup jendela ini untuk berhenti.")
    print("=" * 50)

    from app import run_server

    run_server()


if __name__ == "__main__":
    main()
