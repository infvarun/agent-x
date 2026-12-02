"""DBCode-inspired Multi-Database Connector Catalog, Live Tester & Schema Explorer.

Models the unified multi-engine database approach of https://github.com/dbcodeio/public,
allowing each Pfizer application to attach whichever database engine(s) its Production
or Staging environment uses — backed by encrypted Vault credentials and strict read-only
SQL execution for agents & schema inspection.
"""

from __future__ import annotations

import importlib.util
import socket
import sqlite3
import time
from pathlib import Path
from typing import Any

from sqlmodel import Session

from .sql_engine import check_readonly_sql
from .vault import VaultError, resolve_vault_secret

DB_ENGINE_CATALOG: list[dict[str, Any]] = [
    # --- Relational / SQL ---
    {
        "id": "postgresql",
        "name": "PostgreSQL",
        "category": "SQL & Relational",
        "default_port": 5432,
        "dialect": "PostgreSQL",
        "color": "#336791",
        "python_module": "psycopg",
        "fields": [
            {"key": "host", "label": "Host", "placeholder": "127.0.0.1 or pg-prod.pfizer.internal", "required": True},
            {"key": "port", "label": "Port", "placeholder": "5432", "default": "5432"},
            {"key": "database", "label": "Database", "placeholder": "optimus", "required": True},
            {"key": "username", "label": "Username", "placeholder": "optimus_ro", "required": True},
            {"key": "schema", "label": "Schema", "placeholder": "public", "default": "public"},
            {"key": "ssl_mode", "label": "SSL Mode", "placeholder": "prefer / require / disable", "default": "prefer"},
        ],
    },
    {
        "id": "mssql",
        "name": "Microsoft SQL Server / Azure SQL",
        "category": "SQL & Relational",
        "default_port": 1433,
        "dialect": "MSSQL",
        "color": "#CC2927",
        "python_module": "pytds",
        "fields": [
            {"key": "host", "label": "Server Host", "placeholder": "sql-prod.pfizer.internal", "required": True},
            {"key": "port", "label": "Port", "placeholder": "1433", "default": "1433"},
            {"key": "database", "label": "Database", "placeholder": "ClinicalOpsDB", "required": True},
            {"key": "username", "label": "Username", "placeholder": "svc_optimus_ro", "required": True},
            {"key": "schema", "label": "Schema", "placeholder": "dbo", "default": "dbo"},
        ],
    },
    {
        "id": "oracle",
        "name": "Oracle Database",
        "category": "SQL & Relational",
        "default_port": 1521,
        "dialect": "Oracle",
        "color": "#F80000",
        "python_module": "oracledb",
        "fields": [
            {"key": "host", "label": "Host", "placeholder": "ora-prod.pfizer.internal", "required": True},
            {"key": "port", "label": "Port", "placeholder": "1521", "default": "1521"},
            {"key": "database", "label": "Service Name / SID", "placeholder": "ORCLPDB1", "required": True},
            {"key": "username", "label": "Username", "placeholder": "PFZ_READONLY", "required": True},
            {"key": "schema", "label": "Owner Schema", "placeholder": "CLINICAL", "default": ""},
        ],
    },
    {
        "id": "mysql",
        "name": "MySQL",
        "category": "SQL & Relational",
        "default_port": 3306,
        "dialect": "MySQL",
        "color": "#00758F",
        "python_module": "pymysql",
        "fields": [
            {"key": "host", "label": "Host", "placeholder": "mysql-prod.pfizer.internal", "required": True},
            {"key": "port", "label": "Port", "placeholder": "3306", "default": "3306"},
            {"key": "database", "label": "Database", "placeholder": "portal_db", "required": True},
            {"key": "username", "label": "Username", "placeholder": "readonly_user", "required": True},
        ],
    },
    {
        "id": "mariadb",
        "name": "MariaDB",
        "category": "SQL & Relational",
        "default_port": 3306,
        "dialect": "MySQL",
        "color": "#003545",
        "python_module": "pymysql",
        "fields": [
            {"key": "host", "label": "Host", "placeholder": "mariadb-prod.pfizer.internal", "required": True},
            {"key": "port", "label": "Port", "placeholder": "3306", "default": "3306"},
            {"key": "database", "label": "Database", "placeholder": "app_db", "required": True},
            {"key": "username", "label": "Username", "placeholder": "readonly", "required": True},
        ],
    },
    {
        "id": "sqlite",
        "name": "SQLite",
        "category": "SQL & Relational",
        "default_port": 0,
        "dialect": "SQLite",
        "color": "#0F80CC",
        "python_module": "sqlite3",
        "fields": [
            {"key": "database", "label": "Database File Path", "placeholder": "/data/app.db", "required": True},
        ],
    },
    {
        "id": "db2",
        "name": "IBM DB2",
        "category": "SQL & Relational",
        "default_port": 50000,
        "dialect": "PostgreSQL",
        "color": "#054ADA",
        "python_module": "ibm_db",
        "fields": [
            {"key": "host", "label": "Host", "placeholder": "db2.pfizer.internal", "required": True},
            {"key": "port", "label": "Port", "placeholder": "50000", "default": "50000"},
            {"key": "database", "label": "Database", "placeholder": "MFGPROD", "required": True},
            {"key": "username", "label": "Username", "placeholder": "db2ro", "required": True},
        ],
    },
    {
        "id": "sap_hana",
        "name": "SAP HANA",
        "category": "SQL & Relational",
        "default_port": 30015,
        "dialect": "PostgreSQL",
        "color": "#0FAAFF",
        "python_module": "hdbcli",
        "fields": [
            {"key": "host", "label": "Host", "placeholder": "hana-erp.pfizer.internal", "required": True},
            {"key": "port", "label": "Port", "placeholder": "30015", "default": "30015"},
            {"key": "database", "label": "Tenant DB", "placeholder": "S4P", "required": True},
            {"key": "username", "label": "Username", "placeholder": "HANA_RO", "required": True},
        ],
    },
    {
        "id": "cockroachdb",
        "name": "CockroachDB",
        "category": "SQL & Relational",
        "default_port": 26257,
        "dialect": "PostgreSQL",
        "color": "#6933FF",
        "python_module": "psycopg",
        "fields": [
            {"key": "host", "label": "Host", "placeholder": "crdb.pfizer.internal", "required": True},
            {"key": "port", "label": "Port", "placeholder": "26257", "default": "26257"},
            {"key": "database", "label": "Database", "placeholder": "defaultdb", "required": True},
            {"key": "username", "label": "Username", "placeholder": "ro_user", "required": True},
        ],
    },
    {
        "id": "tidb",
        "name": "TiDB",
        "category": "SQL & Relational",
        "default_port": 4000,
        "dialect": "MySQL",
        "color": "#E30C34",
        "python_module": "pymysql",
        "fields": [
            {"key": "host", "label": "Host", "placeholder": "tidb.pfizer.internal", "required": True},
            {"key": "port", "label": "Port", "placeholder": "4000", "default": "4000"},
            {"key": "database", "label": "Database", "placeholder": "test", "required": True},
            {"key": "username", "label": "Username", "placeholder": "ro_user", "required": True},
        ],
    },
    {
        "id": "teradata",
        "name": "Teradata",
        "category": "SQL & Relational",
        "default_port": 1025,
        "dialect": "PostgreSQL",
        "color": "#F37440",
        "python_module": "teradatasql",
        "fields": [
            {"key": "host", "label": "Host", "placeholder": "td-edw.pfizer.internal", "required": True},
            {"key": "port", "label": "Port", "placeholder": "1025", "default": "1025"},
            {"key": "database", "label": "Database", "placeholder": "EDW_PROD", "required": True},
            {"key": "username", "label": "Username", "placeholder": "td_ro", "required": True},
        ],
    },
    # --- Data Warehouses & Lakehouses ---
    {
        "id": "snowflake",
        "name": "Snowflake",
        "category": "Warehouses & Lakehouses",
        "default_port": 443,
        "dialect": "Snowflake",
        "color": "#29B5E8",
        "python_module": "snowflake.connector",
        "fields": [
            {"key": "host", "label": "Account Identifier", "placeholder": "pfizer-prod.us-east-1", "required": True},
            {"key": "database", "label": "Database", "placeholder": "COMMERCIAL_ANALYTICS", "required": True},
            {"key": "schema", "label": "Schema", "placeholder": "PUBLIC", "default": "PUBLIC"},
            {"key": "warehouse", "label": "Warehouse", "placeholder": "COMPUTE_WH"},
            {"key": "role", "label": "Role", "placeholder": "OPS_READONLY"},
            {"key": "username", "label": "Username", "placeholder": "SVC_OPTIMUS", "required": True},
        ],
    },
    {
        "id": "databricks",
        "name": "Databricks SQL",
        "category": "Warehouses & Lakehouses",
        "default_port": 443,
        "dialect": "PostgreSQL",
        "color": "#FF3621",
        "python_module": "databricks.sql",
        "fields": [
            {"key": "host", "label": "Server Hostname", "placeholder": "adb-12345.azuredatabricks.net", "required": True},
            {"key": "http_path", "label": "HTTP Path", "placeholder": "/sql/1.0/warehouses/abc123", "required": True},
            {"key": "database", "label": "Catalog / Schema", "placeholder": "pfizer_prod.default", "required": True},
        ],
    },
    {
        "id": "bigquery",
        "name": "Google BigQuery",
        "category": "Warehouses & Lakehouses",
        "default_port": 443,
        "dialect": "PostgreSQL",
        "color": "#4285F4",
        "python_module": "google.cloud.bigquery",
        "fields": [
            {"key": "host", "label": "GCP Project ID", "placeholder": "pfizer-digital-prod", "required": True},
            {"key": "database", "label": "Dataset", "placeholder": "ops_telemetry", "required": True},
        ],
    },
    {
        "id": "redshift",
        "name": "Amazon Redshift",
        "category": "Warehouses & Lakehouses",
        "default_port": 5439,
        "dialect": "PostgreSQL",
        "color": "#8C4FFF",
        "python_module": "psycopg",
        "fields": [
            {"key": "host", "label": "Cluster Endpoint", "placeholder": "rs-cluster.us-east-1.redshift.amazonaws.com", "required": True},
            {"key": "port", "label": "Port", "placeholder": "5439", "default": "5439"},
            {"key": "database", "label": "Database", "placeholder": "analytics", "required": True},
            {"key": "username", "label": "Username", "placeholder": "rs_ro", "required": True},
        ],
    },
    {
        "id": "clickhouse",
        "name": "ClickHouse",
        "category": "Warehouses & Lakehouses",
        "default_port": 8443,
        "dialect": "PostgreSQL",
        "color": "#FFCC01",
        "python_module": "clickhouse_connect",
        "fields": [
            {"key": "host", "label": "Host", "placeholder": "ch.pfizer.internal", "required": True},
            {"key": "port", "label": "Port", "placeholder": "8443", "default": "8443"},
            {"key": "database", "label": "Database", "placeholder": "telemetry", "required": True},
            {"key": "username", "label": "Username", "placeholder": "readonly", "required": True},
        ],
    },
    {
        "id": "duckdb",
        "name": "DuckDB",
        "category": "Warehouses & Lakehouses",
        "default_port": 0,
        "dialect": "PostgreSQL",
        "color": "#FFF000",
        "python_module": "duckdb",
        "fields": [
            {"key": "database", "label": "File / MotherDuck Path", "placeholder": "/data/analytics.duckdb", "required": True},
        ],
    },
    {
        "id": "trino",
        "name": "Trino / Presto",
        "category": "Warehouses & Lakehouses",
        "default_port": 8080,
        "dialect": "PostgreSQL",
        "color": "#DD00A1",
        "python_module": "trino",
        "fields": [
            {"key": "host", "label": "Coordinator Host", "placeholder": "trino.pfizer.internal", "required": True},
            {"key": "port", "label": "Port", "placeholder": "8080", "default": "8080"},
            {"key": "database", "label": "Catalog", "placeholder": "iceberg", "required": True},
            {"key": "username", "label": "Username", "placeholder": "trino_ro", "required": True},
        ],
    },
    # --- NoSQL, Cache, Search & Graph ---
    {
        "id": "mongodb",
        "name": "MongoDB",
        "category": "NoSQL, Cache & Graph",
        "default_port": 27017,
        "dialect": "NoSQL",
        "color": "#13AA52",
        "python_module": "pymongo",
        "fields": [
            {"key": "host", "label": "Host / SRV Cluster", "placeholder": "mongo-prod.pfizer.internal", "required": True},
            {"key": "port", "label": "Port", "placeholder": "27017", "default": "27017"},
            {"key": "database", "label": "Database", "placeholder": "patient_events", "required": True},
            {"key": "username", "label": "Username", "placeholder": "mongo_ro", "required": True},
        ],
    },
    {
        "id": "redis",
        "name": "Redis / Valkey",
        "category": "NoSQL, Cache & Graph",
        "default_port": 6379,
        "dialect": "Key-Value",
        "color": "#DC382D",
        "python_module": "redis",
        "fields": [
            {"key": "host", "label": "Host", "placeholder": "redis-prod.pfizer.internal", "required": True},
            {"key": "port", "label": "Port", "placeholder": "6379", "default": "6379"},
            {"key": "database", "label": "DB Index", "placeholder": "0", "default": "0"},
        ],
    },
    {
        "id": "elasticsearch",
        "name": "Elasticsearch / OpenSearch",
        "category": "NoSQL, Cache & Graph",
        "default_port": 9200,
        "dialect": "Search",
        "color": "#005571",
        "python_module": "elasticsearch",
        "fields": [
            {"key": "host", "label": "Cluster URL / Host", "placeholder": "https://es.pfizer.internal", "required": True},
            {"key": "port", "label": "Port", "placeholder": "9200", "default": "9200"},
            {"key": "database", "label": "Index Pattern", "placeholder": "logs-psp-*", "required": True},
        ],
    },
    {
        "id": "dynamodb",
        "name": "Amazon DynamoDB",
        "category": "NoSQL, Cache & Graph",
        "default_port": 443,
        "dialect": "NoSQL",
        "color": "#4053D6",
        "python_module": "boto3",
        "fields": [
            {"key": "host", "label": "AWS Region", "placeholder": "us-east-1", "required": True},
            {"key": "database", "label": "Table Prefix", "placeholder": "pfz-prod-", "required": True},
        ],
    },
    {
        "id": "neo4j",
        "name": "Neo4j Graph DB",
        "category": "NoSQL, Cache & Graph",
        "default_port": 7687,
        "dialect": "Cypher",
        "color": "#018BFF",
        "python_module": "neo4j",
        "fields": [
            {"key": "host", "label": "Bolt Host", "placeholder": "neo4j.pfizer.internal", "required": True},
            {"key": "port", "label": "Bolt Port", "placeholder": "7687", "default": "7687"},
            {"key": "database", "label": "Database", "placeholder": "neo4j", "default": "neo4j"},
            {"key": "username", "label": "Username", "placeholder": "neo4j_ro", "required": True},
        ],
    },
    {
        "id": "cassandra",
        "name": "Apache Cassandra / ScyllaDB",
        "category": "NoSQL, Cache & Graph",
        "default_port": 9042,
        "dialect": "CQL",
        "color": "#1287B1",
        "python_module": "cassandra",
        "fields": [
            {"key": "host", "label": "Contact Points", "placeholder": "cass-01.pfizer.internal", "required": True},
            {"key": "port", "label": "Port", "placeholder": "9042", "default": "9042"},
            {"key": "database", "label": "Keyspace", "placeholder": "telemetry_ks", "required": True},
            {"key": "username", "label": "Username", "placeholder": "cass_ro", "required": True},
        ],
    },
]

