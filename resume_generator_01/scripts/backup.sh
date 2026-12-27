#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

CONTAINER_NAME="${LANGFUSE_PG_CONTAINER:-langfuse-postgres}"
PG_USER="${LANGFUSE_PG_USER:-postgres}"
PG_DB="${LANGFUSE_PG_DB:-langfuse}"
BACKUP_DIR="${1:-${PROJECT_ROOT}/backups}"
TIMESTAMP="$(date +%Y%m%d_%H%M%S)"
OUT_FILE="${BACKUP_DIR}/langfuse_${TIMESTAMP}.dump"
TMP_FILE="${OUT_FILE}.tmp"

if ! docker inspect -f '{{.State.Running}}' "${CONTAINER_NAME}" 2>/dev/null | grep -q true; then
  echo "Error: container '${CONTAINER_NAME}' is not running." >&2
  echo "Start it with: docker compose up -d postgres" >&2
  exit 1
fi

mkdir -p "${BACKUP_DIR}"
trap 'rm -f "${TMP_FILE}"' EXIT

echo "Backing up '${PG_DB}' from '${CONTAINER_NAME}'..."
docker exec "${CONTAINER_NAME}" pg_dump -U "${PG_USER}" -d "${PG_DB}" -Fc > "${TMP_FILE}"

if [[ ! -s "${TMP_FILE}" ]]; then
  echo "Error: backup file is empty." >&2
  exit 1
fi

mv "${TMP_FILE}" "${OUT_FILE}"
echo "Backup saved: ${OUT_FILE} ($(du -h "${OUT_FILE}" | cut -f1))"
echo "Restore later with:"
echo "  docker exec -i ${CONTAINER_NAME} pg_restore -U ${PG_USER} -d ${PG_DB} --clean --if-exists < \"${OUT_FILE}\""
