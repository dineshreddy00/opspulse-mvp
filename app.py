import os

import smtplib
from email.message import EmailMessage

def send_email_alert(to_email, subject, body):
    host = os.getenv("SMTP_HOST")
    port = int(os.getenv("SMTP_PORT", "587"))
    user = os.getenv("SMTP_USER")
    password = os.getenv("SMTP_PASS")
    sender = os.getenv("SMTP_FROM", user)

    if not all([host, user, password, to_email]):
        return False, "SMTP not configured"

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = to_email
    msg.set_content(body)

    try:
        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=10) as server:
                server.login(user, password)
                server.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=10) as server:
                server.starttls()
                server.login(user, password)
                server.send_message(msg)
        return True, "sent"
    except Exception as e:
        return False, str(e)

import secrets
import json
import sqlite3
import threading
import time
import urllib.request
import uuid
from datetime import datetime, timezone
from flask import Flask, jsonify, render_template_string, request, redirect

app = Flask(__name__)
DB_FILE = "data/opspulse.db"

HTML = """<!doctype html>
<html><head><meta charset="utf-8">
<title>OpsPulse</title>
<style>
body{font-family:system-ui,sans-serif;background:#0f172a;color:#e2e8f0;margin:0;padding:2rem}
.container{max-width:960px;margin:0 auto}
form{display:flex;flex-wrap:wrap;gap:.5rem;margin-bottom:1.5rem}
input{flex:1;min-width:160px;padding:.6rem;border-radius:6px;border:1px solid #334155;background:#1e293b;color:#fff}
button{padding:.6rem 1.2rem;border:none;border-radius:6px;background:#3b82f6;color:#fff;font-weight:600;cursor:pointer}
button.del{background:#ef4444;padding:.3rem .65rem;font-size:.8rem;margin-left:.5rem}
table{width:100%;border-collapse:collapse;background:#1e293b;border-radius:8px;overflow:hidden}
th,td{padding:.8rem 1rem;text-align:left;border-bottom:1px solid #334155}
th{background:#0f172a;font-size:.8rem;text-transform:uppercase;color:#94a3b8}
.badge{padding:.2rem .6rem;border-radius:999px;font-size:.75rem;font-weight:700}
.UP{background:#065f46;color:#6ee7b7}.DOWN{background:#7f1d1d;color:#fca5a5}.NEW{background:#1e3a8a;color:#93c5fd}
a.ping{color:#38bdf8;text-decoration:none;font-weight:600}.muted{color:#94a3b8;font-size:.85rem}
</style></head><body><div class="container"><h1>OpsPulse <a href="/logout" style="font-size:14px;margin-left:12px;color:#888;">Switch Tenant / Logout</a></h1>
<p class="muted">Last updated: <span id="lu">--:--:--</span> | Next refresh in <span id="cd">10</span>s</p>
<script>
document.getElementById("lu").textContent = new Date().toLocaleTimeString();
let t = 10;
setInterval(() => {
  t -= 1;
  document.getElementById("cd").textContent = Math.max(t, 0);
  if (document.activeElement.tagName === 'INPUT') return;
  if (t <= 0) location.reload();
}, 1000);

function toggleEdit(id) {
  const row = document.getElementById('edit-' + id);
  if (!row) return;
  row.style.display = (row.style.display === 'none' || row.style.display === '') ? 'table-row' : 'none';
}

</script>
<form method="post" action="/create-ui">
<input type="text" name="name" placeholder="Monitor name" required>
<input type="number" name="interval" value="300" min="5" placeholder="Interval (s)">
<input type="number" name="grace" value="60" min="0" placeholder="Grace (s)">
<input type="url" name="webhook_url" placeholder="Webhook URL (optional)">
<button type="submit">Create Monitor</button></form>
<table><thead><tr><th>Name</th><th>ID</th><th>Status</th><th>Int/Grace</th><th>Last Ping</th><th>Action</th></tr></thead><tbody>
{% for m in monitors %}<tr><td>{{ m.name }}</td><td><code>{{ m.id }}</code></td>
<td><span class="badge {{ m.status }}">{{ m.status }}</span></td>
<td class="muted">{{ m.interval_seconds }}s / {{ m.grace_seconds }}s</td>
<td class="muted">{{ m.last_ping or "Never" }}</td>
<td><a class="ping" href="/ping/{{ m.id }}">Ping Now</a> <a href="/test-webhook/{{ m.id }}">Test Webhook</a> <button type="button" onclick="toggleEdit('{{ m.id }}')">Edit</button>
<a href="/delete/{{ m.id }}" onclick="return confirm('Delete {{ m.name }}?')"><button class="del" type="button">Delete</button></a></td></tr>
<tr id="edit-{{ m.id }}" style="display:none; background:#1e1e1e;">
  <td colspan="6">
    <form method="POST" action="/edit/{{ m.id }}" style="display:flex; gap:8px; align-items:center; flex-wrap:wrap; padding:6px 0;">
      <label>Int(s): <input type="number" name="interval_seconds" value="{{ m.interval_seconds }}" style="width:70px;"></label>
      <label>Grace(s): <input type="number" name="grace_seconds" value="{{ m.grace_seconds }}" style="width:70px;"></label>
      <label>Webhook: <input type="text" name="webhook_url" value="{{ m.webhook_url or '' }}" placeholder="https://..." style="width:280px;"></label>
      <button type="submit">Save</button>
      <button type="button" onclick="toggleEdit('{{ m.id }}')">Cancel</button>
    </form>
  </td>
</tr>
{% endfor %}
</tbody></table></div></body></html>"""

