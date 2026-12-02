"""Multi-dialect SQL analysis, validation, schema inspection, and safe read-only execution.

Powers the inbuilt Data Analyst agent across PostgreSQL, MSSQL (T-SQL), Oracle,
MySQL / MariaDB, Snowflake, and SQLite. Live execution is strictly read-only
(SELECT / WITH CTE / EXPLAIN only); any DDL/DML or stacked statements are blocked.
"""

from __future__ import annotations

import re
import time
from typing import Any

from sqlalchemy import inspect as sa_inspect
from sqlalchemy import text
from sqlmodel import Session

SUPPORTED_DIALECTS: dict[str, str] = {
    "postgresql": "PostgreSQL",
    "postgres": "PostgreSQL",
    "pg": "PostgreSQL",
    "mssql": "MSSQL (T-SQL)",
    "sqlserver": "MSSQL (T-SQL)",
    "tsql": "MSSQL (T-SQL)",
    "t-sql": "MSSQL (T-SQL)",
    "oracle": "Oracle",
    "plsql": "Oracle",
    "mysql": "MySQL",
    "mariadb": "MySQL / MariaDB",
    "snowflake": "Snowflake",
    "sqlite": "SQLite",
}

# Tables safe & meaningful for operational/analytics schema inspection
_EXCLUDED_TABLES = {"alembic_version"}

_LINE_COMMENT_RE = re.compile(r"--[^\n]*")
_BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", flags=re.DOTALL)
_STRING_LITERAL_RE = re.compile(r"'(?:''|[^'])*'|\"(?:\"\"|[^\"])*\"")

_FORBIDDEN_KEYWORDS_RE = re.compile(
    r"\b("
    r"INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|CREATE|REPLACE|MERGE|"
    r"GRANT|REVOKE|EXEC|EXECUTE|CALL|COPY|ATTACH|DETACH|PRAGMA|VACUUM|"
    r"LOCK|UNLOCK|REINDEX|CLUSTER|DO|SET|RESET|LISTEN|NOTIFY|LOAD|"
    r"INTO\s+OUTFILE|INTO\s+DUMPFILE"
    r")\b",
    flags=re.IGNORECASE,
)


def normalize_dialect(raw: str | None) -> str:
    key = re.sub(r"[\s_]+", "", (raw or "postgresql").strip().lower())
    return SUPPORTED_DIALECTS.get(key, raw.strip() if raw and raw.strip() else "PostgreSQL")


def _strip_comments_and_strings(sql: str) -> str:
    cleaned = _BLOCK_COMMENT_RE.sub(" ", sql)
    cleaned = _LINE_COMMENT_RE.sub(" ", cleaned)
    return _STRING_LITERAL_RE.sub("''", cleaned)


def check_readonly_sql(sql: str) -> str | None:
    """Return an error reason if SQL is not strictly read-only, else None."""
    if not sql or not sql.strip():
        return "SQL query is empty."

    cleaned = _strip_comments_and_strings(sql).strip()
    # Allow a single optional trailing semicolon, reject multi-statement batches
    no_trailing = cleaned.rstrip(";").strip()
    if ";" in no_trailing:
        return "Multiple stacked SQL statements are not permitted in read-only execution."

    first_tok_match = re.match(r"^\(?\s*([A-Za-z]+)", no_trailing)
    first_tok = first_tok_match.group(1).upper() if first_tok_match else ""
    if first_tok not in ("SELECT", "WITH", "EXPLAIN", "VALUES"):
        return f"Only read-only SELECT / WITH / EXPLAIN queries may be executed (found '{first_tok or 'unknown'}')."

    forbidden = _FORBIDDEN_KEYWORDS_RE.search(no_trailing)
    if forbidden:
        return f"Blocked non-read-only SQL keyword '{forbidden.group(1).upper()}'."

    return None


