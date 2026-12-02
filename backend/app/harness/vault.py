"""Encrypted Credential Vault backed by PostgreSQL (`vaultsecret`).

Encrypts database passwords, API keys, OAuth tokens, connection strings, and
certificates at rest with Fernet (AES-128-CBC + HMAC-SHA256). Raw secret values
are NEVER returned over HTTP or exposed to LLM prompts; they are decrypted only
server-side at connection / sandboxed connector execution time.
"""

from __future__ import annotations

import base64
import hashlib
import os
import re
from typing import Any
from urllib.parse import urlparse

from cryptography.fernet import Fernet, InvalidToken
from sqlmodel import Session, col, select

from ..config import get_settings
from ..models import VaultSecret, iso_utc, utcnow

_VAULT_ENC_PREFIX = "enc:v1:"
_VALID_SECRET_TYPES = {"password", "api_key", "token", "connection_string", "ssh_key", "certificate"}


class VaultError(RuntimeError):
    pass


class VaultPermissionError(VaultError):
    pass


def _vault_fernet() -> Fernet:
    settings = get_settings()
    seed_secret = os.environ.get("VAULT_ENCRYPTION_KEY") or f"{settings.jwt_secret}:optimus-vault-v1"
    digest = hashlib.sha256(seed_secret.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_vault_value(raw: str) -> str:
    val = (raw or "").strip()
    if not val:
        raise VaultError("Secret value cannot be empty.")
    if val.startswith(_VAULT_ENC_PREFIX):
        return val
    return _VAULT_ENC_PREFIX + _vault_fernet().encrypt(val.encode("utf-8")).decode("ascii")


def decrypt_vault_value(stored: str) -> str:
    val = (stored or "").strip()
    if not val:
        return ""
    if not val.startswith(_VAULT_ENC_PREFIX):
        return val
    try:
        return _vault_fernet().decrypt(val[len(_VAULT_ENC_PREFIX):].encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise VaultError("Unable to decrypt stored vault secret (key mismatch).") from exc


def slugify_secret(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (name or "").strip().lower()).strip("-")
    return slug[:64] or "vault-secret"


def mask_secret_preview(raw: str) -> str:
    if not raw:
        return ""
    if len(raw) >= 4:
        return f"••••{raw[-4:]}"
    return "••••"


def vault_secret_view(row: VaultSecret) -> dict[str, Any]:
    preview = ""
    if row.value_enc:
        try:
            preview = mask_secret_preview(decrypt_vault_value(row.value_enc))
        except VaultError:
            preview = "••••"
    return {
        "id": row.id,
        "slug": row.slug,
        "name": row.name,
        "secret_type": row.secret_type,
        "description": row.description,
        "preview": preview,
        "configured": bool(row.value_enc),
        "scope": row.scope,
        "scope_team_id": row.scope_team_id,
        "scope_app_id": row.scope_app_id,
        "scope_env": row.scope_env or "",
        "scope_user_id": row.scope_user_id,
        "created_by": row.created_by,
        "last_used_at": iso_utc(row.last_used_at),
        "created_at": iso_utc(row.created_at),
        "updated_at": iso_utc(row.updated_at),
    }


def _env_matches(row_env: str, requested_env: str | None) -> bool:
    """Return True if a secret's scope_env applies to the requested environment."""
    if not requested_env:
        return True
    if not (row_env or "").strip():
        return True
    return row_env.strip().lower() == requested_env.strip().lower()


def list_vault_secrets(
    session: Session,
    *,
    team_id: int | None = None,
    app_id: int | None = None,
    env: str | None = None,
    user_id: int | None = None,
) -> list[dict[str, Any]]:
    rows = session.exec(select(VaultSecret).order_by(col(VaultSecret.updated_at).desc())).all()
    out: list[dict[str, Any]] = []
    for row in rows:
        if not _env_matches(row.scope_env or "", env):
            continue
        if row.scope == "global":
            out.append(vault_secret_view(row))
        elif row.scope == "user":
            if user_id is not None and row.scope_user_id == user_id:
                out.append(vault_secret_view(row))
        elif row.scope == "team" and (team_id is None or row.scope_team_id == team_id):
            out.append(vault_secret_view(row))
        elif row.scope == "app" and (app_id is None or row.scope_app_id == app_id):
            out.append(vault_secret_view(row))
    return out


def create_vault_secret(
    session: Session,
    *,
    name: str,
    value: str,
    secret_type: str = "password",
    description: str = "",
    scope: str = "app",
    scope_team_id: int | None = None,
    scope_app_id: int | None = None,
    scope_env: str = "",
    scope_user_id: int | None = None,
    slug: str | None = None,
    created_by: str = "",
    is_admin: bool = True,
) -> VaultSecret:
    clean_name = (name or "").strip()
    if not clean_name:
        raise VaultError("Secret name is required.")
    clean_type = secret_type if secret_type in _VALID_SECRET_TYPES else "password"
    clean_scope = scope if scope in ("global", "team", "app", "user") else "app"
    if clean_scope == "global" and not is_admin:
        raise VaultPermissionError("Only Administrators can create Global Vault secrets.")
    if clean_scope == "user" and scope_user_id is None:
        raise VaultError("User-scoped Vault secrets require an authenticated user.")
    clean_env = "" if clean_scope == "global" and not (scope_env or "").strip() else (scope_env or "").strip()
    base_slug = slugify_secret(slug or clean_name)
    final_slug = base_slug
    idx = 2
    while session.exec(select(VaultSecret).where(VaultSecret.slug == final_slug)).first():
        final_slug = f"{base_slug}-{idx}"
        idx += 1

    row = VaultSecret(
        slug=final_slug,
        name=clean_name,
        secret_type=clean_type,
        description=(description or "").strip(),
        value_enc=encrypt_vault_value(value),
        scope=clean_scope,
        scope_team_id=scope_team_id if clean_scope in ("team", "app") else None,
        scope_app_id=scope_app_id if clean_scope == "app" else None,
        scope_env=clean_env,
        scope_user_id=scope_user_id if clean_scope == "user" else None,
        created_by=created_by,
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def update_vault_secret(
    session: Session,
    secret_id: int,
    *,
    name: str | None = None,
    value: str | None = None,
    secret_type: str | None = None,
    description: str | None = None,
    scope: str | None = None,
    scope_env: str | None = None,
    actor_user_id: int | None = None,
    is_admin: bool = True,
) -> VaultSecret:
    row = session.get(VaultSecret, secret_id)
    if not row:
        raise VaultError("Vault secret not found.")
    if row.scope == "global" and not is_admin:
        raise VaultPermissionError("Only Administrators can modify or rotate Global Vault secrets.")
    if row.scope == "user" and actor_user_id is not None and row.scope_user_id != actor_user_id:
        raise VaultPermissionError("You can only modify your own User-scoped Vault secrets.")
    if scope is not None:
        if scope == "global" and not is_admin:
            raise VaultPermissionError("Only Administrators can set Global scope on Vault secrets.")
        if scope in ("global", "team", "app", "user"):
            row.scope = scope
            if scope == "user" and actor_user_id is not None:
                row.scope_user_id = actor_user_id
    if scope_env is not None:
        row.scope_env = scope_env.strip()
    if name is not None and name.strip():
        row.name = name.strip()
    if secret_type is not None and secret_type in _VALID_SECRET_TYPES:
        row.secret_type = secret_type
    if description is not None:
        row.description = description.strip()
    if value is not None and value.strip():
        row.value_enc = encrypt_vault_value(value)
    row.updated_at = utcnow()
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def delete_vault_secret(
    session: Session,
    secret_id: int,
    *,
    actor_user_id: int | None = None,
    is_admin: bool = True,
) -> str:
    row = session.get(VaultSecret, secret_id)
    if not row:
        raise VaultError("Vault secret not found.")
    if row.scope == "global" and not is_admin:
        raise VaultPermissionError("Only Administrators can delete Global Vault secrets.")
    if row.scope == "user" and actor_user_id is not None and row.scope_user_id != actor_user_id:
        raise VaultPermissionError("You can only delete your own User-scoped Vault secrets.")
    slug = row.slug
    session.delete(row)
    session.commit()
    return slug


def resolve_vault_secret(session: Session, ref: int | str | None) -> str:
    """Resolve a vault secret by numeric ID or slug strictly server-side."""
    if ref is None or str(ref).strip() == "":
        return ""
    row: VaultSecret | None = None
    if isinstance(ref, int) or str(ref).strip().isdigit():
        row = session.get(VaultSecret, int(ref))
    if row is None:
        row = session.exec(select(VaultSecret).where(VaultSecret.slug == str(ref).strip())).first()
    if not row:
        raise VaultError(f"Referenced Vault secret '{ref}' was not found.")
    val = decrypt_vault_value(row.value_enc)
    row.last_used_at = utcnow()
    session.add(row)
    session.commit()
    return val


def _default_demo_pg_password() -> str:
    env_pw = os.environ.get("OPTIMUS_DEMO_PG_PASSWORD", "").strip()
    if env_pw:
        return env_pw
    db_url = get_settings().database_url
    if db_url.startswith("postgresql"):
        parsed = urlparse(db_url)
        if parsed.password:
            return parsed.password
    return "optimus_dev_password"


def ensure_default_vault_secrets(session: Session) -> None:
    """Seed encrypted credentials for the local Docker demo DBs (PG, MySQL, MSSQL, Oracle, Redis)."""
    target_pg_pw = _default_demo_pg_password()
    existing_pg = session.exec(select(VaultSecret).where(VaultSecret.slug == "optimus-local-pg-pass")).first()
    if existing_pg:
        try:
            current_pw = decrypt_vault_value(existing_pg.value_enc)
            if current_pw == "optimus" and target_pg_pw != "optimus":
                existing_pg.value_enc = encrypt_vault_value(target_pg_pw)
                existing_pg.updated_at = utcnow()
                session.add(existing_pg)
                session.commit()
        except Exception:
            pass

    defaults = [
        (
            "optimus-local-pg-pass",
            "Optimus Local PostgreSQL Password",
            target_pg_pw,
            "Encrypted password for local Docker PostgreSQL (127.0.0.1:5432/optimus).",
        ),
        (
            "demo-mysql-pass",
            "Docker MySQL 8.4 Password",
            os.environ.get("OPTIMUS_DEMO_MYSQL_PASSWORD", "optimus_mysql_pass"),
            "Encrypted password for Docker MySQL 8.4 demo instance (127.0.0.1:3306/pfizer_orders, user pfizer_ro).",
        ),
        (
            "demo-mssql-pass",
            "Docker MSSQL / Azure SQL Password",
            os.environ.get("OPTIMUS_DEMO_MSSQL_PASSWORD", "Optimus_Mssql_Pass1!"),
            "Encrypted password for Docker Azure SQL Edge / MSSQL demo instance (127.0.0.1:1433/pfizer_supply, user sa).",
        ),
        (
            "demo-oracle-pass",
            "Docker Oracle 23ai Password",
            os.environ.get("OPTIMUS_DEMO_ORACLE_PASSWORD", "Optimus_Oracle_Pass1"),
            "Encrypted password for Docker Oracle Free 23ai demo instance (127.0.0.1:1521/FREEPDB1, user pfizer_clinical).",
        ),
        (
            "demo-redis-pass",
            "Docker Redis 7 Password",
            os.environ.get("OPTIMUS_DEMO_REDIS_PASSWORD", "optimus_redis_pass"),
            "Encrypted password for Docker Redis 7 cache demo instance (127.0.0.1:6379/db0).",
        ),
    ]
    for slug, name, val, desc in defaults:
        if session.exec(select(VaultSecret).where(VaultSecret.slug == slug)).first():
            continue
        try:
            create_vault_secret(
                session,
                name=name,
                slug=slug,
                value=val,
                secret_type="password",
                description=desc,
                scope="global",
                created_by="System",
                is_admin=True,
            )
        except Exception:
            session.rollback()
