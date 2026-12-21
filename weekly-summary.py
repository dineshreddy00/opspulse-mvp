#!/usr/bin/env python3
"""
OpsPulse Weekly Value Summary (zero-dependency, stdlib only)
Reads data/opspulse.db and sends (or prints) a Monday morning summary email.
Usage:
  python3 weekly-summary.py --dry-run   # Print report without sending email
  python3 weekly-summary.py             # Send via SMTP using .env variables
"""
import os
import sys
import sqlite3
import smtplib
from email.message import EmailMessage
from datetime import datetime, timezone

DB_FILE = os.getenv("DB_FILE", "data/opspulse.db")
DRY_RUN = "--dry-run" in sys.argv

def load_env(path=".env"):
    if not os.path.exists(path):
        return
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())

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
    except Exception as exc:
        return False, str(exc)

def build_report():
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    with sqlite3.connect(DB_FILE) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT id, name, status, last_ping FROM monitors ORDER BY status DESC, name ASC"
        ).fetchall()

    total = len(rows)
    up_count = sum(1 for r in rows if r["status"] == "UP")
    down_count = sum(1 for r in rows if r["status"] == "DOWN")
    new_count = sum(1 for r in rows if r["status"] == "NEW")

    lines = [
        f"OpsPulse Weekly Server & Backup Summary ({now_str})",
        "=" * 54,
        f"Total Monitors : {total}",
        f"UP (Healthy)   : {up_count}",
        f"DOWN (Alert)   : {down_count}",
        f"NEW (Pending)  : {new_count}",
        "",
        "Monitor Details:",
    ]
    for r in rows:
        last = r["last_ping"] or "never"
        lines.append(f"  - [{r['status']}] {r['name']} (ID: {r['id']}) | Last ping: {last}")

    lines.append("")
    lines.append("Automated by OpsPulse Self-Healing Agent.")
    return "\n".join(lines), up_count, down_count

if __name__ == "__main__":
    load_env()
    alert_email = os.getenv("ALERT_EMAIL")
    body, up_count, down_count = build_report()
    subject = f"[OpsPulse Weekly] {up_count} UP, {down_count} DOWN"

    if DRY_RUN:
        print(f"SUBJECT: {subject}\n")
        print(body)
        sys.exit(0)

    if not alert_email:
        print("[ERROR] ALERT_EMAIL not set in environment or .env")
        sys.exit(1)

    ok, info = send_email_alert(alert_email, subject, body)
    if ok:
        print(f"[OK] Weekly summary sent to {alert_email}")
    else:
        print(f"[ERROR] Failed to send summary: {info}")
        sys.exit(1)
