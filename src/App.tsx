import { lazy, Suspense, useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import useSWR, { SWRConfig, useSWRConfig } from "swr";
import { apiGet, getToken, setToken } from "./api";
import { clearStoredIdToken, getStoredIdToken } from "./oauth";
import type {
  AgentDefinition,
  AppPulseItem,
  ApprovalsResponse,
  AuthConfig,
  CopilotMode,
  ProvidersPayload,
  ReasoningEffort,
  Team,
  TeamApp,
  UsageStats,
  User,
} from "./types";
import { AppRail } from "./components/AppRail";
import { ApprovalsPanel } from "./components/ApprovalsPanel";
import { Icon, Mascot } from "./components/Icons";
import { Modal } from "./components/Modal";
import { AdminDashboardView, type AdminTab } from "./views/AdminDashboardView";
import { AppSetupView } from "./views/AppSetupView";
import { HomeView } from "./views/HomeView";
import { LibraryView } from "./views/LibraryView";
import { LoginView } from "./views/LoginView";
import { TeamSetupView } from "./views/TeamSetupView";
import { UserSettingsView } from "./views/UserSettingsView";
import { WorkspaceView } from "./views/WorkspaceView";
import { emitComposerInsert, onOpenSkillHelp } from "./lib/skillBus";
import { dismissMascotStatus, getMascotSignal, subscribeMascot, type MascotBubble } from "./lib/mascotBus";

const AppConfigView = lazy(() => import("./views/AppConfigView"));
const AgentStudioView = lazy(() => import("./views/AgentStudioView"));
const SkillHelpModal = lazy(() => import("./components/SkillHelpModal"));

type View =
  | "home"
  | "teams"
  | "add-app"
  | "configure"
  | "workspace"
  | "admin"
  | "approvals"
  | "library"
  | "settings"
  | "agent-studio";

function initials(name: string) {
  return name
    .split(/\s+/)
    .slice(0, 2)
    .map((p) => p[0])
    .join("")
    .toUpperCase();
}

/* Page 7 — Team Dropdown Modal: first 4 apps as cards + Search + Next/Previous + [Configure] & [Go] */
function TeamAppModal({
  activeTeam,
  teams,
  apps,
  onSelectTeam,
  onConfigure,
  onGo,
  onAddApp,
  onManageTeam,
  onClose,
}: {
  activeTeam: Team;
  teams: Team[];
  apps: TeamApp[];
  onSelectTeam: (id: number) => void;
  onConfigure: (app: TeamApp) => void;
  onGo: (app: TeamApp) => void;
  onAddApp: () => void;
  onManageTeam: () => void;
  onClose: () => void;
}) {
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(0);

  const filtered = apps.filter((a) =>
    `${a.name} ${a.number} ${a.kind}`.toLowerCase().includes(query.trim().toLowerCase()),
  );
  const pageCount = Math.max(1, Math.ceil(filtered.length / 4));
  const safePage = Math.min(page, pageCount - 1);
  const pageItems = filtered.slice(safePage * 4, safePage * 4 + 4);

  return (
    <Modal
      title={`${activeTeam.name} · Applications`}
      subtitle="Select Go to open the agentic workspace or Configure to edit Staging/Production connections."
      onClose={onClose}
      wide
    >
      <div style={{ display: "flex", gap: 12, alignItems: "flex-end", flexWrap: "wrap" }}>
        <label className="field" style={{ flex: 1, minWidth: 200 }}>
          Support Team
          <select
            className="select"
            value={activeTeam.id}
            onChange={(e) => {
              onSelectTeam(Number(e.target.value));
              setPage(0);
            }}
          >
            {teams.map((t) => (
              <option key={t.id} value={t.id}>
                {t.name} ({t.app_count} apps)
              </option>
            ))}
          </select>
        </label>
        <label className="search-pill" style={{ flex: 1, minWidth: 220, height: 42 }}>
          <Icon name="search" size={15} />
          <input
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setPage(0);
            }}
            placeholder="Search app name or CI-ID…"
          />
        </label>
      </div>

      <div className="picker-grid-2x2">
        {pageItems.map((a) => {
          const isPending = a.approval_status === "pending";
          const canConfig = !isPending && a.can_configure !== false;
          const canGo = !isPending && a.configured && a.can_access_workspace !== false;
          return (
            <article key={a.id} className="team-card" style={{ padding: 16 }}>
              <div style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", gap: 8 }}>
                <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                  <span className="tile-icon" style={{ width: 34, height: 34 }}>
                    <Icon name="app" size={16} />
                  </span>
                  <div>
                    <strong style={{ display: "block", fontSize: 15, color: "var(--cobalt-deep)" }}>{a.name}</strong>
                    <small className="mono" style={{ color: "var(--steel)" }}>
                      {a.number} · {a.kind}
                    </small>
                  </div>
                </div>
                <span className={`pill ${isPending ? "pill-yellow" : a.configured ? "pill-pfizer" : "pill-yellow"}`}>
                  {isPending ? "Pending Approval" : a.configured ? "Ready" : "Needs setup"}
                </span>
              </div>
              <div style={{ display: "flex", alignItems: "center", justifyContent: "flex-end", gap: 8, marginTop: 8 }}>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  disabled={!canConfig}
                  title={
                    isPending
                      ? "Waiting for Site Manager or Admin approval"
                      : !canConfig
                        ? "Only Team Leads or delegated App Managers can configure this app"
                        : "Configure environments, connectors, skills & agents"
                  }
                  onClick={() => onConfigure(a)}
                >
                  {!canConfig ? <Icon name="lock" size={12} /> : null} Configure
                </button>
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  disabled={!canGo}
                  title={isPending ? "Waiting for Site Manager or Admin approval" : undefined}
                  onClick={() => onGo(a)}
                >
                  Go <Icon name="arrow" size={13} />
                </button>
              </div>
            </article>
          );
        })}
        {pageItems.length === 0 ? (
          <div style={{ gridColumn: "1 / -1", padding: 24, textAlign: "center", color: "var(--slate)" }}>
            {apps.length === 0
              ? `No applications onboarded to ${activeTeam.name} yet.`
              : "No applications match your search."}
          </div>
        ) : null}
      </div>

      <div className="picker-pagination">
        <div style={{ display: "flex", gap: 8 }}>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            disabled={safePage === 0}
            onClick={() => setPage((p) => Math.max(0, p - 1))}
          >
            Previous
          </button>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            disabled={safePage >= pageCount - 1}
            onClick={() => setPage((p) => Math.min(pageCount - 1, p + 1))}
          >
            Next <Icon name="arrow" size={13} />
          </button>
        </div>
        <span style={{ fontSize: 12.5, color: "var(--steel)" }}>
          Page {safePage + 1} of {pageCount} ({filtered.length} apps)
        </span>
        <div style={{ display: "flex", gap: 8 }}>
          <button type="button" className="btn btn-ghost" onClick={onManageTeam}>
            <Icon name="team" size={14} /> Manage team
          </button>
          {activeTeam.can_onboard_app ? (
            <button type="button" className="btn btn-secondary btn-sm" onClick={onAddApp}>
              <Icon name="plus" size={14} /> Add App
            </button>
          ) : null}
        </div>
      </div>
    </Modal>
  );
}

