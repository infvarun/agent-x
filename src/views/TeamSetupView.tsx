import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import useSWR from "swr";
import { apiGet, apiRequest } from "../api";
import type { Team, TeamApp, User } from "../types";
import { Icon } from "../components/Icons";
import {
  celebrationPause,
  Collapse,
  OnboardingStepper,
  staggerStyle,
  SuccessCelebration,
} from "../components/OnboardingMotion";

export function TeamSetupView({
  teams,
  mascot,
  mode,
  onModeChange,
  initialTeamId,
  currentUser,
  onBack,
  onJoinedOrCreated,
  onTeamsChanged,
  onAddApp,
}: {
  teams: Team[];
  mascot: ReactNode;
  mode: "onboard" | "manage";
  onModeChange: (mode: "onboard" | "manage") => void;
  initialTeamId?: number | null;
  currentUser: User;
  onBack: () => void;
  onJoinedOrCreated: (team: Team) => Promise<void>;
  onTeamsChanged: (selectTeamId?: number) => Promise<void>;
  onAddApp: (team: Team) => void;
}) {
  const screen = mode;
  const setScreen = onModeChange;
  const [branch, setBranch] = useState<"create" | "join" | null>(null);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [query, setQuery] = useState("");
  const [selectedJoin, setSelectedJoin] = useState<Team | null>(null);

  // Team roster management state
  const [selectedTeamId, setSelectedTeamId] = useState<number | null>(initialTeamId ?? teams[0]?.id ?? null);
  const [addUserEmail, setAddUserEmail] = useState("");
  const [addRole, setAddRole] = useState<"member" | "lead">("member");
  const [leadCn, setLeadCn] = useState("");
  const [memberCn, setMemberCn] = useState("");
  const [cnSaved, setCnSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState<{ title: string; subtitle: string } | null>(null);

  const { data: directoryUsers } = useSWR<User[]>(screen === "manage" ? "/api/users" : null, apiGet);

  // Page 3: Real-time uniqueness check for Create team
  const trimmedName = name.trim();
  const isDuplicate =
    Boolean(trimmedName) &&
    teams.some((t) => t.name.toLowerCase() === trimmedName.toLowerCase());

  // Page 3: Live suggestions for Join existing team (only approved teams user hasn't joined or requested)
  const joinSuggestions = teams.filter(
    (t) =>
      t.my_role === null &&
      !t.my_approval_status &&
      (t.approval_status ?? "approved") === "approved" &&
      t.name.toLowerCase().includes(query.trim().toLowerCase()),
  );

  const selectedTeam = teams.find((t) => t.id === selectedTeamId) ?? null;
  const isLead =
    Boolean(currentUser.is_admin) ||
    (selectedTeam?.my_role === "lead" &&
      (selectedTeam?.approval_status ?? "approved") === "approved" &&
      (selectedTeam?.my_approval_status ?? "approved") === "approved");
  const canOnboardApp = Boolean(selectedTeam?.can_onboard_app);
  const memberIds = new Set((selectedTeam?.members ?? []).map((m) => m.id));
  const addableUsers = (directoryUsers ?? []).filter((u) => !memberIds.has(u.id));

  const { data: selectedTeamApps, mutate: refreshSelectedTeamApps } = useSWR<TeamApp[]>(
    screen === "manage" && selectedTeam ? `/api/teams/${selectedTeam.id}/apps` : null,
    apiGet,
  );
  const approvedTeamApps = (selectedTeamApps ?? []).filter(
    (a) => (a.approval_status ?? "approved") === "approved",
  );
  const delegatableMembers = (selectedTeam?.members ?? []).filter(
    (m) => m.role === "member" && (m.approval_status ?? "approved") === "approved" && !m.is_admin,
  );
  const [delegateBusy, setDelegateBusy] = useState<string | null>(null);

  async function handleToggleAppManager(app: TeamApp, userId: number, currentlyAssigned: boolean) {
    const key = `${app.id}-${userId}`;
    setDelegateBusy(key);
    setError("");
    try {
      if (currentlyAssigned) {
        await apiRequest("DELETE", `/api/apps/${app.id}/managers/${userId}`);
      } else {
        await apiRequest("POST", `/api/apps/${app.id}/managers`, { user_id: userId });
      }
      await Promise.all([refreshSelectedTeamApps(), onTeamsChanged(selectedTeam?.id)]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not update App Manager delegation");
    } finally {
      setDelegateBusy(null);
    }
  }

  useEffect(() => {
    setLeadCn(selectedTeam?.lead_cn_group ?? "");
    setMemberCn(selectedTeam?.member_cn_group ?? "");
    setCnSaved(false);
  }, [selectedTeam?.id, selectedTeam?.lead_cn_group, selectedTeam?.member_cn_group]);

  async function handleSaveCnGroups(e: FormEvent) {
    e.preventDefault();
    if (!selectedTeam) return;
    setBusy(true);
    setError("");
    setCnSaved(false);
    try {
      await apiRequest("PATCH", `/api/teams/${selectedTeam.id}`, {
        lead_cn_group: leadCn.trim(),
        member_cn_group: memberCn.trim(),
      });
      await onTeamsChanged(selectedTeam.id);
      setCnSaved(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save AD CN group mapping");
    } finally {
      setBusy(false);
    }
  }

  async function handleCreate(e: FormEvent) {
    e.preventDefault();
    if (!trimmedName || isDuplicate) return;
    setBusy(true);
    setError("");
    try {
      const created = await apiRequest<Team>("POST", "/api/teams", {
        name: trimmedName,
        description: description.trim(),
      });
      const isPending = created.approval_status === "pending";
      setSuccess({
        title: isPending ? `Request submitted for ${created.name}` : `${created.name} is ready`,
        subtitle: isPending
          ? `Awaiting Site Manager or Admin approval. Once approved, you'll be Team Lead and can onboard applications.`
          : `You're the Team Lead, ${currentUser.name.split(" ")[0]}. Next, link your first application.`,
      });
      await celebrationPause();
      await onJoinedOrCreated(created);
    } catch (err) {
      setSuccess(null);
      setError(err instanceof Error ? err.message : "Could not create team");
    } finally {
      setBusy(false);
    }
  }

  async function handleJoin() {
    if (!selectedJoin) return;
    setBusy(true);
    setError("");
    try {
      const joined = await apiRequest<Team>("POST", `/api/teams/${selectedJoin.id}/join`);
      const isPending = joined.my_approval_status === "pending";
      const leads = joined.leads.map((l) => l.name).join(", ");
      setSuccess({
        title: isPending ? `Join request sent to ${joined.name}` : `Welcome to ${joined.name}`,
        subtitle: isPending
          ? "Awaiting Site Manager or Admin approval. You'll receive Team Member access once approved."
          : leads
            ? `You've joined as a member · Team lead${joined.leads.length > 1 ? "s" : ""}: ${leads}`
            : "You've joined as a member.",
      });
      await celebrationPause();
      await onJoinedOrCreated(joined);
    } catch (err) {
      setSuccess(null);
      setError(err instanceof Error ? err.message : "Could not join team");
    } finally {
      setBusy(false);
    }
  }

  async function handleAddMember(e: FormEvent) {
    e.preventDefault();
    if (!selectedTeam || !addUserEmail) return;
    setBusy(true);
    setError("");
    try {
      await apiRequest("POST", `/api/teams/${selectedTeam.id}/members`, {
        email: addUserEmail,
        role: addRole,
      });
      setAddUserEmail("");
      await onTeamsChanged(selectedTeam.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not add member");
    } finally {
      setBusy(false);
    }
  }

  async function handleToggleRole(userId: number, currentRole: "lead" | "member") {
    if (!selectedTeam) return;
    setBusy(true);
    setError("");
    try {
      await apiRequest("PATCH", `/api/teams/${selectedTeam.id}/members/${userId}`, {
        role: currentRole === "lead" ? "member" : "lead",
      });
      await onTeamsChanged(selectedTeam.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not update role");
    } finally {
      setBusy(false);
    }
  }

  async function handleRemoveMember(userId: number) {
    if (!selectedTeam) return;
    setBusy(true);
    setError("");
    try {
      await apiRequest("DELETE", `/api/teams/${selectedTeam.id}/members/${userId}`);
      await onTeamsChanged(selectedTeam.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not remove member");
    } finally {
      setBusy(false);
    }
  }

  async function handleLeave(team: Team) {
    setBusy(true);
    setError("");
    try {
      await apiRequest("DELETE", `/api/teams/${team.id}/leave`);
      await onTeamsChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not leave team");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="setup-page">
      <div className="onboard-toolbar" style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: 12 }}>
        <button type="button" className="btn btn-ghost" onClick={onBack}>
          <Icon name="back" size={16} /> Back
        </button>
        <div className="pill-tabs">
          <button
            type="button"
            className="pill-tab"
            aria-pressed={screen === "onboard"}
            onClick={() => setScreen("onboard")}
          >
            <Icon name="sparkle" size={14} /> Onboarding Canvas
          </button>
          <button
            type="button"
            className="pill-tab"
            aria-pressed={screen === "manage"}
            onClick={() => setScreen("manage")}
          >
            <Icon name="team" size={14} /> Manage Leads &amp; Members
          </button>
        </div>
      </div>

      <div className="onboard-hero" key={`hero-${screen}`}>
        {screen === "onboard" ? <OnboardingStepper step={0} /> : null}
        <div>
          <div className="eyebrow">
            <span className="eyebrow-dot" /> WORKSPACE SETUP / 01 · TEAM ONBOARDING
          </div>
          <h1 style={{ fontSize: 28, fontWeight: 700, marginTop: 4 }}>
            {screen === "onboard" ? "Set up your support team" : "Manage team leads & members"}
          </h1>
        </div>
        <p style={{ color: "var(--slate)", marginTop: 4 }}>
          {screen === "onboard"
            ? "Create a new support team (uniqueness checked live) or join an existing team from the Pfizer directory."
            : "Every team has one or more Leads and any number of team members."}
        </p>
      </div>

      {error ? (
        <div
          key={error}
          className="pill pill-coral anim-shake"
          role="alert"
          style={{ borderRadius: "var(--r-md)", padding: "10px 14px", width: "fit-content" }}
        >
          <Icon name="alert" size={15} /> {error}
        </div>
      ) : null}

      <div className="setup-canvas dot-canvas">
        {success ? <SuccessCelebration title={success.title} subtitle={success.subtitle} /> : null}
        {screen === "onboard" ? (
          /* Page 3 — Exact Canvas Flowchart UI with Mascot flying into root card */
          <div className="flow-tree">
            <div className="flow-root-card">
              {mascot}
              <div style={{ display: "flex", flexDirection: "column", gap: 3 }}>
                <div className="eyebrow" style={{ fontSize: 10.5 }}>
                  PRIME · TEAM ONBOARDING
                </div>
                <strong className="onboard-reveal-text" style={{ fontSize: 18, color: "var(--cobalt-deep)", lineHeight: 1.2 }}>
                  Let’s get you in a team…
                </strong>
              </div>
            </div>

            <div className="flow-stem" />

            <div className={`flow-branches${branch ? " has-active" : ""}`}>
              {/* Left Branch: Create a new team */}
              <div className={`flow-branch${branch === "create" ? " is-active" : ""}`}>
                <button
                  type="button"
                  className="flow-choice-node"
                  aria-pressed={branch === "create"}
                  aria-expanded={branch === "create"}
                  onClick={() => {
                    setBranch((prev) => (prev === "create" ? null : "create"));
                    setError("");
                  }}
                >
                  <span style={{ display: "flex", alignItems: "center", gap: 10 }}>
                    <span className="tile-icon" style={{ width: 34, height: 34 }}>
                      <Icon name="plus" size={16} />
                    </span>
                    <span>
                      <strong style={{ display: "block", fontSize: 15, color: "var(--cobalt-deep)" }}>
                        Create a new team
                      </strong>
                      <small style={{ fontSize: 12, color: "var(--steel)" }}>Start a new support workspace</small>
                    </span>
                  </span>
                  <span
                    key={branch === "create" ? "on" : "off"}
                    className={`pill anim-pop ${branch === "create" ? "pill-coral" : "pill-pfizer"}`}
                  >
                    {branch === "create" ? <Icon name="check" size={12} /> : null} OK
                  </span>
                </button>

                <Collapse open={branch === "create"}>
                  <div className="flow-stem" />
                  <form className="flow-child-card" onSubmit={handleCreate}>
                    <label className="field">
                      <span className="field-label-row">
                        <span>Enter team name</span>
                        {trimmedName ? (
                          <span
                            key={isDuplicate ? "dup" : "ok"}
                            className={`pill ${isDuplicate ? "pill-coral anim-shake" : "pill-pfizer anim-pop"}`}
                            style={{ fontSize: 11, padding: "2px 8px" }}
                          >
                            {isDuplicate ? "Already exists" : "Unique ✓"}
                          </span>
                        ) : (
                          <span className="field-hint">Checked for uniqueness</span>
                        )}
                      </span>
                      <input
                        className="input"
                        maxLength={60}
                        value={name}
                        onChange={(e) => setName(e.target.value)}
                        placeholder="e.g. Oncology Digital Support"
                        required
                      />
                    </label>
                    <label className="field">
                      Description <span className="field-hint">(optional)</span>
                      <input
                        className="input"
                        value={description}
                        onChange={(e) => setDescription(e.target.value)}
                        placeholder="Supported platforms or business domain"
                      />
                    </label>
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
                      <small style={{ fontSize: 11.5, color: "var(--steel)" }}>
                        Lead: {currentUser.name}
                      </small>
                      <button
                        type="submit"
                        className={`btn btn-primary btn-sm${trimmedName && !isDuplicate ? " btn-ready" : ""}`}
                        disabled={busy || !trimmedName || isDuplicate}
                      >
                        {busy ? (
                          <>
                            <Icon name="loader" size={14} className="spin" /> Creating…
                          </>
                        ) : (
                          <>
                            Create <Icon name="arrow" size={14} />
                          </>
                        )}
                      </button>
                    </div>
                  </form>
                </Collapse>
              </div>

              {/* Right Branch: Join existing team */}
              <div className={`flow-branch${branch === "join" ? " is-active" : ""}`}>
                <button
                  type="button"
                  className="flow-choice-node"
                  aria-pressed={branch === "join"}
                  aria-expanded={branch === "join"}
                  onClick={() => {
                    setBranch((prev) => (prev === "join" ? null : "join"));
                    setError("");
                  }}
                >
                  <span style={{ display: "flex", alignItems: "center", gap: 10 }}>
                    <span className="tile-icon" style={{ width: 34, height: 34 }}>
                      <Icon name="team" size={16} />
                    </span>
                    <span>
                      <strong style={{ display: "block", fontSize: 15, color: "var(--cobalt-deep)" }}>
                        Join existing team
                      </strong>
                      <small style={{ fontSize: 12, color: "var(--steel)" }}>Search Pfizer team directory</small>
                    </span>
                  </span>
                  <span
                    key={branch === "join" ? "on" : "off"}
                    className={`pill anim-pop ${branch === "join" ? "pill-coral" : "pill-pfizer"}`}
                  >
                    {branch === "join" ? <Icon name="check" size={12} /> : null} OK
                  </span>
                </button>

                <Collapse open={branch === "join"}>
                  <div className="flow-stem" />
                  <div className="flow-child-card">
                    <label className="field">
                      Search
                      <div className="search-pill" style={{ width: "100%" }}>
                        <Icon name="search" size={15} />
                        <input
                          value={query}
                          onChange={(e) => {
                            setQuery(e.target.value);
                            setSelectedJoin(null);
                          }}
                          placeholder="Start typing team name…"
                        />
                      </div>
                    </label>

                    <div style={{ display: "flex", flexDirection: "column", gap: 6, maxHeight: 200, overflowY: "auto", padding: "2px 6px 2px 2px" }}>
                      {joinSuggestions.map((t, idx) => {
                        const picked = selectedJoin?.id === t.id;
                        return (
                          <button
                            key={t.id}
                            type="button"
                            className={`mini-app-row stagger-item${picked ? " is-picked" : ""}`}
                            style={staggerStyle(idx, {
                              borderColor: picked ? "var(--pfizer)" : undefined,
                              background: picked ? "var(--pfizer-tint)" : undefined,
                            })}
                            onClick={() => setSelectedJoin(t)}
                          >
                            <div>
                              <strong style={{ display: "block" }}>{t.name}</strong>
                              <small style={{ fontSize: 11.5, color: "var(--steel)" }}>
                                Leads: {t.leads.map((l) => l.name).join(", ")} · {t.member_count} members
                              </small>
                            </div>
                            {picked ? (
                              <span className="anim-pop" style={{ color: "var(--pfizer)" }}>
                                <Icon name="check" size={15} />
                              </span>
                            ) : null}
                          </button>
                        );
                      })}
                      {joinSuggestions.length === 0 ? (
                        <p className="stagger-item" style={{ fontSize: 12.5, color: "var(--steel)", padding: 8 }}>
                          No matching teams available to join.
                        </p>
                      ) : null}
                    </div>

                    <div style={{ display: "flex", justifyContent: "flex-end" }}>
                      <button
                        type="button"
                        className={`btn btn-primary btn-sm${selectedJoin ? " btn-ready" : ""}`}
                        disabled={busy || !selectedJoin}
                        onClick={handleJoin}
                      >
                        {busy ? (
                          <>
                            <Icon name="loader" size={14} className="spin" /> Joining…
                          </>
                        ) : (
                          <>
                            Join <Icon name="arrow" size={14} />
                          </>
                        )}
                      </button>
                    </div>
                  </div>
                </Collapse>
              </div>
            </div>
          </div>
        ) : (
          /* Team Roster Management (Leads & Members RBAC) */
          <div className="tab-panel-enter" style={{ display: "grid", gridTemplateColumns: "280px minmax(0, 1fr)", gap: 20, alignItems: "start" }}>
            <div className="board-card" style={{ padding: 12, display: "flex", flexDirection: "column", gap: 6 }}>
              <div style={{ fontSize: 11.5, fontWeight: 700, textTransform: "uppercase", color: "var(--steel)", padding: "4px 8px" }}>
                Directory ({teams.length})
              </div>
              {teams.map((t, idx) => (
                <button
                  key={t.id}
                  type="button"
                  className="mini-app-row stagger-item"
                  style={staggerStyle(idx, {
                    borderColor: selectedTeam?.id === t.id ? "var(--cobalt)" : undefined,
                    background: selectedTeam?.id === t.id ? "var(--cobalt-tint-strong)" : undefined,
                  })}
                  onClick={() => setSelectedTeamId(t.id)}
                >
                  <div>
                    <strong style={{ display: "block" }}>{t.name}</strong>
                    <small style={{ fontSize: 11.5, color: "var(--steel)" }}>
                      {t.member_count} members · {t.app_count} apps
                    </small>
                  </div>
                  {t.approval_status === "pending" || t.my_approval_status === "pending" ? (
                    <span className="pill pill-yellow" style={{ fontSize: 10 }}>
                      Pending
                    </span>
                  ) : t.my_role ? (
                    <span className={`pill ${t.my_role === "lead" ? "pill-pfizer" : "pill-neutral"}`} style={{ fontSize: 10.5 }}>
                      {t.my_role === "lead" ? "Lead" : "Member"}
                    </span>
                  ) : null}
                </button>
              ))}
            </div>

            {selectedTeam ? (
              <div key={selectedTeam.id} className="board-card roster-panel" style={{ padding: 22, display: "flex", flexDirection: "column", gap: 18 }}>
                <div style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", gap: 12, flexWrap: "wrap" }}>
                  <div>
                    <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                      <h2 style={{ fontSize: 20, fontWeight: 700 }}>{selectedTeam.name}</h2>
                      {selectedTeam.approval_status === "pending" ? (
                        <span className="pill pill-yellow" style={{ fontSize: 11 }}>
                          Pending Site Manager / Admin Approval
                        </span>
                      ) : selectedTeam.my_approval_status === "pending" ? (
                        <span className="pill pill-yellow" style={{ fontSize: 11 }}>
                          Membership Pending Approval
                        </span>
                      ) : null}
                    </div>
                    <p style={{ fontSize: 13.5, color: "var(--slate)", marginTop: 2 }}>{selectedTeam.description}</p>
                  </div>
                  <div style={{ display: "flex", gap: 8 }}>
                    {canOnboardApp ? (
                      <button type="button" className="btn btn-primary btn-sm" onClick={() => onAddApp(selectedTeam)}>
                        <Icon name="plus" size={14} /> Add App
                      </button>
                    ) : null}
                    {selectedTeam.my_role === null && (selectedTeam.approval_status ?? "approved") === "approved" ? (
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        disabled={busy}
                        onClick={async () => {
                          setBusy(true);
                          setError("");
                          try {
                            const joined = await apiRequest<Team>("POST", `/api/teams/${selectedTeam.id}/join`);
                            await onJoinedOrCreated(joined);
                          } catch (err) {
                            setError(err instanceof Error ? err.message : "Could not request to join team");
                          } finally {
                            setBusy(false);
                          }
                        }}
                      >
                        Request to join
                      </button>
                    ) : selectedTeam.my_role !== null ? (
                      <button type="button" className="btn btn-secondary btn-sm" disabled={busy} onClick={() => handleLeave(selectedTeam)}>
                        Leave team
                      </button>
                    ) : null}
                  </div>
                </div>

                {/* PingFederate / AD CN Group RBAC Mapping */}
                <form
                  onSubmit={handleSaveCnGroups}
                  style={{
                    display: "flex",
                    flexDirection: "column",
                    gap: 10,
                    padding: 14,
                    borderRadius: "var(--r-lg)",
                    border: "1px solid var(--hairline)",
                    background: "var(--surface-soft)",
                  }}
                >
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
                    <span style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 12.5, fontWeight: 700, color: "var(--ink-deep)" }}>
                      <Icon name="shield" size={14} /> PingFederate OAuth 2.0 · AD CN Group RBAC Mapping
                    </span>
                    {cnSaved ? (
                      <span className="pill pill-success anim-pop" style={{ fontSize: 11 }}>
                        <Icon name="check" size={11} /> Saved
                      </span>
                    ) : null}
                  </div>
                  <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 10, alignItems: "end" }}>
                    <label className="field">
                      Lead CN Group
                      <input
                        className="input mono"
                        style={{ fontSize: 12.5 }}
                        value={leadCn}
                        disabled={!isLead || busy}
                        onChange={(e) => {
                          setLeadCn(e.target.value);
                          setCnSaved(false);
                        }}
                        placeholder="e.g. PFZ-OPT-DPE-LEAD"
                      />
                    </label>
                    <label className="field">
                      Member CN Group
                      <input
                        className="input mono"
                        style={{ fontSize: 12.5 }}
                        value={memberCn}
                        disabled={!isLead || busy}
                        onChange={(e) => {
                          setMemberCn(e.target.value);
                          setCnSaved(false);
                        }}
                        placeholder="e.g. PFZ-OPT-DPE-MEMBER"
                      />
                    </label>
                    {isLead ? (
                      <button type="submit" className="btn btn-secondary btn-sm" style={{ height: 38 }} disabled={busy}>
                        Save CN Mapping
                      </button>
                    ) : null}
                  </div>
                  <small style={{ fontSize: 11.5, color: "var(--steel)" }}>
                    Users signing in via PingFederate OAuth 2.0 with matching AD <code className="mono">CN=…</code> groups automatically receive Lead or Member access.
                  </small>
                </form>

                {isLead && addableUsers.length > 0 ? (
                  <form
                    onSubmit={handleAddMember}
                    style={{
                      display: "flex",
                      alignItems: "flex-end",
                      gap: 10,
                      flexWrap: "wrap",
                      padding: 14,
                      borderRadius: "var(--r-lg)",
                      background: "var(--cobalt-tint)",
                    }}
                  >
                    <label className="field" style={{ flex: 1, minWidth: 220 }}>
                      Add engineer to team
                      <select
                        className="select"
                        value={addUserEmail}
                        onChange={(e) => setAddUserEmail(e.target.value)}
                      >
                        <option value="">Select user from Pfizer directory…</option>
                        {addableUsers.map((u) => (
                          <option key={u.id} value={u.email}>
                            {u.name} ({u.network_id || u.email})
                          </option>
                        ))}
                      </select>
                    </label>
                    <label className="field" style={{ width: 130 }}>
                      Role
                      <select
                        className="select"
                        value={addRole}
                        onChange={(e) => setAddRole(e.target.value as "member" | "lead")}
                      >
                        <option value="member">Member</option>
                        <option value="lead">Lead</option>
                      </select>
                    </label>
                    <button type="submit" className="btn btn-primary" disabled={busy || !addUserEmail}>
                      <Icon name="plus" size={14} /> Add
                    </button>
                  </form>
                ) : null}

                <div className="data-table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Member</th>
                        <th>Team Role</th>
                        <th>App Manager Access</th>
                        {isLead ? <th>Actions</th> : null}
                      </tr>
                    </thead>
                    <tbody>
                      {selectedTeam.members.map((m, idx) => {
                        const isPendingMem = m.approval_status === "pending";
                        const managedNames = approvedTeamApps
                          .filter((a) => (m.managed_app_ids ?? []).includes(a.id))
                          .map((a) => a.name);
                        return (
                          <tr key={m.id} className="stagger-item" style={staggerStyle(idx, { ["--stagger-base" as string]: "120ms" })}>
                            <td>
                              <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                                <span style={{ fontWeight: 600, color: "var(--cobalt-deep)" }}>{m.name}</span>
                                {m.network_id ? (
                                  <span className="pill pill-neutral mono" style={{ fontSize: 10.5, padding: "1px 6px" }}>
                                    {m.network_id}
                                  </span>
                                ) : null}
                                {m.is_admin ? (
                                  <span className="pill pill-pfizer" style={{ fontSize: 10, padding: "1px 6px" }}>
                                    Admin
                                  </span>
                                ) : null}
                                {m.is_site_manager ? (
                                  <span className="pill pill-teal" style={{ fontSize: 10, padding: "1px 6px" }}>
                                    Site Manager
                                  </span>
                                ) : null}
                              </div>
                              <div style={{ fontSize: 12, color: "var(--steel)" }}>{m.email}</div>
                            </td>
                            <td>
                              <div style={{ display: "flex", alignItems: "center", gap: 5, flexWrap: "wrap" }}>
                                <span className={`pill ${m.role === "lead" ? "pill-pfizer" : "pill-neutral"}`}>
                                  {m.role === "lead" ? "Lead" : "Member"}
                                </span>
                                {isPendingMem ? (
                                  <span className="pill pill-yellow" style={{ fontSize: 10.5 }}>
                                    Pending Approval
                                  </span>
                                ) : null}
                              </div>
                            </td>
                            <td>
                              {isPendingMem ? (
                                <span style={{ fontSize: 12, color: "var(--steel)" }}>Awaiting approval</span>
                              ) : m.role === "lead" || m.is_admin ? (
                                <span className="pill pill-pfizer" style={{ fontSize: 11 }}>
                                  Default (All team apps)
                                </span>
                              ) : managedNames.length > 0 ? (
                                <div style={{ display: "flex", flexWrap: "wrap", gap: 4 }}>
                                  {managedNames.map((appName) => (
                                    <span key={appName} className="pill pill-teal" style={{ fontSize: 11 }}>
                                      {appName}
                                    </span>
                                  ))}
                                </div>
                              ) : (
                                <span style={{ fontSize: 12, color: "var(--steel)" }}>Command Center only</span>
                              )}
                            </td>
                            {isLead ? (
                              <td>
                                <div style={{ display: "flex", gap: 6 }}>
                                  {!isPendingMem ? (
                                    <button
                                      type="button"
                                      className="btn btn-secondary btn-sm"
                                      disabled={busy}
                                      onClick={() => handleToggleRole(m.id, m.role)}
                                    >
                                      {m.role === "lead" ? "Make member" : "Promote to lead"}
                                    </button>
                                  ) : null}
                                  <button
                                    type="button"
                                    className="btn-icon"
                                    disabled={busy}
                                    title="Remove from team"
                                    aria-label={`Remove ${m.name}`}
                                    onClick={() => handleRemoveMember(m.id)}
                                  >
                                    <Icon name="trash" size={14} />
                                  </button>
                                </div>
                              </td>
                            ) : null}
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>

                {/* Per-App App Manager Delegation (Team Lead / Admin only) */}
                {isLead && approvedTeamApps.length > 0 ? (
                  <div
                    style={{
                      display: "flex",
                      flexDirection: "column",
                      gap: 12,
                      padding: 16,
                      borderRadius: "var(--r-lg)",
                      border: "1px solid var(--hairline)",
                      background: "var(--surface-soft)",
                    }}
                  >
                    <div>
                      <div style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 13.5, fontWeight: 700, color: "var(--ink-deep)" }}>
                        <Icon name="sliders" size={14} /> App Manager Delegation (Per Application)
                      </div>
                      <p style={{ margin: "3px 0 0", fontSize: 12, color: "var(--steel)" }}>
                        Leads have App Manager access by default. Delegate specific Team Members to configure individual applications below.
                      </p>
                    </div>

                    {delegatableMembers.length === 0 ? (
                      <p style={{ margin: 0, fontSize: 12.5, color: "var(--steel)" }}>
                        Add approved Team Members to this team to delegate per-app configuration access.
                      </p>
                    ) : (
                      <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                        {approvedTeamApps.map((app) => {
                          const assignedIds = new Set((app.app_managers ?? []).map((am) => am.user_id));
                          return (
                            <div
                              key={app.id}
                              style={{
                                display: "flex",
                                alignItems: "center",
                                justifyContent: "space-between",
                                gap: 12,
                                flexWrap: "wrap",
                                padding: "10px 12px",
                                borderRadius: "var(--r-md)",
                                background: "var(--canvas)",
                                border: "1px solid var(--hairline)",
                              }}
                            >
                              <div style={{ minWidth: 160 }}>
                                <strong style={{ display: "block", fontSize: 13, color: "var(--ink-deep)" }}>
                                  {app.name}
                                </strong>
                                <small className="mono" style={{ fontSize: 11, color: "var(--steel)" }}>
                                  {app.number}
                                </small>
                              </div>
                              <div style={{ display: "flex", flexWrap: "wrap", gap: 6, alignItems: "center" }}>
                                {delegatableMembers.map((mem) => {
                                  const assigned = assignedIds.has(mem.id);
                                  const isBusy = delegateBusy === `${app.id}-${mem.id}`;
                                  return (
                                    <button
                                      key={mem.id}
                                      type="button"
                                      className="pill-tab"
                                      aria-pressed={assigned}
                                      disabled={isBusy}
                                      onClick={() => void handleToggleAppManager(app, mem.id, assigned)}
                                      style={{
                                        height: 28,
                                        padding: "0 10px",
                                        fontSize: 11.5,
                                        gap: 5,
                                      }}
                                      title={
                                        assigned
                                          ? `Revoke App Manager from ${mem.name} on ${app.name}`
                                          : `Delegate App Manager to ${mem.name} on ${app.name}`
                                      }
                                    >
                                      {assigned ? <Icon name="check" size={11} /> : <Icon name="plus" size={11} />}
                                      {mem.name}
                                    </button>
                                  );
                                })}
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>
                ) : null}
              </div>
            ) : null}
          </div>
        )}
      </div>
    </main>
  );
}
