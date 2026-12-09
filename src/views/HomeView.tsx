import { lazy, Suspense, useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import useSWR, { useSWRConfig } from "swr";
import { apiGet, apiRequest, apiUploadForm, formatRelativeTime, streamSSE } from "../api";
import type {
  AgentActivityItem,
  ApprovalDecision,
  Artifact,
  BrowserFrameData,
  ChatAttachment,
  ChatMessage,
  ConversationDetail,
  ConversationSummary,
  CopilotMode,
  DqlResultData,
  FeatureFlagItem,
  MetricSeries,
  ModelOption,
  PendingAction,
  ReasoningEffort,
  SessionFile,
  SqlResultData,
  Team,
  TeamApp,
  TodoPlanState,
  ToolTraceItem,
  User,
} from "../types";
import { Composer } from "../components/Composer";
import { HomeAmbientBackdrop } from "../components/HomeAmbientBackdrop";
import { HtmlPreviewPane } from "../components/HtmlPreviewPane";
import { Icon } from "../components/Icons";
import { Modal } from "../components/Modal";
import { PromptLibraryModal } from "../components/PromptLibraryModal";
import { SidebarResizeHandle, useResizableSidebar } from "../components/ResizeHandle";
import { emitMascotStatus, setMascotWorking } from "../lib/mascotBus";
import {
  ApprovalBanner,
  BrowserFrameViewer,
  buildStandaloneHtmlReport,
  CopilotActivityTimeline,
  CopilotTodoCard,
  DqlResultCard,
  SessionFileRow,
  SqlResultCard,
  UserAttachmentsStrip,
} from "../components/ResultView";
import { TelemetryChart } from "../components/TelemetryChart";

const MarkdownBody = lazy(() => import("../components/MarkdownBody"));

function HomeHistoryModal({
  conversations,
  activeConvId,
  onSelect,
  onTogglePin,
  onDelete,
  onNewChat,
  onClose,
}: {
  conversations: ConversationSummary[];
  activeConvId: number | null;
  onSelect: (id: number) => void;
  onTogglePin: (c: ConversationSummary) => void;
  onDelete: (c: ConversationSummary) => void;
  onNewChat: () => void;
  onClose: () => void;
}) {
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<"all" | "pinned">("all");

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return conversations.filter((c) => {
      if (filter === "pinned" && !c.pinned) return false;
      if (!q) return true;
      return `${c.title} ${c.preview ?? ""}`.toLowerCase().includes(q);
    });
  }, [conversations, query, filter]);

  return (
    <Modal
      title="Prime Chat History"
      subtitle="Search and resume any Homepage Prime conversation."
      onClose={onClose}
      wide
    >
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10, flexWrap: "wrap" }}>
        <label className="search-pill" style={{ flex: 1, minWidth: 220, height: 38 }}>
          <Icon name="search" size={15} />
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search conversations by title or message preview…"
            autoFocus
          />
        </label>

        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <div className="pill-tabs">
            <button
              type="button"
              className="pill-tab"
              style={{ height: 30, padding: "0 11px", fontSize: 12 }}
              aria-pressed={filter === "all"}
              onClick={() => setFilter("all")}
            >
              All <span className="tab-count">{conversations.length}</span>
            </button>
            <button
              type="button"
              className="pill-tab"
              style={{ height: 30, padding: "0 11px", fontSize: 12 }}
              aria-pressed={filter === "pinned"}
              onClick={() => setFilter("pinned")}
            >
              Pinned <span className="tab-count">{conversations.filter((c) => c.pinned).length}</span>
            </button>
          </div>
          <button
            type="button"
            className="btn btn-primary btn-sm"
            onClick={() => {
              onNewChat();
              onClose();
            }}
          >
            <Icon name="plus" size={14} /> New chat
          </button>
        </div>
      </div>

      {filtered.length > 0 ? (
        <div className="history-cards-grid">
          {filtered.map((c) => {
            const isActive = activeConvId === c.id;
            return (
              <article
                key={c.id}
                className={`history-preview-card${isActive ? " is-active" : ""}`}
                onClick={() => {
                  onSelect(c.id);
                  onClose();
                }}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    onSelect(c.id);
                    onClose();
                  }
                }}
              >
                <div className="history-card-top">
                  <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0, flex: 1 }}>
                    <span className="tile-icon" style={{ width: 28, height: 28, borderRadius: 9 }}>
                      <Icon name="star" size={13} />
                    </span>
                    <strong className="history-card-title">{c.title}</strong>
                  </div>
                  <div
                    style={{ display: "inline-flex", alignItems: "center", gap: 4 }}
                    onClick={(e) => e.stopPropagation()}
                  >
                    <button
                      type="button"
                      className={`btn-icon${c.pinned ? " is-active" : ""}`}
                      style={{ width: 28, height: 28 }}
                      aria-label={c.pinned ? "Unpin conversation" : "Pin conversation"}
                      title={c.pinned ? "Unpin" : "Pin"}
                      onClick={() => onTogglePin(c)}
                    >
                      <Icon name="pin" size={13} />
                    </button>
                    <button
                      type="button"
                      className="btn-icon"
                      style={{ width: 28, height: 28 }}
                      aria-label="Delete conversation"
                      title="Delete conversation"
                      onClick={() => onDelete(c)}
                    >
                      <Icon name="trash" size={13} />
                    </button>
                  </div>
                </div>

                <p className="history-card-preview">
                  {c.preview || "Open this conversation to continue chatting with Prime."}
                </p>

                <div className="history-card-foot">
                  <div style={{ display: "inline-flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                    <span style={{ fontSize: 11.5, color: "var(--steel)" }}>
                      {formatRelativeTime(c.updated_at)}
                    </span>
                    {c.message_count ? (
                      <span className="pill pill-neutral" style={{ fontSize: 10, padding: "1px 7px" }}>
                        {c.message_count} msg{c.message_count === 1 ? "" : "s"}
                      </span>
                    ) : null}
                    {c.pending_actions > 0 ? (
                      <span className="pill pill-yellow" style={{ fontSize: 10, padding: "1px 7px" }}>
                        {c.pending_actions} pending
                      </span>
                    ) : null}
                  </div>
                  <span className="history-card-open">
                    Open <Icon name="arrow" size={12} />
                  </span>
                </div>
              </article>
            );
          })}
        </div>
      ) : (
        <div
          style={{
            padding: "36px 20px",
            textAlign: "center",
            color: "var(--slate)",
            border: "1px dashed var(--hairline-strong)",
            borderRadius: "var(--r-xl)",
            background: "var(--surface-soft)",
          }}
        >
          <strong style={{ display: "block", fontSize: 14.5, color: "var(--ink-deep)" }}>
            {query.trim()
              ? "No conversations match your search."
              : filter === "pinned"
                ? "No pinned Homepage conversations yet."
                : "No Homepage Prime conversations yet."}
          </strong>
          <p style={{ fontSize: 12.5, marginTop: 4 }}>
            Ask Prime anything on the Home screen and your conversations will automatically appear here.
          </p>
        </div>
      )}
    </Modal>
  );
}

