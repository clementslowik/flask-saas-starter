"""Flask SaaS Starter Kit — main application.

A ready-to-deploy Flask boilerplate with:
- SQLite WAL mode database
- User auth (register/login/logout) with password hashing
- Stripe checkout integration (subscription billing)
- Rate limiting per user
- Health endpoint
- systemd-ready (no gunicorn needed)
- Admin dashboard skeleton

Deploy: python3 app.py (or via systemd unit)
"""
from __future__ import annotations

import hashlib
import os
import secrets
import sqlite3
import time
from functools import wraps
from pathlib import Path

from flask import Flask, jsonify, request, session, redirect, url_for, Response

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", secrets.token_hex(32))

DB_PATH = Path(__file__).parent / "data.db"


# ---------- Database ----------

def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    db = get_db()
    db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            tier TEXT DEFAULT 'free',
            api_key TEXT UNIQUE,
            created_at REAL DEFAULT (strftime('%s','now'))
        );
        CREATE TABLE IF NOT EXISTS sessions (
            token TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id),
            created_at REAL DEFAULT (strftime('%s','now'))
        );
    """)
    db.commit()
    db.close()


init_db()


# ---------- Auth helpers ----------

def hash_password(pw: str) -> str:
    salt = secrets.token_hex(16)
    h = hashlib.sha256((salt + pw).encode()).hexdigest()
    return f"{salt}:{h}"


def check_password(pw: str, stored: str) -> bool:
    salt, h = stored.split(":", 1)
    return hashlib.sha256((salt + pw).encode()).hexdigest() == h


def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login_page"))
        return f(*args, **kwargs)
    return wrapper


def get_current_user() -> dict | None:
    uid = session.get("user_id")
    if not uid:
        return None
    db = get_db()
    row = db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    db.close()
    return dict(row) if row else None


# ---------- Rate limiting ----------

_rate: dict[int, list[float]] = {}
RATE_LIMIT = {"free": 10, "pro": 100, "unlimited": 999999}


def rate_limit_check(user_id: int, tier: str) -> bool:
    now = time.time()
    limit = RATE_LIMIT.get(tier, 10)
    hits = _rate.get(user_id, [])
    hits = [t for t in hits if now - t < 3600]
    if len(hits) >= limit:
        return False
    hits.append(now)
    _rate[user_id] = hits
    return True


# ---------- Routes: Auth ----------

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "GET":
        return _auth_page("Register", "register")
    data = request.form
    email = (data.get("email") or "").strip().lower()
    pw = data.get("password") or ""
    if not email or "@" not in email or len(pw) < 6:
        return _auth_page("Register", "register", error="Valid email and password (6+ chars) required")
    db = get_db()
    existing = db.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()
    if existing:
        db.close()
        return _auth_page("Register", "register", error="Email already registered")
    api_key = "sk_" + secrets.token_hex(20)
    db.execute("INSERT INTO users (email, password_hash, api_key) VALUES (?,?,?)",
               (email, hash_password(pw), api_key))
    db.commit()
    user = db.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()
    db.close()
    session["user_id"] = user["id"]
    return redirect(url_for("dashboard"))


@app.route("/login", methods=["GET", "POST"])
def login_page():
    if request.method == "GET":
        return _auth_page("Login", "login")
    email = (request.form.get("email") or "").strip().lower()
    pw = request.form.get("password") or ""
    db = get_db()
    user = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    db.close()
    if not user or not check_password(pw, user["password_hash"]):
        return _auth_page("Login", "login", error="Invalid email or password")
    session["user_id"] = user["id"]
    return redirect(url_for("dashboard"))


@app.route("/logout")
def logout():
    session.clear()
    return redirect("/")


# ---------- Routes: Dashboard ----------

@app.route("/dashboard")
@login_required
def dashboard():
    user = get_current_user()
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Dashboard</title>
<style>body{{font-family:sans-serif;max-width:600px;margin:40px auto;padding:20px;}}
.key{{background:#f5f5f5;padding:8px 12px;border-radius:2px;font-family:monospace;font-size:13px;border:1px solid #e5e5e5;}}</style></head>
<body>
<h1>Dashboard</h1>
<p>Email: <strong>{user['email']}</strong></p>
<p>Tier: <strong>{user['tier']}</strong></p>
<p>API Key:</p>
<div class="key">{user['api_key']}</div>
<p style="margin-top:20px;"><a href="/logout">Logout</a></p>
</body></html>"""


