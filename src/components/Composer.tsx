import {
  type ClipboardEvent,
  type CSSProperties,
  type DragEvent,
  type FormEvent,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { createPortal } from "react-dom";
import useSWR from "swr";
import { apiGet, formatBytes } from "../api";
import { emitMascotBlur, emitMascotReading } from "../lib/mascotBus";
import { ensureDesktopNotificationPermission } from "../lib/notifications";
import { emitOpenSkillHelp, onComposerInsert } from "../lib/skillBus";
import type {
  AgentDefinition,
  ApprovalDecision,
  CopilotMode,
  ModelOption,
  PendingAction,
  ReasoningEffort,
  SlashCommandsPayload,
  SlashSkillCommand,
} from "../types";
import { Icon, type Glyph } from "./Icons";

const MODE_META: Record<CopilotMode, { label: string; optionLabel: string; hint: string; icon: Glyph }> = {
  Ask: {
    label: "Ask",
    optionLabel: "Ask — Read-only Q&A",
    hint: "Read-only tools + concise answers",
    icon: "chat",
  },
  Plan: {
    label: "Plan",
    optionLabel: "Plan — Structured blueprint",
    hint: "Read-only tools + structured execution plan",
    icon: "book",
  },
  Agent: {
    label: "Agent",
    optionLabel: "Agent — Full autonomous tools",
    hint: "Full orchestrator: multi-agent tools, DQL, files, browser, and approval-gated actions",
    icon: "sparkle",
  },
};

const EFFORT_LABELS: Record<ReasoningEffort, string> = {
  auto: "Auto",
  low: "Low",
  medium: "Med",
  high: "High",
};

function shortPillLabel(raw: string, maxChars = 4): string {
  const cleaned = (raw || "").trim();
  if (!cleaned) return "";
  const alnum = cleaned.replace(/[^A-Za-z0-9]/g, "");
  return (alnum || cleaned).slice(0, maxChars);
}

function inferModelContextLimit(modelRef: string): number {
  const lower = (modelRef || "").toLowerCase();
  if (lower.includes("gemini")) return 1_000_000;
  if (lower.includes("claude")) return 200_000;
  if (lower.includes("gpt-6") || lower.includes("gpt-5") || lower.includes("o3") || lower.includes("o4")) {
    return 200_000;
  }
  if (lower.includes("ollama/")) return 64_000;
  return 128_000;
}

function formatCompactTokens(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}k`;
  return String(n);
}

const FALLBACK_ROTATING_HINTS = [
  "Type / to browse all skills (/change-request, /triage, /dql, /playground, /humanize)…",
  "Type /change-request to draft a CAB Change Request with impact & rollback plan…",
  "Type /triage or /escalate to investigate & escalate tickets using live ServiceNow & Dynatrace…",
  "Type /dql to write or optimize Dynatrace 8.0.1 Grail DQL queries without pitfalls…",
  "Type /playground to build an interactive single-file HTML explorer in Live Preview…",
  "Type /humanize to polish outage updates or docs cleanly without changing facts or metrics…",
  "Attach a CSV, Excel (.xlsx), or PDF to generate an animated HTML dashboard or slide deck…",
];

interface PendingAttachment {
  id: string;
  file: File;
  isImage: boolean;
  previewUrl?: string;
}

function agentGlyph(icon?: string): Glyph {
  const valid: Record<string, Glyph> = {
    star: "star",
    ticket: "ticket",
    activity: "activity",
    database: "database",
    sliders: "sliders",
    layout: "layout",
    globe: "globe",
    terminal: "terminal",
    shield: "shield",
    sparkle: "sparkle",
    book: "book",
    file: "file",
    chat: "chat",
    layers: "layers",
    code: "code",
    search: "search",
    alert: "alert",
  };
  return valid[icon || ""] ?? "sparkle";
}

function normalizePastedFile(raw: File, idx: number): File {
  const lower = (raw.name || "").toLowerCase();
  if (raw.type.startsWith("image/") && (!raw.name || lower === "image.png" || lower === "blob")) {
    const ext = raw.type.split("/")[1]?.replace("jpeg", "jpg") || "png";
    const stamp = new Date().toTimeString().slice(0, 8).replace(/:/g, "");
    return new File([raw], `screenshot-${stamp}${idx > 0 ? `-${idx}` : ""}.${ext}`, { type: raw.type });
  }
  return raw;
}

function fileExtBadge(filename: string): string {
  const parts = filename.split(".");
  if (parts.length < 2) return "FILE";
  return parts[parts.length - 1].toUpperCase().slice(0, 5);
}

const NON_CHAT_MODEL_RE =
  /(?:^|\/|-)(?:tts|whisper|embedding|moderation|transcribe|diarize|realtime|audio|image|live-\d|search-api)/i;

function isChatCapableModel(m: ModelOption, activeRef: string): boolean {
  if (m.ref === activeRef) return true;
  if (NON_CHAT_MODEL_RE.test(m.id)) return false;
  return true;
}

export function Composer({
  value,
  onChange,
  onSubmit,
  onStop,
  streaming = false,
  agentSlug = "prime",
  agents = [],
  onAgentSlug,
  lockAgent,
  onOpenHistory,
  historyCount = 0,
  model,
  models,
  onModel,
  effort = "auto",
  onEffort,
  mode,
  onMode,
  compact = false,
  placeholder,
  rotateSkillHints = true,
  pendingActions = [],
  onDecideAction,
  contextUsedTokens = 0,
  contextLimitTokens,
}: {
  value: string;
  onChange: (next: string) => void;
  onSubmit: (prompt: string, files?: File[]) => void;
  onStop?: () => void;
  streaming?: boolean;
  agentSlug?: string;
  agents?: AgentDefinition[];
  onAgentSlug?: (slug: string) => void;
  lockAgent?: "prime";
  onOpenHistory?: () => void;
  historyCount?: number;
  model: string;
  models: ModelOption[];
  onModel: (ref: string) => void;
  effort?: ReasoningEffort;
  onEffort?: (next: ReasoningEffort) => void;
  mode: CopilotMode;
  onMode: (mode: CopilotMode) => void;
  compact?: boolean;
  placeholder?: string;
  rotateSkillHints?: boolean;
  pendingActions?: PendingAction[];
  onDecideAction?: (
    actionId: number,
    decision: ApprovalDecision,
    comment: string,
    options?: { approveAllPending?: boolean; rejectAllPending?: boolean },
  ) => void;
  contextUsedTokens?: number;
  contextLimitTokens?: number;
}) {
  const [pending, setPending] = useState<PendingAttachment[]>([]);
  const [dragOver, setDragOver] = useState(false);
  const [isFocused, setIsFocused] = useState(false);
  const [hintIdx, setHintIdx] = useState(0);
  const [slashHighlightIdx, setSlashHighlightIdx] = useState(0);
  const [slashDismissedFor, setSlashDismissedFor] = useState<string | null>(null);
  const [inspectApprovalOpen, setInspectApprovalOpen] = useState(false);
  const [plusMenuOpen, setPlusMenuOpen] = useState(false);
  const [plusMenuPos, setPlusMenuPos] = useState<{ right: number; bottom: number } | null>(null);
  const [popoverCoords, setPopoverCoords] = useState<{
    left: number;
    width: number;
    openDown: boolean;
    top?: number;
    bottom?: number;
    maxHeight: number;
  } | null>(null);

  const fileInputRef = useRef<HTMLInputElement>(null);
  const formRef = useRef<HTMLFormElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const plusBtnRef = useRef<HTMLButtonElement>(null);
  const plusMenuRef = useRef<HTMLDivElement>(null);
  const pendingRef = useRef<PendingAttachment[]>(pending);
  pendingRef.current = pending;

  const { data: slashPayload } = useSWR<SlashCommandsPayload>("/api/skills/commands", apiGet);
  const allCommands = slashPayload?.commands ?? [];
  const rotatingHints = useMemo(() => {
    const serverHints = slashPayload?.composer_hints?.filter((h) => h.trim()) ?? [];
    return serverHints.length > 0 ? serverHints : FALLBACK_ROTATING_HINTS;
  }, [slashPayload]);

  const modelGroups = useMemo(() => {
    const filtered = (models || []).filter((m) => isChatCapableModel(m, model));
    const byProv = new Map<string, { providerId: string; providerLabel: string; items: ModelOption[] }>();
    for (const m of filtered) {
      const pid = m.provider_id || (m.ref.includes("/") ? m.ref.split("/")[0] : "default");
      const entry = byProv.get(pid) ?? {
        providerId: pid,
        providerLabel: m.provider_label || pid,
        items: [],
      };
      entry.items.push(m);
      byProv.set(pid, entry);
    }
    const groups = Array.from(byProv.values());
    const activePid = model && model !== "auto" && model.includes("/") ? model.split("/")[0] : "";
    if (activePid) {
      groups.sort((a, b) => (a.providerId === activePid ? -1 : b.providerId === activePid ? 1 : 0));
    }
    return groups;
  }, [models, model]);

  const effectiveModelValue = !model || model === "auto" ? "auto" : model;
  const activeModelObj = models.find((m) => m.ref === effectiveModelValue);
  const activeModelLabel =
    effectiveModelValue === "auto"
      ? "Auto"
      : activeModelObj?.label || effectiveModelValue.split("/").slice(1).join("/") || effectiveModelValue;

  useEffect(() => {
    return () => {
      for (const item of pendingRef.current) {
        if (item.previewUrl) URL.revokeObjectURL(item.previewUrl);
      }
    };
  }, []);

  // Rotate one-by-one skill hint placeholder cleanly while composer is idle & empty
  useEffect(() => {
    if (!rotateSkillHints || value.length > 0 || streaming || isFocused || rotatingHints.length <= 1) return;
    if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const timer = window.setInterval(() => {
      setHintIdx((n) => (n + 1) % rotatingHints.length);
    }, 4500);
    return () => window.clearInterval(timer);
  }, [rotateSkillHints, value.length, streaming, isFocused, rotatingHints.length]);

  // Listen for "Try in chat" insertions from SkillHelpModal
  useEffect(() => {
    return onComposerInsert((nextText) => {
      const el = textareaRef.current;
      if (!el || el.offsetParent === null) return;
      setSlashDismissedFor(null);
      onChange(nextText);
      window.setTimeout(() => {
        el.focus();
        el.setSelectionRange(nextText.length, nextText.length);
      }, 20);
    });
  }, [onChange]);

  // Detect active trailing `/query` token for live Slash Command autocomplete
  const slashMatch = useMemo(() => {
    const m = value.match(/(^|\s)(\/[a-z0-9-]*)$/i);
    if (!m) return null;
    const fullToken = m[2]; // e.g. "/" or "/cha"
    const query = fullToken.slice(1).toLowerCase();
    const startIdx = value.length - fullToken.length;
    return { token: fullToken, query, startIdx };
  }, [value]);

  const filteredCommands = useMemo(() => {
    if (!slashMatch) return [];
    const q = slashMatch.query;
    if (!q) return allCommands;
    return allCommands.filter((c) => {
      const hay = `${c.command} ${c.title} ${c.category} ${c.summary} ${c.connectors.join(" ")}`.toLowerCase();
      return hay.includes(q);
    });
  }, [slashMatch, allCommands]);

  const slashOpen = Boolean(
    isFocused &&
      slashMatch &&
      allCommands.length > 0 &&
      filteredCommands.length > 0 &&
      slashDismissedFor !== value,
  );

  // Detect already-selected leading `/command ...` to show active skill pill above textarea
  const activeLeadingCmd: SlashSkillCommand | null = useMemo(() => {
    const m = value.match(/^\s*(\/[a-z][a-z0-9-]*)(?:\s|$)/i);
    if (!m) return null;
    const target = m[1].toLowerCase();
    // Don't show pill if user is still typing the `/` token before any space
    if (slashMatch && slashMatch.startIdx === value.search(/\S/)) return null;
    return allCommands.find((c) => c.command.toLowerCase() === target) ?? null;
  }, [value, allCommands, slashMatch]);

  useEffect(() => {
    setSlashHighlightIdx(0);
  }, [slashMatch?.query]);

  // Keep highlighted slash row scrolled into view
  useEffect(() => {
    if (!slashOpen || !listRef.current) return;
    const activeBtn = listRef.current.querySelector<HTMLElement>(`[data-slash-idx="${slashHighlightIdx}"]`);
    activeBtn?.scrollIntoView({ block: "nearest" });
  }, [slashOpen, slashHighlightIdx]);

  // Position `.slash-popover` in viewport portal so ancestor overflow:hidden never clips it
  useEffect(() => {
    if (!slashOpen) {
      setPopoverCoords(null);
      return;
    }
    function updatePos() {
      const el = formRef.current;
      if (!el) return;
      const r = el.getBoundingClientRect();
      const vw = window.innerWidth;
      const vh = window.innerHeight;
      const spaceAbove = r.top - 14;
      const spaceBelow = vh - r.bottom - 14;
      const openDown = !compact && spaceBelow > spaceAbove && spaceAbove < 320;
      const width = Math.min(Math.max(r.width, 350), vw - 24);
      const left = Math.max(12, Math.min(r.left, vw - width - 12));
      const maxHeight = Math.max(180, Math.min(340, openDown ? spaceBelow : spaceAbove));
      setPopoverCoords({
        left,
        width,
        openDown,
        top: openDown ? r.bottom + 8 : undefined,
        bottom: openDown ? undefined : vh - r.top + 8,
        maxHeight,
      });
    }
    function onDocDown(e: MouseEvent) {
      const target = e.target as Node;
      if (formRef.current?.contains(target) || listRef.current?.closest(".slash-popover")?.contains(target)) {
        return;
      }
      setSlashDismissedFor(value);
      setIsFocused(false);
    }
    updatePos();
    window.addEventListener("resize", updatePos);
    window.addEventListener("scroll", updatePos, true);
    document.addEventListener("mousedown", onDocDown);
    return () => {
      window.removeEventListener("resize", updatePos);
      window.removeEventListener("scroll", updatePos, true);
      document.removeEventListener("mousedown", onDocDown);
    };
  }, [slashOpen, compact, value, filteredCommands.length]);

  // Position & dismiss unified `+` action menu (Skills + Attachments)
  useEffect(() => {
    if (!plusMenuOpen) {
      setPlusMenuPos(null);
      return;
    }
    function updatePlusPos() {
      const btn = plusBtnRef.current;
      if (!btn) return;
      const r = btn.getBoundingClientRect();
      setPlusMenuPos({
        right: Math.max(12, window.innerWidth - r.right),
        bottom: Math.max(12, window.innerHeight - r.top + 8),
      });
    }
    function onDocDown(e: MouseEvent) {
      const target = e.target as Node;
      if (plusMenuRef.current?.contains(target) || plusBtnRef.current?.contains(target)) return;
      setPlusMenuOpen(false);
    }
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") setPlusMenuOpen(false);
    }
    updatePlusPos();
    window.addEventListener("resize", updatePlusPos);
    window.addEventListener("scroll", updatePlusPos, true);
    document.addEventListener("mousedown", onDocDown);
    document.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("resize", updatePlusPos);
      window.removeEventListener("scroll", updatePlusPos, true);
      document.removeEventListener("mousedown", onDocDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [plusMenuOpen]);

  // Context window usage estimate (conversation history + live draft + queued attachments)
  const effectiveCtxLimit = contextLimitTokens ?? inferModelContextLimit(model);
  const draftTokens = Math.ceil((value?.length || 0) / 4);
  const pendingAttTokens = pending.reduce((acc, item) => acc + (item.isImage ? 1200 : Math.min(4000, Math.ceil(item.file.size / 4))), 0);
  const totalCtxTokens = Math.max(0, contextUsedTokens + draftTokens + pendingAttTokens);
  const ctxPercentRaw = effectiveCtxLimit > 0 ? (totalCtxTokens / effectiveCtxLimit) * 100 : 0;
  const ctxPercent = Math.min(100, totalCtxTokens > 0 ? Math.max(1, Math.round(ctxPercentRaw)) : 0);
  const ctxTone = ctxPercent >= 85 ? "danger" : ctxPercent >= 60 ? "warn" : "normal";
  const donutRadius = 8;
  const donutCircumference = 2 * Math.PI * donutRadius;
  const donutOffset = donutCircumference * (1 - ctxPercent / 100);

  const plusMenuNode =
    plusMenuOpen && plusMenuPos
      ? createPortal(
          <div
            ref={plusMenuRef}
            className="composer-plus-menu"
            role="menu"
            aria-label="Add skill or attachment"
            style={{
              position: "fixed",
              right: plusMenuPos.right,
              bottom: plusMenuPos.bottom,
            }}
          >
            {allCommands.length > 0 ? (
              <button
                type="button"
                role="menuitem"
                className="composer-plus-item"
                onClick={() => {
                  setPlusMenuOpen(false);
                  triggerSlashButton();
                }}
              >
                <span className="composer-plus-icon mono">/</span>
                <span className="composer-plus-copy">
                  <strong>Use a Skill</strong>
                  <small>Insert /slash command ({allCommands.length} skills)</small>
                </span>
              </button>
            ) : null}
            <button
              type="button"
              role="menuitem"
              className="composer-plus-item"
              onClick={() => {
                setPlusMenuOpen(false);
                fileInputRef.current?.click();
              }}
            >
              <span className="composer-plus-icon">
                <Icon name="paperclip" size={13} />
              </span>
              <span className="composer-plus-copy">
                <strong>Attach File or Screenshot</strong>
                <small>CSV, Excel (.xlsx), PDF, image, code, or logs</small>
              </span>
            </button>
            {allCommands.length > 0 ? (
              <>
                <div className="composer-plus-divider" />
                <button
                  type="button"
                  role="menuitem"
                  className="composer-plus-item is-subtle"
                  onClick={() => {
                    setPlusMenuOpen(false);
                    emitOpenSkillHelp();
                  }}
                >
                  <span className="composer-plus-icon">
                    <Icon name="book" size={13} />
                  </span>
                  <span className="composer-plus-copy">
                    <strong>Know what skill to use</strong>
                    <small>Browse examples &amp; connector guide</small>
                  </span>
                </button>
              </>
            ) : null}
          </div>,
          document.body,
        )
      : null;

  const [gateInputVal, setGateInputVal] = useState("");
  const effectiveAgentSlug = lockAgent ?? agentSlug;
  const activeAgent = agents.find((a) => a.slug === effectiveAgentSlug);
  const inbuiltAgents = agents.filter((a) => a.kind === "inbuilt");
  const workflowAgents = agents.filter((a) => a.kind === "workflow");
  const customAgents = agents.filter((a) => a.kind === "custom");
  const activeAgentLabel = effectiveAgentSlug === "prime" ? "Prime" : activeAgent?.name ?? "Prime";
  void model;
  void models;
  void onModel;

  function addFiles(rawList: File[]) {
    if (!rawList.length) return;
    const nextItems: PendingAttachment[] = rawList.slice(0, 8).map((f, idx) => {
      const normalized = normalizePastedFile(f, idx);
      const isImage = normalized.type.startsWith("image/") || /\.(png|jpe?g|webp|gif)$/i.test(normalized.name);
      return {
        id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
        file: normalized,
        isImage,
        previewUrl: isImage ? URL.createObjectURL(normalized) : undefined,
      };
    });
    setPending((prev) => [...prev, ...nextItems].slice(0, 8));
  }

  function removeAttachment(id: string) {
    setPending((prev) => {
      const target = prev.find((p) => p.id === id);
      if (target?.previewUrl) URL.revokeObjectURL(target.previewUrl);
      return prev.filter((p) => p.id !== id);
    });
  }

  function clearAttachments() {
    for (const item of pending) {
      if (item.previewUrl) URL.revokeObjectURL(item.previewUrl);
    }
    setPending([]);
  }

  function selectSlashCommand(cmd: SlashSkillCommand) {
    const replacement = `${cmd.command} `;
    let nextVal = replacement;
    if (slashMatch) {
      nextVal = value.slice(0, slashMatch.startIdx) + replacement;
    }
    setSlashDismissedFor(null);
    onChange(nextVal);
    if (!lockAgent && mode !== "Agent") {
      onMode("Agent");
    }
    window.setTimeout(() => {
      const el = textareaRef.current;
      if (el) {
        el.focus();
        el.setSelectionRange(nextVal.length, nextVal.length);
      }
    }, 10);
  }

  function clearLeadingCommand() {
    if (!activeLeadingCmd) return;
    const cleaned = value.replace(/^\s*\/[a-z][a-z0-9-]*\s*/i, "");
    onChange(cleaned);
    textareaRef.current?.focus();
  }

  function triggerSlashButton() {
    setSlashDismissedFor(null);
    setIsFocused(true);
    const next = value.trim() ? `${value.trimEnd()} /` : "/";
    onChange(next);
    window.setTimeout(() => {
      const el = textareaRef.current;
      if (el) {
        el.focus();
        el.setSelectionRange(next.length, next.length);
      }
    }, 10);
  }

  function submitCurrent() {
    if (streaming) {
      onStop?.();
      return;
    }
    const trimmed = value.trim();
    if (!trimmed && pending.length === 0) return;
    const attachedFiles = pending.map((p) => p.file);
    clearAttachments();
    onSubmit(trimmed, attachedFiles.length ? attachedFiles : undefined);
  }

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    void ensureDesktopNotificationPermission(false);
    submitCurrent();
  }

  function handlePaste(e: ClipboardEvent<HTMLTextAreaElement>) {
    const dt = e.clipboardData;
    if (!dt) return;
    const pastedFiles: File[] = [];
    if (dt.items && dt.items.length > 0) {
      for (let i = 0; i < dt.items.length; i++) {
        const item = dt.items[i];
        if (item.kind === "file") {
          const f = item.getAsFile();
          if (f) pastedFiles.push(f);
        }
      }
    } else if (dt.files && dt.files.length > 0) {
      for (let i = 0; i < dt.files.length; i++) {
        pastedFiles.push(dt.files[i]);
      }
    }
    if (pastedFiles.length > 0) {
      const hasPlainText = Boolean(dt.getData("text/plain")?.trim());
      if (!hasPlainText) e.preventDefault();
      addFiles(pastedFiles);
    }
  }

  function handleDragOver(e: DragEvent<HTMLFormElement>) {
    if (e.dataTransfer?.types?.includes("Files")) {
      e.preventDefault();
      setDragOver(true);
    }
  }

  function handleDragLeave(e: DragEvent<HTMLFormElement>) {
    if (!e.currentTarget.contains(e.relatedTarget as Node)) {
      setDragOver(false);
    }
  }

  function handleDrop(e: DragEvent<HTMLFormElement>) {
    if (e.dataTransfer?.files && e.dataTransfer.files.length > 0) {
      e.preventDefault();
      setDragOver(false);
      addFiles(Array.from(e.dataTransfer.files));
    } else {
      setDragOver(false);
    }
  }

  const canSend = streaming || Boolean(value.trim()) || pending.length > 0;
  const staticFallbackPlaceholder =
    placeholder ??
    (effectiveAgentSlug === "data-analyst"
      ? "Type /sql or write queries for MSSQL, Oracle, PostgreSQL, or MySQL…"
      : effectiveAgentSlug === "analyzer"
        ? "Type /dql to author Dynatrace logs/DQL, or paste an error screenshot…"
        : effectiveAgentSlug === "itsm"
          ? "Type /triage or /change-request, or paste a ServiceNow ticket screenshot…"
          : effectiveAgentSlug === "configuration"
            ? "Onboard a team, link a CMDB app, or paste config snippets…"
            : effectiveAgentSlug === "formatting"
              ? "Type /humanize or paste raw notes/logs to format cleanly…"
              : mode === "Agent"
                ? "Type / to pick a skill, paste a screenshot (Cmd/Ctrl+V), or drop a file…"
                : mode === "Plan"
                  ? "Ask Prime to produce a change, rollback, or triage plan…"
                  : "Type / to pick a skill, or ask Prime about incidents, telemetry & runbooks…");

  const activeHintText = rotatingHints[hintIdx % rotatingHints.length] || staticFallbackPlaceholder;
  const showAnimatedHint = rotateSkillHints && value.length === 0 && !streaming && effectiveAgentSlug === "prime";

  const slashPopoverNode =
    slashOpen && popoverCoords
      ? createPortal(
          <div
            className="slash-popover"
            role="listbox"
            aria-label="Slash skill commands"
            style={
              {
                left: popoverCoords.left,
                width: popoverCoords.width,
                top: popoverCoords.top,
                bottom: popoverCoords.bottom,
                maxHeight: popoverCoords.maxHeight,
              } as CSSProperties
            }
            onMouseDown={(e) => e.preventDefault()}
          >
            <div className="slash-popover-head">
              <span>
                <Icon name="sparkle" size={12} /> Select a Skill Command
                {slashMatch?.query ? (
                  <code className="mono" style={{ marginLeft: 6, color: "var(--pfizer)" }}>
                    /{slashMatch.query}
                  </code>
                ) : null}
              </span>
              <span className="slash-popover-count">{filteredCommands.length} skills</span>
            </div>

            <div className="slash-popover-list" ref={listRef}>
              {filteredCommands.map((cmd, idx) => {
                const isSel = idx === slashHighlightIdx;
                return (
                  <button
                    key={cmd.command}
                    type="button"
                    role="option"
                    aria-selected={isSel}
                    data-slash-idx={idx}
                    className={`slash-item${isSel ? " is-selected" : ""}`}
                    onMouseEnter={() => setSlashHighlightIdx(idx)}
                    onClick={() => selectSlashCommand(cmd)}
                  >
                    <span className="slash-item-icon">
                      <Icon name={agentGlyph(cmd.icon)} size={14} />
                    </span>
                    <span className="slash-item-body">
                      <span className="slash-item-top">
                        <code className="slash-item-cmd mono">{cmd.command}</code>
                        <strong className="slash-item-title">{cmd.title}</strong>
                        <span className="slash-item-cat">{cmd.category}</span>
                      </span>
                      <span className="slash-item-desc">{cmd.summary}</span>
                      {cmd.connectors.length > 0 ? (
                        <span className="slash-item-conns">
                          {cmd.connectors.slice(0, 3).map((cn) => (
                            <span key={cn} className="slash-conn-chip">
                              {cn}
                            </span>
                          ))}
                        </span>
                      ) : null}
                    </span>
                  </button>
                );
              })}
            </div>

            <div className="slash-popover-foot">
              <span>↑↓ navigate · Enter select · Esc close</span>
              <button
                type="button"
                className="slash-help-link"
                onClick={() => {
                  setSlashDismissedFor(value);
                  emitOpenSkillHelp(filteredCommands[slashHighlightIdx]?.command);
                }}
              >
                <Icon name="book" size={12} /> Know what skill to use →
              </button>
            </div>
          </div>,
          document.body,
        )
      : null;

  const activePending = useMemo(
    () => (pendingActions || []).filter((a) => a.status === "pending"),
    [pendingActions],
  );
  const primaryPending = activePending[0] ?? null;

  useEffect(() => {
    setInspectApprovalOpen(false);
  }, [primaryPending?.id]);

  const primaryPayloadPreview = useMemo(() => {
    if (!primaryPending) return "";
    const args = primaryPending.arguments || {};
    if (primaryPending.tool === "run_shell_command" && typeof args.command === "string") {
      return args.command;
    }
    if (primaryPending.tool === "run_python_script" && typeof args.code === "string") {
      return args.code;
    }
    try {
      return JSON.stringify(args, null, 2);
    } catch {
      return String(args);
    }
  }, [primaryPending]);

  return (
    <form
      ref={formRef}
      className={`composer${compact ? " composer-compact" : ""}${dragOver ? " is-drag-over" : ""}${primaryPending && onDecideAction ? " has-pending-approval" : ""}`}
      onSubmit={handleSubmit}
      onDragOver={handleDragOver}
      onDragLeave={handleDragLeave}
      onDrop={handleDrop}
    >
      {slashPopoverNode}
      {plusMenuNode}

      {/* Sticky Approval Guard Bar attached directly to the Chat Input box */}
      {primaryPending && onDecideAction ? (
        <div className="composer-approval-dock" role="region" aria-label="Approval required">
          <div className="composer-approval-head">
            <span className="composer-approval-title">
              <span className="composer-approval-dot" aria-hidden="true" />
              <Icon name="shield" size={13} />
              <span>Approval required</span>
              {activePending.length > 1 ? (
                <span className="composer-approval-count">{activePending.length} pending</span>
              ) : null}
            </span>
            <div className="composer-approval-meta">
              <span className="composer-approval-tool mono">{primaryPending.tool}</span>
              {primaryPayloadPreview ? (
                <button
                  type="button"
                  className="composer-approval-inspect"
                  onClick={() => setInspectApprovalOpen((v) => !v)}
                  aria-expanded={inspectApprovalOpen}
                >
                  {inspectApprovalOpen ? "Hide" : "Inspect"}
                </button>
              ) : null}
            </div>
          </div>

          <div className="composer-approval-summary" title={primaryPending.summary}>
            {primaryPending.summary}
            {activePending.length > 1 ? (
              <span className="composer-approval-more">
                {" "}
                (+{activePending.length - 1} more: {activePending.slice(1).map((a) => a.tool).join(", ")})
              </span>
            ) : null}
          </div>

          {inspectApprovalOpen && primaryPayloadPreview ? (
            <pre className="composer-approval-preview">{primaryPayloadPreview}</pre>
          ) : null}

          {primaryPending.tool === "workflow_gate" &&
          String((primaryPending.arguments as Record<string, unknown> | undefined)?.gate_mode || "") === "input" ? (
            <div style={{ margin: "6px 0 8px" }}>
              <input
                className="input"
                style={{ width: "100%", height: 34, fontSize: 12.5 }}
                value={gateInputVal}
                onChange={(e) => setGateInputVal(e.target.value)}
                placeholder={String(
                  (primaryPending.arguments as Record<string, unknown> | undefined)?.input_placeholder ||
                    "Enter input value to pass to the next workflow step…",
                )}
              />
            </div>
          ) : null}

          <div className="composer-approval-actions">
            <button
              type="button"
              className="btn-approval-quick"
              disabled={streaming}
              onClick={() => {
                const cmt = primaryPending.tool === "workflow_gate" ? gateInputVal.trim() : "";
                setGateInputVal("");
                onDecideAction(primaryPending.id, "allow_once", cmt);
              }}
              title="Approve this single action and resume immediately"
            >
              <Icon name="check" size={13} />
              <span>
                {primaryPending.tool === "workflow_gate" ? "Approve & Continue" : "Quick Approve"}
              </span>
            </button>
            <button
              type="button"
              className="btn-approval-session"
              disabled={streaming}
              onClick={() =>
                onDecideAction(primaryPending.id, "allow_session", "", {
                  approveAllPending: true,
                })
              }
              title="Approve all pending actions and auto-allow non-destructive actions for the rest of this session"
            >
              <Icon name="shield" size={13} />
              <span>Approve All for Session</span>
            </button>
            <button
              type="button"
              className="btn-approval-deny"
              disabled={streaming}
              onClick={() =>
                onDecideAction(primaryPending.id, "reject", "", {
                  rejectAllPending: activePending.length > 1,
                })
              }
              title={activePending.length > 1 ? "Deny all pending actions" : "Deny this action"}
            >
              <Icon name="close" size={13} />
              <span>Deny</span>
            </button>
          </div>
        </div>
      ) : null}

      <input
        ref={fileInputRef}
        type="file"
        multiple
        accept="image/*,.pdf,.xlsx,.xlsm,.xls,.txt,.md,.log,.csv,.json,.yaml,.yml,.sql,.dql,.py,.sh,.ps1,.js,.ts,.tsx,.xml,.html"
        style={{ display: "none" }}
        aria-label="Attach screenshot or file"
        onChange={(e) => {
          const picked = Array.from(e.target.files ?? []);
          if (picked.length) addFiles(picked);
          e.target.value = "";
        }}
      />

      {/* Active `/` Skill Context Pill */}
      {activeLeadingCmd ? (
        <div className="slash-active-bar" role="status">
          <span className="slash-active-badge">
            <Icon name={agentGlyph(activeLeadingCmd.icon)} size={12} />
            <code className="mono">{activeLeadingCmd.command}</code>
            <span>{activeLeadingCmd.title}</span>
          </span>
          <div style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
            <button
              type="button"
              className="slash-active-doc"
              onClick={() => emitOpenSkillHelp(activeLeadingCmd.command)}
              title="Open skill documentation & example"
            >
              Docs
            </button>
            <button
              type="button"
              className="slash-active-clear"
              onClick={clearLeadingCommand}
              aria-label={`Remove ${activeLeadingCmd.command} prefix`}
              title="Clear skill command"
            >
              <Icon name="close" size={11} />
            </button>
          </div>
        </div>
      ) : null}

      {/* Pasted / Dropped Screenshot & File Preview Strip */}
      {pending.length > 0 ? (
        <div className="composer-attachments" aria-label="Pending attachments">
          {pending.map((item) =>
            item.isImage && item.previewUrl ? (
              <div
                key={item.id}
                className="composer-att-thumb"
                title={`${item.file.name} (${formatBytes(item.file.size)})`}
              >
                <img src={item.previewUrl} alt={item.file.name} />
                <div className="composer-att-thumb-meta">
                  <span className="mono">{item.file.name}</span>
                  <small>{formatBytes(item.file.size)}</small>
                </div>
                <button
                  type="button"
                  className="composer-att-remove"
                  aria-label={`Remove ${item.file.name}`}
                  onClick={() => removeAttachment(item.id)}
                >
                  <Icon name="close" size={11} />
                </button>
              </div>
            ) : (
              <div
                key={item.id}
                className="composer-att-chip"
                title={`${item.file.name} (${formatBytes(item.file.size)})`}
              >
                <span className="pill pill-pfizer mono" style={{ fontSize: 9.5, padding: "1px 5px" }}>
                  {fileExtBadge(item.file.name)}
                </span>
                <span className="composer-att-name mono">{item.file.name}</span>
                <small style={{ color: "var(--steel)", fontSize: 10.5 }}>{formatBytes(item.file.size)}</small>
                <button
                  type="button"
                  className="composer-att-remove"
                  aria-label={`Remove ${item.file.name}`}
                  onClick={() => removeAttachment(item.id)}
                >
                  <Icon name="close" size={11} />
                </button>
              </div>
            ),
          )}
        </div>
      ) : null}

      <div className="composer-input-wrap">
        {showAnimatedHint ? (
          <div key={hintIdx} className="composer-rot-hint" aria-hidden="true">
            {activeHintText}
          </div>
        ) : null}
        <textarea
          ref={textareaRef}
          aria-label={`Message ${activeAgent?.name || "Prime"}`}
          value={value}
          onChange={(e) => {
            setSlashDismissedFor(null);
            onChange(e.target.value);
            emitMascotReading(e.currentTarget, true);
          }}
          onFocus={(e) => {
            setIsFocused(true);
            emitMascotReading(e.currentTarget, false);
          }}
          onKeyUp={(e) => emitMascotReading(e.currentTarget, false)}
          onClick={(e) => emitMascotReading(e.currentTarget, false)}
          onSelect={(e) => emitMascotReading(e.currentTarget, false)}
          onBlur={() => {
            setIsFocused(false);
            emitMascotBlur();
          }}
          onPaste={handlePaste}
          placeholder={showAnimatedHint ? "" : staticFallbackPlaceholder}
          onKeyDown={(e) => {
            if (slashOpen && filteredCommands.length > 0) {
              if (e.key === "ArrowDown") {
                e.preventDefault();
                setSlashHighlightIdx((i) => (i + 1) % filteredCommands.length);
                return;
              }
              if (e.key === "ArrowUp") {
                e.preventDefault();
                setSlashHighlightIdx((i) => (i - 1 + filteredCommands.length) % filteredCommands.length);
                return;
              }
              if ((e.key === "Enter" || e.key === "Tab") && !e.shiftKey) {
                e.preventDefault();
                const chosen = filteredCommands[slashHighlightIdx] ?? filteredCommands[0];
                if (chosen) selectSlashCommand(chosen);
                return;
              }
              if (e.key === "Escape") {
                e.preventDefault();
                setSlashDismissedFor(value);
                return;
              }
            }
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              submitCurrent();
            }
          }}
        />
      </div>

      <div className="composer-tools">
        <div className="composer-left">
          {/* FIRST selector: Locked ★ Prim badge on Home, or full Agent Selector (Inbuilt + Custom) in App Command Center */}
          {lockAgent === "prime" ? (
            <span
              className="model-pill-select agent-pill-select is-prime agent-pill-locked"
              title="Prime (Master Orchestrator — delegates across all Inbuilt & Custom agents)"
            >
              <Icon name="star" size={12} />
              <span className="pill-select-value">{shortPillLabel("Prime", 5)}</span>
            </span>
          ) : (
            <label
              className={`model-pill-select agent-pill-select${effectiveAgentSlug === "prime" ? " is-prime" : ""}`}
              title={`${activeAgentLabel}${activeAgent?.description ? ` — ${activeAgent.description}` : ""}`}
            >
              <Icon name={effectiveAgentSlug === "prime" ? "star" : agentGlyph(activeAgent?.icon)} size={12} />
              <span className="pill-select-value">{shortPillLabel(activeAgentLabel, 5)}</span>
              <Icon name="chevron" size={10} className="pill-select-caret" />
              <select
                value={effectiveAgentSlug}
                onChange={(e) => onAgentSlug?.(e.target.value)}
                aria-label="Select agent"
              >
                <option value="prime">Prime (Orchestrator)</option>
                {inbuiltAgents.length > 0 ? (
                  <optgroup label="Inbuilt Agents">
                    {inbuiltAgents.map((a) => (
                      <option key={a.slug} value={a.slug}>
                        {a.name}
                      </option>
                    ))}
                  </optgroup>
                ) : null}
                {workflowAgents.length > 0 ? (
                  <optgroup label="Workflows (Flow)">
                    {workflowAgents.map((a) => (
                      <option key={a.slug} value={a.slug}>
                        [Flow] {a.name}
                      </option>
                    ))}
                  </optgroup>
                ) : null}
                {customAgents.length > 0 ? (
                  <optgroup label="Custom Agents">
                    {customAgents.map((a) => (
                      <option key={a.slug} value={a.slug}>
                        {a.name}
                      </option>
                    ))}
                  </optgroup>
                ) : null}
              </select>
            </label>
          )}

          <label
            className={`model-pill-select composer-mode-select${mode === "Agent" ? " is-agent" : ""}`}
            title={`Mode: ${MODE_META[mode].label} — ${MODE_META[mode].hint}`}
          >
            <Icon name={MODE_META[mode].icon} size={11} />
            <span className="pill-select-value">{shortPillLabel(MODE_META[mode].label, 5)}</span>
            <Icon name="chevron" size={10} className="pill-select-caret" />
            <select
              value={mode}
              onChange={(e) => onMode(e.target.value as CopilotMode)}
              aria-label="Select copilot mode"
            >
              {(["Ask", "Plan", "Agent"] as CopilotMode[]).map((m) => (
                <option key={m} value={m}>
                  {MODE_META[m].optionLabel}
                </option>
              ))}
            </select>
          </label>

          {modelGroups.length > 0 ? (
            <label
              className="model-pill-select composer-model-select"
              title={
                effectiveModelValue === "auto"
                  ? "Model: Auto (smart routing by task)"
                  : `Model: ${activeModelObj?.provider_label || "Provider"} · ${activeModelLabel}`
              }
            >
              <Icon name="cpu" size={12} />
              <span className="pill-select-value">{shortPillLabel(activeModelLabel)}</span>
              <Icon name="chevron" size={10} className="pill-select-caret" />
              <select
                value={effectiveModelValue}
                onChange={(e) => onModel(e.target.value)}
                aria-label="Select model"
              >
                <option value="auto">Auto (Smart Routing)</option>
                {modelGroups.map((grp) => (
                  <optgroup key={grp.providerId} label={grp.providerLabel}>
                    {grp.items.map((m) => (
                      <option key={m.ref} value={m.ref}>
                        {m.label}
                      </option>
                    ))}
                  </optgroup>
                ))}
              </select>
            </label>
          ) : null}

          {onEffort ? (
            <label
              className={`model-pill-select composer-effort-select${effort !== "auto" ? " is-active" : ""}`}
              title={`Reasoning effort: ${EFFORT_LABELS[effort]} (controls depth vs speed)`}
            >
              <Icon name="sliders" size={11} />
              <span className="pill-select-value">{shortPillLabel(EFFORT_LABELS[effort])}</span>
              <Icon name="chevron" size={10} className="pill-select-caret" />
              <select
                value={effort}
                onChange={(e) => onEffort(e.target.value as ReasoningEffort)}
                aria-label="Select reasoning effort"
              >
                <option value="auto">Effort: Auto</option>
                <option value="low">Effort: Low (Fast)</option>
                <option value="medium">Effort: Medium</option>
                <option value="high">Effort: High (Deep)</option>
              </select>
            </label>
          ) : null}

          {onOpenHistory ? (
            <button
              type="button"
              className="model-pill-select composer-history-btn"
              onClick={onOpenHistory}
              aria-label="Open chat history"
              title="Browse & search all Homepage Prime conversations"
            >
              <Icon name="history" size={12} />
              <span>History</span>
              {historyCount > 0 ? <span className="composer-history-count">{historyCount}</span> : null}
            </button>
          ) : null}
        </div>

        <div className="composer-right">
          <div
            className={`composer-ctx-donut is-${ctxTone}`}
            role="meter"
            aria-label="Context window usage"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={ctxPercent}
            title={`Context window: ${ctxPercent}% (${formatCompactTokens(totalCtxTokens)} / ${formatCompactTokens(effectiveCtxLimit)} est. tokens). When full, older turns are automatically summarized or trimmed to fit the model limit — start a New Chat anytime for a fresh context.`}
          >
            <svg width="20" height="20" viewBox="0 0 22 22" aria-hidden="true">
              <circle className="ctx-donut-track" cx="11" cy="11" r={donutRadius} />
              <circle
                className="ctx-donut-fill"
                cx="11"
                cy="11"
                r={donutRadius}
                strokeDasharray={donutCircumference}
                strokeDashoffset={donutOffset}
              />
            </svg>
            <span className="composer-ctx-pct mono">{ctxPercent}%</span>
          </div>

          <button
            ref={plusBtnRef}
            type="button"
            className={`composer-plus-btn${plusMenuOpen ? " is-open" : ""}`}
            disabled={streaming}
            onClick={() => setPlusMenuOpen((v) => !v)}
            aria-label="Add skill or attachment"
            aria-expanded={plusMenuOpen}
            aria-haspopup="menu"
            title="Insert Skill (/) or attach file / screenshot"
          >
            <Icon name="plus" size={15} />
          </button>

          <button
            type="submit"
            className={`send-pill${streaming ? " is-stop" : ""}`}
            disabled={!canSend}
            aria-label={streaming ? "Stop streaming" : "Send message"}
            title={streaming ? "Stop" : "Send (Enter)"}
          >
            <Icon name={streaming ? "stop" : "send"} size={14} />
          </button>
        </div>
      </div>
    </form>
  );
}