def init_db():
    with sqlite3.connect(DB_FILE) as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS monitors (
            id TEXT PRIMARY KEY, name TEXT NOT NULL,
            interval_seconds INTEGER DEFAULT 300, grace_seconds INTEGER DEFAULT 60,
            last_ping TEXT, status TEXT DEFAULT 'NEW', webhook_url TEXT)""")
        cols = [r[1] for r in conn.execute("PRAGMA table_info(monitors)").fetchall()]
        if "webhook_url" not in cols:
            conn.execute("ALTER TABLE monitors ADD COLUMN webhook_url TEXT")
        if "tenant_id" not in cols:
            conn.execute("ALTER TABLE monitors ADD COLUMN tenant_id TEXT DEFAULT 'default'")
        conn.execute("""CREATE TABLE IF NOT EXISTS tenants (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            api_key TEXT UNIQUE NOT NULL
        )""")
        if not conn.execute("SELECT 1 FROM tenants WHERE id = 'default'").fetchone():
            default_key = "op_" + secrets.token_hex(16)
            conn.execute("INSERT INTO tenants (id, name, api_key) VALUES ('default', 'Default Tenant', ?)", (default_key,))
            print(f"[INIT] Default tenant API key: {default_key}", flush=True)

def send_webhook(url, name, mid, status):
    if not url:
        return
    msg = f"ALERT: '{name}' ({mid}) is DOWN!" if status == "DOWN" else f"RECOVERY: '{name}' ({mid}) is back UP!"
    data = json.dumps({"content": msg, "text": msg, "monitor_id": mid, "status": status}).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", "User-Agent": "OpsPulse/1.0"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            print(f"[WEBHOOK] {status} sent ({r.status})")
    except Exception as e:
        print(f"[WEBHOOK ERROR] {e}")

def check_dead_monitors():
    while True:
        time.sleep(10)
        now = datetime.now(timezone.utc)
        with sqlite3.connect(DB_FILE) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("SELECT * FROM monitors WHERE status != 'NEW'").fetchall()
            for row in rows:
                if not row["last_ping"]:
                    continue
                last = datetime.fromisoformat(row["last_ping"])
                if (now - last).total_seconds() > (row["interval_seconds"] + row["grace_seconds"]):
                    if row["status"] != "DOWN":
                        conn.execute("UPDATE monitors SET status = 'DOWN' WHERE id = ?", (row["id"],))
                        print(f"[ALERT] DOWN: {row['name']} ({row['id']})")
                        send_webhook(row["webhook_url"], row["name"], row["id"], "DOWN")
                        alert_email = os.getenv("ALERT_EMAIL")
                        if alert_email:
                            send_email_alert(
                                alert_email,
                                f"[OpsPulse] DOWN: {row['name']}",
                                f"Monitor '{row['name']}' (ID: {row['id']}) missed its heartbeat and is now DOWN."
                            )


@app.route("/logout")
def logout():
    resp = redirect("/")
    resp.delete_cookie("api_key")
    return resp

@app.route("/")
def dashboard():
    api_key = request.args.get("api_key") or request.headers.get("X-API-Key") or request.cookies.get("api_key")
    tenant_id = None
    if api_key:
        with sqlite3.connect(DB_FILE) as conn:
            row = conn.execute("SELECT id FROM tenants WHERE api_key = ?", (api_key,)).fetchone()
            if row:
                tenant_id = row[0]
    if not tenant_id:
        return (
            "<h2>OpsPulse Dashboard</h2>"
            "<p>Please pass a valid <code>?api_key=YOUR_KEY</code> in the URL to view your tenant's monitors.</p>",
            401,
        )
    with sqlite3.connect(DB_FILE) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute("SELECT * FROM monitors WHERE tenant_id = ?", (tenant_id,)).fetchall()
    resp = app.make_response(render_template_string(HTML, monitors=[dict(r) for r in rows]))
    if request.args.get("api_key"):
        resp.set_cookie("api_key", api_key, httponly=True, samesite="Lax")
    return resp

@app.route("/create-ui", methods=["POST"])
def create_ui():
    api_key = request.form.get("api_key") or request.headers.get("X-API-Key") or request.cookies.get("api_key")
    tenant_id = None
    if api_key:
        with sqlite3.connect(DB_FILE) as conn:
            row = conn.execute("SELECT id FROM tenants WHERE api_key = ?", (api_key,)).fetchone()
            if row:
                tenant_id = row[0]
    if not tenant_id:
        return jsonify({"error": "Missing or invalid X-API-Key"}), 401
    name = request.form.get("name", "").strip()
    if name:
        with sqlite3.connect(DB_FILE) as conn:
            conn.execute(
                "INSERT INTO monitors (id, name, interval_seconds, grace_seconds, last_ping, status, webhook_url, tenant_id) VALUES (?, ?, ?, ?, NULL, 'NEW', ?, ?)",
                (str(uuid.uuid4())[:8], name, int(request.form.get("interval") or 300), int(request.form.get("grace") or 60), request.form.get("webhook_url", "").strip() or None, tenant_id)
            )
    return redirect("/")



@app.route("/test-webhook/<job_id>", methods=["GET", "POST"])
def test_webhook(job_id):
    tenant_id = get_tenant_id()
    if not tenant_id:
        return jsonify({"error": "Missing or invalid X-API-Key"}), 401
    with sqlite3.connect(DB_FILE) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT name, webhook_url FROM monitors WHERE id = ? AND tenant_id = ?",
            (job_id, tenant_id)
        ).fetchone()
    if not row:
        return jsonify({"error": "Monitor not found"}), 404
    if not row["webhook_url"]:
        return jsonify({"error": "No webhook_url configured for this monitor"}), 400
    send_webhook(row["webhook_url"], row["name"], job_id, "TEST")
    return jsonify({"id": job_id, "status": "test_webhook_sent", "webhook_url": row["webhook_url"]})

@app.route("/edit/<job_id>", methods=["POST"])
def edit_monitor(job_id):
    tenant_id = get_tenant_id()
    if not tenant_id:
        return jsonify({"error": "Missing or invalid X-API-Key"}), 401
    data = request.get_json(silent=True) or request.form
    with sqlite3.connect(DB_FILE) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT * FROM monitors WHERE id = ? AND tenant_id = ?",
            (job_id, tenant_id)
        ).fetchone()
        if not row:
            return jsonify({"error": "Monitor not found"}), 404
        interval = int(data.get("interval_seconds", data.get("interval", row["interval_seconds"])))
        grace = int(data.get("grace_seconds", data.get("grace", row["grace_seconds"])))
        webhook_url = data.get("webhook_url", row["webhook_url"]) or None
        conn.execute(
            "UPDATE monitors SET interval_seconds = ?, grace_seconds = ?, webhook_url = ? WHERE id = ? AND tenant_id = ?",
            (interval, grace, webhook_url, job_id, tenant_id)
        )
    if request.is_json:
        return jsonify({"id": job_id, "interval_seconds": interval, "grace_seconds": grace, "webhook_url": webhook_url})
    return redirect("/")

@app.route("/delete/<job_id>", methods=["GET", "POST", "DELETE"])
def delete_monitor(job_id):
    tenant_id = get_tenant_id()
    if not tenant_id:
        return jsonify({"error": "Missing or invalid X-API-Key"}), 401
    with sqlite3.connect(DB_FILE) as conn:
        cur = conn.execute(
            "DELETE FROM monitors WHERE id = ? AND tenant_id = ?",
            (job_id, tenant_id)
        )
        if cur.rowcount == 0:
            return jsonify({"error": "Monitor not found"}), 404
    if request.is_json or request.method == "DELETE":
        return jsonify({"id": job_id, "status": "deleted"})
    return redirect("/")


@app.route("/create/<name>", methods=["GET", "POST"])
def create_monitor(name):
    tenant_id = get_tenant_id()
    if not tenant_id:
        return jsonify({"error": "Missing or invalid X-API-Key"}), 401
    job_id = str(uuid.uuid4())[:8]
    with sqlite3.connect(DB_FILE) as conn:
        conn.execute("INSERT INTO monitors (id, name, interval_seconds, grace_seconds, last_ping, status, webhook_url, tenant_id) VALUES (?, ?, 300, 60, NULL, 'NEW', ?, ?)",
            (job_id, name, request.args.get("webhook_url"), tenant_id))
    return jsonify({"id": job_id, "name": name, "tenant_id": tenant_id, "ping_url": f"/ping/{job_id}"}), 201

@app.route("/ping/<job_id>", methods=["GET", "POST"])
def ping_monitor(job_id):
    now = datetime.now(timezone.utc).isoformat()
    with sqlite3.connect(DB_FILE) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT name, status, webhook_url FROM monitors WHERE id = ?", (job_id,)).fetchone()
        if not row:
            return jsonify({"error": "Monitor not found"}), 404
        was_down = row["status"] == "DOWN"
        conn.execute("UPDATE monitors SET last_ping = ?, status = 'UP' WHERE id = ?", (now, job_id))
    if was_down:
        print(f"[RECOVERY] UP: {row['name']} ({job_id})")
        send_webhook(row["webhook_url"], row["name"], job_id, "UP")
        alert_email = os.getenv("ALERT_EMAIL")
        if alert_email:
            send_email_alert(
                alert_email,
                f"[OpsPulse] RECOVERY: {row['name']}",
                f"Monitor '{row['name']}' (ID: {job_id}) is back UP."
            )
    return jsonify({"id": job_id, "status": "UP", "last_ping": now})

@app.route("/monitors")
def list_monitors():
    tenant_id = get_tenant_id()
    if not tenant_id:
        return jsonify({"error": "Missing or invalid X-API-Key"}), 401
    with sqlite3.connect(DB_FILE) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute("SELECT * FROM monitors WHERE tenant_id = ?", (tenant_id,)).fetchall()
    return jsonify([dict(r) for r in rows])


def get_tenant_id():
    api_key = request.headers.get("X-API-Key") or request.cookies.get("api_key") or request.args.get("api_key")
    if not api_key:
        return None
    with sqlite3.connect(DB_FILE) as conn:
        row = conn.execute("SELECT id FROM tenants WHERE api_key = ?", (api_key,)).fetchone()
    return row[0] if row else None

@app.route("/tenants", methods=["POST"])
def create_tenant():
    data = request.get_json(silent=True) or {}
    name = data.get("name", "tenant")
    tid = str(uuid.uuid4())[:8]
    api_key = "op_" + secrets.token_hex(16)
    with sqlite3.connect(DB_FILE) as conn:
        conn.execute("INSERT INTO tenants (id, name, api_key) VALUES (?, ?, ?)", (tid, name, api_key))
    return jsonify({"tenant_id": tid, "name": name, "api_key": api_key}), 201

@app.route("/health")
def health():
    return jsonify({"status": "ok"}), 200

init_db()
threading.Thread(target=check_dead_monitors, daemon=True).start()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
