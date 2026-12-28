#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

CONTAINER_NAME="${LANGFUSE_PG_CONTAINER:-langfuse-postgres}"
PG_USER="${LANGFUSE_PG_USER:-postgres}"
PG_PASSWORD="${LANGFUSE_PG_PASSWORD:-postgres}"
BACKUP_DIR="${1:-${PROJECT_ROOT}/backups}"
TIMESTAMP="$(date +%Y%m%d_%H%M%S)"
OUT_FILE="${BACKUP_DIR}/pg_full_${TIMESTAMP}.sql.gz"
TMP_FILE="${OUT_FILE}.tmp"

if ! docker inspect -f '{{.State.Running}}' "${CONTAINER_NAME}" 2>/dev/null | grep -q true; then
  echo "Error: container '${CONTAINER_NAME}' is not running." >&2
  echo "Start it with: docker compose up -d postgres" >&2
  exit 1
fi

mkdir -p "${BACKUP_DIR}"
trap 'rm -f "${TMP_FILE}"' EXIT

echo "Backing up all PostgreSQL databases from '${CONTAINER_NAME}'..."
docker exec -e PGPASSWORD="${PG_PASSWORD}" "${CONTAINER_NAME}" \
  pg_dumpall -U "${PG_USER}" --clean --if-exists | gzip > "${TMP_FILE}"

if [[ ! -s "${TMP_FILE}" ]]; then
  echo "Error: backup file is empty." >&2
  exit 1
fi

mv "${TMP_FILE}" "${OUT_FILE}"
echo "Backup saved: ${OUT_FILE} ($(du -h "${OUT_FILE}" | cut -f1))"
echo "Restore anytime with:"
echo "  ./scripts/restore.sh \"${OUT_FILE}\""
