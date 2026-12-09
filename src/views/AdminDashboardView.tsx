import { useMemo, useState } from "react";
import useSWR from "swr";
import { apiGet, apiRequest, formatRelativeTime } from "../api";
import { ApprovalsPanel } from "../components/ApprovalsPanel";
import { GuardrailsPanel } from "../components/GuardrailsPanel";
import { Icon, type Glyph } from "../components/Icons";
import { AgentsStudioPanel, ProviderStudioPanel } from "../components/ProviderSettingsModal";
import { SkillStudioPanel } from "../components/SkillStudioPanel";
import type {
  AdminOverview,
  AdminUserRow,
  AgentDefinition,
  AuditItem,
  FeatureFlagItem,
  ModelRoutingPayload,
  ProvidersPayload,
  User,
} from "../types";

export type AdminTab = "approvals" | "users" | "features" | "guardrails" | "skills" | "agents" | "models" | "audit";

const NAV_ITEMS: { id: AdminTab; label: string; icon: Glyph; desc: string }[] = [
  { id: "approvals", label: "Approvals Queue", icon: "check", desc: "Team, App & Global Agent approvals" },
  { id: "users", label: "User Management", icon: "team", desc: "Admin & Site Manager roles" },
  { id: "features", label: "Feature Controls", icon: "sliders", desc: "Platform capability switches" },
  { id: "guardrails", label: "Guardrails", icon: "shield", desc: "Workplace scope & safety policies" },
  { id: "skills", label: "Skills Studio", icon: "book", desc: "Global platform skill packages" },
  { id: "agents", label: "Agents", icon: "star", desc: "Inbuilt & global agents" },
  { id: "models", label: "Models", icon: "key", desc: "Providers & capability routing" },
  { id: "audit", label: "Platform Audit Log", icon: "activity", desc: "All platform-wide user events" },
];

