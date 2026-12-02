import { useEffect, useMemo, useState, type FormEvent } from "react";
import { apiRequest } from "../api";
import type { CustomConnectorDef, DbEngineMeta, EnvironmentName } from "../types";
import { Icon } from "./Icons";
import { Modal } from "./Modal";

const STARTER_PYTHON_CODE = `"""Custom Reusable Connector Template."""


def test_connection(config: dict, secrets: dict) -> dict:
    endpoint = str(config.get("endpoint") or "").strip()
    if not endpoint:
        return {"ok": False, "error": "endpoint parameter is required."}
    return {
        "ok": True,
        "endpoint": endpoint,
        "secret_configured": bool(secrets.get("api_token")),
        "message": f"Connector verified for {endpoint}",
    }


def execute(config: dict, secrets: dict, params: dict) -> dict:
    return {
        "ok": True,
        "endpoint": config.get("endpoint"),
        "params": params,
        "rows": [{"status": "healthy", "source": config.get("endpoint")}],
    }
`;

export function ConnectorLibraryModal({
  open,
  initialTab = "db",
  onClose,
  environment,
  teamId,
  appId,
  dbCatalog,
  customConnectors,
  onSelectDbEngine,
  onAttachPythonConnector,
  onConnectorsChanged,
}: {
  open: boolean;
  initialTab?: "db" | "python";
  onClose: () => void;
  environment: EnvironmentName;
  teamId: number;
  appId: number;
  dbCatalog: DbEngineMeta[];
  customConnectors: CustomConnectorDef[];
  onSelectDbEngine: (engine: DbEngineMeta) => void;
  onAttachPythonConnector: (connector: CustomConnectorDef) => void;
  onConnectorsChanged: () => void;
}) {
  const [tab, setTab] = useState<"db" | "python">(initialTab);
  const [dbSearch, setDbSearch] = useState("");
  const [dbCat, setDbCat] = useState<string>("All");

  // Reusable Python Connector authoring state
  const [authorOpen, setAuthorOpen] = useState(false);
  const [editingId, setEditingId] = useState<number | null>(null);
  const [pyName, setPyName] = useState("");
  const [pyCategory, setPyCategory] = useState("database");
  const [pyScope, setPyScope] = useState<"global" | "team" | "app">("global");
  const [pyDesc, setPyDesc] = useState("");
  const [pyFieldsText, setPyFieldsText] = useState("endpoint:Endpoint URL");
  const [pySecretsText, setPySecretsText] = useState("api_token");
  const [pyCode, setPyCode] = useState(STARTER_PYTHON_CODE);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    if (open) {
      setTab(initialTab);
      setAuthorOpen(false);
      setMsg(null);
    }
  }, [open, initialTab]);

  const activeTab = tab;

  const categories = useMemo(() => {
    const cats = Array.from(new Set(dbCatalog.map((d) => d.category)));
    return ["All", ...cats];
  }, [dbCatalog]);

  const filteredDbs = useMemo(() => {
    const q = dbSearch.trim().toLowerCase();
    return dbCatalog.filter((d) => {
      if (dbCat !== "All" && d.category !== dbCat) return false;
      if (!q) return true;
      return (
        d.name.toLowerCase().includes(q) ||
        d.id.toLowerCase().includes(q) ||
        d.dialect.toLowerCase().includes(q) ||
        d.category.toLowerCase().includes(q)
      );
    });
  }, [dbCatalog, dbSearch, dbCat]);

  function openNewAuthor() {
    setEditingId(null);
    setPyName("");
    setPyCategory("database");
    setPyScope("global");
    setPyDesc("");
    setPyFieldsText("endpoint:Endpoint URL");
    setPySecretsText("api_token");
    setPyCode(STARTER_PYTHON_CODE);
    setMsg(null);
    setAuthorOpen(true);
  }

  function openEditAuthor(c: CustomConnectorDef) {
    setEditingId(c.id);
    setPyName(c.name);
    setPyCategory(c.category);
    setPyScope(c.scope);
    setPyDesc(c.description);
    setPyFieldsText(c.config_schema.map((f) => `${f.key}:${f.label}`).join(", "));
    setPySecretsText(c.secret_keys.join(", "));
    setPyCode(c.code);
    setMsg(null);
    setAuthorOpen(true);
  }

  async function savePythonConnector(e: FormEvent) {
    e.preventDefault();
    if (!pyName.trim() || !pyCode.trim()) return;
    setBusy(true);
    setMsg(null);
    try {
      const configSchema = pyFieldsText
        .split(",")
        .map((chunk) => chunk.trim())
        .filter(Boolean)
        .map((chunk) => {
          const [key, label] = chunk.split(":").map((s) => s.trim());
          return { key, label: label || key, type: "text", required: true };
        });
      const secretKeys = pySecretsText
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);

      if (editingId) {
        await apiRequest<CustomConnectorDef>("PATCH", `/api/connectors/custom/${editingId}`, {
          name: pyName.trim(),
          category: pyCategory,
          scope: pyScope,
          description: pyDesc.trim(),
          config_schema: configSchema,
          secret_keys: secretKeys,
          code: pyCode,
        });
        setMsg({ ok: true, text: `Updated reusable connector "${pyName.trim()}".` });
      } else {
        await apiRequest<CustomConnectorDef>("POST", "/api/connectors/custom", {
          name: pyName.trim(),
          category: pyCategory,
          scope: pyScope,
          scope_team_id: pyScope !== "global" ? teamId : null,
          scope_app_id: pyScope === "app" ? appId : null,
          description: pyDesc.trim(),
          config_schema: configSchema,
          secret_keys: secretKeys,
          code: pyCode,
        });
        setMsg({ ok: true, text: `Saved reusable Custom Connector "${pyName.trim()}" to registry.` });
      }
      setAuthorOpen(false);
      onConnectorsChanged();
    } catch (err) {
      setMsg({ ok: false, text: err instanceof Error ? err.message : "Failed to save connector" });
    } finally {
      setBusy(false);
    }
  }

  async function deleteConnector(c: CustomConnectorDef) {
    setBusy(true);
    setMsg(null);
    try {
      await apiRequest("DELETE", `/api/connectors/custom/${c.id}`);
      setMsg({ ok: true, text: `Deleted connector "${c.name}".` });
      onConnectorsChanged();
    } catch (err) {
      setMsg({ ok: false, text: err instanceof Error ? err.message : "Failed to delete connector" });
    } finally {
      setBusy(false);
    }
  }

  if (!open) return null;

  return (
    <Modal
      onClose={onClose}
      title="Connector Studio — Multi-DB Catalog & Custom Connectors"
      subtitle={`Attach DBCode-style database engines or reusable Custom Connectors onto ${environment}. Credentials stay encrypted in Vault.`}
      wide
    >
      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10, flexWrap: "wrap" }}>
          <div className="pill-tabs">
            <button
              type="button"
              className="pill-tab"
              aria-pressed={activeTab === "db"}
              onClick={() => {
                setTab("db");
                setAuthorOpen(false);
              }}
            >
              <Icon name="database" size={14} /> Database Engines ({dbCatalog.length})
            </button>
            <button
              type="button"
              className="pill-tab"
              aria-pressed={activeTab === "python"}
              onClick={() => setTab("python")}
            >
              <Icon name="code" size={14} /> Custom Connectors ({customConnectors.length})
            </button>
          </div>

          {activeTab === "python" && !authorOpen ? (
            <button type="button" className="btn btn-primary btn-sm" onClick={openNewAuthor}>
              <Icon name="plus" size={14} /> New Custom Connector
            </button>
          ) : null}
        </div>

        {msg ? (
          <div
            className={`pill ${msg.ok ? "pill-success" : "pill-coral"}`}
            style={{ borderRadius: "var(--r-md)", padding: "8px 12px", whiteSpace: "normal" }}
          >
            {msg.text}
          </div>
        ) : null}

        {activeTab === "db" ? (
          <>
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
              <input
                className="input"
                style={{ flex: 1, minWidth: 220, height: 34 }}
                value={dbSearch}
                onChange={(e) => setDbSearch(e.target.value)}
                placeholder="Search 24+ database engines (PostgreSQL, Oracle, MSSQL, Snowflake, MongoDB, SAP HANA…)"
              />
              <div style={{ display: "flex", gap: 5, flexWrap: "wrap" }}>
                {categories.map((cat) => (
                  <button
                    key={cat}
                    type="button"
                    className="pill-tab"
                    style={{ height: 30, fontSize: 11.5 }}
                    aria-pressed={dbCat === cat}
                    onClick={() => setDbCat(cat)}
                  >
                    {cat}
                  </button>
                ))}
              </div>
            </div>

            <div
              style={{
                display: "grid",
                gridTemplateColumns: "repeat(auto-fill, minmax(230px, 1fr))",
                gap: 10,
                maxHeight: 420,
                overflowY: "auto",
                paddingRight: 2,
              }}
            >
              {filteredDbs.map((eng) => (
                <button
                  key={eng.id}
                  type="button"
                  onClick={() => {
                    onSelectDbEngine(eng);
                    onClose();
                  }}
                  style={{
                    textAlign: "left",
                    padding: "11px 13px",
                    borderRadius: "var(--r-lg)",
                    border: "1px solid var(--hairline)",
                    background: "var(--canvas)",
                    cursor: "pointer",
                    display: "flex",
                    flexDirection: "column",
                    gap: 6,
                    transition: "border-color 140ms ease, transform 140ms ease, box-shadow 140ms ease",
                  }}
                  className="db-catalog-card"
                >
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
                    <span
                      style={{
                        display: "inline-flex",
                        alignItems: "center",
                        gap: 6,
                        fontWeight: 700,
                        fontSize: 13,
                        color: "var(--ink-deep)",
                      }}
                    >
                      <span
                        style={{
                          width: 10,
                          height: 10,
                          borderRadius: "50%",
                          background: eng.color,
                          flexShrink: 0,
                        }}
                      />
                      {eng.name}
                    </span>
                  </div>
                  <div style={{ display: "flex", alignItems: "center", gap: 5, flexWrap: "wrap" }}>
                    <span className="pill pill-neutral" style={{ fontSize: 10, padding: "1px 6px" }}>
                      {eng.dialect}
                    </span>
                    {eng.default_port > 0 ? (
                      <span className="mono" style={{ fontSize: 10.5, color: "var(--steel)" }}>
                        :{eng.default_port}
                      </span>
                    ) : null}
                    {eng.driver_installed ? (
                      <span className="pill pill-success" style={{ fontSize: 10, padding: "1px 6px", marginLeft: "auto" }}>
                        Live driver
                      </span>
                    ) : null}
                  </div>
                </button>
              ))}
            </div>
          </>
        ) : authorOpen ? (
          <form onSubmit={(e) => void savePythonConnector(e)} style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            <div style={{ display: "grid", gridTemplateColumns: "1.4fr 1fr 1fr", gap: 8 }}>
              <label className="field">
                <span>Connector Name *</span>
                <input
                  className="input"
                  value={pyName}
                  onChange={(e) => setPyName(e.target.value)}
                  placeholder="e.g. Oracle Billing Health Probe"
                  required
                />
              </label>
              <label className="field">
                <span>Category</span>
                <select className="select" value={pyCategory} onChange={(e) => setPyCategory(e.target.value)}>
                  <option value="database">Database</option>
                  <option value="api">REST / API</option>
                  <option value="observability">Observability</option>
                  <option value="itsm">ITSM / Ticketing</option>
                  <option value="messaging">Messaging / Queue</option>
                  <option value="custom">Custom</option>
                </select>
              </label>
              <label className="field">
                <span>Reuse Scope</span>
                <select
                  className="select"
                  value={pyScope}
                  onChange={(e) => setPyScope(e.target.value as "global" | "team" | "app")}
                >
                  <option value="global">Global (All Teams &amp; Apps)</option>
                  <option value="team">Team Reusable</option>
                  <option value="app">This App Only</option>
                </select>
              </label>
            </div>
            <label className="field">
              <span>Description</span>
              <input
                className="input"
                value={pyDesc}
                onChange={(e) => setPyDesc(e.target.value)}
                placeholder="Explain what this reusable connector queries or verifies"
              />
            </label>
            <div style={{ display: "grid", gridTemplateColumns: "1.3fr 1fr", gap: 8 }}>
              <label className="field">
                <span>Config Parameters (comma-separated `key:Label`)</span>
                <input
                  className="input mono"
                  value={pyFieldsText}
                  onChange={(e) => setPyFieldsText(e.target.value)}
                  placeholder="host:Host, port:Port, database:Database"
                />
              </label>
              <label className="field">
                <span>Vault Secret Keys (comma-separated)</span>
                <input
                  className="input mono"
                  value={pySecretsText}
                  onChange={(e) => setPySecretsText(e.target.value)}
                  placeholder="password, api_token"
                />
              </label>
            </div>
            <label className="field">
              <span>Custom Connector Code (Python 3 AST-validated sandbox · defines `test_connection` &amp; `execute`)</span>
              <textarea
                className="textarea mono"
                rows={12}
                style={{ fontSize: 12, lineHeight: 1.5 }}
                value={pyCode}
                onChange={(e) => setPyCode(e.target.value)}
                required
              />
            </label>
            <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
              <button type="button" className="btn btn-secondary btn-sm" onClick={() => setAuthorOpen(false)}>
                Cancel
              </button>
              <button type="submit" className="btn btn-primary btn-sm" disabled={busy}>
                <Icon name="check" size={14} /> {busy ? "Validating & Saving…" : editingId ? "Save Changes" : "Save Reusable Connector"}
              </button>
            </div>
          </form>
        ) : (
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(280px, 1fr))", gap: 10, maxHeight: 420, overflowY: "auto" }}>
            {customConnectors.map((c) => (
              <div
                key={c.id}
                style={{
                  padding: "12px 14px",
                  borderRadius: "var(--r-lg)",
                  border: "1px solid var(--hairline)",
                  background: "var(--surface-soft)",
                  display: "flex",
                  flexDirection: "column",
                  gap: 8,
                }}
              >
                <div style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", gap: 8 }}>
                  <div>
                    <strong style={{ fontSize: 13.5, color: "var(--ink-deep)", display: "block" }}>{c.name}</strong>
                    <code className="mono" style={{ fontSize: 11, color: "#6d28d9" }}>{c.slug}</code>
                  </div>
                  <div style={{ display: "flex", gap: 4 }}>
                    <span className="pill pill-pfizer" style={{ fontSize: 10, padding: "1px 6px" }}>{c.scope}</span>
                    <span className="pill pill-neutral" style={{ fontSize: 10, padding: "1px 6px" }}>{c.category}</span>
                  </div>
                </div>
                <p style={{ fontSize: 12, color: "var(--slate)", margin: 0, flex: 1 }}>
                  {c.description || "Reusable Custom Connector."}
                </p>
                <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap", fontSize: 11, color: "var(--steel)" }}>
                  <span>{c.config_schema.length} param{c.config_schema.length === 1 ? "" : "s"}</span>
                  <span>·</span>
                  <span>
                    <Icon name="lock" size={10} /> {c.secret_keys.length} vault secret{c.secret_keys.length === 1 ? "" : "s"}
                  </span>
                </div>
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 6, paddingTop: 4 }}>
                  <div style={{ display: "flex", gap: 5 }}>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      style={{ height: 28, fontSize: 11.5 }}
                      onClick={() => openEditAuthor(c)}
                    >
                      <Icon name="code" size={12} /> Code
                    </button>
                    {!c.is_inbuilt ? (
                      <button
                        type="button"
                        className="btn-icon"
                        style={{ width: 28, height: 28 }}
                        title="Delete connector"
                        disabled={busy}
                        onClick={() => void deleteConnector(c)}
                      >
                        <Icon name="trash" size={12} />
                      </button>
                    ) : null}
                  </div>
                  <button
                    type="button"
                    className="btn btn-primary btn-sm"
                    style={{ height: 28, fontSize: 11.5 }}
                    onClick={() => {
                      onAttachPythonConnector(c);
                      onClose();
                    }}
                  >
                    <Icon name="plus" size={12} /> Attach to {environment}
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </Modal>
  );
}
