![OpsPulse CI](https://github.com/dineshreddy00/opspulse-mvp/actions/workflows/ci.yml/badge.svg)

# OpsPulse

A lightweight, self-hosted **Dead Man's Switch** monitoring tool for cron jobs, backups, and background workers. Built with Python, Flask, SQLite, Gunicorn, and Docker Compose.

## Features
- **Zero-trust heartbeat monitoring:** Expects periodic `GET`/`POST` pings; marks jobs `DOWN` if missed past `interval + grace`.
- **Automated webhook alerting:** Sends JSON `POST` alerts on both `DOWN` and `RECOVERY` state changes using Python's built-in `urllib` (compatible with Discord, Slack, n8n, and generic webhooks).
- **Web dashboard:** Dark-mode dashboard auto-refreshing every 10 seconds to add, ping, or delete monitors.
- **Persistent storage:** SQLite database mounted via Docker volumes (`./data:/app/data`).
- **Production WSGI server:** Runs under Gunicorn (`-w 1 --threads 4`).

## Quick Start (Docker Compose)

1. Export your webhook URL (optional):
   `export WEBHOOK_URL="https://webhook.site/your-webhook-id"`
2. Build and start:
   `docker compose up --build -d`
3. Open `http://localhost:5000`.

## API Endpoints
- `GET /` — Web dashboard
- `GET /health` — Health check
- `POST /create/<name>?interval=60&grace=15` — Create a monitor
- `GET|POST /ping/<job_id>` — Send a heartbeat ping
- `GET /monitors` — List all monitors (JSON)
- `DELETE /monitors/<job_id>` — Delete a monitor

## Updating and Testing Monitors
Use the dashboard Edit / Test Webhook buttons, or call POST /edit/<job_id> and GET /test-webhook/<job_id>.
