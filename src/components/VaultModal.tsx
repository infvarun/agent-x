import { useState, type FormEvent } from "react";
import { apiRequest, formatRelativeTime } from "../api";
import type { User, VaultSecretItem } from "../types";
import { Icon } from "./Icons";
import { Modal } from "./Modal";

const SECRET_TYPES = [
  { value: "password", label: "Password" },
  { value: "api_key", label: "API Key" },
  { value: "token", label: "Bearer / OAuth Token" },
  { value: "connection_string", label: "Connection String" },
  { value: "ssh_key", label: "SSH Private Key" },
  { value: "certificate", label: "TLS Certificate" },
];

export function VaultModal({
  open,
  onClose,
  secrets,
  teamId,
  appId,
  environment,
  envColor,
  user,
  onChanged,
}: {
  open: boolean;
  onClose: () => void;
  secrets: VaultSecretItem[];
  teamId: number;
  appId: number;
  environment: string;
  envColor?: string;
  user?: User;
  onChanged: () => void;
}) {
  const isAdmin = Boolean(user?.is_admin);
  const [name, setName] = useState("");
  const [value, setValue] = useState("");
  const [secretType, setSecretType] = useState("password");
  const [scope, setScope] = useState<"app" | "team" | "user" | "global">("app");
  const [bindToEnv, setBindToEnv] = useState(true);
  const [description, setDescription] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [rotatingId, setRotatingId] = useState<number | null>(null);
  const [rotateValue, setRotateValue] = useState("");

  async function createSecret(e: FormEvent) {
    e.preventDefault();
    if (!name.trim() || !value.trim()) return;
    if (scope === "global" && !isAdmin) {
      setError("Only Administrators can create Global Vault secrets.");
      return;
    }
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const targetEnv = scope === "global" ? (bindToEnv ? environment : "") : environment;
      const created = await apiRequest<VaultSecretItem>("POST", "/api/vault", {
        name: name.trim(),
        value: value.trim(),
        secret_type: secretType,
        scope,
        scope_team_id: scope === "team" || scope === "app" ? teamId : null,
        scope_app_id: scope === "app" ? appId : null,
        scope_env: targetEnv,
        description: description.trim(),
      });
      setName("");
      setValue("");
      setDescription("");
      setNotice(
        `Encrypted & stored "${created.name}" (${created.slug}) in ${
          created.scope_env ? `${created.scope_env} Vault` : "Global Vault"
        }.`,
      );
      onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to store secret");
    } finally {
      setBusy(false);
    }
  }

  async function rotateSecret(secretId: number) {
    if (!rotateValue.trim()) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const updated = await apiRequest<VaultSecretItem>("PATCH", `/api/vault/${secretId}`, {
        value: rotateValue.trim(),
      });
      setRotatingId(null);
      setRotateValue("");
      setNotice(`Rotated encrypted value for "${updated.name}" (${updated.preview}).`);
      onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to rotate secret");
    } finally {
      setBusy(false);
    }
  }

  async function removeSecret(secret: VaultSecretItem) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await apiRequest("DELETE", `/api/vault/${secret.id}`);
      setNotice(`Removed secret "${secret.name}" from Vault.`);
      onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete secret");
    } finally {
      setBusy(false);
    }
  }

  if (!open) return null;

  return (
    <Modal
      onClose={onClose}
      title={`Credential Vault${environment ? ` · ${environment}` : ""}`}
      subtitle="Environment-specific Fernet AES-128-CBC + HMAC encryption at rest in PostgreSQL. User secrets are strictly private; Global scope is Admin-only."
      wide
    >
      <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1.12fr) minmax(0, 0.88fr)", gap: 18, alignItems: "start" }}>
        {/* Left: Stored Encrypted Secrets for Active Environment */}
        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
            <strong style={{ fontSize: 13.5, color: "var(--ink-deep)", display: "inline-flex", alignItems: "center", gap: 7 }}>
              {environment ? (
                <span
                  style={{
                    width: 9,
                    height: 9,
                    borderRadius: "50%",
                    background: envColor || "var(--pfizer)",
                    display: "inline-block",
                  }}
                />
              ) : null}
              {environment ? `${environment} Secrets (${secrets.length})` : `Stored Secrets (${secrets.length})`}
            </strong>
            <div style={{ display: "inline-flex", gap: 6, alignItems: "center" }}>
              {isAdmin ? (
                <span className="pill pill-pfizer" style={{ fontSize: 10, padding: "2px 7px" }}>
                  Admin · Global enabled
                </span>
              ) : (
                <span className="pill pill-neutral" style={{ fontSize: 10, padding: "2px 7px" }}>
                  Global: Admin-only
                </span>
              )}
              <span className="pill pill-success" style={{ fontSize: 10, padding: "2px 7px" }}>
                <Icon name="lock" size={10} /> Encrypted
              </span>
            </div>
          </div>

          {secrets.length === 0 ? (
            <div style={{ padding: 18, borderRadius: "var(--r-lg)", border: "1px dashed var(--hairline-strong)", textAlign: "center", color: "var(--steel)", fontSize: 12.5 }}>
              No Vault secrets for <strong>{environment || "this environment"}</strong> yet. Store one on the right or ask Prime Copilot.
            </div>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 8, maxHeight: 420, overflowY: "auto", paddingRight: 2 }}>
              {secrets.map((s) => {
                const lockedGlobal = s.scope === "global" && !isAdmin;
                const scopeLabel =
                  s.scope === "user"
                    ? "User (Private)"
                    : s.scope === "global"
                      ? "Global"
                      : s.scope === "app"
                        ? "App"
                        : "Team";
                return (
                  <div
                    key={s.id}
                    style={{
                      padding: "10px 12px",
                      borderRadius: "var(--r-lg)",
                      border: "1px solid var(--hairline)",
                      background: "var(--surface-soft)",
                      display: "flex",
                      flexDirection: "column",
                      gap: 6,
                    }}
                  >
                    <div style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", gap: 8 }}>
                      <div style={{ minWidth: 0 }}>
                        <strong style={{ fontSize: 13, color: "var(--ink-deep)", display: "block" }}>{s.name}</strong>
                        <div style={{ display: "flex", alignItems: "center", gap: 5, flexWrap: "wrap", marginTop: 3 }}>
                          <code className="mono" style={{ fontSize: 11, color: "var(--pfizer)" }}>{s.slug}</code>
                          <span className="pill pill-neutral" style={{ fontSize: 10, padding: "1px 6px" }}>{s.secret_type}</span>
                          <span
                            className={`pill ${s.scope === "user" ? "pill-yellow" : s.scope === "global" ? "pill-pfizer" : "pill-neutral"}`}
                            style={{ fontSize: 10, padding: "1px 6px" }}
                          >
                            {scopeLabel}
                          </span>
                          {s.scope_env ? (
                            <span className="pill pill-success" style={{ fontSize: 10, padding: "1px 6px" }}>
                              {s.scope_env}
                            </span>
                          ) : null}
                          <span className="mono" style={{ fontSize: 11, color: "var(--teal-dark)", fontWeight: 600 }}>{s.preview}</span>
                        </div>
                      </div>
                      <div style={{ display: "inline-flex", gap: 4, flexShrink: 0 }}>
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          style={{ height: 26, fontSize: 11, padding: "0 8px" }}
                          disabled={lockedGlobal}
                          title={lockedGlobal ? "Only Admins can rotate Global secrets" : "Rotate encrypted value"}
                          onClick={() => {
                            setRotatingId(rotatingId === s.id ? null : s.id);
                            setRotateValue("");
                          }}
                        >
                          <Icon name="refresh" size={11} /> Rotate
                        </button>
                        <button
                          type="button"
                          className="btn-icon"
                          style={{ width: 26, height: 26 }}
                          title={lockedGlobal ? "Only Admins can delete Global secrets" : "Delete secret"}
                          disabled={busy || lockedGlobal}
                          onClick={() => void removeSecret(s)}
                        >
                          <Icon name="trash" size={12} />
                        </button>
                      </div>
                    </div>
                    {s.description ? (
                      <span style={{ fontSize: 11.5, color: "var(--slate)" }}>{s.description}</span>
                    ) : null}
                    <div style={{ fontSize: 10.5, color: "var(--steel)" }}>
                      By {s.created_by || "System"} · Updated {formatRelativeTime(s.updated_at)}
                      {s.last_used_at ? ` · Last used ${formatRelativeTime(s.last_used_at)}` : " · Unused yet"}
                    </div>
                    {rotatingId === s.id ? (
                      <div style={{ display: "flex", gap: 6, marginTop: 4 }}>
                        <input
                          type="password"
                          className="input mono"
                          style={{ height: 30, fontSize: 12, flex: 1 }}
                          value={rotateValue}
                          onChange={(e) => setRotateValue(e.target.value)}
                          placeholder="Enter new secret value to re-encrypt"
                        />
                        <button
                          type="button"
                          className="btn btn-primary btn-sm"
                          style={{ height: 30, fontSize: 11.5 }}
                          disabled={busy || !rotateValue.trim()}
                          onClick={() => void rotateSecret(s.id)}
                        >
                          Save
                        </button>
                      </div>
                    ) : null}
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {/* Right: Store New Encrypted Secret */}
        <form
          onSubmit={(e) => void createSecret(e)}
          style={{
            padding: 16,
            borderRadius: "var(--r-lg)",
            border: "1px solid var(--hairline)",
            background: "var(--canvas)",
            display: "flex",
            flexDirection: "column",
            gap: 10,
          }}
        >
          <strong style={{ fontSize: 14, color: "var(--ink-deep)", display: "flex", alignItems: "center", gap: 6 }}>
            <Icon name="key" size={15} /> Store Secret{environment ? ` in ${environment}` : ""}
          </strong>
          <label className="field">
            <span>Secret Name *</span>
            <input
              className="input"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder={`e.g. ${environment || "Prod"} Orders DB Password`}
              required
            />
          </label>
          <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr) minmax(0, 1fr)", gap: 8 }}>
            <label className="field" style={{ minWidth: 0 }}>
              <span>Secret Type</span>
              <select className="select" style={{ width: "100%", minWidth: 0 }} value={secretType} onChange={(e) => setSecretType(e.target.value)}>
                {SECRET_TYPES.map((st) => (
                  <option key={st.value} value={st.value}>
                    {st.label}
                  </option>
                ))}
              </select>
            </label>
            <label className="field" style={{ minWidth: 0 }}>
              <span>Scope</span>
              <select
                className="select"
                style={{ width: "100%", minWidth: 0 }}
                value={scope}
                onChange={(e) => setScope(e.target.value as "app" | "team" | "user" | "global")}
              >
                <option value="app">App · {environment || "Env"}</option>
                <option value="team">Team · {environment || "Env"}</option>
                <option value="user">User (Private)</option>
                <option value="global" disabled={!isAdmin}>
                  {isAdmin ? "Global (Org-wide)" : "Global (Admin only)"}
                </option>
              </select>
            </label>
          </div>
          {scope === "global" && isAdmin && environment ? (
            <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12, color: "var(--slate)", cursor: "pointer" }}>
              <input
                type="checkbox"
                checked={bindToEnv}
                onChange={(e) => setBindToEnv(e.target.checked)}
              />
              Restrict this Global secret to <strong>{environment}</strong> environment only
            </label>
          ) : null}
          <label className="field">
            <span>Secret Value *</span>
            <input
              type="password"
              className="input mono"
              value={value}
              onChange={(e) => setValue(e.target.value)}
              placeholder="Paste password, token, or API key"
              required
            />
          </label>
          <label className="field">
            <span>Description</span>
            <input
              className="input"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Optional usage notes or rotation schedule"
            />
          </label>

          {error ? (
            <div className="pill pill-coral" style={{ borderRadius: "var(--r-md)", padding: "7px 10px", whiteSpace: "normal" }}>
              {error}
            </div>
          ) : null}
          {notice ? (
            <div className="pill pill-success" style={{ borderRadius: "var(--r-md)", padding: "7px 10px", whiteSpace: "normal" }}>
              {notice}
            </div>
          ) : null}

          <button type="submit" className="btn btn-primary btn-sm" disabled={busy || !name.trim() || !value.trim()}>
            <Icon name="lock" size={14} /> {busy ? "Encrypting…" : "Encrypt & Store in Vault"}
          </button>
        </form>
      </div>
    </Modal>
  );
}
