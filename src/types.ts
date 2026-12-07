export type CopilotMode = "Ask" | "Plan" | "Agent";
export type EnvironmentName = string;

export interface EnvMeta {
  id: string;
  name: string;
  color: string;
}

export interface AuthConfig {
  auth_mode: "dev" | "hybrid" | "oauth2" | "oidc";
  dev_login_enabled: boolean;
  oidc_configured: boolean;
  oauth_configured: boolean;
  oauth_provider_name: string;
  oauth_client_id: string;
  oauth_authorize_url: string;
  oauth_logout_url: string;
  oauth_scope: string;
  servicenow_mode: string;
  dynatrace_mode: string;
}

export interface User {
  id: number;
  email: string;
  name: string;
  title?: string;
  network_id?: string;
  cn_groups?: string[];
  is_admin?: boolean;
  is_site_manager?: boolean;
  can_approve?: boolean;
  has_approved_team?: boolean;
  pending_requests_count?: number;
  persona?: "admin" | "site_manager" | "lead" | "user";
}

export interface TeamMember {
  id: number;
  name: string;
  email: string;
  title?: string;
  network_id?: string;
  role: "lead" | "member";
  approval_status?: "approved" | "pending" | "rejected";
  is_admin?: boolean;
  is_site_manager?: boolean;
  managed_app_ids?: number[];
}

export interface Team {
  id: number;
  name: string;
  initials: string;
  description: string;
  lead_cn_group?: string;
  member_cn_group?: string;
  approval_status?: "approved" | "pending" | "rejected";
  my_approval_status?: "approved" | "pending" | "rejected" | null;
  can_onboard_app?: boolean;
  leads: { id: number; name: string; email: string }[];
  member_count: number;
  app_count: number;
  my_role: "lead" | "member" | null;
  members: TeamMember[];
}

export interface CustomConnection {
  id: string;
  name: string;
  type: string;
  endpoint: string;
  detail: string;
  category?: "integration" | "database" | "python_connector" | "nas";
  // DBCode-style multi-DB fields
  db_type?: string;
  dialect?: string;
  host?: string;
  port?: string | number;
  database?: string;
  username?: string;
  schema?: string;
  ssl_mode?: string;
  extra_params?: Record<string, string>;
  vault_secret_id?: number | null;
  vault_secret_slug?: string;
  // NAS / File Share / Object Storage fields
  protocol?: string;
  mount_path?: string;
  // Reusable Custom Connector fields
  connector_id?: number;
  connector_slug?: string;
  instance_config?: Record<string, string>;
  vault_bindings?: Record<string, string>;
}

