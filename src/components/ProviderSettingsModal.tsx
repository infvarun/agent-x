import { useEffect, useState } from "react";
import useSWR from "swr";
import { apiGet, apiRequest, formatRelativeTime } from "../api";
import type {
  AgentCatalog,
  AgentDefinition,
  AuditItem,
  AuthConfig,
  ModelOption,
  ProviderModelItem,
  ProviderProtocolType,
  ProvidersPayload,
  ProviderView,
} from "../types";
import { Icon, type Glyph } from "./Icons";
import { Modal } from "./Modal";
import { SkillStudioPanel } from "./SkillStudioPanel";

export type SettingsTab = "providers" | "agents" | "skills" | "audit" | "connectors";

const AGENT_ICON_OPTIONS: { value: string; label: string; glyph: Glyph }[] = [
  { value: "sparkle", label: "Sparkle", glyph: "sparkle" },
  { value: "star", label: "Star", glyph: "star" },
  { value: "ticket", label: "Ticket / ITSM", glyph: "ticket" },
  { value: "activity", label: "Activity / Telemetry", glyph: "activity" },
  { value: "database", label: "Database / SQL", glyph: "database" },
  { value: "terminal", label: "Terminal / DQL", glyph: "terminal" },
  { value: "sliders", label: "Sliders / Config", glyph: "sliders" },
  { value: "layout", label: "Layout / Format", glyph: "layout" },
  { value: "globe", label: "Globe / Browser", glyph: "globe" },
  { value: "shield", label: "Shield / Governance", glyph: "shield" },
];

function safeGlyph(icon?: string): Glyph {
  const found = AGENT_ICON_OPTIONS.find((i) => i.value === icon);
  return found ? found.glyph : "sparkle";
}