def inspect_schema(session: Session, table_filter: str = "") -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Return live database tables, columns, primary/foreign keys, and row counts."""
    bind = session.get_bind()
    inspector = sa_inspect(bind)
    dialect_name = normalize_dialect(getattr(bind.dialect, "name", "postgresql"))
    q = table_filter.strip().lower()

    tables_out: list[dict[str, Any]] = []
    for tname in sorted(inspector.get_table_names()):
        if tname in _EXCLUDED_TABLES:
            continue
        if q and q not in tname.lower():
            continue
        pk_cols = set((inspector.get_pk_constraint(tname) or {}).get("constrained_columns") or [])
        fks = [
            {
                "columns": fk.get("constrained_columns") or [],
                "ref_table": fk.get("referred_table"),
                "ref_columns": fk.get("referred_columns") or [],
            }
            for fk in inspector.get_foreign_keys(tname)
        ]
        cols = [
            {
                "name": col["name"],
                "type": str(col["type"]),
                "nullable": bool(col.get("nullable", True)),
                "pk": col["name"] in pk_cols,
            }
            for col in inspector.get_columns(tname)
        ]
        row_count: int | None = None
        try:
            # Table name comes directly from SQLAlchemy inspector metadata
            quoted = bind.dialect.identifier_preparer.quote(tname)
            row_count = int(session.execute(text(f"SELECT COUNT(*) FROM {quoted}")).scalar() or 0)
        except Exception:
            session.rollback()
        tables_out.append({
            "table": tname,
            "row_count": row_count,
            "columns": cols,
            "foreign_keys": fks,
        })

    result = {
        "dialect": dialect_name,
        "table_count": len(tables_out),
        "tables": tables_out,
    }
    return result, None


def execute_readonly_sql(
    session: Session,
    sql: str,
    limit: int = 100,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Safely run a read-only SQL query against the connected operational DB."""
    err = check_readonly_sql(sql)
    if err:
        return {"error": f"Read-only SQL policy blocked query: {err}", "sql": sql}, None

    bind = session.get_bind()
    dialect_label = normalize_dialect(getattr(bind.dialect, "name", "postgresql"))
    max_rows = max(1, min(int(limit or 100), 250))
    clean_sql = sql.strip().rstrip(";").strip()

    t0 = time.perf_counter()
    try:
        res = session.execute(text(clean_sql))
        columns = list(res.keys())
        fetched = res.fetchmany(max_rows + 1)
        truncated = len(fetched) > max_rows
        rows = fetched[:max_rows]
        records = [
            {col_name: (val.isoformat() if hasattr(val, "isoformat") else val) for col_name, val in zip(columns, row)}
            for row in rows
        ]
    except Exception as exc:
        session.rollback()
        return {
            "error": f"SQL execution error ({dialect_label}): {exc}",
            "dialect": dialect_label,
            "sql": clean_sql,
        }, None

    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
    payload = {
        "dialect": dialect_label,
        "sql": clean_sql,
        "row_count": len(records),
        "truncated": truncated,
        "execution_ms": elapsed_ms,
        "columns": columns,
        "records": records,
        "mode": "executed",
        "warnings": [],
    }
    artifact = {
        "kind": "sql_result",
        "title": f"{dialect_label} Query · {len(records)} row{'s' if len(records) != 1 else ''}",
        "data": payload,
    }
    return payload, artifact


