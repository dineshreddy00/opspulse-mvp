#!/usr/bin/env bash
set -euo pipefail

# --- Configuration (set via env or edit directly) ---
OPSPULSE_URL="${OPSPULSE_URL:-http://localhost:5000}"
JOB_ID="${JOB_ID:-YOUR_JOB_ID}"
BACKUP_FILE="${BACKUP_FILE:-}"              # e.g., /backups/db_latest.sql.gz
PREV_SIZE_FILE="${PREV_SIZE_FILE:-/tmp/opspulse_last_backup_size}"
DISK_THRESHOLD="${DISK_THRESHOLD:-85}"      # % usage trigger for auto-cleanup
CONTAINERS="${CONTAINERS:-}"                # space-separated, e.g., "opspulse-app"
SSL_DOMAINS="${SSL_DOMAINS:-}"              # space-separated, e.g., "example.com api.example.com"
SSL_MIN_DAYS="${SSL_MIN_DAYS:-14}"          # warn/fail if cert expires in fewer than N days

FAILED=0

# 1. Disk Space Auto-Clean
DISK_USAGE=$(df -P / | awk 'NR==2 {gsub(/%/,"",$5); print $5}')
if [ "${DISK_USAGE}" -ge "${DISK_THRESHOLD}" ]; then
  echo "[WARN] Disk usage at ${DISK_USAGE}%. Running safe cleanup..."
  if command -v docker >/dev/null 2>&1; then
    docker image prune -f >/dev/null 2>&1 || true
  fi
  find /var/log -type f -name "*.gz" -mtime +7 -delete 2>/dev/null || true
  DISK_AFTER=$(df -P / | awk 'NR==2 {gsub(/%/,"",$5); print $5}')
  echo "[INFO] Disk usage after cleanup: ${DISK_AFTER}%"
fi

# 2. Docker Container Auto-Restart
if [ -n "${CONTAINERS}" ] && command -v docker >/dev/null 2>&1; then
  for c in ${CONTAINERS}; do
    STATUS=$(docker inspect -f '{{.State.Running}}' "${c}" 2>/dev/null || echo "missing")
    if [ "${STATUS}" != "true" ]; then
      echo "[WARN] Container '${c}' is ${STATUS}. Attempting restart..."
      docker restart "${c}" >/dev/null 2>&1 || true
      sleep 3
      STATUS_AFTER=$(docker inspect -f '{{.State.Running}}' "${c}" 2>/dev/null || echo "missing")
      if [ "${STATUS_AFTER}" != "true" ]; then
        echo "[ERROR] Container '${c}' failed to recover."
        FAILED=1
      else
        echo "[OK] Container '${c}' auto-restarted successfully."
      fi
    fi
  done
fi

# 3. Backup File Existence & Size-Drop Check (>20% drop = flag failure)
SIZE_BYTES=0
if [ -n "${BACKUP_FILE}" ]; then
  if [ ! -s "${BACKUP_FILE}" ]; then
    echo "[ERROR] Backup file missing or empty: ${BACKUP_FILE}"
    FAILED=1
  else
    SIZE_BYTES=$(stat -c%s "${BACKUP_FILE}")
    if [ -f "${PREV_SIZE_FILE}" ]; then
      PREV_SIZE=$(cat "${PREV_SIZE_FILE}" || echo 0)
      if [ "${PREV_SIZE}" -gt 0 ]; then
        MIN_ALLOWED=$(( PREV_SIZE * 80 / 100 ))
        if [ "${SIZE_BYTES}" -lt "${MIN_ALLOWED}" ]; then
          echo "[ERROR] Backup shrank >20%: current=${SIZE_BYTES}B, previous=${PREV_SIZE}B"
          FAILED=1
        fi
      fi
    fi
    if [ "${FAILED}" -eq 0 ]; then
      echo "${SIZE_BYTES}" > "${PREV_SIZE_FILE}"
      echo "[OK] Backup verified: ${BACKUP_FILE} (${SIZE_BYTES} bytes)"
    fi
  fi
fi

# 4. SSL Certificate Expiry Check (< SSL_MIN_DAYS = flag failure)
if [ -n "${SSL_DOMAINS}" ] && command -v openssl >/dev/null 2>&1; then
  NOW_EPOCH=$(date +%s)
  for domain in ${SSL_DOMAINS}; do
    EXPIRY_DATE=$(echo | openssl s_client -servername "${domain}" -connect "${domain}:443" 2>/dev/null       | openssl x509 -noout -enddate 2>/dev/null | cut -d= -f2 || true)
    if [ -z "${EXPIRY_DATE}" ]; then
      echo "[ERROR] Could not read SSL certificate for ${domain}"
      FAILED=1
    else
      EXPIRY_EPOCH=$(date -d "${EXPIRY_DATE}" +%s)
      DAYS_LEFT=$(( (EXPIRY_EPOCH - NOW_EPOCH) / 86400 ))
      if [ "${DAYS_LEFT}" -lt "${SSL_MIN_DAYS}" ]; then
        echo "[ERROR] SSL for ${domain} expires in ${DAYS_LEFT} days (threshold: ${SSL_MIN_DAYS})"
        FAILED=1
      else
        echo "[OK] SSL valid for ${domain}: ${DAYS_LEFT} days remaining"
      fi
    fi
  done
fi

# 5. Ping OpsPulse ONLY if all checks passed
if [ "${FAILED}" -eq 0 ]; then
  SIZE_MB=$(( SIZE_BYTES / 1048576 ))
  curl -fsS "${OPSPULSE_URL}/ping/${JOB_ID}?size_mb=${SIZE_MB}&status=ok" >/dev/null
  echo "[OK] Heartbeat sent to OpsPulse (${OPSPULSE_URL}/ping/${JOB_ID})"
else
  echo "[ALERT] Checks failed — skipping heartbeat so OpsPulse triggers DOWN alert."
  exit 1
fi