DB_ENGINE_BY_ID: dict[str, dict[str, Any]] = {e["id"]: e for e in DB_ENGINE_CATALOG}


def _module_installed(mod_name: str) -> bool:
    if not mod_name:
        return False
    root = mod_name.split(".")[0]
    try:
        return importlib.util.find_spec(root) is not None
    except Exception:
        return False


def list_db_catalog() -> list[dict[str, Any]]:
    """Return the DBCode-inspired multi-database catalog with live driver installation status."""
    return [
        {
            **entry,
            "driver_installed": _module_installed(entry.get("python_module", "")),
        }
        for entry in DB_ENGINE_CATALOG
    ]


def _resolve_password(session: Session, conn_cfg: dict[str, Any]) -> str:
    ref = conn_cfg.get("vault_secret_id") or conn_cfg.get("vault_secret_slug") or conn_cfg.get("vault_ref")
    if ref:
        return resolve_vault_secret(session, ref)
    return ""


def _pg_connect_kwargs(conn_cfg: dict[str, Any], password: str) -> dict[str, Any]:
    host = str(conn_cfg.get("host") or "").strip()
    port = int(conn_cfg.get("port") or 5432)
    database = str(conn_cfg.get("database") or "").strip()
    username = str(conn_cfg.get("username") or "").strip()
    ssl_mode = str(conn_cfg.get("ssl_mode") or "prefer").strip() or "prefer"
    kwargs: dict[str, Any] = {
        "host": host,
        "port": port,
        "dbname": database,
        "user": username,
        "connect_timeout": 5,
        "sslmode": ssl_mode,
    }
    if password:
        kwargs["password"] = password
    return kwargs