export function AdminDashboardView({
  currentUser,
  initialTab = "approvals",
  providers,
  agents,
  onProvidersUpdated,
  onAgentsChanged,
  onGlobalRefresh,
  onBack,
}: {
  currentUser: User;
  initialTab?: AdminTab;
  providers: ProvidersPayload | undefined;
  agents: AgentDefinition[];
  onProvidersUpdated: (next: ProvidersPayload) => void;
  onAgentsChanged: () => void;
  onGlobalRefresh: () => void;
  onBack: () => void;
}) {
  const [tab, setTab] = useState<AdminTab>(initialTab);
  const [userSearch, setUserSearch] = useState("");
  const [roleBusyId, setRoleBusyId] = useState<number | null>(null);
  const [userNotice, setUserNotice] = useState<{ ok: boolean; text: string } | null>(null);
  const [featureBusyKey, setFeatureBusyKey] = useState<string | null>(null);
  const [featureNotice, setFeatureNotice] = useState<{ ok: boolean; text: string } | null>(null);
  const [routingBusyKey, setRoutingBusyKey] = useState<string | null>(null);
  const [routingNotice, setRoutingNotice] = useState<{ ok: boolean; text: string } | null>(null);

  const { data: overview, mutate: refreshOverview } = useSWR<AdminOverview>(
    "/api/admin/overview",
    apiGet,
  );
  const { data: users, mutate: refreshUsers } = useSWR<AdminUserRow[]>(
    tab === "users" || tab === "approvals" ? "/api/admin/users" : null,
    apiGet,
  );
  const { data: routing, mutate: refreshRouting } = useSWR<ModelRoutingPayload>(
    tab === "models" ? "/api/admin/model-routing" : null,
    apiGet,
  );
  const { data: adminAudit } = useSWR<AuditItem[]>(
    tab === "audit" ? "/api/audit?scope=all&limit=120" : null,
    apiGet,
  );

  const features = overview?.features ?? [];

  const filteredUsers = useMemo(() => {
    const q = userSearch.trim().toLowerCase();
    const list = users ?? [];
    if (!q) return list;
    return list.filter(
      (u) =>
        u.name.toLowerCase().includes(q) ||
        u.email.toLowerCase().includes(q) ||
        (u.network_id || "").toLowerCase().includes(q),
    );
  }, [users, userSearch]);

  const featureGroups = useMemo(() => {
    const groups = new Map<string, FeatureFlagItem[]>();
    for (const f of features) {
      const cat = f.category || "General";
      const arr = groups.get(cat) ?? [];
      arr.push(f);
      groups.set(cat, arr);
    }
    return Array.from(groups.entries());
  }, [features]);

  async function toggleUserRole(target: AdminUserRow, field: "is_admin" | "is_site_manager") {
    setRoleBusyId(target.id);
    setUserNotice(null);
    try {
      const nextVal = !target[field];
      await apiRequest("PATCH", `/api/admin/users/${target.id}/roles`, {
        [field]: nextVal,
      });
      await Promise.all([refreshUsers(), refreshOverview()]);
      onGlobalRefresh();
      const label = field === "is_admin" ? "Admin" : "Site Manager";
      setUserNotice({
        ok: true,
        text: `${nextVal ? "Granted" : "Revoked"} ${label} role for ${target.name}.`,
      });
    } catch (err) {
      setUserNotice({
        ok: false,
        text: err instanceof Error ? err.message : "Failed to update user role",
      });
    } finally {
      setRoleBusyId(null);
    }
  }

  async function toggleFeature(item: FeatureFlagItem) {
    setFeatureBusyKey(item.key);
    setFeatureNotice(null);
    try {
      await apiRequest("PATCH", "/api/admin/features", {
        flags: { [item.key]: !item.enabled },
      });
      await refreshOverview();
      onGlobalRefresh();
      setFeatureNotice({
        ok: true,
        text: `${item.label} ${!item.enabled ? "enabled" : "disabled"} across Optimus.`,
      });
    } catch (err) {
      setFeatureNotice({
        ok: false,
        text: err instanceof Error ? err.message : "Failed to update feature flag",
      });
    } finally {
      setFeatureBusyKey(null);
    }
  }

  async function updateRoute(slotKey: string, slotLabel: string, nextModel: string) {
    setRoutingBusyKey(slotKey);
    setRoutingNotice(null);
    try {
      const updated = await apiRequest<ModelRoutingPayload>("PATCH", "/api/admin/model-routing", {
        routes: { [slotKey]: nextModel },
      });
      await refreshRouting(updated, false);
      setRoutingNotice({
        ok: true,
        text: nextModel
          ? `${slotLabel} now routes automatically to ${nextModel}.`
          : `${slotLabel} reset to use the platform default model.`,
      });
    } catch (err) {
      setRoutingNotice({
        ok: false,
        text: err instanceof Error ? err.message : "Failed to update model routing",
      });
    } finally {
      setRoutingBusyKey(null);
    }
  }

  return (
    <div style={{ maxWidth: 1320, margin: "0 auto", padding: "20px 24px 48px", display: "flex", flexDirection: "column", gap: 18 }}>
      {/* Header */}
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 12,
          flexWrap: "wrap",
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
          <button type="button" className="btn-back" onClick={onBack}>
            <Icon name="back" size={14} /> Back
          </button>
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <h1 style={{ margin: 0, fontSize: 20, fontWeight: 700, color: "var(--ink-deep)", letterSpacing: "-0.02em" }}>
                Admin Control Center
              </h1>
              <span className="pill pill-pfizer" style={{ fontSize: 11 }}>
                <Icon name="shield" size={11} /> Super User
              </span>
            </div>
            <p style={{ margin: "2px 0 0", fontSize: 13, color: "var(--steel)" }}>
              Manage approvals, user permissions, feature switches, skills, agents, and enabled models.
            </p>
          </div>
        </div>

        <button
          type="button"
          className="btn btn-secondary btn-sm"
          onClick={() => {
            void refreshOverview();
            void refreshUsers();
            onGlobalRefresh();
          }}
        >
          <Icon name="refresh" size={13} /> Refresh
        </button>
      </div>

      {/* KPI Strip */}
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(175px, 1fr))",
          gap: 10,
        }}
      >
        <button
          type="button"
          className="board-card"
          onClick={() => setTab("approvals")}
          style={{
            padding: "12px 14px",
            textAlign: "left",
            cursor: "pointer",
            borderColor: (overview?.pending_approvals ?? 0) > 0 ? "rgba(217, 119, 6, 0.45)" : undefined,
          }}
        >
          <div style={{ fontSize: 11.5, color: "var(--steel)", fontWeight: 600 }}>Pending Approvals</div>
          <div style={{ display: "flex", alignItems: "baseline", gap: 8, marginTop: 4 }}>
            <strong style={{ fontSize: 22, color: (overview?.pending_approvals ?? 0) > 0 ? "#b45309" : "var(--ink-deep)" }}>
              {overview?.pending_approvals ?? 0}
            </strong>
            <span style={{ fontSize: 11.5, color: "var(--steel)" }}>awaiting review</span>
          </div>
        </button>

        <button
          type="button"
          className="board-card"
          onClick={() => setTab("users")}
          style={{ padding: "12px 14px", textAlign: "left", cursor: "pointer" }}
        >
          <div style={{ fontSize: 11.5, color: "var(--steel)", fontWeight: 600 }}>Users &amp; Governance</div>
          <div style={{ display: "flex", alignItems: "baseline", gap: 8, marginTop: 4 }}>
            <strong style={{ fontSize: 22, color: "var(--ink-deep)" }}>{overview?.total_users ?? 0}</strong>
            <span style={{ fontSize: 11.5, color: "var(--steel)" }}>
              {overview?.admin_count ?? 0} Admin · {overview?.site_manager_count ?? 0} Site Mgr
            </span>
          </div>
        </button>

        <div className="board-card" style={{ padding: "12px 14px" }}>
          <div style={{ fontSize: 11.5, color: "var(--steel)", fontWeight: 600 }}>Teams &amp; Apps</div>
          <div style={{ display: "flex", alignItems: "baseline", gap: 8, marginTop: 4 }}>
            <strong style={{ fontSize: 22, color: "var(--ink-deep)" }}>
              {overview?.total_teams ?? 0} / {overview?.total_apps ?? 0}
            </strong>
            <span style={{ fontSize: 11.5, color: "var(--steel)" }}>approved</span>
          </div>
        </div>

        <button
          type="button"
          className="board-card"
          onClick={() => setTab("skills")}
          style={{ padding: "12px 14px", textAlign: "left", cursor: "pointer" }}
        >
          <div style={{ fontSize: 11.5, color: "var(--steel)", fontWeight: 600 }}>Skills &amp; Agents</div>
          <div style={{ display: "flex", alignItems: "baseline", gap: 8, marginTop: 4 }}>
            <strong style={{ fontSize: 22, color: "var(--ink-deep)" }}>
              {overview?.total_skills ?? 0} / {overview?.total_agents ?? 0}
            </strong>
            <span style={{ fontSize: 11.5, color: "var(--steel)" }}>packages · agents</span>
          </div>
        </button>

        <button
          type="button"
          className="board-card"
          onClick={() => setTab("models")}
          style={{ padding: "12px 14px", textAlign: "left", cursor: "pointer" }}
        >
          <div style={{ fontSize: 11.5, color: "var(--steel)", fontWeight: 600 }}>Active Models</div>
          <div style={{ display: "flex", alignItems: "baseline", gap: 8, marginTop: 4 }}>
            <strong style={{ fontSize: 22, color: "var(--ink-deep)" }}>
              {providers?.available_models.length ?? 0}
            </strong>
            <span style={{ fontSize: 11.5, color: "var(--steel)" }}>enabled</span>
          </div>
        </button>
      </div>

      {/* Main Layout: Sidebar Nav + Active Tab Content */}
      <div style={{ display: "grid", gridTemplateColumns: "230px minmax(0, 1fr)", gap: 18, alignItems: "start" }}>
        <nav
          className="board-card"
          style={{ padding: 8, display: "flex", flexDirection: "column", gap: 4, position: "sticky", top: 72 }}
        >
          {NAV_ITEMS.map((item) => {
            const active = tab === item.id;
            const badge = item.id === "approvals" ? overview?.pending_approvals ?? 0 : 0;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => setTab(item.id)}
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: 10,
                  padding: "10px 10px",
                  borderRadius: "var(--r-md)",
                  border: active ? "1px solid rgba(0, 0, 201, 0.22)" : "1px solid transparent",
                  background: active ? "rgba(0, 0, 201, 0.06)" : "transparent",
                  color: active ? "var(--pfizer)" : "var(--ink-deep)",
                  cursor: "pointer",
                  textAlign: "left",
                  width: "100%",
                }}
              >
                <span
                  style={{
                    width: 28,
                    height: 28,
                    borderRadius: 8,
                    display: "inline-flex",
                    alignItems: "center",
                    justifyContent: "center",
                    background: active ? "var(--pfizer)" : "var(--surface-soft)",
                    color: active ? "#fff" : "var(--slate)",
                    flexShrink: 0,
                  }}
                >
                  <Icon name={item.icon} size={14} />
                </span>
                <span style={{ minWidth: 0, flex: 1 }}>
                  <strong style={{ display: "block", fontSize: 13, lineHeight: 1.25 }}>{item.label}</strong>
                  <small style={{ display: "block", fontSize: 11, color: "var(--steel)", marginTop: 1 }}>
                    {item.desc}
                  </small>
                </span>
                {badge > 0 ? (
                  <span
                    className="pill pill-yellow"
                    style={{ fontSize: 10.5, fontWeight: 700, padding: "1px 7px", flexShrink: 0 }}
                  >
                    {badge}
                  </span>
                ) : null}
              </button>
            );
          })}
        </nav>

        <section className="board-card" style={{ padding: 20, minWidth: 0 }}>
          {tab === "approvals" ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
              <div>
                <h2 style={{ margin: 0, fontSize: 16, fontWeight: 700, color: "var(--ink-deep)" }}>
                  Approvals Queue
                </h2>
                <p style={{ margin: "2px 0 0", fontSize: 13, color: "var(--steel)" }}>
                  Approve or reject user requests to create teams, join teams, or onboard new applications.
                </p>
              </div>
              <ApprovalsPanel
                onDecision={() => {
                  void refreshOverview();
                  void refreshUsers();
                  onGlobalRefresh();
                }}
              />
            </div>
          ) : null}

          {tab === "users" ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12, flexWrap: "wrap" }}>
                <div>
                  <h2 style={{ margin: 0, fontSize: 16, fontWeight: 700, color: "var(--ink-deep)" }}>
                    User Management
                  </h2>
                  <p style={{ margin: "2px 0 0", fontSize: 13, color: "var(--steel)" }}>
                    Assign <strong>Admin</strong> (full platform control) or <strong>Site Manager</strong> (approve team &amp; app onboarding requests).
                  </p>
                </div>
                <input
                  className="input"
                  style={{ width: 250, height: 34, fontSize: 12.5 }}
                  value={userSearch}
                  onChange={(e) => setUserSearch(e.target.value)}
                  placeholder="Search by name, NTID, or email…"
                />
              </div>

              {userNotice ? (
                <div
                  className={`pill ${userNotice.ok ? "pill-success" : "pill-coral"}`}
                  style={{ borderRadius: "var(--r-md)", padding: "8px 12px", whiteSpace: "normal" }}
                >
                  {userNotice.text}
                </div>
              ) : null}

              <div className="data-table-wrap" style={{ border: "1px solid var(--hairline)", borderRadius: "var(--r-md)" }}>
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>User</th>
                      <th>NTID</th>
                      <th>Teams &amp; Roles</th>
                      <th>Delegated App Manager</th>
                      <th style={{ textAlign: "center" }}>Site Manager</th>
                      <th style={{ textAlign: "center" }}>Admin</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredUsers.map((u) => {
                      const busy = roleBusyId === u.id;
                      const isSelf = u.id === currentUser.id;
                      return (
                        <tr key={u.id}>
                          <td>
                            <div style={{ display: "flex", flexDirection: "column" }}>
                              <strong style={{ fontSize: 13, color: "var(--ink-deep)" }}>
                                {u.name} {isSelf ? <span style={{ fontSize: 11, color: "var(--steel)", fontWeight: 500 }}>(You)</span> : null}
                              </strong>
                              <span style={{ fontSize: 12, color: "var(--steel)" }}>{u.email}</span>
                            </div>
                          </td>
                          <td className="mono" style={{ fontSize: 12, color: "var(--slate)" }}>
                            {u.network_id || "—"}
                          </td>
                          <td>
                            {u.teams.length ? (
                              <div style={{ display: "flex", flexWrap: "wrap", gap: 4 }}>
                                {u.teams.map((t) => (
                                  <span
                                    key={`${u.id}-${t.team_id}`}
                                    className={`pill ${
                                      t.approval_status === "pending"
                                        ? "pill-yellow"
                                        : t.role === "lead"
                                          ? "pill-pfizer"
                                          : "pill-neutral"
                                    }`}
                                    style={{ fontSize: 11, padding: "2px 8px" }}
                                  >
                                    {t.team_name} · {t.role === "lead" ? "Lead" : "Member"}
                                    {t.approval_status === "pending" ? " (Pending)" : ""}
                                  </span>
                                ))}
                              </div>
                            ) : (
                              <span style={{ fontSize: 12, color: "var(--steel)" }}>No teams yet</span>
                            )}
                          </td>
                          <td>
                            {u.app_manager_for.length ? (
                              <div style={{ display: "flex", flexWrap: "wrap", gap: 4 }}>
                                {u.app_manager_for.map((a) => (
                                  <span key={`${u.id}-app-${a.app_id}`} className="pill pill-teal" style={{ fontSize: 11, padding: "2px 8px" }}>
                                    {a.app_name}
                                  </span>
                                ))}
                              </div>
                            ) : (
                              <span style={{ fontSize: 12, color: "var(--steel)" }}>—</span>
                            )}
                          </td>
                          <td style={{ textAlign: "center" }}>
                            <button
                              type="button"
                              className="pill-tab"
                              aria-pressed={u.is_site_manager}
                              disabled={busy}
                              onClick={() => void toggleUserRole(u, "is_site_manager")}
                              style={{ height: 28, padding: "0 10px", fontSize: 11.5, whiteSpace: "nowrap" }}
                            >
                              {u.is_site_manager ? "Site Manager" : "Off"}
                            </button>
                          </td>
                          <td style={{ textAlign: "center" }}>
                            <button
                              type="button"
                              className="pill-tab"
                              aria-pressed={u.is_admin}
                              disabled={busy}
                              onClick={() => void toggleUserRole(u, "is_admin")}
                              style={{ height: 28, padding: "0 10px", fontSize: 11.5, whiteSpace: "nowrap" }}
                            >
                              {u.is_admin ? "Admin" : "Off"}
                            </button>
                          </td>
                        </tr>
                      );
                    })}
                    {filteredUsers.length === 0 ? (
                      <tr>
                        <td colSpan={6} style={{ textAlign: "center", color: "var(--steel)", padding: 20 }}>
                          No users match your search.
                        </td>
                      </tr>
                    ) : null}
                  </tbody>
                </table>
              </div>
            </div>
          ) : null}

          {tab === "features" ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
              <div>
                <h2 style={{ margin: 0, fontSize: 16, fontWeight: 700, color: "var(--ink-deep)" }}>
                  Platform Feature Controls
                </h2>
                <p style={{ margin: "2px 0 0", fontSize: 13, color: "var(--steel)" }}>
                  Enable or disable capabilities across Optimus. Changes apply immediately for all users.
                </p>
              </div>

              {featureNotice ? (
                <div
                  className={`pill ${featureNotice.ok ? "pill-success" : "pill-coral"}`}
                  style={{ borderRadius: "var(--r-md)", padding: "8px 12px", whiteSpace: "normal" }}
                >
                  {featureNotice.text}
                </div>
              ) : null}

              {featureGroups.map(([category, list]) => (
                <div key={category} style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                  <div style={{ fontSize: 11, fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.06em", color: "var(--steel)" }}>
                    {category}
                  </div>
                  <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(300px, 1fr))", gap: 10 }}>
                    {list.map((flag) => {
                      const busy = featureBusyKey === flag.key;
                      return (
                        <div
                          key={flag.key}
                          style={{
                            border: `1px solid ${flag.enabled ? "rgba(0, 0, 201, 0.2)" : "var(--hairline)"}`,
                            background: flag.enabled ? "rgba(0, 0, 201, 0.025)" : "var(--surface-soft)",
                            borderRadius: "var(--r-md)",
                            padding: "12px 14px",
                            display: "flex",
                            alignItems: "flex-start",
                            justifyContent: "space-between",
                            gap: 12,
                          }}
                        >
                          <div style={{ minWidth: 0 }}>
                            <strong style={{ display: "block", fontSize: 13.5, color: "var(--ink-deep)" }}>
                              {flag.label}
                            </strong>
                            <p style={{ margin: "3px 0 0", fontSize: 12, color: "var(--steel)", lineHeight: 1.45 }}>
                              {flag.description}
                            </p>
                          </div>
                          <button
                            type="button"
                            className="pill-tab"
                            aria-pressed={flag.enabled}
                            disabled={busy}
                            onClick={() => void toggleFeature(flag)}
                            style={{ height: 28, padding: "0 10px", fontSize: 11.5, flexShrink: 0 }}
                          >
                            {busy ? "…" : flag.enabled ? "Enabled" : "Disabled"}
                          </button>
                        </div>
                      );
                    })}
                  </div>
                </div>
              ))}
            </div>
          ) : null}

          {tab === "guardrails" ? (
            <GuardrailsPanel models={providers?.available_models ?? []} />
          ) : null}

          {tab === "skills" ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
              <div>
                <h2 style={{ margin: 0, fontSize: 16, fontWeight: 700, color: "var(--ink-deep)" }}>
                  Skills Studio (Global · Team · App)
                </h2>
                <p style={{ margin: "2px 0 0", fontSize: 13, color: "var(--steel)" }}>
                  Author, upload, import, or toggle Global, Team-level, and App-level agent skill packages.
                </p>
              </div>
              <SkillStudioPanel
                models={providers?.available_models ?? []}
                agents={agents}
                onSkillsChanged={() => {
                  void refreshOverview();
                  onAgentsChanged();
                }}
              />
            </div>
          ) : null}

          {tab === "agents" ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
              <div>
                <h2 style={{ margin: 0, fontSize: 16, fontWeight: 700, color: "var(--ink-deep)" }}>
                  Agent Directory &amp; Builder
                </h2>
                <p style={{ margin: "2px 0 0", fontSize: 13, color: "var(--steel)" }}>
                  Create custom specialist agents, assign tools &amp; skills, or toggle inbuilt agents.
                </p>
              </div>
              <AgentsStudioPanel
                models={providers?.available_models ?? []}
                onAgentsChanged={() => {
                  void refreshOverview();
                  onAgentsChanged();
                }}
              />
            </div>
          ) : null}

          {tab === "models" ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
              <div>
                <h2 style={{ margin: 0, fontSize: 16, fontWeight: 700, color: "var(--ink-deep)" }}>
                  Models &amp; Providers
                </h2>
                <p style={{ margin: "2px 0 0", fontSize: 13, color: "var(--steel)" }}>
                  Configure automatic task routing (PDF, Infographics, Vision, Code) and enable or disable model providers across Optimus.
                </p>
              </div>

              {/* Smart Task & Document Model Routing (Admin-managed, hidden from end-user chat UI) */}
              <div
                style={{
                  border: "1px solid rgba(0, 0, 201, 0.16)",
                  background: "linear-gradient(180deg, rgba(0, 0, 201, 0.03) 0%, var(--surface-soft) 100%)",
                  borderRadius: "var(--r-lg)",
                  padding: "16px 18px",
                  display: "flex",
                  flexDirection: "column",
                  gap: 12,
                }}
              >
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10, flexWrap: "wrap" }}>
                  <div>
                    <strong style={{ display: "block", fontSize: 14, color: "var(--ink-deep)" }}>
                      Automatic Task &amp; Document Model Routing
                    </strong>
                    <span style={{ fontSize: 12, color: "var(--steel)" }}>
                      Prime automatically routes PDF uploads, animated dashboards, screenshots, and code tasks to the assigned model below (falling back safely to Platform Default if a provider is disabled).
                    </span>
                  </div>
                  <span className="pill pill-pfizer mono" style={{ fontSize: 11, padding: "2px 9px" }}>
                    Default: {providers?.default_model || routing?.default_model || "auto"}
                  </span>
                </div>

                {routingNotice ? (
                  <div
                    className={`pill ${routingNotice.ok ? "pill-success" : "pill-coral"}`}
                    style={{ borderRadius: "var(--r-md)", padding: "8px 12px", whiteSpace: "normal" }}
                  >
                    {routingNotice.text}
                  </div>
                ) : null}

                <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(360px, 1fr))", gap: 12 }}>
                  {(routing?.slots ?? []).map((slot) => {
                    const busy = routingBusyKey === slot.key;
                    const available = providers?.available_models ?? [];
                    const hasSelectedInList = !slot.model || available.some((m) => m.ref === slot.model);
                    return (
                      <div
                        key={slot.key}
                        style={{
                          background: "var(--canvas)",
                          border: `1px solid ${slot.model ? "rgba(0, 0, 201, 0.24)" : "var(--hairline)"}`,
                          borderRadius: "var(--r-md)",
                          padding: "14px 16px",
                          display: "flex",
                          flexDirection: "column",
                          gap: 9,
                        }}
                      >
                        <div>
                          <strong style={{ display: "block", fontSize: 13.5, color: "var(--ink-deep)" }}>
                            {slot.label}
                          </strong>
                          <p style={{ margin: "2px 0 0", fontSize: 12, color: "var(--steel)", lineHeight: 1.4 }}>
                            {slot.description}
                          </p>
                        </div>

                        <select
                          className="input"
                          aria-label={slot.label}
                          value={slot.model}
                          disabled={busy}
                          onChange={(e) => void updateRoute(slot.key, slot.label, e.target.value)}
                          style={{
                            height: 36,
                            fontSize: 12.5,
                            padding: "0 10px",
                            lineHeight: "34px",
                            whiteSpace: "nowrap",
                            overflow: "hidden",
                            textOverflow: "ellipsis",
                          }}
                        >
                          <option value="">Auto — Platform Default</option>
                          {!hasSelectedInList && slot.model ? (
                            <option value={slot.model}>{slot.model} (provider disabled — fallback)</option>
                          ) : null}
                          {available.map((m) => (
                            <option key={m.ref} value={m.ref}>
                              {m.label} ({m.ref})
                            </option>
                          ))}
                        </select>

                        <div style={{ fontSize: 11, color: "var(--slate)", lineHeight: 1.4 }}>
                          <strong>Recommended:</strong> {slot.recommended_cloud}
                          <br />
                          <span style={{ color: "var(--steel)" }}>Local: {slot.recommended_local}</span>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>

              <ProviderStudioPanel
                providers={providers}
                onSaved={(next) => {
                  onProvidersUpdated(next);
                  void refreshOverview();
                  void refreshRouting();
                }}
              />
            </div>
          ) : null}

          {tab === "audit" ? (
            <div className="admin-card">
              <div style={{ marginBottom: 14 }}>
                <h2 style={{ fontSize: 17, margin: 0, color: "var(--ink-deep)" }}>Platform-Wide Audit Log</h2>
                <p style={{ margin: "3px 0 0", fontSize: 12.5, color: "var(--slate)" }}>
                  Admin-exclusive trail across all Pfizer users, approvals, agent updates, model routing, and tool actions.
                </p>
              </div>
              <div className="data-table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th style={{ whiteSpace: "nowrap" }}>When</th>
                      <th style={{ whiteSpace: "nowrap" }}>User</th>
                      <th style={{ whiteSpace: "nowrap" }}>Action</th>
                      <th>Target</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(adminAudit ?? []).map((row) => (
                      <tr key={row.id}>
                        <td style={{ whiteSpace: "nowrap", fontSize: 12, color: "var(--steel)" }}>
                          {formatRelativeTime(row.created_at)}
                        </td>
                        <td style={{ fontWeight: 600 }}>{row.user}</td>
                        <td>
                          <span className="pill pill-neutral mono" style={{ fontSize: 10.5 }}>
                            {row.action}
                          </span>
                        </td>
                        <td className="mono" style={{ fontSize: 12 }}>
                          {row.target || "—"}
                        </td>
                      </tr>
                    ))}
                    {(adminAudit ?? []).length === 0 ? (
                      <tr>
                        <td colSpan={4} style={{ textAlign: "center", padding: 24, color: "var(--steel)" }}>
                          No audit entries recorded yet.
                        </td>
                      </tr>
                    ) : null}
                  </tbody>
                </table>
              </div>
            </div>
          ) : null}
        </section>
      </div>
    </div>
  );
}
