import hmac
import os
import secrets

try:
    from dotenv import load_dotenv, set_key
    load_dotenv()
except ImportError:
    set_key = None

# Konfigurasi router MikroTik dibaca dari environment variable / file .env.
# Lokasi .env mengikuti direktori kerja (samping exe / folder proyek).
ENV_PATH = os.path.join(os.getcwd(), ".env")

# Kata sandi ini dianggap "belum diisi" (nilai default/placeholder).
UNSET_PASSWORDS = {"", "ganti_password", "1234", "123", "password", "admin"}


def get_router_config():
    return {
        "host": os.environ.get("ROUTER_HOST", "192.168.88.1"),
        "port": int(os.environ.get("ROUTER_API_PORT", "8728")),
        "username": os.environ.get("ROUTER_USER", "admin"),
        "password": os.environ.get("ROUTER_PASSWORD", ""),
    }


def demo_mode():
    """Mode Demo: aplikasi memakai simulator router, tidak menyentuh router asli."""
    return os.environ.get("DEMO_MODE", "0") == "1"


def set_demo_mode(enabled):
    val = "1" if enabled else "0"
    os.environ["DEMO_MODE"] = val
    if set_key is not None:
        set_key(ENV_PATH, "DEMO_MODE", val, quote_mode="never")


def is_setup_complete():
    """True bila konfigurasi router sudah diisi (bukan placeholder), atau Mode Demo aktif."""
    if demo_mode():
        return True
    cfg = get_router_config()
    password = (cfg["password"] or "").strip()
    return bool(password and password not in UNSET_PASSWORDS) and bool(cfg["host"].strip())


def save_env_config(host, port, username, password):
    """Simpan konfigurasi router ke file .env dan environment saat ini."""
    values = {
        "ROUTER_HOST": host,
        "ROUTER_API_PORT": str(int(port)),
        "ROUTER_USER": username,
        "ROUTER_PASSWORD": password,
    }
    for key, value in values.items():
        os.environ[key] = value
        if set_key is not None:
            set_key(ENV_PATH, key, value, quote_mode="never")
    return ENV_PATH


# ------------------------- Autentikasi aplikasi -------------------------
# Kredensial login aplikasi (bukan kredensial router). Ubah lewat .env:
#   APP_USERNAME=admin
#   APP_PASSWORD=rahasia
def app_username():
    return os.environ.get("APP_USERNAME", "admin")


def app_password():
    return os.environ.get("APP_PASSWORD", "admin")


def app_auth_is_default():
    return app_username() == "admin" and app_password() == "admin"


def verify_app_login(username, password):
    return (
        hmac.compare_digest(str(username), app_username())
        and hmac.compare_digest(str(password), app_password())
    )


def set_app_credentials(username, password):
    """Simpan kredensial login aplikasi ke environment & .env."""
    os.environ["APP_USERNAME"] = username
    os.environ["APP_PASSWORD"] = password
    if set_key is not None:
        set_key(ENV_PATH, "APP_USERNAME", username, quote_mode="never")
        set_key(ENV_PATH, "APP_PASSWORD", password, quote_mode="never")


def secret_key():
    key = os.environ.get("SECRET_KEY", "")
    if key:
        return key
    key = secrets.token_hex(32)
    os.environ["SECRET_KEY"] = key
    if set_key is not None:
        try:
            set_key(ENV_PATH, "SECRET_KEY", key, quote_mode="never")
        except Exception:
            pass
    return key