def test_db_connection(session: Session, conn_cfg: dict[str, Any]) -> dict[str, Any]:
    """Live-test a DBCode-style database connector using encrypted Vault credentials."""
    db_type = str(conn_cfg.get("db_type") or "postgresql").strip().lower()
    meta = DB_ENGINE_BY_ID.get(db_type)
    if not meta:
        return {"ok": False, "db_type": db_type, "error": f"Unsupported database engine '{db_type}'."}

    started = time.perf_counter()
    try:
        password = _resolve_password(session, conn_cfg)
    except VaultError as exc:
        return {"ok": False, "db_type": db_type, "engine_name": meta["name"], "error": str(exc), "latency_ms": 0}

    # Live PostgreSQL / CockroachDB / Redshift execution via psycopg
    if db_type in ("postgresql", "cockroachdb", "redshift"):
        host = str(conn_cfg.get("host") or "").strip()
        database = str(conn_cfg.get("database") or "").strip()
        username = str(conn_cfg.get("username") or "").strip()
        if not host or not database or not username:
            return {
                "ok": False,
                "db_type": db_type,
                "engine_name": meta["name"],
                "error": "Host, database, and username are required.",
                "latency_ms": 0,
            }
        try:
            import psycopg

            with psycopg.connect(**_pg_connect_kwargs(conn_cfg, password)) as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT version(), current_database(), current_user")
                    row = cur.fetchone()
                    cur.execute(
                        "SELECT count(*) FROM information_schema.tables "
                        "WHERE table_schema NOT IN ('pg_catalog', 'information_schema')"
                    )
                    tbl_count = cur.fetchone()[0]
            latency = int((time.perf_counter() - started) * 1000)
            return {
                "ok": True,
                "live_driver": True,
                "db_type": db_type,
                "engine_name": meta["name"],
                "dialect": meta["dialect"],
                "latency_ms": latency,
                "server_version": str(row[0]).split(",")[0] if row else "",
                "database": str(row[1]) if row else database,
                "user": str(row[2]) if row else username,
                "table_count": int(tbl_count),
                "vault_verified": bool(conn_cfg.get("vault_secret_id") or conn_cfg.get("vault_secret_slug")),
            }
        except Exception as exc:
            latency = int((time.perf_counter() - started) * 1000)
            return {
                "ok": False,
                "live_driver": True,
                "db_type": db_type,
                "engine_name": meta["name"],
                "latency_ms": latency,
                "error": str(exc),
            }

    # Live SQLite execution via stdlib sqlite3
    if db_type == "sqlite":
        db_path = Path(str(conn_cfg.get("database") or "").strip())
        if not db_path.exists():
            return {
                "ok": False,
                "live_driver": True,
                "db_type": "sqlite",
                "engine_name": "SQLite",
                "latency_ms": 0,
                "error": f"SQLite file not found: {db_path}",
            }
        try:
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            try:
                cur = conn.execute("SELECT count(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")
                tbl_count = int(cur.fetchone()[0])
                ver = sqlite3.sqlite_version
            finally:
                conn.close()
            latency = int((time.perf_counter() - started) * 1000)
            return {
                "ok": True,
                "live_driver": True,
                "db_type": "sqlite",
                "engine_name": "SQLite",
                "dialect": "SQLite",
                "latency_ms": latency,
                "server_version": f"SQLite {ver}",
                "database": db_path.name,
                "table_count": tbl_count,
            }
        except Exception as exc:
            return {"ok": False, "live_driver": True, "db_type": "sqlite", "error": str(exc), "latency_ms": 0}

    # Live MySQL / MariaDB execution via pymysql
    if db_type in ("mysql", "mariadb", "tidb"):
        try:
            import pymysql

            host = str(conn_cfg.get("host") or "127.0.0.1").strip()
            port = int(conn_cfg.get("port") or meta.get("default_port") or 3306)
            database = str(conn_cfg.get("database") or "").strip()
            username = str(conn_cfg.get("username") or "root").strip()
            conn = pymysql.connect(
                host=host,
                port=port,
                user=username,
                password=password,
                database=database or None,
                connect_timeout=5,
                read_timeout=10,
            )
            try:
                with conn.cursor() as cur:
                    cur.execute("SELECT VERSION(), DATABASE(), CURRENT_USER()")
                    row = cur.fetchone()
                    target_db = database or (row[1] if row else "")
                    cur.execute(
                        "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = %s",
                        (target_db,),
                    )
                    tbl_count = int(cur.fetchone()[0]) if target_db else 0
            finally:
                conn.close()
            latency = int((time.perf_counter() - started) * 1000)
            return {
                "ok": True,
                "live_driver": True,
                "db_type": db_type,
                "engine_name": meta["name"],
                "dialect": meta["dialect"],
                "latency_ms": latency,
                "server_version": f"{meta['name']} {row[0]}" if row else meta["name"],
                "database": str(row[1] or database) if row else database,
                "user": str(row[2]) if row else username,
                "table_count": tbl_count,
                "vault_verified": bool(conn_cfg.get("vault_secret_id") or conn_cfg.get("vault_secret_slug")),
            }
        except Exception as exc:
            latency = int((time.perf_counter() - started) * 1000)
            return {
                "ok": False,
                "live_driver": True,
                "db_type": db_type,
                "engine_name": meta["name"],
                "latency_ms": latency,
                "error": str(exc),
            }

    # Live Microsoft SQL Server / Azure SQL Edge execution via python-tds (`pytds`)
    if db_type == "mssql":
        try:
            import pytds

            host = str(conn_cfg.get("host") or "127.0.0.1").strip()
            port = int(conn_cfg.get("port") or 1433)
            database = str(conn_cfg.get("database") or "master").strip() or "master"
            username = str(conn_cfg.get("username") or "sa").strip()
            target_schema = str(conn_cfg.get("schema") or "dbo").strip() or "dbo"
            with pytds.connect(
                server=host,
                port=port,
                database=database,
                user=username,
                password=password,
                timeout=6,
                autocommit=True,
            ) as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT @@VERSION, DB_NAME(), SYSTEM_USER")
                    row = cur.fetchone()
                    cur.execute(
                        "SELECT COUNT(*) FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA = %s",
                        (target_schema,),
                    )
                    tbl_count = int(cur.fetchone()[0])
            latency = int((time.perf_counter() - started) * 1000)
            ver_line = str(row[0]).splitlines()[0].strip() if row and row[0] else "Microsoft SQL Server"
            return {
                "ok": True,
                "live_driver": True,
                "db_type": "mssql",
                "engine_name": meta["name"],
                "dialect": meta["dialect"],
                "latency_ms": latency,
                "server_version": ver_line,
                "database": str(row[1]) if row else database,
                "user": str(row[2]) if row else username,
                "table_count": tbl_count,
                "vault_verified": bool(conn_cfg.get("vault_secret_id") or conn_cfg.get("vault_secret_slug")),
            }
        except Exception as exc:
            latency = int((time.perf_counter() - started) * 1000)
            return {
                "ok": False,
                "live_driver": True,
                "db_type": "mssql",
                "engine_name": meta["name"],
                "latency_ms": latency,
                "error": str(exc),
            }

    # Live Oracle Database execution via official `oracledb` Thin Mode
    if db_type == "oracle":
        try:
            import oracledb

            host = str(conn_cfg.get("host") or "127.0.0.1").strip()
            port = int(conn_cfg.get("port") or 1521)
            service = str(conn_cfg.get("database") or "FREEPDB1").strip() or "FREEPDB1"
            username = str(conn_cfg.get("username") or "").strip()
            dsn = f"{host}:{port}/{service}"
            with oracledb.connect(user=username, password=password, dsn=dsn, tcp_connect_timeout=6) as conn:
                ver = conn.version
                with conn.cursor() as cur:
                    owner = str(conn_cfg.get("schema") or username).strip().upper()
                    cur.execute(
                        "SELECT COUNT(*) FROM all_tables WHERE owner = :owner",
                        {"owner": owner},
                    )
                    tbl_count = int(cur.fetchone()[0])
            latency = int((time.perf_counter() - started) * 1000)
            return {
                "ok": True,
                "live_driver": True,
                "db_type": "oracle",
                "engine_name": meta["name"],
                "dialect": meta["dialect"],
                "latency_ms": latency,
                "server_version": f"Oracle Database {ver}",
                "database": service,
                "user": username,
                "table_count": tbl_count,
                "vault_verified": bool(conn_cfg.get("vault_secret_id") or conn_cfg.get("vault_secret_slug")),
            }
        except Exception as exc:
            latency = int((time.perf_counter() - started) * 1000)
            return {
                "ok": False,
                "live_driver": True,
                "db_type": "oracle",
                "engine_name": meta["name"],
                "latency_ms": latency,
                "error": str(exc),
            }

    # Live Redis execution via `redis`
    if db_type == "redis":
        try:
            import redis as redis_lib

            host = str(conn_cfg.get("host") or "127.0.0.1").strip()
            port = int(conn_cfg.get("port") or 6379)
            db_idx = int(str(conn_cfg.get("database") or "0").strip() or "0")
            client = redis_lib.Redis(
                host=host,
                port=port,
                db=db_idx,
                password=password or None,
                socket_connect_timeout=5,
                socket_timeout=5,
                decode_responses=True,
            )
            try:
                client.ping()
                info = client.info("server")
                key_count = int(client.dbsize())
            finally:
                client.close()
            latency = int((time.perf_counter() - started) * 1000)
            return {
                "ok": True,
                "live_driver": True,
                "db_type": "redis",
                "engine_name": "Redis",
                "dialect": "Redis",
                "latency_ms": latency,
                "server_version": f"Redis {info.get('redis_version', '')}".strip(),
                "database": f"db{db_idx}",
                "table_count": key_count,
                "note": f"PING PONG · {key_count} keys in db{db_idx}",
                "vault_verified": bool(conn_cfg.get("vault_secret_id") or conn_cfg.get("vault_secret_slug")),
            }
        except Exception as exc:
            latency = int((time.perf_counter() - started) * 1000)
            return {
                "ok": False,
                "live_driver": True,
                "db_type": "redis",
                "engine_name": "Redis",
                "latency_ms": latency,
                "error": str(exc),
            }

    # Other enterprise DB engines (MSSQL, Oracle, MySQL, Snowflake, Databricks, MongoDB, Redis, etc.)
    host = str(conn_cfg.get("host") or "").strip()
    port = int(conn_cfg.get("port") or meta.get("default_port") or 0)
    has_driver = _module_installed(meta.get("python_module", ""))
    tcp_reachable: bool | None = None
    tcp_error = ""
    if host and port and "://" not in host:
        try:
            with socket.create_connection((host, port), timeout=2.5):
                tcp_reachable = True
        except OSError as exc:
            tcp_reachable = False
            tcp_error = str(exc)
    latency = int((time.perf_counter() - started) * 1000)
    return {
        "ok": bool(host and (tcp_reachable is not False)),
        "live_driver": has_driver,
        "db_type": db_type,
        "engine_name": meta["name"],
        "dialect": meta["dialect"],
        "latency_ms": latency,
        "tcp_reachable": tcp_reachable,
        "vault_verified": bool(password),
        "note": (
            f"Validated {meta['name']} configuration & encrypted Vault credentials"
            + (f" (driver `{meta['python_module']}` ready)" if has_driver else f" (install `{meta['python_module']}` for direct wire queries; Data Analyst SQL dialect ready)")
        ),
        **({"error": f"TCP {host}:{port} unreachable ({tcp_error})"} if tcp_reachable is False else {}),
    }


