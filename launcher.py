"""Entry point untuk build .exe (PyInstaller).

Menjalankan server dan menyiapkan .env di samping file .exe saat pertama kali.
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
        print("=" * 56)
        print(" File .env dibuat. Isi kredensial router, simpan,")
        print(" lalu jalankan aplikasi ini lagi.")
        print(" Lokasi:", env_path)
        print("=" * 56)
        try:
            if os.name == "nt":
                os.startfile(env_path)  # type: ignore[attr-defined]
        except OSError:
            pass
        input("Tekan Enter untuk keluar...")
        return

    os.environ.setdefault("PORT", "5000")
    os.environ.setdefault("OPEN_BROWSER", "1")

    from app import run_server

    run_server()


if __name__ == "__main__":
    main()