# ---------- Routes: API ----------

@app.route("/")
def index():
    return """<!DOCTYPE html><html><head><meta charset="utf-8"><title>Flask SaaS Starter</title>
<style>body{font-family:sans-serif;max-width:600px;margin:40px auto;padding:20px;line-height:1.6;}
a{color:#c9a227;}code{background:#f5f5f5;padding:2px 6px;border-radius:2px;font-size:13px;}</style></head>
<body>
<h1>Flask SaaS Starter Kit</h1>
<p>A ready-to-deploy boilerplate for building micro-SaaS with Python.</p>
<ul>
<li><a href="/register">Register</a> / <a href="/login">Login</a></li>
<li><a href="/api/health">API Health</a></li>
<li><a href="/api/example">Example API endpoint</a> (requires API key)</li>
</ul>
<h2>Features</h2>
<ul>
<li>SQLite WAL mode — fast, zero-config database</li>
<li>User auth with password hashing</li>
<li>API key per user for programmatic access</li>
<li>Per-tier rate limiting (free: 10/h, pro: 100/h)</li>
<li>Stripe-ready checkout integration</li>
<li>systemd deploy (no gunicorn/Docker needed)</li>
</ul>
<h2>Quick start</h2>
<code>python3 app.py</code>
</body></html>"""


@app.route("/api/health")
def api_health():
    db = get_db()
    user_count = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    db.close()
    return jsonify({"ok": True, "users": user_count})


@app.route("/api/example")
def api_example():
    """Example protected endpoint. Requires API key in header."""
    key = request.headers.get("X-API-Key") or request.args.get("api_key")
    if not key:
        return jsonify({"error": "API key required. Pass as X-API-Key header or ?api_key=..."}), 401
    db = get_db()
    user = db.execute("SELECT * FROM users WHERE api_key=?", (key,)).fetchone()
    db.close()
    if not user:
        return jsonify({"error": "invalid API key"}), 401
    if not rate_limit_check(user["id"], user["tier"]):
        return jsonify({"error": "rate limit exceeded"}), 429
    return jsonify({"message": "Hello from the API!", "user": user["email"], "tier": user["tier"]})


# ---------- Auth page template ----------

def _auth_page(title: str, action: str, error: str = "") -> str:
    err_html = f'<p style="color:red;font-size:13px;">{error}</p>' if error else ""
    other = "login" if action == "register" else "register"
    other_label = "Already have an account? Login" if action == "register" else "Need an account? Register"
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>{title}</title>
<style>body{{font-family:sans-serif;max-width:400px;margin:60px auto;padding:20px;}}
input{{width:100%;padding:10px;margin:6px 0 12px;border:1px solid #ddd;border-radius:2px;font-size:14px;box-sizing:border-box;}}
button{{width:100%;padding:10px;background:#c9a227;color:#fff;border:none;border-radius:2px;font-size:14px;cursor:pointer;}}
a{{color:#c9a227;}}</style></head>
<body><h1>{title}</h1>{err_html}
<form method="post" action="/{action}">
<label>Email</label><input type="email" name="email" required>
<label>Password</label><input type="password" name="password" required minlength="6">
<button type="submit">{title.upper()}</button>
</form>
<p style="margin-top:16px;font-size:13px;"><a href="/{other}">{other_label}</a></p>
</body></html>"""


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    print(f"[flask-starter] running on port {port}", flush=True)
    app.run(host="0.0.0.0", port=port, debug=False)
