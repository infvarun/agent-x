import { lazy, Suspense, useDeferredValue, useEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from "react";
import useSWR, { useSWRConfig } from "swr";
import { apiGet, apiRequest, apiUploadForm, formatRelativeTime, streamSSE } from "../api";
import type {
  AgentActivityItem,
  AgentDefinition,
  ApprovalDecision,
  Artifact,
  ChatAttachment,
  ChatMessage,
  ConversationDetail,
  ConversationSummary,
  CopilotMode,
  EnvConnection,
  EnvironmentName,
  Incident,
  ModelOption,
  PendingAction,
  ReasoningEffort,
  SessionFile,
  Team,
  TeamApp,
  TodoPlanState,
  ToolTraceItem,
  User,
  WorkspaceSnapshot,
} from "../types";
import { Composer } from "../components/Composer";
import { Icon } from "../components/Icons";
import { PromptLibraryModal } from "../components/PromptLibraryModal";
import { SidebarResizeHandle, useResizableSidebar } from "../components/ResizeHandle";
import {
  CopilotActivityTimeline,
  ResultView,
  UserAttachmentsStrip,
  type ActiveTurnView,
  type ResultTab,
} from "../components/ResultView";
import { TelemetryChart } from "../components/TelemetryChart";
import { emitMascotStatus, setMascotWorking } from "../lib/mascotBus";

const MarkdownBody = lazy(() => import("../components/MarkdownBody"));

type BoardTab = "Incidents" | "Dynatrace" | "Changes" | "Requests" | "Runbook";
type IncidentFilter = "All incidents" | "Assigned to me" | "Created by me";
type PanelTab = "Chat" | "Pinned" | "History";

function priorityPill(priority: string) {
  if (priority.startsWith("1") || priority.startsWith("2")) return "pill-coral";
  if (priority.startsWith("3")) return "pill-yellow";
  return "pill-neutral";
}

function statePill(state: string) {
  const s = state.toLowerCase();
  if (s === "resolved" || s === "closed") return "pill-success";
  if (s === "in progress" || s === "scheduled" || s === "authorize") return "pill-pfizer";
  if (s === "on hold" || s === "assess") return "pill-orange";
  return "pill-neutral";
}

function greetingForHour(hour: number) {
  if (hour < 12) return "morning";
  if (hour < 18) return "afternoon";
  return "evening";
}

export function WorkspaceView({
  user,
  team,
  app,
  agents,
  agentSlug,
  onAgentSlug,
  model,
  models,
  onModel,
  effort,
  onEffort,
  mode,
  onMode,
  mascot,
  onChatActiveChange,
  onBack,
  onConfigure,
  onSetupRequest,
}: {
  user: User;
  team: Team | null;
  app: TeamApp | null;
  agents: AgentDefinition[];
  agentSlug: string;
  onAgentSlug: (slug: string) => void;
  model: string;
  models: ModelOption[];
  onModel: (ref: string) => void;
  effort: ReasoningEffort;
  onEffort: (next: ReasoningEffort) => void;
  mode: CopilotMode;
  onMode: (mode: CopilotMode) => void;
  mascot?: ReactNode;
  onChatActiveChange?: (active: boolean) => void;
  onBack: () => void;
  onConfigure: (app: TeamApp) => void;
  onSetupRequest: () => void;
}) {
  const [environment, setEnvironment] = useState<EnvironmentName>("Production");
  const [boardTab, setBoardTab] = useState<BoardTab>("Incidents");
  const [incidentFilter, setIncidentFilter] = useState<IncidentFilter>("All incidents");
  const [search, setSearch] = useState("");
  const deferredSearch = useDeferredValue(search);
  const [metric, setMetric] = useState("response_time");
  const [selectedIncidentNumber, setSelectedIncidentNumber] = useState<string | null>(null);

  // Shared Conversation & Live Streaming Result state
  const [panelTab, setPanelTab] = useState<PanelTab>("Chat");
  const [input, setInput] = useState("");
  const [promptGalleryOpen, setPromptGalleryOpen] = useState(false);

  function prefillComposer(text: string, targetMode?: CopilotMode, targetAgent?: string) {
    if (targetMode) onMode(targetMode);
    if (targetAgent) onAgentSlug(targetAgent);
    setInput(text);
    window.setTimeout(() => {
      const ta = document.querySelector<HTMLTextAreaElement>(".workspace-chat-col textarea");
      if (ta) {
        ta.focus();
        ta.setSelectionRange(ta.value.length, ta.value.length);
      }
    }, 30);
  }
  const [activeConvId, setActiveConvId] = useState<number | null>(null);
  const [selectedMsgId, setSelectedMsgId] = useState<number | null>(null);
  const [streaming, setStreaming] = useState(false);
  const [livePrompt, setLivePrompt] = useState<string | null>(null);
  const [liveAttachments, setLiveAttachments] = useState<ChatAttachment[]>([]);
  const [liveMode, setLiveMode] = useState<CopilotMode | null>(null);
  const [liveAgentName, setLiveAgentName] = useState<string | null>(null);
  const [streamText, setStreamText] = useState("");
  const [liveTools, setLiveTools] = useState<ToolTraceItem[]>([]);
  const [liveActivities, setLiveActivities] = useState<AgentActivityItem[]>([]);
  const [liveTodo, setLiveTodo] = useState<TodoPlanState | null>(null);
  const [liveArtifacts, setLiveArtifacts] = useState<Artifact[]>([]);
  const [liveActions, setLiveActions] = useState<PendingAction[]>([]);
  const [liveSessionPerms, setLiveSessionPerms] = useState<string[]>([]);
  const [streamError, setStreamError] = useState<string | null>(null);
  const [visPickerTurn, setVisPickerTurn] = useState<ActiveTurnView | null>(null);
  const [visStreaming, setVisStreaming] = useState(false);
  const [requestedTab, setRequestedTab] = useState<ResultTab | null>(null);
  const [requestedTabSeq, setRequestedTabSeq] = useState(0);
  const [visRefreshKey, setVisRefreshKey] = useState(0);
  const copilotSidebar = useResizableSidebar({
    storageKey: "optimus-sidebar-w:workspace-v2",
    defaultWidth: 500,
    minWidth: 470,
    maxWidth: 760,
    maxViewportRatio: 0.58,
    minLeftWidth: 360,
  });

  const abortRef = useRef<AbortController | null>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const visKeepSolutionMsgIdRef = useRef<number | null>(null);
  const sidebarPanelRef = useRef<HTMLElement>(null);

  function focusResultTab(next: ResultTab) {
    setRequestedTab(next);
    setRequestedTabSeq((n) => n + 1);
  }

  const { mutate: mutateGlobal } = useSWRConfig();

  const snapshotUrl = app
    ? `/api/apps/${app.id}/workspace?environment=${environment}&metric=${metric}&hours=6`
    : null;
  const { data: snap, isLoading, mutate: refreshSnapshot } = useSWR<WorkspaceSnapshot>(snapshotUrl, apiGet);

  const convListUrl = app
    ? `/api/conversations?team_app_id=${app.id}`
    : team
      ? `/api/conversations?team_id=${team.id}`
      : "/api/conversations";
  const { data: conversations, mutate: mutateConversations } = useSWR<ConversationSummary[]>(convListUrl, apiGet);
  const { data: detail, mutate: mutateDetail } = useSWR<ConversationDetail>(
    activeConvId ? `/api/conversations/${activeConvId}` : null,
    apiGet,
  );

  const appEnvs =
    app?.environments && app.environments.length > 0
      ? app.environments
      : [
          { id: "env-production", name: "Production", color: "#0000c9" },
          { id: "env-staging", name: "Staging", color: "#d97706" },
        ];
  const appAgentsUrl = app
    ? `/api/agents?app_id=${app.id}${team ? `&team_id=${team.id}` : ""}`
    : team
      ? `/api/agents?team_id=${team.id}`
      : null;
  const { data: scopedAgents } = useSWR<AgentDefinition[]>(appAgentsUrl, apiGet);
  const allWorkspaceAgents = scopedAgents && scopedAgents.length > 0 ? scopedAgents : agents;

  const appEnabledAgents = (() => {
    const allowed = app?.config?.enabled_agents;
    if (!Array.isArray(allowed) || allowed.length === 0) return allWorkspaceAgents;
    const set = new Set(allowed);
    set.add("prime");
    set.add("visualizer");
    // Always keep custom agents explicitly scoped to this team or application selectable in Command Center
    return allWorkspaceAgents.filter(
      (a) =>
        set.has(a.slug) ||
        (a.kind === "custom" && (a.scope_app_id === app?.id || (team && a.scope_team_id === team.id))),
    );
  })();
  const activeAgentObj =
    appEnabledAgents.find((a) => a.slug === agentSlug) || allWorkspaceAgents.find((a) => a.slug === agentSlug);

  // Reset conversation & default environment when switching apps
  useEffect(() => {
    abortRef.current?.abort();
    setActiveConvId(null);
    if (app?.environments && app.environments.length > 0 && !app.environments.some((e) => e.name === environment)) {
      setEnvironment(app.environments[0].name);
    }
    setSelectedMsgId(null);
    setLivePrompt(null);
    setLiveMode(null);
    setLiveAgentName(null);
    setStreamText("");
    setLiveTools([]);
    setLiveActivities([]);
    setLiveTodo(null);
    setLiveArtifacts([]);
    setLiveActions([]);
    setLiveSessionPerms([]);
    setStreamError(null);
    setStreaming(false);
    setVisPickerTurn(null);
    setVisStreaming(false);
    visKeepSolutionMsgIdRef.current = null;
    setSelectedIncidentNumber(null);
    setPanelTab("Chat");
    onChatActiveChange?.(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [app?.id]);

  useEffect(() => {
    if (panelTab === "Chat") {
      endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
    }
  }, [
    panelTab,
    detail?.messages.length,
    streamText,
    liveTools.length,
    liveActivities.length,
    liveActions.length,
    visPickerTurn,
  ]);

  useEffect(() => {
    setMascotWorking("workspace", streaming);
    return () => setMascotWorking("workspace", false);
  }, [streaming]);

  const allIncidents = snap?.incidents ?? [];
  const selectedIncident: Incident | null =
    selectedIncidentNumber ? allIncidents.find((i) => i.number === selectedIncidentNumber) ?? null : null;
  const openProblems = (snap?.dynatrace.problems ?? []).filter((p) => p.status === "OPEN");

  const filteredIncidents = allIncidents.filter((inc) => {
    if (incidentFilter === "Assigned to me" && inc.assigned_to.toLowerCase() !== user.name.toLowerCase()) return false;
    if (incidentFilter === "Created by me" && inc.opened_by.toLowerCase() !== user.name.toLowerCase()) return false;
    const q = deferredSearch.trim().toLowerCase();
    if (!q) return true;
    return `${inc.number} ${inc.short_description} ${inc.priority} ${inc.state} ${inc.assigned_to}`
      .toLowerCase()
      .includes(q);
  });

  function startOver() {
    abortRef.current?.abort();
    setActiveConvId(null);
    setSelectedMsgId(null);
    setLivePrompt(null);
    setLiveMode(null);
    setLiveAgentName(null);
    setStreamText("");
    setLiveTools([]);
    setLiveActivities([]);
    setLiveTodo(null);
    setLiveArtifacts([]);
    setLiveActions([]);
    setLiveSessionPerms([]);
    setStreamError(null);
    setStreaming(false);
    setVisPickerTurn(null);
    setVisStreaming(false);
    visKeepSolutionMsgIdRef.current = null;
    setSelectedIncidentNumber(null);
    setPanelTab("Chat");
    onChatActiveChange?.(false);
  }

  async function ensureConversation(): Promise<number> {
    if (activeConvId) return activeConvId;
    const created = await apiRequest<ConversationSummary>("POST", "/api/conversations", {
      team_id: team?.id ?? null,
      team_app_id: app?.id ?? null,
      title: "New conversation",
    });
    setActiveConvId(created.id);
    return created.id;
  }

  function handleSSEEvent(event: string, data: Record<string, unknown>) {
    if (event === "start") {
      if (data.agent) setLiveAgentName(String(data.agent));
    } else if (event === "token") {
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
      if (data.artifact) setLiveArtifacts((prev) => [...prev, data.artifact as Artifact]);
      if (
        status === "ok" &&
        (toolName === "generate_solution_visual" ||
          toolName === "generate_html_dashboard" ||
          toolName === "update_html_dashboard" ||
          toolName === "generate_html_presentation")
      ) {
        setVisRefreshKey((n) => n + 1);
        focusResultTab("Visualize");
      }
      if (
        status === "ok" &&
        (toolName === "config_onboard_app" ||
          toolName === "config_offboard_app" ||
          toolName === "config_onboard_team" ||
          toolName === "config_update_app")
      ) {
        void refreshSnapshot();
        void mutateGlobal(
          (key) =>
            typeof key === "string" &&
            (key.startsWith("/api/my-apps") || key.startsWith("/api/teams") || key.startsWith("/api/apps/")),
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
      if (data.artifact) setLiveArtifacts((prev) => [...prev, data.artifact as Artifact]);
      if (Array.isArray(data.session_permissions)) {
        setLiveSessionPerms(data.session_permissions as string[]);
      }
      if (status === "approved") {
        void refreshSnapshot();
        void mutateGlobal(
          (key) =>
            typeof key === "string" &&
            (key.startsWith("/api/my-apps") || key.startsWith("/api/teams") || key.startsWith("/api/apps/")),
        );
      }
    } else if (event === "done") {
      const keepId = visKeepSolutionMsgIdRef.current;
      if (keepId) {
        setSelectedMsgId(keepId);
        setVisRefreshKey((n) => n + 1);
        focusResultTab("Visualize");
        visKeepSolutionMsgIdRef.current = null;
      } else if (data.message_id) {
        setSelectedMsgId(Number(data.message_id));
      }
      if (Array.isArray(data.session_permissions)) {
        setLiveSessionPerms(data.session_permissions as string[]);
      }
    } else if (event === "error") {
      setStreamError(String(data.message ?? "Agent error"));
      emitMascotStatus("Hit a snag — check details", "error", 8000, { suppressNextComplete: true });
    }
  }

  async function sendPrompt(
    prompt: string,
    modeOverride?: CopilotMode,
    agentOverride?: string,
    files?: File[],
    options?: { keepSolutionFocus?: boolean },
  ) {
    if (streaming) return;
    const effectiveText = prompt.trim() || (files?.length ? "Analyze the attached screenshot(s) and file(s)." : "");
    if (!effectiveText && !files?.length) return;
    const effectiveMode = modeOverride ?? mode;
    const effectiveAgent = agentOverride ?? agentSlug;
    const agentObj = agents.find((a) => a.slug === effectiveAgent);

    // If invoking Visualizer Agent while a solution turn already exists in this conversation,
    // keep Solution Overview pinned to that solution while Visualize renders the live graphic!
    const priorSolutionPair = [...pairs]
      .reverse()
      .find((p) => p.assistantMsg && (p.assistantMsg.meta?.agent_slug || "prime") !== "visualizer");
    const keepSolution =
      Boolean(options?.keepSolutionFocus || (effectiveAgent === "visualizer" && priorSolutionPair?.assistantMsg?.id));
    if (keepSolution && priorSolutionPair?.assistantMsg?.id) {
      visKeepSolutionMsgIdRef.current = selectedMsgId ?? priorSolutionPair.assistantMsg.id;
      setVisStreaming(true);
      focusResultTab("Visualize");
    } else {
      visKeepSolutionMsgIdRef.current = null;
      setVisStreaming(false);
    }

    setVisPickerTurn(null);
    setPanelTab("Chat");
    setInput("");
    setStreamError(null);
    setStreaming(true);
    setLivePrompt(effectiveText);
    setLiveAttachments([]);
    onChatActiveChange?.(true);
    setLiveMode(effectiveMode);
    setLiveAgentName(agentObj?.name ?? "Prime");
    setStreamText("");
    setLiveTools([]);
    setLiveActivities([]);
    setLiveTodo(null);
    setLiveArtifacts([]);
    setLiveActions([]);

    const controller = new AbortController();
    abortRef.current = controller;

    try {
      const convId = await ensureConversation();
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
          mode: effectiveMode,
          model,
          reasoning_effort: effort === "auto" ? null : effort,
          agent_slug: effectiveAgent,
          incident_number: selectedIncident?.number ?? null,
          environment,
          attachment_ids: attachmentIds,
        },
        handleSSEEvent,
        controller.signal,
      );
      await Promise.all([mutateConversations(), mutateDetail()]);
    } catch (err) {
      if ((err as Error).name !== "AbortError") {
        setStreamError(err instanceof Error ? err.message : "Failed to run agent");
      }
    } finally {
      setStreaming(false);
      setVisStreaming(false);
      setLivePrompt(null);
      setLiveAttachments([]);
      setLiveMode(null);
      setLiveAgentName(null);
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
          agent_slug: agentSlug,
          approve_all_pending: Boolean(options?.approveAllPending),
          reject_all_pending: Boolean(options?.rejectAllPending),
        },
        handleSSEEvent,
        controller.signal,
      );
      await Promise.all([mutateConversations(), mutateDetail()]);
      if (approved) void refreshSnapshot();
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

  async function togglePin() {
    if (!detail) return;
    await apiRequest("PATCH", `/api/conversations/${detail.conversation.id}`, {
      pinned: !detail.conversation.pinned,
    });
    await Promise.all([mutateConversations(), mutateDetail()]);
  }

  // Pair user messages with their assistant replies for the right sidebar & Main Result view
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
        if (rawMsgs[j].content.trim()) {
          assistantMsg = rawMsgs[j];
        }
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
    let charCount = 5600; // base workspace system prompt + app telemetry + tool schemas
    for (const m of msgs) {
      charCount += (m.content?.length ?? 0) + (m.tool_calls ? JSON.stringify(m.tool_calls).length : 0);
    }
    if (livePrompt) charCount += livePrompt.length;
    if (streamText) charCount += streamText.length;
    return Math.ceil(charCount / 4);
  }, [detail?.messages, livePrompt, streamText]);

  // Resolve latest visualization HTML file across live stream, saved messages, and session files
  const resolvedConversationVisual = (() => {
    const unwrapFile = (data: unknown): SessionFile | null => {
      if (!data || typeof data !== "object") return null;
      const rec = data as Record<string, unknown>;
      const cand = (rec.file && typeof rec.file === "object" ? rec.file : rec) as Partial<SessionFile>;
      if (typeof cand.id === "number" && typeof cand.preview_url === "string") return cand as SessionFile;
      return null;
    };
    const pickVisFromArtifacts = (arts: Artifact[] | undefined) => {
      if (!arts?.length) return null;
      for (let i = arts.length - 1; i >= 0; i--) {
        const a = arts[i];
        if (a.kind === "html_preview" && a.data) {
          const d = a.data as { file?: SessionFile; filename?: string; category?: string; visual_type?: string };
          const sf = unwrapFile(d);
          if (sf && (d.category === "visualization" || (d.filename || sf.filename || "").toLowerCase().includes("visual"))) {
            return { file: sf, visualType: d.visual_type };
          }
        }
      }
      for (let i = arts.length - 1; i >= 0; i--) {
        const a = arts[i];
        if (a.kind === "html_preview" && a.data) {
          const d = a.data as { file?: SessionFile; visual_type?: string };
          const sf = unwrapFile(d);
          if (sf) return { file: sf, visualType: d.visual_type };
        }
      }
      return null;
    };

    const fromLive = pickVisFromArtifacts(liveArtifacts);
    if (fromLive) return fromLive;

    const msgs = detail?.messages ?? [];
    for (let i = msgs.length - 1; i >= 0; i--) {
      const hit = pickVisFromArtifacts(msgs[i].meta?.artifacts);
      if (hit) return hit;
    }

    const htmlFile = [...(detail?.files ?? [])]
      .reverse()
      .find((f) => f.filename.toLowerCase().endsWith(".html") || f.mime_type === "text/html");
    if (htmlFile) return { file: htmlFile, visualType: undefined };
    return { file: null as SessionFile | null, visualType: undefined as string | undefined };
  })();

  function requestVisualization(turn: ActiveTurnView) {
    setPanelTab("Chat");
    setVisPickerTurn(turn);
    onMode("Agent");
    onAgentSlug("visualizer");
  }

  function launchVisualization(choice: "auto" | "sequence" | "flowchart" | "infographic") {
    const target = visPickerTurn;
    if (!target || streaming) return;
    const stylePrompts: Record<typeof choice, string> = {
      auto: "Choose the best interactive visualization for the solution above and generate it in solution-visual.html.",
      sequence:
        "Create an interactive Sequence Diagram for the solution above (visual_type='sequence', filename='solution-visual.html').",
      flowchart:
        "Create an interactive Flowchart for the solution above (visual_type='flowchart', filename='solution-visual.html').",
      infographic:
        "Create an Animated Infographic for the solution above (visual_type='infographic', filename='solution-visual.html').",
    };

    onMode("Agent");
    onAgentSlug("visualizer");
    void sendPrompt(stylePrompts[choice], "Agent", "visualizer", undefined, { keepSolutionFocus: true });
  }

  // Compute what shows in the Main Left Area
  let activeTurn: ActiveTurnView | null = null;
  const chosenSavedPair =
    pairs.length > 0
      ? (selectedMsgId
          ? pairs.find(
              (p) =>
                p.assistantMsg?.id === selectedMsgId ||
                p.metaMsg?.id === selectedMsgId ||
                p.userMsg.id === selectedMsgId,
            )
          : null) ??
        [...pairs]
          .reverse()
          .find((p) => p.assistantMsg && (p.assistantMsg.meta?.agent_slug || "prime") !== "visualizer") ??
        pairs[pairs.length - 1]
      : null;

  if (visStreaming && chosenSavedPair) {
    // Keep the grounded Solution Overview intact while Visualizer Agent builds in the sidebar & Visualize tab!
    const meta = chosenSavedPair.assistantMsg?.meta ?? chosenSavedPair.metaMsg?.meta ?? {};
    activeTurn = {
      prompt: chosenSavedPair.userMsg.content,
      content: chosenSavedPair.assistantMsg?.content ?? "",
      mode: (meta.mode ?? chosenSavedPair.userMsg.meta?.mode ?? mode) as CopilotMode,
      model: meta.model ?? chosenSavedPair.userMsg.meta?.model ?? model,
      agent: meta.agent ?? chosenSavedPair.userMsg.meta?.agent ?? activeAgentObj?.name ?? "Prime",
      agentSlug: meta.agent_slug ?? chosenSavedPair.userMsg.meta?.agent_slug ?? agentSlug,
      skill:
        meta.skill ??
        (app ? `App Skill · ${app.name}` : team ? `Private Team Skill · ${team.name}` : "Global Public Skill"),
      file: meta.file ?? "",
      diagram: meta.diagram ?? [],
      toolTrace: meta.tool_trace ?? [],
      activities: meta.activities ?? [],
      workflowSteps: meta.workflow_run?.steps ?? [],
      todo: meta.todo ?? null,
      sessionPermissions,
      artifacts: [...(meta.artifacts ?? []), ...liveArtifacts],
      actions: chosenSavedPair.actions,
      files: detail?.files ?? [],
      streaming: true,
      error: streamError,
    };
  } else if (streaming || livePrompt || streamText || liveActions.length > 0 || streamError) {
    const lastUserPrompt = livePrompt ?? pairs[pairs.length - 1]?.userMsg.content ?? "Investigating…";
    const activeMode = liveMode ?? mode;
    activeTurn = {
      prompt: lastUserPrompt,
      content: streamText,
      mode: activeMode,
      model,
      agent: liveAgentName ?? activeAgentObj?.name ?? "Prime",
      agentSlug,
      skill: app ? `App Skill · ${app.name}` : team ? `Private Team Skill · ${team.name}` : "Global Public Skill",
      file: "",
      diagram: [],
      toolTrace: liveTools,
      activities: liveActivities,
      todo: liveTodo,
      sessionPermissions,
      artifacts: liveArtifacts,
      actions: liveActions.length ? liveActions : (detail?.actions ?? []).filter((a) => a.status === "pending"),
      files: detail?.files ?? [],
      streaming,
      error: streamError,
    };
  } else if (chosenSavedPair) {
    const meta = chosenSavedPair.assistantMsg?.meta ?? chosenSavedPair.metaMsg?.meta ?? {};
    // Collect browser frames & files across conversation so Visualize/Browser stay synced
    const extraBrowserFrames = (detail?.messages ?? []).flatMap((m) =>
      m.id === chosenSavedPair.assistantMsg?.id
        ? []
        : (m.meta?.artifacts ?? []).filter((a) => a.kind === "browser_frame"),
    );
    activeTurn = {
      prompt: chosenSavedPair.userMsg.content,
      content: chosenSavedPair.assistantMsg?.content ?? "",
      mode: (meta.mode ?? chosenSavedPair.userMsg.meta?.mode ?? mode) as CopilotMode,
      model: meta.model ?? chosenSavedPair.userMsg.meta?.model ?? model,
      agent: meta.agent ?? chosenSavedPair.userMsg.meta?.agent ?? activeAgentObj?.name ?? "Prime",
      agentSlug: meta.agent_slug ?? chosenSavedPair.userMsg.meta?.agent_slug ?? agentSlug,
      skill:
        meta.skill ??
        (app ? `App Skill · ${app.name}` : team ? `Private Team Skill · ${team.name}` : "Global Public Skill"),
      file: meta.file ?? "",
      diagram: meta.diagram ?? [],
      toolTrace: meta.tool_trace ?? [],
      activities: meta.activities ?? [],
      workflowSteps: meta.workflow_run?.steps ?? [],
      todo: meta.todo ?? null,
      sessionPermissions,
      artifacts: [...(meta.artifacts ?? []), ...extraBrowserFrames],
      actions: chosenSavedPair.actions,
      files: detail?.files ?? [],
      streaming: false,
      error: null,
    };
  }

  const isSidebarIdleMascot =
    panelTab === "Chat" &&
    pairs.length === 0 &&
    !livePrompt &&
    !streaming &&
    !streamText &&
    liveActions.length === 0;

  useEffect(() => {
    onChatActiveChange?.(!isSidebarIdleMascot);
  }, [isSidebarIdleMascot, onChatActiveChange]);

  const health = snap?.dynatrace.entity?.health;
  const healthPill = health === "CRITICAL" ? "pill-coral" : health === "DEGRADED" ? "pill-yellow" : "pill-success";
  const historyList = panelTab === "Pinned" ? (conversations ?? []).filter((c) => c.pinned) : (conversations ?? []);
  const unconfiguredNotice = !team
    ? "You have not configured any team yet."
    : !app
      ? "You have not selected or configured an application yet."
      : undefined;

  return (
    <main
      className="workspace-split"
      style={{ ["--copilot-w" as string]: `${copilotSidebar.width}px` } as CSSProperties}
    >
      {/* LEFT MAIN AREA: Solution Workspace when a response starts building; Incident Board otherwise */}
      <section className="workspace-main dot-canvas" aria-label="Application operations main area">
        {activeTurn ? (
          <ResultView
            turn={activeTurn}
            fallbackMetric={snap?.dynatrace.metric ?? null}
            unconfiguredNotice={unconfiguredNotice}
            onConfigureNotice={onSetupRequest}
            pinned={Boolean(detail?.conversation.pinned)}
            onTogglePin={detail ? togglePin : undefined}
            onStartOver={startOver}
            onDecideAction={decideAction}
            visualizationFile={resolvedConversationVisual.file}
            visualizationType={resolvedConversationVisual.visualType}
            visualRefreshKey={visRefreshKey}
            requestedTab={requestedTab}
            requestedTabSeq={requestedTabSeq}
            onRequestVisualization={requestVisualization}
          />
        ) : app ? (
          <>
            <div className="workspace-top">
              <div>
                <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap", marginBottom: 6 }}>
                  <button type="button" className="btn-back" onClick={onBack}>
                    <Icon name="back" size={14} /> Back
                  </button>
                  <div className="eyebrow" style={{ margin: 0 }}>
                    <span className="eyebrow-dot" /> {team ? `${team.name} / ` : ""}
                    {app.name} ({app.number} · {app.kind})
                  </div>
                </div>
                <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap", marginTop: 4 }}>
                  {/* Page 8 item 8: Time-of-day greeting */}
                  <h1>
                    Good {greetingForHour(new Date().getHours())}, {user.name.split(" ")[0]}.
                  </h1>
                  {health ? (
                    <span className={`pill ${healthPill}`}>
                      <span className="dot-indicator" /> Dynatrace: {health}
                    </span>
                  ) : null}
                </div>
                <p style={{ fontSize: 13, color: "var(--slate)", marginTop: 4 }}>
                  Review ServiceNow incidents for <strong>{app.name}</strong> (Queue:{" "}
                  <span className="mono">
                    {((app.config[environment] as EnvConnection | undefined)?.assignment_group) || "Not configured"}
                  </span>
                  ), or select an incident for Prime to solve.
                </p>
              </div>

              <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                <div className="mode-toggle" role="group" aria-label="Environment">
                  {appEnvs.map((e) => (
                    <button
                      key={e.id}
                      type="button"
                      aria-pressed={environment === e.name}
                      style={{ display: "inline-flex", alignItems: "center", gap: 5 }}
                      onClick={() => {
                        setEnvironment(e.name);
                        setSelectedIncidentNumber(null);
                      }}
                    >
                      <span
                        style={{
                          width: 7,
                          height: 7,
                          borderRadius: "50%",
                          background: environment === e.name ? "#fff" : e.color,
                          display: "inline-block",
                        }}
                      />
                      {e.name}
                    </button>
                  ))}
                </div>
                <button type="button" className="btn btn-secondary btn-sm" onClick={() => refreshSnapshot()}>
                  <Icon name="refresh" size={14} /> Refresh
                </button>
                {app.can_configure !== false ? (
                  <button type="button" className="btn btn-primary btn-sm" onClick={() => onConfigure(app)}>
                    <Icon name="sliders" size={14} /> Configure
                  </button>
                ) : (
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    disabled
                    title="Only Team Leads or delegated App Managers can configure this application"
                  >
                    <Icon name="lock" size={13} /> Configure
                  </button>
                )}
              </div>
            </div>

            {/* Board Navigation Tabs */}
            <div className="pill-tabs">
              {(["Incidents", "Dynatrace", "Changes", "Requests", "Runbook"] as const).map((t) => (
                <button
                  key={t}
                  type="button"
                  className="pill-tab"
                  aria-pressed={boardTab === t}
                  onClick={() => setBoardTab(t)}
                >
                  {t}
                  {t === "Incidents" ? <span className="tab-count">{allIncidents.length}</span> : null}
                  {t === "Dynatrace" ? <span className="tab-count">{openProblems.length}</span> : null}
                  {t === "Changes" ? <span className="tab-count">{snap?.changes.length ?? 0}</span> : null}
                  {t === "Requests" && (snap?.requests.length ?? 0) > 0 ? (
                    <span className="tab-count">{snap?.requests.length}</span>
                  ) : null}
                </button>
              ))}
            </div>

            {/* Selected Incident Detail Card */}
            {boardTab === "Incidents" && selectedIncident ? (
              <div className="incident-detail-card">
                <div style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", gap: 12 }}>
                  <div>
                    <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                      <span className="mono" style={{ fontWeight: 700, color: "var(--cobalt)" }}>
                        {selectedIncident.number}
                      </span>
                      <span className={`pill ${priorityPill(selectedIncident.priority)}`}>
                        {selectedIncident.priority}
                      </span>
                      <span className={`pill ${statePill(selectedIncident.state)}`}>
                        {selectedIncident.state}
                      </span>
                      <span style={{ fontSize: 12, color: "var(--steel)" }}>
                        Assignee: <strong>{selectedIncident.assigned_to || "Unassigned"}</strong>
                      </span>
                    </div>
                    <h2 style={{ fontSize: 18, fontWeight: 700, marginTop: 6 }}>
                      {selectedIncident.short_description}
                    </h2>
                    <p style={{ fontSize: 13.5, color: "var(--slate)", marginTop: 4 }}>
                      {selectedIncident.description}
                    </p>
                  </div>
                  <button
                    type="button"
                    className="btn-icon"
                    onClick={() => setSelectedIncidentNumber(null)}
                    aria-label="Close incident details"
                  >
                    <Icon name="close" size={14} />
                  </button>
                </div>

                <div>
                  <div style={{ fontSize: 12, fontWeight: 700, color: "var(--steel)", marginBottom: 6 }}>
                    Work notes ({selectedIncident.work_notes.length})
                  </div>
                  <div className="work-notes-list">
                    {selectedIncident.work_notes.map((n, idx) => (
                      <div key={idx} className="work-note-item">
                        <div style={{ fontSize: 11.5, color: "var(--steel)", marginBottom: 2 }}>
                          <strong>{n.author}</strong> · {formatRelativeTime(n.at)}
                        </div>
                        <div>{n.text}</div>
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            ) : null}

            {/* Tab: Incidents (Page 8 items 8, 9, 10: All / Assigned to me / Created by me + Search) */}
            {boardTab === "Incidents" ? (
              <div className="board-card tab-panel-enter">
                <div className="board-toolbar">
                  <div className="pill-tabs">
                    {(["All incidents", "Assigned to me", "Created by me"] as const).map((f) => (
                      <button
                        key={f}
                        type="button"
                        className="pill-tab"
                        style={{ height: 30, fontSize: 12.5, padding: "0 12px" }}
                        aria-pressed={incidentFilter === f}
                        onClick={() => setIncidentFilter(f)}
                      >
                        {f}
                      </button>
                    ))}
                  </div>
                  <label className="search-pill">
                    <Icon name="search" size={15} />
                    <input
                      value={search}
                      onChange={(e) => setSearch(e.target.value)}
                      placeholder="Search incidents…"
                    />
                  </label>
                </div>
                <div className="data-table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Incident</th>
                        <th>Priority</th>
                        <th>State</th>
                        <th>Assignee</th>
                        <th>Updated</th>
                      </tr>
                    </thead>
                    <tbody>
                      {filteredIncidents.map((inc) => (
                        <tr
                          key={inc.sys_id}
                          className={`is-clickable${selectedIncidentNumber === inc.number ? " is-selected" : ""}`}
                          onClick={() =>
                            setSelectedIncidentNumber((prev) => (prev === inc.number ? null : inc.number))
                          }
                        >
                          <td>
                            <div style={{ fontWeight: 600, color: "var(--cobalt-deep)" }}>
                              {inc.short_description}
                            </div>
                            <div className="mono" style={{ fontSize: 11.5, color: "var(--steel)" }}>
                              {inc.number} · {inc.category || inc.service}
                            </div>
                          </td>
                          <td>
                            <span className={`pill ${priorityPill(inc.priority)}`}>{inc.priority}</span>
                          </td>
                          <td>
                            <span className={`pill ${statePill(inc.state)}`}>{inc.state}</span>
                          </td>
                          <td style={{ color: "var(--slate)" }}>{inc.assigned_to || "Unassigned"}</td>
                          <td style={{ color: "var(--steel)", whiteSpace: "nowrap" }}>
                            {formatRelativeTime(inc.updated_at)}
                          </td>
                        </tr>
                      ))}
                      {!isLoading && filteredIncidents.length === 0 ? (
                        <tr>
                          <td colSpan={5} style={{ textAlign: "center", padding: 28, color: "var(--steel)" }}>
                            No ServiceNow incidents match this filter for {environment}.
                          </td>
                        </tr>
                      ) : null}
                    </tbody>
                  </table>
                </div>
              </div>
            ) : null}

            {/* Tab: Dynatrace */}
            {boardTab === "Dynatrace" ? (
              <div className="tab-panel-enter" style={{ display: "flex", flexDirection: "column", gap: 16 }}>
                {snap?.dynatrace.metric ? (
                  <TelemetryChart series={snap.dynatrace.metric} onSelectMetric={setMetric} />
                ) : (
                  <div className="board-card" style={{ padding: 24, color: "var(--slate)" }}>
                    No Dynatrace entity configured for {environment}. Click <strong>Configure</strong> to link one.
                  </div>
                )}

                <div className="board-card">
                  <div className="board-toolbar">
                    <strong style={{ fontSize: 15 }}>Dynatrace Problems ({snap?.dynatrace.problems.length ?? 0})</strong>
                    <span className="pill pill-pfizer mono">{snap?.dynatrace.entity?.entityId ?? "Unlinked"}</span>
                  </div>
                  <div className="data-table-wrap">
                    <table className="data-table">
                      <thead>
                        <tr>
                          <th>Problem</th>
                          <th>Severity</th>
                          <th>Status</th>
                          <th>Root Cause</th>
                          <th>Users</th>
                        </tr>
                      </thead>
                      <tbody>
                        {(snap?.dynatrace.problems ?? []).map((p) => (
                          <tr key={p.problem_id}>
                            <td>
                              <div style={{ fontWeight: 600, color: "var(--cobalt-deep)" }}>{p.title}</div>
                              <div className="mono" style={{ fontSize: 11.5, color: "var(--steel)" }}>
                                {p.display_id} · {formatRelativeTime(p.start_time)}
                              </div>
                            </td>
                            <td>
                              <span className={`pill ${p.severity === "ERROR" || p.severity === "AVAILABILITY" ? "pill-coral" : "pill-yellow"}`}>
                                {p.severity}
                              </span>
                            </td>
                            <td>
                              <span className={`pill ${p.status === "OPEN" ? "pill-coral" : "pill-success"}`}>
                                {p.status}
                              </span>
                            </td>
                            <td style={{ color: "var(--slate)", maxWidth: 280 }}>{p.root_cause || "—"}</td>
                            <td style={{ fontWeight: 600 }}>{p.affected_users || "—"}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              </div>
            ) : null}

            {/* Tab: Changes */}
            {boardTab === "Changes" ? (
              <div className="board-card tab-panel-enter">
                <div className="board-toolbar">
                  <strong style={{ fontSize: 15 }}>ServiceNow Change Requests</strong>
                </div>
                <div className="data-table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Change</th>
                        <th>Type</th>
                        <th>Risk</th>
                        <th>State</th>
                        <th>Window</th>
                      </tr>
                    </thead>
                    <tbody>
                      {(snap?.changes ?? []).map((c) => (
                        <tr key={c.sys_id}>
                          <td>
                            <div style={{ fontWeight: 600, color: "var(--cobalt-deep)" }}>{c.short_description}</div>
                            <div className="mono" style={{ fontSize: 11.5, color: "var(--steel)" }}>
                              {c.number} · {c.requested_by || "Team"}
                            </div>
                          </td>
                          <td>
                            <span className="pill pill-orange">{c.type}</span>
                          </td>
                          <td>{c.risk}</td>
                          <td>
                            <span className={`pill ${statePill(c.state)}`}>{c.state}</span>
                          </td>
                          <td style={{ color: "var(--steel)", whiteSpace: "nowrap" }}>
                            {formatRelativeTime(c.planned_start)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            ) : null}

            {/* Tab: Requests */}
            {boardTab === "Requests" ? (
              <div className="board-card tab-panel-enter">
                <div className="board-toolbar">
                  <strong style={{ fontSize: 15 }}>ServiceNow Requests (RITMs)</strong>
                </div>
                <div className="data-table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Request</th>
                        <th>State</th>
                        <th>Requested For</th>
                        <th>Opened</th>
                      </tr>
                    </thead>
                    <tbody>
                      {(snap?.requests ?? []).map((r) => (
                        <tr key={r.sys_id}>
                          <td>
                            <div style={{ fontWeight: 600, color: "var(--cobalt-deep)" }}>{r.short_description}</div>
                            <div className="mono" style={{ fontSize: 11.5, color: "var(--steel)" }}>{r.number}</div>
                          </td>
                          <td>
                            <span className="pill pill-pfizer">{r.state}</span>
                          </td>
                          <td>{r.requested_for}</td>
                          <td style={{ color: "var(--steel)" }}>{formatRelativeTime(r.opened_at)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            ) : null}

            {/* Tab: Runbook */}
            {boardTab === "Runbook" ? (
              <div className="board-card tab-panel-enter" style={{ padding: 22 }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 14 }}>
                  <span className="pill pill-pfizer">App Skill · Priority #1 Operations Runbook</span>
                  {app.can_configure !== false ? (
                    <button type="button" className="btn btn-secondary btn-sm" onClick={() => onConfigure(app)}>
                      Edit runbook
                    </button>
                  ) : null}
                </div>
                <Suspense fallback={<p>Loading runbook…</p>}>
                  <MarkdownBody content={snap?.app.runbook || app.runbook || "_No runbook configured yet._"} />
                </Suspense>
              </div>
            ) : null}
          </>
        ) : (
          <div className="result-banner">
            <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
              <span className="tile-icon" style={{ width: 38, height: 38 }}>
                <Icon name="sliders" size={18} />
              </span>
              <div>
                <strong style={{ display: "block", fontSize: 15, color: "var(--cobalt-deep)" }}>
                  {unconfiguredNotice ?? "No application selected"}
                </strong>
                <p style={{ fontSize: 13, color: "var(--slate)", marginTop: 2 }}>
                  Ask Command Center any Pfizer operations question on the right, or configure your team &amp; application.
                </p>
              </div>
            </div>
            <button type="button" className="btn btn-primary btn-sm" onClick={onSetupRequest}>
              Configure <Icon name="arrow" size={14} />
            </button>
          </div>
        )}
      </section>

      <SidebarResizeHandle label="Resize Command Center Copilot sidebar" {...copilotSidebar} />

      {/* RIGHT COPILOT SIDEBAR: Command Center */}
      <aside ref={sidebarPanelRef} className="copilot-panel" aria-label="Command Center sidebar">
        <div className="copilot-header">
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <div>
              <strong style={{ display: "block", fontSize: 15, color: "var(--ink-deep)", lineHeight: 1.15 }}>
                Command Center
              </strong>
              <small style={{ fontSize: 11.5, color: "var(--steel)" }}>
                Multi-agent operations copilot
              </small>
            </div>
          </div>
          <button
            type="button"
            className="btn-icon"
            onClick={startOver}
            title="Start over"
            aria-label="Start over"
          >
            <Icon name="plus" size={16} />
          </button>
        </div>

        <div className="copilot-tabs">
          <div className="pill-tabs">
            {(["Chat", "Pinned", "History"] as const).map((t) => (
              <button
                key={t}
                type="button"
                className="pill-tab"
                style={{ height: 30, padding: "0 12px", fontSize: 12.5 }}
                aria-pressed={panelTab === t}
                onClick={() => setPanelTab(t)}
              >
                {t}
                {t === "History" && conversations?.length ? (
                  <span className="tab-count">{conversations.length}</span>
                ) : null}
              </button>
            ))}
          </div>
        </div>

        <div className="copilot-scroll" aria-live="polite">
          {panelTab === "Chat" ? (
            <>
              {pairs.length === 0 && !livePrompt ? (
                <div className="copilot-empty-state">
                  <div className="copilot-mascot-slot">{mascot}</div>
                  <h3 style={{ fontSize: 17, fontWeight: 700 }}>
                    {selectedIncident ? `Focused on ${selectedIncident.number}` : "Ready when you are."}
                  </h3>
                  <p style={{ fontSize: 13, color: "var(--slate)", maxWidth: 310 }}>
                    {selectedIncident
                      ? `Prime will work toward solving ${selectedIncident.number}: ${selectedIncident.short_description}`
                      : "Ask a question, draft an execution plan in Plan mode, or investigate & automate operations in Agent mode."}
                  </p>
                  <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "center", gap: 6, marginTop: 4 }}>
                    {selectedIncident ? (
                      <>
                        <button
                          type="button"
                          className="starter-chip"
                          onClick={() =>
                            prefillComposer(
                              `Investigate ${selectedIncident.number} using ServiceNow, Dynatrace metrics, and our runbook.`,
                            )
                          }
                        >
                          Investigate {selectedIncident.number}
                        </button>
                        <button
                          type="button"
                          className="starter-chip"
                          onClick={() =>
                            prefillComposer(
                              `Investigate ${selectedIncident.number} and add a concise work note summarizing root cause.`,
                              "Agent",
                            )
                          }
                        >
                          Draft work note (Agent)
                        </button>
                      </>
                    ) : (
                      <>
                        <button
                          type="button"
                          className="starter-chip"
                          onClick={() =>
                            prefillComposer(
                              "Write and run a Dynatrace DQL query to inspect ERROR and WARN logs for this application, identify the top failing component, and summarize findings in a table.",
                              "Agent",
                              "analyzer",
                            )
                          }
                        >
                          Analyze Dynatrace logs (DQL)
                        </button>
                        <button
                          type="button"
                          className="starter-chip"
                          onClick={() =>
                            prefillComposer(
                              "Inspect the live database schema and run a read-only PostgreSQL CTE query with window functions ranking ServiceNow incidents by priority and assignment group.",
                              "Agent",
                              "data-analyst",
                            )
                          }
                        >
                          SQL data analysis
                        </button>
                        <button
                          type="button"
                          className="starter-chip"
                          onClick={() =>
                            prefillComposer(
                              "Fetch all ServiceNow incidents (state='all') and write a downloadable CSV file named incidents-report.csv containing every returned incident with columns: number, short_description, priority, state, assigned_to.",
                              "Agent",
                            )
                          }
                        >
                          Export incidents CSV
                        </button>
                        <button
                          type="button"
                          className="starter-chip"
                          onClick={() =>
                            prefillComposer(
                              "Open http://localhost:8443 in the browser, take a screenshot, and verify there are no console or HTTP errors.",
                              "Agent",
                            )
                          }
                        >
                          Browse &amp; check live UI
                        </button>
                        <button
                          type="button"
                          className="starter-chip"
                          onClick={() =>
                            prefillComposer(
                              "Run a non-destructive bash diagnostic command in the sandbox to write the current date and sandbox directory listing to diag.txt.",
                              "Agent",
                            )
                          }
                        >
                          Run sandboxed diagnostic
                        </button>
                      </>
                    )}
                    <button
                      type="button"
                      className="starter-chip-more"
                      onClick={() => setPromptGalleryOpen(true)}
                    >
                      Show more <Icon name="arrow" size={12} />
                    </button>
                  </div>
                </div>
              ) : null}

              {pairs.map((p) => {
                const isVisTurn =
                  p.assistantMsg?.meta?.agent_slug === "visualizer" ||
                  (p.assistantMsg?.meta?.artifacts ?? []).some(
                    (a) => a.kind === "html_preview" && (a.data as { category?: string } | undefined)?.category === "visualization",
                  );
                return (
                  <div key={p.userMsg.id} style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                    {p.userMsg.meta?.attachments?.length ? (
                      <div style={{ alignSelf: "flex-end", maxWidth: "88%" }}>
                        <UserAttachmentsStrip attachments={p.userMsg.meta.attachments} />
                      </div>
                    ) : null}
                    <div className="chat-user-bubble">
                      {p.userMsg.content.length > 260 ? `${p.userMsg.content.slice(0, 260)}…` : p.userMsg.content}
                    </div>
                    {p.assistantMsg ? (
                      <div className="chat-assistant-block">
                        <div className="chat-assistant-head">
                          <span className="tile-icon" style={{ width: 20, height: 20, borderRadius: 6 }}>
                            <Icon name={isVisTurn ? "layout" : "sparkle"} size={11} />
                          </span>
                          <strong>{p.assistantMsg.meta?.agent || "Prime"}</strong>
                          <span>
                            {p.assistantMsg.meta?.mode ?? "Agent"}
                          </span>
                        </div>
                        <div className="chat-assistant-body">
                          <p style={{ display: "-webkit-box", WebkitLineClamp: 3, WebkitBoxOrient: "vertical", overflow: "hidden" }}>
                            {p.assistantMsg.content.replace(/[#*`>]/g, "").slice(0, 220)}
                          </p>
                          <button
                            type="button"
                            className="btn btn-ghost"
                            style={{ padding: "0 4px", height: 28, marginTop: 6 }}
                            onClick={() => {
                              if (isVisTurn) {
                                focusResultTab("Visualize");
                              } else {
                                setSelectedMsgId(p.assistantMsg!.id);
                                focusResultTab("Solution Overview");
                              }
                            }}
                          >
                            {isVisTurn ? "Open in Visualize" : "View solution"} <Icon name="arrow" size={13} />
                          </button>
                        </div>
                      </div>
                    ) : p.actions.some((a) => a.status === "pending") ? (
                      <div className="pill pill-coral" style={{ alignSelf: "flex-start" }}>
                        <Icon name="shield" size={13} /> Approval required in main panel
                      </div>
                    ) : null}
                  </div>
                );
              })}

              {livePrompt && pairs[pairs.length - 1]?.userMsg.content !== livePrompt ? (
                <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                  {liveAttachments.length ? (
                    <div style={{ alignSelf: "flex-end", maxWidth: "88%" }}>
                      <UserAttachmentsStrip attachments={liveAttachments} />
                    </div>
                  ) : null}
                  <div className="chat-user-bubble">
                    {livePrompt.length > 260 ? `${livePrompt.slice(0, 260)}…` : livePrompt}
                  </div>
                  {visStreaming ? (
                    <div className="chat-assistant-block">
                      <div className="chat-assistant-head">
                        <span className="tile-icon" style={{ width: 20, height: 20, borderRadius: 6 }}>
                          <Icon name="layout" size={11} />
                        </span>
                        <strong>Visualizer Agent</strong>
                        <span>Interactive Visual Studio</span>
                      </div>
                      <CopilotActivityTimeline
                        activities={liveActivities}
                        streaming={streaming}
                        agentName="Visualizer Agent"
                        compact
                      />
                    </div>
                  ) : (
                    <div className="chat-assistant-body" style={{ display: "flex", alignItems: "center", gap: 8 }}>
                      <Icon name="loader" size={14} className="spin" />
                      <span>Building solution in main panel…</span>
                    </div>
                  )}
                </div>
              ) : null}

              {/* Interactive Guided Question Card when user clicks "Generate Visualization" */}
              {visPickerTurn && !streaming ? (
                <div className="sidebar-vis-card" role="region" aria-label="Visualizer Agent visual style picker">
                  <div className="sidebar-vis-head">
                    <span className="sidebar-vis-badge">
                      <Icon name="layout" size={14} /> Visualizer Agent · Interactive Studio
                    </span>
                    <button
                      type="button"
                      className="btn-icon"
                      style={{ width: 24, height: 24 }}
                      aria-label="Close visual picker"
                      onClick={() => setVisPickerTurn(null)}
                    >
                      <Icon name="close" size={12} />
                    </button>
                  </div>

                  <p className="sidebar-vis-question">
                    Which visualization would you like me to build for this solution?
                  </p>

                  <div className="sidebar-vis-options">
                    <button
                      type="button"
                      className="sidebar-vis-opt is-recommended"
                      onClick={() => launchVisualization("auto")}
                    >
                      <span className="sidebar-vis-opt-icon">
                        <Icon name="sparkle" size={14} />
                      </span>
                      <span>
                        <span className="sidebar-vis-opt-title">Let Prime Decide (Recommended)</span>
                        <span className="sidebar-vis-opt-sub">
                          Visualizer Agent picks the ideal interactive layout for this solution
                        </span>
                      </span>
                    </button>

                    <button
                      type="button"
                      className="sidebar-vis-opt"
                      onClick={() => launchVisualization("sequence")}
                    >
                      <span className="sidebar-vis-opt-icon">
                        <Icon name="activity" size={14} />
                      </span>
                      <span>
                        <span className="sidebar-vis-opt-title">Sequence Diagram</span>
                        <span className="sidebar-vis-opt-sub">
                          Animated actor &amp; service interaction timeline showing root cause &amp; fix
                        </span>
                      </span>
                    </button>

                    <button
                      type="button"
                      className="sidebar-vis-opt"
                      onClick={() => launchVisualization("flowchart")}
                    >
                      <span className="sidebar-vis-opt-icon">
                        <Icon name="layers" size={14} />
                      </span>
                      <span>
                        <span className="sidebar-vis-opt-title">Flowchart</span>
                        <span className="sidebar-vis-opt-sub">
                          Decision tree &amp; end-to-end remediation workflow diagram
                        </span>
                      </span>
                    </button>

                    <button
                      type="button"
                      className="sidebar-vis-opt"
                      onClick={() => launchVisualization("infographic")}
                    >
                      <span className="sidebar-vis-opt-icon">
                        <Icon name="layout" size={14} />
                      </span>
                      <span>
                        <span className="sidebar-vis-opt-title">Animated Infographic</span>
                        <span className="sidebar-vis-opt-sub">
                          Animated KPI stat counters, workflow stage cards &amp; executive highlights
                        </span>
                      </span>
                    </button>

                    <button
                      type="button"
                      className="sidebar-vis-opt"
                      onClick={() => {
                        setVisPickerTurn(null);
                        onMode("Agent");
                        onAgentSlug("visualizer");
                        setInput("Visualize this solution as: ");
                        window.setTimeout(() => {
                          const ta = sidebarPanelRef.current?.querySelector<HTMLTextAreaElement>("textarea");
                          if (ta) {
                            ta.focus();
                            ta.setSelectionRange(ta.value.length, ta.value.length);
                          }
                        }, 40);
                      }}
                    >
                      <span className="sidebar-vis-opt-icon">
                        <Icon name="chat" size={14} />
                      </span>
                      <span>
                        <span className="sidebar-vis-opt-title">Describe custom visual…</span>
                        <span className="sidebar-vis-opt-sub">
                          Tell Visualizer Agent the exact diagram, actors, or story you want
                        </span>
                      </span>
                    </button>
                  </div>
                </div>
              ) : null}
              <div ref={endRef} />
            </>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              {historyList.map((c) => (
                <button
                  key={c.id}
                  type="button"
                  className="mini-app-row"
                  style={{
                    borderColor: activeConvId === c.id ? "var(--cobalt)" : undefined,
                    background: activeConvId === c.id ? "var(--cobalt-tint-strong)" : undefined,
                  }}
                  onClick={() => {
                    setActiveConvId(c.id);
                    setSelectedMsgId(null);
                    setPanelTab("Chat");
                    onChatActiveChange?.(true);
                  }}
                >
                  <div style={{ minWidth: 0 }}>
                    <strong style={{ display: "block", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                      {c.title}
                    </strong>
                    <small style={{ fontSize: 11.5, color: "var(--steel)" }}>
                      {formatRelativeTime(c.updated_at)}
                      {c.pending_actions > 0 ? ` · ${c.pending_actions} awaiting approval` : ""}
                    </small>
                  </div>
                  <Icon name={c.pinned ? "pin" : "arrow"} size={14} />
                </button>
              ))}
              {historyList.length === 0 ? (
                <p style={{ fontSize: 13, color: "var(--steel)", textAlign: "center", padding: 24 }}>
                  {panelTab === "Pinned"
                    ? "Pin a response from the main area to keep it here."
                    : "Your saved conversations in this workspace will appear here."}
                </p>
              ) : null}
            </div>
          )}
        </div>

        <div className="copilot-footer">
          {selectedIncident ? (
            <div
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                gap: 8,
                padding: "6px 10px",
                borderRadius: "var(--r-md)",
                background: "var(--pfizer-tint)",
                color: "var(--pfizer)",
                fontSize: 12,
                fontWeight: 600,
              }}
            >
              <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                Incident: <span className="mono">{selectedIncident.number}</span> · {selectedIncident.short_description}
              </span>
              <button
                type="button"
                onClick={() => setSelectedIncidentNumber(null)}
                aria-label="Clear incident focus"
                style={{ border: 0, background: "transparent", color: "inherit", display: "grid", placeItems: "center" }}
              >
                <Icon name="close" size={14} />
              </button>
            </div>
          ) : null}
          <Composer
            compact
            value={input}
            onChange={setInput}
            onSubmit={(p, files) => void sendPrompt(p, undefined, undefined, files)}
            onStop={() => abortRef.current?.abort()}
            streaming={streaming}
            agentSlug={agentSlug}
            agents={appEnabledAgents}
            onAgentSlug={onAgentSlug}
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
          />
          <div style={{ fontSize: 11, color: "var(--steel)", textAlign: "center" }}>
            Sandboxed commands &amp; writes pause for approval (Allow Once / Allow for Session) · Destructive commands blocked
          </div>
        </div>
      </aside>
      <PromptLibraryModal
        open={promptGalleryOpen}
        onClose={() => setPromptGalleryOpen(false)}
        onUsePrompt={(text, m) => prefillComposer(text, m)}
      />
    </main>
  );
}
