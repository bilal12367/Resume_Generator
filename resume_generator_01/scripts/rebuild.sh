#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${PROJECT_ROOT}"

NO_CACHE=false
PLAIN_PROGRESS=false
SERVICES=()

for arg in "$@"; do
  case "${arg}" in
    --no-cache|--fresh)
      NO_CACHE=true
      ;;
    --plain)
      PLAIN_PROGRESS=true
      ;;
    -h|--help)
      cat <<'EOF'
Usage: ./scripts/rebuild.sh [--no-cache] [--plain] [service...]

Examples:
  ./scripts/rebuild.sh                  # Rebuild images and start all containers
  ./scripts/rebuild.sh frontend backend # Rebuild & restart only frontend and backend
  ./scripts/rebuild.sh --no-cache       # Clean rebuild without Docker layer cache
  ./scripts/rebuild.sh --plain          # Show full build logs instead of collapsed progress
EOF
      exit 0
      ;;
    *)
      SERVICES+=("${arg}")
      ;;
  esac
done

if ! docker info >/dev/null 2>&1; then
  echo "Error: Docker daemon is not running or not reachable." >&2
  exit 1
fi

# Prevent BuildKit from stalling on "resolving provenance for metadata file"
export BUILDX_NO_DEFAULT_ATTESTATIONS=1

COMPOSE_GLOBAL_ARGS=()
BUILD_ARGS=()
if [[ "${NO_CACHE}" == "true" ]]; then
  BUILD_ARGS+=(--no-cache)
fi
if [[ "${PLAIN_PROGRESS}" == "true" ]]; then
  COMPOSE_GLOBAL_ARGS+=(--progress=plain)
fi

if [[ ${#SERVICES[@]} -gt 0 ]]; then
  echo "Rebuilding services: ${SERVICES[*]}..."
  docker compose "${COMPOSE_GLOBAL_ARGS[@]}" build "${BUILD_ARGS[@]}" "${SERVICES[@]}"
  echo "Starting services: ${SERVICES[*]}..."
  docker compose up -d --remove-orphans "${SERVICES[@]}"
else
  echo "Rebuilding all Docker images..."
  docker compose "${COMPOSE_GLOBAL_ARGS[@]}" build "${BUILD_ARGS[@]}"
  echo "Starting all containers..."
  docker compose up -d --remove-orphans
fi

echo ""
docker compose ps
echo ""
echo "App ready at: http://localhost:${FRONTEND_PORT:-8080}"
echo "Logs:         docker compose logs -f frontend backend"
