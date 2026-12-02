import { useEffect, useState } from "react";
import useSWR from "swr";
import { apiGet, apiRequest, setToken } from "../api";
import { completeOAuthCallback, hasOAuthCallbackParams, startOAuthLogin } from "../oauth";
import type { AuthConfig, User } from "../types";
import { Icon, PrimeMark } from "../components/Icons";

function initials(name: string) {
  return name
    .split(/\s+/)
    .slice(0, 2)
    .map((p) => p[0])
    .join("")
    .toUpperCase();
}

export function LoginView({
  authConfig,
  onSignedIn,
}: {
  authConfig: AuthConfig | undefined;
  onSignedIn: (user: User) => void;
}) {
  const devEnabled = !authConfig || authConfig.dev_login_enabled || authConfig.auth_mode === "dev";
  const oauthReady = Boolean(authConfig?.oauth_configured);
  const isLocalKeycloak = Boolean(authConfig?.oauth_authorize_url?.includes("localhost:8180"));
  const { data: users } = useSWR<User[]>(devEnabled ? "/api/auth/users" : null, apiGet);

  const [busyEmail, setBusyEmail] = useState<string | null>(null);
  const [oauthBusy, setOauthBusy] = useState(() => hasOAuthCallbackParams());
  const [oidcToken, setOidcToken] = useState("");
  const [error, setError] = useState("");

  // Complete PingFederate / Keycloak OAuth 2.0 PKCE redirect callback on mount
  useEffect(() => {
    if (!hasOAuthCallbackParams()) return;
    let cancelled = false;
    setOauthBusy(true);
    setError("");
    completeOAuthCallback()
      .then((res) => {
        if (!cancelled && res) {
          onSignedIn(res.user);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "OAuth 2.0 SSO sign-in failed");
        }
      })
      .finally(() => {
        if (!cancelled) setOauthBusy(false);
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function handleOAuthClick() {
    if (!authConfig) return;
    setOauthBusy(true);
    setError("");
    try {
      await startOAuthLogin(authConfig);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not initiate OAuth 2.0 sign-in");
      setOauthBusy(false);
    }
  }

  async function devSignIn(email: string) {
    setBusyEmail(email);
    setError("");
    try {
      const res = await apiRequest<{ access_token: string; user: User }>("POST", "/api/auth/dev-login", { email });
      setToken(res.access_token);
      onSignedIn(res.user);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign-in failed");
    } finally {
      setBusyEmail(null);
    }
  }

  async function oidcSignIn() {
    if (!oidcToken.trim()) return;
    setError("");
    try {
      setToken(oidcToken.trim());
      const me = await apiGet<User>("/api/auth/me");
      onSignedIn(me);
    } catch (err) {
      setToken(null);
      setError(err instanceof Error ? err.message : "Token verification failed");
    }
  }

  return (
    <div className="login-shell dot-canvas">
      <div className="login-card">
        <div className="login-header">
          <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
            <PrimeMark size={40} />
            <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
              <div className="eyebrow">
                <span className="eyebrow-dot" /> PFIZER DIGITAL · OPTIMUS
              </div>
              <span style={{ fontSize: 12.5, color: "var(--steel)" }}>
                Enterprise Application Support &amp; Operations Copilot
              </span>
            </div>
          </div>
          <h1>Sign in to your operations workspace</h1>
          <p>
            {oauthReady
              ? "Authenticate via PingFederate OAuth 2.0 (PKCE) to retrieve your Pfizer Network ID and Active Directory CN groups."
              : "Select a seeded Pfizer support engineer or team lead to start a persistent session."}
          </p>
        </div>

        {error ? (
          <div
            className="pill pill-coral anim-shake"
            role="alert"
            style={{ marginBottom: 16, borderRadius: "var(--r-md)", padding: "10px 14px", width: "100%", whiteSpace: "normal" }}
          >
            <Icon name="alert" size={15} /> {error}
          </div>
        ) : null}

        {oauthBusy ? (
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              gap: 10,
              padding: "28px 16px",
              borderRadius: "var(--r-xl)",
              background: "var(--pfizer-tint)",
              color: "var(--pfizer)",
              fontWeight: 600,
              fontSize: 14,
            }}
          >
            <Icon name="loader" size={18} className="spin" />
            <span>Verifying PingFederate OAuth 2.0 token &amp; syncing Network ID + CN groups…</span>
          </div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
            {/* Primary PingFederate / Keycloak OAuth 2.0 PKCE Card */}
            {oauthReady && authConfig ? (
              <div
                style={{
                  padding: 18,
                  borderRadius: "var(--r-xl)",
                  border: "1.5px solid var(--pfizer)",
                  background: "linear-gradient(180deg, var(--canvas) 0%, var(--pfizer-tint) 100%)",
                  display: "flex",
                  flexDirection: "column",
                  gap: 12,
                }}
              >
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10, flexWrap: "wrap" }}>
                  <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                    <span className="tile-icon" style={{ width: 32, height: 32 }}>
                      <Icon name="shield" size={15} />
                    </span>
                    <div>
                      <strong style={{ display: "block", fontSize: 14.5, color: "var(--ink-deep)" }}>
                        {authConfig.oauth_provider_name || "PingFederate SSO"}
                      </strong>
                      <small style={{ fontSize: 12, color: "var(--steel)" }}>
                        OAuth 2.0 PKCE · RS256 JWKS · Network ID &amp; AD CN Groups
                      </small>
                    </div>
                  </div>
                  <span className="pill pill-pfizer mono" style={{ fontSize: 11 }}>
                    {authConfig.oauth_client_id}
                  </span>
                </div>

                <button
                  type="button"
                  className="btn btn-primary"
                  style={{ width: "100%", height: 44, fontSize: 14.5 }}
                  onClick={handleOAuthClick}
                >
                  <Icon name="key" size={16} /> Sign in with {authConfig.oauth_provider_name || "PingFederate SSO"}{" "}
                  <Icon name="arrow" size={15} />
                </button>

                {isLocalKeycloak ? (
                  <div
                    style={{
                      fontSize: 11.5,
                      color: "var(--slate)",
                      background: "var(--canvas)",
                      border: "1px solid var(--hairline)",
                      borderRadius: "var(--r-md)",
                      padding: "9px 12px",
                      lineHeight: 1.55,
                    }}
                  >
                    <strong style={{ color: "var(--ink-deep)" }}>Local SSO accounts</strong> (password:{" "}
                    <code className="mono">pfizer123</code>):{" "}
                    <strong>Admin</strong>: <code className="mono">LEEJ08</code> ·{" "}
                    <strong>Leads</strong>: <code className="mono">CHENM12</code>, <code className="mono">SHAHP05</code> ·{" "}
                    <strong>Users</strong>: <code className="mono">KIMA04</code>, <code className="mono">PATELN09</code>,{" "}
                    <code className="mono">HADDADO3</code>, <code className="mono">LIUG02</code>
                  </div>
                ) : null}
              </div>
            ) : null}

            {/* Quick Dev Engineer Picker (dev & hybrid modes) — Sorted: Admin -> Leads -> Normal Users */}
            {devEnabled ? (
              <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                {oauthReady ? (
                  <div
                    style={{
                      display: "flex",
                      alignItems: "center",
                      gap: 10,
                      fontSize: 11.5,
                      fontWeight: 600,
                      color: "var(--steel)",
                      textTransform: "uppercase",
                      letterSpacing: "0.06em",
                    }}
                  >
                    <span style={{ flex: 1, height: 1, background: "var(--hairline)" }} />
                    <span>Or quick local sign-in (1 Admin · 2 Leads · 4 Members · 1 First-Time SSO)</span>
                    <span style={{ flex: 1, height: 1, background: "var(--hairline)" }} />
                  </div>
                ) : null}

                <div className="user-pick-grid">
                  {[...(users ?? [])]
                    .sort((a, b) => {
                      const rank = (u: User) =>
                        u.persona === "admin" || u.is_admin
                          ? 0
                          : u.is_site_manager
                            ? 1
                            : u.persona === "lead"
                              ? 2
                              : u.has_approved_team === false
                                ? 4
                                : 3;
                      return rank(a) - rank(b);
                    })
                    .map((u) => {
                      const isAdmin = Boolean(u.is_admin || u.persona === "admin");
                      const isSiteMgr = Boolean(u.is_site_manager);
                      const isLead = !isAdmin && u.persona === "lead";
                      const isFirstComer = !isAdmin && !isSiteMgr && u.has_approved_team === false;
                      const rolePillClass = isAdmin
                        ? "pill-pfizer"
                        : isSiteMgr
                          ? "pill-teal"
                          : isLead
                            ? "pill-yellow"
                            : isFirstComer
                              ? "pill-teal"
                              : "pill-neutral";
                      const roleLabel = isAdmin
                        ? "Admin"
                        : isSiteMgr
                          ? "Site Manager"
                          : isLead
                            ? "Lead"
                            : isFirstComer
                              ? "First-Time SSO"
                              : "Member";
                      return (
                        <button
                          key={u.id}
                          type="button"
                          className="user-pick-card"
                          disabled={busyEmail !== null}
                          onClick={() => devSignIn(u.email)}
                        >
                          <span
                            className="avatar-circle"
                            style={
                              isAdmin
                                ? { background: "var(--pfizer)", color: "#fff" }
                                : isLead
                                  ? { background: "rgba(217, 119, 6, 0.14)", color: "#b45309" }
                                  : isSiteMgr
                                    ? { background: "rgba(13, 148, 136, 0.14)", color: "#0f766e" }
                                    : undefined
                            }
                          >
                            {initials(u.name)}
                          </span>
                          <div style={{ minWidth: 0, flex: 1, display: "flex", flexDirection: "column", gap: 2 }}>
                            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 6 }}>
                              <strong style={{ fontSize: 13, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                                {u.name}
                              </strong>
                              <span className={`pill ${rolePillClass}`} style={{ fontSize: 9.5, padding: "1px 6px", flexShrink: 0 }}>
                                {roleLabel}
                              </span>
                            </div>
                            <div style={{ display: "flex", alignItems: "center", gap: 6, minWidth: 0 }}>
                              {u.network_id ? (
                                <span className="mono" style={{ fontSize: 10.5, color: "var(--pfizer)", fontWeight: 600, flexShrink: 0 }}>
                                  {u.network_id}
                                </span>
                              ) : null}
                              <small style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                                {u.email}
                              </small>
                            </div>
                          </div>
                        </button>
                      );
                    })}
                </div>
              </div>
            ) : !oauthReady ? (
              <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                <label className="field">
                  OAuth 2.0 Bearer Token
                  <input
                    type="password"
                    className="input mono"
                    value={oidcToken}
                    onChange={(e) => setOidcToken(e.target.value)}
                    placeholder="eyJhbGciOiJSUzI1NiIs..."
                  />
                </label>
                <button type="button" className="btn btn-primary" onClick={oidcSignIn}>
                  Verify SSO Token <Icon name="arrow" size={15} />
                </button>
              </div>
            ) : null}
          </div>
        )}
      </div>
    </div>
  );
}
