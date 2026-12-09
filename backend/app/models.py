"""Persistence model.

Two groups of tables live here:

* Optimus tables (users, teams, memberships, team applications, conversations,
  messages, pending actions, audit log) — the product's own state.
* ``sn_*`` / ``dt_*`` tables — the backing store for the *mock* ServiceNow and
  Dynatrace connectors. Real connectors don't use them.
"""

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import JSON, Column, UniqueConstraint
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso_utc(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


# --------------------------------------------------------------------------- #
# Optimus
# --------------------------------------------------------------------------- #
class User(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    email: str = Field(index=True, unique=True)
    name: str
    title: str = ""
    network_id: str = Field(default="", index=True)  # Pfizer NTID from PingFederate OAuth2
    cn_groups: list[str] = Field(default_factory=list, sa_column=Column(JSON))  # Parsed AD CN groups
    is_admin: bool = Field(default=False, index=True)  # Super User with Admin Dashboard
    is_site_manager: bool = Field(default=False, index=True)  # Can approve Team & App onboarding requests
    created_at: datetime = Field(default_factory=utcnow)


class Team(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(index=True, unique=True)
    description: str = ""
    lead_cn_group: str = ""    # Optional AD CN group auto-granting Team Lead on OAuth2 login
    member_cn_group: str = ""  # Optional AD CN group auto-granting Team Member on OAuth2 login
    approval_status: str = Field(default="approved", index=True)  # approved | pending | rejected
    requested_by_user_id: int | None = Field(default=None, foreign_key="user.id")
    created_at: datetime = Field(default_factory=utcnow)


class TeamMember(SQLModel, table=True):
    __table_args__ = (UniqueConstraint("team_id", "user_id"),)
    id: int | None = Field(default=None, primary_key=True)
    team_id: int = Field(foreign_key="team.id", index=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    role: str = "member"  # "lead" | "member"
    approval_status: str = Field(default="approved", index=True)  # approved | pending | rejected
    joined_at: datetime = Field(default_factory=utcnow)


class TeamApplication(SQLModel, table=True):
    """An application (CMDB CI) supported by a team, with its connection config."""

    __table_args__ = (UniqueConstraint("team_id", "ci_sys_id"),)
    id: int | None = Field(default=None, primary_key=True)
    team_id: int = Field(foreign_key="team.id", index=True)
    ci_sys_id: str = Field(index=True)
    name: str
    number: str  # CMDB CI number, e.g. CI-10428
    kind: str = ""  # Custom | SaaS | COTS
    # {"Production": {"assignment_group", "service", "offering", "dynatrace_entity"}, "Staging": {...}}
    config: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    runbook: str = ""  # markdown — the app "skill" the agent can read
    approval_status: str = Field(default="approved", index=True)  # approved | pending | rejected
    requested_by_user_id: int | None = Field(default=None, foreign_key="user.id")
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class AppManager(SQLModel, table=True):
    """Per-app delegation allowing a Team Member to configure a specific application (Leads have it by default)."""

    __tablename__ = "appmanager"
    __table_args__ = (UniqueConstraint("team_app_id", "user_id"),)
    id: int | None = Field(default=None, primary_key=True)
    team_app_id: int = Field(foreign_key="teamapplication.id", index=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    granted_by_user_id: int | None = Field(default=None, foreign_key="user.id")
    created_at: datetime = Field(default_factory=utcnow)


class ApprovalRequest(SQLModel, table=True):
    """Governance approval queue for Team Create, Team Join, and App Onboarding (reviewed by Site Manager / Admin)."""

    __tablename__ = "approvalrequest"
    id: int | None = Field(default=None, primary_key=True)
    request_type: str = Field(index=True)  # team_create | team_join | app_onboard | agent_global
    status: str = Field(default="pending", index=True)  # pending | approved | rejected
    requester_user_id: int = Field(foreign_key="user.id", index=True)
    team_id: int | None = Field(default=None, foreign_key="team.id", index=True)
    team_app_id: int | None = Field(default=None, foreign_key="teamapplication.id", index=True)
    agent_id: int | None = Field(default=None, foreign_key="agentdefinition.id", index=True)
    target_label: str = ""
    note: str = ""
    decision_note: str = ""
    decided_by_user_id: int | None = Field(default=None, foreign_key="user.id")
    created_at: datetime = Field(default_factory=utcnow)
    decided_at: datetime | None = None


class Conversation(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    team_id: int | None = Field(default=None, foreign_key="team.id", index=True)
    team_app_id: int | None = Field(default=None, foreign_key="teamapplication.id", index=True)
    title: str = "New conversation"
    pinned: bool = False
    # Tool names granted "Allow for Session" by the user in this conversation
    session_permissions: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    # Unique per-user temporary server folder under workspace_files/ (cleaned every 48h)
    workspace_folder: str = ""
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class Message(SQLModel, table=True):
    """One entry of the model transcript (OpenAI chat format) plus UI metadata."""

    id: int | None = Field(default=None, primary_key=True)
    conversation_id: int = Field(foreign_key="conversation.id", index=True)
    role: str  # user | assistant | tool
    content: str = ""
    tool_calls: list[dict[str, Any]] | None = Field(default=None, sa_column=Column(JSON))
    tool_call_id: str | None = None
    name: str | None = None  # tool name for role=tool
    meta: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=utcnow)


class PendingAction(SQLModel, table=True):
    """A write tool call proposed by the agent, waiting for a human decision."""

    id: int | None = Field(default=None, primary_key=True)
    conversation_id: int = Field(foreign_key="conversation.id", index=True)
    message_id: int = Field(foreign_key="message.id")
    tool_call_id: str
    tool: str
    arguments: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    summary: str = ""
    status: str = "pending"  # pending | approved | rejected | failed
    result: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON))
    decided_by: int | None = Field(default=None, foreign_key="user.id")
    created_at: datetime = Field(default_factory=utcnow)
    decided_at: datetime | None = None


class AuditLog(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    user_id: int | None = Field(default=None, foreign_key="user.id")
    action: str
    target: str = ""
    detail: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=utcnow)


class SessionFile(SQLModel, table=True):
    """A real file generated by the agent (report, CSV, script, plan.md, or browser screenshot)."""

    id: int | None = Field(default=None, primary_key=True)
    conversation_id: int = Field(foreign_key="conversation.id", index=True)
    filename: str = Field(index=True)
    mime_type: str = "text/plain"
    size_bytes: int = 0
    description: str = ""
    source: str = "agent"  # "agent" | "browser" | "script"
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class AgentDefinition(SQLModel, table=True):
    """Admin-customizable Inbuilt and Custom-Built Agent definitions (Prime Orchestrator + specialists)."""

    id: int | None = Field(default=None, primary_key=True)
    slug: str = Field(index=True, unique=True)  # prime | itsm | analyzer | configuration | formatting | browser | custom-*
    name: str
    role: str = ""  # Short subtitle shown in UI
    description: str = ""  # Routing description read by Prime Orchestrator
    icon: str = "sparkle"
    kind: str = "custom"  # "orchestrator" | "inbuilt" | "custom"
    enabled: bool = True
    default_model: str = ""  # Optional per-agent model override (blank = use workspace model)
    system_prompt: str = ""
    tools: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    skills: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    scope_team_id: int | None = Field(default=None, foreign_key="team.id", index=True)
    scope_app_id: int | None = Field(default=None, foreign_key="teamapplication.id", index=True)
    visibility: str = Field(default="global", index=True)  # private | team | global
    approval_status: str = Field(default="approved", index=True)  # approved | pending | rejected
    created_by_user_id: int | None = Field(default=None, foreign_key="user.id", index=True)
    canvas_config: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class WorkflowRun(SQLModel, table=True):
    """Durable execution record for a multi-step Agent Studio workflow (supports pause/resume & replay)."""

    __tablename__ = "workflowrun"
    id: int | None = Field(default=None, primary_key=True)
    workflow_agent_id: int = Field(foreign_key="agentdefinition.id", index=True)
    workflow_slug: str = Field(default="", index=True)
    conversation_id: int = Field(foreign_key="conversation.id", index=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    status: str = Field(default="running", index=True)  # running | waiting_approval | completed | failed | rejected
    prompt: str = ""
    paused_node_id: str = ""
    state_json: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    final_output: str = ""
    duration_ms: int = 0
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class WorkflowStepRun(SQLModel, table=True):
    """Per-node execution trace row for a WorkflowRun (enables Step I/O Inspector & Run History)."""

    __tablename__ = "workflowsteprun"
    id: int | None = Field(default=None, primary_key=True)
    run_id: int = Field(foreign_key="workflowrun.id", index=True)
    node_id: str = Field(index=True)
    node_type: str = ""
    label: str = ""
    status: str = Field(default="running")  # running | done | approval | skipped | error | rejected
    input_preview: str = ""
    output_text: str = ""
    branch_taken: str = ""
    duration_ms: int = 0
    meta: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class SharedResource(SQLModel, table=True):
    """Durable shared HTML presentation, visualization, dashboard, or file in the Library."""

    __tablename__ = "sharedresource"
    id: int | None = Field(default=None, primary_key=True)
    owner_user_id: int = Field(foreign_key="user.id", index=True)
    conversation_id: int | None = Field(default=None, foreign_key="conversation.id", index=True)
    session_file_id: int | None = Field(default=None, index=True)
    title: str
    filename: str
    mime_type: str = "text/html; charset=utf-8"
    resource_type: str = Field(default="html", index=True)  # presentation | visualization | dashboard | html | file
    visibility: str = Field(default="user", index=True)  # user | team | global
    shared_with_user_id: int | None = Field(default=None, foreign_key="user.id", index=True)
    shared_with_team_id: int | None = Field(default=None, foreign_key="team.id", index=True)
    storage_filename: str = ""
    note: str = ""
    size_bytes: int = 0
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


# --------------------------------------------------------------------------- #
# Mock ServiceNow store
# --------------------------------------------------------------------------- #
class SnCmdbCi(SQLModel, table=True):
    __tablename__ = "sn_cmdb_ci"
    sys_id: str = Field(primary_key=True)
    number: str = Field(index=True)
    name: str
    kind: str
    description: str = ""
    owner: str = ""
    support_group: str = ""
    service: str = ""
    offering: str = ""
    dynatrace_entity: str = ""
    environment: str = "Production"


class SnIncident(SQLModel, table=True):
    __tablename__ = "sn_incident"
    sys_id: str = Field(primary_key=True)
    number: str = Field(index=True, unique=True)
    short_description: str
    description: str = ""
    priority: str = "3 - Moderate"
    state: str = "New"
    assignment_group: str = Field(index=True)
    assigned_to: str = ""
    caller: str = ""
    opened_by: str = ""
    service: str = ""
    offering: str = ""
    cmdb_ci: str = ""
    category: str = ""
    work_notes: list[dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSON))
    opened_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    resolved_at: datetime | None = None


class SnChangeRequest(SQLModel, table=True):
    __tablename__ = "sn_change_request"
    sys_id: str = Field(primary_key=True)
    number: str = Field(index=True, unique=True)
    short_description: str
    description: str = ""
    type: str = "Normal"
    state: str = "New"
    risk: str = "Moderate"
    assignment_group: str = Field(index=True)
    requested_by: str = ""
    cmdb_ci: str = ""
    implementation_plan: str = ""
    backout_plan: str = ""
    test_plan: str = ""
    planned_start: datetime | None = None
    planned_end: datetime | None = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class SnRequestItem(SQLModel, table=True):
    __tablename__ = "sn_request_item"
    sys_id: str = Field(primary_key=True)
    number: str = Field(index=True, unique=True)
    short_description: str
    state: str = "Open"
    assignment_group: str = Field(index=True)
    requested_for: str = ""
    cmdb_ci: str = ""
    opened_at: datetime = Field(default_factory=utcnow)


# --------------------------------------------------------------------------- #
# Mock Dynatrace store
# --------------------------------------------------------------------------- #
class DtProblem(SQLModel, table=True):
    __tablename__ = "dt_problem"
    problem_id: str = Field(primary_key=True)
    display_id: str
    title: str
    severity: str  # AVAILABILITY | ERROR | PERFORMANCE | RESOURCE_CONTENTION
    status: str  # OPEN | CLOSED
    impact: str  # APPLICATION | SERVICE | INFRASTRUCTURE
    entity: str = Field(index=True)
    root_cause: str = ""
    affected_users: int = 0
    start_time: datetime = Field(default_factory=utcnow)
    end_time: datetime | None = None


class DtLog(SQLModel, table=True):
    """Mock Dynatrace Grail log store queried by Analyzer Agent DQL & log tools."""

    __tablename__ = "dt_log"
    id: int | None = Field(default=None, primary_key=True)
    timestamp: datetime = Field(default_factory=utcnow, index=True)
    entity: str = Field(index=True)
    service_name: str = ""
    loglevel: str = Field(default="INFO", index=True)  # ERROR | WARN | INFO
    status_code: int = 200
    trace_id: str = ""
    host: str = ""
    content: str = ""
    attributes: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))


# --------------------------------------------------------------------------- #
# Multi-file Agent Skill Packages (Standard SKILL.md + references/ + scripts/ + upstream/)
# --------------------------------------------------------------------------- #
class SkillPackage(SQLModel, table=True):
    """Structured multi-file Skill Package usable by Prime and Specialist Agents."""

    __tablename__ = "skillpackage"
    id: int | None = Field(default=None, primary_key=True)
    slug: str = Field(index=True, unique=True)
    name: str
    display_name: str = ""
    description: str = ""
    compatibility: str = ""
    license: str = "Pfizer Internal"
    version: str = "1.0.0"
    scope: str = Field(default="global", index=True)  # global | team | app
    scope_team_id: int | None = Field(default=None, foreign_key="team.id", index=True)
    scope_app_id: int | None = Field(default=None, foreign_key="teamapplication.id", index=True)
    target_agents: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    enabled: bool = True
    metadata_json: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    source_summary: str = ""
    created_by: str = ""
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class SkillFile(SQLModel, table=True):
    """Individual file inside a SkillPackage (e.g. SKILL.md, references/runtime.md, scripts/check.py)."""

    __tablename__ = "skillfile"
    id: int | None = Field(default=None, primary_key=True)
    skill_id: int = Field(foreign_key="skillpackage.id", index=True)
    path: str = Field(index=True)
    content: str = ""
    mime_type: str = "text/markdown"
    size_bytes: int = 0
    sha256: str = ""
    updated_at: datetime = Field(default_factory=utcnow)


# --------------------------------------------------------------------------- #
# DB-backed Model Providers & Global Settings (Encrypted Credentials at Rest)
# --------------------------------------------------------------------------- #
class SystemSetting(SQLModel, table=True):
    """Key-value operational settings persisted in PostgreSQL (e.g. default_model)."""

    __tablename__ = "systemsetting"
    key: str = Field(primary_key=True)
    value: str = ""
    updated_at: datetime = Field(default_factory=utcnow)


class ModelProvider(SQLModel, table=True):
    """Admin-customizable LLM Model Provider stored in PostgreSQL with encrypted secrets."""

    __tablename__ = "modelprovider"
    id: int | None = Field(default=None, primary_key=True)
    provider_id: str = Field(index=True, unique=True)
    label: str
    provider_type: str = "openai-compatible"  # "ollama" | "openai-compatible" | "azure" | "anthropic"
    wire_api: str = "completions"  # "completions" | "responses" (Copilot SDK BYOK wire_api)
    azure_api_version: str = ""    # Optional Azure OpenAI API version (e.g. "2024-10-21")
    base_url: str = ""
    base_url_env: str = ""
    api_key_enc: str = ""
    api_key_env: str = ""
    headers_enc: dict[str, str] = Field(default_factory=dict, sa_column=Column(JSON))
    headers_env: dict[str, str] = Field(default_factory=dict, sa_column=Column(JSON))
    enabled: bool = False
    discover_models: bool = False
    models: list[dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSON))
    temperature: float = 0.2
    max_tokens: int | None = None
    notes: str = ""
    is_inbuilt: bool = False
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