/* Page 1 — Usage dialog triggered from AK avatar dropdown */
function UsageModal({ onClose }: { onClose: () => void }) {
  const { data: stats } = useSWR<UsageStats>("/api/usage", apiGet);
  return (
    <Modal
      title="Usage & Activity"
      subtitle="Live operational usage across your persistent Optimus workspace."
      onClose={onClose}
    >
      <div className="picker-grid-2x2">
        <div className="kpi-card kpi-pfizer">
          <small>Conversations</small>
          <strong>{stats?.conversations ?? 0}</strong>
          <span>Saved sessions</span>
        </div>
        <div className="kpi-card kpi-pfizer">
          <small>Copilot Responses</small>
          <strong>{stats?.responses ?? 0}</strong>
          <span>Model turns completed</span>
        </div>
        <div className="kpi-card kpi-yellow">
          <small>Tool Executions</small>
          <strong>{stats?.tool_calls ?? 0}</strong>
          <span>ServiceNow &amp; Dynatrace calls</span>
        </div>
        <div className="kpi-card kpi-coral">
          <small>Approved Writes</small>
          <strong>{stats?.approved_writes ?? 0}</strong>
          <span>Human-approved ITSM actions</span>
        </div>
      </div>
      <p style={{ fontSize: 13, color: "var(--slate)" }}>
        You belong to <strong>{stats?.teams ?? 0}</strong> support team(s) covering{" "}
        <strong>{stats?.configured_apps ?? 0}</strong> application(s).
      </p>
    </Modal>
  );
}

