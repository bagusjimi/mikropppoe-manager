"""Penyimpanan data masa aktif (billing) user PPPoE — SQLite."""
import os
import sqlite3
from contextlib import contextmanager

DB_PATH = os.environ.get("BILLING_DB", os.path.join(os.path.dirname(__file__), "billing.db"))


@contextmanager
def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    with get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS subscriptions (
                user_name       TEXT PRIMARY KEY,
                expires_at      TEXT NOT NULL,      -- format YYYY-MM-DD (aktif s/d akhir hari)
                original_profile TEXT DEFAULT '',   -- profile asli sebelum diisolir
                isolated        INTEGER DEFAULT 0,  -- 1 = sudah diisolir sistem
                updated_at      TEXT
            )
            """
        )


def get_subscription(name):
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM subscriptions WHERE user_name = ?", (name,)
        ).fetchone()
        return dict(row) if row else None


def upsert_subscription(name, expires_at, original_profile=None):
    with get_conn() as conn:
        existing = conn.execute(
            "SELECT * FROM subscriptions WHERE user_name = ?", (name,)
        ).fetchone()
        if existing:
            if original_profile is not None:
                conn.execute(
                    "UPDATE subscriptions SET expires_at=?, original_profile=?, updated_at=datetime('now') WHERE user_name=?",
                    (expires_at, original_profile, name),
                )
            else:
                conn.execute(
                    "UPDATE subscriptions SET expires_at=?, updated_at=datetime('now') WHERE user_name=?",
                    (expires_at, name),
                )
        else:
            conn.execute(
                "INSERT INTO subscriptions (user_name, expires_at, original_profile, isolated, updated_at) "
                "VALUES (?, ?, ?, 0, datetime('now'))",
                (name, expires_at, original_profile or ""),
            )


def set_isolated(name, isolated, original_profile=None):
    with get_conn() as conn:
        if original_profile is not None:
            conn.execute(
                "UPDATE subscriptions SET isolated=?, original_profile=?, updated_at=datetime('now') WHERE user_name=?",
                (1 if isolated else 0, original_profile, name),
            )
        else:
            conn.execute(
                "UPDATE subscriptions SET isolated=?, updated_at=datetime('now') WHERE user_name=?",
                (1 if isolated else 0, name),
            )


def list_subscriptions():
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM subscriptions").fetchall()
        return {r["user_name"]: dict(r) for r in rows}


def delete_subscription(name):
    with get_conn() as conn:
        conn.execute("DELETE FROM subscriptions WHERE user_name = ?", (name,))