export interface VaultSecretItem {
  id: number;
  slug: string;
  name: string;
  secret_type: "password" | "api_key" | "token" | "connection_string" | "ssh_key" | "certificate" | string;
  description: string;
  preview: string;
  configured: boolean;
  scope: "global" | "team" | "app" | "user";
  scope_team_id: number | null;
  scope_app_id: number | null;
  scope_env?: string;
  scope_user_id?: number | null;
  created_by: string;
  last_used_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface DbEngineField {
  key: string;
  label: string;
  placeholder?: string;
  required?: boolean;
  default?: string;
}

export interface DbEngineMeta {
  id: string;
  name: string;
  category: string;
  default_port: number;
  dialect: string;
  color: string;
  python_module: string;
  driver_installed: boolean;
  fields: DbEngineField[];
}

export interface ConnectorSchemaField {
  key: string;
  label: string;
  type?: string;
  required?: boolean;
  placeholder?: string;
  default?: string;
}

export interface CustomConnectorDef {
  id: number;
  slug: string;
  name: string;
  category: "database" | "api" | "observability" | "itsm" | "messaging" | "custom" | string;
  description: string;
  icon: string;
  scope: "global" | "team" | "app";
  scope_team_id: number | null;
  scope_app_id: number | null;
  config_schema: ConnectorSchemaField[];
  secret_keys: string[];
  code: string;
  is_inbuilt: boolean;
  enabled: boolean;
  created_by: string;
  created_at: string;
  updated_at: string;
}

export interface CustomSkill {
  id: string;
  name: string;
  description: string;
  content: string;
}

export interface CustomTool {
  id: string;
  name: string;
  description: string;
  source: string;
  kind: "read" | "write";
  endpoint: string;
}

export interface EnvConnection {
  assignment_group: string;
  service: string;
  offering: string;
  dynatrace_entity: string;
  connections?: CustomConnection[];
}

export interface AppConfigPayload {
  environments?: EnvMeta[];
  enabled_agents?: string[];
  cmdb_defaults?: Partial<EnvConnection>;
  Production?: EnvConnection;
  Staging?: EnvConnection;
  skills?: CustomSkill[];
  tools?: CustomTool[];
  [envName: string]: EnvConnection | EnvMeta[] | CustomSkill[] | CustomTool[] | string[] | Partial<EnvConnection> | undefined;
}

export interface AppManagerItem {
  user_id: number;
  name: string;
  email: string;
  network_id?: string;
}

export interface TeamApp {
  id: number;
  team_id: number;
  team_name?: string;
  ci_sys_id: string;
  name: string;
  number: string;
  kind: string;
  config: AppConfigPayload;
  environments?: EnvMeta[];
  runbook: string;
  configured: boolean;
  approval_status?: "approved" | "pending" | "rejected";
  can_configure?: boolean;
  can_access_workspace?: boolean;
  is_app_manager?: boolean;
  app_managers?: AppManagerItem[];
  updated_at: string;
}

export interface CmdbCi {
  sys_id: string;
  number: string;
  name: string;
  kind: string;
  description: string;
  owner: string;
  support_group: string;
  service: string;
  offering: string;
  dynatrace_entity: string;
}

export interface WorkNote {
  author: string;
  at: string;
  text: string;
}

export interface Incident {
  sys_id: string;
  number: string;
  short_description: string;
  description: string;
  priority: string;
  state: string;
  assignment_group: string;
  assigned_to: string;
  caller: string;
  opened_by: string;
  service: string;
  offering: string;
  cmdb_ci: string;
  category: string;
  work_notes: WorkNote[];
  opened_at: string;
  updated_at: string;
  resolved_at: string | null;
}

export interface ChangeRequest {
  sys_id: string;
  number: string;
  short_description: string;
  description: string;
  type: string;
  state: string;
  risk: string;
  assignment_group: string;
  requested_by: string;
  cmdb_ci: string;
  implementation_plan: string;
  backout_plan: string;
  test_plan: string;
  planned_start: string | null;
  planned_end: string | null;
  created_at: string;
  updated_at: string;
}

export interface ServiceRequest {
  sys_id: string;
  number: string;
  short_description: string;
  state: string;
  assignment_group: string;
  requested_for: string;
  cmdb_ci: string;
  opened_at: string;
}

export interface DynatraceEntity {
  entityId: string;
  displayName: string;
  type: string;
  health: "HEALTHY" | "DEGRADED" | "CRITICAL";
  open_problems: number;
}

export interface DynatraceProblem {
  problem_id: string;
  display_id: string;
  title: string;
  severity: string;
  status: "OPEN" | "CLOSED";
  impact: string;
  entity: string;
  root_cause: string;
  affected_users: number;
  start_time: string;
  end_time: string | null;
}

export interface MetricSeries {
  entity: string;
  metric: string;
  label: string;
  unit: string;
  baseline: number | null;
  points: { t: string; v: number }[];
}

export interface WorkspaceSnapshot {
  app: TeamApp;
  environment: EnvironmentName;
  connectors: { itsm: string; observability: string };
  incidents: Incident[];
  changes: ChangeRequest[];
  requests: ServiceRequest[];
  dynatrace: {
    entity: DynatraceEntity | null;
    problems: DynatraceProblem[];
    metric: MetricSeries | null;
  };
}

export interface ModelOption {
  id: string;
  ref: string;
  label: string;
  vision?: boolean;
  tools?: boolean;
  provider_id: string;
  provider_label: string;
}

export interface ProviderModelItem {
  id: string;
  ref?: string;
  label: string;
  vision?: boolean;
  tools?: boolean;
  enabled?: boolean;
}

export type ProviderProtocolType = "ollama" | "openai-compatible" | "azure" | "anthropic";

export interface CopilotSdkStatus {
  engine: string;
  package: string;
  sdk_version: string;
  cli_version?: string | null;
  protocol_version?: number | null;
  mode: string;
  byok: boolean;
  connected: boolean;
  error?: string;
}

export interface ProviderView {
  id: string;
  db_id?: number;
  label: string;
  type: ProviderProtocolType;
  wire_api?: "completions" | "responses";
  azure_api_version?: string;
  base_url: string;
  base_url_env: string;
  api_key_env: string;
  api_key_configured: boolean;
  api_key_preview: string;
  headers_configured: Record<string, boolean>;
  headers_env?: Record<string, string>;
  enabled: boolean;
  ready: boolean;
  discover_models: boolean;
  temperature?: number;
  max_tokens?: number | null;
  is_inbuilt?: boolean;
  models: ProviderModelItem[];
  notes: string;
  updated_at?: string;
}

export interface ProvidersPayload {
  default_model: string;
  providers: ProviderView[];
  available_models: ModelOption[];
  created_id?: string;
  discovered_count?: number;
  sdk_status?: CopilotSdkStatus;
}

export interface SessionFile {
  id: number;
  conversation_id: number;
  filename: string;
  mime_type: string;
  size_bytes: number;
  description: string;
  source: "agent" | "browser" | "script" | string;
  download_url: string;
  preview_url: string;
  created_at: string;
  updated_at?: string;
}

export interface VisualAuditIssue {
  type: string;
  slide?: number;
  detail: string;
  suggestion?: string;
  source?: "dom" | "vision";
}

export interface VisionCritiqueSummary {
  model?: string;
  passed: boolean;
  score: number;
  summary: string;
  views_checked?: number;
}

export interface VisualAuditReport {
  passed: boolean;
  issue_count: number;
  slides_checked: number;
  issues: VisualAuditIssue[];
  vision_critique?: VisionCritiqueSummary | null;
}

export interface BrowserFrameData {
  step: number;
  label: string;
  url: string;
  title: string;
  file: SessionFile;
  console_errors: string[];
  failed_requests: string[];
  visual_audit?: VisualAuditReport;
}

export interface AgentDefinition {
  id: number;
  slug: string;
  name: string;
  role: string;
  description: string;
  icon: string;
  kind: "orchestrator" | "inbuilt" | "custom";
  enabled: boolean;
  default_model: string;
  system_prompt: string;
  tools: string[];
  skills: string[];
  scope_team_id: number | null;
  scope_app_id: number | null;
  is_inbuilt: boolean;
  updated_at?: string;
}

export interface AgentCatalog {
  tools: { name: string; source: string; kind: "read" | "write"; description: string }[];
  skills: { id: string; name: string; description: string }[];
}

export interface SkillFileItem {
  id: number;
  path: string;
  content: string;
  mime_type: string;
  size_bytes: number;
  sha256: string;
  updated_at?: string;
}

export interface SkillPackageSummary {
  id: number;
  slug: string;
  name: string;
  display_name: string;
  description: string;
  compatibility: string;
  license: string;
  version: string;
  scope: "global" | "team" | "app" | string;
  scope_team_id: number | null;
  scope_app_id: number | null;
  target_agents: string[];
  enabled: boolean;
  source_summary: string;
  created_by: string;
  file_count: number;
  file_paths: string[];
  created_at: string;
  updated_at: string;
}

export interface SkillValidationCheck {
  id: string;
  label: string;
  status: "pass" | "warn" | "fail";
  detail: string;
}

export interface SkillValidationReport {
  valid: boolean;
  score: number;
  passed: number;
  total: number;
  errors: string[];
  warnings: string[];
  checks: SkillValidationCheck[];
  skill_md_lines: number;
  has_evals: boolean;
  eval_count: number;
}

export interface SkillPackageDetail extends SkillPackageSummary {
  metadata: Record<string, unknown>;
  validation?: SkillValidationReport;
  files: SkillFileItem[];
}

export interface AgentActivityItem {
  id: string;
  kind?: string;
  phase?: string;
  icon: string;
  agent: string;
  label: string;
  detail?: string;
  status: "running" | "done" | "pending" | "error";
}

export interface TodoStepItem {
  step: number;
  status: "pending" | "in_progress" | "done" | "blocked";
  text: string;
}

export interface TodoPlanState {
  goal: string;
  total: number;
  completed: number;
  remaining: number;
  steps: TodoStepItem[];
}

export interface DqlResultData {
  dql: string;
  row_count: number;
  columns: string[];
  records: Record<string, unknown>[];
}

export interface SqlResultData {
  dialect: string;
  sql: string;
  row_count: number;
  truncated?: boolean;
  execution_ms?: number | null;
  columns: string[];
  records: Record<string, unknown>[];
  mode?: "executed" | "authored";
  compatible?: boolean;
  warnings?: string[];
}

export type ApprovalDecision = "allow_once" | "allow_session" | "reject";
export type ReasoningEffort = "auto" | "low" | "medium" | "high";

export interface Artifact {
  kind:
    | "metrics"
    | "incidents"
    | "problems"
    | "changes"
    | "record"
    | "runbook"
    | "file"
    | "browser_frame"
    | "dql_result"
    | "sql_result"
    | "html_preview";
  title: string;
  data: unknown;
}

export interface ToolTraceItem {
  id: string;
  tool: string;
  source: string;
  agent?: string;
  kind?: "read" | "write";
  status: "running" | "ok" | "error" | "pending_approval" | "approved" | "rejected";
  summary?: string;
  action_id?: number;
}

export interface ConversationSummary {
  id: number;
  team_id: number | null;
  team_app_id: number | null;
  title: string;
  pinned: boolean;
  session_permissions?: string[];
  pending_actions: number;
  preview?: string;
  message_count?: number;
  file_count?: number;
  has_html?: boolean;
  created_at: string;
  updated_at: string;
}

export interface AppPulseItem {
  app_id: number;
  team_id: number;
  team_name: string;
  name: string;
  number: string;
  initials: string;
  configured: boolean;
  approval_status: "approved" | "pending" | "rejected" | string;
  can_configure: boolean;
  health: "HEALTHY" | "DEGRADED" | "CRITICAL" | string | null;
  open_incidents: number;
  critical_incidents: number;
  open_problems: number;
  top_incident: {
    number: string;
    priority: string;
    short_description: string;
  } | null;
  app: TeamApp;
}

export interface ChatAttachment {
  id: number;
  filename: string;
  mime_type: string;
  size_bytes: number;
  is_image?: boolean;
  preview_url: string;
  download_url: string;
}

export interface ChatMessage {
  id: number;
  role: "user" | "assistant" | "tool";
  content: string;
  tool_calls?: unknown[] | null;
  tool_call_id?: string | null;
  name?: string | null;
  meta: {
    mode?: CopilotMode;
    model?: string;
    agent?: string;
    agent_slug?: string;
    skill?: string;
    diagram?: string[];
    file?: string;
    incident?: string | null;
    attachments?: ChatAttachment[];
    artifacts?: Artifact[];
    tool_trace?: ToolTraceItem[];
    activities?: AgentActivityItem[];
    todo?: TodoPlanState | null;
    artifact?: Artifact;
    approved_by?: string;
  };
  created_at: string;
}

export interface UsageStats {
  conversations: number;
  responses: number;
  tool_calls: number;
  approved_writes: number;
  teams: number;
  configured_apps: number;
}

export interface PendingAction {
  id: number;
  conversation_id: number;
  message_id: number;
  tool: string;
  source?: string;
  agent?: string;
  can_allow_session?: boolean;
  arguments: Record<string, unknown>;
  summary: string;
  status: "pending" | "approved" | "rejected" | "failed";
  result?: Record<string, unknown> | null;
  created_at?: string;
  decided_at?: string | null;
}

export interface ConversationDetail {
  conversation: ConversationSummary;
  messages: ChatMessage[];
  actions: PendingAction[];
  files?: SessionFile[];
}

export interface AuditItem {
  id: number;
  user: string;
  action: string;
  target: string;
  detail: Record<string, unknown>;
  created_at: string;
}

export interface FeatureFlagItem {
  key: string;
  label: string;
  description: string;
  category: string;
  enabled: boolean;
}

export interface ApprovalRequestItem {
  id: number;
  request_type: "team_create" | "team_join" | "app_onboard";
  status: "pending" | "approved" | "rejected";
  target_label: string;
  team_id: number | null;
  team_app_id: number | null;
  note: string;
  decision_note: string;
  requester: {
    id: number;
    name: string;
    email: string;
    network_id?: string;
  } | null;
  team?: { id: number; name: string; approval_status: string } | null;
  app?: { id: number; name: string; number: string; approval_status: string } | null;
  decided_by: {
    id: number;
    name: string;
    email: string;
  } | null;
  created_at: string;
  decided_at: string | null;
}

export interface ApprovalsResponse {
  pending_count: number;
  items: ApprovalRequestItem[];
}

export interface AdminUserTeamRef {
  team_id: number;
  team_name: string;
  role: "lead" | "member";
  approval_status: string;
}

export interface AdminUserAppMgrRef {
  app_id: number;
  app_name: string;
  number: string;
}

export interface AdminUserRow {
  id: number;
  name: string;
  email: string;
  network_id: string;
  is_admin: boolean;
  is_site_manager: boolean;
  is_lead: boolean;
  teams: AdminUserTeamRef[];
  app_manager_for: AdminUserAppMgrRef[];
  created_at: string;
}

export interface AdminOverview {
  total_users: number;
  admin_count: number;
  site_manager_count: number;
  total_teams: number;
  pending_teams: number;
  total_apps: number;
  pending_apps: number;
  pending_approvals: number;
  enabled_agents: number;
  total_agents: number;
  enabled_providers: number;
  total_skills: number;
  features: FeatureFlagItem[];
}

export interface ModelRoutingSlot {
  key: "pdf_model" | "dashboard_model" | "vision_model" | "code_model" | string;
  label: string;
  description: string;
  recommended_cloud: string;
  recommended_local: string;
  model: string;
}

export interface ModelRoutingPayload {
  default_model: string;
  routes: Record<string, string>;
  slots: ModelRoutingSlot[];
}

export interface SlashSkillCommand {
  command: string;
  slug: string;
  title: string;
  category: string;
  skill_slug: string;
  skill_id?: number | null;
  skill_file: string;
  summary: string;
  when_to_use: string;
  output_format: string;
  example_prompt: string;
  connectors: string[];
  icon: string;
  first_comer_safe: boolean;
}

export interface SlashCommandsPayload {
  commands: SlashSkillCommand[];
  composer_hints: string[];
}
