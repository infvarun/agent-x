import { type ClipboardEvent, type DragEvent, type FormEvent, useEffect, useRef, useState } from "react";
import { formatBytes } from "../api";
import { emitMascotBlur, emitMascotReading } from "../lib/mascotBus";
import type { AgentDefinition, CopilotMode, ModelOption } from "../types";
import { Icon, type Glyph } from "./Icons";

const MODES: CopilotMode[] = ["Ask", "Plan", "Agent"];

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
  mode,
  onMode,
  compact = false,
  placeholder,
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
  mode: CopilotMode;
  onMode: (mode: CopilotMode) => void;
  compact?: boolean;
  placeholder?: string;
}) {
  const [pending, setPending] = useState<PendingAttachment[]>([]);
  const [dragOver, setDragOver] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const pendingRef = useRef<PendingAttachment[]>(pending);
  pendingRef.current = pending;

  useEffect(() => {
    return () => {
      for (const item of pendingRef.current) {
        if (item.previewUrl) URL.revokeObjectURL(item.previewUrl);
      }
    };
  }, []);

  const effectiveAgentSlug = lockAgent ?? agentSlug;
  const activeAgent = agents.find((a) => a.slug === effectiveAgentSlug);
  const inbuiltAgents = agents.filter((a) => a.kind === "inbuilt");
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

  return (
    <form
      className={`composer${compact ? " composer-compact" : ""}${dragOver ? " is-drag-over" : ""}`}
      onSubmit={handleSubmit}
      onDragOver={handleDragOver}
      onDragLeave={handleDragLeave}
      onDrop={handleDrop}
    >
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

      {/* Pasted / Dropped Screenshot & File Preview Strip */}
      {pending.length > 0 ? (
        <div className="composer-attachments" aria-label="Pending attachments">
          {pending.map((item) =>
            item.isImage && item.previewUrl ? (
              <div key={item.id} className="composer-att-thumb" title={`${item.file.name} (${formatBytes(item.file.size)})`}>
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
              <div key={item.id} className="composer-att-chip" title={`${item.file.name} (${formatBytes(item.file.size)})`}>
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

      <textarea
        aria-label={`Message ${activeAgent?.name || "Prime"}`}
        value={value}
        onChange={(e) => {
          onChange(e.target.value);
          emitMascotReading(e.currentTarget, true);
        }}
        onFocus={(e) => emitMascotReading(e.currentTarget, false)}
        onKeyUp={(e) => emitMascotReading(e.currentTarget, false)}
        onClick={(e) => emitMascotReading(e.currentTarget, false)}
        onSelect={(e) => emitMascotReading(e.currentTarget, false)}
        onBlur={() => emitMascotBlur()}
        onPaste={handlePaste}
        placeholder={
          placeholder ??
          (effectiveAgentSlug === "data-analyst"
            ? "Write complex SQL for MSSQL, Oracle, PostgreSQL, or MySQL — or paste a schema/file…"
            : effectiveAgentSlug === "analyzer"
              ? "Analyze Dynatrace logs, write DQL, or paste an error screenshot / log file…"
              : effectiveAgentSlug === "itsm"
                ? "Investigate an Incident, review a Change Request, or paste a ticket screenshot…"
                : effectiveAgentSlug === "configuration"
                  ? "Onboard a team, link a CMDB app, or paste config snippets…"
                  : effectiveAgentSlug === "formatting"
                    ? "Paste raw notes, logs, or screenshots to format cleanly…"
                    : mode === "Agent"
                      ? "Ask Prime, paste a screenshot (Cmd/Ctrl+V), or drop a file to analyze…"
                      : mode === "Plan"
                        ? "Ask Prime to produce a change, rollback, or triage plan…"
                        : "Ask Prime about incidents, telemetry, runbooks, or paste a screenshot/file…")
        }
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            submitCurrent();
          }
        }}
      />
      <div className="composer-tools">
        <div className="composer-left">
          {/* FIRST selector: Locked ★ Prime badge on Home, or full Agent Selector in Command Center */}
          {lockAgent === "prime" ? (
            <span
              className="model-pill-select agent-pill-select is-prime agent-pill-locked"
              title="Homepage Copilot routes exclusively through Prime Orchestrator"
            >
              <Icon name="star" size={12} />
              <span className="pill-select-value">Prime</span>
            </span>
          ) : (
            <label
              className={`model-pill-select agent-pill-select${effectiveAgentSlug === "prime" ? " is-prime" : ""}`}
              title={activeAgent?.description || "Select Orchestrator or Specialist Agent"}
            >
              <Icon name={effectiveAgentSlug === "prime" ? "star" : agentGlyph(activeAgent?.icon)} size={12} />
              <span className="pill-select-value">{activeAgentLabel}</span>
              <Icon name="chevron" size={11} className="pill-select-caret" />
              <select
                value={effectiveAgentSlug}
                onChange={(e) => onAgentSlug?.(e.target.value)}
                aria-label="Select agent"
              >
                <option value="prime">Prime</option>
                {inbuiltAgents.length > 0 ? (
                  <optgroup label="Inbuilt Agents">
                    {inbuiltAgents.map((a) => (
                      <option key={a.slug} value={a.slug}>
                        {a.name}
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

          <div className="mode-toggle composer-mode-toggle" role="group" aria-label="Copilot mode">
            {MODES.map((m) => (
              <button
                key={m}
                type="button"
                aria-pressed={mode === m}
                onClick={() => onMode(m)}
                title={
                  m === "Ask"
                    ? "Read-only tools + concise answers"
                    : m === "Plan"
                      ? "Read-only tools + structured plan.md"
                      : "Full orchestrator: multi-agent tools, DQL, files, browser, and approval-gated actions"
                }
              >
                {m}
              </button>
            ))}
          </div>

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
          <button
            type="button"
            className="composer-attach-btn"
            disabled={streaming}
            onClick={() => fileInputRef.current?.click()}
            aria-label="Attach screenshot or file"
            title="Attach CSV, Excel (.xlsx), PDF, image, screenshot, log, or code file (or paste directly with Cmd/Ctrl+V)"
          >
            <Icon name="paperclip" size={14} />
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