# --------------------------------------------------------------------------- #
# Encrypted Credential Vault & Reusable Custom Python Connectors
# --------------------------------------------------------------------------- #
class VaultSecret(SQLModel, table=True):
    """Encrypted-at-rest credential stored in PostgreSQL (Fernet AES-128-CBC + HMAC)."""

    __tablename__ = "vaultsecret"
    id: int | None = Field(default=None, primary_key=True)
    slug: str = Field(index=True, unique=True)
    name: str
    secret_type: str = "password"  # password | api_key | token | connection_string | ssh_key | certificate
    description: str = ""
    value_enc: str = ""
    scope: str = Field(default="app", index=True)  # global (admin-only) | team | app | user
    scope_team_id: int | None = Field(default=None, foreign_key="team.id", index=True)
    scope_app_id: int | None = Field(default=None, foreign_key="teamapplication.id", index=True)
    scope_env: str = Field(default="", index=True)  # e.g. "Production", "Staging", "QA", or "" for all envs
    scope_user_id: int | None = Field(default=None, foreign_key="user.id", index=True)
    created_by: str = ""
    last_used_at: datetime | None = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class CustomConnector(SQLModel, table=True):
    """Reusable Python connector definition shareable across applications and teams."""

    __tablename__ = "customconnector"
    id: int | None = Field(default=None, primary_key=True)
    slug: str = Field(index=True, unique=True)
    name: str
    category: str = "custom"  # database | api | observability | itsm | messaging | custom
    description: str = ""
    icon: str = "code"
    scope: str = Field(default="global", index=True)  # global | team | app
    scope_team_id: int | None = Field(default=None, foreign_key="team.id", index=True)
    scope_app_id: int | None = Field(default=None, foreign_key="teamapplication.id", index=True)
    config_schema: list[dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSON))
    secret_keys: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    code: str = ""
    is_inbuilt: bool = False
    enabled: bool = True
    created_by: str = ""
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
