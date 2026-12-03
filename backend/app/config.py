from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    app_name: str = "Optimus"
    database_url: str = f"sqlite:///{BACKEND_DIR / 'optimus.db'}"
    cors_origins: list[str] = ["http://localhost:5173", "http://localhost:8443"]

    # --- Auth -----------------------------------------------------------------
    # "dev": seeded user picker only (local development).
    # "hybrid": PingFederate/Keycloak OAuth 2.0 SSO + optional local dev picker.
    # "oauth2" (or "oidc"): strict PingFederate OAuth 2.0 SSO only (dev picker disabled).
    auth_mode: str = "dev"
    jwt_secret: str = "change-me-in-production-please-32b"
    jwt_ttl_minutes: int = 12 * 60

    # PingFederate / OAuth 2.0 Authorization Code + PKCE settings
    oauth_provider_name: str = "PingFederate SSO"
    oauth_client_id: str = ""
    oauth_client_secret: str = ""  # Optional (blank for public PKCE SPA; set for confidential client)
    oauth_authorize_url: str = ""  # e.g. https://fedauth.pfizer.com/as/authorization.oauth2
    oauth_token_url: str = ""      # e.g. https://fedauth.pfizer.com/as/token.oauth2
    oauth_userinfo_url: str = ""   # e.g. https://fedauth.pfizer.com/idp/userinfo.openid
    oauth_logout_url: str = ""
    oauth_scope: str = "openid profile email"
    oauth_network_id_claim: str = "ntid"   # Pfizer Network ID claim (falls back to uid / preferred_username / sub)
    oauth_groups_claim: str = "memberOf"   # AD CN group DNs claim (falls back to groups / cn_groups)

    oidc_issuer: str = ""    # Token issuer (iss)
    oidc_audience: str = ""  # Expected token audience (aud)
    oidc_jwks_url: str = ""  # PingFederate /pf/JWKS or Keycloak /certs
    oidc_email_claim: str = "email"

    # --- Model providers (BYOK) & Agent Harness -------------------------------
    providers_file: Path = BACKEND_DIR / "providers.json"
    default_model: str = "ollama/qwen3:8b"
    harness_engine: str = "copilot-sdk"  # "copilot-sdk" (official github-copilot-sdk BYOK) | "direct"
    copilot_cli_log_level: str = "warning"
    llm_timeout_seconds: float = 180
    agent_max_steps: int = 12
    agent_max_continuation_rounds: int = 6
    session_workspace_ttl_hours: int = 48  # Auto-cleanup temporary session folders every 2 days
    session_cleanup_interval_hours: int = 6

    # --- Integrations ---------------------------------------------------------
    # "mock" serves deterministic sample data through the same connector interface
    # that real ServiceNow / Dynatrace connectors implement.
    servicenow_mode: str = "mock"
    dynatrace_mode: str = "mock"


@lru_cache
def get_settings() -> Settings:
    return Settings()