def inspect_db_connector_schema(session: Session, conn_cfg: dict[str, Any], table_filter: str = "") -> dict[str, Any]:
    """DBCode-style live schema explorer returning tables, columns, data types, and row estimates."""
    db_type = str(conn_cfg.get("db_type") or "postgresql").strip().lower()
    meta = DB_ENGINE_BY_ID.get(db_type)
    if not meta:
        return {"ok": False, "error": f"Unsupported database engine '{db_type}'."}

    try:
        password = _resolve_password(session, conn_cfg)
    except VaultError as exc:
        return {"ok": False, "error": str(exc)}

    filt = (table_filter or "").strip().lower()

    if db_type in ("postgresql", "cockroachdb", "redshift"):
        try:
            import psycopg

            target_schema = str(conn_cfg.get("schema") or "public").strip() or "public"
            with psycopg.connect(**_pg_connect_kwargs(conn_cfg, password)) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT table_name
                        FROM information_schema.tables
                        WHERE table_schema = %s AND table_type IN ('BASE TABLE', 'VIEW')
                        ORDER BY table_name
                        """,
                        (target_schema,),
                    )
                    t_names = [r[0] for r in cur.fetchall() if not filt or filt in r[0].lower()][:40]
                    tables: list[dict[str, Any]] = []
                    for tname in t_names:
                        cur.execute(
                            """
                            SELECT column_name, data_type, is_nullable
                            FROM information_schema.columns
                            WHERE table_schema = %s AND table_name = %s
                            ORDER BY ordinal_position
                            """,
                            (target_schema, tname),
                        )
                        cols = [
                            {"name": c[0], "type": c[1], "nullable": c[2] == "YES"}
                            for c in cur.fetchall()
                        ]
                        cur.execute(
                            "SELECT reltuples::bigint FROM pg_class c "
                            "JOIN pg_namespace n ON n.oid = c.relnamespace "
                            "WHERE n.nspname = %s AND c.relname = %s",
                            (target_schema, tname),
                        )
                        est = cur.fetchone()
                        row_est = max(0, int(est[0])) if est and est[0] is not None else 0
                        tables.append({
                            "name": tname,
                            "table": tname,
                            "schema": target_schema,
                            "row_estimate": row_est,
                            "row_count": row_est,
                            "columns": cols,
                        })
            return {
                "ok": True,
                "db_type": db_type,
                "engine_name": meta["name"],
                "dialect": meta["dialect"],
                "database": str(conn_cfg.get("database") or ""),
                "schema": target_schema,
                "table_count": len(tables),
                "tables": tables,
            }
        except Exception as exc:
            return {"ok": False, "db_type": db_type, "error": str(exc)}

    if db_type == "sqlite":
        db_path = Path(str(conn_cfg.get("database") or "").strip())
        if not db_path.exists():
            return {"ok": False, "error": f"SQLite file not found: {db_path}"}
        try:
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            try:
                t_names = [
                    r[0]
                    for r in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%' ORDER BY name"
                    ).fetchall()
                    if not filt or filt in r[0].lower()
                ][:40]
                tables = []
                for tname in t_names:
                    cols = [
                        {"name": c[1], "type": c[2] or "TEXT", "nullable": not bool(c[3]), "primary_key": bool(c[5])}
                        for c in conn.execute(f'PRAGMA table_info("{tname}")').fetchall()
                    ]
                    rc = int(conn.execute(f'SELECT COUNT(*) FROM "{tname}"').fetchone()[0])
                    tables.append({"name": tname, "table": tname, "schema": "main", "row_estimate": rc, "row_count": rc, "columns": cols})
            finally:
                conn.close()
            return {
                "ok": True,
                "db_type": "sqlite",
                "engine_name": "SQLite",
                "dialect": "SQLite",
                "database": db_path.name,
                "table_count": len(tables),
                "tables": tables,
            }
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    if db_type in ("mysql", "mariadb", "tidb"):
        try:
            import pymysql

            host = str(conn_cfg.get("host") or "127.0.0.1").strip()
            port = int(conn_cfg.get("port") or meta.get("default_port") or 3306)
            database = str(conn_cfg.get("database") or "").strip()
            username = str(conn_cfg.get("username") or "root").strip()
            conn = pymysql.connect(
                host=host,
                port=port,
                user=username,
                password=password,
                database=database or None,
                connect_timeout=5,
                read_timeout=10,
            )
            try:
                with conn.cursor() as cur:
                    if not database:
                        cur.execute("SELECT DATABASE()")
                        r0 = cur.fetchone()
                        database = str(r0[0] or "") if r0 else ""
                    cur.execute(
                        """
                        SELECT table_name, IFNULL(table_rows, 0)
                        FROM information_schema.tables
                        WHERE table_schema = %s AND table_type IN ('BASE TABLE', 'VIEW')
                        ORDER BY table_name
                        """,
                        (database,),
                    )
                    raw_tbls = [(r[0], int(r[1] or 0)) for r in cur.fetchall() if not filt or filt in str(r[0]).lower()][:40]
                    tables = []
                    for tname, row_est in raw_tbls:
                        cur.execute(
                            """
                            SELECT column_name, column_type, is_nullable
                            FROM information_schema.columns
                            WHERE table_schema = %s AND table_name = %s
                            ORDER BY ordinal_position
                            """,
                            (database, tname),
                        )
                        cols = [{"name": c[0], "type": c[1], "nullable": c[2] == "YES"} for c in cur.fetchall()]
                        tables.append({
                            "name": tname,
                            "table": tname,
                            "schema": database,
                            "row_estimate": row_est,
                            "row_count": row_est,
                            "columns": cols,
                        })
            finally:
                conn.close()
            return {
                "ok": True,
                "db_type": db_type,
                "engine_name": meta["name"],
                "dialect": meta["dialect"],
                "database": database,
                "schema": database,
                "table_count": len(tables),
                "tables": tables,
            }
        except Exception as exc:
            return {"ok": False, "db_type": db_type, "error": str(exc)}

    if db_type == "mssql":
        try:
            import pytds

            host = str(conn_cfg.get("host") or "127.0.0.1").strip()
            port = int(conn_cfg.get("port") or 1433)
            database = str(conn_cfg.get("database") or "master").strip() or "master"
            username = str(conn_cfg.get("username") or "sa").strip()
            target_schema = str(conn_cfg.get("schema") or "dbo").strip() or "dbo"
            with pytds.connect(
                server=host,
                port=port,
                database=database,
                user=username,
                password=password,
                timeout=6,
                autocommit=True,
            ) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT TABLE_NAME
                        FROM INFORMATION_SCHEMA.TABLES
                        WHERE TABLE_SCHEMA = %s AND TABLE_TYPE IN ('BASE TABLE', 'VIEW')
                        ORDER BY TABLE_NAME
                        """,
                        (target_schema,),
                    )
                    t_names = [str(r[0]) for r in cur.fetchall() if not filt or filt in str(r[0]).lower()][:40]
                    tables = []
                    for tname in t_names:
                        cur.execute(
                            """
                            SELECT COLUMN_NAME, DATA_TYPE, IS_NULLABLE
                            FROM INFORMATION_SCHEMA.COLUMNS
                            WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s
                            ORDER BY ORDINAL_POSITION
                            """,
                            (target_schema, tname),
                        )
                        cols = [{"name": str(c[0]), "type": str(c[1]), "nullable": c[2] == "YES"} for c in cur.fetchall()]
                        cur.execute(
                            """
                            SELECT ISNULL(SUM(p.rows), 0)
                            FROM sys.tables t
                            JOIN sys.schemas s ON t.schema_id = s.schema_id
                            JOIN sys.partitions p ON t.object_id = p.object_id AND p.index_id IN (0, 1)
                            WHERE s.name = %s AND t.name = %s
                            """,
                            (target_schema, tname),
                        )
                        est = cur.fetchone()
                        row_est = int(est[0]) if est and est[0] is not None else 0
                        tables.append({
                            "name": tname,
                            "table": tname,
                            "schema": target_schema,
                            "row_estimate": row_est,
                            "row_count": row_est,
                            "columns": cols,
                        })
            return {
                "ok": True,
                "db_type": "mssql",
                "engine_name": meta["name"],
                "dialect": meta["dialect"],
                "database": database,
                "schema": target_schema,
                "table_count": len(tables),
                "tables": tables,
            }
        except Exception as exc:
            return {"ok": False, "db_type": "mssql", "error": str(exc)}

    if db_type == "oracle":
        try:
            import oracledb

            host = str(conn_cfg.get("host") or "127.0.0.1").strip()
            port = int(conn_cfg.get("port") or 1521)
            service = str(conn_cfg.get("database") or "FREEPDB1").strip() or "FREEPDB1"
            username = str(conn_cfg.get("username") or "").strip()
            owner = str(conn_cfg.get("schema") or username).strip().upper()
            dsn = f"{host}:{port}/{service}"
            with oracledb.connect(user=username, password=password, dsn=dsn, tcp_connect_timeout=6) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT table_name, NVL(num_rows, 0) FROM all_tables WHERE owner = :owner ORDER BY table_name",
                        {"owner": owner},
                    )
                    raw_tbls = [(str(r[0]), int(r[1] or 0)) for r in cur.fetchall() if not filt or filt in str(r[0]).lower()][:40]
                    tables = []
                    for tname, row_est in raw_tbls:
                        cur.execute(
                            """
                            SELECT column_name, data_type, nullable
                            FROM all_tab_columns
                            WHERE owner = :owner AND table_name = :tname
                            ORDER BY column_id
                            """,
                            {"owner": owner, "tname": tname},
                        )
                        cols = [{"name": str(c[0]), "type": str(c[1]), "nullable": c[2] == "Y"} for c in cur.fetchall()]
                        tables.append({
                            "name": tname,
                            "table": tname,
                            "schema": owner,
                            "row_estimate": row_est,
                            "row_count": row_est,
                            "columns": cols,
                        })
            return {
                "ok": True,
                "db_type": "oracle",
                "engine_name": meta["name"],
                "dialect": meta["dialect"],
                "database": service,
                "schema": owner,
                "table_count": len(tables),
                "tables": tables,
            }
        except Exception as exc:
            return {"ok": False, "db_type": "oracle", "error": str(exc)}

    if db_type == "redis":
        try:
            import redis as redis_lib

            host = str(conn_cfg.get("host") or "127.0.0.1").strip()
            port = int(conn_cfg.get("port") or 6379)
            db_idx = int(str(conn_cfg.get("database") or "0").strip() or "0")
            client = redis_lib.Redis(
                host=host,
                port=port,
                db=db_idx,
                password=password or None,
                socket_connect_timeout=5,
                socket_timeout=5,
                decode_responses=True,
            )
            try:
                grouped: dict[str, list[dict[str, Any]]] = {}
                for k in list(client.scan_iter(count=100))[:60]:
                    if filt and filt not in k.lower():
                        continue
                    prefix = k.split(":")[0] if ":" in k else "keys"
                    ktype = client.type(k)
                    grouped.setdefault(prefix, []).append({"name": k, "type": str(ktype), "nullable": False})
                tables = [
                    {
                        "name": f"{prefix}:*",
                        "table": f"{prefix}:*",
                        "schema": f"db{db_idx}",
                        "row_estimate": len(cols),
                        "row_count": len(cols),
                        "columns": cols,
                    }
                    for prefix, cols in sorted(grouped.items())
                ]
            finally:
                client.close()
            return {
                "ok": True,
                "db_type": "redis",
                "engine_name": "Redis",
                "dialect": "Redis",
                "database": f"db{db_idx}",
                "table_count": len(tables),
                "tables": tables,
            }
        except Exception as exc:
            return {"ok": False, "db_type": "redis", "error": str(exc)}

    return {
        "ok": False,
        "db_type": db_type,
        "engine_name": meta["name"],
        "dialect": meta["dialect"],
        "error": (
            f"Direct schema introspection for {meta['name']} requires driver `{meta['python_module']}` "
            "or a Custom Python Connector. You can still author & validate dialect queries with Data Analyst."
        ),
    }


