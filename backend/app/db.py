from collections.abc import Iterator

from sqlalchemy import inspect, text
from sqlmodel import Session, SQLModel, create_engine

from .config import get_settings

settings = get_settings()
is_sqlite = settings.database_url.startswith("sqlite")
connect_args = {"check_same_thread": False} if is_sqlite else {}
engine = create_engine(
    settings.database_url,
    connect_args=connect_args,
    pool_pre_ping=not is_sqlite,
)


def _ensure_schema_columns() -> None:
    """Safely add newer columns to existing SQLite or PostgreSQL databases without wiping data."""
    inspector = inspect(engine)
    dialect = engine.dialect.name
    tables = set(inspector.get_table_names())

    migrations: list[tuple[str, str, str]] = [
        ("user", "network_id", "VARCHAR NOT NULL DEFAULT ''"),
        ("user", "cn_groups", "JSON NOT NULL DEFAULT '[]'" if dialect == "postgresql" else "JSON DEFAULT '[]'"),
        ("user", "is_admin", "BOOLEAN NOT NULL DEFAULT FALSE" if dialect == "postgresql" else "BOOLEAN NOT NULL DEFAULT 0"),
        ("user", "is_site_manager", "BOOLEAN NOT NULL DEFAULT FALSE" if dialect == "postgresql" else "BOOLEAN NOT NULL DEFAULT 0"),
        ("team", "lead_cn_group", "VARCHAR NOT NULL DEFAULT ''"),
        ("team", "member_cn_group", "VARCHAR NOT NULL DEFAULT ''"),
        ("team", "approval_status", "VARCHAR NOT NULL DEFAULT 'approved'"),
        ("team", "requested_by_user_id", "INTEGER"),
        ("teammember", "approval_status", "VARCHAR NOT NULL DEFAULT 'approved'"),
        ("teamapplication", "approval_status", "VARCHAR NOT NULL DEFAULT 'approved'"),
        ("teamapplication", "requested_by_user_id", "INTEGER"),
        (
            "conversation",
            "session_permissions",
            "JSON NOT NULL DEFAULT '[]'" if dialect == "postgresql" else "JSON DEFAULT '[]'",
        ),
        ("conversation", "workspace_folder", "VARCHAR NOT NULL DEFAULT ''"),
        ("modelprovider", "wire_api", "VARCHAR NOT NULL DEFAULT 'completions'"),
        ("modelprovider", "azure_api_version", "VARCHAR NOT NULL DEFAULT ''"),
        ("vaultsecret", "scope_env", "VARCHAR NOT NULL DEFAULT ''"),
        ("vaultsecret", "scope_user_id", "INTEGER"),
        ("agentdefinition", "visibility", "VARCHAR NOT NULL DEFAULT 'global'"),
        ("agentdefinition", "approval_status", "VARCHAR NOT NULL DEFAULT 'approved'"),
        ("agentdefinition", "created_by_user_id", "INTEGER"),
        (
            "agentdefinition",
            "canvas_config",
            "JSON NOT NULL DEFAULT '{}'" if dialect == "postgresql" else "JSON DEFAULT '{}'",
        ),
        ("approvalrequest", "agent_id", "INTEGER"),
    ]
    with engine.begin() as conn:
        for table, column, ddl in migrations:
            if table not in tables:
                continue
            existing = {c["name"] for c in inspector.get_columns(table)}
            if column in existing:
                continue
            quoted_table = f'"{table}"'
            if dialect == "postgresql":
                conn.execute(text(f"ALTER TABLE {quoted_table} ADD COLUMN IF NOT EXISTS {column} {ddl}"))
            else:
                conn.execute(text(f"ALTER TABLE {quoted_table} ADD COLUMN {column} {ddl}"))


def init_db() -> None:
    from . import models  # noqa: F401  (register tables)

    SQLModel.metadata.create_all(engine)
    _ensure_schema_columns()


def get_session() -> Iterator[Session]:
    with Session(engine) as session:
        yield session
