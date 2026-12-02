# Optimus Database Scripts & Multi-DB Setup Guide

All database DDL, idempotent migrations, application seed scripts, and connected demo database scripts live in this directory (alongside `docker-compose.yml` and `docker/demo-dbs/`).

## Directory Layout

```text
db/
├── README.md                     # This guide
├── setup_all_dbs.sh              # One-command Docker + Postgres + Demo DBs bootstrap
├── postgres/
│   ├── 01_schema.sql             # Full PostgreSQL 16 DDL (all 24 Optimus tables, indexes & FKs)
│   ├── 02_migrations.sql         # Idempotent ALTER TABLE incremental column migrations
│   └── 03_seed_optimus.py        # CLI runner to init & seed Optimus (supports --reset)
└── demo/
    ├── 01_mysql_init.sql         # MySQL 8.4 (`pfizer_orders`) schema, seed & read-only grant
    ├── 02_mssql_init.sql         # MSSQL / Azure SQL Edge (`pfizer_supply`) T-SQL schema & seed
    ├── 03_oracle_init.sql        # Oracle 23ai Free (`pfizer_clinical`) PL/SQL schema & seed
    └── 04_redis_seed.redis       # Redis 7 (`db0`) demo telemetry & cache keys
```

> **Note:** `docker-compose.yml` automatically mounts `docker/demo-dbs/mysql-init.sql` into MySQL on first startup, and `docker/demo-dbs/seed_demo_dbs.py` programmatically verifies & seeds Redis, MySQL, MSSQL, and Oracle with retry logic.

## Services & Local Dev Connection Matrix

| Service | Container | Host & Port | Database / Service | Dev Credentials |
|---|---|---|---|---|
| **Optimus Core (PostgreSQL 16)** | `optimus-postgres` | `127.0.0.1:5432` | `optimus` | `optimus` / `optimus_dev_password` |
| **MySQL 8.4 (Demo Connector)** | `optimus-mysql` | `127.0.0.1:3306` | `pfizer_orders` | `pfizer_ro` / `optimus_mysql_pass` |
| **MSSQL / Azure SQL Edge (Demo)** | `optimus-mssql` | `127.0.0.1:1433` | `pfizer_supply` | `sa` / `Optimus_Mssql_Pass1!` |
| **Oracle 23ai Free (Demo)** | `optimus-oracle` | `127.0.0.1:1521` | `FREEPDB1` | `pfizer_clinical` / `Optimus_Oracle_Pass1` |
| **Redis 7 (Demo Cache)** | `optimus-redis` | `127.0.0.1:6379` | `db0` | password `optimus_redis_pass` |
| **Keycloak 26.1 (SSO Emulator)** | `optimus-pingfed-sso` | `127.0.0.1:8180` | Realm `pfizer-sso` | `admin` / `admin` |

## Quick Start (One Command)

```bash
# 1. Copy backend environment template (defaults to local PostgreSQL 16)
cp backend/.env.example backend/.env

# 2. Start all Docker services, apply schema/migrations, and seed all databases
./db/setup_all_dbs.sh
```

To wipe and freshly reseed the Optimus PostgreSQL tables:

```bash
./db/setup_all_dbs.sh --reset
```

## Manual SQL Execution (Optional)

### PostgreSQL 16 (Optimus Primary Database — 24 Tables)

```bash
# Fresh database schema creation
psql "postgresql://optimus:optimus_dev_password@127.0.0.1:5432/optimus" -f db/postgres/01_schema.sql

# Safe idempotent upgrades on an existing database
psql "postgresql://optimus:optimus_dev_password@127.0.0.1:5432/optimus" -f db/postgres/02_migrations.sql

# Seed users, teams, CMDB apps, ServiceNow & Dynatrace data, skills, agents, providers, and vault
cd backend && uv run python ../db/postgres/03_seed_optimus.py
```

### Connected Demo Databases

```bash
# MySQL 8.4
mysql -h 127.0.0.1 -P 3306 -u root -poptimus_mysql_pass pfizer_orders < db/demo/01_mysql_init.sql

# MSSQL / Azure SQL Edge
sqlcmd -S 127.0.0.1,1433 -U sa -P "Optimus_Mssql_Pass1!" -i db/demo/02_mssql_init.sql

# Oracle 23ai Free
sqlplus pfizer_clinical/Optimus_Oracle_Pass1@127.0.0.1:1521/FREEPDB1 @db/demo/03_oracle_init.sql

# Redis 7
redis-cli -h 127.0.0.1 -p 6379 -a optimus_redis_pass < db/demo/04_redis_seed.redis

# Or run the automated Python multi-DB seeder (retries until containers are ready):
cd backend && uv run python ../docker/demo-dbs/seed_demo_dbs.py
```

## Optimus PostgreSQL Tables (24)

- **Identity, RBAC & Approvals:** `user`, `team`, `teammember`, `teamapplication`, `appmanager`, `approvalrequest`, `auditlog`
- **Platform Config, Vault & Connectors:** `systemsetting`, `modelprovider`, `vaultsecret`, `customconnector`
- **Agents & Multi-File Skills Studio:** `agentdefinition`, `skillpackage`, `skillfile`
- **Copilot Sessions & Artifacts:** `conversation`, `message`, `pendingaction`, `sessionfile`
- **Mock ITSM & Observability Stores:** `sn_cmdb_ci`, `sn_incident`, `sn_change_request`, `sn_request_item`, `dt_problem`, `dt_log`