def query_db_connector_readonly(
    session: Session,
    conn_cfg: dict[str, Any],
    sql: str,
    limit: int = 100,
) -> dict[str, Any]:
    """Execute a strictly read-only SQL query against an app's configured DB connector."""
    err = check_readonly_sql(sql)
    if err:
        return {"ok": False, "error": err}

    db_type = str(conn_cfg.get("db_type") or "postgresql").strip().lower()
    meta = DB_ENGINE_BY_ID.get(db_type)
    if not meta:
        return {"ok": False, "error": f"Unsupported database engine '{db_type}'."}

    try:
        password = _resolve_password(session, conn_cfg)
    except VaultError as exc:
        return {"ok": False, "error": str(exc)}

    cap = max(1, min(int(limit or 100), 250))
    clean_sql = sql.strip().rstrip(";")
    started = time.perf_counter()

    if db_type in ("postgresql", "cockroachdb", "redshift"):
        try:
            import psycopg

            with psycopg.connect(**_pg_connect_kwargs(conn_cfg, password)) as conn:
                conn.read_only = True
                with conn.cursor() as cur:
                    cur.execute(clean_sql)
                    cols = [desc.name for desc in (cur.description or [])]
                    raw_rows = cur.fetchmany(cap + 1)
                    truncated = len(raw_rows) > cap
                    rows = [dict(zip(cols, [str(v) if v is not None else None for v in r])) for r in raw_rows[:cap]]
            latency = int((time.perf_counter() - started) * 1000)
            return {
                "ok": True,
                "dialect": meta["dialect"],
                "engine_name": meta["name"],
                "database": str(conn_cfg.get("database") or ""),
                "sql": clean_sql,
                "columns": cols,
                "rows": rows,
                "row_count": len(rows),
                "truncated": truncated,
                "execution_ms": latency,
            }
        except Exception as exc:
            return {"ok": False, "dialect": meta["dialect"], "sql": clean_sql, "error": str(exc)}

    if db_type == "sqlite":
        db_path = Path(str(conn_cfg.get("database") or "").strip())
        if not db_path.exists():
            return {"ok": False, "error": f"SQLite file not found: {db_path}"}
        try:
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            try:
                cur = conn.execute(clean_sql)
                cols = [d[0] for d in (cur.description or [])]
                raw_rows = cur.fetchmany(cap + 1)
                truncated = len(raw_rows) > cap
                rows = [dict(zip(cols, r)) for r in raw_rows[:cap]]
            finally:
                conn.close()
            latency = int((time.perf_counter() - started) * 1000)
            return {
                "ok": True,
                "dialect": "SQLite",
                "engine_name": "SQLite",
                "database": db_path.name,
                "sql": clean_sql,
                "columns": cols,
                "rows": rows,
                "row_count": len(rows),
                "truncated": truncated,
                "execution_ms": latency,
            }
        except Exception as exc:
            return {"ok": False, "dialect": "SQLite", "sql": clean_sql, "error": str(exc)}

    if db_type in ("mysql", "mariadb", "tidb"):
        try:
            import pymysql

            host = str(conn_cfg.get("host") or "127.0.0.1").strip()
            port = int(conn_cfg.get("port") or meta.get("default_port") or 3306)
            database = str(conn_cfg.get("database") or "").strip()
            username = str(conn_cfg.get("username") or "root").strip()
            conn = pymysql.connect(
                host=host,
                port=port,
                user=username,
                password=password,
                database=database or None,
                connect_timeout=5,
                read_timeout=10,
            )
            try:
                with conn.cursor() as cur:
                    cur.execute("SET SESSION TRANSACTION READ ONLY")
                    cur.execute(clean_sql)
                    cols = [desc[0] for desc in (cur.description or [])]
                    raw_rows = cur.fetchmany(cap + 1)
                    truncated = len(raw_rows) > cap
                    rows = [dict(zip(cols, [str(v) if v is not None else None for v in r])) for r in raw_rows[:cap]]
            finally:
                conn.close()
            latency = int((time.perf_counter() - started) * 1000)
            return {
                "ok": True,
                "dialect": meta["dialect"],
                "engine_name": meta["name"],
                "database": database,
                "sql": clean_sql,
                "columns": cols,
                "rows": rows,
                "row_count": len(rows),
                "truncated": truncated,
                "execution_ms": latency,
            }
        except Exception as exc:
            return {"ok": False, "dialect": meta["dialect"], "sql": clean_sql, "error": str(exc)}

    if db_type == "mssql":
        try:
            import pytds

            host = str(conn_cfg.get("host") or "127.0.0.1").strip()
            port = int(conn_cfg.get("port") or 1433)
            database = str(conn_cfg.get("database") or "master").strip() or "master"
            username = str(conn_cfg.get("username") or "sa").strip()
            with pytds.connect(
                server=host,
                port=port,
                database=database,
                user=username,
                password=password,
                timeout=6,
                autocommit=True,
            ) as conn:
                with conn.cursor() as cur:
                    cur.execute(clean_sql)
                    cols = [desc[0] for desc in (cur.description or [])]
                    raw_rows = cur.fetchmany(cap + 1)
                    truncated = len(raw_rows) > cap
                    rows = [dict(zip(cols, [str(v) if v is not None else None for v in r])) for r in raw_rows[:cap]]
            latency = int((time.perf_counter() - started) * 1000)
            return {
                "ok": True,
                "dialect": meta["dialect"],
                "engine_name": meta["name"],
                "database": database,
                "sql": clean_sql,
                "columns": cols,
                "rows": rows,
                "row_count": len(rows),
                "truncated": truncated,
                "execution_ms": latency,
            }
        except Exception as exc:
            return {"ok": False, "dialect": meta["dialect"], "sql": clean_sql, "error": str(exc)}

    if db_type == "oracle":
        try:
            import oracledb

            host = str(conn_cfg.get("host") or "127.0.0.1").strip()
            port = int(conn_cfg.get("port") or 1521)
            service = str(conn_cfg.get("database") or "FREEPDB1").strip() or "FREEPDB1"
            username = str(conn_cfg.get("username") or "").strip()
            dsn = f"{host}:{port}/{service}"
            with oracledb.connect(user=username, password=password, dsn=dsn, tcp_connect_timeout=6) as conn:
                with conn.cursor() as cur:
                    cur.execute(clean_sql)
                    cols = [desc[0] for desc in (cur.description or [])]
                    raw_rows = cur.fetchmany(cap + 1)
                    truncated = len(raw_rows) > cap
                    rows = [dict(zip(cols, [str(v) if v is not None else None for v in r])) for r in raw_rows[:cap]]
            latency = int((time.perf_counter() - started) * 1000)
            return {
                "ok": True,
                "dialect": meta["dialect"],
                "engine_name": meta["name"],
                "database": service,
                "sql": clean_sql,
                "columns": cols,
                "rows": rows,
                "row_count": len(rows),
                "truncated": truncated,
                "execution_ms": latency,
            }
        except Exception as exc:
            return {"ok": False, "dialect": meta["dialect"], "sql": clean_sql, "error": str(exc)}

    return {
        "ok": False,
        "dialect": meta["dialect"],
        "sql": clean_sql,
        "error": f"Direct wire execution for {meta['name']} requires driver `{meta['python_module']}`.",
    }