function OptimusShell() {
  const { mutate: clearAllSwr } = useSWRConfig();
  const [hasToken, setHasToken] = useState<boolean>(() => Boolean(getToken()));
  const [view, setView] = useState<View>("home");
  const [returnView, setReturnView] = useState<"home" | "workspace" | "agent-studio">("home");
  const [pendingBanner, setPendingBanner] = useState<string>("");
  const [teamId, setTeamId] = useState<number | null>(null);
  const [appId, setAppId] = useState<number | null>(null);
  const [teamViewMode, setTeamViewMode] = useState<"onboard" | "manage">("onboard");
  const [manageTeamId, setManageTeamId] = useState<number | null>(null);
  const [mutedCallout, setMutedCallout] = useState<string>("");
  const [model, setModel] = useState<string>("auto");
  const [effort, setEffort] = useState<ReasoningEffort>("auto");
  const [mode, setMode] = useState<CopilotMode>("Agent");
  const [mascotBubble, setMascotBubble] = useState<MascotBubble | null>(() => getMascotSignal().bubble);
  const [agentSlug, setAgentSlug] = useState<string>("prime");
  const [studioAgentId, setStudioAgentId] = useState<number | null>(null);
  const [settingsInitialTab, setSettingsInitialTab] = useState<"audit" | "teams" | "skills" | "agents">("audit");
  const [workspaceChatActive, setWorkspaceChatActive] = useState<boolean>(false);
  const [adminInitialTab, setAdminInitialTab] = useState<AdminTab>("approvals");
  const [usageOpen, setUsageOpen] = useState(false);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);
  const [alertsOpen, setAlertsOpen] = useState(false);
  const [mascotMenuOpen, setMascotMenuOpen] = useState(false);
  const [helpOpen, setHelpOpen] = useState(false);
  const [helpInitialCmd, setHelpInitialCmd] = useState<string | undefined>(undefined);

  // Page 3 & 4 — Real FLIP Animation refs for Flying Mascot + Team/App arrival!
  const shellRef = useRef<HTMLDivElement>(null);
  const mascotRef = useRef<HTMLSpanElement>(null);
  const mascotMenuRef = useRef<HTMLDivElement>(null);
  const mascotPos = useRef<DOMRect | undefined>(undefined);
  const arrivingContext = useRef<"team" | "app" | undefined>(undefined);

  const { data: authConfig } = useSWR<AuthConfig>("/api/auth/config", apiGet);
  const { data: user, error: userErr, mutate: mutateUser } = useSWR<User>(
    hasToken ? "/api/auth/me" : null,
    apiGet,
    { shouldRetryOnError: false },
  );

  const authed = Boolean(hasToken && user && !userErr);
  const { data: teams, mutate: mutateTeams } = useSWR<Team[]>(authed ? "/api/teams" : null, apiGet);
  const { data: providers, mutate: mutateProviders } = useSWR<ProvidersPayload>(
    authed ? "/api/providers" : null,
    apiGet,
  );
  const { data: agents, mutate: mutateAgents } = useSWR<AgentDefinition[]>(
    authed ? "/api/agents" : null,
    apiGet,
  );
  const canReviewApprovals = Boolean(user?.is_admin || user?.is_site_manager);
  const { data: pendingApprovals, mutate: mutatePendingApprovals } = useSWR<ApprovalsResponse>(
    authed && canReviewApprovals ? "/api/approvals?status=pending" : null,
    apiGet,
  );
  const pendingApprovalCount = pendingApprovals?.pending_count ?? 0;

  const allTeams = teams ?? [];
  const myTeams = allTeams.filter((t) => t.my_role !== null || t.my_approval_status === "pending");
  const approvedMyTeams = myTeams.filter(
    (t) => (t.approval_status ?? "approved") === "approved" && (t.my_approval_status ?? "approved") === "approved",
  );
  const activeTeam =
    (teamId ? allTeams.find((t) => t.id === teamId) : null) ?? approvedMyTeams[0] ?? myTeams[0] ?? null;
  const canOnboardAnyApp = Boolean(
    activeTeam?.can_onboard_app || approvedMyTeams.some((t) => t.can_onboard_app),
  );

  const { data: teamApps, mutate: mutateTeamApps } = useSWR<TeamApp[]>(
    authed && activeTeam ? `/api/teams/${activeTeam.id}/apps` : null,
    apiGet,
  );
  const { data: myApps, mutate: mutateMyApps } = useSWR<TeamApp[]>(
    authed ? "/api/my-apps" : null,
    apiGet,
  );
  const isFirstComerUser = Boolean(user && user.has_approved_team === false && !user.is_admin);
  const { data: appPulse } = useSWR<AppPulseItem[]>(
    authed && !isFirstComerUser ? "/api/my-apps/pulse" : null,
    apiGet,
    { refreshInterval: 60000, revalidateOnFocus: true },
  );
  const pulseItems = appPulse ?? [];
  const totalOpenProblems = pulseItems.reduce((acc, p) => acc + p.open_problems, 0);
  const totalOpenIncidents = pulseItems.reduce((acc, p) => acc + p.open_incidents, 0);
  const alertApps = pulseItems.filter(
    (p) => p.configured && p.approval_status === "approved" && (p.open_problems > 0 || p.open_incidents > 0),
  );
  const bellBadgeCount = totalOpenProblems > 0 ? totalOpenProblems : totalOpenIncidents;

  const onboardedApps = myApps ?? [];
  const activeApp =
    onboardedApps.find((a) => a.id === appId) ?? (teamApps ?? []).find((a) => a.id === appId) ?? null;

  // Mascot flies from topbar into canvas (Team/App onboarding) OR into Command Center idle empty state,
  // and flies smoothly back up to the top navbar as soon as the user sends a message in Command Center!
  const mascotInCanvas = (view === "teams" && teamViewMode === "onboard") || view === "add-app";
  const mascotInWorkspaceIdle = view === "workspace" && !workspaceChatActive;
  const mascotInTopbar = !mascotInCanvas && !mascotInWorkspaceIdle;

  useLayoutEffect(() => {
    const mark = mascotRef.current;
    if (!mark) {
      if (!authed) mascotPos.current = undefined;
      return;
    }
    const active = mark.getBoundingClientRect();
    const previous = mascotPos.current;
    mascotPos.current = active;
    const arrival = arrivingContext.current;
    arrivingContext.current = undefined;
    if (!previous || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;

    const dx = previous.x + (previous.width - active.width) / 2 - active.x;
    const dy = previous.y + (previous.height - active.height) / 2 - active.y;
    if (Math.abs(dx) + Math.abs(dy) < 5) return;

    const midX = dx * 0.48;
    const midY = dy * 0.48 - 28;
    const tilt = dy < 0 ? -7 : 7;
    const mascotAnim = mark.animate(
      [
        {
          transform: `translate(${dx}px, ${dy}px) scale(0.92) rotate(0deg)`,
          filter: "drop-shadow(0 12px 22px rgba(0, 0, 201, 0.24))",
        },
        {
          transform: `translate(${midX}px, ${midY}px) scale(1.18) rotate(${tilt}deg)`,
          offset: 0.48,
          filter: "drop-shadow(0 20px 30px rgba(0, 0, 201, 0.34))",
        },
        {
          transform: "translate(0, 2px) scale(0.96) rotate(0deg)",
          offset: 0.86,
          filter: "drop-shadow(0 4px 10px rgba(0, 0, 201, 0.18))",
        },
        {
          transform: "translate(0, 0) scale(1) rotate(0deg)",
          filter: "drop-shadow(0 2px 6px rgba(0, 0, 201, 0.14))",
        },
      ],
      { duration: 680, easing: "cubic-bezier(0.22, 1, 0.36, 1)" },
    );

    const target = arrival && shellRef.current?.querySelector(`[data-arrival="${arrival}"]`);
    const targetRect = target ? target.getBoundingClientRect() : undefined;
    const contextAnim =
      target && targetRect?.width
        ? target.animate(
            [
              {
                opacity: 0,
                transform: `translate(${previous.x - targetRect.x}px, ${previous.y - targetRect.y}px) scale(0.72)`,
              },
              {
                opacity: 1,
                transform: "translate(0, 0) scale(1.08)",
                offset: 0.78,
              },
              { opacity: 1, transform: "translate(0, 0) scale(1)" },
            ],
            { delay: 90, duration: 560, easing: "cubic-bezier(0.22, 1, 0.36, 1)", fill: "backwards" },
          )
        : undefined;

    return () => {
      mascotAnim.cancel();
      contextAnim?.cancel();
    };
  }, [authed, mascotInCanvas, mascotInWorkspaceIdle, view]);

  useEffect(() => {
    if (!providers) return;
    if (model && model !== "auto" && !providers.available_models.some((m) => m.ref === model)) {
      setModel("auto");
    }
  }, [model, providers]);

  useEffect(() => {
    if (userErr) {
      setToken(null);
      setHasToken(false);
    }
  }, [userErr]);

  useEffect(() => {
    if (!mascotInTopbar) setMascotMenuOpen(false);
  }, [mascotInTopbar]);

  // Keep non-Prime agent selection strictly scoped to App Command Center
  useEffect(() => {
    if (view !== "workspace" && agentSlug !== "prime") {
      setAgentSlug("prime");
    }
  }, [view, agentSlug]);

  useEffect(() => {
    if (!mascotMenuOpen) return;
    function onPointerDown(e: MouseEvent) {
      if (mascotMenuRef.current && !mascotMenuRef.current.contains(e.target as Node)) {
        setMascotMenuOpen(false);
      }
    }
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") setMascotMenuOpen(false);
    }
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [mascotMenuOpen]);

  useEffect(
    () =>
      onOpenSkillHelp((cmd) => {
        setHelpInitialCmd(cmd);
        setHelpOpen(true);
      }),
    [],
  );

  useEffect(
    () =>
      subscribeMascot((sig) => {
        setMascotBubble(sig.bubble);
      }),
    [],
  );

  const handleSignOut = useCallback(() => {
    const idToken = getStoredIdToken();
    const logoutUrl = authConfig?.oauth_logout_url;
    clearStoredIdToken();
    setToken(null);
    setHasToken(false);
    setProfileOpen(false);
    setAlertsOpen(false);
    setMascotMenuOpen(false);
    setPickerOpen(false);
    setUsageOpen(false);
    setHelpOpen(false);
    setView("home");
    setTeamId(null);
    setAppId(null);
    setMutedCallout("");
    setPendingBanner("");
    // Purge all user-scoped SWR cache entries so switching users never flashes stale RBAC state
    void clearAllSwr((key) => key !== "/api/auth/config" && key !== "/api/auth/users", undefined, {
      revalidate: false,
    });
    void mutateUser(undefined, false);
    if (idToken && logoutUrl) {
      const params = new URLSearchParams({
        id_token_hint: idToken,
        post_logout_redirect_uri: `${window.location.origin}/`,
      });
      window.location.assign(`${logoutUrl}?${params.toString()}`);
    }
  }, [authConfig?.oauth_logout_url, clearAllSwr, mutateUser]);

  if (!authed || !user) {
    return (
      <LoginView
        authConfig={authConfig}
        onSignedIn={(signedInUser) => {
          setView("home");
          setTeamId(null);
          setAppId(null);
          setPendingBanner("");
          setHasToken(true);
          void mutateUser(signedInUser, false);
          void clearAllSwr(
            (key) => key !== "/api/auth/config" && key !== "/api/auth/users" && key !== "/api/auth/me",
            undefined,
            { revalidate: true },
          );
        }}
      />
    );
  }

  const defaultProviderId = (providers?.default_model ?? "").split("/")[0] || "";
  const availableModels = [...(providers?.available_models ?? [])].sort((a, b) => {
    if (a.provider_id === defaultProviderId && b.provider_id !== defaultProviderId) return -1;
    if (b.provider_id === defaultProviderId && a.provider_id !== defaultProviderId) return 1;
    return 0;
  });

  // Auto-onboarding prompt only appears when user has 0 teams OR (is Lead/Admin with 0 apps)
  const hasAnyTeam = myTeams.length > 0;
  const hasAnyApp =
    onboardedApps.length > 0 || myTeams.some((t) => t.app_count > 0) || (teamApps?.length ?? 0) > 0;
  const calloutKind: "team" | "app" | null = !teams
    ? null
    : !hasAnyTeam
      ? "team"
      : !hasAnyApp && canOnboardAnyApp
        ? "app"
        : null;
  const calloutKey = calloutKind ? `${calloutKind}-${activeTeam?.id ?? "none"}` : "";
  const showCallout = Boolean(calloutKind && mutedCallout !== calloutKey && !mascotMenuOpen);

  const mascotElement = (
    <span ref={mascotRef} className="mascot-mark">
      <Mascot size={mascotInWorkspaceIdle ? 76 : mascotInCanvas ? 54 : 46} />
    </span>
  );

  function openOnboarding(kind: "team" | "app") {
    setMascotMenuOpen(false);
    setPickerOpen(false);
    setReturnView(view === "workspace" ? "workspace" : "home");
    if (kind === "team") {
      setTeamViewMode("onboard");
      setView("teams");
    } else {
      const leadTeam =
        (activeTeam?.can_onboard_app ? activeTeam : null) ??
        approvedMyTeams.find((t) => t.can_onboard_app) ??
        null;
      if (leadTeam) {
        setTeamId(leadTeam.id);
        setView("add-app");
      } else {
        setTeamViewMode("onboard");
        setView("teams");
      }
    }
  }

  return (
    <div className="app-shell" ref={shellRef}>
      {/* Pages 1, 2, 5, 6, 8, 10 — Standard 3-column Navbar with Centered Prime Mascot */}
      <header className="topbar">
        <div className="topbar-left">
          <button
            type="button"
            className="wordmark"
            onClick={() => setView("home")}
            aria-label="Optimus home"
          >
            <span className="brand-mark">
              <Icon name="layers" size={18} />
            </span>
            <span>
              <strong>Optimus</strong>
              <small>PFIZER DIGITAL</small>
            </span>
          </button>
        </div>

        <div className="topbar-center" ref={mascotMenuRef}>
          {mascotInTopbar ? (
            <>
              <button
                type="button"
                className={`header-mascot${mascotMenuOpen ? " is-open" : ""}`}
                aria-label="Ask Prime how to help"
                aria-expanded={mascotMenuOpen}
                aria-haspopup="dialog"
                title="Click Prime for quick onboarding & navigation help"
                onClick={() => setMascotMenuOpen((v) => !v)}
              >
                {mascotElement}
              </button>

              {mascotBubble && !mascotMenuOpen ? (
                <button
                  type="button"
                  key={mascotBubble.id}
                  className={`mascot-status-bubble tone-${mascotBubble.tone}`}
                  onClick={dismissMascotStatus}
                  title="Click to dismiss"
                  role="status"
                  aria-live="polite"
                >
                  <span className="mascot-status-nub" aria-hidden="true" />
                  <span className="mascot-status-dot" aria-hidden="true" />
                  <span>{mascotBubble.text}</span>
                </button>
              ) : null}

              {mascotMenuOpen ? (
                <div className="mascot-menu" role="dialog" aria-label="How can Prime help you?">
                  <div className="callout-nub" />
                  <div className="mascot-menu-head">
                    <div>
                      <strong>How can I help you?</strong>
                      <small>Pick an action and I’ll walk you right there.</small>
                    </div>
                    <button
                      type="button"
                      className="btn-icon"
                      style={{ width: 28, height: 28 }}
                      aria-label="Close Prime menu"
                      onClick={() => setMascotMenuOpen(false)}
                    >
                      <Icon name="close" size={13} />
                    </button>
                  </div>

                  <div className="mascot-menu-list">
                    <button
                      type="button"
                      className="mascot-menu-item is-featured stagger-item"
                      style={{ ["--i" as string]: 0 }}
                      onClick={() => {
                        setMascotMenuOpen(false);
                        setHelpInitialCmd(undefined);
                        setHelpOpen(true);
                      }}
                    >
                      <span className="tile-icon" style={{ width: 34, height: 34 }}>
                        <Icon name="sparkle" size={16} />
                      </span>
                      <span className="mascot-menu-copy">
                        <strong>Know what skill to use</strong>
                        <small>Browse /slash skills, examples &amp; connectors</small>
                      </span>
                      <Icon name="arrow" size={14} />
                    </button>

                    <button
                      type="button"
                      className="mascot-menu-item stagger-item"
                      style={{ ["--i" as string]: 1 }}
                      onClick={() => openOnboarding("team")}
                    >
                      <span className="tile-icon" style={{ width: 34, height: 34 }}>
                        <Icon name="team" size={16} />
                      </span>
                      <span className="mascot-menu-copy">
                        <strong>Onboard a new team</strong>
                        <small>Create a support team or join one from the directory</small>
                      </span>
                      <Icon name="arrow" size={14} />
                    </button>

                    {canOnboardAnyApp ? (
                      <button
                        type="button"
                        className="mascot-menu-item stagger-item"
                        style={{ ["--i" as string]: 1 }}
                        onClick={() => openOnboarding("app")}
                      >
                        <span className="tile-icon" style={{ width: 34, height: 34 }}>
                          <Icon name="app" size={16} />
                        </span>
                        <span className="mascot-menu-copy">
                          <strong>Onboard a new app</strong>
                          <small>
                            {activeTeam
                              ? `Search ServiceNow CMDB to link an app to ${activeTeam.name}`
                              : "Create or join a team first, then link an app from CMDB"}
                          </small>
                        </span>
                        <Icon name="arrow" size={14} />
                      </button>
                    ) : null}

                    {activeApp?.can_configure !== false || canOnboardAnyApp ? (
                      <button
                        type="button"
                        className="mascot-menu-item stagger-item"
                        style={{ ["--i" as string]: 2 }}
                        onClick={() => {
                          setMascotMenuOpen(false);
                          if (activeApp && activeApp.can_configure !== false && activeApp.approval_status !== "pending") {
                            setReturnView(view === "workspace" ? "workspace" : "home");
                            setView("configure");
                          } else if (hasAnyApp && activeTeam) {
                            setPickerOpen(true);
                          } else if (canOnboardAnyApp) {
                            openOnboarding("app");
                          }
                        }}
                      >
                        <span className="tile-icon" style={{ width: 34, height: 34 }}>
                          <Icon name="sliders" size={16} />
                        </span>
                        <span className="mascot-menu-copy">
                          <strong>Configure an application</strong>
                          <small>Set up environments, connectors, skills &amp; active agents</small>
                        </span>
                        <Icon name="arrow" size={14} />
                      </button>
                    ) : null}

                    {hasAnyTeam ? (
                      <button
                        type="button"
                        className="mascot-menu-item stagger-item"
                        style={{ ["--i" as string]: 3 }}
                        onClick={() => {
                          setMascotMenuOpen(false);
                          setManageTeamId(activeTeam?.id ?? null);
                          setTeamViewMode("manage");
                          setReturnView(view === "workspace" ? "workspace" : "home");
                          setView("teams");
                        }}
                      >
                        <span className="tile-icon" style={{ width: 34, height: 34 }}>
                          <Icon name="shield" size={16} />
                        </span>
                        <span className="mascot-menu-copy">
                          <strong>Manage team leads &amp; members</strong>
                          <small>Add engineers, assign leads, or switch teams</small>
                        </span>
                        <Icon name="arrow" size={14} />
                      </button>
                    ) : null}

                    {hasAnyApp ? (
                      <button
                        type="button"
                        className="mascot-menu-item stagger-item"
                        style={{ ["--i" as string]: 4 }}
                        onClick={() => {
                          setMascotMenuOpen(false);
                          setPickerOpen(true);
                        }}
                      >
                        <span className="tile-icon" style={{ width: 34, height: 34 }}>
                          <Icon name="sparkle" size={16} />
                        </span>
                        <span className="mascot-menu-copy">
                          <strong>Open an app workspace</strong>
                          <small>Jump into ServiceNow incidents, Dynatrace &amp; Prime Agent</small>
                        </span>
                        <Icon name="arrow" size={14} />
                      </button>
                    ) : null}

                    {!user.is_admin && user.is_site_manager ? (
                      <button
                        type="button"
                        className="mascot-menu-item stagger-item"
                        style={{ ["--i" as string]: 5 }}
                        onClick={() => {
                          setMascotMenuOpen(false);
                          setView("approvals");
                        }}
                      >
                        <span className="tile-icon" style={{ width: 34, height: 34 }}>
                          <Icon name="check" size={16} />
                        </span>
                        <span className="mascot-menu-copy">
                          <strong>Site Manager Approvals</strong>
                          <small>Review pending team and application onboarding requests</small>
                        </span>
                        <Icon name="arrow" size={14} />
                      </button>
                    ) : null}

                    {view !== "home" ? (
                      <button
                        type="button"
                        className="mascot-menu-item stagger-item"
                        style={{ ["--i" as string]: 5 }}
                        onClick={() => {
                          setMascotMenuOpen(false);
                          setView("home");
                        }}
                      >
                        <span className="tile-icon" style={{ width: 34, height: 34 }}>
                          <Icon name="layers" size={16} />
                        </span>
                        <span className="mascot-menu-copy">
                          <strong>Go to Optimus Home</strong>
                          <small>Return to the command center</small>
                        </span>
                        <Icon name="arrow" size={14} />
                      </button>
                    ) : null}
                  </div>
                </div>
              ) : null}
            </>
          ) : null}
        </div>

        <div className="topbar-right">
          {/* Admin Super-User Control Center or Site Manager Approvals Shortcut */}
          {user.is_admin ? (
            <button
              type="button"
              className="context-chip"
              onClick={() => {
                setAdminInitialTab("approvals");
                setView("admin");
              }}
              style={
                view === "admin"
                  ? { borderColor: "var(--pfizer)", background: "rgba(0, 0, 201, 0.08)", color: "var(--pfizer)" }
                  : undefined
              }
              aria-label="Open Admin Control Center"
              title="Admin Control Center (Approvals, Users, Features, Skills, Agents, Models)"
            >
              <Icon name="shield" size={14} />
              <span style={{ fontWeight: 700 }}>Admin</span>
              {pendingApprovalCount > 0 ? (
                <span className="pill pill-yellow" style={{ fontSize: 10, padding: "1px 6px", fontWeight: 700 }}>
                  {pendingApprovalCount}
                </span>
              ) : null}
            </button>
          ) : user.is_site_manager ? (
            <button
              type="button"
              className="context-chip"
              onClick={() => setView("approvals")}
              style={
                view === "approvals"
                  ? { borderColor: "var(--pfizer)", background: "rgba(0, 0, 201, 0.08)", color: "var(--pfizer)" }
                  : undefined
              }
              aria-label="Open Site Manager Approvals"
              title="Review pending Team & App onboarding requests"
            >
              <Icon name="check" size={14} />
              <span style={{ fontWeight: 700 }}>Approvals</span>
              {pendingApprovalCount > 0 ? (
                <span className="pill pill-yellow" style={{ fontSize: 10, padding: "1px 6px", fontWeight: 700 }}>
                  {pendingApprovalCount}
                </span>
              ) : null}
            </button>
          ) : null}

          {/* Navbar Teams Manager pill */}
          <button
            key={activeTeam?.id ?? "no-team"}
            type="button"
            className="context-chip"
            data-arrival="team"
            onClick={() => (activeTeam ? setPickerOpen(true) : openOnboarding("team"))}
            aria-label={activeTeam ? `Teams manager: ${activeTeam.name}` : "Manage or onboard teams"}
            title="Switch teams, manage leads/members & App Managers"
          >
            <Icon name="team" size={15} />
            <span style={{ fontWeight: 700 }}>{activeTeam ? activeTeam.name : "Join / Create Team"}</span>
            <Icon name="chevron" size={14} />
          </button>

          {/* Topbar Notification Bell (Live App Alerts & Open Incidents) */}
          {!isFirstComerUser ? (
            <div
              className="notif-bell-wrap"
              onBlur={(e) => {
                if (!e.currentTarget.contains(e.relatedTarget)) setAlertsOpen(false);
              }}
            >
              <button
                type="button"
                className={`notif-bell-btn${alertsOpen ? " is-open" : ""}`}
                aria-label={
                  bellBadgeCount > 0
                    ? `Notifications (${totalOpenProblems} active alerts, ${totalOpenIncidents} open incidents)`
                    : "Notifications — All applications healthy"
                }
                aria-expanded={alertsOpen}
                title={
                  bellBadgeCount > 0
                    ? `${totalOpenProblems} active alert${totalOpenProblems === 1 ? "" : "s"} · ${totalOpenIncidents} open incident${totalOpenIncidents === 1 ? "" : "s"}`
                    : "All applications healthy"
                }
                onClick={() => {
                  setProfileOpen(false);
                  setAlertsOpen((v) => !v);
                }}
              >
                <Icon name="bell" size={16} />
                {bellBadgeCount > 0 ? (
                  <span className="notif-bell-badge">{bellBadgeCount > 99 ? "99+" : bellBadgeCount}</span>
                ) : null}
              </button>

              {alertsOpen ? (
                <div className="notif-popover" role="region" aria-label="Application alerts and notifications">
                  <div className="notif-popover-head">
                    <div>
                      <strong style={{ display: "block", fontSize: 13, color: "var(--ink-deep)" }}>
                        Application Alerts
                      </strong>
                      <small style={{ fontSize: 11.5, color: "var(--steel)" }}>
                        {bellBadgeCount > 0
                          ? `${totalOpenProblems} active alert${totalOpenProblems === 1 ? "" : "s"} · ${totalOpenIncidents} open incident${totalOpenIncidents === 1 ? "" : "s"}`
                          : `${pulseItems.length} monitored application${pulseItems.length === 1 ? "" : "s"} healthy`}
                      </small>
                    </div>
                    {bellBadgeCount > 0 ? (
                      <span className="pill pill-coral" style={{ fontSize: 10.5, padding: "2px 7px" }}>
                        Attention
                      </span>
                    ) : (
                      <span className="pill pill-success" style={{ fontSize: 10.5, padding: "2px 7px" }}>
                        Healthy
                      </span>
                    )}
                  </div>

                  <div className="notif-popover-list">
                    {alertApps.length > 0 ? (
                      alertApps.map((item) => (
                        <button
                          key={item.app_id}
                          type="button"
                          className="notif-popover-item"
                          onClick={() => {
                            setAlertsOpen(false);
                            setTeamId(item.app.team_id);
                            setAppId(item.app.id);
                            setWorkspaceChatActive(false);
                            setView("workspace");
                          }}
                        >
                          <div style={{ minWidth: 0, flex: 1 }}>
                            <strong style={{ display: "block", fontSize: 13, color: "var(--ink-deep)" }}>
                              {item.name}
                            </strong>
                            <small className="mono" style={{ fontSize: 11, color: "var(--steel)" }}>
                              {item.number} · {item.team_name}
                            </small>
                            {item.top_incident ? (
                              <div
                                style={{
                                  fontSize: 11.5,
                                  color: "var(--slate)",
                                  marginTop: 4,
                                  overflow: "hidden",
                                  textOverflow: "ellipsis",
                                  whiteSpace: "nowrap",
                                }}
                              >
                                <span className="mono" style={{ fontWeight: 700, color: "var(--pfizer)" }}>
                                  {item.top_incident.number}
                                </span>{" "}
                                {item.top_incident.short_description}
                              </div>
                            ) : null}
                          </div>
                          <div style={{ display: "flex", flexDirection: "column", alignItems: "flex-end", gap: 4, flexShrink: 0 }}>
                            {item.open_problems > 0 ? (
                              <span className="pill pill-yellow" style={{ fontSize: 10, padding: "1px 6px" }}>
                                {item.open_problems} alert{item.open_problems === 1 ? "" : "s"}
                              </span>
                            ) : null}
                            {item.open_incidents > 0 ? (
                              <span
                                className={`pill ${item.critical_incidents > 0 ? "pill-coral" : "pill-neutral"}`}
                                style={{ fontSize: 10, padding: "1px 6px" }}
                              >
                                {item.open_incidents} open
                              </span>
                            ) : null}
                          </div>
                        </button>
                      ))
                    ) : (
                      <div style={{ padding: "18px 12px", textAlign: "center", fontSize: 12.5, color: "var(--steel)" }}>
                        All onboarded applications are healthy with zero active alerts.
                      </div>
                    )}
                  </div>
                </div>
              ) : null}
            </div>
          ) : null}

          {/* Page 1 — AK Avatar Menu (Name, Settings -> Model Provider, Usage, Log out) */}
          <div
            className="profile-wrap"
            onBlur={(e) => {
              if (!e.currentTarget.contains(e.relatedTarget)) setProfileOpen(false);
            }}
          >
            <button
              type="button"
              className="avatar-circle"
              style={{ border: 0 }}
              aria-expanded={profileOpen}
              aria-label={`${user.name} profile`}
              onClick={() => setProfileOpen((v) => !v)}
            >
              {initials(user.name)}
            </button>
            {profileOpen ? (
              <div className="profile-menu">
                <div className="profile-menu-head">
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 6 }}>
                    <strong style={{ display: "block", fontSize: 13.5, color: "var(--cobalt-deep)" }}>
                      {user.name}
                    </strong>
                    {user.network_id ? (
                      <span className="pill pill-pfizer mono" style={{ fontSize: 10.5, padding: "2px 7px" }}>
                        {user.network_id}
                      </span>
                    ) : null}
                  </div>
                  <small style={{ display: "block", fontSize: 12, color: "var(--steel)" }}>
                    {user.email}
                  </small>
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 4, marginTop: 6 }}>
                    {user.is_admin ? (
                      <span className="pill pill-pfizer" style={{ fontSize: 10, padding: "2px 7px" }}>
                        Admin
                      </span>
                    ) : null}
                    {user.is_site_manager ? (
                      <span className="pill pill-teal" style={{ fontSize: 10, padding: "2px 7px" }}>
                        Site Manager
                      </span>
                    ) : null}
                    {!user.is_admin && activeTeam?.my_role === "lead" ? (
                      <span className="pill pill-yellow" style={{ fontSize: 10, padding: "2px 7px" }}>
                        Lead
                      </span>
                    ) : !user.is_admin && !user.is_site_manager && user.has_approved_team === false ? (
                      <span className="pill pill-teal" style={{ fontSize: 10, padding: "2px 7px" }}>
                        First-Time SSO
                      </span>
                    ) : !user.is_admin && !user.is_site_manager ? (
                      <span className="pill pill-neutral" style={{ fontSize: 10, padding: "2px 7px" }}>
                        Member
                      </span>
                    ) : null}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    setProfileOpen(false);
                    setReturnView(view === "workspace" ? "workspace" : "home");
                    setView("settings");
                  }}
                >
                  <Icon name="sliders" size={15} /> Settings
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setProfileOpen(false);
                    setHelpInitialCmd(undefined);
                    setHelpOpen(true);
                  }}
                >
                  <Icon name="book" size={15} /> Help
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setProfileOpen(false);
                    setUsageOpen(true);
                  }}
                >
                  <Icon name="activity" size={15} /> Usage
                </button>
                <button type="button" onClick={handleSignOut}>
                  <Icon name="logout" size={15} /> Log out
                </button>
              </div>
            ) : null}
          </div>
        </div>
      </header>

      <div className="shell-body">
        {!mascotInCanvas &&
        view !== "workspace" &&
        view !== "configure" &&
        view !== "admin" &&
        view !== "approvals" &&
        view !== "library" &&
        view !== "settings" &&
        view !== "agent-studio" ? (
          <AppRail
            apps={onboardedApps}
            activeAppId={activeApp?.id ?? null}
            canOnboardApp={canOnboardAnyApp}
            onOpenLibrary={() => {
              setReturnView("home");
              setView("library");
            }}
            onOpenAgentStudio={() => {
              setStudioAgentId(null);
              setReturnView("home");
              setView("agent-studio");
            }}
            onConfigure={(a) => {
              setTeamId(a.team_id);
              setAppId(a.id);
              setReturnView("home");
              setView("configure");
            }}
            onLoad={(a) => {
              setTeamId(a.team_id);
              setAppId(a.id);
              setWorkspaceChatActive(false);
              setView("workspace");
            }}
            onAddApp={() => openOnboarding("app")}
          />
        ) : null}

        <div
          className={`shell-content${
            !mascotInCanvas &&
            view !== "workspace" &&
            view !== "configure" &&
            view !== "admin" &&
            view !== "approvals" &&
            view !== "library" &&
            view !== "settings" &&
            view !== "agent-studio"
              ? view === "home"
                ? " has-app-dock-home"
                : " has-app-dock"
              : ""
          }`}
        >
          {pendingBanner ? (
            <div
              role="status"
              style={{
                maxWidth: 880,
                margin: "12px auto 0",
                padding: "10px 14px",
                borderRadius: "var(--r-md)",
                border: "1px solid rgba(217, 119, 6, 0.35)",
                background: "rgba(254, 243, 199, 0.65)",
                color: "#92400e",
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                gap: 10,
                fontSize: 13,
              }}
            >
              <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
                <Icon name="check" size={15} />
                <span>{pendingBanner}</span>
              </span>
              <button
                type="button"
                className="btn-icon"
                style={{ width: 24, height: 24, color: "#92400e" }}
                aria-label="Dismiss notification"
                onClick={() => setPendingBanner("")}
              >
                <Icon name="close" size={12} />
              </button>
            </div>
          ) : null}
          {view === "home" ? (
            <HomeView
              user={user}
              selectedTeam={activeTeam}
              selectedApp={activeApp}
              showCallout={showCallout}
              calloutKind={calloutKind}
              onCalloutYes={() => calloutKind && openOnboarding(calloutKind)}
              onCalloutNo={() => setMutedCallout(calloutKey)}
              model={model}
              models={availableModels}
              onModel={setModel}
              effort={effort}
              onEffort={setEffort}
              mode={mode}
              onMode={setMode}
              onConfigureApp={(a) => {
                setTeamId(a.team_id);
                setAppId(a.id);
                setReturnView("home");
                setView("configure");
              }}
              onOpenWorkspace={(a) => {
                setTeamId(a.team_id);
                setAppId(a.id);
                setWorkspaceChatActive(false);
                setView("workspace");
              }}
              onOpenTeamOnboarding={() => openOnboarding("team")}
              onOpenAppOnboarding={() => openOnboarding("app")}
            />
          ) : null}

          {view === "teams" ? (
            <TeamSetupView
              teams={allTeams}
              mascot={mascotElement}
              mode={teamViewMode}
              onModeChange={setTeamViewMode}
              initialTeamId={manageTeamId}
              currentUser={user}
              onBack={() => setView(returnView)}
              onJoinedOrCreated={async (team) => {
                arrivingContext.current = "team";
                const isPending =
                  team.approval_status === "pending" || team.my_approval_status === "pending";
                await Promise.all([mutateTeams(), mutateMyApps()]);
                if (isPending) {
                  setPendingBanner(
                    `Request submitted for "${team.name}" — awaiting Site Manager or Admin approval.`,
                  );
                } else {
                  setTeamId(team.id);
                  setAppId(null);
                  setPendingBanner("");
                }
                setMutedCallout("");
                setView("home");
              }}
              onTeamsChanged={async (selectId) => {
                await Promise.all([mutateTeams(), mutateMyApps()]);
                if (selectId) setTeamId(selectId);
              }}
              onAddApp={(t) => {
                setTeamId(t.id);
                setReturnView("home");
                setView("add-app");
              }}
            />
          ) : null}

          {view === "add-app" && activeTeam ? (
            <AppSetupView
              team={activeTeam}
              mascot={mascotElement}
              onBack={() => setView(returnView)}
              onLinked={async (linkedApp) => {
                arrivingContext.current = "app";
                await Promise.all([
                  mutateTeamApps(),
                  mutateTeams(),
                  mutateMyApps(),
                  canReviewApprovals ? mutatePendingApprovals() : Promise.resolve(),
                ]);
                setAppId(linkedApp.id);
                setReturnView("home");
                if (linkedApp.approval_status === "pending") {
                  setPendingBanner(
                    `App onboarding request submitted for ${linkedApp.name} (${linkedApp.number}) — awaiting Site Manager or Admin approval.`,
                  );
                  setView("home");
                } else {
                  setPendingBanner("");
                  setView("configure");
                }
              }}
            />
          ) : null}

          {view === "agent-studio" ? (
            <Suspense fallback={<div style={{ padding: 32 }}>Loading Agent Studio canvas…</div>}>
              <AgentStudioView
                user={user}
                teams={myTeams.length ? myTeams : allTeams}
                apps={onboardedApps}
                models={availableModels}
                agents={agents ?? []}
                initialAgentId={studioAgentId}
                onBack={() => setView(returnView)}
                onOpenSkillStudio={() => {
                  setSettingsInitialTab("skills");
                  setReturnView("agent-studio");
                  setView("settings");
                }}
                onAgentsChanged={() => {
                  void mutateAgents();
                  if (canReviewApprovals) void mutatePendingApprovals();
                }}
              />
            </Suspense>
          ) : null}

          {view === "library" ? <LibraryView onBack={() => setView(returnView)} /> : null}

          {view === "settings" ? (
            <UserSettingsView
              user={user}
              teams={myTeams}
              models={availableModels}
              agents={agents ?? []}
              initialTab={settingsInitialTab}
              onBack={() => setView(returnView)}
              onManageTeam={(tid) => {
                setManageTeamId(tid);
                setTeamViewMode("manage");
                setReturnView("home");
                setView("teams");
              }}
              onOpenAgentStudio={(aid) => {
                setStudioAgentId(aid ?? null);
                setReturnView("home");
                setView("agent-studio");
              }}
              onAgentsChanged={() => {
                void mutateAgents();
                if (canReviewApprovals) void mutatePendingApprovals();
              }}
            />
          ) : null}

          {view === "admin" && user.is_admin ? (
            <AdminDashboardView
              currentUser={user}
              initialTab={adminInitialTab}
              providers={providers}
              agents={agents ?? []}
              onProvidersUpdated={(next) => {
                void mutateProviders(next, false);
                if (model !== "auto" && next.available_models.length && !next.available_models.some((m) => m.ref === model)) {
                  setModel("auto");
                }
              }}
              onAgentsChanged={() => void mutateAgents()}
              onGlobalRefresh={() => {
                void Promise.all([
                  mutateTeams(),
                  mutateTeamApps(),
                  mutateMyApps(),
                  mutatePendingApprovals(),
                  mutateUser(),
                ]);
              }}
              onBack={() => setView("home")}
            />
          ) : null}

          {view === "approvals" && canReviewApprovals ? (
            <div style={{ maxWidth: 1020, margin: "0 auto", padding: "24px 24px 48px", display: "flex", flexDirection: "column", gap: 16 }}>
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12, flexWrap: "wrap" }}>
                <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
                  <button type="button" className="btn-back" onClick={() => setView("home")}>
                    <Icon name="back" size={14} /> Back
                  </button>
                  <div>
                    <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                      <h1 style={{ margin: 0, fontSize: 20, fontWeight: 700, color: "var(--ink-deep)" }}>
                        Site Manager Approvals
                      </h1>
                      <span className="pill pill-teal" style={{ fontSize: 11 }}>
                        Approver
                      </span>
                    </div>
                    <p style={{ margin: "2px 0 0", fontSize: 13, color: "var(--steel)" }}>
                      Approve or reject user requests to create teams, join teams, and onboard applications.
                    </p>
                  </div>
                </div>
              </div>
              <div className="board-card" style={{ padding: 20 }}>
                <ApprovalsPanel
                  onDecision={() => {
                    void Promise.all([
                      mutateTeams(),
                      mutateTeamApps(),
                      mutateMyApps(),
                      mutatePendingApprovals(),
                    ]);
                  }}
                />
              </div>
            </div>
          ) : null}

          {view === "configure" && activeApp ? (
            <Suspense fallback={<div style={{ padding: 32 }}>Loading application canvas…</div>}>
              <AppConfigView
                app={activeApp}
                user={user}
                agents={agents ?? []}
                model={model}
                models={availableModels}
                onModel={setModel}
                onBack={() => setView(returnView)}
                onAppLiveUpdated={() => {
                  void Promise.all([mutateTeamApps(), mutateMyApps()]);
                }}
                onSaved={async () => {
                  await Promise.all([mutateTeamApps(), mutateMyApps()]);
                  setWorkspaceChatActive(false);
                  setView("workspace");
                }}
              />
            </Suspense>
          ) : null}

          {view === "workspace" ? (
            <WorkspaceView
              user={user}
              team={activeTeam}
              app={activeApp}
              agents={agents ?? []}
              agentSlug={agentSlug}
              onAgentSlug={setAgentSlug}
              model={model}
              models={availableModels}
              onModel={setModel}
              effort={effort}
              onEffort={setEffort}
              mode={mode}
              onMode={setMode}
              mascot={mascotInWorkspaceIdle ? mascotElement : null}
              onChatActiveChange={setWorkspaceChatActive}
              onBack={() => setView("home")}
              onConfigure={(a) => {
                setTeamId(a.team_id);
                setAppId(a.id);
                setReturnView("workspace");
                setView("configure");
              }}
              onSetupRequest={() => {
                if (!activeTeam) openOnboarding("team");
                else if (!activeApp) openOnboarding("app");
                else {
                  setReturnView("workspace");
                  setView("configure");
                }
              }}
            />
          ) : null}
        </div>
      </div>

      {/* Page 7 — Team Applications Modal (4 cards per page + Search + Next + Configure & Go) */}
      {pickerOpen && activeTeam ? (
        <TeamAppModal
          activeTeam={activeTeam}
          teams={myTeams.length ? myTeams : allTeams}
          apps={teamApps ?? []}
          onSelectTeam={(id) => {
            setTeamId(id);
            setAppId(null);
          }}
          onConfigure={(a) => {
            setAppId(a.id);
            setPickerOpen(false);
            setReturnView(view === "workspace" ? "workspace" : "home");
            setView("configure");
          }}
          onGo={(a) => {
            setAppId(a.id);
            setPickerOpen(false);
            setWorkspaceChatActive(false);
            setView("workspace");
          }}
          onAddApp={() => {
            setPickerOpen(false);
            setReturnView(view === "workspace" ? "workspace" : "home");
            setView("add-app");
          }}
          onManageTeam={() => {
            setPickerOpen(false);
            setManageTeamId(activeTeam.id);
            setTeamViewMode("manage");
            setView("teams");
          }}
          onClose={() => setPickerOpen(false)}
        />
      ) : null}

      {usageOpen ? <UsageModal onClose={() => setUsageOpen(false)} /> : null}

      {helpOpen ? (
        <Suspense fallback={null}>
          <SkillHelpModal
            initialCommand={helpInitialCmd}
            onClose={() => setHelpOpen(false)}
            onTryCommand={(cmd) => {
              const needsNav = view !== "home" && view !== "workspace";
              setHelpOpen(false);
              if (needsNav) setView("home");
              window.setTimeout(() => {
                emitComposerInsert(`${cmd.command} `);
              }, needsNav ? 60 : 0);
            }}
          />
        </Suspense>
      ) : null}
    </div>
  );
}

export default function App() {
  return (
    <SWRConfig value={{ revalidateOnFocus: false, dedupingInterval: 2500 }}>
      <OptimusShell />
    </SWRConfig>
  );
}
