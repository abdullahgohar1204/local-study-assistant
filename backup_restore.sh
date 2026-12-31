#!/usr/bin/env bash
# Main purpose: Creates a timestamped pg_dump backup of study_assistant in
# backups/ (custom format .dump + plain SQL .sql) and verifies archive integrity
# using pg_restore --list without modifying the live database.
set -euo pipefail

DB_NAME="${DB_NAME:-study_assistant}"
BACKUP_DIR="${BACKUP_DIR:-backups}"
TIMESTAMP="$(date +%Y%m%d_%H%M%S)"
DUMP_FILE="${BACKUP_DIR}/${DB_NAME}_${TIMESTAMP}.dump"
SQL_FILE="${BACKUP_DIR}/${DB_NAME}_${TIMESTAMP}.sql"

mkdir -p "${BACKUP_DIR}"

echo "[1/3] Creating custom-format backup: ${DUMP_FILE}"
pg_dump -d "${DB_NAME}" -Fc --no-owner --no-acl -f "${DUMP_FILE}"

echo "[2/3] Creating plain SQL backup: ${SQL_FILE}"
pg_dump -d "${DB_NAME}" -Fp --no-owner --no-acl -f "${SQL_FILE}"

echo "[3/3] Verifying custom-format archive TOC with pg_restore --list"
pg_restore --list "${DUMP_FILE}" | head -n 30
echo "..."
echo "Total TOC entries: $(pg_restore --list "${DUMP_FILE}" | grep -vc '^;')"
ls -lh "${DUMP_FILE}" "${SQL_FILE}"

cat <<EOF

Backup complete. To test restoring into a separate scratch database (run as postgres):
  sudo -u postgres createdb -O "\$USER" study_assistant_restore_test
  sudo -u postgres psql -d study_assistant_restore_test -c "CREATE EXTENSION IF NOT EXISTS vector;"
  pg_restore -d study_assistant_restore_test --no-owner --no-acl "${DUMP_FILE}"
  psql -d study_assistant_restore_test -c "\dt"
  sudo -u postgres dropdb study_assistant_restore_test
EOF
