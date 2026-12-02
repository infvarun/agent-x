#!/usr/bin/env bash
# =============================================================================
# Optimus — One-Command Database & SSO Stack Bootstrap
#
# Starts Docker PostgreSQL 16, Keycloak SSO, MySQL 8.4, MSSQL, Oracle 23ai,
# and Redis 7, applies PostgreSQL schema/migrations, seeds Optimus app data,
# and seeds all connected multi-DB demo databases.
#
# Usage:
#   ./db/setup_all_dbs.sh            # Safe idempotent setup / upgrade
#   ./db/setup_all_dbs.sh --reset    # Wipe & reseed Optimus PostgreSQL tables
# =============================================================================
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RESET_FLAG=""
if [[ "${1:-}" == "--reset" ]]; then
  RESET_FLAG="--reset"
fi

echo "==> [1/4] Starting Docker Compose stack (PostgreSQL, Keycloak SSO, MySQL, MSSQL, Oracle, Redis)..."
(cd "$ROOT_DIR" && docker compose up -d)

echo "==> [2/4] Waiting for optimus-postgres to accept connections..."
for i in $(seq 1 30); do
  if docker exec optimus-postgres pg_isready -U optimus -d optimus >/dev/null 2>&1; then
    echo "    PostgreSQL is healthy."
    break
  fi
  if [[ "$i" -eq 30 ]]; then
    echo "ERROR: optimus-postgres did not become ready in time." >&2
    exit 1
  fi
  sleep 2
done

echo "==> [3/4] Initializing PostgreSQL schema, incremental migrations & Optimus seed..."
if [[ -z "$RESET_FLAG" ]]; then
  # Apply idempotent column migrations via psql first (safe on existing DBs)
  docker exec -i optimus-postgres psql -v ON_ERROR_STOP=1 -U optimus -d optimus < "$ROOT_DIR/db/postgres/02_migrations.sql" >/dev/null
fi
(cd "$ROOT_DIR/backend" && uv run python "$ROOT_DIR/db/postgres/03_seed_optimus.py" $RESET_FLAG)

echo "==> [4/4] Seeding connected demo databases (Redis, MySQL, MSSQL, Oracle)..."
(cd "$ROOT_DIR/backend" && uv run python "$ROOT_DIR/docker/demo-dbs/seed_demo_dbs.py")

echo ""
echo "All databases initialized and seeded successfully."