def validate_sql_dialect(sql: str, dialect: str = "PostgreSQL") -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Lint and validate a SQL query for a target dialect (MSSQL, Oracle, PostgreSQL, MySQL, Snowflake, SQLite).

    Produces a structured `sql_result` card artifact so complex external-DB queries render
    with their dialect badge, Copy SQL action, and compatibility / optimization checks.
    """
    dialect_label = normalize_dialect(dialect)
    clean_sql = (sql or "").strip()
    if not clean_sql:
        return {"error": "SQL query is required."}, None

    stripped = _strip_comments_and_strings(clean_sql)
    warnings: list[str] = []
    upper = stripped.upper()

    # Check read-only vs write/DDL
    readonly_err = check_readonly_sql(clean_sql)
    is_readonly = readonly_err is None
    if not is_readonly:
        warnings.append(f"Non-read-only statement detected ({readonly_err}). Review carefully before executing in production.")

    # Dialect-specific compatibility checks
    if dialect_label == "MSSQL (T-SQL)":
        if re.search(r"\bLIMIT\s+\d+", upper):
            warnings.append("MSSQL uses SELECT TOP N or ORDER BY ... OFFSET M ROWS FETCH NEXT N ROWS ONLY instead of LIMIT.")
        if re.search(r"\bILIKE\b", upper):
            warnings.append("MSSQL does not support ILIKE; use LIKE with a case-insensitive collation (CI) or LOWER().")
        if re.search(r"\bNOW\s*\(\s*\)", upper):
            warnings.append("MSSQL uses GETDATE() or SYSDATETIMEOFFSET() instead of NOW().")
        if re.search(r"\bNVL\s*\(", upper):
            warnings.append("MSSQL uses ISNULL() or ANSI COALESCE() instead of Oracle NVL().")
        if re.search(r"\|\|", stripped):
            warnings.append("MSSQL string concatenation uses + or CONCAT() instead of ||.")
    elif dialect_label == "Oracle":
        if re.search(r"\bLIMIT\s+\d+", upper):
            warnings.append("Oracle 12c+ uses FETCH FIRST N ROWS ONLY (or ROWNUM <= N) instead of LIMIT.")
        if re.search(r"\bSELECT\s+TOP\s+\d+", upper):
            warnings.append("Oracle does not support TOP N; use FETCH FIRST N ROWS ONLY.")
        if re.search(r"\bILIKE\b", upper):
            warnings.append("Oracle does not support ILIKE; use LOWER(col) LIKE LOWER(...) or REGEXP_LIKE(..., 'i').")
        if re.search(r"\bGETDATE\s*\(\s*\)", upper) or re.search(r"\bNOW\s*\(\s*\)", upper):
            warnings.append("Oracle uses SYSDATE or SYSTIMESTAMP instead of GETDATE()/NOW().")
        if re.search(r"\bISNULL\s*\(", upper):
            warnings.append("Oracle uses NVL() or COALESCE() instead of ISNULL().")
    elif dialect_label == "PostgreSQL":
        if re.search(r"\bSELECT\s+TOP\s+\d+", upper):
            warnings.append("PostgreSQL uses LIMIT N (or FETCH FIRST N ROWS ONLY) instead of SELECT TOP N.")
        if re.search(r"\bNVL\s*\(", upper) or re.search(r"\bISNULL\s*\(", upper):
            warnings.append("PostgreSQL uses COALESCE() instead of NVL()/ISNULL().")
        if re.search(r"\bGETDATE\s*\(\s*\)", upper):
            warnings.append("PostgreSQL uses NOW() or CURRENT_TIMESTAMP instead of GETDATE().")
        if re.search(r"\bSYSDATE\b", upper):
            warnings.append("PostgreSQL uses CURRENT_TIMESTAMP / NOW() instead of Oracle SYSDATE.")
    elif dialect_label.startswith("MySQL"):
        if re.search(r"\bSELECT\s+TOP\s+\d+", upper):
            warnings.append("MySQL uses LIMIT N instead of SELECT TOP N.")
        if re.search(r"\bILIKE\b", upper):
            warnings.append("MySQL does not support ILIKE; use LIKE (case-insensitive under *_ci collations) or LOWER().")
        if re.search(r"\bNVL\s*\(", upper):
            warnings.append("MySQL uses IFNULL() or COALESCE() instead of NVL().")
        if re.search(r"\bFULL\s+(?:OUTER\s+)?JOIN\b", upper):
            warnings.append("MySQL does not support FULL OUTER JOIN natively; emulate with LEFT JOIN UNION RIGHT JOIN.")

    # General performance hint
    if re.search(r"\bSELECT\s+\*\s+FROM\b", upper) and "COUNT(*)" not in upper:
        warnings.append("Avoid SELECT * in production analytics queries; project explicit columns for index coverage.")

    payload = {
        "dialect": dialect_label,
        "sql": clean_sql,
        "is_readonly": is_readonly,
        "compatible": len(warnings) == 0,
        "warnings": warnings,
        "row_count": 0,
        "execution_ms": None,
        "columns": [],
        "records": [],
        "mode": "authored",
    }
    artifact = {
        "kind": "sql_result",
        "title": f"{dialect_label} SQL Query ({'Validated' if not warnings else f'{len(warnings)} note(s)'})",
        "data": payload,
    }
    return payload, artifact
