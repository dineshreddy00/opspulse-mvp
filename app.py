import sqlite3
import uuid
import threading
import time
import os
import json
import urllib.request
from datetime import datetime, timedelta, timezone
from flask import Flask, jsonify, request, render_template_string

app = Flask(__name__)
DB_PATH = os.environ.get("DB_PATH", "data/opspulse.db")
WEBHOOK_URL = os.environ.get("WEBHOOK_URL", "").strip()

DASHBOARD_HTML = """
<!doctype html>
<html>
<head>
  <title>OpsPulse Monitor</title>
  <meta http-equiv="refresh" content="10">
  <style>
    body { font-family: system-ui, sans-serif; background: #0f172a; color: #f8fafc; max-width: 820px; margin: 40px auto; padding: 0 20px; }
    h1 { margin-bottom: 4px; }
    p.sub { color: #94a3b8; margin-top: 0; }
    form { background: #1e293b; padding: 16px; border-radius: 8px; display: flex; gap: 10px; margin-bottom: 24px; flex-wrap: wrap; }
    input, button { padding: 8px 12px; border-radius: 6px; border: 1px solid #334155; background: #0f172a; color: #f8fafc; }
    button { background: #3b82f6; border: none; cursor: pointer; font-weight: 600; }
    button.del { background: #ef4444; }
    button.ping { background: #10b981; }
    table { width: 100%; border-collapse: collapse; background: #1e293b; border-radius: 8px; overflow: hidden; }
    th, td { padding: 12px; text-align: left; border-bottom: 1px solid #334155; }
    .badge { padding: 4px 8px; border-radius: 4px; font-weight: bold; font-size: 12px; }
    .UP { background: #065f46; color: #6ee7b7; }
    .DOWN { background: #7f1d1d; color: #fca5a5; }
    .NEW { background: #334155; color: #cbd5e1; }
  </style>
</head>
<body>
  <h1>OpsPulse</h1>
  <p class="sub">Zero-trust Dead Man's Switch monitor (auto-refreshes every 10s)</p>

  <form onsubmit="createMonitor(event)">
    <input id="name" placeholder="Job name (e.g. nightly-backup)" required>
    <input id="interval" type="number" value="60" min="5" placeholder="Interval (s)" style="width:110px">
    <input id="grace" type="number" value="15" min="5" placeholder="Grace (s)" style="width:100px">
    <button type="submit">+ Add Monitor</button>
  </form>

  <table>
    <thead>
      <tr><th>Name</th><th>ID</th><th>Status</th><th>Last Ping (UTC)</th><th>Actions</th></tr>
    </thead>
    <tbody>
      {% for m in monitors %}
      <tr>
        <td>{{ m.name }}</td>
        <td><code>{{ m.id }}</code></td>
        <td><span class="badge {{ m.status }}">{{ m.status }}</span></td>
        <td>{{ m.last_ping or 'Never' }}</td>
        <td>
          <button class="ping" onclick="fetch('/ping/{{ m.id }}').then(()=>location.reload())">Ping</button>
          <button class="del" onclick="fetch('/monitors/{{ m.id }}', {method:'DELETE'}).then(()=>location.reload())">Delete</button>
        </td>
      </tr>
      {% else %}
      <tr><td colspan="5" style="text-align:center;color:#94a3b8;">No monitors yet. Add one above!</td></tr>
      {% endfor %}
    </tbody>
  </table>

  <script>
    function createMonitor(e) {
      e.preventDefault();
      const name = encodeURIComponent(document.getElementById('name').value);
      const interval = document.getElementById('interval').value;
      const grace = document.getElementById('grace').value;
      fetch(`/create/${name}?interval=${interval}&grace=${grace}`, {method: 'POST'})
        .then(() => location.reload());
    }
  </script>
</body>
</html>
"""

def send_alert(message):
    print(message)
    if not WEBHOOK_URL:
        return
    # Works for Discord ("content") and generic JSON webhooks ("text")
    payload = json.dumps({"content": message, "text": message}).encode("utf-8")
    req = urllib.request.Request(
        WEBHOOK_URL,
        data=payload,
        headers={"Content-Type": "application/json", "User-Agent": "OpsPulse/1.0"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            print(f"[WEBHOOK] Sent ({resp.status})")
    except Exception as e:
        print(f"[WEBHOOK ERROR] {e}")

def init_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS monitors (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                interval_seconds INTEGER NOT NULL,
                grace_seconds INTEGER NOT NULL DEFAULT 60,
                last_ping TEXT,
                status TEXT NOT NULL DEFAULT 'NEW'
            )
        """)
        conn.commit()

@app.route("/", methods=["GET"])
def dashboard():
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute("SELECT * FROM monitors").fetchall()
    return render_template_string(DASHBOARD_HTML, monitors=rows)

@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok"}), 200

@app.route("/create/<name>", methods=["POST", "GET"])
def create_monitor(name):
    job_id = str(uuid.uuid4())[:8]
    interval = int(request.args.get("interval", 300))
    grace = int(request.args.get("grace", 60))

    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "INSERT INTO monitors (id, name, interval_seconds, grace_seconds) VALUES (?, ?, ?, ?)",
            (job_id, name, interval, grace)
        )
        conn.commit()

    return jsonify({
        "id": job_id,
        "name": name,
        "ping_url": f"/ping/{job_id}",
        "interval_seconds": interval,
        "grace_seconds": grace
    }), 201

@app.route("/ping/<job_id>", methods=["GET", "POST"])
def ping_monitor(job_id):
    now = datetime.now(timezone.utc).isoformat()
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT name, status FROM monitors WHERE id = ?", (job_id,)).fetchone()
        if not row:
            return jsonify({"error": "Monitor not found"}), 404
        old_status = row["status"]
        conn.execute(
            "UPDATE monitors SET last_ping = ?, status = 'UP' WHERE id = ?",
            (now, job_id)
        )
        conn.commit()

    if old_status == "DOWN":
        send_alert(f"[RECOVERY] Monitor '{row['name']}' ({job_id}) is back UP!")

    return jsonify({"id": job_id, "status": "UP", "last_ping": now}), 200

@app.route("/monitors", methods=["GET"])
def list_monitors():
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute("SELECT * FROM monitors").fetchall()
    return jsonify([dict(r) for r in rows]), 200

@app.route("/monitors/<job_id>", methods=["DELETE"])
def delete_monitor(job_id):
    with sqlite3.connect(DB_PATH) as conn:
        cur = conn.execute("DELETE FROM monitors WHERE id = ?", (job_id,))
        conn.commit()
        if cur.rowcount == 0:
            return jsonify({"error": "Monitor not found"}), 404
    return jsonify({"deleted": job_id}), 200

def check_dead_monitors():
    while True:
        now = datetime.now(timezone.utc)
        with sqlite3.connect(DB_PATH) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("SELECT * FROM monitors WHERE status = 'UP'").fetchall()
            for r in rows:
                if not r["last_ping"]:
                    continue
                last = datetime.fromisoformat(r["last_ping"])
                if last.tzinfo is None:
                    last = last.replace(tzinfo=timezone.utc)
                deadline = last + timedelta(seconds=r["interval_seconds"] + r["grace_seconds"])
                if now > deadline:
                    conn.execute("UPDATE monitors SET status = 'DOWN' WHERE id = ?", (r["id"],))
                    send_alert(f"[ALERT] Monitor '{r['name']}' ({r['id']}) is DOWN! Last ping: {r['last_ping']}")
            conn.commit()
        time.sleep(10)

def start_background_services():
    init_db()
    checker = threading.Thread(target=check_dead_monitors, daemon=True)
    checker.start()

start_background_services()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
