![OpsPulse CI](https://github.com/dineshreddy00/opspulse-mvp/actions/workflows/ci.yml/badge.svg)

# OpsPulse

Multi-tenant cron-job and backup uptime monitoring ("Dead Man's Switch") built with **Python, Flask, Gunicorn, SQLite, and Docker Compose**.

## Security & Multi-Tenant Architecture
- **Strict Tenant Isolation:** Every monitor is bound to a `tenant_id` linked to a unique `api_key` (`op_...`) in the `tenants` table.
- **API Authentication:** All API routes (`/monitors`, `/create`, `/edit`, `/delete`, `/test-webhook`) require a valid `X-API-Key` header (returning `401` on missing/invalid keys and `404` on cross-tenant resource access).
- **Dashboard Access Control:** The web UI (`/`, `/create-ui`) validates tenant keys via `?api_key=...`, `X-API-Key`, or an `HttpOnly`, `SameSite=Lax` cookie, with a `/logout` route to clear sessions safely.
- **No Hardcoded Secrets in CI:** The automated isolation suite (`test_isolation.py`) uses environment variables only—no tenant keys are committed to version control.
- **Webhook-First Alerting:** Supports standard JSON webhook alerts (Slack, Discord, custom endpoints) to avoid storing SMTP passwords or third-party messaging tokens.

## Quickstart (Docker Compose)

    mkdir -p data
    docker compose up -d --build
    docker logs opspulse-app | grep "\[INIT\]"

## API Usage

    curl -H "X-API-Key: YOUR_API_KEY" http://localhost:5000/monitors
    curl -X POST -H "X-API-Key: YOUR_API_KEY" http://localhost:5000/create/nightly-backup
    curl http://localhost:5000/ping/MONITOR_ID
    curl -X POST -H "X-API-Key: YOUR_API_KEY" -H "Content-Type: application/json" -d '{"interval_seconds": 300}' http://localhost:5000/edit/MONITOR_ID
    curl -X DELETE -H "X-API-Key: YOUR_API_KEY" http://localhost:5000/delete/MONITOR_ID

## Running the Isolation Security Tests

    OPSPULSE_URL=http://localhost:5000 \
    ACME_API_KEY=your_secondary_tenant_key \
    DEFAULT_MONITOR_ID=your_primary_monitor_id \
    python3 test_isolation.py

Every push to `main` automatically builds the container, seeds isolated test tenants, and runs `test_isolation.py` via GitHub Actions (`.github/workflows/ci.yml`).

## Optional SMTP Email Alerts (v1.1)

OpsPulse includes a zero-dependency `send_email_alert()` helper in `app.py` powered by Python's built-in `smtplib`. It supports both STARTTLS (port `587`) and SSL (port `465`) and stays safely disabled when SMTP environment variables are not set.

To enable email alerts locally, create a git-ignored `.env` file:

    SMTP_HOST=smtp.gmail.com
    SMTP_PORT=465
    SMTP_USER=your-email@gmail.com
    SMTP_PASS=your-16-char-app-password
    SMTP_FROM=your-email@gmail.com
    ALERT_EMAIL=recipient@example.com

Then recreate the container:

    docker compose up -d
