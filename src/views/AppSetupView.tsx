import { useDeferredValue, useState, type ReactNode } from "react";
import useSWR from "swr";
import { apiGet, apiRequest } from "../api";
import type { CmdbCi, Team, TeamApp } from "../types";
import { Icon } from "../components/Icons";
import {
  celebrationPause,
  OnboardingStepper,
  staggerStyle,
  SuccessCelebration,
} from "../components/OnboardingMotion";

export function AppSetupView({
  team,
  mascot,
  onBack,
  onLinked,
}: {
  team: Team;
  mascot: ReactNode;
  onBack: () => void;
  onLinked: (app: TeamApp) => Promise<void>;
}) {
  const [query, setQuery] = useState("");
  const deferredQuery = useDeferredValue(query);
  const [selected, setSelected] = useState<CmdbCi | null>(null);
  const [linking, setLinking] = useState(false);
  const [error, setError] = useState("");
  const [linkedApp, setLinkedApp] = useState<{ ci: CmdbCi; pending: boolean } | null>(null);

  const { data: cis } = useSWR<CmdbCi[]>(
    `/api/cmdb/search?q=${encodeURIComponent(deferredQuery)}`,
    apiGet,
    { keepPreviousData: true },
  );
  const { data: teamApps } = useSWR<TeamApp[]>(`/api/teams/${team.id}/apps`, apiGet);
  const { data: myApps } = useSWR<TeamApp[]>("/api/my-apps", apiGet);
  const linkedSysIds = new Set((teamApps ?? []).map((a) => a.ci_sys_id));
  const otherTeamByCi = new Map<string, string>();
  for (const a of myApps ?? []) {
    if (a.team_id !== team.id) {
      otherTeamByCi.set(a.ci_sys_id, a.team_name || `Team #${a.team_id}`);
    }
  }
  const searching = query !== deferredQuery;

  async function handleAdd() {
    if (!selected) return;
    setLinking(true);
    setError("");
    try {
      const app = await apiRequest<TeamApp>("POST", `/api/teams/${team.id}/apps`, {
        ci_sys_id: selected.sys_id,
      });
      setLinkedApp({ ci: selected, pending: app.approval_status === "pending" });
      await celebrationPause(1400);
      await onLinked(app);
    } catch (err) {
      setLinkedApp(null);
      setError(err instanceof Error ? err.message : "Could not link application");
    } finally {
      setLinking(false);
    }
  }

  return (
    <main className="setup-page">
      <div className="onboard-toolbar">
        <button type="button" className="btn btn-ghost" onClick={onBack}>
          <Icon name="back" size={16} /> Back
        </button>
      </div>

      <div className="onboard-hero">
        <OnboardingStepper step={1} />
        <div>
          <div className="eyebrow">
            <span className="eyebrow-dot" /> WORKSPACE SETUP / 02 · APP ONBOARDING
          </div>
          <h1 style={{ fontSize: 28, fontWeight: 700, marginTop: 4 }}>
            Find your application for {team.name}
          </h1>
        </div>
        <p style={{ color: "var(--slate)", marginTop: 4 }}>
          Search the ServiceNow CMDB by CI-ID or application name and select from results.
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

      {/* Page 4 step 6 — Same canvas flowchart approach, Search-only (no Create) */}
      <div className="setup-canvas dot-canvas">
        {linkedApp ? (
          <SuccessCelebration
            title={
              linkedApp.pending
                ? `Request submitted for ${linkedApp.ci.name}`
                : `${linkedApp.ci.name} is linked`
            }
            subtitle={
              linkedApp.pending
                ? `${linkedApp.ci.number} is awaiting Site Manager or Admin approval for ${team.name}. Once approved, you can configure environments and open Command Center.`
                : `${linkedApp.ci.number} · ${linkedApp.ci.kind} is now supported by ${team.name}. Next, configure your environments.`
            }
            link={{ from: team.name, to: linkedApp.ci.name }}
          />
        ) : null}

        <div className="flow-tree">
          <div className="flow-root-card">
            {mascot}
            <div style={{ display: "flex", flexDirection: "column", gap: 3 }}>
              <div className="eyebrow" style={{ fontSize: 10.5 }}>
                PRIME · APP ONBOARDING
              </div>
              <strong className="onboard-reveal-text" style={{ fontSize: 18, color: "var(--cobalt-deep)", lineHeight: 1.2 }}>
                Which application do you support?
              </strong>
            </div>
          </div>

          <div className="flow-stem" />

          <div className="flow-single-card">
            <label className="field">
              Search ServiceNow CMDB (CI-ID or App Name)
              <div className="search-pill" style={{ width: "100%" }}>
                <Icon name={searching ? "loader" : "search"} size={15} className={searching ? "spin" : undefined} />
                <input
                  autoFocus
                  value={query}
                  onChange={(e) => {
                    setQuery(e.target.value);
                    setSelected(null);
                  }}
                  placeholder="e.g. CI-10428 or Patient Services Portal…"
                />
              </div>
            </label>

            <div
              style={{
                display: "flex",
                flexDirection: "column",
                gap: 6,
                maxHeight: 280,
                overflowY: "auto",
                padding: "2px 6px 2px 2px",
                opacity: searching ? 0.6 : 1,
                transition: "opacity 200ms ease",
              }}
              aria-busy={!cis || searching}
            >
              {!cis
                ? Array.from({ length: 3 }, (_, i) => (
                    <div key={i} className="skeleton-row" style={{ animationDelay: `${i * 120}ms` }} />
                  ))
                : null}
              {(cis ?? []).map((ci, idx) => {
                const picked = selected?.sys_id === ci.sys_id;
                const alreadyLinked = linkedSysIds.has(ci.sys_id);
                const otherTeamName = otherTeamByCi.get(ci.sys_id);
                const blockedOtherTeam = Boolean(otherTeamName && !alreadyLinked);
                return (
                  <button
                    key={`${deferredQuery}-${ci.sys_id}`}
                    type="button"
                    disabled={blockedOtherTeam}
                    className={`mini-app-row stagger-item${picked ? " is-picked" : ""}`}
                    style={staggerStyle(idx, {
                      borderColor: picked ? "var(--pfizer)" : undefined,
                      background: picked ? "var(--pfizer-tint)" : undefined,
                      opacity: blockedOtherTeam ? 0.62 : 1,
                      cursor: blockedOtherTeam ? "not-allowed" : "pointer",
                    })}
                    title={
                      blockedOtherTeam
                        ? `Already onboarded in "${otherTeamName}". You cannot add the same app to two teams you belong to.`
                        : undefined
                    }
                    onClick={() => {
                      if (!blockedOtherTeam) setSelected(ci);
                    }}
                  >
                    <div style={{ minWidth: 0 }}>
                      <strong style={{ display: "block" }}>{ci.name}</strong>
                      <small style={{ fontSize: 11.5, color: "var(--steel)" }}>
                        <span className="mono">{ci.number}</span> · {ci.kind} · {ci.support_group}
                      </small>
                    </div>
                    <div style={{ display: "flex", alignItems: "center", gap: 6, flexShrink: 0 }}>
                      {alreadyLinked ? (
                        <span className="pill pill-pfizer" style={{ fontSize: 10.5 }}>
                          Linked
                        </span>
                      ) : null}
                      {blockedOtherTeam ? (
                        <span className="pill pill-yellow" style={{ fontSize: 10.5 }}>
                          In {otherTeamName}
                        </span>
                      ) : null}
                      {picked ? (
                        <span className="anim-pop" style={{ color: "var(--pfizer)" }}>
                          <Icon name="check" size={16} />
                        </span>
                      ) : null}
                    </div>
                  </button>
                );
              })}
              {cis && cis.length === 0 ? (
                <p className="stagger-item" style={{ fontSize: 12.5, color: "var(--steel)", padding: 8 }}>
                  No CMDB applications match your search.
                </p>
              ) : null}
            </div>

            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10 }}>
              <small
                key={selected?.sys_id ?? "none"}
                className={selected ? "anim-pop" : undefined}
                style={{ fontSize: 12, color: selected ? "var(--pfizer)" : "var(--steel)", fontWeight: selected ? 600 : 400 }}
              >
                {selected ? `Selected: ${selected.name} (${selected.number})` : "Select an application from results"}
              </small>
              <button
                type="button"
                className={`btn btn-primary btn-sm${selected ? " btn-ready" : ""}`}
                disabled={linking || !selected}
                onClick={handleAdd}
              >
                {linking ? (
                  <>
                    <Icon name="loader" size={14} className="spin" /> Adding…
                  </>
                ) : (
                  <>
                    Add application <Icon name="arrow" size={14} />
                  </>
                )}
              </button>
            </div>
          </div>
        </div>
      </div>
    </main>
  );
}
