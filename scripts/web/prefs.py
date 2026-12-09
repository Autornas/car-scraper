"""
web/prefs.py — each signed-in user's own settings, kept in the user_prefs
table so they follow them to other devices.

    theme    "auto" (follow the device), "light" or "dark"

GET/PATCH /api/v1/me/prefs (web/api.py) read and change them; anyone signed
in may change their own and nobody else's. The browser keeps a copy so the
page opens in the right theme without a flash (frontend/public/theme.js).
"""

import json
import sqlite3
from datetime import datetime, timezone

from web import admin

THEMES = ("auto", "light", "dark")
DEFAULTS = {"theme": "auto"}
CHOICES = {"theme": THEMES}

PREFS_SCHEMA = """
CREATE TABLE IF NOT EXISTS user_prefs (
    email      TEXT PRIMARY KEY,
    prefs      TEXT NOT NULL,
    updated_at TEXT
);
"""


def clean_prefs(payload):
    """The settings in a save request, checked: only known keys with one of
    their allowed values. Raises ValueError with the reason otherwise."""
    cleaned = {}
    for key, value in payload.items():
        if key not in CHOICES:
            raise ValueError(f"Unknown setting: {str(key)[:40]}.")
        if value not in CHOICES[key]:
            raise ValueError(f"{key} must be one of: {', '.join(CHOICES[key])}.")
        cleaned[key] = value
    if not cleaned:
        raise ValueError("Nothing to save.")
    return cleaned


def load_prefs(email):
    prefs = dict(DEFAULTS)
    if not admin.DB_PATH.exists():
        return prefs
    connection = sqlite3.connect(admin.DB_PATH, timeout=5)
    try:
        connection.executescript(PREFS_SCHEMA)
        row = connection.execute("SELECT prefs FROM user_prefs WHERE email = ?",
                                 (email.lower(),)).fetchone()
    finally:
        connection.close()
    try:
        stored = json.loads(row[0]) if row else {}
    except ValueError:
        stored = {}
    if isinstance(stored, dict):
        # a value saved by an older version that is no longer allowed is ignored
        prefs.update({k: v for k, v in stored.items() if k in CHOICES and v in CHOICES[k]})
    return prefs


def save_prefs(email, payload):
    """Merge the checked settings into this user's saved ones; returns them all."""
    prefs = {**load_prefs(email), **clean_prefs(payload)}
    connection = sqlite3.connect(admin.DB_PATH, timeout=10)
    try:
        connection.executescript(PREFS_SCHEMA)
        connection.execute(
            """INSERT INTO user_prefs VALUES (?,?,?)
               ON CONFLICT(email) DO UPDATE SET prefs = excluded.prefs,
                                                updated_at = excluded.updated_at""",
            (email.lower(), json.dumps(prefs),
             datetime.now(timezone.utc).isoformat(timespec="seconds")))
        connection.commit()
    finally:
        connection.close()
    return prefs
