import { useEffect, useMemo, useState } from "react";
import useSWR from "swr";
import { apiGet, apiRequest, formatRelativeTime } from "../api";
import { Icon, type Glyph } from "../components/Icons";
import { SkillStudioPanel } from "../components/SkillStudioPanel";
import {
  ensureDesktopNotificationPermission,
  getNotificationStatus,
  type NotificationStatus,
} from "../lib/notifications";
import type { AgentCatalog, AgentDefinition, AuditItem, ModelOption, Team, User } from "../types";

type UserSettingsTab = "audit" | "teams" | "skills" | "agents";

export function UserSettingsView({
  user,
  teams,
  models,
  agents,
  initialTab,
  onBack,
  onManageTeam,
  onOpenAgentStudio,
  onAgentsChanged,
}: {
  user: User;
  teams: Team[];
  models: ModelOption[];
  agents: AgentDefinition[];
  initialTab?: UserSettingsTab;
  onBack: () => void;
  onManageTeam: (teamId: number) => void;
  onOpenAgentStudio?: (agentId?: number | null) => void;
  onAgentsChanged: () => void;
}) {
  const leadTeams = useMemo(
    () => teams.filter((t) => t.my_role === "lead" && t.approval_status === "approved"),
    [teams],
  );
  const isLeadOrAdmin = leadTeams.length > 0 || Boolean(user.is_admin);

  const [tab, setTab] = useState<UserSettingsTab>(initialTab ?? "audit");
  useEffect(() => {
    if (initialTab) setTab(initialTab);
  }, [initialTab]);
  const [auditScope, setAuditScope] = useState<"mine" | "team">(leadTeams.length > 0 ? "team" : "mine");
  const [notifStatus, setNotifStatus] = useState<NotificationStatus>(() => getNotificationStatus());

  // Custom Agent Builder state (Team Leads / creators)
  const [editingAgent, setEditingAgent] = useState<AgentDefinition | null>(null);
  const [agentName, setAgentName] = useState("");
  const [agentRole, setAgentRole] = useState("Custom Specialist Agent");
  const [agentDesc, setAgentDesc] = useState("");
  const [agentPrompt, setAgentPrompt] = useState("");
  const [agentTools, setAgentTools] = useState<string[]>([]);
  const [agentSkills, setAgentSkills] = useState<string[]>([]);
  const [agentVis, setAgentVis] = useState<"private" | "team" | "global">("private");
  const [agentTeamId, setAgentTeamId] = useState<number | "">(() => leadTeams[0]?.id ?? "");
  const [agentBusy, setAgentBusy] = useState(false);
  const [agentFeedback, setAgentFeedback] = useState<{ ok: boolean; text: string } | null>(null);

  const { data: auditRows, isLoading: loadingAudit, mutate: refreshAudit } = useSWR<AuditItem[]>(
    tab === "audit" ? `/api/audit?scope=${auditScope}&limit=100` : null,
    apiGet,
  );
  const { data: myAgents, mutate: refreshMyAgents } = useSWR<AgentDefinition[]>(
    tab === "agents" ? "/api/agents/mine" : null,
    apiGet,
  );
  const { data: catalog } = useSWR<AgentCatalog>(tab === "agents" ? "/api/agents/catalog" : null, apiGet);

  const navItems: { id: UserSettingsTab; label: string; icon: Glyph; desc: string; badge?: number }[] = [
    {
      id: "audit",
      label: "Audit Log",
      icon: "activity",
      desc: leadTeams.length > 0 ? "Your activity & led teams" : "Your personal activity trail",
    },
    ...(leadTeams.length > 0
      ? [
          {
            id: "teams" as const,
            label: "My Teams",
            icon: "team" as Glyph,
            desc: "Members, leads & app access",
            badge: leadTeams.length,
          },
        ]
      : []),
    ...(isLeadOrAdmin
      ? [
          {
            id: "skills" as const,
            label: "My Skills",
            icon: "book" as Glyph,
            desc: "Build & publish team skills",
          },
        ]
      : []),
    {
      id: "agents" as const,
      label: "My Custom Agents",
      icon: "star" as Glyph,
      desc: "Private, Team & Global agents",
      badge: myAgents?.length,
    },
  ];

  function resetAgentForm() {
    setEditingAgent(null);
    setAgentName("");
    setAgentRole("Custom Specialist Agent");
    setAgentDesc("");
    setAgentPrompt("");
    setAgentTools([]);
    setAgentSkills([]);
    setAgentVis("private");
    setAgentTeamId(leadTeams[0]?.id ?? "");
    setAgentFeedback(null);
  }

  function startEditAgent(a: AgentDefinition) {
    setEditingAgent(a);
    setAgentName(a.name);
    setAgentRole(a.role || "Custom Specialist Agent");
    setAgentDesc(a.description || "");
    setAgentPrompt(a.system_prompt || "");
    setAgentTools(a.tools || []);
    setAgentSkills(a.skills || []);
    setAgentVis((a.visibility as "private" | "team" | "global") || "private");
    setAgentTeamId(a.scope_team_id ?? leadTeams[0]?.id ?? "");
    setAgentFeedback(null);
  }

  async function saveCustomAgent() {
    if (!agentName.trim()) {
      setAgentFeedback({ ok: false, text: "Please enter an agent name." });
      return;
    }
    if (agentVis === "team" && !agentTeamId) {
      setAgentFeedback({ ok: false, text: "Select a team to share this agent with." });
      return;
    }
    setAgentBusy(true);
    setAgentFeedback(null);
    try {
      const payload = {
        name: agentName.trim(),
        role: agentRole.trim() || "Custom Specialist Agent",
        description: agentDesc.trim(),
        system_prompt: agentPrompt.trim(),
        tools: agentTools,
        skills: agentSkills,
        visibility: agentVis,
        scope_team_id: agentVis === "team" ? Number(agentTeamId) : null,
      };
      const saved = editingAgent
        ? await apiRequest<AgentDefinition>("PATCH", `/api/agents/${editingAgent.id}`, payload)
        : await apiRequest<AgentDefinition>("POST", "/api/agents", payload);
      await refreshMyAgents();
      onAgentsChanged();
      const pendingGlobal = saved.visibility === "global" && saved.approval_status === "pending";
      setAgentFeedback({
        ok: true,
        text: pendingGlobal
          ? `Saved "${saved.name}". Submitted to Admin Approvals Queue for Global publishing.`
          : `Saved custom agent "${saved.name}".`,
      });
      setEditingAgent(saved);
    } catch (err) {
      setAgentFeedback({
        ok: false,
        text: err instanceof Error ? err.message : "Failed to save custom agent",
      });
    } finally {
      setAgentBusy(false);
    }
  }

  async function deleteCustomAgent(a: AgentDefinition) {
    setAgentBusy(true);
    setAgentFeedback(null);
    try {
      await apiRequest("DELETE", `/api/agents/${a.id}`);
      await refreshMyAgents();
      onAgentsChanged();
      if (editingAgent?.id === a.id) resetAgentForm();
      setAgentFeedback({ ok: true, text: `Deleted custom agent "${a.name}".` });
    } catch (err) {
      setAgentFeedback({
        ok: false,
        text: err instanceof Error ? err.message : "Could not delete custom agent",
      });
    } finally {
      setAgentBusy(false);
    }
  }

  async function handleEnableNotifications() {
    const next = await ensureDesktopNotificationPermission(true);
    setNotifStatus(next);
  }

  function toggleTool(name: string) {
    setAgentTools((prev) => (prev.includes(name) ? prev.filter((x) => x !== name) : [...prev, name]));
  }

  function toggleSkill(id: string) {
    setAgentSkills((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  }

  return (
    <div className="screen-shell">
      {/* Screen Header */}
      <div className="screen-header">
        <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
          <button type="button" className="btn-back" onClick={onBack}>
            <Icon name="back" size={14} /> Back
          </button>
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              <h1 style={{ margin: 0, fontSize: 20, fontWeight: 700, color: "var(--ink-deep)", letterSpacing: "-0.02em" }}>
                User Settings
              </h1>
              {leadTeams.length > 0 ? (
                <span className="pill pill-teal" style={{ fontSize: 11 }}>
                  <Icon name="team" size={11} /> Team Lead
                </span>
              ) : (
                <span className="pill pill-neutral" style={{ fontSize: 11 }}>
                  Personal Workspace
                </span>
              )}
            </div>
            <p style={{ margin: "2px 0 0", fontSize: 13, color: "var(--steel)" }}>
              {leadTeams.length > 0
                ? `Personal & Team Lead workspace settings (${leadTeams.map((t) => t.name).join(", ")})`
                : "Your personal activity log, desktop notifications, and workspace preferences."}
            </p>
          </div>
        </div>

        <div style={{ display: "inline-flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          {notifStatus === "supported-granted" ? (
            <span className="pill pill-success" style={{ fontSize: 11.5, padding: "5px 10px" }}>
              <Icon name="bell" size={12} /> Desktop Alerts On
            </span>
          ) : notifStatus === "supported-denied" ? (
            <span
              className="pill pill-yellow"
              style={{ fontSize: 11.5, padding: "5px 10px" }}
              title="Notifications were blocked in browser settings. Re-enable in site permissions."
            >
              <Icon name="bell" size={12} /> Alerts Blocked
            </span>
          ) : notifStatus === "supported-default" ? (
            <button type="button" className="btn btn-primary btn-sm" onClick={() => void handleEnableNotifications()}>
              <Icon name="bell" size={13} /> Enable Desktop Alerts
            </button>
          ) : null}

          {tab === "audit" ? (
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => void refreshAudit()}>
              <Icon name="refresh" size={13} /> Refresh
            </button>
          ) : null}
        </div>
      </div>

      {/* Main 2-Column Layout matching Admin Control Center */}
      <div className="settings-screen-grid">
        <nav className="board-card settings-screen-nav" aria-label="User settings sections">
          {navItems.map((item) => {
            const active = tab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => setTab(item.id)}
                className={`settings-nav-item${active ? " is-active" : ""}`}
              >
                <span className={`settings-nav-icon${active ? " is-active" : ""}`}>
                  <Icon name={item.icon} size={14} />
                </span>
                <span style={{ flex: 1, minWidth: 0 }}>
                  <span style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 6 }}>
                    <strong style={{ fontSize: 13 }}>{item.label}</strong>
                    {typeof item.badge === "number" && item.badge > 0 ? (
                      <span className="pill pill-pfizer" style={{ fontSize: 10, padding: "1px 6px" }}>
                        {item.badge}
                      </span>
                    ) : null}
                  </span>
                  <small style={{ display: "block", fontSize: 11.5, color: "var(--steel)", marginTop: 1 }}>
                    {item.desc}
                  </small>
                </span>
              </button>
            );
          })}
        </nav>

        <section style={{ minWidth: 0 }}>
          {/* TAB 1: Audit Log */}
          {tab === "audit" ? (
            <div className="board-card" style={{ padding: 0, overflow: "hidden" }}>
              <div className="library-toolbar">
                <div>
                  <h2 style={{ fontSize: 16, margin: 0, color: "var(--ink-deep)" }}>
                    {auditScope === "team" ? "Team Activity & Audit Log" : "My Activity & Audit Log"}
                  </h2>
                  <p style={{ margin: "2px 0 0", fontSize: 12.5, color: "var(--steel)" }}>
                    {auditScope === "team"
                      ? "Showing activity for you and members of the teams you lead."
                      : "Showing your personal Optimus activity trail."}
                  </p>
                </div>

                {leadTeams.length > 0 ? (
                  <div className="pill-tabs" style={{ marginBottom: 0 }}>
                    <button
                      type="button"
                      className="pill-tab"
                      aria-pressed={auditScope === "mine"}
                      onClick={() => setAuditScope("mine")}
                    >
                      My Activity
                    </button>
                    <button
                      type="button"
                      className="pill-tab"
                      aria-pressed={auditScope === "team"}
                      onClick={() => setAuditScope("team")}
                    >
                      My Team(s)
                    </button>
                  </div>
                ) : null}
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
                    {loadingAudit ? (
                      <tr>
                        <td colSpan={4} style={{ textAlign: "center", padding: 32, color: "var(--steel)" }}>
                          <Icon name="loader" size={16} className="spin" /> Loading audit trail…
                        </td>
                      </tr>
                    ) : (auditRows ?? []).length === 0 ? (
                      <tr>
                        <td colSpan={4} style={{ textAlign: "center", padding: 32, color: "var(--steel)" }}>
                          No activity recorded yet.
                        </td>
                      </tr>
                    ) : (
                      (auditRows ?? []).map((row) => (
                        <tr key={row.id}>
                          <td style={{ whiteSpace: "nowrap", fontSize: 12.5, color: "var(--steel)" }}>
                            {formatRelativeTime(row.created_at)}
                          </td>
                          <td style={{ whiteSpace: "nowrap", fontWeight: 600, color: "var(--ink-deep)" }}>
                            {row.user}
                          </td>
                          <td style={{ whiteSpace: "nowrap" }}>
                            <span className="pill pill-neutral mono" style={{ fontSize: 11 }}>
                              {row.action}
                            </span>
                          </td>
                          <td className="mono" style={{ fontSize: 12.5, color: "var(--slate)" }}>
                            {row.target || "—"}
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          ) : null}

          {/* TAB 2: My Teams */}
          {tab === "teams" ? (
            <div className="board-card" style={{ padding: 20, display: "flex", flexDirection: "column", gap: 14 }}>
              <div>
                <h2 style={{ fontSize: 16, margin: 0, color: "var(--ink-deep)" }}>Teams You Lead</h2>
                <p style={{ margin: "2px 0 0", fontSize: 12.5, color: "var(--steel)" }}>
                  Manage team membership, assign co-leads, and delegate App Manager permissions.
                </p>
              </div>
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(290px, 1fr))", gap: 12 }}>
                {leadTeams.map((t) => (
                  <div
                    key={t.id}
                    className="board-card"
                    style={{
                      padding: 16,
                      display: "flex",
                      flexDirection: "column",
                      justifyContent: "space-between",
                      gap: 12,
                      background: "var(--surface)",
                    }}
                  >
                    <div>
                      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
                        <strong style={{ fontSize: 15, color: "var(--ink-deep)" }}>{t.name}</strong>
                        <span className="pill pill-teal" style={{ fontSize: 10.5 }}>
                          Lead
                        </span>
                      </div>
                      <p style={{ fontSize: 12.5, color: "var(--slate)", margin: "6px 0 0", lineHeight: 1.45 }}>
                        {t.description || "Support team"}
                      </p>
                      <div style={{ display: "flex", gap: 8, marginTop: 10, flexWrap: "wrap" }}>
                        <span className="pill pill-neutral" style={{ fontSize: 11 }}>
                          {t.member_count} members
                        </span>
                        <span className="pill pill-pfizer" style={{ fontSize: 11 }}>
                          {t.app_count} applications
                        </span>
                      </div>
                    </div>
                    <div>
                      <button
                        type="button"
                        className="btn btn-primary btn-sm"
                        onClick={() => onManageTeam(t.id)}
                      >
                        <Icon name="team" size={13} /> Manage Team &amp; Members
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          ) : null}

          {/* TAB 3: My Skills */}
          {tab === "skills" ? (
            <div className="board-card" style={{ padding: 20 }}>
              <SkillStudioPanel models={models} agents={agents} />
            </div>
          ) : null}

          {/* TAB 4: My Custom Agents */}
          {tab === "agents" ? (
            <div className="board-card" style={{ padding: 20 }}>
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12, flexWrap: "wrap", marginBottom: 16 }}>
                <div>
                  <h2 style={{ fontSize: 16, margin: 0, color: "var(--ink-deep)" }}>My Custom Agents</h2>
                  <p style={{ margin: "2px 0 0", fontSize: 12.5, color: "var(--steel)" }}>
                    Build specialist agents visually in Agent Studio or edit them below.
                  </p>
                </div>
                {onOpenAgentStudio ? (
                  <button
                    type="button"
                    className="btn btn-primary btn-sm"
                    onClick={() => onOpenAgentStudio(editingAgent?.id ?? null)}
                  >
                    <Icon name="sparkle" size={13} /> Open in Canvas Studio
                  </button>
                ) : null}
              </div>

              <div className="settings-agents-grid">
                <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                  <button type="button" className="btn btn-primary btn-sm" onClick={resetAgentForm}>
                    <Icon name="plus" size={13} /> New Custom Agent
                  </button>
                  <div style={{ display: "flex", flexDirection: "column", gap: 6, maxHeight: 520, overflowY: "auto" }}>
                    {(myAgents ?? []).map((a) => (
                      <button
                        key={a.id}
                        type="button"
                        className="mini-app-row"
                        style={{
                          borderColor: editingAgent?.id === a.id ? "var(--pfizer)" : undefined,
                          background: editingAgent?.id === a.id ? "var(--pfizer-tint)" : undefined,
                        }}
                        onClick={() => startEditAgent(a)}
                      >
                        <div style={{ minWidth: 0 }}>
                          <strong
                            style={{
                              display: "block",
                              fontSize: 13,
                              overflow: "hidden",
                              textOverflow: "ellipsis",
                              whiteSpace: "nowrap",
                            }}
                          >
                            {a.name}
                          </strong>
                          <div style={{ display: "flex", gap: 4, flexWrap: "wrap", marginTop: 4 }}>
                            <span
                              className={`pill ${
                                a.visibility === "global"
                                  ? a.approval_status === "approved"
                                    ? "pill-success"
                                    : a.approval_status === "rejected"
                                      ? "pill-coral"
                                      : "pill-yellow"
                                  : a.visibility === "team"
                                    ? "pill-teal"
                                    : "pill-neutral"
                              }`}
                              style={{ fontSize: 10, padding: "1px 6px" }}
                            >
                              {a.visibility === "global"
                                ? a.approval_status === "approved"
                                  ? "Global · Approved"
                                  : a.approval_status === "rejected"
                                    ? "Global · Rejected"
                                    : "Global · Pending Admin"
                                : a.visibility === "team"
                                  ? "Team"
                                  : "Private"}
                            </span>
                          </div>
                        </div>
                      </button>
                    ))}
                    {(myAgents ?? []).length === 0 ? (
                      <p style={{ fontSize: 12.5, color: "var(--steel)", padding: 10 }}>
                        No custom agents created yet. Create one for yourself, your team, or submit it for Global Admin approval.
                      </p>
                    ) : null}
                  </div>
                </div>

                <div
                  className="board-card"
                  style={{ padding: 18, display: "flex", flexDirection: "column", gap: 12, background: "var(--surface)" }}
                >
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
                    <strong style={{ fontSize: 14.5, color: "var(--ink-deep)" }}>
                      {editingAgent ? `Edit Agent: ${editingAgent.name}` : "Create Custom Agent"}
                    </strong>
                    {editingAgent ? (
                      <button
                        type="button"
                        className="btn btn-danger btn-sm"
                        disabled={agentBusy}
                        onClick={() => void deleteCustomAgent(editingAgent)}
                      >
                        Delete
                      </button>
                    ) : null}
                  </div>

                  {agentFeedback ? (
                    <div
                      className={`pill ${agentFeedback.ok ? "pill-success" : "pill-coral"}`}
                      style={{ borderRadius: "var(--r-md)", padding: "8px 12px", fontSize: 12.5 }}
                    >
                      {agentFeedback.text}
                    </div>
                  ) : null}

                  <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))", gap: 10 }}>
                    <label className="field">
                      Agent Name
                      <input
                        className="input"
                        value={agentName}
                        onChange={(e) => setAgentName(e.target.value)}
                        placeholder="e.g. Clinical Release Auditor"
                      />
                    </label>
                    <label className="field">
                      Role
                      <input
                        className="input"
                        value={agentRole}
                        onChange={(e) => setAgentRole(e.target.value)}
                        placeholder="e.g. GxP Change Reviewer"
                      />
                    </label>
                  </div>

                  <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))", gap: 10 }}>
                    <label className="field">
                      Visibility Scope
                      <select
                        className="select"
                        value={agentVis}
                        onChange={(e) => setAgentVis(e.target.value as "private" | "team" | "global")}
                      >
                        <option value="private">Private (Only Me)</option>
                        <option value="team">Team (My Team Members)</option>
                        <option value="global">Global (All Users — Requires Admin Approval)</option>
                      </select>
                    </label>

                    {agentVis === "team" ? (
                      <label className="field">
                        Target Team
                        <select
                          className="select"
                          value={agentTeamId}
                          onChange={(e) => setAgentTeamId(e.target.value ? Number(e.target.value) : "")}
                        >
                          <option value="">Select team…</option>
                          {leadTeams.map((t) => (
                            <option key={t.id} value={t.id}>
                              {t.name}
                            </option>
                          ))}
                        </select>
                      </label>
                    ) : null}
                  </div>

                  {agentVis === "global" && !user.is_admin ? (
                    <div
                      className="pill pill-yellow"
                      style={{ borderRadius: "var(--r-md)", padding: "8px 12px", fontSize: 12 }}
                    >
                      <Icon name="shield" size={13} /> Making a custom agent Global creates a request in the Admin Approvals Queue. It becomes visible to everyone once an Admin approves it.
                    </div>
                  ) : null}

                  <label className="field">
                    Description
                    <input
                      className="input"
                      value={agentDesc}
                      onChange={(e) => setAgentDesc(e.target.value)}
                      placeholder="What does this agent specialize in?"
                    />
                  </label>

                  <label className="field">
                    System Instructions
                    <textarea
                      className="input"
                      rows={4}
                      value={agentPrompt}
                      onChange={(e) => setAgentPrompt(e.target.value)}
                      placeholder="Define the agent's expertise, guardrails, and output style…"
                    />
                  </label>

                  {catalog ? (
                    <>
                      <div>
                        <div style={{ fontSize: 12, fontWeight: 600, color: "var(--ink-deep)", marginBottom: 6 }}>
                          Allowed Tools ({agentTools.length} selected)
                        </div>
                        <div style={{ display: "flex", flexWrap: "wrap", gap: 6, maxHeight: 120, overflowY: "auto" }}>
                          {catalog.tools.map((t) => {
                            const on = agentTools.includes(t.name);
                            return (
                              <button
                                key={t.name}
                                type="button"
                                className={`pill ${on ? "pill-pfizer" : "pill-neutral"}`}
                                style={{ cursor: "pointer", fontSize: 11 }}
                                onClick={() => toggleTool(t.name)}
                                title={t.description}
                              >
                                {t.name}
                              </button>
                            );
                          })}
                        </div>
                      </div>

                      <div>
                        <div style={{ fontSize: 12, fontWeight: 600, color: "var(--ink-deep)", marginBottom: 6 }}>
                          Attached Skills ({agentSkills.length} selected)
                        </div>
                        <div style={{ display: "flex", flexWrap: "wrap", gap: 6, maxHeight: 100, overflowY: "auto" }}>
                          {catalog.skills.map((s) => {
                            const on = agentSkills.includes(s.id);
                            return (
                              <button
                                key={s.id}
                                type="button"
                                className={`pill ${on ? "pill-teal" : "pill-neutral"}`}
                                style={{ cursor: "pointer", fontSize: 11 }}
                                onClick={() => toggleSkill(s.id)}
                                title={s.description}
                              >
                                {s.name}
                              </button>
                            );
                          })}
                        </div>
                      </div>
                    </>
                  ) : null}

                  <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, marginTop: 4 }}>
                    <button type="button" className="btn btn-secondary btn-sm" onClick={resetAgentForm}>
                      Reset
                    </button>
                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      disabled={agentBusy}
                      onClick={() => void saveCustomAgent()}
                    >
                      {agentBusy
                        ? "Saving…"
                        : agentVis === "global" && !user.is_admin
                          ? "Save & Request Admin Approval"
                          : "Save Custom Agent"}
                    </button>
                  </div>
                </div>
              </div>
            </div>
          ) : null}
        </section>
      </div>
    </div>
  );
}
