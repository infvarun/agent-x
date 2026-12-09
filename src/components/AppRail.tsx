import { useCallback, useEffect, useRef, useState } from "react";
import type { TeamApp } from "../types";
import { Icon } from "./Icons";

function appMonogram(name: string): string {
  const words = name
    .replace(/[^a-zA-Z0-9\s]/g, " ")
    .split(/\s+/)
    .filter(Boolean);
  if (words.length >= 2) return (words[0][0] + words[1][0]).toUpperCase();
  return (words[0]?.slice(0, 2) || "AP").toUpperCase();
}

const ACCENT_TONES = ["tone-pfizer", "tone-teal", "tone-yellow", "tone-orange"] as const;

export function AppRail({
  apps,
  activeAppId,
  canOnboardApp = false,
  onLoad,
  onConfigure,
  onAddApp,
  onOpenLibrary,
  onOpenAgentStudio,
}: {
  apps: TeamApp[];
  activeAppId: number | null;
  canOnboardApp?: boolean;
  onLoad: (app: TeamApp) => void;
  onConfigure: (app: TeamApp) => void;
  onAddApp: () => void;
  onOpenLibrary?: () => void;
  onOpenAgentStudio?: () => void;
}) {
  const [hoveredId, setHoveredId] = useState<number | null>(null);
  const [cardTop, setCardTop] = useState<number>(88);
  const [nubOffset, setNubOffset] = useState<number>(28);
  const leaveTimer = useRef<number | null>(null);
  const openedAtRef = useRef<number>(0);
  const railRef = useRef<HTMLElement>(null);
  const cardRef = useRef<HTMLDivElement>(null);

  const hoveredApp = hoveredId !== null ? apps.find((a) => a.id === hoveredId) ?? null : null;

  const cancelClose = useCallback(() => {
    if (leaveTimer.current !== null) {
      window.clearTimeout(leaveTimer.current);
      leaveTimer.current = null;
    }
  }, []);

  const scheduleClose = useCallback(() => {
    cancelClose();
    leaveTimer.current = window.setTimeout(() => {
      setHoveredId(null);
      leaveTimer.current = null;
    }, 170);
  }, [cancelClose]);

  const openForElement = useCallback(
    (appId: number, el: HTMLElement) => {
      cancelClose();
      const rect = el.getBoundingClientRect();
      const centerY = rect.top + rect.height / 2;
      const estimatedCardH = 236;
      const minTop = 76;
      const maxTop = Math.max(minTop, window.innerHeight - estimatedCardH - 16);
      const nextTop = Math.min(maxTop, Math.max(minTop, centerY - 46));
      const nextNub = Math.min(estimatedCardH - 28, Math.max(22, centerY - nextTop));
      setCardTop(nextTop);
      setNubOffset(nextNub);
      if (hoveredId !== appId) {
        openedAtRef.current = Date.now();
      }
      setHoveredId(appId);
    },
    [cancelClose, hoveredId],
  );

  useEffect(() => {
    return () => cancelClose();
  }, [cancelClose]);

  useEffect(() => {
    if (hoveredId === null) return;
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") setHoveredId(null);
    }
    function onPointerDown(e: MouseEvent) {
      const target = e.target as Node;
      if (railRef.current?.contains(target) || cardRef.current?.contains(target)) return;
      setHoveredId(null);
    }
    document.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onPointerDown);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("mousedown", onPointerDown);
    };
  }, [hoveredId]);

  if (apps.length === 0 && !onOpenLibrary && !onOpenAgentStudio) return null;

  const prod = hoveredApp?.config?.Production;
  const hoveredTone = hoveredApp
    ? ACCENT_TONES[apps.findIndex((a) => a.id === hoveredApp.id) % ACCENT_TONES.length]
    : ACCENT_TONES[0];

  return (
    <>
      <div className="left-dock-stack">
        {onOpenLibrary ? (
          <button
            type="button"
            className="library-dock-btn"
            aria-label="Open Shared Library"
            title="Shared Library — Presentations, Visualizations & Files"
            onClick={() => {
              setHoveredId(null);
              onOpenLibrary();
            }}
          >
            <span className="library-dock-icon">
              <Icon name="book" size={16} />
            </span>
            <span className="library-dock-label">Library</span>
          </button>
        ) : null}

        {onOpenAgentStudio ? (
          <button
            type="button"
            className="library-dock-btn"
            aria-label="Open Agent Studio Canvas"
            title="Agent Studio — Visual Canvas Custom Agent Builder"
            onClick={() => {
              setHoveredId(null);
              onOpenAgentStudio();
            }}
          >
            <span className="library-dock-icon">
              <Icon name="sparkle" size={16} />
            </span>
            <span className="library-dock-label">Studio</span>
          </button>
        ) : null}

        {apps.length > 0 ? (
          <aside
            ref={railRef}
            className="app-rail"
            aria-label="Onboarded applications"
            onMouseLeave={scheduleClose}
          >
        <div className="app-rail-header" title={`${apps.length} onboarded application${apps.length === 1 ? "" : "s"}`}>
          <span className="app-rail-label">Apps</span>
          <span className="app-rail-count">{apps.length}</span>
        </div>

        <div className="app-rail-list" role="list">
          {apps.map((app, idx) => {
            const isActive = activeAppId === app.id;
            const isHovered = hoveredId === app.id;
            const tone = ACCENT_TONES[idx % ACCENT_TONES.length];
            return (
              <div key={app.id} className="app-rail-item stagger-item" role="listitem" style={{ ["--i" as string]: idx }}>
                <button
                  type="button"
                  className={`app-rail-btn ${tone}${isActive ? " is-active" : ""}${isHovered ? " is-hovered" : ""}`}
                  aria-label={`${app.name} (${app.number})`}
                  aria-expanded={isHovered}
                  data-arrival={isActive ? "app" : undefined}
                  onMouseEnter={(e) => openForElement(app.id, e.currentTarget)}
                  onFocus={(e) => openForElement(app.id, e.currentTarget)}
                  onClick={(e) => {
                    if (isHovered && Date.now() - openedAtRef.current > 260) {
                      setHoveredId(null);
                    } else {
                      openForElement(app.id, e.currentTarget);
                    }
                  }}
                >
                  <span className="app-rail-indicator" aria-hidden="true" />
                  <span className="app-rail-monogram">{appMonogram(app.name)}</span>
                  <span
                    className={`app-rail-status ${app.configured ? "is-ready" : "is-pending"}`}
                    aria-hidden="true"
                  />
                </button>
              </div>
            );
          })}
        </div>

        {canOnboardApp ? (
          <>
            <div className="app-rail-divider" aria-hidden="true" />
            <div className="app-rail-footer">
              <button
                type="button"
                className="app-rail-add"
                aria-label="Onboard new application"
                title="Onboard new application"
                onMouseEnter={scheduleClose}
                onClick={() => {
                  setHoveredId(null);
                  onAddApp();
                }}
              >
                <Icon name="plus" size={16} />
              </button>
            </div>
          </>
        ) : null}
          </aside>
        ) : null}
      </div>

      {/* Smooth Hover Flyout App Card (sibling of transformed dock for exact viewport positioning) */}
      {hoveredApp ? (
        <div
          ref={cardRef}
          className="app-rail-card"
          role="dialog"
          aria-label={`${hoveredApp.name} actions`}
          style={{ top: cardTop }}
          onMouseEnter={cancelClose}
          onMouseLeave={scheduleClose}
        >
          <div className="app-rail-card-nub" style={{ top: nubOffset }} aria-hidden="true" />

          <div key={hoveredApp.id} className="app-rail-card-body">
            <div className="app-rail-card-head">
              <span className={`app-rail-card-badge ${hoveredTone}`}>{appMonogram(hoveredApp.name)}</span>
              <div style={{ flex: 1, minWidth: 0 }}>
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 6 }}>
                  <strong className="app-rail-card-title">{hoveredApp.name}</strong>
                  <span
                    className={`pill ${
                      hoveredApp.approval_status === "pending"
                        ? "pill-yellow"
                        : hoveredApp.configured
                          ? "pill-success"
                          : "pill-yellow"
                    }`}
                    style={{ fontSize: 10.5, padding: "2px 7px", flexShrink: 0 }}
                  >
                    {hoveredApp.approval_status === "pending"
                      ? "Pending Approval"
                      : hoveredApp.configured
                        ? "Ready"
                        : "Setup"}
                  </span>
                </div>
                <div style={{ display: "flex", alignItems: "center", gap: 6, marginTop: 3, flexWrap: "wrap" }}>
                  <span className="mono" style={{ fontSize: 11.5, color: "var(--steel)" }}>
                    {hoveredApp.number}
                  </span>
                  {hoveredApp.kind ? (
                    <span className="pill pill-neutral" style={{ fontSize: 10, padding: "1px 7px" }}>
                      {hoveredApp.kind}
                    </span>
                  ) : null}
                </div>
              </div>
            </div>

            <div className="app-rail-card-meta">
              {hoveredApp.team_name ? (
                <div className="app-rail-meta-row">
                  <Icon name="team" size={13} />
                  <span>{hoveredApp.team_name}</span>
                </div>
              ) : null}
              <div className="app-rail-meta-row">
                <Icon name="database" size={13} />
                <span>{prod?.assignment_group || "ServiceNow queue not configured"}</span>
              </div>
              <div className="app-rail-meta-row">
                <Icon name="activity" size={13} />
                <span className="mono" style={{ fontSize: 11.5 }}>
                  {prod?.dynatrace_entity || "Dynatrace entity not linked"}
                </span>
              </div>
            </div>

            <div className="app-rail-card-actions">
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                style={{ flex: "0.95 1 0", whiteSpace: "nowrap" }}
                disabled={hoveredApp.approval_status === "pending" || hoveredApp.can_configure === false}
                title={
                  hoveredApp.approval_status === "pending"
                    ? "Waiting for Site Manager or Admin approval"
                    : hoveredApp.can_configure === false
                      ? "Only Team Leads or delegated App Managers can configure this app"
                      : "Configure environments, connectors, skills & agents"
                }
                onClick={() => {
                  setHoveredId(null);
                  onConfigure(hoveredApp);
                }}
              >
                <Icon name={hoveredApp.can_configure === false || hoveredApp.approval_status === "pending" ? "lock" : "sliders"} size={13} /> Configure
              </button>
              <button
                type="button"
                className="btn btn-primary btn-sm app-rail-load-btn"
                style={{ flex: "1.4 1 0", whiteSpace: "nowrap" }}
                disabled={hoveredApp.approval_status === "pending" || hoveredApp.can_access_workspace === false}
                title={
                  hoveredApp.approval_status === "pending"
                    ? "Waiting for Site Manager or Admin approval"
                    : "Open Command Center"
                }
                onClick={() => {
                  setHoveredId(null);
                  onLoad(hoveredApp);
                }}
              >
                Command Center <Icon name="arrow" size={13} />
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </>
  );
}
