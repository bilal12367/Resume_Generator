#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${PROJECT_ROOT}"

CONTAINER_NAME="${LANGFUSE_PG_CONTAINER:-langfuse-postgres}"
PG_USER="${LANGFUSE_PG_USER:-postgres}"
PG_PASSWORD="${LANGFUSE_PG_PASSWORD:-postgres}"
TARGET="${1:-}"

if [[ -z "${TARGET}" ]]; then
  TARGET="$(ls -1t "${PROJECT_ROOT}"/backups/pg_full_*.sql.gz 2>/dev/null | head -n 1 || true)"
  if [[ -z "${TARGET}" ]]; then
    echo "Usage: ./scripts/restore.sh <pg_full_*.sql.gz | backup.sql>" >&2
    echo "Error: no pg_full_*.sql.gz found in ${PROJECT_ROOT}/backups" >&2
    exit 1
  fi
fi

if [[ ! -f "${TARGET}" ]]; then
  echo "Error: backup file not found: ${TARGET}" >&2
  exit 1
fi

# Start postgres if stopped and wait until ready
if ! docker inspect -f '{{.State.Running}}' "${CONTAINER_NAME}" 2>/dev/null | grep -q true; then
  echo "Starting '${CONTAINER_NAME}'..."
  docker compose up -d postgres
fi

echo "Waiting for Postgres to be ready..."
for _ in $(seq 1 30); do
  if docker exec "${CONTAINER_NAME}" pg_isready -U "${PG_USER}" >/dev/null 2>&1; then
    break
  fi
  sleep 1
done

if ! docker exec "${CONTAINER_NAME}" pg_isready -U "${PG_USER}" >/dev/null 2>&1; then
  echo "Error: Postgres did not become ready in time." >&2
  exit 1
fi

# Pause app containers so active connections don't block DROP/CREATE DATABASE
STOPPED_SERVICES=()
for svc in backend langfuse; do
  cid="$(docker compose ps -q "${svc}" 2>/dev/null || true)"
  if [[ -n "${cid}" ]] && docker inspect -f '{{.State.Running}}' "${cid}" 2>/dev/null | grep -q true; then
    echo "Stopping '${svc}' before restore..."
    docker compose stop "${svc}"
    STOPPED_SERVICES+=("${svc}")
  fi
done

docker exec -e PGPASSWORD="${PG_PASSWORD}" "${CONTAINER_NAME}" psql -U "${PG_USER}" -d postgres -c \
  "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname NOT IN ('postgres', 'template0', 'template1') AND pid <> pg_backend_pid();" >/dev/null

echo "Restoring all databases from '${TARGET}'..."
if [[ "${TARGET}" == *.gz ]]; then
  gunzip -c "${TARGET}" | docker exec -i -e PGPASSWORD="${PG_PASSWORD}" "${CONTAINER_NAME}" psql -U "${PG_USER}" -d postgres
else
  docker exec -i -e PGPASSWORD="${PG_PASSWORD}" "${CONTAINER_NAME}" psql -U "${PG_USER}" -d postgres < "${TARGET}"
fi

if [[ ${#STOPPED_SERVICES[@]} -gt 0 ]]; then
  echo "Restarting ${STOPPED_SERVICES[*]}..."
  docker compose up -d "${STOPPED_SERVICES[@]}"
fi

echo "Restore complete."