export function ProviderStudioPanel({
  providers,
  onSaved,
}: {
  providers: ProvidersPayload | undefined;
  onSaved: (next: ProvidersPayload) => void;
}) {
  const list = providers?.providers ?? [];
  const defaultModel = providers?.default_model ?? "";

  const [selectedId, setSelectedId] = useState<string | "new">(list[0]?.id ?? "ollama");
  const active = selectedId === "new" ? null : list.find((p) => p.id === selectedId) ?? list[0] ?? null;

  const [label, setLabel] = useState("");
  const [slugInput, setSlugInput] = useState("");
  const [ptype, setPtype] = useState<ProviderProtocolType>("openai-compatible");
  const [wireApi, setWireApi] = useState<"completions" | "responses">("completions");
  const [azureApiVersion, setAzureApiVersion] = useState("");
  const [enabled, setEnabled] = useState(true);
  const [discoverModels, setDiscoverModels] = useState(false);
  const [baseUrl, setBaseUrl] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [temperature, setTemperature] = useState("0.2");
  const [maxTokens, setMaxTokens] = useState("");
  const [notes, setNotes] = useState("");

  // Dynamic Custom Headers editor (name -> new value override; "" means keep existing, null means delete)
  const [headerDrafts, setHeaderDrafts] = useState<{ key: string; value: string; configured: boolean; env?: string; remove?: boolean }[]>([]);
  const [newHeaderKey, setNewHeaderKey] = useState("");
  const [newHeaderVal, setNewHeaderVal] = useState("");

  // Structured Models list editor
  const [modelRows, setModelRows] = useState<ProviderModelItem[]>([]);
  const [newModelId, setNewModelId] = useState("");
  const [newModelLabel, setNewModelLabel] = useState("");
  const [newModelVision, setNewModelVision] = useState(false);
  const [newModelTools, setNewModelTools] = useState(true);

  const [busy, setBusy] = useState(false);
  const [testing, setTesting] = useState(false);
  const [discovering, setDiscovering] = useState(false);
  const [statusMsg, setStatusMsg] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    if (selectedId === "new") {
      setLabel("");
      setSlugInput("");
      setPtype("openai-compatible");
      setWireApi("completions");
      setAzureApiVersion("");
      setEnabled(true);
      setDiscoverModels(false);
      setBaseUrl("");
      setApiKey("");
      setTemperature("0.2");
      setMaxTokens("");
      setNotes("");
      setHeaderDrafts([]);
      setModelRows([]);
      return;
    }
    if (active) {
      setLabel(active.label);
      setSlugInput(active.id);
      setPtype(active.type);
      setWireApi(active.wire_api === "responses" ? "responses" : "completions");
      setAzureApiVersion(active.azure_api_version || "");
      setEnabled(active.enabled);
      setDiscoverModels(active.discover_models);
      setBaseUrl(active.base_url);
      setApiKey("");
      setTemperature(String(active.temperature ?? 0.2));
      setMaxTokens(active.max_tokens ? String(active.max_tokens) : "");
      setNotes(active.notes || "");
      const hdrKeys = Object.keys(active.headers_configured || {});
      setHeaderDrafts(
        hdrKeys.map((k) => ({
          key: k,
          value: "",
          configured: Boolean(active.headers_configured[k]),
          env: active.headers_env?.[k],
        })),
      );
      setModelRows(
        (active.models ?? []).map((m) => ({
          id: m.id,
          ref: m.ref,
          label: m.label,
          vision: Boolean(m.vision),
          tools: m.tools !== false,
          enabled: m.enabled !== false,
        })),
      );
    }
  }, [selectedId, active?.id, active?.updated_at, active?.models.length]);

  function addHeaderRow() {
    const k = newHeaderKey.trim();
    const v = newHeaderVal.trim();
    if (!k) return;
    setHeaderDrafts((prev) => {
      const idx = prev.findIndex((h) => h.key === k);
      if (idx >= 0) {
        return prev.map((h, i) => (i === idx ? { ...h, value: v, remove: false } : h));
      }
      return [...prev, { key: k, value: v, configured: false }];
    });
    setNewHeaderKey("");
    setNewHeaderVal("");
  }

  function addModelRow() {
    const mid = newModelId.trim();
    if (!mid) return;
    if (modelRows.some((m) => m.id === mid)) return;
    setModelRows((prev) => [
      ...prev,
      {
        id: mid,
        label: newModelLabel.trim() || mid,
        vision: newModelVision,
        tools: newModelTools,
      },
    ]);
    setNewModelId("");
    setNewModelLabel("");
    setNewModelVision(false);
    setNewModelTools(true);
  }

  async function saveProvider() {
    if (!label.trim()) {
      setStatusMsg({ ok: false, text: "Provider display name is required." });
      return;
    }
    setBusy(true);
    setStatusMsg(null);
    try {
      const headersPayload: Record<string, string | null> = {};
      for (const h of headerDrafts) {
        if (h.remove) headersPayload[h.key] = null;
        else if (h.value.trim()) headersPayload[h.key] = h.value.trim();
      }
      if (newHeaderKey.trim() && newHeaderVal.trim()) {
        headersPayload[newHeaderKey.trim()] = newHeaderVal.trim();
      }

      const parsedTemp = Number.parseFloat(temperature);
      const safeTemp = Number.isFinite(parsedTemp) ? Math.max(0, Math.min(2, parsedTemp)) : 0.2;
      const parsedMax = maxTokens.trim() ? Number.parseInt(maxTokens.trim(), 10) : null;

      const modelsPayload = modelRows.map((m) => ({
        id: m.id,
        label: m.label || m.id,
        vision: Boolean(m.vision),
        tools: m.tools !== false,
        enabled: m.enabled !== false,
      }));
      if (newModelId.trim() && !modelsPayload.some((m) => m.id === newModelId.trim())) {
        modelsPayload.push({
          id: newModelId.trim(),
          label: newModelLabel.trim() || newModelId.trim(),
          vision: newModelVision,
          tools: newModelTools,
          enabled: true,
        });
      }

      if (selectedId === "new") {
        const cleanHeaders: Record<string, string> = {};
        for (const [k, v] of Object.entries(headersPayload)) {
          if (v) cleanHeaders[k] = v;
        }
        const created = await apiRequest<ProvidersPayload>("POST", "/api/providers", {
          label: label.trim(),
          id: slugInput.trim() || undefined,
          type: ptype,
          wire_api: wireApi,
          azure_api_version: azureApiVersion.trim(),
          base_url: baseUrl.trim(),
          api_key: apiKey.trim(),
          headers: cleanHeaders,
          enabled,
          discover_models: discoverModels,
          temperature: safeTemp,
          max_tokens: parsedMax && parsedMax > 0 ? parsedMax : null,
          models: modelsPayload,
          notes: notes.trim(),
        });
        onSaved(created);
        setApiKey("");
        setNewHeaderKey("");
        setNewHeaderVal("");
        setNewModelId("");
        setNewModelLabel("");
        if (created.created_id) setSelectedId(created.created_id);
        setStatusMsg({ ok: true, text: `Created Model Provider "${label.trim()}" in PostgreSQL.` });
      } else if (active) {
        const updated = await apiRequest<ProvidersPayload>("PUT", `/api/providers/${active.id}`, {
          label: label.trim(),
          type: ptype,
          wire_api: wireApi,
          azure_api_version: azureApiVersion.trim(),
          enabled,
          discover_models: discoverModels,
          base_url: baseUrl.trim(),
          temperature: safeTemp,
          max_tokens: parsedMax && parsedMax > 0 ? parsedMax : null,
          notes: notes.trim(),
          models: modelsPayload,
          ...(apiKey.trim() ? { api_key: apiKey.trim() } : {}),
          ...(Object.keys(headersPayload).length ? { headers: headersPayload } : {}),
        });
        onSaved(updated);
        setApiKey("");
        setNewHeaderKey("");
        setNewHeaderVal("");
        setNewModelId("");
        setNewModelLabel("");
        setStatusMsg({ ok: true, text: `Saved "${label.trim()}" to PostgreSQL (credentials encrypted at rest).` });
      }
    } catch (err) {
      setStatusMsg({ ok: false, text: err instanceof Error ? err.message : "Failed to save provider" });
    } finally {
      setBusy(false);
    }
  }

  async function clearSavedApiKey() {
    if (!active) return;
    setBusy(true);
    setStatusMsg(null);
    try {
      const updated = await apiRequest<ProvidersPayload>("PUT", `/api/providers/${active.id}`, {
        clear_api_key: true,
      });
      onSaved(updated);
      setStatusMsg({ ok: true, text: "Cleared stored API key from database." });
    } catch (err) {
      setStatusMsg({ ok: false, text: err instanceof Error ? err.message : "Failed to clear key" });
    } finally {
      setBusy(false);
    }
  }

  async function setAsDefault(ref: string) {
    if (!active) return;
    setBusy(true);
    try {
      const updated = await apiRequest<ProvidersPayload>("PUT", `/api/providers/${active.id}`, {
        default_model: ref,
      });
      onSaved(updated);
      setStatusMsg({ ok: true, text: `Default workspace model set to ${ref}.` });
    } catch (err) {
      setStatusMsg({ ok: false, text: err instanceof Error ? err.message : "Failed to update default model" });
    } finally {
      setBusy(false);
    }
  }

  async function testConnection() {
    if (!active) return;
    setTesting(true);
    setStatusMsg(null);
    try {
      const res = await apiRequest<{ ok: boolean; latency_ms: number; models: string[]; error?: string }>(
        "POST",
        `/api/providers/${active.id}/test`,
      );
      if (res.ok) {
        const found = res.models.length ? ` · Found ${res.models.length} model(s): ${res.models.slice(0, 4).join(", ")}` : "";
        setStatusMsg({ ok: true, text: `Connected in ${res.latency_ms}ms${found}` });
      } else {
        setStatusMsg({ ok: false, text: res.error || "Connection failed" });
      }
    } catch (err) {
      setStatusMsg({ ok: false, text: err instanceof Error ? err.message : "Test failed" });
    } finally {
      setTesting(false);
    }
  }

  async function discoverLiveModels() {
    if (!active) return;
    setDiscovering(true);
    setStatusMsg(null);
    try {
      const updated = await apiRequest<ProvidersPayload>("POST", `/api/providers/${active.id}/discover`);
      onSaved(updated);
      setStatusMsg({
        ok: true,
        text: `Synced ${updated.discovered_count ?? 0} model(s) from ${active.label}.`,
      });
    } catch (err) {
      setStatusMsg({ ok: false, text: err instanceof Error ? err.message : "Model discovery failed" });
    } finally {
      setDiscovering(false);
    }
  }

  async function resetToDefault() {
    if (!active || !active.is_inbuilt) return;
    setBusy(true);
    setStatusMsg(null);
    try {
      const updated = await apiRequest<ProvidersPayload>("POST", `/api/providers/${active.id}/reset`);
      onSaved(updated);
      setStatusMsg({ ok: true, text: `Restored "${active.label}" to factory defaults.` });
    } catch (err) {
      setStatusMsg({ ok: false, text: err instanceof Error ? err.message : "Reset failed" });
    } finally {
      setBusy(false);
    }
  }

  async function deleteCustomProvider() {
    if (!active || active.is_inbuilt) return;
    setBusy(true);
    setStatusMsg(null);
    try {
      const name = active.label;
      const updated = await apiRequest<ProvidersPayload>("DELETE", `/api/providers/${active.id}`);
      onSaved(updated);
      setSelectedId(updated.providers[0]?.id ?? "ollama");
      setStatusMsg({ ok: true, text: `Deleted custom provider "${name}".` });
    } catch (err) {
      setStatusMsg({ ok: false, text: err instanceof Error ? err.message : "Delete failed" });
    } finally {
      setBusy(false);
    }
  }

  const inbuilt = list.filter((p) => p.is_inbuilt !== false);
  const custom = list.filter((p) => p.is_inbuilt === false);

  function renderRailGroup(title: string, items: ProviderView[]) {
    if (!items.length) return null;
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
        <div style={{ fontSize: 10.5, fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.06em", color: "var(--steel)", padding: "6px 8px 2px" }}>
          {title}
        </div>
        {items.map((p) => {
          const isSel = selectedId !== "new" && active?.id === p.id;
          const dotColor = p.ready ? "#00a86b" : p.enabled ? "#f59e0b" : "#b8c0d4";
          return (
            <button
              key={p.id}
              type="button"
              className={`agent-studio-item${isSel ? " is-active" : ""}`}
              onClick={() => {
                setStatusMsg(null);
                setSelectedId(p.id);
              }}
            >
              <span className="tile-icon" style={{ width: 28, height: 28, flexShrink: 0 }}>
                <Icon name={p.type === "ollama" ? "terminal" : "key"} size={14} />
              </span>
              <span style={{ minWidth: 0, flex: 1, textAlign: "left" }}>
                <strong style={{ display: "block", fontSize: 12.5, color: "var(--ink-deep)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                  {p.label}
                </strong>
                <small style={{ display: "block", fontSize: 10.5, color: "var(--steel)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                  {p.models.length} model{p.models.length === 1 ? "" : "s"} · {p.ready ? "Ready" : p.enabled ? "Needs config" : "Disabled"}
                </small>
              </span>
              <span className="dot-indicator" style={{ background: dotColor, flexShrink: 0 }} />
            </button>
          );
        })}
      </div>
    );
  }

  const sdk = providers?.sdk_status;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 14 }}>
        <div style={{ flex: 1, minWidth: 0, display: "flex", flexDirection: "column", gap: 5 }}>
          <span style={{ fontSize: 12.5, color: "var(--slate)" }}>
            Managed in <strong>PostgreSQL</strong> with encrypted-at-rest credentials &amp; env fallbacks. Powered by the official <strong>GitHub Copilot SDK</strong> custom provider runtime.
          </span>
          {sdk ? (
            <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
              <span
                className={`pill ${sdk.connected ? "pill-success" : "pill-pfizer"}`}
                style={{ fontSize: 11, padding: "2px 9px", display: "inline-flex", alignItems: "center", gap: 6 }}
              >
                <span
                  className="dot-indicator"
                  style={{ background: sdk.connected ? "#00a86b" : "var(--pfizer)", width: 6, height: 6 }}
                />
                github-copilot-sdk v{sdk.sdk_version}
                {sdk.cli_version ? ` · CLI v${sdk.cli_version}` : ""}
                {sdk.connected ? " · Connected" : " · Ready"}
              </span>
              <span className="pill pill-neutral" style={{ fontSize: 10.5, padding: "2px 8px" }}>
                Isolated server mode · Custom endpoints
              </span>
            </div>
          ) : null}
        </div>
        <button
          type="button"
          className="btn btn-primary btn-sm"
          style={{ flexShrink: 0 }}
          onClick={() => {
            setStatusMsg(null);
            setSelectedId("new");
          }}
        >
          <Icon name="plus" size={14} /> Add Provider
        </button>
      </div>

      <div className="agent-studio-grid">
        {/* Left Provider Rail */}
        <div className="agent-studio-rail">
          {renderRailGroup("Inbuilt Providers", inbuilt)}
          {renderRailGroup("Custom Providers", custom)}
          {selectedId === "new" ? (
            <div style={{ paddingTop: 4 }}>
              <div className="agent-studio-item is-active">
                <span className="tile-icon" style={{ width: 28, height: 28 }}>
                  <Icon name="plus" size={14} />
                </span>
                <strong style={{ fontSize: 12.5, color: "var(--pfizer)" }}>New Custom Provider…</strong>
              </div>
            </div>
          ) : null}
        </div>

        {/* Right Detail Editor */}
        <div className="agent-studio-editor">
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10, flexWrap: "wrap" }}>
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <span className="tile-icon" style={{ width: 32, height: 32 }}>
                <Icon name={ptype === "ollama" ? "terminal" : "key"} size={15} />
              </span>
              <div>
                <strong style={{ fontSize: 15, color: "var(--ink-deep)" }}>
                  {selectedId === "new" ? "Add Custom Model Provider" : active?.label}
                </strong>
                <div style={{ display: "flex", alignItems: "center", gap: 6, marginTop: 2 }}>
                  <span className={`pill ${selectedId === "new" || active?.is_inbuilt === false ? "pill-teal" : "pill-pfizer"}`} style={{ fontSize: 10.5, padding: "1px 8px" }}>
                    {selectedId === "new" || active?.is_inbuilt === false ? "custom" : "inbuilt"}
                  </span>
                  {active ? (
                    <span className={`pill ${active.ready ? "pill-success" : "pill-neutral"}`} style={{ fontSize: 10.5, padding: "1px 8px" }}>
                      {active.ready ? "Ready" : enabled ? "Needs config" : "Disabled"}
                    </span>
                  ) : null}
                  {active ? (
                    <span className="mono" style={{ fontSize: 11, color: "var(--steel)" }}>
                      id: {active.id}
                    </span>
                  ) : null}
                </div>
              </div>
            </div>

            <label style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 12.5, fontWeight: 600 }}>
              <input
                type="checkbox"
                checked={enabled}
                onChange={(e) => setEnabled(e.target.checked)}
                style={{ accentColor: "var(--pfizer)", width: 15, height: 15 }}
              />
              Enabled
            </label>
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
            <label className="field">
              <span>Display Name *</span>
              <input
                className="input"
                value={label}
                onChange={(e) => setLabel(e.target.value)}
                placeholder="e.g. Pfizer LiteLLM Gateway or vLLM Cluster"
              />
            </label>
            <label className="field">
              <span>Protocol Type</span>
              <select
                className="select"
                value={ptype}
                onChange={(e) => setPtype(e.target.value as ProviderProtocolType)}
              >
                <option value="openai-compatible">OpenAI-Compatible (Gateway / Mule / LiteLLM / Gemini)</option>
                <option value="ollama">Ollama Local / Remote</option>
                <option value="azure">Azure OpenAI / Microsoft Foundry</option>
                <option value="anthropic">Anthropic Claude API</option>
              </select>
            </label>
          </div>

          <div style={{ display: "grid", gridTemplateColumns: ptype === "azure" ? "1fr 1fr" : "1fr", gap: 10 }}>
            {ptype !== "anthropic" ? (
              <label className="field">
                <span>Copilot SDK Wire API</span>
                <select
                  className="select"
                  value={wireApi}
                  onChange={(e) => setWireApi(e.target.value as "completions" | "responses")}
                >
                  <option value="completions">Chat Completions (/chat/completions — broadest compatibility)</option>
                  <option value="responses">OpenAI Responses API (/responses — GPT-5 / Foundry)</option>
                </select>
              </label>
            ) : null}
            {ptype === "azure" ? (
              <label className="field">
                <span>Azure API Version (optional)</span>
                <input
                  className="input mono"
                  value={azureApiVersion}
                  onChange={(e) => setAzureApiVersion(e.target.value)}
                  placeholder="e.g. 2024-10-21 (blank for v1 GA)"
                />
              </label>
            ) : null}
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
            <label className="field">
              <span className="field-label-row">
                <span>Base URL *</span>
                {active?.base_url_env ? <span className="field-hint mono">{active.base_url_env}</span> : null}
              </span>
              <input
                className="input mono"
                value={baseUrl}
                onChange={(e) => setBaseUrl(e.target.value)}
                placeholder={ptype === "ollama" ? "http://localhost:11434/v1" : "https://ai-gateway.pfizer.com/v1"}
              />
            </label>

            {ptype !== "ollama" ? (
              <label className="field">
                <span className="field-label-row">
                  <span>API Key / Bearer Token</span>
                  <span className="field-hint mono">
                    {active?.api_key_configured ? `Encrypted (${active.api_key_preview})` : active?.api_key_env || "Optional"}
                  </span>
                </span>
                <div style={{ display: "flex", gap: 6 }}>
                  <input
                    type="password"
                    className="input mono"
                    style={{ flex: 1 }}
                    value={apiKey}
                    onChange={(e) => setApiKey(e.target.value)}
                    placeholder={active?.api_key_configured ? "Leave blank to keep stored key" : "Enter API key"}
                  />
                  {active?.api_key_configured ? (
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() => void clearSavedApiKey()}
                      disabled={busy}
                      title="Remove stored API key from database"
                    >
                      Clear
                    </button>
                  ) : null}
                </div>
              </label>
            ) : (
              <div className="field">
                <span className="field-label-row">
                  <span>Authentication</span>
                  <span className="field-hint">Ollama runtime</span>
                </span>
                <div className="input" style={{ display: "flex", alignItems: "center", background: "var(--surface)", color: "var(--slate)", fontSize: 12.5 }}>
                  No API key required (auto-discovers installed models)
                </div>
              </div>
            )}
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "120px 140px 1fr", gap: 10, alignItems: "end" }}>
            <label className="field">
              <span>Temperature</span>
              <input
                type="number"
                step="0.1"
                min="0"
                max="2"
                className="input mono"
                value={temperature}
                onChange={(e) => setTemperature(e.target.value)}
              />
            </label>
            <label className="field">
              <span>Max Tokens</span>
              <input
                type="number"
                min="64"
                className="input mono"
                value={maxTokens}
                onChange={(e) => setMaxTokens(e.target.value)}
                placeholder="Auto"
              />
            </label>
            <label style={{ display: "inline-flex", alignItems: "center", gap: 7, height: 38, fontSize: 12.5, fontWeight: 600 }}>
              <input
                type="checkbox"
                checked={discoverModels}
                onChange={(e) => setDiscoverModels(e.target.checked)}
                style={{ accentColor: "var(--pfizer)" }}
              />
              Auto-discover models from endpoint
            </label>
          </div>

          <label className="field">
            <span>Notes</span>
            <input
              className="input"
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="Gateway routing notes, compliance scope, or usage hints"
            />
          </label>

          {/* Dynamic Custom HTTP Headers (Mule client_id/client_secret or any gateway header) */}
          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
              <strong style={{ fontSize: 12.5, color: "var(--ink-deep)" }}>
                Custom HTTP Headers ({headerDrafts.filter((h) => !h.remove).length})
              </strong>
              <small style={{ fontSize: 11, color: "var(--steel)" }}>Stored encrypted at rest (e.g. client_id, client_secret, api-key)</small>
            </div>
            {headerDrafts
              .filter((h) => !h.remove)
              .map((h) => (
                <div key={h.key} style={{ display: "grid", gridTemplateColumns: "150px 1fr auto", gap: 6, alignItems: "center" }}>
                  <div style={{ display: "flex", alignItems: "center", gap: 5, minWidth: 0 }}>
                    <span className="mono" style={{ fontSize: 12, fontWeight: 600, overflow: "hidden", textOverflow: "ellipsis" }}>
                      {h.key}
                    </span>
                    {h.configured ? (
                      <span className="pill pill-success" style={{ fontSize: 9.5, padding: "1px 6px" }}>Set</span>
                    ) : null}
                  </div>
                  <input
                    type="password"
                    className="input mono"
                    style={{ height: 32, fontSize: 12 }}
                    value={h.value}
                    onChange={(e) =>
                      setHeaderDrafts((prev) =>
                        prev.map((row) => (row.key === h.key ? { ...row, value: e.target.value } : row)),
                      )
                    }
                    placeholder={h.configured ? "Leave blank to keep stored value" : h.env ? `Env: ${h.env}` : "Enter value"}
                  />
                  <button
                    type="button"
                    className="btn-icon"
                    style={{ width: 28, height: 28 }}
                    title={`Remove header ${h.key}`}
                    onClick={() =>
                      setHeaderDrafts((prev) =>
                        prev.map((row) => (row.key === h.key ? { ...row, remove: true, value: "" } : row)),
                      )
                    }
                  >
                    <Icon name="trash" size={12} />
                  </button>
                </div>
              ))}
            <div style={{ display: "grid", gridTemplateColumns: "150px 1fr auto", gap: 6 }}>
              <input
                className="input mono"
                style={{ height: 32, fontSize: 12 }}
                value={newHeaderKey}
                onChange={(e) => setNewHeaderKey(e.target.value)}
                placeholder="Header name"
              />
              <input
                type="password"
                className="input mono"
                style={{ height: 32, fontSize: 12 }}
                value={newHeaderVal}
                onChange={(e) => setNewHeaderVal(e.target.value)}
                placeholder="Header value"
              />
              <button type="button" className="btn btn-secondary btn-sm" style={{ height: 32 }} onClick={addHeaderRow}>
                <Icon name="plus" size={12} /> Add
              </button>
            </div>
          </div>

          {/* Structured Models Manager */}
          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
              <strong style={{ fontSize: 12.5, color: "var(--ink-deep)" }}>
                Models ({modelRows.length})
              </strong>
              {active ? (
                <button
                  type="button"
                  className="fmt-copy-btn"
                  disabled={discovering}
                  onClick={() => void discoverLiveModels()}
                >
                  <Icon name={discovering ? "loader" : "refresh"} size={11} className={discovering ? "spin" : undefined} />
                  {discovering ? "Syncing…" : "Sync from endpoint"}
                </button>
              ) : null}
            </div>

            {modelRows.length > 0 ? (
              <div style={{ display: "flex", flexDirection: "column", gap: 5, maxHeight: 190, overflowY: "auto" }}>
                {modelRows.map((m) => {
                  const fullRef = active ? `${active.id}/${m.id}` : m.ref || m.id;
                  const isDef = defaultModel === fullRef;
                  return (
                    <div
                      key={m.id}
                      style={{
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        gap: 8,
                        padding: "6px 10px",
                        borderRadius: "var(--r-md)",
                        border: `1px solid ${isDef ? "var(--pfizer)" : "var(--hairline)"}`,
                        background: isDef ? "rgba(0, 0, 201, 0.045)" : "var(--surface-soft)",
                        flexWrap: "wrap",
                      }}
                    >
                      <div style={{ minWidth: 0, flex: 1 }}>
                        <strong className="mono" style={{ fontSize: 12, color: "var(--ink-deep)" }}>{m.id}</strong>
                        {m.label && m.label !== m.id ? (
                          <small style={{ display: "block", fontSize: 11, color: "var(--steel)" }}>{m.label}</small>
                        ) : null}
                      </div>
                      <div style={{ display: "inline-flex", alignItems: "center", gap: 5, flexWrap: "wrap" }}>
                        <button
                          type="button"
                          className="pill-tab"
                          style={{ height: 22, padding: "0 7px", fontSize: 10.5 }}
                          aria-pressed={m.enabled !== false}
                          onClick={() =>
                            setModelRows((prev) =>
                              prev.map((row) =>
                                row.id === m.id ? { ...row, enabled: row.enabled === false } : row,
                              ),
                            )
                          }
                          title="Enable or disable this model across Optimus"
                        >
                          {m.enabled !== false ? "Enabled" : "Disabled"}
                        </button>
                        <button
                          type="button"
                          className="pill-tab"
                          style={{ height: 22, padding: "0 7px", fontSize: 10.5 }}
                          aria-pressed={Boolean(m.vision)}
                          onClick={() =>
                            setModelRows((prev) =>
                              prev.map((row) => (row.id === m.id ? { ...row, vision: !row.vision } : row)),
                            )
                          }
                          title="Supports pasted screenshots / images"
                        >
                          Vision
                        </button>
                        <button
                          type="button"
                          className="pill-tab"
                          style={{ height: 22, padding: "0 7px", fontSize: 10.5 }}
                          aria-pressed={m.tools !== false}
                          onClick={() =>
                            setModelRows((prev) =>
                              prev.map((row) => (row.id === m.id ? { ...row, tools: row.tools === false } : row)),
                            )
                          }
                          title="Supports function / tool calling"
                        >
                          Tools
                        </button>
                        {active?.ready ? (
                          <button
                            type="button"
                            className="fmt-copy-btn"
                            style={{ height: 22, padding: "0 8px", fontSize: 10.5 }}
                            disabled={busy || isDef}
                            onClick={() => void setAsDefault(fullRef)}
                          >
                            {isDef ? "★ Default" : "Set default"}
                          </button>
                        ) : null}
                        <button
                          type="button"
                          className="btn-icon"
                          style={{ width: 22, height: 22 }}
                          aria-label={`Remove model ${m.id}`}
                          onClick={() => setModelRows((prev) => prev.filter((row) => row.id !== m.id))}
                        >
                          <Icon name="close" size={11} />
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            ) : null}

            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr auto auto auto", gap: 6, alignItems: "center" }}>
              <input
                className="input mono"
                style={{ height: 32, fontSize: 12 }}
                value={newModelId}
                onChange={(e) => setNewModelId(e.target.value)}
                placeholder="Model ID (e.g. gpt-4.1)"
              />
              <input
                className="input"
                style={{ height: 32, fontSize: 12 }}
                value={newModelLabel}
                onChange={(e) => setNewModelLabel(e.target.value)}
                placeholder="Display label"
              />
              <label style={{ display: "inline-flex", alignItems: "center", gap: 4, fontSize: 11.5 }}>
                <input type="checkbox" checked={newModelVision} onChange={(e) => setNewModelVision(e.target.checked)} style={{ accentColor: "var(--pfizer)" }} />
                Vision
              </label>
              <label style={{ display: "inline-flex", alignItems: "center", gap: 4, fontSize: 11.5 }}>
                <input type="checkbox" checked={newModelTools} onChange={(e) => setNewModelTools(e.target.checked)} style={{ accentColor: "var(--pfizer)" }} />
                Tools
              </label>
              <button type="button" className="btn btn-secondary btn-sm" style={{ height: 32 }} onClick={addModelRow}>
                <Icon name="plus" size={12} /> Add
              </button>
            </div>
          </div>

          {statusMsg ? (
            <div
              className={`pill ${statusMsg.ok ? "pill-success" : "pill-coral"}`}
              style={{ borderRadius: "var(--r-md)", padding: "8px 12px", whiteSpace: "normal" }}
            >
              {statusMsg.text}
            </div>
          ) : null}

          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap", paddingTop: 4 }}>
            <div>
              {selectedId === "new" ? (
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={() => {
                    setStatusMsg(null);
                    setSelectedId(list[0]?.id ?? "ollama");
                  }}
                  disabled={busy}
                >
                  Cancel
                </button>
              ) : active?.is_inbuilt ? (
                <button type="button" className="btn btn-secondary btn-sm" onClick={() => void resetToDefault()} disabled={busy}>
                  <Icon name="refresh" size={13} /> Reset to default
                </button>
              ) : active ? (
                <button type="button" className="btn btn-danger btn-sm" onClick={() => void deleteCustomProvider()} disabled={busy}>
                  <Icon name="trash" size={13} /> Delete provider
                </button>
              ) : null}
            </div>

            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              {active ? (
                <button type="button" className="btn btn-secondary btn-sm" onClick={() => void testConnection()} disabled={testing || busy}>
                  <Icon name="activity" size={14} /> {testing ? "Testing…" : "Test connection"}
                </button>
              ) : null}
              <button type="button" className="btn btn-primary btn-sm" onClick={() => void saveProvider()} disabled={busy}>
                <Icon name="check" size={14} />{" "}
                {busy ? "Saving…" : selectedId === "new" ? "Create provider" : "Save provider"}
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

export function AgentsStudioPanel({
  models,
  onAgentsChanged,
}: {
  models: ModelOption[];
  onAgentsChanged?: () => void;
}) {
  const { data: agents, mutate: refreshAgents } = useSWR<AgentDefinition[]>(
    "/api/agents?include_disabled=true",
    apiGet,
  );
  const { data: catalog } = useSWR<AgentCatalog>("/api/agents/catalog", apiGet);

  const [selectedId, setSelectedId] = useState<number | "new" | null>(null);
  const [name, setName] = useState("");
  const [role, setRole] = useState("");
  const [description, setDescription] = useState("");
  const [icon, setIcon] = useState("sparkle");
  const [enabled, setEnabled] = useState(true);
  const [defaultModel, setDefaultModel] = useState("");
  const [systemPrompt, setSystemPrompt] = useState("");
  const [selectedTools, setSelectedTools] = useState<string[]>([]);
  const [selectedSkills, setSelectedSkills] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ ok: boolean; text: string } | null>(null);

  const list = agents ?? [];
  const activeAgent =
    selectedId === "new"
      ? null
      : (selectedId ? list.find((a) => a.id === selectedId) : null) ?? list[0] ?? null;

  useEffect(() => {
    if (selectedId === null && list.length > 0) {
      setSelectedId(list[0].id);
    }
  }, [list, selectedId]);

  useEffect(() => {
    setNotice(null);
    if (selectedId === "new") {
      setName("");
      setRole("Custom Operations Specialist");
      setDescription("");
      setIcon("sparkle");
      setEnabled(true);
      setDefaultModel("");
      setSystemPrompt(
        "You are a Pfizer Digital custom operations specialist agent. Ground all answers in real tool evidence and avoid emojis or conversational filler.",
      );
      setSelectedTools(["list_incidents", "search_dynatrace_logs", "write_session_file"]);
      setSelectedSkills(["executive_formatting"]);
      return;
    }
    if (activeAgent) {
      setName(activeAgent.name);
      setRole(activeAgent.role);
      setDescription(activeAgent.description);
      setIcon(activeAgent.icon || "sparkle");
      setEnabled(activeAgent.enabled);
      setDefaultModel(activeAgent.default_model || "");
      setSystemPrompt(activeAgent.system_prompt || "");
      setSelectedTools(activeAgent.tools ?? []);
      setSelectedSkills(activeAgent.skills ?? []);
    }
  }, [selectedId, activeAgent?.id, activeAgent?.updated_at]);

  function toggleTool(toolName: string) {
    setSelectedTools((prev) =>
      prev.includes(toolName) ? prev.filter((t) => t !== toolName) : [...prev, toolName],
    );
  }

  function toggleSkill(skillId: string) {
    setSelectedSkills((prev) =>
      prev.includes(skillId) ? prev.filter((s) => s !== skillId) : [...prev, skillId],
    );
  }

  async function handleSave() {
    if (!name.trim()) {
      setNotice({ ok: false, text: "Agent name is required." });
      return;
    }
    setBusy(true);
    setNotice(null);
    try {
      if (selectedId === "new") {
        const created = await apiRequest<AgentDefinition>("POST", "/api/agents", {
          name: name.trim(),
          role: role.trim(),
          description: description.trim(),
          icon,
          enabled,
          default_model: defaultModel,
          system_prompt: systemPrompt,
          tools: selectedTools,
          skills: selectedSkills,
        });
        await refreshAgents();
        onAgentsChanged?.();
        setSelectedId(created.id);
        setNotice({ ok: true, text: `Created custom agent "${created.name}". It is now live in the chat Agent selector.` });
      } else if (activeAgent) {
        const updated = await apiRequest<AgentDefinition>("PATCH", `/api/agents/${activeAgent.id}`, {
          name: name.trim(),
          role: role.trim(),
          description: description.trim(),
          icon,
          enabled: activeAgent.slug === "prime" ? true : enabled,
          default_model: defaultModel,
          system_prompt: systemPrompt,
          tools: selectedTools,
          skills: selectedSkills,
        });
        await refreshAgents();
        onAgentsChanged?.();
        setNotice({ ok: true, text: `Saved "${updated.name}" configuration.` });
      }
    } catch (err) {
      setNotice({ ok: false, text: err instanceof Error ? err.message : "Failed to save agent" });
    } finally {
      setBusy(false);
    }
  }

  async function handleReset() {
    if (!activeAgent || !activeAgent.is_inbuilt) return;
    setBusy(true);
    setNotice(null);
    try {
      const reset = await apiRequest<AgentDefinition>("POST", `/api/agents/${activeAgent.id}/reset`);
      await refreshAgents();
      onAgentsChanged?.();
      setName(reset.name);
      setRole(reset.role);
      setDescription(reset.description);
      setIcon(reset.icon || "sparkle");
      setEnabled(reset.enabled);
      setDefaultModel(reset.default_model || "");
      setSystemPrompt(reset.system_prompt || "");
      setSelectedTools(reset.tools ?? []);
      setSelectedSkills(reset.skills ?? []);
      setNotice({ ok: true, text: `Restored "${reset.name}" to inbuilt defaults.` });
    } catch (err) {
      setNotice({ ok: false, text: err instanceof Error ? err.message : "Failed to reset agent" });
    } finally {
      setBusy(false);
    }
  }

  async function handleDelete() {
    if (!activeAgent || activeAgent.is_inbuilt) return;
    setBusy(true);
    setNotice(null);
    try {
      await apiRequest("DELETE", `/api/agents/${activeAgent.id}`);
      const next = await refreshAgents();
      onAgentsChanged?.();
      setSelectedId(next?.[0]?.id ?? null);
      setNotice({ ok: true, text: `Deleted custom agent "${activeAgent.name}".` });
    } catch (err) {
      setNotice({ ok: false, text: err instanceof Error ? err.message : "Failed to delete agent" });
    } finally {
      setBusy(false);
    }
  }

  const orchestrator = list.filter((a) => a.kind === "orchestrator");
  const inbuilt = list.filter((a) => a.kind === "inbuilt");
  const custom = list.filter((a) => a.kind === "custom");

  function renderGroup(label: string, items: AgentDefinition[]) {
    if (!items.length) return null;
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
        <div style={{ fontSize: 10.5, fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.06em", color: "var(--steel)", padding: "6px 8px 2px" }}>
          {label}
        </div>
        {items.map((a) => {
          const isSelected = selectedId !== "new" && activeAgent?.id === a.id;
          return (
            <button
              key={a.id}
              type="button"
              className={`agent-studio-item${isSelected ? " is-active" : ""}`}
              onClick={() => setSelectedId(a.id)}
            >
              <span className="tile-icon" style={{ width: 28, height: 28, flexShrink: 0 }}>
                <Icon name={safeGlyph(a.icon)} size={14} />
              </span>
              <span style={{ minWidth: 0, flex: 1, textAlign: "left" }}>
                <strong style={{ display: "block", fontSize: 13, color: "var(--ink-deep)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                  {a.slug === "prime" ? "★ Prime" : a.name}
                </strong>
                <small style={{ display: "block", fontSize: 11, color: "var(--steel)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                  {a.tools.length} tools · {a.skills.length} skills
                </small>
              </span>
              <span
                className="dot-indicator"
                style={{ background: a.enabled ? "#00a86b" : "#b8c0d4", flexShrink: 0 }}
                title={a.enabled ? "Enabled" : "Disabled"}
              />
            </button>
          );
        })}
      </div>
    );
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12, flexWrap: "wrap" }}>
        <span style={{ fontSize: 13, color: "var(--slate)" }}>
          Admin control over <strong>Prime Orchestrator</strong>, <strong>Inbuilt Specialist Agents</strong>, and{" "}
          <strong>Custom-Built Agents</strong> — customize tools, skills, system prompts, and default models.
        </span>
        <button
          type="button"
          className="btn btn-primary btn-sm"
          onClick={() => setSelectedId("new")}
        >
          <Icon name="plus" size={14} /> New Custom Agent
        </button>
      </div>

      <div className="agent-studio-grid">
        {/* Left Roster Rail */}
        <div className="agent-studio-rail">
          {renderGroup("Orchestrator", orchestrator)}
          {renderGroup("Inbuilt Agents", inbuilt)}
          {renderGroup("Custom Agents", custom)}
          {selectedId === "new" ? (
            <div style={{ paddingTop: 4 }}>
              <div className="agent-studio-item is-active">
                <span className="tile-icon" style={{ width: 28, height: 28 }}>
                  <Icon name="plus" size={14} />
                </span>
                <strong style={{ fontSize: 13, color: "var(--pfizer)" }}>New Custom Agent…</strong>
              </div>
            </div>
          ) : null}
        </div>

        {/* Right Detail Editor */}
        <div className="agent-studio-editor">
          {activeAgent || selectedId === "new" ? (
            <>
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10, flexWrap: "wrap" }}>
                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <span className="tile-icon" style={{ width: 32, height: 32 }}>
                    <Icon name={safeGlyph(icon)} size={15} />
                  </span>
                  <div>
                    <strong style={{ fontSize: 15, color: "var(--ink-deep)" }}>
                      {selectedId === "new" ? "Create Custom Agent" : activeAgent?.name}
                    </strong>
                    <div style={{ display: "flex", alignItems: "center", gap: 6, marginTop: 2 }}>
                      <span className={`pill ${selectedId === "new" || !activeAgent?.is_inbuilt ? "pill-teal" : "pill-pfizer"}`} style={{ fontSize: 10.5, padding: "1px 8px" }}>
                        {selectedId === "new" ? "custom" : activeAgent?.kind}
                      </span>
                      {activeAgent ? (
                        <span className="mono" style={{ fontSize: 11, color: "var(--steel)" }}>
                          slug: {activeAgent.slug}
                        </span>
                      ) : null}
                    </div>
                  </div>
                </div>

                {activeAgent?.slug !== "prime" ? (
                  <label style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 12.5, fontWeight: 600 }}>
                    <input
                      type="checkbox"
                      checked={enabled}
                      onChange={(e) => setEnabled(e.target.checked)}
                      style={{ accentColor: "var(--pfizer)", width: 15, height: 15 }}
                    />
                    Enabled
                  </label>
                ) : (
                  <span className="pill pill-success" style={{ fontSize: 11 }}>Always Active</span>
                )}
              </div>

              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
                <label className="field">
                  <span>Agent Name</span>
                  <input
                    className="input"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    placeholder="e.g. Splunk Ops Agent"
                  />
                </label>
                <label className="field">
                  <span>Role</span>
                  <input
                    className="input"
                    value={role}
                    onChange={(e) => setRole(e.target.value)}
                    placeholder="e.g. Log & Alert Specialist"
                  />
                </label>
              </div>

              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
                <label className="field">
                  <span>Default Model Override</span>
                  <select
                    className="select"
                    value={defaultModel}
                    onChange={(e) => setDefaultModel(e.target.value)}
                  >
                    <option value="">Inherit workspace model</option>
                    {models.map((m) => (
                      <option key={m.ref} value={m.ref}>
                        {m.label}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="field">
                  <span>Step / Selector Icon</span>
                  <select className="select" value={icon} onChange={(e) => setIcon(e.target.value)}>
                    {AGENT_ICON_OPTIONS.map((opt) => (
                      <option key={opt.value} value={opt.value}>
                        {opt.label}
                      </option>
                    ))}
                  </select>
                </label>
              </div>

              <label className="field">
                <span>Description</span>
                <input
                  className="input"
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  placeholder="What this agent specializes in and when Prime should delegate to it"
                />
              </label>

              <label className="field">
                <span>System Instructions / Persona</span>
                <textarea
                  className="textarea"
                  rows={4}
                  value={systemPrompt}
                  onChange={(e) => setSystemPrompt(e.target.value)}
                  placeholder="Instructions guiding this agent's reasoning, tool usage, and output style"
                />
              </label>

              {/* Skills Assignment */}
              <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                  <strong style={{ fontSize: 12.5, color: "var(--ink-deep)" }}>
                    Assigned Skills ({selectedSkills.length})
                  </strong>
                </div>
                <div className="agent-check-grid">
                  {(catalog?.skills ?? []).map((sk) => {
                    const checked = selectedSkills.includes(sk.id);
                    return (
                      <label key={sk.id} className={`agent-check-card${checked ? " is-checked" : ""}`}>
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => toggleSkill(sk.id)}
                          style={{ accentColor: "var(--pfizer)" }}
                        />
                        <span>
                          <strong>{sk.name}</strong>
                          <small>{sk.description}</small>
                        </span>
                      </label>
                    );
                  })}
                </div>
              </div>

              {/* Tools Assignment */}
              <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                  <strong style={{ fontSize: 12.5, color: "var(--ink-deep)" }}>
                    Allowed Tools ({selectedTools.length})
                  </strong>
                  <small style={{ color: "var(--steel)", fontSize: 11.5 }}>
                    Write/shell tools always enforce Allow Once / Allow for Session &amp; block destructive commands
                  </small>
                </div>
                <div className="agent-check-grid">
                  {(catalog?.tools ?? []).map((tl) => {
                    const checked = selectedTools.includes(tl.name);
                    return (
                      <label key={tl.name} className={`agent-check-card${checked ? " is-checked" : ""}`}>
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => toggleTool(tl.name)}
                          style={{ accentColor: "var(--pfizer)" }}
                        />
                        <span style={{ minWidth: 0 }}>
                          <div style={{ display: "flex", alignItems: "center", gap: 5, flexWrap: "wrap" }}>
                            <strong className="mono" style={{ fontSize: 11.5 }}>{tl.name}</strong>
                            <span className={`pill ${tl.kind === "write" ? "pill-yellow" : "pill-neutral"}`} style={{ fontSize: 9.5, padding: "1px 6px" }}>
                              {tl.kind === "write" ? "Approval" : tl.source}
                            </span>
                          </div>
                          <small>{tl.description}</small>
                        </span>
                      </label>
                    );
                  })}
                </div>
              </div>

              {notice ? (
                <div
                  className={`pill ${notice.ok ? "pill-success" : "pill-coral"}`}
                  style={{ borderRadius: "var(--r-md)", padding: "8px 12px", whiteSpace: "normal" }}
                >
                  {notice.text}
                </div>
              ) : null}

              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap", paddingTop: 4 }}>
                <div>
                  {selectedId === "new" ? (
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() => setSelectedId(list[0]?.id ?? null)}
                      disabled={busy}
                    >
                      Cancel
                    </button>
                  ) : activeAgent?.is_inbuilt ? (
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() => void handleReset()}
                      disabled={busy}
                    >
                      <Icon name="refresh" size={13} /> Reset to default
                    </button>
                  ) : activeAgent ? (
                    <button
                      type="button"
                      className="btn btn-danger btn-sm"
                      onClick={() => void handleDelete()}
                      disabled={busy}
                    >
                      <Icon name="trash" size={13} /> Delete agent
                    </button>
                  ) : null}
                </div>

                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  onClick={() => void handleSave()}
                  disabled={busy}
                >
                  <Icon name="check" size={14} />{" "}
                  {busy ? "Saving…" : selectedId === "new" ? "Create Custom Agent" : "Save agent"}
                </button>
              </div>
            </>
          ) : (
            <p style={{ color: "var(--steel)", fontSize: 13 }}>Loading agents…</p>
          )}
        </div>
      </div>
    </div>
  );
}

export function ProviderSettingsModal({
  providers,
  authConfig,
  agents = [],
  initialTab = "providers",
  onUpdated,
  onAgentsChanged,
  onClose,
}: {
  providers: ProvidersPayload | undefined;
  authConfig: AuthConfig | undefined;
  agents?: AgentDefinition[];
  initialTab?: SettingsTab;
  onUpdated: (next: ProvidersPayload) => void;
  onAgentsChanged?: () => void;
  onClose: () => void;
}) {
  const [tab, setTab] = useState<SettingsTab>(initialTab);
  const { data: audit, mutate: refreshAudit } = useSWR<AuditItem[]>(
    tab === "audit" ? "/api/audit?limit=40" : null,
    apiGet,
  );

  return (
    <Modal
      title="Settings"
      subtitle="Configure Model Provider endpoints, orchestrator & specialist agents, multi-file Skill Studio, connectors, and audit trail."
      onClose={onClose}
      wide
      extraWide={tab === "skills"}
    >
      <div className="pill-tabs">
        <button type="button" className="pill-tab" aria-pressed={tab === "providers"} onClick={() => setTab("providers")}>
          <Icon name="key" size={14} /> Model Provider
        </button>
        <button type="button" className="pill-tab" aria-pressed={tab === "agents"} onClick={() => setTab("agents")}>
          <Icon name="star" size={14} /> Agents
        </button>
        <button type="button" className="pill-tab" aria-pressed={tab === "skills"} onClick={() => setTab("skills")}>
          <Icon name="book" size={14} /> Skills
        </button>
        <button type="button" className="pill-tab" aria-pressed={tab === "audit"} onClick={() => setTab("audit")}>
          <Icon name="shield" size={14} /> Audit Log
        </button>
        <button type="button" className="pill-tab" aria-pressed={tab === "connectors"} onClick={() => setTab("connectors")}>
          <Icon name="database" size={14} /> Connectors &amp; Auth
        </button>
      </div>

      {tab === "providers" ? (
        <ProviderStudioPanel providers={providers} onSaved={onUpdated} />
      ) : null}

      {tab === "agents" ? (
        <AgentsStudioPanel
          models={providers?.available_models ?? []}
          onAgentsChanged={onAgentsChanged}
        />
      ) : null}

      {tab === "skills" ? (
        <SkillStudioPanel
          models={providers?.available_models ?? []}
          agents={agents}
          onSkillsChanged={onAgentsChanged}
        />
      ) : null}

      {tab === "audit" ? (
        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <span style={{ fontSize: 13, color: "var(--slate)" }}>
              Every tool read, proposed ServiceNow write, human approval, and team/config change is logged.
            </span>
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => refreshAudit()}>
              <Icon name="refresh" size={14} /> Refresh
            </button>
          </div>
          <div className="board-card">
            <div className="data-table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>When</th>
                    <th>User</th>
                    <th>Action</th>
                    <th>Target</th>
                  </tr>
                </thead>
                <tbody>
                  {(audit ?? []).map((row) => (
                    <tr key={row.id}>
                      <td style={{ whiteSpace: "nowrap", color: "var(--steel)" }}>{formatRelativeTime(row.created_at)}</td>
                      <td style={{ fontWeight: 500 }}>{row.user}</td>
                      <td>
                        <span
                          className={`pill ${
                            row.action.includes("approved")
                              ? "pill-success"
                              : row.action.includes("rejected")
                                ? "pill-coral"
                                : row.action.includes("proposed")
                                  ? "pill-yellow"
                                  : "pill-pfizer"
                          }`}
                        >
                          {row.action}
                        </span>
                      </td>
                      <td className="mono">{row.target}</td>
                    </tr>
                  ))}
                  {audit && audit.length === 0 ? (
                    <tr>
                      <td colSpan={4} style={{ textAlign: "center", color: "var(--steel)" }}>
                        No audit entries yet.
                      </td>
                    </tr>
                  ) : null}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      ) : null}

      {tab === "connectors" ? (
        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 14 }}>
          <div className="board-card" style={{ padding: 18 }}>
            <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 8 }}>
              <strong>ServiceNow ITSM</strong>
              <span className="pill pill-pfizer">{authConfig?.servicenow_mode ?? "mock"}</span>
            </div>
            <p style={{ fontSize: 13, color: "var(--slate)" }}>
              Handles CMDB search, Incidents, Change Requests, and RITM requests. Switch to live ServiceNow by setting{" "}
              <code className="mono">SERVICENOW_MODE=rest</code> and <code className="mono">SERVICENOW_INSTANCE_URL</code> in{" "}
              <code className="mono">backend/.env</code>.
            </p>
          </div>
          <div className="board-card" style={{ padding: 18 }}>
            <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 8 }}>
              <strong>Dynatrace Observability</strong>
              <span className="pill pill-teal">{authConfig?.dynatrace_mode ?? "mock"}</span>
            </div>
            <p style={{ fontSize: 13, color: "var(--slate)" }}>
              Provides entity health, open/closed problems, and time-series metrics. Switch to live Dynatrace v2 by setting{" "}
              <code className="mono">DYNATRACE_MODE=rest</code> and <code className="mono">DYNATRACE_API_TOKEN</code>.
            </p>
          </div>
          <div className="board-card" style={{ padding: 18, gridColumn: "1 / -1" }}>
            <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 8 }}>
              <strong>Enterprise Identity (Auth)</strong>
              <span className="pill pill-yellow">{authConfig?.auth_mode ?? "dev"}</span>
            </div>
            <p style={{ fontSize: 13, color: "var(--slate)" }}>
              Supports PingFederate OAuth 2.0 (PKCE + RS256 JWKS) with Pfizer Network ID and AD CN group RBAC sync.
              Configure <code className="mono">AUTH_MODE=oauth2</code> alongside <code className="mono">OAUTH_*</code>{" "}
              and <code className="mono">OIDC_*</code> variables in <code className="mono">backend/.env</code>.
            </p>
          </div>
        </div>
      ) : null}
    </Modal>
  );
}

export default ProviderSettingsModal;