function PrimeTurnCard({
  prompt,
  attachments,
  content,
  mode,
  model,
  activities,
  todo,
  toolTrace,
  artifacts,
  actions,
  files,
  sessionPermissions,
  streaming,
  error,
  onDecideAction,
  onOpenHtmlPreview,
}: {
  prompt: string;
  attachments?: ChatAttachment[];
  content: string;
  mode: CopilotMode;
  model: string;
  activities: AgentActivityItem[];
  todo?: TodoPlanState | null;
  toolTrace: ToolTraceItem[];
  artifacts: Artifact[];
  actions: PendingAction[];
  files: SessionFile[];
  sessionPermissions: string[];
  streaming: boolean;
  error?: string | null;
  onDecideAction: (actionId: number, decision: ApprovalDecision, comment: string) => void;
  onOpenHtmlPreview?: (file: SessionFile) => void;
}) {
  const [copied, setCopied] = useState(false);

  const sqlArtifacts = artifacts.filter((a) => a.kind === "sql_result");
  const dqlArtifacts = artifacts.filter((a) => a.kind === "dql_result");
  const htmlArtifacts = artifacts
    .filter((a) => a.kind === "html_preview" && a.data)
    .map((a) => (a.data as { file?: SessionFile })?.file)
    .filter((f): f is SessionFile => Boolean(f && f.id));
  const metricArtifact = artifacts.find((a) => a.kind === "metrics")?.data as MetricSeries | undefined;
  const browserFrames = artifacts
    .filter((a) => a.kind === "browser_frame")
    .map((a) => a.data as BrowserFrameData);

  const fileMap = new Map<number, SessionFile>();
  for (const f of files) fileMap.set(f.id, f);
  for (const art of artifacts) {
    if (art.kind === "file" && art.data) {
      const sf = art.data as SessionFile;
      if (sf.id) fileMap.set(sf.id, sf);
    } else if (art.kind === "html_preview" && art.data) {
      const sf = (art.data as { file?: SessionFile }).file;
      if (sf?.id) fileMap.set(sf.id, sf);
    }
  }
  const nonImageFiles = Array.from(fileMap.values()).filter((f) => !f.mime_type.startsWith("image/"));

  function copyOutput() {
    if (!content) return;
    void navigator.clipboard?.writeText(content);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1600);
  }

  function exportHtml() {
    const html = buildStandaloneHtmlReport(
      {
        prompt,
        content,
        mode,
        model,
        agent: "Prime",
        agentSlug: "prime",
        skill: "Prime Orchestrator",
        file: "prime-response.md",
        diagram: [],
        toolTrace,
        activities,
        sessionPermissions,
        artifacts,
        actions,
        files,
        streaming: false,
      },
      { headers: [], rows: [] },
    );
    const url = URL.createObjectURL(new Blob([html], { type: "text/html;charset=utf-8" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = "prime-report.html";
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  return (
    <div className="home-turn-group">
      <div className="home-user-row">
        <div style={{ display: "flex", flexDirection: "column", alignItems: "flex-end", gap: 6, maxWidth: "min(640px, 86%)" }}>
          <UserAttachmentsStrip attachments={attachments} />
          <div className="chat-user-bubble home-user-bubble" style={{ maxWidth: "100%" }}>
            {prompt}
          </div>
        </div>
      </div>

      <article className="home-prime-card">
        <div className="home-prime-card-head">
          <div style={{ display: "inline-flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <span className="pill pill-pfizer" style={{ fontSize: 11, padding: "2px 9px" }}>
              ★ Prime
            </span>
            <span style={{ fontSize: 11.5, color: "var(--steel)", fontWeight: 600 }}>
              {mode}
            </span>
            {streaming ? (
              <span className="pill pill-pfizer" style={{ fontSize: 11, padding: "2px 8px" }}>
                <Icon name="loader" size={11} className="spin" /> Thinking…
              </span>
            ) : null}
          </div>

          {!streaming && content ? (
            <div style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
              <button type="button" className="fmt-copy-btn" onClick={copyOutput}>
                <Icon name={copied ? "check" : "copy"} size={12} /> {copied ? "Copied" : "Copy output"}
              </button>
              <button type="button" className="fmt-copy-btn" onClick={exportHtml}>
                <Icon name="layout" size={12} /> Export HTML
              </button>
            </div>
          ) : null}
        </div>

        <div className="home-prime-card-body">
          {sessionPermissions.length > 0 ? (
            <div className="session-perm-strip">
              <Icon name="shield" size={13} />
              <span>Session auto-allow active:</span>
              {sessionPermissions.map((perm) => (
                <span key={perm} className="pill pill-success mono" style={{ fontSize: 10.5, padding: "2px 8px" }}>
                  {perm === "*" ? "All non-destructive tools" : perm}
                </span>
              ))}
            </div>
          ) : null}

          <CopilotTodoCard todo={todo} streaming={streaming} />
          <CopilotActivityTimeline activities={activities} streaming={streaming} agentName="Prime" />

          {actions.map((act) => (
            <ApprovalBanner
              key={act.id}
              action={act}
              disabled={streaming}
              onDecide={onDecideAction}
            />
          ))}

          {error ? (
            <div className="pill pill-coral" style={{ borderRadius: "var(--r-md)", padding: "10px 14px", whiteSpace: "normal" }}>
              <Icon name="alert" size={15} /> {error}
            </div>
          ) : null}

          {content ? (
            <Suspense fallback={<p>{content}</p>}>
              <MarkdownBody content={content} />
            </Suspense>
          ) : streaming ? (
            <div style={{ display: "flex", alignItems: "center", gap: 10, color: "var(--slate)", padding: "6px 0", fontSize: 13.5 }}>
              <Icon name="loader" size={15} className="spin" />
              Prime is analyzing your request and orchestrating specialist tools…
            </div>
          ) : actions.some((a) => a.status === "pending") ? (
            <p style={{ color: "var(--slate)", fontSize: 13.5 }}>
              Waiting for your approval above before executing and completing the response.
            </p>
          ) : null}

          {htmlArtifacts.map((sf) => (
            <div key={`html-art-${sf.id}`} className="html-artifact-card">
              <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0 }}>
                <span className="tile-icon" style={{ width: 30, height: 30, flexShrink: 0 }}>
                  <Icon name="layout" size={14} />
                </span>
                <div style={{ minWidth: 0 }}>
                  <strong style={{ display: "block", fontSize: 13, color: "var(--ink-deep)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                    {sf.filename}
                  </strong>
                  <small style={{ fontSize: 11, color: "var(--steel)" }}>
                    Interactive single-file HTML dashboard
                  </small>
                </div>
              </div>
              {onOpenHtmlPreview ? (
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  style={{ height: 28, fontSize: 11.5 }}
                  onClick={() => onOpenHtmlPreview(sf)}
                >
                  <Icon name="maximize" size={12} /> Open Preview
                </button>
              ) : null}
            </div>
          ))}
          {sqlArtifacts.map((art, idx) => (
            <SqlResultCard key={`h-sql-${idx}`} data={art.data as SqlResultData} title={art.title || "SQL Query"} />
          ))}
          {dqlArtifacts.map((art, idx) => (
            <DqlResultCard key={`h-dql-${idx}`} data={art.data as DqlResultData} title={art.title || "Dynatrace DQL"} />
          ))}
          {browserFrames.length > 0 ? <BrowserFrameViewer frames={browserFrames} /> : null}
          {metricArtifact ? <TelemetryChart series={metricArtifact} /> : null}

          {nonImageFiles.length > 0 ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              <strong style={{ fontSize: 12.5, color: "var(--ink-deep)" }}>Generated Files</strong>
              {nonImageFiles.map((sf) => (
                <SessionFileRow key={sf.id} file={sf} />
              ))}
            </div>
          ) : null}
        </div>
      </article>
    </div>
  );
}

export function HomeView({
  user,
  selectedTeam,
  selectedApp,
  showCallout,
  calloutKind,
  onCalloutYes,
  onCalloutNo,
  model,
  models,
  onModel,
  effort,
  onEffort,
  mode,
  onMode,
  onConfigureApp,
  onOpenWorkspace,
  onOpenTeamOnboarding,
  onOpenAppOnboarding,
}: {
  user: User;
  selectedTeam: Team | null;
  selectedApp: TeamApp | null;
  showCallout: boolean;
  calloutKind: "team" | "app" | null;
  onCalloutYes: () => void;
  onCalloutNo: () => void;
  model: string;
  models: ModelOption[];
  onModel: (ref: string) => void;
  effort: ReasoningEffort;
  onEffort: (next: ReasoningEffort) => void;
  mode: CopilotMode;
  onMode: (m: CopilotMode) => void;
  onConfigureApp: (app: TeamApp) => void;
  onOpenWorkspace: (app: TeamApp) => void;
  onOpenTeamOnboarding?: () => void;
  onOpenAppOnboarding?: () => void;
}) {
  const [prompt, setPrompt] = useState("");
  const [activeConvId, setActiveConvId] = useState<number | null>(null);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [promptGalleryOpen, setPromptGalleryOpen] = useState(false);
  const [splitOpen, setSplitOpen] = useState(true);
  const [activeHtmlFileId, setActiveHtmlFileId] = useState<number | null>(null);
  const [previewRevision, setPreviewRevision] = useState(0);
  const splitSidebar = useResizableSidebar({
    storageKey: "optimus-sidebar-w:home",
    defaultWidth: 420,
    minWidth: 320,
    maxWidth: 780,
    maxViewportRatio: 0.62,
    minLeftWidth: 360,
  });

  const isFirstComer = user.has_approved_team === false && !user.is_admin;
  void onOpenTeamOnboarding;
  void onOpenAppOnboarding;
  void onConfigureApp;
  void onOpenWorkspace;
  void selectedApp;
  const { data: featureFlags } = useSWR<FeatureFlagItem[]>("/api/features", apiGet);
  const dashboardStudioEnabled =
    (featureFlags?.find((f) => f.key === "first_comer_dashboard_studio")?.enabled ?? true) || !isFirstComer;
  const codeSandboxEnabled =
    (featureFlags?.find((f) => f.key === "first_comer_code_sandbox")?.enabled ?? true) || !isFirstComer;

  // Live streaming state for dedicated Prime Homepage Copilot
  const [streaming, setStreaming] = useState(false);
  const [livePrompt, setLivePrompt] = useState<string | null>(null);
  const [liveAttachments, setLiveAttachments] = useState<ChatAttachment[]>([]);
  const [liveMode, setLiveMode] = useState<CopilotMode | null>(null);
  const [streamText, setStreamText] = useState("");
  const [liveTools, setLiveTools] = useState<ToolTraceItem[]>([]);
  const [liveActivities, setLiveActivities] = useState<AgentActivityItem[]>([]);
  const [liveTodo, setLiveTodo] = useState<TodoPlanState | null>(null);
  const [liveArtifacts, setLiveArtifacts] = useState<Artifact[]>([]);
  const [liveActions, setLiveActions] = useState<PendingAction[]>([]);
  const [liveSessionPerms, setLiveSessionPerms] = useState<string[]>([]);
  const [streamError, setStreamError] = useState<string | null>(null);

  const abortRef = useRef<AbortController | null>(null);
  const composerShellRef = useRef<HTMLDivElement>(null);
  const composerRectRef = useRef<DOMRect | undefined>(undefined);
  const quickUploadRef = useRef<HTMLInputElement>(null);
  const scrollEndRef = useRef<HTMLDivElement>(null);

  const { mutate: mutateGlobal } = useSWRConfig();

  // Strictly Homepage-only Prime conversations (team_app_id IS NULL)
  const { data: homeConversations, mutate: mutateHomeConvs } = useSWR<ConversationSummary[]>(
    "/api/conversations?home_only=true",
    apiGet,
  );
  const { data: detail, mutate: mutateDetail } = useSWR<ConversationDetail>(
    activeConvId ? `/api/conversations/${activeConvId}` : null,
    apiGet,
  );

  const isChatOpen = Boolean(activeConvId || streaming || livePrompt || streamText || streamError);

  // Smooth Web Animations API FLIP choreography for the Chat Input Box sliding center <-> bottom dock
  useLayoutEffect(() => {
    const el = composerShellRef.current;
    if (!el) return;
    const nextRect = el.getBoundingClientRect();
    const prevRect = composerRectRef.current;
    composerRectRef.current = nextRect;
    if (!prevRect || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;

    const dy = prevRect.top - nextRect.top;
    const dx = prevRect.left + prevRect.width / 2 - (nextRect.left + nextRect.width / 2);
    if (Math.abs(dy) < 12 && Math.abs(dx) < 12) return;

    const anim = el.animate(
      [
        { transform: `translate(${dx}px, ${dy}px) scale(0.99)`, opacity: 0.94 },
        { transform: "translate(0, 0) scale(1)", opacity: 1 },
      ],
      { duration: 520, easing: "cubic-bezier(0.22, 1, 0.36, 1)" },
    );
    return () => anim.cancel();
  }, [isChatOpen]);

  useEffect(() => {
    if (isChatOpen) {
      scrollEndRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
    }
  }, [isChatOpen, detail?.messages.length, streamText, liveActivities.length, liveActions.length]);

  useEffect(() => {
    setMascotWorking("home", streaming);
    return () => setMascotWorking("home", false);
  }, [streaming]);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  function startNewChat() {
    abortRef.current?.abort();
    setActiveConvId(null);
    setLivePrompt(null);
    setLiveAttachments([]);
    setLiveMode(null);
    setStreamText("");
    setLiveTools([]);
    setLiveActivities([]);
    setLiveTodo(null);
    setLiveArtifacts([]);
    setLiveActions([]);
    setLiveSessionPerms([]);
    setStreamError(null);
    setStreaming(false);
    setActiveHtmlFileId(null);
    setSplitOpen(true);
  }

  async function ensureHomeConversation(): Promise<number> {
    if (activeConvId) return activeConvId;
    const created = await apiRequest<ConversationSummary>("POST", "/api/conversations", {
      team_id: selectedTeam?.id ?? null,
      team_app_id: null,
      title: "New conversation",
    });
    setActiveConvId(created.id);
    return created.id;
  }

  function handleSSEEvent(event: string, data: Record<string, unknown>) {
    if (event === "token") {
      setStreamText((prev) => prev + String(data.text ?? ""));
    } else if (event === "replace_text") {
      setStreamText(String(data.text ?? ""));
    } else if (event === "activity" && data.activity) {
      setLiveActivities((prev) => [...prev, data.activity as AgentActivityItem]);
    } else if (event === "todo_update" && data.todo) {
      setLiveTodo(data.todo as TodoPlanState);
    } else if (event === "tool_start") {
      setLiveTools((prev) => [
        ...prev,
        {
          id: String(data.id ?? ""),
          tool: String(data.tool ?? ""),
          source: String(data.source ?? "Tool"),
          agent: data.agent ? String(data.agent) : undefined,
          status: "running",
        },
      ]);
    } else if (event === "tool_result") {
      const id = String(data.id ?? "");
      const toolName = String(data.tool ?? "");
      const status = (data.status === "error" ? "error" : "ok") as ToolTraceItem["status"];
      setLiveTools((prev) => prev.map((t) => (t.id === id ? { ...t, status } : t)));
      if (data.artifact) {
        const art = data.artifact as Artifact;
        setLiveArtifacts((prev) => [...prev, art]);
        if (art.kind === "html_preview" && art.data) {
          const sf = (art.data as { file?: SessionFile }).file;
          if (sf?.id) {
            const isScratch = /(?:^|\/)(?:renderer-check|check-|test-|debug-|tmp-)|(?:-check|-test|-debug|-tmp)\.html?$/i.test(
              sf.filename || "",
            );
            if (!isScratch) {
              setActiveHtmlFileId(sf.id);
            }
            setSplitOpen(true);
          }
          setPreviewRevision((r) => r + 1);
        } else if (art.kind === "browser_frame") {
          setPreviewRevision((r) => r + 1);
        }
      }
      if (
        status === "ok" &&
        (toolName === "config_onboard_app" ||
          toolName === "config_offboard_app" ||
          toolName === "config_onboard_team" ||
          toolName === "config_request_join_team" ||
          toolName === "config_update_app")
      ) {
        void mutateGlobal(
          (key) =>
            typeof key === "string" &&
            (key.startsWith("/api/my-apps") ||
              key.startsWith("/api/teams") ||
              key.startsWith("/api/apps/") ||
              key.startsWith("/api/approvals")),
        );
      }
    } else if (event === "approval_required" && data.action) {
      setLiveActions((prev) => [...prev, data.action as PendingAction]);
      emitMascotStatus("Please Approve", "approval", 8000, { suppressNextComplete: true });
    } else if (event === "action_resolved") {
      const actionId = Number(data.action_id);
      const status = data.status as PendingAction["status"];
      setLiveActions((prev) => {
        const exists = prev.some((a) => a.id === actionId);
        if (exists) return prev.map((a) => (a.id === actionId ? { ...a, status } : a));
        return [
          ...prev,
          {
            id: actionId,
            conversation_id: activeConvId ?? 0,
            message_id: 0,
            tool: "",
            arguments: {},
            summary: "",
            status,
            created_at: "",
          },
        ];
      });
      if (data.artifact) {
        const art = data.artifact as Artifact;
        setLiveArtifacts((prev) => [...prev, art]);
        if (art.kind === "html_preview" && art.data) {
          const sf = (art.data as { file?: SessionFile }).file;
          if (sf?.id) {
            const isScratch = /(?:^|\/)(?:renderer-check|check-|test-|debug-|tmp-)|(?:-check|-test|-debug|-tmp)\.html?$/i.test(
              sf.filename || "",
            );
            if (!isScratch) {
              setActiveHtmlFileId(sf.id);
            }
            setSplitOpen(true);
          }
          setPreviewRevision((r) => r + 1);
        } else if (art.kind === "browser_frame") {
          setPreviewRevision((r) => r + 1);
        }
      }
      if (Array.isArray(data.session_permissions)) {
        setLiveSessionPerms(data.session_permissions as string[]);
      }
      if (status === "approved") {
        void mutateGlobal(
          (key) =>
            typeof key === "string" &&
            (key.startsWith("/api/my-apps") || key.startsWith("/api/teams") || key.startsWith("/api/apps/")),
        );
      }
    } else if (event === "done") {
      if (data.todo) {
        setLiveTodo(data.todo as TodoPlanState);
      }
      if (Array.isArray(data.session_permissions)) {
        setLiveSessionPerms(data.session_permissions as string[]);
      }
    } else if (event === "error") {
      setStreamError(String(data.message ?? "Prime encountered an error"));
      emitMascotStatus("Hit a snag — check details", "error", 8000, { suppressNextComplete: true });
    }
  }

  async function sendHomePrompt(text: string, files?: File[]) {
    if (streaming) return;
    const effectiveText = text.trim() || (files?.length ? "Analyze the attached screenshot(s) and file(s)." : "");
    if (!effectiveText && !files?.length) return;

    setPrompt("");
    setStreamError(null);
    setStreaming(true);
    setLivePrompt(effectiveText);
    setLiveAttachments([]);
    setLiveMode(mode);
    setStreamText("");
    setLiveTools([]);
    setLiveActivities([]);
    setLiveTodo(null);
    setLiveArtifacts([]);
    setLiveActions([]);

    const controller = new AbortController();
    abortRef.current = controller;

    try {
      const convId = await ensureHomeConversation();
      let attachmentIds: number[] = [];
      if (files && files.length > 0) {
        const fd = new FormData();
        for (const f of files) fd.append("files", f, f.name);
        const uploaded = await apiUploadForm<ChatAttachment[]>(`/api/conversations/${convId}/attachments`, fd);
        attachmentIds = uploaded.map((u) => u.id);
        setLiveAttachments(uploaded);
      }
      await streamSSE(
        `/api/conversations/${convId}/messages`,
        {
          prompt: effectiveText,
          mode,
          model,
          reasoning_effort: effort === "auto" ? null : effort,
          agent_slug: "prime",
          environment: "Production",
          attachment_ids: attachmentIds,
        },
        handleSSEEvent,
        controller.signal,
      );
      await Promise.all([mutateHomeConvs(), mutateDetail()]);
      setPreviewRevision((r) => r + 1);
    } catch (err) {
      if ((err as Error).name !== "AbortError") {
        setStreamError(err instanceof Error ? err.message : "Failed to run Prime");
      }
    } finally {
      setStreaming(false);
      setLivePrompt(null);
      setLiveAttachments([]);
      setLiveMode(null);
      setStreamText("");
      setLiveTools([]);
      setLiveActivities([]);
      setLiveArtifacts([]);
      setLiveActions([]);
      abortRef.current = null;
    }
  }

  async function decideAction(
    actionId: number,
    decision: ApprovalDecision,
    comment: string,
    options?: { approveAllPending?: boolean; rejectAllPending?: boolean },
  ) {
    if (streaming) return;
    const approved = decision !== "reject";
    emitMascotStatus(
      approved ? "Approved — working on it!" : "Action denied",
      approved ? "working" : "info",
      8000,
    );
    setStreaming(true);
    setStreamError(null);
    setStreamText("");
    setLiveTools([]);
    setLiveActivities([]);
    setLiveTodo(null);
    setLiveArtifacts([]);

    const controller = new AbortController();
    abortRef.current = controller;
    try {
      await streamSSE(
        `/api/actions/${actionId}/decide`,
        {
          approved,
          decision,
          comment,
          model,
          reasoning_effort: effort === "auto" ? null : effort,
          mode,
          agent_slug: "prime",
          approve_all_pending: Boolean(options?.approveAllPending),
          reject_all_pending: Boolean(options?.rejectAllPending),
        },
        handleSSEEvent,
        controller.signal,
      );
      await Promise.all([mutateHomeConvs(), mutateDetail()]);
      setPreviewRevision((r) => r + 1);
    } catch (err) {
      if ((err as Error).name !== "AbortError") {
        setStreamError(err instanceof Error ? err.message : "Failed to process approval");
      }
    } finally {
      setStreaming(false);
      setStreamText("");
      setLiveTools([]);
      setLiveActivities([]);
      setLiveArtifacts([]);
      setLiveActions([]);
      abortRef.current = null;
    }
  }

  async function togglePinConversation(conv: { id: number; pinned: boolean }) {
    await apiRequest("PATCH", `/api/conversations/${conv.id}`, { pinned: !conv.pinned });
    await Promise.all([mutateHomeConvs(), mutateDetail()]);
  }

  async function deleteConversation(conv: ConversationSummary) {
    await apiRequest("DELETE", `/api/conversations/${conv.id}`);
    if (activeConvId === conv.id) {
      startNewChat();
    }
    await mutateHomeConvs();
  }

  // Pair stored messages into clean turns
  const rawMsgs: ChatMessage[] = detail?.messages ?? [];
  const pairs: { userMsg: ChatMessage; assistantMsg?: ChatMessage; metaMsg?: ChatMessage; actions: PendingAction[] }[] = [];
  for (let i = 0; i < rawMsgs.length; i++) {
    const m = rawMsgs[i];
    if (m.role !== "user") continue;
    let assistantMsg: ChatMessage | undefined;
    let metaMsg: ChatMessage | undefined;
    const msgIdsInTurn = new Set<number>();
    for (let j = i + 1; j < rawMsgs.length; j++) {
      if (rawMsgs[j].role === "user") break;
      msgIdsInTurn.add(rawMsgs[j].id);
      if (rawMsgs[j].role === "assistant") {
        metaMsg = rawMsgs[j];
        if (rawMsgs[j].content.trim()) assistantMsg = rawMsgs[j];
      }
    }
    const turnActions = (detail?.actions ?? []).filter((a) => msgIdsInTurn.has(a.message_id));
    pairs.push({ userMsg: m, assistantMsg, metaMsg, actions: turnActions });
  }

  const sessionPermissions =
    liveSessionPerms.length > 0 ? liveSessionPerms : (detail?.conversation.session_permissions ?? []);
  const pendingApprovalActions = useMemo(() => {
    const byId = new Map<number, PendingAction>();
    for (const a of detail?.actions ?? []) byId.set(a.id, a);
    for (const a of liveActions) {
      const existing = byId.get(a.id);
      byId.set(a.id, existing ? { ...existing, ...a } : a);
    }
    return Array.from(byId.values()).filter((a) => a.status === "pending");
  }, [detail?.actions, liveActions]);

  const contextUsedTokens = useMemo(() => {
    const msgs = detail?.messages ?? [];
    if (msgs.length === 0 && !streamText && !livePrompt) return 0;
    let charCount = 4800; // base system prompt + active tool schemas
    for (const m of msgs) {
      charCount += (m.content?.length ?? 0) + (m.tool_calls ? JSON.stringify(m.tool_calls).length : 0);
    }
    if (livePrompt) charCount += livePrompt.length;
    if (streamText) charCount += streamText.length;
    return Math.ceil(charCount / 4);
  }, [detail?.messages, livePrompt, streamText]);
  const showLiveTurn = Boolean(streaming || livePrompt || streamText || liveActions.length > 0 || streamError);
  const lastStoredPrompt = pairs[pairs.length - 1]?.userMsg.content;
  const liveIsFollowUp = showLiveTurn && livePrompt && livePrompt !== lastStoredPrompt;

  // Gather all generated HTML dashboards & Playwright frames for the 70/30 Live Preview Studio
  const sessionHtmlFiles = useMemo(() => {
    const byId = new Map<number, SessionFile>();
    for (const sf of detail?.files ?? []) {
      if (/\.html?$/i.test(sf.filename)) byId.set(sf.id, sf);
    }
    for (const p of pairs) {
      const arts = p.assistantMsg?.meta?.artifacts ?? p.metaMsg?.meta?.artifacts ?? [];
      for (const a of arts) {
        if (a.kind === "html_preview" && a.data) {
          const sf = (a.data as { file?: SessionFile }).file;
          if (sf?.id) byId.set(sf.id, sf);
        }
      }
    }
    for (const a of liveArtifacts) {
      if (a.kind === "html_preview" && a.data) {
        const sf = (a.data as { file?: SessionFile }).file;
        if (sf?.id) byId.set(sf.id, sf);
      }
    }
    return Array.from(byId.values());
  }, [detail?.files, pairs, liveArtifacts]);

  const sessionBrowserFrames = useMemo(() => {
    const out: BrowserFrameData[] = [];
    const seen = new Set<string>();
    for (const p of pairs) {
      const arts = p.assistantMsg?.meta?.artifacts ?? p.metaMsg?.meta?.artifacts ?? [];
      for (const a of arts) {
        if (a.kind === "browser_frame" && a.data) {
          const fr = a.data as BrowserFrameData;
          const k = `${fr.step}-${fr.file?.id}`;
          if (!seen.has(k)) {
            seen.add(k);
            out.push(fr);
          }
        }
      }
    }
    for (const a of liveArtifacts) {
      if (a.kind === "browser_frame" && a.data) {
        const fr = a.data as BrowserFrameData;
        const k = `${fr.step}-${fr.file?.id}`;
        if (!seen.has(k)) {
          seen.add(k);
          out.push(fr);
        }
      }
    }
    return out;
  }, [pairs, liveArtifacts]);

  const showSplitStudio = Boolean(isChatOpen && splitOpen && sessionHtmlFiles.length > 0);

  function openSavedConversation(id: number) {
    abortRef.current?.abort();
    setStreaming(false);
    setLivePrompt(null);
    setStreamText("");
    setLiveActivities([]);
    setLiveTodo(null);
    setLiveArtifacts([]);
    setLiveActions([]);
    setStreamError(null);
    setActiveHtmlFileId(null);
    setSplitOpen(true);
    setActiveConvId(id);
  }

  function handleQuickFileUpload(files: FileList | null) {
    if (!files || files.length === 0) return;
    const picked = Array.from(files).slice(0, 4);
    const primary = picked[0];
    const lower = primary.name.toLowerCase();
    onMode("Agent");
    if (lower.endsWith(".pdf")) {
      void sendHomePrompt(
        `Build an animated interactive infographic dashboard (\`dashboard.html\`) from \`${primary.name}\` using \`generate_html_dashboard\` with \`style='infographic'\` and key highlights, then visually verify it.`,
        picked,
      );
    } else if (/\.(csv|xlsx|xlsm|xls|json)$/i.test(lower)) {
      void sendHomePrompt(
        `Build an animated interactive HTML dashboard (\`dashboard.html\`) from \`${primary.name}\` using \`generate_html_dashboard\` with charts, filters, and key insights, then visually verify it.`,
        picked,
      );
    } else {
      void sendHomePrompt(
        `Analyze \`${primary.name}\` and provide a structured executive summary of the key findings.`,
        picked,
      );
    }
    if (quickUploadRef.current) quickUploadRef.current.value = "";
  }

  function focusComposerWith(prefill: string, targetMode: CopilotMode = "Agent") {
    onMode(targetMode);
    setPrompt(prefill);
    window.setTimeout(() => {
      const ta = composerShellRef.current?.querySelector<HTMLTextAreaElement>("textarea");
      if (ta) {
        ta.focus();
        ta.setSelectionRange(ta.value.length, ta.value.length);
      }
    }, 30);
  }

  const hourNow = new Date().getHours();
  const timeGreeting = hourNow < 12 ? "Good morning" : hourNow < 18 ? "Good afternoon" : "Good evening";
  const firstName = user.name.split(" ")[0] || "there";

  // Top 3 conversations for "Jump back in" (pinned first, then most recently updated)
  const resumeConvs = useMemo(() => {
    const list = [...(homeConversations ?? [])];
    list.sort((a, b) => {
      if (a.pinned !== b.pinned) return a.pinned ? -1 : 1;
      return new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime();
    });
    return list.slice(0, 3);
  }, [homeConversations]);

  const composerNode = (
    <div ref={composerShellRef} className={`home-composer-shell${isChatOpen ? " is-docked" : ""}`}>
      <Composer
        value={prompt}
        onChange={setPrompt}
        onSubmit={(p, files) => void sendHomePrompt(p, files)}
        onStop={() => abortRef.current?.abort()}
        streaming={streaming}
        lockAgent="prime"
        compact={showSplitStudio}
        onOpenHistory={isChatOpen ? undefined : () => setHistoryOpen(true)}
        historyCount={homeConversations?.length ?? 0}
        model={model}
        models={models}
        onModel={onModel}
        effort={effort}
        onEffort={onEffort}
        mode={mode}
        onMode={onMode}
        pendingActions={pendingApprovalActions}
        onDecideAction={decideAction}
        contextUsedTokens={contextUsedTokens}
        placeholder={
          isFirstComer
            ? "Ask how Optimus works, request a team, or drop a CSV / Excel / PDF file…"
            : "Ask Prime anything, paste a screenshot, or drop a CSV / Excel / PDF file…"
        }
      />
    </div>
  );

  return (
    <main className={`home-page dot-canvas${isChatOpen ? " is-chat-open" : ""}`}>
      {!showSplitStudio ? <HomeAmbientBackdrop subtle={isChatOpen} /> : null}
      {!isChatOpen ? (
        <div className="home-container home-idle-stage">
          {/* Standout Mascot Speech-Bubble Spotlight directly beneath centered navbar Mascot */}
          {showCallout && calloutKind ? (
            <div className="mascot-callout-wrap">
              <div className="mascot-callout" role="region" aria-label="Prime onboarding suggestion">
                <div className="callout-nub" />
                <span className="callout-icon-badge" aria-hidden="true">
                  <Icon name={calloutKind === "team" ? "team" : "app"} size={20} />
                </span>
                <div className="callout-copy">
                  <span className="callout-eyebrow">
                    <Icon name="sparkle" size={10} />
                    {calloutKind === "team" ? "GETTING STARTED" : "NEXT STEP"}
                  </span>
                  <strong>
                    {calloutKind === "team"
                      ? "You don’t have any team yet — want me to help onboard?"
                      : "You don’t have any App onboarded — want to configure one?"}
                  </strong>
                  <p>
                    {calloutKind === "team"
                      ? "I’ll walk you through creating a team or joining one from Pfizer’s directory."
                      : `Search ServiceNow CMDB by CI-ID or name to link an app to ${selectedTeam?.name ?? "your team"}.`}
                  </p>
                </div>
                <div className="callout-actions">
                  <button type="button" className="callout-btn-primary" onClick={onCalloutYes}>
                    Yes, get started <Icon name="arrow" size={14} />
                  </button>
                  <button type="button" className="callout-btn-ghost" onClick={onCalloutNo}>
                    Not now
                  </button>
                </div>
              </div>
            </div>
          ) : null}

          {/* Hidden quick-upload input triggered by "Upload CSV / PDF" chip */}
          <input
            ref={quickUploadRef}
            type="file"
            accept=".csv,.xlsx,.xlsm,.xls,.pdf,.json,.png,.jpg,.jpeg,.webp,.sql,.txt,.md"
            multiple
            style={{ display: "none" }}
            aria-label="Upload data file to build dashboard"
            onChange={(e) => handleQuickFileUpload(e.target.files)}
          />

          {/* Centered Prime Command Hero & Action Chips */}
          <section className="home-hero home-hero-enter">
            <div className="home-greeting-line">
              <span>
                {timeGreeting}, <strong>{firstName}</strong>
              </span>
            </div>

            <h1>
              {isFirstComer ? (
                <>
                  Welcome to <em>Optimus</em>, {firstName}
                </>
              ) : (
                <>
                  How can <em>Prime</em> help you today?
                </>
              )}
            </h1>

            {composerNode}

            {isFirstComer ? (
              <div className="starter-chips home-quick-chips" role="group" aria-label="Quick actions">
                {dashboardStudioEnabled ? (
                  <button
                    type="button"
                    className="starter-chip is-icon is-cobalt"
                    onClick={() => quickUploadRef.current?.click()}
                  >
                    <Icon name="paperclip" size={13} /> Upload CSV / Excel / PDF
                  </button>
                ) : null}
                {dashboardStudioEnabled ? (
                  <button
                    type="button"
                    className="starter-chip is-icon is-teal"
                    onClick={() =>
                      focusComposerWith(
                        "Build an animated interactive HTML operations dashboard (`dashboard.html`) showcasing quarterly service availability, MTTR trends, P1/P2 incident counts by region, and SLA compliance with interactive filters and visual verification.",
                        "Agent",
                      )
                    }
                  >
                    <Icon name="layout" size={13} /> Sample dashboard
                  </button>
                ) : null}
                <button
                  type="button"
                  className="starter-chip is-icon"
                  onClick={() =>
                    focusComposerWith(
                      "Explain how Optimus works, how to create or join a team, how app onboarding and configuration work, and who to contact for approvals.",
                      "Ask",
                    )
                  }
                >
                  <Icon name="sparkle" size={13} /> How Optimus works
                </button>
                <button
                  type="button"
                  className="starter-chip is-icon"
                  onClick={() =>
                    focusComposerWith(
                      "Show me the Pfizer support teams available to join and help me submit a join request.",
                      "Agent",
                    )
                  }
                >
                  <Icon name="team" size={13} /> Join a team
                </button>
                {codeSandboxEnabled ? (
                  <button
                    type="button"
                    className="starter-chip is-icon"
                    onClick={() =>
                      focusComposerWith(
                        "What safe Python data analysis and report generation can I run inside my isolated session sandbox?",
                        "Ask",
                      )
                    }
                  >
                    <Icon name="code" size={13} /> Python sandbox
                  </button>
                ) : null}
                <button
                  type="button"
                  className="starter-chip-more"
                  onClick={() => setPromptGalleryOpen(true)}
                >
                  Show more <Icon name="arrow" size={12} />
                </button>
              </div>
            ) : (
              <div className="starter-chips home-quick-chips" role="group" aria-label="Quick actions">
                <button
                  type="button"
                  className="starter-chip is-icon is-cobalt"
                  onClick={() => quickUploadRef.current?.click()}
                >
                  <Icon name="paperclip" size={13} /> Upload CSV / PDF
                </button>
                <button
                  type="button"
                  className="starter-chip is-icon is-teal"
                  onClick={() =>
                    focusComposerWith(
                      "Build an animated interactive HTML operations dashboard (`dashboard.html`) showcasing quarterly service availability, MTTR trends, P1/P2 incident counts by region, and SLA compliance with interactive filters and visual verification.",
                      "Agent",
                    )
                  }
                >
                  <Icon name="layout" size={13} /> Sample dashboard
                </button>
                <button
                  type="button"
                  className="starter-chip is-icon"
                  onClick={() =>
                    focusComposerWith(
                      "/presentation Create an interactive 16:9 animated HTML presentation (`presentation.html`) summarizing a quarterly application reliability & SLA review with KPI metrics, root-cause highlights, and action plan.",
                      "Agent",
                    )
                  }
                >
                  <Icon name="layers" size={13} /> Build slide deck
                </button>
                <button
                  type="button"
                  className="starter-chip is-icon"
                  onClick={() =>
                    focusComposerWith(
                      "Open https:// in the built-in browser, capture a screenshot, and summarize key content and page health.",
                      "Agent",
                    )
                  }
                >
                  <Icon name="globe" size={13} /> Research a website
                </button>
                <button
                  type="button"
                  className="starter-chip is-icon"
                  onClick={() =>
                    focusComposerWith(
                      "Compare Top-N window functions in MSSQL (T-SQL), Oracle, and PostgreSQL with clean copyable SQL examples.",
                      "Ask",
                    )
                  }
                >
                  <Icon name="database" size={13} /> SQL / DQL helper
                </button>
                <button
                  type="button"
                  className="starter-chip is-icon"
                  onClick={() =>
                    focusComposerWith(
                      "What is Pfizer's standard P1 incident triage workflow and SLA escalation cadence?",
                      "Ask",
                    )
                  }
                >
                  <Icon name="activity" size={13} /> Triage incident
                </button>
                <button
                  type="button"
                  className="starter-chip-more"
                  onClick={() => setPromptGalleryOpen(true)}
                >
                  Show more <Icon name="arrow" size={12} />
                </button>
              </div>
            )}
          </section>

          {/* Compact High-Retention Dock: Jump Back In */}
          {resumeConvs.length > 0 ? (
            <div className="home-retention-dock">
              <section className="home-dock-section" aria-label="Jump back in">
                <div className="home-dock-head">
                  <span className="home-dock-label">Jump back in</span>
                  <button type="button" className="home-dock-link" onClick={() => setHistoryOpen(true)}>
                    All history ({homeConversations?.length ?? resumeConvs.length}) <Icon name="arrow" size={12} />
                  </button>
                </div>

                <div className="home-resume-grid">
                  {resumeConvs.map((conv) => (
                    <button
                      key={conv.id}
                      type="button"
                      className="home-resume-card"
                      onClick={() => openSavedConversation(conv.id)}
                    >
                      <div className="home-resume-top">
                        <span
                          className={`home-resume-icon${conv.has_html ? " is-html" : conv.pinned ? " is-pin" : ""}`}
                        >
                          <Icon name={conv.has_html ? "layout" : conv.pinned ? "pin" : "chat"} size={12} />
                        </span>
                        <strong className="home-resume-title">{conv.title || "Untitled conversation"}</strong>
                      </div>
                      <p className="home-resume-preview">
                        {conv.preview || "Open to continue where you left off."}
                      </p>
                      <div className="home-resume-foot">
                        <span>{formatRelativeTime(conv.updated_at)}</span>
                        <div style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
                          {conv.has_html ? <span className="home-resume-tag is-html">Interactive</span> : null}
                          {conv.pending_actions > 0 ? (
                            <span className="home-resume-tag is-warn">Approval</span>
                          ) : conv.pinned ? (
                            <span className="home-resume-tag is-pin">Pinned</span>
                          ) : null}
                        </div>
                      </div>
                    </button>
                  ))}
                </div>
              </section>
            </div>
          ) : null}
        </div>
      ) : (
        /* Active Homepage Chat Stage: Resizable Live Preview Studio (Left Preview · Right Copilot) OR Centered Chat */
        <div
          className={showSplitStudio ? "home-split-shell" : "home-chat-layout"}
          style={
            showSplitStudio
              ? ({ ["--copilot-w" as string]: `${splitSidebar.width}px` } as CSSProperties)
              : undefined
          }
        >
          {showSplitStudio ? (
            <>
              <HtmlPreviewPane
                htmlFiles={sessionHtmlFiles}
                browserFrames={sessionBrowserFrames}
                activeFileId={activeHtmlFileId}
                refreshKey={previewRevision}
                onSelectFile={setActiveHtmlFileId}
                onClose={() => setSplitOpen(false)}
              />
              <SidebarResizeHandle label="Resize Prime Copilot sidebar" {...splitSidebar} />
            </>
          ) : null}

          <div className={showSplitStudio ? "home-split-chat" : "home-chat-layout"}>
            <div className="home-chat-topbar">
              <div className="home-chat-topbar-inner">
                <div style={{ display: "flex", alignItems: "center", gap: 10, minWidth: 0 }}>
                  <button type="button" className="btn-back" onClick={startNewChat}>
                    <Icon name="back" size={14} /> New chat
                  </button>
                  <span className="pill pill-pfizer" style={{ fontSize: 11, padding: "2px 9px" }}>
                    ★ Prime
                  </span>
                  <strong
                    style={{
                      fontSize: 14,
                      color: "var(--ink-deep)",
                      overflow: "hidden",
                      textOverflow: "ellipsis",
                      whiteSpace: "nowrap",
                    }}
                  >
                    {detail?.conversation.title || livePrompt || "Prime Conversation"}
                  </strong>
                </div>

                <div style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                  {sessionHtmlFiles.length > 0 && !showSplitStudio ? (
                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      onClick={() => setSplitOpen(true)}
                      title="Open 70/30 Live HTML Preview Canvas"
                    >
                      <Icon name="layout" size={13} /> Live Preview
                    </button>
                  ) : null}
                  {detail ? (
                    <button
                      type="button"
                      className={`btn-icon${detail.conversation.pinned ? " is-active" : ""}`}
                      onClick={() => void togglePinConversation(detail.conversation)}
                      aria-pressed={detail.conversation.pinned}
                      aria-label={detail.conversation.pinned ? "Unpin conversation" : "Pin conversation"}
                      title={detail.conversation.pinned ? "Unpin" : "Pin conversation"}
                    >
                      <Icon name="pin" size={14} />
                    </button>
                  ) : null}
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={() => setHistoryOpen(true)}
                  >
                    <Icon name="history" size={14} /> History ({homeConversations?.length ?? 0})
                  </button>
                </div>
              </div>
            </div>

            <div className="home-chat-scroll" aria-live="polite">
              <div className="home-chat-thread">
                {pairs.map((p, idx) => {
                  const isLastPair = idx === pairs.length - 1;
                  const isStreamingThis = Boolean(showLiveTurn && !liveIsFollowUp && isLastPair);
                  const meta = p.assistantMsg?.meta ?? p.metaMsg?.meta ?? {};
                  return (
                    <PrimeTurnCard
                      key={p.userMsg.id}
                      prompt={p.userMsg.content}
                      attachments={p.userMsg.meta?.attachments}
                      content={isStreamingThis ? streamText : (p.assistantMsg?.content ?? "")}
                      mode={(isStreamingThis ? (liveMode ?? mode) : (meta.mode ?? p.userMsg.meta?.mode ?? mode)) as CopilotMode}
                      model={isStreamingThis ? model : (meta.model ?? p.userMsg.meta?.model ?? model)}
                      activities={isStreamingThis ? liveActivities : (meta.activities ?? [])}
                      todo={isStreamingThis ? liveTodo : (meta.todo ?? null)}
                      toolTrace={isStreamingThis ? liveTools : (meta.tool_trace ?? [])}
                      artifacts={isStreamingThis ? liveArtifacts : (meta.artifacts ?? [])}
                      actions={isStreamingThis && liveActions.length ? liveActions : p.actions}
                      files={isLastPair ? (detail?.files ?? []) : []}
                      sessionPermissions={isLastPair ? sessionPermissions : []}
                      streaming={isStreamingThis && streaming}
                      error={isStreamingThis ? streamError : null}
                      onDecideAction={decideAction}
                      onOpenHtmlPreview={(sf) => {
                        setActiveHtmlFileId(sf.id);
                        setSplitOpen(true);
                      }}
                    />
                  );
                })}

                {liveIsFollowUp || (showLiveTurn && pairs.length === 0) ? (
                  <PrimeTurnCard
                    prompt={livePrompt || "Investigating…"}
                    attachments={liveAttachments}
                    content={streamText}
                    mode={liveMode ?? mode}
                    model={model}
                    activities={liveActivities}
                    todo={liveTodo}
                    toolTrace={liveTools}
                    artifacts={liveArtifacts}
                    actions={liveActions}
                    files={detail?.files ?? []}
                    sessionPermissions={sessionPermissions}
                    streaming={streaming}
                    error={streamError}
                    onDecideAction={decideAction}
                    onOpenHtmlPreview={(sf) => {
                      setActiveHtmlFileId(sf.id);
                      setSplitOpen(true);
                    }}
                  />
                ) : null}
                <div ref={scrollEndRef} />
              </div>
            </div>

            <div className="home-composer-dock">
              <div className="home-composer-dock-inner">
                {composerNode}
              </div>
            </div>
          </div>
        </div>
      )}

      {historyOpen ? (
        <HomeHistoryModal
          conversations={homeConversations ?? []}
          activeConvId={activeConvId}
          onSelect={openSavedConversation}
          onTogglePin={(c) => void togglePinConversation(c)}
          onDelete={(c) => void deleteConversation(c)}
          onNewChat={startNewChat}
          onClose={() => setHistoryOpen(false)}
        />
      ) : null}

      <PromptLibraryModal
        open={promptGalleryOpen}
        onClose={() => setPromptGalleryOpen(false)}
        onUsePrompt={(text, m) => focusComposerWith(text, m)}
      />
    </main>
  );
}
