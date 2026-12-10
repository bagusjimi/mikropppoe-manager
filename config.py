import os

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

# Konfigurasi router MikroTik dibaca dari environment variable / file .env.
# Salin .env.example ke .env dan isi nilainya.


def get_router_config():
    return {
        "host": os.environ.get("ROUTER_HOST", "192.168.88.1"),
        "port": int(os.environ.get("ROUTER_API_PORT", "8728")),
        "username": os.environ.get("ROUTER_USER", "admin"),
        "password": os.environ.get("ROUTER_PASSWORD", ""),
    }