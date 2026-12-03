import {
  lazy,
  memo,
  Suspense,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type FormEvent,
} from "react";
import {
  Background,
  BackgroundVariant,
  BaseEdge,
  Controls,
  Handle,
  MiniMap,
  Panel,
  Position,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
  type Edge,
  type EdgeProps,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import useSWR from "swr";
import { apiGet, apiRequest, streamSSE } from "../api";
import type {
  AgentActivityItem,
  AgentDefinition,
  AppConfigPayload,
  CustomConnection,
  CustomConnectorDef,
  CustomSkill,
  CustomTool,
  DbEngineMeta,
  EnvConnection,
  EnvMeta,
  ModelOption,
  TeamApp,
  TodoPlanState,
  User,
  VaultSecretItem,
} from "../types";
import { ConnectorLibraryModal } from "../components/ConnectorLibraryModal";
import { Icon, type Glyph } from "../components/Icons";
import { Modal } from "../components/Modal";
import { SidebarResizeHandle, useResizableSidebar } from "../components/ResizeHandle";
import { CopilotActivityTimeline, CopilotTodoCard } from "../components/ResultView";
import { VaultModal } from "../components/VaultModal";

const MarkdownBody = lazy(() => import("../components/MarkdownBody"));
import {
  darkenHex,
  ENV_COLOR_PALETTE,
  nextAvailableEnvColor,
  QUICK_ENV_PRESETS,
} from "../lib/envPalette";
import { emitMascotBlur, emitMascotReading, setMascotWorking } from "../lib/mascotBus";

type SelectedNode =
  | { kind: "servicenow" }
  | { kind: "dynatrace" }
  | { kind: "connection"; id: string }
  | { kind: "skills" }
  | { kind: "agents" }
  | { kind: "settings" };

interface ConfigChatMsg {
  id: string;
  role: "user" | "assistant";
  content: string;
  tools?: { id: string; tool: string; status: "running" | "ok" | "error" }[];
  activities?: AgentActivityItem[];
  todo?: TodoPlanState | null;
}

interface SchemaTableInfo {
  name: string;
  row_estimate?: number;
  columns: { name: string; type: string; nullable?: boolean }[];
}

const RESERVED_KEYS = new Set(["environments", "enabled_agents", "skills", "tools", "cmdb_defaults"]);
const NAS_PROTOCOLS = ["SMB", "NFS", "S3", "Azure Blob", "SFTP", "SharePoint", "EFS", "GCS"];
const FIT_VIEW_OPTS = {
  padding: { top: "64px", bottom: "44px", left: "26px", right: "26px" },
  maxZoom: 0.96,
} as const;

function emptyEnvConnection(defaults?: Partial<EnvConnection>): EnvConnection {
  return {
    assignment_group: defaults?.assignment_group || "",
    service: defaults?.service || "",
    offering: defaults?.offering || "",
    dynatrace_entity: defaults?.dynatrace_entity || "",
    connections: [],
  };
}

function deriveEnvironments(cfg?: AppConfigPayload): EnvMeta[] {
  if (!cfg) return [];
  if (Array.isArray(cfg.environments)) {
    return cfg.environments.filter((e) => e && e.name?.trim());
  }
  const derived: EnvMeta[] = [];
  let idx = 0;
  for (const [k, v] of Object.entries(cfg)) {
    if (RESERVED_KEYS.has(k) || !v || typeof v !== "object" || Array.isArray(v)) continue;
    const hex =
      k === "Production"
        ? "#0000c9"
        : k === "Staging"
          ? "#d97706"
          : ENV_COLOR_PALETTE[idx % ENV_COLOR_PALETTE.length].hex;
    derived.push({ id: `env-${k.toLowerCase().replace(/\s+/g, "-")}`, name: k, color: hex });
    idx += 1;
  }
  return derived;
}

function getEnvBucket(cfg: AppConfigPayload, envName: string): EnvConnection {
  const raw = cfg[envName];
  if (raw && typeof raw === "object" && !Array.isArray(raw)) {
    const ec = raw as EnvConnection;
    return {
      assignment_group: ec.assignment_group || "",
      service: ec.service || "",
      offering: ec.offering || "",
      dynatrace_entity: ec.dynatrace_entity || "",
      connections: Array.isArray(ec.connections) ? ec.connections : [],
    };
  }
  return emptyEnvConnection();
}

function normalizeConfig(raw?: AppConfigPayload): AppConfigPayload {
  const base: AppConfigPayload = { ...(raw || {}) };
  const envs = deriveEnvironments(raw);
  base.environments = envs;
  for (const e of envs) {
    base[e.name] = getEnvBucket(base, e.name);
  }
  base.skills = Array.isArray(raw?.skills) ? raw.skills : [];
  base.tools = Array.isArray(raw?.tools) ? raw.tools : [];
  return base;
}

/* -------------------------------------------------------------------------- */
/* Non-Touching Staggered Orthogonal Edge (PCB-trace lane routing)            */
/* -------------------------------------------------------------------------- */

const StaggeredStepEdge = memo(function StaggeredStepEdge({
  id,
  sourceX,
  sourceY,
  targetX,
  targetY,
  style,
  data,
}: EdgeProps) {
  const rawOffset = Number((data as { laneOffset?: number } | undefined)?.laneOffset ?? 36);
  const dx = targetX - sourceX;
  const dy = targetY - sourceY;

  let path: string;
  if (Math.abs(dy) < 2) {
    path = `M ${sourceX} ${sourceY} L ${targetX} ${targetY}`;
  } else {
    const dirX = dx >= 0 ? 1 : -1;
    const dirY = dy >= 0 ? 1 : -1;
    // Clamp trunkX cleanly inside the corridor between source and target
    const span = Math.abs(dx);
    const mag = Math.max(16, Math.min(Math.abs(rawOffset), Math.max(16, span - 16)));
    const trunkX = sourceX + dirX * mag;
    const r = Math.min(9, Math.abs(dy) / 2, Math.abs(trunkX - sourceX) / 2, Math.abs(targetX - trunkX) / 2);
    path = [
      `M ${sourceX} ${sourceY}`,
      `L ${trunkX - dirX * r} ${sourceY}`,
      `Q ${trunkX} ${sourceY} ${trunkX} ${sourceY + dirY * r}`,
      `L ${trunkX} ${targetY - dirY * r}`,
      `Q ${trunkX} ${targetY} ${trunkX + dirX * r} ${targetY}`,
      `L ${targetX} ${targetY}`,
    ].join(" ");
  }

  return <BaseEdge id={id} path={path} style={style} />;
});

const EDGE_TYPES = {
  staggered: StaggeredStepEdge,
};

/* -------------------------------------------------------------------------- */
/* Sleek Center-Hub Color-Coded App Node (Left & Right Paired Multi-Ports)    */
/* -------------------------------------------------------------------------- */

interface HubPortDef {
  id: string;
  label: string;
  color: string;
  icon: Glyph;
  count: number;
  canAdd?: boolean;
  onAdd?: () => void;
  onClick?: () => void;
}

interface AppHubNodeData {
  name: string;
  number: string;
  kind: string;
  envName: string;
  envColor: string;
  skillCount: number;
  activeAgentCount: number;
  totalAgentCount: number;
  activeSection: string;
  leftPorts: HubPortDef[];
  rightPorts: HubPortDef[];
  onOpenSkills: () => void;
  onOpenAgents: () => void;
  onOpenSettings: () => void;
}

const AppHubNode = memo(function AppHubNode({ data }: NodeProps) {
  const d = data as unknown as AppHubNodeData;
  const darkColor = darkenHex(d.envColor || "#0000c9", 0.34);
  const rowCount = Math.max(d.leftPorts.length, d.rightPorts.length);

  return (
    <div
      className="rf-hub-v2"
      style={{
        borderColor: `${d.envColor}55`,
        boxShadow: `0 12px 28px -10px ${d.envColor}38, 0 2px 6px rgba(5, 0, 56, 0.06)`,
      }}
    >
      {/* Sleek Color-Coded Environment Header */}
      <div
        className="rf-hub-v2-head"
        style={{
          background: `linear-gradient(135deg, ${d.envColor} 0%, ${darkColor} 100%)`,
        }}
      >
        <div className="rf-hub-v2-toprow">
          <span className="rf-hub-v2-envpill">
            <span className="rf-hub-v2-envdot" />
            {d.envName}
          </span>
          <span className="mono rf-hub-v2-ci">
            {d.number}
          </span>
        </div>
        <strong className="rf-hub-v2-title" title={d.name}>
          {d.name}
        </strong>

        {/* Subtle Integrated Action Strip: Skills, Agents, Settings */}
        <div className="rf-hub-v2-actions nodrag nopan">
          <button
            type="button"
            className={`rf-hub-action-btn${d.activeSection === "skills" ? " is-active" : ""}`}
            title="Manage App Skills & Runbook Playbooks"
            onClick={(e) => {
              e.stopPropagation();
              d.onOpenSkills();
            }}
          >
            <Icon name="book" size={11} />
            <span>Skills</span>
            <em className="rf-hub-action-num">{d.skillCount}</em>
          </button>
          <button
            type="button"
            className={`rf-hub-action-btn${d.activeSection === "agents" ? " is-active" : ""}`}
            title="Activate In-Built & Custom Agents for this App"
            onClick={(e) => {
              e.stopPropagation();
              d.onOpenAgents();
            }}
          >
            <Icon name="cpu" size={11} />
            <span>Agents</span>
            <em className="rf-hub-action-num">
              {d.activeAgentCount}/{d.totalAgentCount}
            </em>
          </button>
          <button
            type="button"
            className={`rf-hub-action-btn is-icon${d.activeSection === "settings" ? " is-active" : ""}`}
            title="App Runbook, Custom Tools & Environment Settings"
            aria-label="App Settings"
            onClick={(e) => {
              e.stopPropagation();
              d.onOpenSettings();
            }}
          >
            <Icon name="sliders" size={11} />
          </button>
        </div>
      </div>

      {/* Minimalist Left (Custom, NAS, Integrations) & Right (ServiceNow, Dynatrace, Databases) Ports */}
      <div className="rf-hub-v2-portgrid">
        {Array.from({ length: rowCount }).map((_, idx) => {
          const lp = d.leftPorts[idx];
          const rp = d.rightPorts[idx];
          return (
            <div key={idx} className="rf-port-pair">
              {lp ? (
                <div
                  className="rf-port-cell is-left"
                  onClick={(e) => {
                    e.stopPropagation();
                    lp.onClick?.();
                  }}
                >
                  <Handle
                    id={lp.id}
                    type="source"
                    position={Position.Left}
                    className="rf-port-handle is-left"
                    style={{ background: lp.color, borderColor: "#fff" }}
                  />
                  <span className="rf-port-label">{lp.label}</span>
                  {lp.canAdd && lp.onAdd ? (
                    <button
                      type="button"
                      className="rf-port-add nodrag nopan"
                      title={`Add ${lp.label}`}
                      aria-label={`Add ${lp.label}`}
                      onClick={(e) => {
                        e.stopPropagation();
                        lp.onAdd?.();
                      }}
                    >
                      <Icon name="plus" size={9} />
                    </button>
                  ) : null}
                  <span className="rf-port-count" style={{ color: lp.count > 0 ? lp.color : "var(--steel)" }}>
                    {lp.count}
                  </span>
                </div>
              ) : (
                <div className="rf-port-cell is-left" />
              )}

              {rp ? (
                <div
                  className="rf-port-cell is-right"
                  onClick={(e) => {
                    e.stopPropagation();
                    rp.onClick?.();
                  }}
                >
                  <span className="rf-port-count" style={{ color: rp.count > 0 ? rp.color : "var(--steel)" }}>
                    {rp.count}
                  </span>
                  {rp.canAdd && rp.onAdd ? (
                    <button
                      type="button"
                      className="rf-port-add nodrag nopan"
                      title={`Add ${rp.label}`}
                      aria-label={`Add ${rp.label}`}
                      onClick={(e) => {
                        e.stopPropagation();
                        rp.onAdd?.();
                      }}
                    >
                      <Icon name="plus" size={9} />
                    </button>
                  ) : null}
                  <span className="rf-port-label">{rp.label}</span>
                  <Handle
                    id={rp.id}
                    type="source"
                    position={Position.Right}
                    className="rf-port-handle is-right"
                    style={{ background: rp.color, borderColor: "#fff" }}
                  />
                </div>
              ) : (
                <div className="rf-port-cell is-right" />
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
});

const CoreSourceNode = memo(function CoreSourceNode({ data }: NodeProps) {
  const d = data as {
    title: string;
    subtitle: string;
    icon: Glyph;
    color: string;
    ready: boolean;
    active: boolean;
  };
  return (
    <div
      className={`rf-card-node${d.active ? " is-selected" : ""}`}
      style={{ borderLeft: `3px solid ${d.color}` }}
    >
      <Handle type="target" position={Position.Left} className="rf-handle" style={{ background: d.color }} />
      <span className="rf-card-icon" style={{ background: `${d.color}18`, color: d.color }}>
        <Icon name={d.icon} size={13} />
      </span>
      <div className="rf-card-body">
        <div className="rf-card-title-row">
          <strong>{d.title}</strong>
          <span className={`rf-dot ${d.ready ? "is-ok" : "is-warn"}`} />
        </div>
        <small className="mono">{d.subtitle}</small>
      </div>
    </div>
  );
});

const DatabaseNode = memo(function DatabaseNode({ data }: NodeProps) {
  const d = data as {
    name: string;
    engineName: string;
    dialect: string;
    color: string;
    endpoint: string;
    vaultSlug: string;
    active: boolean;
  };
  return (
    <div
      className={`rf-card-node rf-db-node${d.active ? " is-selected" : ""}`}
      style={{ borderLeftColor: d.color || "#0f766e" }}
    >
      <Handle type="target" position={Position.Left} className="rf-handle" style={{ background: d.color || "#0f766e" }} />
      <span className="rf-card-icon" style={{ background: `${d.color}18`, color: d.color }}>
        <Icon name="database" size={13} />
      </span>
      <div className="rf-card-body">
        <div className="rf-card-title-row">
          <strong title={d.name}>{d.name}</strong>
          <span className="rf-mini-pill" style={{ background: `${d.color}1c`, color: d.color }}>
            {d.engineName}
          </span>
        </div>
        <small className="mono">{d.endpoint || d.dialect}</small>
        <div className="rf-node-badges">
          <span
            className={`rf-mini-pill ${d.vaultSlug ? "is-vault" : "is-warn"}`}
            title={d.vaultSlug ? `Vault: ${d.vaultSlug}` : "Bind Vault secret"}
          >
            <Icon name="lock" size={8} />
            <span className="rf-mini-pill-text">{d.vaultSlug ? `Vault: ${d.vaultSlug}` : "Bind Vault"}</span>
          </span>
        </div>
      </div>
    </div>
  );
});

/* Left-side nodes connect on their RIGHT edge toward the centered App Hub Node */
const CustomConnectorNode = memo(function CustomConnectorNode({ data }: NodeProps) {
  const d = data as {
    name: string;
    connectorSlug: string;
    endpoint: string;
    vaultCount: number;
    active: boolean;
  };
  return (
    <div className={`rf-card-node rf-py-node is-left-side${d.active ? " is-selected" : ""}`}>
      <Handle type="target" position={Position.Right} className="rf-handle" style={{ background: "#6d28d9" }} />
      <span className="rf-card-icon" style={{ background: "rgba(109, 40, 217, 0.12)", color: "#6d28d9" }}>
        <Icon name="code" size={13} />
      </span>
      <div className="rf-card-body">
        <div className="rf-card-title-row">
          <strong title={d.name}>{d.name}</strong>
          <span className="rf-mini-pill is-violet">Custom</span>
        </div>
        <small className="mono">{d.connectorSlug || d.endpoint}</small>
        <div className="rf-node-badges">
          <span className="rf-mini-pill is-vault">
            <Icon name="lock" size={8} />
            <span className="rf-mini-pill-text">
              {d.vaultCount} Vault{d.vaultCount === 1 ? "" : "s"}
            </span>
          </span>
        </div>
      </div>
    </div>
  );
});

const NasStorageNode = memo(function NasStorageNode({ data }: NodeProps) {
  const d = data as {
    name: string;
    protocol: string;
    endpoint: string;
    vaultSlug: string;
    active: boolean;
  };
  return (
    <div className={`rf-card-node rf-nas-node is-left-side${d.active ? " is-selected" : ""}`}>
      <Handle type="target" position={Position.Right} className="rf-handle" style={{ background: "#d97706" }} />
      <span className="rf-card-icon" style={{ background: "rgba(217, 119, 6, 0.14)", color: "#b45309" }}>
        <Icon name="folder" size={13} />
      </span>
      <div className="rf-card-body">
        <div className="rf-card-title-row">
          <strong title={d.name}>{d.name}</strong>
          <span className="rf-mini-pill is-warn">{d.protocol || "NAS"}</span>
        </div>
        <small className="mono">{d.endpoint || "Configure share"}</small>
        <div className="rf-node-badges">
          <span className={`rf-mini-pill ${d.vaultSlug ? "is-vault" : "is-warn"}`}>
            <Icon name="lock" size={8} />
            <span className="rf-mini-pill-text">{d.vaultSlug ? `Vault: ${d.vaultSlug}` : "Optional Vault"}</span>
          </span>
        </div>
      </div>
    </div>
  );
});

const IntegrationNode = memo(function IntegrationNode({ data }: NodeProps) {
  const d = data as {
    name: string;
    type: string;
    endpoint: string;
    vaultSlug: string;
    active: boolean;
  };
  return (
    <div
      className={`rf-card-node rf-accent-slate is-left-side${d.active ? " is-selected" : ""}`}
      style={{ borderRight: "3px solid #475569" }}
    >
      <Handle type="target" position={Position.Right} className="rf-handle" style={{ background: "#475569" }} />
      <span className="rf-card-icon">
        <Icon name="plug" size={12} />
      </span>
      <div className="rf-card-body">
        <div className="rf-card-title-row">
          <strong title={d.name}>{d.name}</strong>
          <span className="rf-mini-pill is-teal">{d.type}</span>
        </div>
        <small className="mono">{d.endpoint || "Configured"}</small>
        {d.vaultSlug ? (
          <div className="rf-node-badges">
            <span className="rf-mini-pill is-vault">
              <Icon name="lock" size={8} />
              <span className="rf-mini-pill-text">Vault: {d.vaultSlug}</span>
            </span>
          </div>
        ) : null}
      </div>
    </div>
  );
});

const NODE_TYPES = {
  appHub: AppHubNode,
  coreSource: CoreSourceNode,
  dbNode: DatabaseNode,
  pyConnNode: CustomConnectorNode,
  nasNode: NasStorageNode,
  integrationNode: IntegrationNode,
};

/* -------------------------------------------------------------------------- */
/* Reusable Environment Creator Form (used in First-Visit Card & + Env Modal) */
/* -------------------------------------------------------------------------- */

function EnvironmentCreatorForm({
  existingEnvs,
  hasCmdbDefaults,
  onCreate,
  onCancel,
  submitLabel = "Create Environment",
}: {
  existingEnvs: EnvMeta[];
  hasCmdbDefaults: boolean;
  onCreate: (name: string, color: string, copyDefaults: boolean) => void;
  onCancel?: () => void;
  submitLabel?: string;
}) {
  const usedColors = useMemo(
    () => new Map(existingEnvs.map((e) => [e.color.toLowerCase(), e.name])),
    [existingEnvs],
  );
  const usedNames = useMemo(
    () => new Set(existingEnvs.map((e) => e.name.toLowerCase())),
    [existingEnvs],
  );
  const [name, setName] = useState(() => {
    const preset = QUICK_ENV_PRESETS.find((p) => !usedNames.has(p.toLowerCase()));
    return preset || "";
  });
  const [color, setColor] = useState(() => nextAvailableEnvColor(existingEnvs.map((e) => e.color)));
  const [copyDefaults, setCopyDefaults] = useState(hasCmdbDefaults);
  const [err, setErr] = useState("");

  function submit(e: FormEvent) {
    e.preventDefault();
    const clean = name.trim();
    if (!clean) {
      setErr("Environment name is required.");
      return;
    }
    if (usedNames.has(clean.toLowerCase())) {
      setErr(`Environment "${clean}" already exists on this app.`);
      return;
    }
    if (usedColors.has(color.toLowerCase())) {
      setErr("Pick an unused color — each environment must have a unique color.");
      return;
    }
    setErr("");
    onCreate(clean, color, copyDefaults);
  }

  return (
    <form onSubmit={submit} style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      <label className="field">
        <span>Environment Name *</span>
        <input
          className="input"
          autoFocus
          value={name}
          onChange={(e) => {
            setName(e.target.value);
            setErr("");
          }}
          placeholder="e.g. Production, Staging, QA, UAT, DR"
          required
        />
      </label>

      <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
        {QUICK_ENV_PRESETS.map((preset) => {
          const exists = usedNames.has(preset.toLowerCase());
          return (
            <button
              key={preset}
              type="button"
              disabled={exists}
              className="btn btn-secondary btn-sm"
              style={{
                height: 25,
                fontSize: 11,
                padding: "0 9px",
                opacity: exists ? 0.42 : 1,
                borderColor: name.toLowerCase() === preset.toLowerCase() ? color : undefined,
              }}
              onClick={() => {
                setName(preset);
                setErr("");
              }}
            >
              {preset} {exists ? "✓" : ""}
            </button>
          );
        })}
      </div>

      <div className="field">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <span>Unique Environment Color (20 reserved)</span>
          <small style={{ fontSize: 11, color: "var(--steel)" }}>
            {ENV_COLOR_PALETTE.length - usedColors.size} of {ENV_COLOR_PALETTE.length} available
          </small>
        </div>
        <div className="env-color-grid">
          {ENV_COLOR_PALETTE.map((sw) => {
            const takenBy = usedColors.get(sw.hex.toLowerCase());
            const selected = color.toLowerCase() === sw.hex.toLowerCase();
            return (
              <button
                key={sw.hex}
                type="button"
                disabled={Boolean(takenBy)}
                title={takenBy ? `${sw.name} — already used by ${takenBy}` : `${sw.name} (${sw.hex})`}
                aria-label={takenBy ? `${sw.name} used by ${takenBy}` : `Select ${sw.name}`}
                className={`env-swatch${selected ? " is-selected" : ""}${takenBy ? " is-taken" : ""}`}
                style={{ background: sw.hex }}
                onClick={() => {
                  setColor(sw.hex);
                  setErr("");
                }}
              >
                {selected ? <Icon name="check" size={13} /> : takenBy ? "×" : null}
              </button>
            );
          })}
        </div>
      </div>

      {hasCmdbDefaults ? (
        <label style={{ display: "flex", alignItems: "center", gap: 7, fontSize: 12, color: "var(--slate)", cursor: "pointer" }}>
          <input type="checkbox" checked={copyDefaults} onChange={(e) => setCopyDefaults(e.target.checked)} />
          Pre-populate ServiceNow &amp; Dynatrace from CMDB defaults
        </label>
      ) : null}

      {err ? (
        <div className="pill pill-coral" style={{ borderRadius: "var(--r-md)", padding: "6px 10px", whiteSpace: "normal" }}>
          {err}
        </div>
      ) : null}

      <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, marginTop: 2 }}>
        {onCancel ? (
          <button type="button" className="btn btn-secondary btn-sm" onClick={onCancel}>
            Cancel
          </button>
        ) : null}
        <button
          type="submit"
          className="btn btn-primary btn-sm"
          style={{ background: color, borderColor: color }}
        >
          <Icon name="plus" size={13} /> {submitLabel}
        </button>
      </div>
    </form>
  );
}

/* -------------------------------------------------------------------------- */
/* Inner ReactFlow Studio                                                     */
/* -------------------------------------------------------------------------- */

function AppConfigStudioInner({
  app,
  user,
  agents,
  model,
  models,
  onModel,
  onBack,
  onSaved,
  onAppLiveUpdated,
}: {
  app: TeamApp;
  user?: User;
  agents: AgentDefinition[];
  model: string;
  models: ModelOption[];
  onModel: (ref: string) => void;
  onBack: () => void;
  onSaved: (app: TeamApp) => void;
  onAppLiveUpdated?: (app: TeamApp) => void;
}) {
  const { fitView } = useReactFlow();
  const [config, setConfig] = useState<AppConfigPayload>(() => normalizeConfig(app.config));
  const [runbook, setRunbook] = useState(app.runbook || "");
  const environments = useMemo(() => deriveEnvironments(config), [config]);

  const [activeEnv, setActiveEnv] = useState<string>(() => deriveEnvironments(app.config)[0]?.name || "");
  const [node, setNode] = useState<SelectedNode>({ kind: "servicenow" });
  const [panelMode, setPanelMode] = useState<"inspector" | "copilot">("inspector");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [savedToast, setSavedToast] = useState("");
  const [dragPositions, setDragPositions] = useState<Record<string, { x: number; y: number }>>({});

  // Studio Modals
  const [vaultOpen, setVaultOpen] = useState(false);
  const [envModalOpen, setEnvModalOpen] = useState(false);
  const [libraryOpen, setLibraryOpen] = useState(false);
  const [libraryTab, setLibraryTab] = useState<"db" | "python">("db");

  // Agents filter
  const [agentSearch, setAgentSearch] = useState("");
  const [agentFilter, setAgentFilter] = useState<"all" | "inbuilt" | "custom">("all");

  // DB / Custom Connector live test & schema explorer
  const [testBusy, setTestBusy] = useState(false);
  const [testResult, setTestResult] = useState<Record<string, unknown> | null>(null);
  const [schemaBusy, setSchemaBusy] = useState(false);
  const [schemaTables, setSchemaTables] = useState<SchemaTableInfo[] | null>(null);
  const [expandedTable, setExpandedTable] = useState<string | null>(null);
  const [inlineSecretPw, setInlineSecretPw] = useState("");
  const [inlineSecretBusy, setInlineSecretBusy] = useState(false);

  // Manual Skill & Tool forms
  const [newSkill, setNewSkill] = useState({ name: "", description: "", content: "" });
  const [newTool, setNewTool] = useState({
    name: "",
    description: "",
    source: "Custom",
    kind: "read" as "read" | "write",
    endpoint: "",
  });

  // Prime Config Copilot state
  void models;
  void onModel;
  const [copilotInput, setCopilotInput] = useState("");
  const [copilotMessages, setCopilotMessages] = useState<ConfigChatMsg[]>([]);
  const [streaming, setStreaming] = useState(false);
  const [streamText, setStreamText] = useState("");
  const [streamTools, setStreamTools] = useState<{ id: string; tool: string; status: "running" | "ok" | "error" }[]>([]);
  const [streamActivities, setStreamActivities] = useState<AgentActivityItem[]>([]);
  const [streamTodo, setStreamTodo] = useState<TodoPlanState | null>(null);
  const sidePanelResize = useResizableSidebar({
    storageKey: "optimus-sidebar-w:config",
    defaultWidth: 400,
    minWidth: 320,
    maxWidth: 740,
    maxViewportRatio: 0.58,
    minLeftWidth: 380,
  });
  const abortRef = useRef<AbortController | null>(null);
  const chatEndRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setMascotWorking("config", streaming);
    return () => setMascotWorking("config", false);
  }, [streaming]);

  // Ensure activeEnv always points to a valid environment if one exists
  const currentEnvMeta = useMemo(
    () => environments.find((e) => e.name === activeEnv) || environments[0] || null,
    [environments, activeEnv],
  );
  const resolvedEnvName = currentEnvMeta?.name || "";
  const resolvedEnvColor = currentEnvMeta?.color || "#0000c9";

  useEffect(() => {
    if (environments.length > 0 && !environments.some((e) => e.name === activeEnv)) {
      setActiveEnv(environments[0].name);
    }
  }, [environments, activeEnv]);

  // Environment-scoped Vault, DBCode 24-engine catalog, Reusable Custom Connectors
  const vaultUrl = resolvedEnvName
    ? `/api/vault?team_id=${app.team_id}&app_id=${app.id}&env=${encodeURIComponent(resolvedEnvName)}`
    : `/api/vault?team_id=${app.team_id}&app_id=${app.id}`;
  const { data: vaultData, mutate: mutateVault } = useSWR<VaultSecretItem[]>(vaultUrl, apiGet);
  const { data: dbCatalogData } = useSWR<DbEngineMeta[]>("/api/connectors/db-catalog", apiGet);
  const { data: customConnsData, mutate: mutateConnectors } = useSWR<CustomConnectorDef[]>(
    `/api/connectors/custom?team_id=${app.team_id}&app_id=${app.id}`,
    apiGet,
  );
  const vaultSecrets = vaultData ?? [];
  const dbCatalog = dbCatalogData ?? [];
  const customConnectorDefs = customConnsData ?? [];

  const dbEngineMap = useMemo(() => {
    const m = new Map<string, DbEngineMeta>();
    for (const d of dbCatalog) m.set(d.id, d);
    return m;
  }, [dbCatalog]);

  useEffect(() => {
    const norm = normalizeConfig(app.config);
    setConfig(norm);
    setRunbook(app.runbook || "");
    const envs = deriveEnvironments(norm);
    setActiveEnv(envs[0]?.name || "");
    setCopilotMessages([]);
    setDragPositions({});
    setTestResult(null);
    setSchemaTables(null);
  }, [app.id]);

  useEffect(() => {
    setTestResult(null);
    setSchemaTables(null);
    setExpandedTable(null);
    setInlineSecretPw("");
  }, [node, resolvedEnvName]);

  // Reset drag layout & refit whenever switching environments
  useEffect(() => {
    setDragPositions({});
    if (resolvedEnvName) {
      const t = setTimeout(() => void fitView({ ...FIT_VIEW_OPTS, duration: 280 }), 70);
      return () => clearTimeout(t);
    }
  }, [resolvedEnvName, fitView]);

  const activeEnvCfg = useMemo(
    () => (resolvedEnvName ? getEnvBucket(config, resolvedEnvName) : emptyEnvConnection()),
    [config, resolvedEnvName],
  );
  const activeConnections = activeEnvCfg.connections ?? [];
  const customSkills = config.skills ?? [];
  const customTools = config.tools ?? [];

  const enabledAgentSlugs = useMemo(() => {
    if (Array.isArray(config.enabled_agents)) {
      return new Set(config.enabled_agents);
    }
    return new Set(agents.filter((a) => a.enabled).map((a) => a.slug));
  }, [config.enabled_agents, agents]);

  const activeAvailableAgents = useMemo(() => agents.filter((a) => a.enabled), [agents]);

  const dbConns = useMemo(() => activeConnections.filter((c) => c.category === "database"), [activeConnections]);
  const pyConns = useMemo(() => activeConnections.filter((c) => c.category === "python_connector"), [activeConnections]);
  const nasConns = useMemo(() => activeConnections.filter((c) => c.category === "nas"), [activeConnections]);
  const intConns = useMemo(
    () =>
      activeConnections.filter(
        (c) => c.category !== "database" && c.category !== "python_connector" && c.category !== "nas",
      ),
    [activeConnections],
  );

  const selectedConn =
    node.kind === "connection" ? activeConnections.find((c) => c.id === node.id) ?? null : null;

  /* ---------------- Environment & Connection Mutation Helpers -------------- */

  function createEnvironment(envName: string, color: string, copyDefaults: boolean) {
    const newMeta: EnvMeta = { id: `env-${Date.now().toString(36)}`, name: envName, color };
    const defaults = copyDefaults ? config.cmdb_defaults : undefined;
    setConfig((prev) => ({
      ...prev,
      environments: [...deriveEnvironments(prev), newMeta],
      [envName]: emptyEnvConnection(defaults),
    }));
    setActiveEnv(envName);
    setEnvModalOpen(false);
    setNode({ kind: "servicenow" });
    setSavedToast(`Created ${envName} environment — click Save to persist`);
  }

  function updateEnvField(field: keyof EnvConnection, value: string) {
    if (!resolvedEnvName) return;
    setConfig((prev) => ({
      ...prev,
      [resolvedEnvName]: { ...getEnvBucket(prev, resolvedEnvName), [field]: value },
    }));
  }

  function updateConnection(id: string, patch: Partial<CustomConnection>) {
    if (!resolvedEnvName) return;
    setConfig((prev) => {
      const bucket = getEnvBucket(prev, resolvedEnvName);
      return {
        ...prev,
        [resolvedEnvName]: {
          ...bucket,
          connections: (bucket.connections ?? []).map((c) => (c.id === id ? { ...c, ...patch } : c)),
        },
      };
    });
  }

  function attachDbEngine(engine: DbEngineMeta) {
    if (!resolvedEnvName) return;
    // Smart prefill for our live Docker demo DBs (PostgreSQL, MySQL, MSSQL, Oracle, Redis)
    const demoPresets: Record<
      string,
      { host: string; port: string; database: string; username: string; schema: string; vaultSlug: string }
    > = {
      postgresql: { host: "127.0.0.1", port: "5432", database: "optimus", username: "optimus", schema: "public", vaultSlug: "optimus-local-pg-pass" },
      mysql: { host: "127.0.0.1", port: "3306", database: "pfizer_orders", username: "pfizer_ro", schema: "pfizer_orders", vaultSlug: "demo-mysql-pass" },
      mssql: { host: "127.0.0.1", port: "1433", database: "pfizer_supply", username: "sa", schema: "dbo", vaultSlug: "demo-mssql-pass" },
      oracle: { host: "127.0.0.1", port: "1521", database: "FREEPDB1", username: "pfizer_clinical", schema: "PFIZER_CLINICAL", vaultSlug: "demo-oracle-pass" },
      redis: { host: "127.0.0.1", port: "6379", database: "0", username: "", schema: "", vaultSlug: "demo-redis-pass" },
    };
    const preset = demoPresets[engine.id];
    const defaultVault = preset ? vaultSecrets.find((s) => s.slug === preset.vaultSlug) : undefined;
    const host = preset?.host ?? "";
    const port = preset?.port ?? (engine.default_port ? String(engine.default_port) : "");
    const database = preset?.database ?? "";
    const item: CustomConnection = {
      id: `db-${Date.now()}`,
      category: "database",
      name: `${engine.name} (${resolvedEnvName})`,
      type: engine.name,
      db_type: engine.id,
      dialect: engine.dialect,
      host,
      port,
      database,
      username: preset?.username ?? "",
      schema: preset?.schema ?? "",
      ssl_mode: "prefer",
      vault_secret_id: defaultVault?.id ?? null,
      vault_secret_slug: defaultVault?.slug ?? "",
      endpoint: host && port && database ? `${host}:${port}/${database}` : host && port ? `${host}:${port}` : "",
      detail: `${engine.name} (${engine.dialect})`,
    };
    setConfig((prev) => {
      const bucket = getEnvBucket(prev, resolvedEnvName);
      return {
        ...prev,
        [resolvedEnvName]: { ...bucket, connections: [...(bucket.connections ?? []), item] },
      };
    });
    setNode({ kind: "connection", id: item.id });
    setPanelMode("inspector");
    setSavedToast(`Added ${engine.name} to ${resolvedEnvName}`);
    setTimeout(() => void fitView({ ...FIT_VIEW_OPTS, duration: 300 }), 80);
  }

  function attachCustomConnector(connector: CustomConnectorDef) {
    if (!resolvedEnvName) return;
    const initCfg: Record<string, string> = {};
    for (const f of connector.config_schema) {
      initCfg[f.key] = f.default || "";
    }
    const initVault: Record<string, string> = {};
    for (const sk of connector.secret_keys) {
      initVault[sk] = "";
    }
    const item: CustomConnection = {
      id: `pyconn-${Date.now()}`,
      category: "python_connector",
      name: connector.name,
      type: `Custom · ${connector.category}`,
      connector_id: connector.id,
      connector_slug: connector.slug,
      instance_config: initCfg,
      vault_bindings: initVault,
      endpoint: initCfg.base_url || initCfg.host || `connector://${connector.slug}`,
      detail: connector.description,
    };
    setConfig((prev) => {
      const bucket = getEnvBucket(prev, resolvedEnvName);
      return {
        ...prev,
        [resolvedEnvName]: { ...bucket, connections: [...(bucket.connections ?? []), item] },
      };
    });
    setNode({ kind: "connection", id: item.id });
    setPanelMode("inspector");
    setSavedToast(`Attached "${connector.name}" to ${resolvedEnvName}`);
    setTimeout(() => void fitView({ ...FIT_VIEW_OPTS, duration: 300 }), 80);
  }

  const addNasQuick = useCallback(() => {
    if (!resolvedEnvName) return;
    const item: CustomConnection = {
      id: `nas-${Date.now()}`,
      category: "nas",
      name: `App NAS Share (${resolvedEnvName})`,
      type: "SMB",
      protocol: "SMB",
      host: "nas01.pfizer.internal",
      mount_path: "/exports/logs",
      username: "",
      vault_secret_id: null,
      vault_secret_slug: "",
      endpoint: "nas01.pfizer.internal/exports/logs",
      detail: "SMB File Share / Storage",
    };
    setConfig((prev) => {
      const bucket = getEnvBucket(prev, resolvedEnvName);
      return {
        ...prev,
        [resolvedEnvName]: { ...bucket, connections: [...(bucket.connections ?? []), item] },
      };
    });
    setNode({ kind: "connection", id: item.id });
    setPanelMode("inspector");
    setSavedToast(`Added NAS connector to ${resolvedEnvName}`);
    setTimeout(() => void fitView({ ...FIT_VIEW_OPTS, duration: 300 }), 80);
  }, [resolvedEnvName, fitView]);

  const addIntegrationQuick = useCallback(() => {
    if (!resolvedEnvName) return;
    const item: CustomConnection = {
      id: `conn-${Date.now()}`,
      category: "integration",
      name: `Splunk Logs (${resolvedEnvName})`,
      type: "Splunk",
      endpoint: "https://splunk.pfizer.com",
      detail: "index=app_logs",
    };
    setConfig((prev) => {
      const bucket = getEnvBucket(prev, resolvedEnvName);
      return {
        ...prev,
        [resolvedEnvName]: { ...bucket, connections: [...(bucket.connections ?? []), item] },
      };
    });
    setNode({ kind: "connection", id: item.id });
    setPanelMode("inspector");
    setSavedToast(`Added integration to ${resolvedEnvName}`);
    setTimeout(() => void fitView({ ...FIT_VIEW_OPTS, duration: 300 }), 80);
  }, [resolvedEnvName, fitView]);

  function removeConnection(id: string) {
    if (!resolvedEnvName) return;
    setConfig((prev) => {
      const bucket = getEnvBucket(prev, resolvedEnvName);
      return {
        ...prev,
        [resolvedEnvName]: {
          ...bucket,
          connections: (bucket.connections ?? []).filter((c) => c.id !== id),
        },
      };
    });
    setNode({ kind: "servicenow" });
  }

  function toggleAppAgent(slug: string) {
    setConfig((prev) => {
      const cur = new Set(
        Array.isArray(prev.enabled_agents)
          ? prev.enabled_agents
          : activeAvailableAgents.map((a) => a.slug),
      );
      if (slug === "prime") {
        cur.add("prime");
      } else if (cur.has(slug)) {
        cur.delete(slug);
      } else {
        cur.add(slug);
      }
      return { ...prev, enabled_agents: Array.from(cur) };
    });
  }

  function setAllAgents(enableAll: boolean) {
    setConfig((prev) => ({
      ...prev,
      enabled_agents: enableAll ? activeAvailableAgents.map((a) => a.slug) : ["prime"],
    }));
  }

  function changeEnvColor(envName: string, newColor: string) {
    const taken = environments.some((e) => e.name !== envName && e.color.toLowerCase() === newColor.toLowerCase());
    if (taken) return;
    setConfig((prev) => ({
      ...prev,
      environments: deriveEnvironments(prev).map((e) => (e.name === envName ? { ...e, color: newColor } : e)),
    }));
  }

  function deleteEnvironment(envName: string) {
    if (environments.length <= 1) return;
    const remaining = environments.filter((e) => e.name !== envName);
    setConfig((prev) => {
      const next: AppConfigPayload = { ...prev, environments: remaining };
      delete next[envName];
      return next;
    });
    if (activeEnv === envName) {
      setActiveEnv(remaining[0]?.name || "");
    }
    setNode({ kind: "servicenow" });
  }

  function addSkillManual(e: FormEvent) {
    e.preventDefault();
    if (!newSkill.name.trim() || !newSkill.content.trim()) return;
    const item: CustomSkill = {
      id: `skill-${Date.now()}`,
      name: newSkill.name.trim(),
      description: newSkill.description.trim(),
      content: newSkill.content.trim(),
    };
    setConfig((prev) => ({ ...prev, skills: [...(prev.skills ?? []), item] }));
    setNewSkill({ name: "", description: "", content: "" });
  }

  function removeSkill(id: string) {
    setConfig((prev) => ({ ...prev, skills: (prev.skills ?? []).filter((s) => s.id !== id) }));
  }

  function addToolManual(e: FormEvent) {
    e.preventDefault();
    const slug = newTool.name.trim().toLowerCase().replace(/[^a-z0-9_]+/g, "_");
    if (!slug) return;
    const item: CustomTool = {
      id: `tool-${Date.now()}`,
      name: slug,
      description: newTool.description.trim() || `Custom tool ${slug}`,
      source: newTool.source.trim() || "Custom",
      kind: newTool.kind,
      endpoint: newTool.endpoint.trim(),
    };
    setConfig((prev) => ({ ...prev, tools: [...(prev.tools ?? []), item] }));
    setNewTool({ name: "", description: "", source: "Custom", kind: "read", endpoint: "" });
  }

  function removeTool(id: string) {
    setConfig((prev) => ({ ...prev, tools: (prev.tools ?? []).filter((t) => t.id !== id) }));
  }

  /* ---------------- Build Single-Env Multi-Port ReactFlow Graph ------------ */

  const { rfNodes, rfEdges } = useMemo(() => {
    if (!resolvedEnvName) {
      return { rfNodes: [] as Node[], rfEdges: [] as Edge[] };
    }

    const pos = (id: string, fallback: { x: number; y: number }) => dragPositions[id] ?? fallback;

    type SideEntry = {
      node: Node;
      sourceHandle: string;
      portRow: number; // 0, 1, 2
      edgeColor: string;
      selected: boolean;
    };

    // LEFT COLUMN: Custom Connectors (row 0), NAS & Storage (row 1), Integrations (row 2)
    const leftItems: SideEntry[] = [];
    for (const c of pyConns) {
      const isSel = node.kind === "connection" && node.id === c.id;
      leftItems.push({
        sourceHandle: "port-custom",
        portRow: 0,
        edgeColor: "#6d28d9",
        selected: isSel,
        node: {
          id: `conn-${c.id}`,
          type: "pyConnNode",
          position: { x: 0, y: 0 },
          data: {
            name: c.name,
            connectorSlug: c.connector_slug || c.type,
            endpoint: c.endpoint || "",
            vaultCount: Object.values(c.vault_bindings || {}).filter(Boolean).length,
            active: isSel,
          },
        },
      });
    }

    for (const c of nasConns) {
      const isSel = node.kind === "connection" && node.id === c.id;
      leftItems.push({
        sourceHandle: "port-nas",
        portRow: 1,
        edgeColor: "#d97706",
        selected: isSel,
        node: {
          id: `conn-${c.id}`,
          type: "nasNode",
          position: { x: 0, y: 0 },
          data: {
            name: c.name,
            protocol: c.protocol || c.type || "SMB",
            endpoint: c.endpoint || c.mount_path || c.host || "",
            vaultSlug: c.vault_secret_slug || "",
            active: isSel,
          },
        },
      });
    }

    for (const c of intConns) {
      const isSel = node.kind === "connection" && node.id === c.id;
      leftItems.push({
        sourceHandle: "port-integrations",
        portRow: 2,
        edgeColor: "#475569",
        selected: isSel,
        node: {
          id: `conn-${c.id}`,
          type: "integrationNode",
          position: { x: 0, y: 0 },
          data: {
            name: c.name,
            type: c.type,
            endpoint: c.endpoint,
            vaultSlug: c.vault_secret_slug || "",
            active: isSel,
          },
        },
      });
    }

    // RIGHT COLUMN: ServiceNow (row 0), Dynatrace (row 1), Databases (row 2)
    const rightItems: SideEntry[] = [];

    const snSelected = node.kind === "servicenow";
    rightItems.push({
      sourceHandle: "port-servicenow",
      portRow: 0,
      edgeColor: "#0000c9",
      selected: snSelected,
      node: {
        id: "src-sn",
        type: "coreSource",
        position: { x: 0, y: 0 },
        data: {
          title: "ServiceNow",
          subtitle: activeEnvCfg.assignment_group || "Click to configure queue",
          icon: "ticket",
          color: "#0000c9",
          ready: Boolean((activeEnvCfg.assignment_group || "").trim()),
          active: snSelected,
        },
      },
    });

    const dtSelected = node.kind === "dynatrace";
    rightItems.push({
      sourceHandle: "port-dynatrace",
      portRow: 1,
      edgeColor: "#0d9488",
      selected: dtSelected,
      node: {
        id: "src-dt",
        type: "coreSource",
        position: { x: 0, y: 0 },
        data: {
          title: "Dynatrace",
          subtitle: activeEnvCfg.dynatrace_entity || "Click to bind entity ID",
          icon: "activity",
          color: "#0d9488",
          ready: Boolean((activeEnvCfg.dynatrace_entity || "").trim()),
          active: dtSelected,
        },
      },
    });

    for (const c of dbConns) {
      const isSel = node.kind === "connection" && node.id === c.id;
      const eng = c.db_type ? dbEngineMap.get(c.db_type) : undefined;
      rightItems.push({
        sourceHandle: "port-databases",
        portRow: 2,
        edgeColor: eng?.color || "#0f766e",
        selected: isSel,
        node: {
          id: `conn-${c.id}`,
          type: "dbNode",
          position: { x: 0, y: 0 },
          data: {
            name: c.name,
            engineName: eng?.name || c.type || "Database",
            dialect: c.dialect || eng?.dialect || "SQL",
            color: eng?.color || "#0f766e",
            endpoint: c.endpoint || (c.host ? `${c.host}:${c.port || ""}/${c.database || ""}` : c.database || ""),
            vaultSlug: c.vault_secret_slug || "",
            active: isSel,
          },
        },
      });
    }

    // Sleek Symmetric 3-Column Layout: Left Connectors | Center App Hub | Right Core + DBs
    const ROW_GAP = 68;
    const HUB_HEIGHT = 188;
    const LEFT_X = 16;
    const HUB_X = 338;
    const RIGHT_X = 710;

    const maxRows = Math.max(leftItems.length, rightItems.length, 3);
    const canvasSpan = maxRows * ROW_GAP;
    const hubY = Math.max(12, Math.round((canvasSpan - HUB_HEIGHT) / 2));

    const leftStartY = Math.max(8, Math.round((canvasSpan - leftItems.length * ROW_GAP) / 2));
    const rightStartY = Math.max(8, Math.round((canvasSpan - rightItems.length * ROW_GAP) / 2));

    const leftPorts: HubPortDef[] = [
      {
        id: "port-custom",
        label: "Custom",
        color: "#6d28d9",
        icon: "code",
        count: pyConns.length,
        canAdd: true,
        onAdd: () => {
          setLibraryTab("python");
          setLibraryOpen(true);
        },
        onClick: () => {
          if (pyConns[0]) {
            setNode({ kind: "connection", id: pyConns[0].id });
            setPanelMode("inspector");
          } else {
            setLibraryTab("python");
            setLibraryOpen(true);
          }
        },
      },
      {
        id: "port-nas",
        label: "NAS",
        color: "#d97706",
        icon: "folder",
        count: nasConns.length,
        canAdd: true,
        onAdd: addNasQuick,
        onClick: () => {
          if (nasConns[0]) {
            setNode({ kind: "connection", id: nasConns[0].id });
            setPanelMode("inspector");
          } else {
            addNasQuick();
          }
        },
      },
      {
        id: "port-integrations",
        label: "Integrations",
        color: "#475569",
        icon: "plug",
        count: intConns.length,
        canAdd: true,
        onAdd: addIntegrationQuick,
        onClick: () => {
          if (intConns[0]) {
            setNode({ kind: "connection", id: intConns[0].id });
            setPanelMode("inspector");
          } else {
            addIntegrationQuick();
          }
        },
      },
    ];

    const rightPorts: HubPortDef[] = [
      {
        id: "port-servicenow",
        label: "ServiceNow",
        color: "#0000c9",
        icon: "ticket",
        count: (activeEnvCfg.assignment_group || "").trim() ? 1 : 0,
        onClick: () => {
          setNode({ kind: "servicenow" });
          setPanelMode("inspector");
        },
      },
      {
        id: "port-dynatrace",
        label: "Dynatrace",
        color: "#0d9488",
        icon: "activity",
        count: (activeEnvCfg.dynatrace_entity || "").trim() ? 1 : 0,
        onClick: () => {
          setNode({ kind: "dynatrace" });
          setPanelMode("inspector");
        },
      },
      {
        id: "port-databases",
        label: "Databases",
        color: "#0f766e",
        icon: "database",
        count: dbConns.length,
        canAdd: true,
        onAdd: () => {
          setLibraryTab("db");
          setLibraryOpen(true);
        },
        onClick: () => {
          if (dbConns[0]) {
            setNode({ kind: "connection", id: dbConns[0].id });
            setPanelMode("inspector");
          } else {
            setLibraryTab("db");
            setLibraryOpen(true);
          }
        },
      },
    ];

    const hubNode: Node = {
      id: "app-hub",
      type: "appHub",
      position: pos("app-hub", { x: HUB_X, y: hubY }),
      data: {
        name: app.name,
        number: app.number,
        kind: app.kind,
        envName: resolvedEnvName,
        envColor: resolvedEnvColor,
        skillCount: customSkills.length,
        activeAgentCount: enabledAgentSlugs.size,
        totalAgentCount: activeAvailableAgents.length,
        activeSection: node.kind,
        leftPorts,
        rightPorts,
        onOpenSkills: () => {
          setNode({ kind: "skills" });
          setPanelMode("inspector");
        },
        onOpenAgents: () => {
          setNode({ kind: "agents" });
          setPanelMode("inspector");
        },
        onOpenSettings: () => {
          setNode({ kind: "settings" });
          setPanelMode("inspector");
        },
      } as unknown as Record<string, unknown>,
    };

    const nodes: Node[] = [hubNode];
    const edges: Edge[] = [];

    // VLSI planar channel-routing helper: guarantees ZERO touching & ZERO crossing connector lines!
    const layoutColumn = (items: SideEntry[], colX: number, startY: number) => {
      const positioned = items.map((entry, idx) => {
        const y = startY + idx * ROW_GAP;
        const p = pos(entry.node.id, { x: colX, y });
        entry.node.position = p;
        const estSourceY = hubY + 104 + entry.portRow * 30;
        const estTargetY = p.y + 26;
        return { entry, estSourceY, estTargetY, idx };
      });

      const upIdxs = positioned
        .filter((it) => it.estTargetY <= it.estSourceY)
        .sort((a, b) => a.estTargetY - b.estTargetY);
      const downIdxs = positioned
        .filter((it) => it.estTargetY > it.estSourceY)
        .sort((a, b) => b.estTargetY - a.estTargetY);

      const laneByIdx = new Map<number, number>();
      const totalLanes = Math.max(upIdxs.length, downIdxs.length, 1);
      const step = Math.min(18, Math.max(12, Math.floor(86 / totalLanes)));

      upIdxs.forEach((it, rank) => {
        laneByIdx.set(it.idx, 20 + rank * step);
      });
      downIdxs.forEach((it, rank) => {
        laneByIdx.set(it.idx, 26 + rank * step);
      });

      for (const { entry, idx } of positioned) {
        nodes.push(entry.node);
        edges.push({
          id: `e-${entry.sourceHandle}-${entry.node.id}`,
          source: "app-hub",
          sourceHandle: entry.sourceHandle,
          target: entry.node.id,
          type: "staggered",
          animated: entry.selected,
          data: { laneOffset: laneByIdx.get(idx) ?? 34 },
          style: {
            stroke: entry.edgeColor,
            strokeWidth: entry.selected ? 2.2 : 1.6,
            opacity: entry.selected ? 1 : 0.8,
          },
        });
      }
    };

    layoutColumn(leftItems, LEFT_X, leftStartY);
    layoutColumn(rightItems, RIGHT_X, rightStartY);

    return { rfNodes: nodes, rfEdges: edges };
  }, [
    resolvedEnvName,
    resolvedEnvColor,
    dragPositions,
    node,
    activeEnvCfg,
    dbConns,
    pyConns,
    nasConns,
    intConns,
    dbEngineMap,
    app.name,
    app.number,
    app.kind,
    customSkills.length,
    enabledAgentSlugs.size,
    activeAvailableAgents.length,
    addNasQuick,
    addIntegrationQuick,
  ]);

  const handleNodeDrag = useCallback((_: unknown, dragged: Node) => {
    setDragPositions((prev) => ({ ...prev, [dragged.id]: dragged.position }));
  }, []);

  const handleNodeClick = useCallback((_: unknown, rfNode: Node) => {
    if (rfNode.id === "src-sn") {
      setNode({ kind: "servicenow" });
      setPanelMode("inspector");
    } else if (rfNode.id === "src-dt") {
      setNode({ kind: "dynatrace" });
      setPanelMode("inspector");
    } else if (rfNode.id.startsWith("conn-")) {
      setNode({ kind: "connection", id: rfNode.id.slice(5) });
      setPanelMode("inspector");
    }
  }, []);

  function resetLayout() {
    setDragPositions({});
    setTimeout(() => void fitView({ ...FIT_VIEW_OPTS, duration: 320 }), 50);
  }

  /* ---------------- Save, Vault Inline Encrypt, Live Tests ----------------- */

  async function save(e?: FormEvent) {
    e?.preventDefault();
    setSaving(true);
    setError("");
    try {
      const updated = await apiRequest<TeamApp>("PATCH", `/api/apps/${app.id}`, {
        config,
        runbook,
      });
      setSavedToast("Configuration saved");
      onSaved(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save configuration");
    } finally {
      setSaving(false);
    }
  }

  async function storeInlineCredential(conn: CustomConnection) {
    if (!inlineSecretPw.trim()) return;
    setInlineSecretBusy(true);
    setError("");
    try {
      const created = await apiRequest<VaultSecretItem>("POST", "/api/vault", {
        name: `${app.name} — ${conn.name} Secret`,
        value: inlineSecretPw.trim(),
        secret_type: "password",
        scope: "app",
        scope_team_id: app.team_id,
        scope_app_id: app.id,
        scope_env: resolvedEnvName,
        description: `Encrypted ${conn.type} credential for ${app.name} (${resolvedEnvName})`,
      });
      setInlineSecretPw("");
      await mutateVault();
      updateConnection(conn.id, { vault_secret_id: created.id, vault_secret_slug: created.slug });
      setSavedToast(`Encrypted into ${resolvedEnvName} Vault (${created.slug})`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to encrypt credential");
    } finally {
      setInlineSecretBusy(false);
    }
  }

  async function testDatabaseNode(conn: CustomConnection) {
    setTestBusy(true);
    setTestResult(null);
    try {
      const res = await apiRequest<Record<string, unknown>>("POST", "/api/connectors/db/test", {
        db_type: conn.db_type || "postgresql",
        host: conn.host || "",
        port: conn.port || "",
        database: conn.database || "",
        username: conn.username || "",
        schema: conn.schema || "",
        ssl_mode: conn.ssl_mode || "prefer",
        vault_secret_id: conn.vault_secret_id ?? null,
        vault_secret_slug: conn.vault_secret_slug || "",
      });
      setTestResult(res);
    } catch (err) {
      setTestResult({ ok: false, error: err instanceof Error ? err.message : "Connection test failed" });
    } finally {
      setTestBusy(false);
    }
  }

  async function inspectDatabaseSchema(conn: CustomConnection) {
    setSchemaBusy(true);
    setSchemaTables(null);
    setExpandedTable(null);
    try {
      const res = await apiRequest<{ ok: boolean; tables?: SchemaTableInfo[]; error?: string }>(
        "POST",
        "/api/connectors/db/schema",
        {
          db_type: conn.db_type || "postgresql",
          host: conn.host || "",
          port: conn.port || "",
          database: conn.database || "",
          username: conn.username || "",
          schema: conn.schema || "",
          ssl_mode: conn.ssl_mode || "prefer",
          vault_secret_id: conn.vault_secret_id ?? null,
          vault_secret_slug: conn.vault_secret_slug || "",
        },
      );
      if (res.ok && res.tables) {
        setSchemaTables(res.tables);
      } else {
        setTestResult({ ok: false, error: res.error || "Schema introspection unavailable." });
      }
    } catch (err) {
      setTestResult({ ok: false, error: err instanceof Error ? err.message : "Schema introspection failed" });
    } finally {
      setSchemaBusy(false);
    }
  }

  async function runCustomConnectorNode(conn: CustomConnection, mode: "test" | "execute") {
    const def = customConnectorDefs.find((c) => c.id === conn.connector_id || c.slug === conn.connector_slug);
    if (!def) {
      setTestResult({ ok: false, error: "Custom Connector definition not found in registry." });
      return;
    }
    setTestBusy(true);
    setTestResult(null);
    try {
      const res = await apiRequest<Record<string, unknown>>(
        "POST",
        `/api/connectors/custom/${def.id}/${mode}`,
        {
          config: conn.instance_config || {},
          vault_bindings: conn.vault_bindings || {},
          params: {},
        },
      );
      setTestResult(res);
    } catch (err) {
      setTestResult({ ok: false, error: err instanceof Error ? err.message : "Connector run failed" });
    } finally {
      setTestBusy(false);
    }
  }

  /* ---------------- Prime Config Copilot Streaming ------------------------- */

  async function sendToConfigCopilot(promptText: string) {
    const trimmed = promptText.trim();
    if (!trimmed || streaming) return;
    setPanelMode("copilot");
    setCopilotInput("");
    setError("");
    setStreaming(true);
    setStreamText("");
    setStreamTools([]);
    setStreamActivities([]);
    setStreamTodo(null);

    const userMsg: ConfigChatMsg = { id: `u-${Date.now()}`, role: "user", content: trimmed };
    const historyForApi = copilotMessages.map((m) => ({ role: m.role, content: m.content }));
    setCopilotMessages((prev) => [...prev, userMsg]);

    const controller = new AbortController();
    abortRef.current = controller;
    let finalText = "";
    let hadError = false;
    const finalTools: { id: string; tool: string; status: "running" | "ok" | "error" }[] = [];
    const finalActivities: AgentActivityItem[] = [];
    let finalTodo: TodoPlanState | null = null;

    try {
      // Pre-sync any unsaved canvas nodes so Copilot always operates on the live topology
      try {
        const synced = await apiRequest<TeamApp>("PATCH", `/api/apps/${app.id}`, { config, runbook });
        onAppLiveUpdated?.(synced);
      } catch {
        // Non-fatal
      }

      await streamSSE(
        `/api/apps/${app.id}/config-copilot`,
        { prompt: trimmed, environment: resolvedEnvName || "Production", model, history: historyForApi },
        (event, data) => {
          if (event === "token") {
            finalText += String(data.text ?? "");
            setStreamText(finalText);
          } else if (event === "replace_text") {
            finalText = String(data.text ?? "");
            setStreamText(finalText);
          } else if (event === "activity" && data.activity) {
            const act = data.activity as AgentActivityItem;
            finalActivities.push(act);
            setStreamActivities([...finalActivities]);
          } else if (event === "todo_update" && data.todo) {
            finalTodo = data.todo as TodoPlanState;
            setStreamTodo(finalTodo);
          } else if (event === "tool_start") {
            const entry = {
              id: String(data.id ?? ""),
              tool: String(data.tool ?? ""),
              status: "running" as const,
            };
            finalTools.push(entry);
            setStreamTools([...finalTools]);
          } else if (event === "tool_result") {
            const id = String(data.id ?? "");
            const status = (data.status === "error" ? "error" : "ok") as "ok" | "error";
            const found = finalTools.find((t) => t.id === id);
            if (found) found.status = status;
            setStreamTools([...finalTools]);
          } else if (event === "app_updated" && data.app) {
            const updatedApp = data.app as TeamApp;
            const norm = normalizeConfig(updatedApp.config);
            setConfig(norm);
            setRunbook(updatedApp.runbook);
            const nextEnvs = deriveEnvironments(norm);
            if (nextEnvs.length > 0 && !nextEnvs.some((e) => e.name === activeEnv)) {
              setActiveEnv(nextEnvs[nextEnvs.length - 1].name);
            }
            setSavedToast("Canvas updated by Prime");
            onAppLiveUpdated?.(updatedApp);
            setTimeout(() => void fitView({ ...FIT_VIEW_OPTS, duration: 360 }), 120);
          } else if (event === "vault_updated") {
            void mutateVault();
          } else if (event === "connectors_updated") {
            void mutateConnectors();
          } else if (event === "done") {
            if (data.todo) {
              finalTodo = data.todo as TodoPlanState;
              setStreamTodo(finalTodo);
            }
          } else if (event === "error") {
            hadError = true;
            setError(String(data.message ?? "Configuration copilot failed"));
          }
          chatEndRef.current?.scrollIntoView({ behavior: "smooth" });
        },
        controller.signal,
      );
      if (finalText || finalTools.length || (!hadError && finalActivities.length)) {
        setCopilotMessages((prev) => [
          ...prev,
          {
            id: `a-${Date.now()}`,
            role: "assistant",
            content: finalText.trim() || "Updated your application configuration on the canvas.",
            tools: [...finalTools],
            activities: [...finalActivities],
            todo: finalTodo,
          },
        ]);
      }
    } catch (err) {
      if ((err as Error).name !== "AbortError") {
        setError(err instanceof Error ? err.message : "Configuration copilot error");
      }
    } finally {
      setStreaming(false);
      setStreamText("");
      setStreamTools([]);
      setStreamActivities([]);
      setStreamTodo(null);
      abortRef.current = null;
    }
  }

  const filteredAgents = useMemo(() => {
    const q = agentSearch.trim().toLowerCase();
    return activeAvailableAgents.filter((a) => {
      if (agentFilter === "inbuilt" && !a.is_inbuilt) return false;
      if (agentFilter === "custom" && a.is_inbuilt) return false;
      if (!q) return true;
      return `${a.name} ${a.slug} ${a.role} ${a.description}`.toLowerCase().includes(q);
    });
  }, [activeAvailableAgents, agentSearch, agentFilter]);

  /* ---------------- Render ------------------------------------------------- */

  return (
    <div
      className="config-workbench config-workbench-compact"
      style={{ ["--copilot-w" as string]: `${sidePanelResize.width}px` } as CSSProperties}
    >
      {/* LEFT: Compact Full-Height Interactive ReactFlow Canvas (No App Bar, No Redundant Header Bar) */}
      <section className="config-canvas-pane">
        {/* Minimal 42px Breadcrumb Bar — Save & Vault live inside the Canvas! */}
        <div className="config-mini-bar">
          <div style={{ display: "flex", alignItems: "center", gap: 10, minWidth: 0 }}>
            <button type="button" className="btn btn-ghost btn-sm" style={{ height: 28, padding: "0 8px" }} onClick={onBack}>
              <Icon name="back" size={14} /> Back
            </button>
            <strong style={{ fontSize: 14, color: "var(--cobalt-deep)", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
              {app.name}
            </strong>
            <span className="pill pill-neutral mono" style={{ fontSize: 10.5, padding: "1px 7px" }}>
              {app.number}
            </span>
          </div>
          {savedToast ? (
            <span className="pill pill-success" style={{ fontSize: 11, padding: "2px 9px" }}>
              {savedToast}
            </span>
          ) : null}
        </div>

        {/* Interactive ReactFlow Canvas OR First-Visit Create Environment Prompt */}
        <div className="rf-canvas-wrap" aria-label="Interactive Application Configuration Flow Canvas">
          {environments.length === 0 ? (
            <div className="env-empty-stage">
              <div className="env-empty-card">
                <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 4 }}>
                  <span className="tile-icon" style={{ width: 38, height: 38 }}>
                    <Icon name="layers" size={18} />
                  </span>
                  <div>
                    <div className="eyebrow" style={{ fontSize: 10 }}>
                      ENVIRONMENT SETUP · {app.number}
                    </div>
                    <h2 style={{ fontSize: 18, fontWeight: 700, color: "var(--cobalt-deep)", margin: 0 }}>
                      Create your first environment for {app.name}
                    </h2>
                  </div>
                </div>
                <p style={{ fontSize: 12.5, color: "var(--slate)", margin: "0 0 12px" }}>
                  Each environment gets its own color-coded App Hub node, isolated connectors (ServiceNow, Dynatrace,
                  Databases, Custom Connectors, NAS), and environment-specific Credential Vault.
                </p>
                <EnvironmentCreatorForm
                  existingEnvs={environments}
                  hasCmdbDefaults={Boolean(config.cmdb_defaults?.assignment_group || config.cmdb_defaults?.dynatrace_entity)}
                  onCreate={createEnvironment}
                  submitLabel="Create First Environment"
                />
              </div>
            </div>
          ) : (
            <ReactFlow
              nodes={rfNodes}
              edges={rfEdges}
              nodeTypes={NODE_TYPES}
              edgeTypes={EDGE_TYPES}
              onNodeDrag={handleNodeDrag}
              onNodeDragStop={handleNodeDrag}
              onNodeClick={handleNodeClick}
              fitView
              fitViewOptions={FIT_VIEW_OPTS}
              minZoom={0.35}
              maxZoom={1.85}
              panOnScroll
              zoomOnScroll
              zoomOnPinch
              panOnDrag
              proOptions={{ hideAttribution: true }}
            >
              <Background variant={BackgroundVariant.Dots} gap={20} size={1.25} color="#cbd4ea" />

              {/* TOP-LEFT IN-CANVAS: Color-Coded Environment Switcher + Add Environment (+) */}
              <Panel position="top-left" className="rf-floating-panel">
                <div className="env-pill-strip" role="tablist" aria-label="App Environments">
                  {environments.map((e) => {
                    const active = e.name === resolvedEnvName;
                    return (
                      <button
                        key={e.id}
                        type="button"
                        role="tab"
                        aria-selected={active}
                        className={`env-pill-btn${active ? " is-active" : ""}`}
                        style={
                          active
                            ? { background: e.color, borderColor: e.color, color: "#fff" }
                            : { borderColor: `${e.color}44` }
                        }
                        onClick={() => {
                          setActiveEnv(e.name);
                          setNode({ kind: "servicenow" });
                        }}
                      >
                        <span
                          className="env-pill-dot"
                          style={{ background: active ? "#fff" : e.color }}
                        />
                        {e.name}
                      </button>
                    );
                  })}
                  <button
                    type="button"
                    className="env-add-btn"
                    title="Add new environment with unique color"
                    aria-label="Add Environment"
                    disabled={environments.length >= ENV_COLOR_PALETTE.length}
                    onClick={() => setEnvModalOpen(true)}
                  >
                    <Icon name="plus" size={13} />
                  </button>
                </div>
              </Panel>

              {/* TOP-RIGHT IN-CANVAS: Env-Specific Vault & Save Buttons */}
              <Panel position="top-right" className="rf-floating-panel">
                <button
                  type="button"
                  className="btn btn-secondary btn-sm rf-canvas-cta"
                  onClick={() => setVaultOpen(true)}
                  title={`Open encrypted Vault scoped to ${resolvedEnvName}`}
                >
                  <Icon name="lock" size={13} />
                  <span>
                    Vault · {resolvedEnvName} ({vaultSecrets.length})
                  </span>
                </button>
                <button
                  type="button"
                  className="btn btn-primary btn-sm rf-canvas-cta"
                  disabled={saving}
                  onClick={() => void save()}
                >
                  <Icon name="check" size={13} /> {saving ? "Saving…" : "Save"}
                </button>
              </Panel>

              {/* BOTTOM-LEFT: ReactFlow Controls + Fit View / Auto-Layout */}
              <Controls position="bottom-left" showInteractive={false} />
              <Panel position="bottom-left" style={{ marginLeft: 46 }} className="rf-floating-panel">
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  style={{ height: 26, fontSize: 11, background: "rgba(255,255,255,0.94)" }}
                  onClick={() => void fitView({ ...FIT_VIEW_OPTS, duration: 280 })}
                >
                  <Icon name="maximize" size={11} /> Fit
                </button>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  style={{ height: 26, fontSize: 11, background: "rgba(255,255,255,0.94)" }}
                  onClick={resetLayout}
                >
                  <Icon name="refresh" size={11} /> Auto-Layout
                </button>
              </Panel>

              {/* BOTTOM-RIGHT: Compact Color-Coded MiniMap */}
              <MiniMap
                position="bottom-right"
                pannable
                zoomable
                style={{ width: 132, height: 84 }}
                nodeColor={(n) => {
                  if (n.type === "appHub") return resolvedEnvColor;
                  if (n.type === "dbNode") return "#0f766e";
                  if (n.type === "pyConnNode") return "#6d28d9";
                  if (n.type === "nasNode") return "#d97706";
                  return "#64748b";
                }}
                maskColor="rgba(244, 246, 252, 0.72)"
              />
            </ReactFlow>
          )}
        </div>
      </section>

      <SidebarResizeHandle label="Resize Configuration Copilot sidebar" {...sidePanelResize} />

      {/* RIGHT: Inspector & Powered-Up Prime Copilot with Builder Toolbar */}
      <aside className="config-sidepanel">
        <div className="config-sidepanel-head">
          <div className="pill-tabs">
            <button
              type="button"
              className="pill-tab"
              aria-pressed={panelMode === "inspector"}
              onClick={() => setPanelMode("inspector")}
            >
              <Icon name="sliders" size={13} /> Inspector
            </button>
            <button
              type="button"
              className="pill-tab"
              aria-pressed={panelMode === "copilot"}
              onClick={() => setPanelMode("copilot")}
            >
              <Icon name="sparkle" size={13} /> Prime Copilot
              {copilotMessages.length > 0 ? <span className="pill-count">{copilotMessages.length}</span> : null}
            </button>
          </div>
          {resolvedEnvName ? (
            <span
              className="pill"
              style={{
                fontSize: 11,
                padding: "2px 8px",
                background: `${resolvedEnvColor}18`,
                color: resolvedEnvColor,
                fontWeight: 700,
              }}
            >
              {resolvedEnvName}
            </span>
          ) : null}
        </div>

        {/* Dedicated Builder Toolbar: Database, Custom Connector, NAS, Skills, Agents */}
        <div className="copilot-builder-toolbar" role="toolbar" aria-label="Quick Configuration Builders">
          <button
            type="button"
            className="builder-chip"
            disabled={!resolvedEnvName}
            title="Add Database (24+ DBCode engines)"
            onClick={() => {
              setLibraryTab("db");
              setLibraryOpen(true);
            }}
          >
            <Icon name="database" size={12} /> Database
          </button>
          <button
            type="button"
            className="builder-chip"
            disabled={!resolvedEnvName}
            title="Add or Author Reusable Custom Connector"
            onClick={() => {
              setLibraryTab("python");
              setLibraryOpen(true);
            }}
          >
            <Icon name="code" size={12} /> Custom Connector
          </button>
          <button
            type="button"
            className="builder-chip"
            disabled={!resolvedEnvName}
            title="Add NAS / File Share / Object Storage"
            onClick={addNasQuick}
          >
            <Icon name="folder" size={12} /> NAS
          </button>
          <button
            type="button"
            className={`builder-chip${panelMode === "inspector" && node.kind === "skills" ? " is-active" : ""}`}
            title="Open App Skill Manager"
            onClick={() => {
              setNode({ kind: "skills" });
              setPanelMode("inspector");
            }}
          >
            <Icon name="book" size={12} /> Skills ({customSkills.length})
          </button>
          <button
            type="button"
            className={`builder-chip${panelMode === "inspector" && node.kind === "agents" ? " is-active" : ""}`}
            title="Activate In-Built & Custom Agents for this App"
            onClick={() => {
              setNode({ kind: "agents" });
              setPanelMode("inspector");
            }}
          >
            <Icon name="cpu" size={12} /> Agents ({enabledAgentSlugs.size})
          </button>
        </div>

        {error ? (
          <div
            className="pill pill-coral"
            style={{ margin: "10px 14px 0", borderRadius: "var(--r-md)", padding: "8px 12px", whiteSpace: "normal" }}
          >
            <Icon name="alert" size={14} /> {error}
          </div>
        ) : null}

        {panelMode === "inspector" ? (
          <div className="config-inspector-body">
            {/* SERVICENOW INSPECTOR */}
            {node.kind === "servicenow" && resolvedEnvName ? (
              <div style={{ display: "flex", flexDirection: "column", gap: 13 }}>
                <div>
                  <h3 style={{ fontSize: 15, fontWeight: 700, color: "var(--cobalt-deep)" }}>
                    ServiceNow · {resolvedEnvName}
                  </h3>
                  <p style={{ fontSize: 12, color: "var(--steel)" }}>
                    Filters which incidents, changes, and requests load in Command Center.
                  </p>
                </div>
                <label className="field">
                  <span style={{ display: "flex", justifyContent: "space-between" }}>
                    <span>Queue name (Assignment Group) *</span>
                    <small style={{ color: "var(--pfizer)" }}>Mandatory</small>
                  </span>
                  <input
                    className="input"
                    value={activeEnvCfg.assignment_group}
                    onChange={(e) => updateEnvField("assignment_group", e.target.value)}
                    placeholder="e.g. PSP Application Support"
                  />
                </label>
                <label className="field">
                  <span>Business Service</span>
                  <input
                    className="input"
                    value={activeEnvCfg.service}
                    onChange={(e) => updateEnvField("service", e.target.value)}
                    placeholder="e.g. Patient Services"
                  />
                </label>
                <label className="field">
                  <span>Service Offering</span>
                  <input
                    className="input"
                    value={activeEnvCfg.offering}
                    onChange={(e) => updateEnvField("offering", e.target.value)}
                    placeholder="e.g. Co-Pay & Enrollment"
                  />
                </label>
              </div>
            ) : null}

            {/* DYNATRACE INSPECTOR */}
            {node.kind === "dynatrace" && resolvedEnvName ? (
              <div style={{ display: "flex", flexDirection: "column", gap: 13 }}>
                <div>
                  <h3 style={{ fontSize: 15, fontWeight: 700, color: "var(--cobalt-deep)" }}>
                    Dynatrace · {resolvedEnvName}
                  </h3>
                  <p style={{ fontSize: 12, color: "var(--steel)" }}>
                    Telemetry entity driving response time, error rate, Grail DQL logs, and problem triage.
                  </p>
                </div>
                <label className="field">
                  <span>Dynatrace Entity ID</span>
                  <input
                    className="input mono"
                    value={activeEnvCfg.dynatrace_entity}
                    onChange={(e) => updateEnvField("dynatrace_entity", e.target.value)}
                    placeholder="SERVICE-PSP-CHECKOUT"
                  />
                </label>
              </div>
            ) : null}

            {/* DATABASE INSPECTOR (DBCode Multi-DB + Env Vault + Live Test + Schema Explorer) */}
            {node.kind === "connection" && selectedConn && selectedConn.category === "database" ? (
              <div style={{ display: "flex", flexDirection: "column", gap: 11 }}>
                <div style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", gap: 8 }}>
                  <div>
                    <h3 style={{ fontSize: 15, fontWeight: 700, color: "var(--cobalt-deep)" }}>
                      {selectedConn.name}
                    </h3>
                    <small style={{ fontSize: 11.5, color: "var(--teal-dark)", fontWeight: 600 }}>
                      {selectedConn.type} · {selectedConn.dialect || "SQL"} · {resolvedEnvName}
                    </small>
                  </div>
                  <button
                    type="button"
                    className="btn-icon"
                    title="Remove database node"
                    onClick={() => removeConnection(selectedConn.id)}
                  >
                    <Icon name="trash" size={14} />
                  </button>
                </div>

                <label className="field">
                  <span>Display Name</span>
                  <input
                    className="input"
                    value={selectedConn.name}
                    onChange={(e) => updateConnection(selectedConn.id, { name: e.target.value })}
                  />
                </label>

                <label className="field">
                  <span>Database Engine (24+ DBCode engines)</span>
                  <select
                    className="select"
                    value={selectedConn.db_type || "postgresql"}
                    onChange={(e) => {
                      const eng = dbEngineMap.get(e.target.value);
                      updateConnection(selectedConn.id, {
                        db_type: e.target.value,
                        type: eng?.name || e.target.value,
                        dialect: eng?.dialect || "SQL",
                        port: eng?.default_port ? String(eng.default_port) : "",
                      });
                    }}
                  >
                    {dbCatalog.map((eng) => (
                      <option key={eng.id} value={eng.id}>
                        {eng.name} ({eng.category})
                      </option>
                    ))}
                  </select>
                </label>

                <div style={{ display: "grid", gridTemplateColumns: "1.6fr 0.8fr", gap: 8 }}>
                  <label className="field">
                    <span>Host / Account / Endpoint</span>
                    <input
                      className="input mono"
                      value={selectedConn.host || ""}
                      onChange={(e) => {
                        const host = e.target.value;
                        updateConnection(selectedConn.id, {
                          host,
                          endpoint: `${host}:${selectedConn.port || ""}/${selectedConn.database || ""}`,
                        });
                      }}
                      placeholder="127.0.0.1"
                    />
                  </label>
                  <label className="field">
                    <span>Port</span>
                    <input
                      className="input mono"
                      value={String(selectedConn.port || "")}
                      onChange={(e) => {
                        const port = e.target.value;
                        updateConnection(selectedConn.id, {
                          port,
                          endpoint: `${selectedConn.host || ""}:${port}/${selectedConn.database || ""}`,
                        });
                      }}
                      placeholder="5432"
                    />
                  </label>
                </div>

                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
                  <label className="field">
                    <span>Database / Service / File</span>
                    <input
                      className="input mono"
                      value={selectedConn.database || ""}
                      onChange={(e) => {
                        const database = e.target.value;
                        updateConnection(selectedConn.id, {
                          database,
                          endpoint: `${selectedConn.host || ""}:${selectedConn.port || ""}/${database}`,
                        });
                      }}
                      placeholder="optimus"
                    />
                  </label>
                  <label className="field">
                    <span>Read-Only Username</span>
                    <input
                      className="input mono"
                      value={selectedConn.username || ""}
                      onChange={(e) => updateConnection(selectedConn.id, { username: e.target.value })}
                      placeholder="svc_readonly"
                    />
                  </label>
                </div>

                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
                  <label className="field">
                    <span>Schema / Namespace</span>
                    <input
                      className="input mono"
                      value={selectedConn.schema || ""}
                      onChange={(e) => updateConnection(selectedConn.id, { schema: e.target.value })}
                      placeholder="public"
                    />
                  </label>
                  <label className="field">
                    <span>SSL Mode</span>
                    <select
                      className="select"
                      value={selectedConn.ssl_mode || "prefer"}
                      onChange={(e) => updateConnection(selectedConn.id, { ssl_mode: e.target.value })}
                    >
                      <option value="prefer">prefer</option>
                      <option value="require">require</option>
                      <option value="verify-full">verify-full</option>
                      <option value="disable">disable</option>
                    </select>
                  </label>
                </div>

                {/* Env-Scoped Credential Vault Binding */}
                <div
                  style={{
                    padding: 10,
                    borderRadius: "var(--r-lg)",
                    border: "1px solid var(--hairline)",
                    background: "var(--surface-soft)",
                    display: "flex",
                    flexDirection: "column",
                    gap: 8,
                  }}
                >
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                    <span style={{ fontSize: 12, fontWeight: 700, color: "var(--ink-deep)", display: "inline-flex", alignItems: "center", gap: 5 }}>
                      <Icon name="lock" size={12} /> {resolvedEnvName} Vault Secret
                    </span>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      style={{ height: 24, fontSize: 11, padding: "0 8px" }}
                      onClick={() => setVaultOpen(true)}
                    >
                      Manage Vault
                    </button>
                  </div>
                  <select
                    className="select"
                    value={selectedConn.vault_secret_slug || ""}
                    onChange={(e) => {
                      const slug = e.target.value;
                      const sec = vaultSecrets.find((s) => s.slug === slug);
                      updateConnection(selectedConn.id, {
                        vault_secret_id: sec?.id ?? null,
                        vault_secret_slug: slug,
                      });
                    }}
                  >
                    <option value="">— Select encrypted Vault secret —</option>
                    {vaultSecrets.map((s) => (
                      <option key={s.id} value={s.slug}>
                        {s.name} [{s.scope}{s.scope_env ? `/${s.scope_env}` : ""}] ({s.preview})
                      </option>
                    ))}
                  </select>
                  <div style={{ display: "flex", gap: 6 }}>
                    <input
                      type="password"
                      className="input mono"
                      style={{ height: 30, fontSize: 11.5, flex: 1 }}
                      value={inlineSecretPw}
                      onChange={(e) => setInlineSecretPw(e.target.value)}
                      placeholder={`Encrypt password into ${resolvedEnvName} Vault…`}
                    />
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      style={{ height: 30, fontSize: 11 }}
                      disabled={inlineSecretBusy || !inlineSecretPw.trim()}
                      onClick={() => void storeInlineCredential(selectedConn)}
                    >
                      <Icon name="lock" size={11} /> {inlineSecretBusy ? "…" : "Encrypt"}
                    </button>
                  </div>
                </div>

                {/* Live Test Connection & Live Schema Explorer */}
                <div style={{ display: "flex", gap: 8 }}>
                  <button
                    type="button"
                    className="btn btn-primary btn-sm"
                    style={{ flex: 1 }}
                    disabled={testBusy}
                    onClick={() => void testDatabaseNode(selectedConn)}
                  >
                    <Icon name="activity" size={13} /> {testBusy ? "Testing…" : "Test Connection"}
                  </button>
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    style={{ flex: 1 }}
                    disabled={schemaBusy}
                    onClick={() => void inspectDatabaseSchema(selectedConn)}
                  >
                    <Icon name="database" size={13} /> {schemaBusy ? "Loading…" : "Browse Schema"}
                  </button>
                </div>

                {testResult ? (
                  <div
                    className={`pill ${testResult.ok ? "pill-success" : "pill-coral"}`}
                    style={{ borderRadius: "var(--r-md)", padding: "8px 10px", whiteSpace: "normal", display: "block", fontSize: 11.5 }}
                  >
                    {testResult.ok ? (
                      <>
                        <strong>Connected in {String(testResult.latency_ms ?? 0)}ms</strong>
                        {testResult.server_version ? ` · ${String(testResult.server_version)}` : ""}
                        {typeof testResult.table_count === "number" ? ` · ${testResult.table_count} tables` : ""}
                        {testResult.note ? <div style={{ marginTop: 3, opacity: 0.9 }}>{String(testResult.note)}</div> : null}
                      </>
                    ) : (
                      <span>{String(testResult.error || "Connection failed")}</span>
                    )}
                  </div>
                ) : null}

                {schemaTables ? (
                  <div style={{ display: "flex", flexDirection: "column", gap: 5 }}>
                    <strong style={{ fontSize: 12, color: "var(--ink-deep)" }}>
                      Live Schema Explorer ({schemaTables.length} tables)
                    </strong>
                    <div style={{ maxHeight: 220, overflowY: "auto", display: "flex", flexDirection: "column", gap: 4 }}>
                      {schemaTables.map((tbl) => {
                        const openTbl = expandedTable === tbl.name;
                        return (
                          <div
                            key={tbl.name}
                            style={{ borderRadius: "var(--r-md)", border: "1px solid var(--hairline)", background: "var(--canvas)", overflow: "hidden" }}
                          >
                            <button
                              type="button"
                              style={{
                                width: "100%",
                                textAlign: "left",
                                border: 0,
                                background: openTbl ? "var(--surface-soft)" : "transparent",
                                padding: "6px 9px",
                                display: "flex",
                                alignItems: "center",
                                justifyContent: "space-between",
                                cursor: "pointer",
                                fontSize: 12,
                              }}
                              onClick={() => setExpandedTable(openTbl ? null : tbl.name)}
                            >
                              <strong className="mono" style={{ color: "var(--ink-deep)" }}>
                                {tbl.name}
                              </strong>
                              <span style={{ fontSize: 10.5, color: "var(--steel)" }}>
                                {tbl.columns.length} cols
                                {typeof tbl.row_estimate === "number" ? ` · ~${tbl.row_estimate} rows` : ""}
                              </span>
                            </button>
                            {openTbl ? (
                              <div style={{ padding: "5px 9px 7px", borderTop: "1px solid var(--hairline)", display: "flex", flexDirection: "column", gap: 2 }}>
                                {tbl.columns.map((col) => (
                                  <div key={col.name} style={{ display: "flex", justifyContent: "space-between", fontSize: 11 }}>
                                    <code className="mono" style={{ color: "var(--ink-deep)" }}>{col.name}</code>
                                    <span className="mono" style={{ color: "var(--steel)" }}>{col.type}</span>
                                  </div>
                                ))}
                              </div>
                            ) : null}
                          </div>
                        );
                      })}
                    </div>
                  </div>
                ) : null}
              </div>
            ) : null}

            {/* CUSTOM CONNECTOR INSPECTOR (Renamed from Python Connector) */}
            {node.kind === "connection" && selectedConn && selectedConn.category === "python_connector" ? (
              (() => {
                const def = customConnectorDefs.find(
                  (c) => c.id === selectedConn.connector_id || c.slug === selectedConn.connector_slug,
                );
                return (
                  <div style={{ display: "flex", flexDirection: "column", gap: 11 }}>
                    <div style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", gap: 8 }}>
                      <div>
                        <h3 style={{ fontSize: 15, fontWeight: 700, color: "var(--cobalt-deep)" }}>
                          {selectedConn.name}
                        </h3>
                        <small className="mono" style={{ fontSize: 11.5, color: "#6d28d9", fontWeight: 600 }}>
                          Custom Connector · {selectedConn.connector_slug}
                        </small>
                      </div>
                      <button
                        type="button"
                        className="btn-icon"
                        title="Detach Custom Connector node"
                        onClick={() => removeConnection(selectedConn.id)}
                      >
                        <Icon name="trash" size={14} />
                      </button>
                    </div>

                    <label className="field">
                      <span>Instance Name on Canvas</span>
                      <input
                        className="input"
                        value={selectedConn.name}
                        onChange={(e) => updateConnection(selectedConn.id, { name: e.target.value })}
                      />
                    </label>

                    {def && def.config_schema.length > 0 ? (
                      <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                        <strong style={{ fontSize: 12, color: "var(--ink-deep)" }}>Parameters ({resolvedEnvName})</strong>
                        {def.config_schema.map((field) => (
                          <label key={field.key} className="field">
                            <span>{field.label || field.key}</span>
                            <input
                              className="input mono"
                              value={(selectedConn.instance_config || {})[field.key] ?? ""}
                              placeholder={field.placeholder || field.default || ""}
                              onChange={(e) =>
                                updateConnection(selectedConn.id, {
                                  instance_config: {
                                    ...(selectedConn.instance_config || {}),
                                    [field.key]: e.target.value,
                                  },
                                })
                              }
                            />
                          </label>
                        ))}
                      </div>
                    ) : null}

                    {def && def.secret_keys.length > 0 ? (
                      <div
                        style={{
                          padding: 10,
                          borderRadius: "var(--r-lg)",
                          border: "1px solid var(--hairline)",
                          background: "var(--surface-soft)",
                          display: "flex",
                          flexDirection: "column",
                          gap: 8,
                        }}
                      >
                        <strong style={{ fontSize: 12, color: "var(--ink-deep)", display: "inline-flex", alignItems: "center", gap: 5 }}>
                          <Icon name="lock" size={12} /> {resolvedEnvName} Vault Secret Bindings
                        </strong>
                        {def.secret_keys.map((sk) => (
                          <label key={sk} className="field">
                            <span className="mono" style={{ fontSize: 11.5 }}>secrets[&quot;{sk}&quot;]</span>
                            <select
                              className="select"
                              value={(selectedConn.vault_bindings || {})[sk] || ""}
                              onChange={(e) =>
                                updateConnection(selectedConn.id, {
                                  vault_bindings: {
                                    ...(selectedConn.vault_bindings || {}),
                                    [sk]: e.target.value,
                                  },
                                })
                              }
                            >
                              <option value="">— Bind Vault secret —</option>
                              {vaultSecrets.map((s) => (
                                <option key={s.id} value={s.slug}>
                                  {s.name} [{s.scope}{s.scope_env ? `/${s.scope_env}` : ""}] ({s.preview})
                                </option>
                              ))}
                            </select>
                          </label>
                        ))}
                      </div>
                    ) : null}

                    <div style={{ display: "flex", gap: 8 }}>
                      <button
                        type="button"
                        className="btn btn-primary btn-sm"
                        style={{ flex: 1 }}
                        disabled={testBusy}
                        onClick={() => void runCustomConnectorNode(selectedConn, "test")}
                      >
                        <Icon name="play" size={12} /> {testBusy ? "Running…" : "Test"}
                      </button>
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        style={{ flex: 1 }}
                        disabled={testBusy}
                        onClick={() => void runCustomConnectorNode(selectedConn, "execute")}
                      >
                        <Icon name="terminal" size={12} /> Execute
                      </button>
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        onClick={() => {
                          setLibraryTab("python");
                          setLibraryOpen(true);
                        }}
                      >
                        <Icon name="code" size={12} /> Code
                      </button>
                    </div>

                    {testResult ? (
                      <div
                        style={{
                          padding: 10,
                          borderRadius: "var(--r-md)",
                          border: `1px solid ${testResult.ok ? "rgba(0,168,107,0.35)" : "rgba(220,38,38,0.35)"}`,
                          background: testResult.ok ? "rgba(0,168,107,0.06)" : "rgba(220,38,38,0.06)",
                          fontSize: 11.5,
                        }}
                      >
                        <strong style={{ color: testResult.ok ? "#047857" : "#b91c1c" }}>
                          {testResult.ok ? `Succeeded in ${String(testResult.latency_ms ?? 0)}ms` : `Failed: ${String(testResult.error || "Error")}`}
                        </strong>
                        {testResult.result ? (
                          <pre
                            className="mono"
                            style={{
                              marginTop: 6,
                              fontSize: 11,
                              maxHeight: 160,
                              overflow: "auto",
                              whiteSpace: "pre-wrap",
                              color: "var(--ink-deep)",
                            }}
                          >
                            {JSON.stringify(testResult.result, null, 2)}
                          </pre>
                        ) : null}
                      </div>
                    ) : null}
                  </div>
                );
              })()
            ) : null}

            {/* NAS & STORAGE INSPECTOR */}
            {node.kind === "connection" && selectedConn && selectedConn.category === "nas" ? (
              <div style={{ display: "flex", flexDirection: "column", gap: 11 }}>
                <div style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", gap: 8 }}>
                  <div>
                    <h3 style={{ fontSize: 15, fontWeight: 700, color: "var(--cobalt-deep)" }}>
                      {selectedConn.name}
                    </h3>
                    <small style={{ fontSize: 11.5, color: "#b45309", fontWeight: 600 }}>
                      NAS &amp; Storage ({selectedConn.protocol || "SMB"}) · {resolvedEnvName}
                    </small>
                  </div>
                  <button
                    type="button"
                    className="btn-icon"
                    title="Remove NAS node"
                    onClick={() => removeConnection(selectedConn.id)}
                  >
                    <Icon name="trash" size={14} />
                  </button>
                </div>

                <label className="field">
                  <span>Display Name</span>
                  <input
                    className="input"
                    value={selectedConn.name}
                    onChange={(e) => updateConnection(selectedConn.id, { name: e.target.value })}
                  />
                </label>

                <label className="field">
                  <span>Storage Protocol</span>
                  <select
                    className="select"
                    value={selectedConn.protocol || "SMB"}
                    onChange={(e) => updateConnection(selectedConn.id, { protocol: e.target.value, type: e.target.value })}
                  >
                    {NAS_PROTOCOLS.map((p) => (
                      <option key={p} value={p}>
                        {p}
                      </option>
                    ))}
                  </select>
                </label>

                <label className="field">
                  <span>Host / Bucket / Share Server</span>
                  <input
                    className="input mono"
                    value={selectedConn.host || ""}
                    onChange={(e) => {
                      const host = e.target.value;
                      const mp = selectedConn.mount_path || "";
                      updateConnection(selectedConn.id, {
                        host,
                        endpoint: host && mp ? `${host}${mp.startsWith("/") ? mp : `/${mp}`}` : host || mp,
                      });
                    }}
                    placeholder="nas01.pfizer.internal or s3://pfizer-clinical-exports"
                  />
                </label>

                <label className="field">
                  <span>Share / Mount Path / Prefix</span>
                  <input
                    className="input mono"
                    value={selectedConn.mount_path || ""}
                    onChange={(e) => {
                      const mount_path = e.target.value;
                      const host = selectedConn.host || "";
                      updateConnection(selectedConn.id, {
                        mount_path,
                        endpoint: host && mount_path ? `${host}${mount_path.startsWith("/") ? mount_path : `/${mount_path}`}` : host || mount_path,
                      });
                    }}
                    placeholder="/mnt/clinical-exports or //nas01/archive"
                  />
                </label>

                <label className="field">
                  <span>Service Account / Access Key ID</span>
                  <input
                    className="input mono"
                    value={selectedConn.username || ""}
                    onChange={(e) => updateConnection(selectedConn.id, { username: e.target.value })}
                    placeholder="PFIZER\\svc-nas-ro"
                  />
                </label>

                <div
                  style={{
                    padding: 10,
                    borderRadius: "var(--r-lg)",
                    border: "1px solid var(--hairline)",
                    background: "var(--surface-soft)",
                    display: "flex",
                    flexDirection: "column",
                    gap: 8,
                  }}
                >
                  <span style={{ fontSize: 12, fontWeight: 700, color: "var(--ink-deep)", display: "inline-flex", alignItems: "center", gap: 5 }}>
                    <Icon name="lock" size={12} /> {resolvedEnvName} Vault Secret
                  </span>
                  <select
                    className="select"
                    value={selectedConn.vault_secret_slug || ""}
                    onChange={(e) => {
                      const slug = e.target.value;
                      const sec = vaultSecrets.find((s) => s.slug === slug);
                      updateConnection(selectedConn.id, {
                        vault_secret_id: sec?.id ?? null,
                        vault_secret_slug: slug,
                      });
                    }}
                  >
                    <option value="">— Optional Vault credential —</option>
                    {vaultSecrets.map((s) => (
                      <option key={s.id} value={s.slug}>
                        {s.name} [{s.scope}{s.scope_env ? `/${s.scope_env}` : ""}] ({s.preview})
                      </option>
                    ))}
                  </select>
                  <div style={{ display: "flex", gap: 6 }}>
                    <input
                      type="password"
                      className="input mono"
                      style={{ height: 30, fontSize: 11.5, flex: 1 }}
                      value={inlineSecretPw}
                      onChange={(e) => setInlineSecretPw(e.target.value)}
                      placeholder="Encrypt NAS password / key into Vault…"
                    />
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      style={{ height: 30, fontSize: 11 }}
                      disabled={inlineSecretBusy || !inlineSecretPw.trim()}
                      onClick={() => void storeInlineCredential(selectedConn)}
                    >
                      <Icon name="lock" size={11} /> Encrypt
                    </button>
                  </div>
                </div>
              </div>
            ) : null}

            {/* GENERAL INTEGRATION INSPECTOR */}
            {node.kind === "connection" &&
            selectedConn &&
            selectedConn.category !== "database" &&
            selectedConn.category !== "python_connector" &&
            selectedConn.category !== "nas" ? (
              <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
                  <div>
                    <h3 style={{ fontSize: 15, fontWeight: 700, color: "var(--cobalt-deep)" }}>
                      {selectedConn.name}
                    </h3>
                    <small style={{ fontSize: 11.5, color: "var(--steel)" }}>
                      {selectedConn.type} · {resolvedEnvName}
                    </small>
                  </div>
                  <button
                    type="button"
                    className="btn-icon"
                    title="Remove connection"
                    onClick={() => removeConnection(selectedConn.id)}
                  >
                    <Icon name="trash" size={14} />
                  </button>
                </div>
                <label className="field">
                  <span>Display Name</span>
                  <input
                    className="input"
                    value={selectedConn.name}
                    onChange={(e) => updateConnection(selectedConn.id, { name: e.target.value })}
                  />
                </label>
                <label className="field">
                  <span>Integration Type</span>
                  <input
                    className="input"
                    value={selectedConn.type}
                    onChange={(e) => updateConnection(selectedConn.id, { type: e.target.value })}
                  />
                </label>
                <label className="field">
                  <span>Endpoint URL / Host</span>
                  <input
                    className="input mono"
                    value={selectedConn.endpoint}
                    onChange={(e) => updateConnection(selectedConn.id, { endpoint: e.target.value })}
                  />
                </label>
                <label className="field">
                  <span>Vault Secret (optional)</span>
                  <select
                    className="select"
                    value={selectedConn.vault_secret_slug || ""}
                    onChange={(e) => {
                      const slug = e.target.value;
                      const sec = vaultSecrets.find((s) => s.slug === slug);
                      updateConnection(selectedConn.id, {
                        vault_secret_id: sec?.id ?? null,
                        vault_secret_slug: slug,
                      });
                    }}
                  >
                    <option value="">— No Vault secret bound —</option>
                    {vaultSecrets.map((s) => (
                      <option key={s.id} value={s.slug}>
                        {s.name} ({s.preview})
                      </option>
                    ))}
                  </select>
                </label>
                <label className="field">
                  <span>Scope / Index / Notes</span>
                  <textarea
                    className="textarea"
                    rows={3}
                    value={selectedConn.detail}
                    onChange={(e) => updateConnection(selectedConn.id, { detail: e.target.value })}
                  />
                </label>
              </div>
            ) : null}

            {/* SKILL MANAGER (Triggered from App Hub Node OR Builder Toolbar) */}
            {node.kind === "skills" ? (
              <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
                  <div>
                    <h3 style={{ fontSize: 15, fontWeight: 700, color: "var(--cobalt-deep)" }}>
                      App Skill Manager ({customSkills.length})
                    </h3>
                    <p style={{ fontSize: 12, color: "var(--steel)" }}>
                      Highest-priority operational playbooks applied whenever agents triage {app.name}.
                    </p>
                  </div>
                </div>

                {customSkills.length > 0 ? (
                  <div style={{ display: "flex", flexDirection: "column", gap: 7 }}>
                    {customSkills.map((sk) => (
                      <div
                        key={sk.id}
                        style={{
                          padding: "10px 11px",
                          borderRadius: "var(--r-lg)",
                          border: "1px solid var(--hairline)",
                          background: "var(--surface-soft)",
                        }}
                      >
                        <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
                          <strong style={{ fontSize: 13, color: "var(--ink-deep)" }}>{sk.name}</strong>
                          <button type="button" className="btn-icon" style={{ width: 24, height: 24 }} onClick={() => removeSkill(sk.id)}>
                            <Icon name="trash" size={12} />
                          </button>
                        </div>
                        {sk.description ? (
                          <div style={{ fontSize: 11.5, color: "var(--slate)", marginTop: 2 }}>{sk.description}</div>
                        ) : null}
                        <div style={{ fontSize: 11, color: "var(--steel)", marginTop: 4, whiteSpace: "pre-wrap" }}>
                          {sk.content}
                        </div>
                      </div>
                    ))}
                  </div>
                ) : (
                  <div style={{ padding: 14, borderRadius: "var(--r-lg)", border: "1px dashed var(--hairline-strong)", fontSize: 12, color: "var(--steel)", textAlign: "center" }}>
                    No custom app skills yet. Add one below or ask Prime Copilot to draft one.
                  </div>
                )}

                <form onSubmit={addSkillManual} style={{ display: "flex", flexDirection: "column", gap: 8, paddingTop: 6, borderTop: "1px solid var(--hairline)" }}>
                  <strong style={{ fontSize: 12.5 }}>Add New App Skill</strong>
                  <input
                    className="input"
                    placeholder="Skill name (e.g. DB Pool Triage Playbook)"
                    value={newSkill.name}
                    onChange={(e) => setNewSkill((p) => ({ ...p, name: e.target.value }))}
                    required
                  />
                  <input
                    className="input"
                    placeholder="When agents should invoke this skill…"
                    value={newSkill.description}
                    onChange={(e) => setNewSkill((p) => ({ ...p, description: e.target.value }))}
                  />
                  <textarea
                    className="textarea"
                    rows={4}
                    placeholder="Step-by-step instructions, verification checks, and escalation criteria…"
                    value={newSkill.content}
                    onChange={(e) => setNewSkill((p) => ({ ...p, content: e.target.value }))}
                    required
                  />
                  <button type="submit" className="btn btn-primary btn-sm">
                    <Icon name="plus" size={13} /> Add App Skill
                  </button>
                </form>
              </div>
            ) : null}

            {/* ACTIVATE AGENTS MANAGER (In-Built + Custom Agents from /api/agents) */}
            {node.kind === "agents" ? (
              <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                <div style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", gap: 8 }}>
                  <div>
                    <h3 style={{ fontSize: 15, fontWeight: 700, color: "var(--cobalt-deep)" }}>
                      Activate Agents ({enabledAgentSlugs.size}/{activeAvailableAgents.length})
                    </h3>
                    <p style={{ fontSize: 12, color: "var(--steel)" }}>
                      Choose which in-built and custom agents are active for {app.name} in Command Center.
                    </p>
                  </div>
                </div>

                <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                  <input
                    className="input"
                    style={{ height: 30, fontSize: 12, flex: 1, minWidth: 140 }}
                    value={agentSearch}
                    onChange={(e) => setAgentSearch(e.target.value)}
                    placeholder="Filter agents…"
                  />
                  <div style={{ display: "inline-flex", gap: 4 }}>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      style={{ height: 28, fontSize: 11 }}
                      onClick={() => setAllAgents(true)}
                    >
                      All On
                    </button>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      style={{ height: 28, fontSize: 11 }}
                      onClick={() => setAllAgents(false)}
                    >
                      Prime Only
                    </button>
                  </div>
                </div>

                <div className="pill-tabs" style={{ width: "fit-content" }}>
                  {(["all", "inbuilt", "custom"] as const).map((f) => (
                    <button
                      key={f}
                      type="button"
                      className="pill-tab"
                      style={{ height: 25, fontSize: 11 }}
                      aria-pressed={agentFilter === f}
                      onClick={() => setAgentFilter(f)}
                    >
                      {f === "all" ? "All" : f === "inbuilt" ? "In-Built" : "Custom"}
                    </button>
                  ))}
                </div>

                <div style={{ display: "flex", flexDirection: "column", gap: 7 }}>
                  {filteredAgents.map((ag) => {
                    const isOn = enabledAgentSlugs.has(ag.slug);
                    const lockedPrime = ag.slug === "prime";
                    return (
                      <label
                        key={ag.slug}
                        style={{
                          padding: "10px 11px",
                          borderRadius: "var(--r-lg)",
                          border: `1px solid ${isOn ? "rgba(0, 0, 201, 0.28)" : "var(--hairline)"}`,
                          background: isOn ? "rgba(0, 0, 201, 0.035)" : "var(--surface-soft)",
                          display: "flex",
                          alignItems: "flex-start",
                          justifyContent: "space-between",
                          gap: 10,
                          cursor: lockedPrime ? "default" : "pointer",
                        }}
                      >
                        <div style={{ minWidth: 0 }}>
                          <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                            <strong style={{ fontSize: 13, color: "var(--ink-deep)" }}>{ag.name}</strong>
                            <span
                              className={`pill ${ag.is_inbuilt ? "pill-pfizer" : "pill-yellow"}`}
                              style={{ fontSize: 9.5, padding: "1px 6px" }}
                            >
                              {ag.is_inbuilt ? "In-Built" : "Custom"}
                            </span>
                          </div>
                          <small style={{ display: "block", fontSize: 11.5, color: "var(--slate)", marginTop: 2 }}>
                            {ag.description || ag.role}
                          </small>
                          <code className="mono" style={{ fontSize: 10, color: "var(--steel)" }}>
                            {ag.slug}
                          </code>
                        </div>
                        <input
                          type="checkbox"
                          checked={isOn}
                          disabled={lockedPrime}
                          onChange={() => toggleAppAgent(ag.slug)}
                          style={{ width: 16, height: 16, accentColor: "var(--pfizer)", marginTop: 3, flexShrink: 0 }}
                        />
                      </label>
                    );
                  })}
                </div>
              </div>
            ) : null}

            {/* APP SETTINGS, RUNBOOK, CUSTOM TOOLS & ENVIRONMENT MANAGEMENT */}
            {node.kind === "settings" ? (
              <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
                <div>
                  <h3 style={{ fontSize: 15, fontWeight: 700, color: "var(--cobalt-deep)" }}>
                    App Settings &amp; Runbook
                  </h3>
                  <p style={{ fontSize: 12, color: "var(--steel)" }}>
                    Manage environments, color theme, operations runbook, and custom tools for {app.name}.
                  </p>
                </div>

                {currentEnvMeta ? (
                  <div style={{ padding: 11, borderRadius: "var(--r-lg)", border: "1px solid var(--hairline)", background: "var(--surface-soft)", display: "flex", flexDirection: "column", gap: 8 }}>
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                      <strong style={{ fontSize: 12.5, color: "var(--ink-deep)" }}>
                        Active Environment: {currentEnvMeta.name}
                      </strong>
                      {environments.length > 1 ? (
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          style={{ height: 24, fontSize: 11, color: "#b91c1c" }}
                          onClick={() => deleteEnvironment(currentEnvMeta.name)}
                        >
                          <Icon name="trash" size={11} /> Remove Env
                        </button>
                      ) : null}
                    </div>
                    <div className="env-color-grid">
                      {ENV_COLOR_PALETTE.map((sw) => {
                        const takenBy = environments.find(
                          (e) => e.name !== currentEnvMeta.name && e.color.toLowerCase() === sw.hex.toLowerCase(),
                        );
                        const active = currentEnvMeta.color.toLowerCase() === sw.hex.toLowerCase();
                        return (
                          <button
                            key={sw.hex}
                            type="button"
                            disabled={Boolean(takenBy)}
                            title={takenBy ? `Used by ${takenBy.name}` : sw.name}
                            className={`env-swatch${active ? " is-selected" : ""}${takenBy ? " is-taken" : ""}`}
                            style={{ background: sw.hex }}
                            onClick={() => changeEnvColor(currentEnvMeta.name, sw.hex)}
                          >
                            {active ? <Icon name="check" size={12} /> : takenBy ? "×" : null}
                          </button>
                        );
                      })}
                    </div>
                  </div>
                ) : null}

                <label className="field">
                  <span>Operations Runbook (Markdown)</span>
                  <textarea
                    className="textarea mono"
                    rows={6}
                    style={{ fontSize: 12 }}
                    value={runbook}
                    onChange={(e) => setRunbook(e.target.value)}
                  />
                </label>

                <div style={{ borderTop: "1px solid var(--hairline)", paddingTop: 10, display: "flex", flexDirection: "column", gap: 8 }}>
                  <strong style={{ fontSize: 12.5, color: "var(--ink-deep)" }}>
                    Registered Custom Tools ({customTools.length})
                  </strong>
                  {customTools.map((tl) => (
                    <div
                      key={tl.id}
                      style={{
                        padding: "7px 10px",
                        borderRadius: "var(--r-md)",
                        border: "1px solid var(--hairline)",
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "center",
                        gap: 8,
                      }}
                    >
                      <div style={{ minWidth: 0 }}>
                        <code className="mono" style={{ fontSize: 12, fontWeight: 700, color: "var(--pfizer)" }}>{tl.name}</code>
                        <small style={{ display: "block", fontSize: 11, color: "var(--steel)" }}>{tl.description}</small>
                      </div>
                      <button type="button" className="btn-icon" style={{ width: 24, height: 24 }} onClick={() => removeTool(tl.id)}>
                        <Icon name="trash" size={11} />
                      </button>
                    </div>
                  ))}
                  <form onSubmit={addToolManual} style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                    <div style={{ display: "grid", gridTemplateColumns: "1fr 90px", gap: 6 }}>
                      <input
                        className="input mono"
                        style={{ height: 30, fontSize: 12 }}
                        placeholder="tool_name"
                        value={newTool.name}
                        onChange={(e) => setNewTool((p) => ({ ...p, name: e.target.value }))}
                      />
                      <select
                        className="select"
                        style={{ height: 30, fontSize: 11.5 }}
                        value={newTool.kind}
                        onChange={(e) => setNewTool((p) => ({ ...p, kind: e.target.value as "read" | "write" }))}
                      >
                        <option value="read">read</option>
                        <option value="write">write</option>
                      </select>
                    </div>
                    <input
                      className="input"
                      style={{ height: 30, fontSize: 12 }}
                      placeholder="Description of what this tool does…"
                      value={newTool.description}
                      onChange={(e) => setNewTool((p) => ({ ...p, description: e.target.value }))}
                    />
                    <button type="submit" className="btn btn-secondary btn-sm">
                      <Icon name="plus" size={12} /> Register Tool
                    </button>
                  </form>
                </div>
              </div>
            ) : null}
          </div>
        ) : (
          /* PRIME CONFIG COPILOT THREAD */
          <div className="config-copilot-body">
            {copilotMessages.length === 0 && !streaming ? (
              <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                <p style={{ fontSize: 12.5, color: "var(--slate)", margin: 0 }}>
                  Ask Prime to create environments, wire DBs, NAS shares, Custom Connectors, encrypt Vault secrets, add
                  Skills, or activate Agents on <strong>{app.name}</strong>:
                </p>
                {[
                  `Add a PostgreSQL database "Orders Read DB" on 127.0.0.1:5432 database optimus user optimus using Vault optimus-local-pg-pass`,
                  `Add an SMB NAS share "Clinical Exports NAS" on nas01.pfizer.internal mount /exports/clinical in ${resolvedEnvName || "Production"}`,
                  `Create a reusable Custom Connector "Pfizer Health Check" returning ok=True and attach it to ${resolvedEnvName || "Production"}`,
                  `Create a QA environment and activate Data Analyst and Log Analyzer agents`,
                ].map((ex) => (
                  <button
                    key={ex}
                    type="button"
                    className="btn btn-secondary btn-sm"
                    style={{ textAlign: "left", height: "auto", padding: "7px 10px", fontSize: 11.5, whiteSpace: "normal", justifyContent: "flex-start" }}
                    onClick={() => void sendToConfigCopilot(ex)}
                  >
                    <Icon name="sparkle" size={12} /> {ex}
                  </button>
                ))}
              </div>
            ) : null}

            {copilotMessages.map((m) => (
              <div key={m.id} className={`config-chat-msg is-${m.role}`}>
                {m.role === "assistant" && (m.todo || (m.activities && m.activities.length > 0)) ? (
                  <div style={{ display: "flex", flexDirection: "column", gap: 6, marginBottom: 6 }}>
                    <CopilotTodoCard todo={m.todo} streaming={false} compact />
                    <CopilotActivityTimeline
                      activities={m.activities ?? []}
                      streaming={false}
                      agentName="Prime"
                      compact
                    />
                  </div>
                ) : m.tools && m.tools.length > 0 ? (
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 4, marginBottom: 5 }}>
                    {m.tools.map((t) => (
                      <span
                        key={t.id}
                        className={`pill ${t.status === "error" ? "pill-coral" : "pill-success"}`}
                        style={{ fontSize: 10, padding: "1px 7px" }}
                      >
                        <Icon name={t.status === "error" ? "alert" : "check"} size={10} /> {t.tool}
                      </span>
                    ))}
                  </div>
                ) : null}
                {m.role === "assistant" ? (
                  <div style={{ fontSize: 12.5, lineHeight: 1.5 }}>
                    <Suspense fallback={<div style={{ whiteSpace: "pre-wrap" }}>{m.content}</div>}>
                      <MarkdownBody content={m.content} />
                    </Suspense>
                  </div>
                ) : (
                  <div style={{ whiteSpace: "pre-wrap", fontSize: 12.5, lineHeight: 1.5 }}>{m.content}</div>
                )}
              </div>
            ))}

            {streaming ? (
              <div className="config-chat-msg is-assistant">
                <div style={{ display: "flex", flexDirection: "column", gap: 6, marginBottom: 6 }}>
                  <CopilotTodoCard todo={streamTodo} streaming compact />
                  <CopilotActivityTimeline
                    activities={streamActivities}
                    streaming
                    agentName="Prime"
                    compact
                  />
                </div>
                {streamText ? (
                  <div style={{ fontSize: 12.5, lineHeight: 1.5 }}>
                    <Suspense fallback={<div style={{ whiteSpace: "pre-wrap" }}>{streamText}</div>}>
                      <MarkdownBody content={streamText} />
                    </Suspense>
                  </div>
                ) : null}
              </div>
            ) : null}
            <div ref={chatEndRef} />
          </div>
        )}

        {/* Sticky Bottom Prime Copilot Prompt Box */}
        <form
          className="config-copilot-composer"
          onSubmit={(e) => {
            e.preventDefault();
            void sendToConfigCopilot(copilotInput);
          }}
        >
          <textarea
            className="config-copilot-input"
            rows={2}
            value={copilotInput}
            onChange={(e) => {
              setCopilotInput(e.target.value);
              emitMascotReading(e.currentTarget, true);
            }}
            onFocus={(e) => emitMascotReading(e.currentTarget, false)}
            onKeyUp={(e) => emitMascotReading(e.currentTarget, false)}
            onClick={(e) => emitMascotReading(e.currentTarget, false)}
            onBlur={() => emitMascotBlur()}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                void sendToConfigCopilot(copilotInput);
              }
            }}
            placeholder={`Ask Prime to add DBs, NAS, Custom Connectors, Skills, or Agents (${resolvedEnvName || "create env first"})…`}
          />
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 6 }}>
            <span className="pill pill-pfizer" style={{ fontSize: 11, padding: "2px 9px" }}>
              ★ Prime · Agent
            </span>
            {streaming ? (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                style={{ height: 26, fontSize: 11 }}
                onClick={() => abortRef.current?.abort()}
              >
                <Icon name="stop" size={11} /> Stop
              </button>
            ) : (
              <button
                type="submit"
                className="btn btn-primary btn-sm"
                style={{ height: 26, fontSize: 11 }}
                disabled={!copilotInput.trim()}
              >
                <Icon name="send" size={11} /> Send
              </button>
            )}
          </div>
        </form>
      </aside>

      {/* Modals (all strictly close on explicit button only) */}
      <VaultModal
        open={vaultOpen}
        onClose={() => setVaultOpen(false)}
        secrets={vaultSecrets}
        teamId={app.team_id}
        appId={app.id}
        environment={resolvedEnvName}
        envColor={resolvedEnvColor}
        user={user}
        onChanged={() => void mutateVault()}
      />

      <ConnectorLibraryModal
        open={libraryOpen}
        initialTab={libraryTab}
        onClose={() => setLibraryOpen(false)}
        environment={resolvedEnvName || "Production"}
        teamId={app.team_id}
        appId={app.id}
        dbCatalog={dbCatalog}
        customConnectors={customConnectorDefs}
        onSelectDbEngine={attachDbEngine}
        onAttachPythonConnector={attachCustomConnector}
        onConnectorsChanged={() => void mutateConnectors()}
      />

      {envModalOpen ? (
        <Modal
          onClose={() => setEnvModalOpen(false)}
          title={`Add Environment · ${app.name}`}
          subtitle="Pick a unique color from the 20 reserved environment colors. Each environment gets its own isolated canvas and Vault."
        >
          <EnvironmentCreatorForm
            existingEnvs={environments}
            hasCmdbDefaults={Boolean(config.cmdb_defaults?.assignment_group || config.cmdb_defaults?.dynatrace_entity)}
            onCreate={createEnvironment}
            onCancel={() => setEnvModalOpen(false)}
          />
        </Modal>
      ) : null}
    </div>
  );
}

export function AppConfigView(props: {
  app: TeamApp;
  user?: User;
  agents?: AgentDefinition[];
  model: string;
  models: ModelOption[];
  onModel: (ref: string) => void;
  onBack: () => void;
  onSaved: (app: TeamApp) => void;
  onAppLiveUpdated?: (app: TeamApp) => void;
}) {
  return (
    <ReactFlowProvider>
      <AppConfigStudioInner {...props} agents={props.agents ?? []} />
    </ReactFlowProvider>
  );
}

export default AppConfigView;
