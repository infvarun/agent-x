import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import useSWR from "swr";
import { apiGet, apiRequest, formatBytes, getToken } from "../api";
import { Icon } from "../components/Icons";
import type { LibraryResponse, SharedPersonBrief, SharedResourceItem, ShareRecipientsPayload } from "../types";

type LibraryTab = "shared_by_me" | "shared_with_me" | "global";

function formatShortDate(iso: string): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
}

function trimChars(raw: string, max = 26): string {
  const s = (raw || "").trim();
  if (s.length <= max) return s;
  return `${s.slice(0, max).trimEnd()}…`;
}

function resourceTypeBadge(t: string): string {
  const map: Record<string, string> = {
    presentation: "Presentation",
    visualization: "Visualization",
    dashboard: "Dashboard",
    html: "HTML",
    file: "File",
  };
  return map[t] || t;
}

function firstNameOf(p: Pick<SharedPersonBrief, "name" | "first_name" | "email">): string {
  if (p.first_name?.trim()) return p.first_name.trim();
  const n = (p.name || "").trim();
  if (n) return n.split(/\s+/)[0];
  return (p.email || "User").split("@")[0];
}

function SharedWithCell({ item }: { item: SharedResourceItem }) {
  const [expanded, setExpanded] = useState(false);
  const [visibleCount, setVisibleCount] = useState<number>(999);
  const hostRef = useRef<HTMLDivElement>(null);
  const measureRef = useRef<HTMLDivElement>(null);

  const people = useMemo<SharedPersonBrief[]>(() => {
    if (item.shared_with_people && item.shared_with_people.length > 0) {
      return item.shared_with_people;
    }
    if (item.visibility === "user" && item.shared_with_label) {
      const m = item.shared_with_label.match(/^(.+?)\s*\(([^)]+)\)\s*$/);
      const fullName = (m ? m[1] : item.shared_with_label).trim();
      const email = (m ? m[2] : "").trim();
      return [
        {
          id: item.shared_with_user_id ?? 0,
          name: fullName,
          first_name: fullName.split(/\s+/)[0] || fullName,
          email,
        },
      ];
    }
    return [];
  }, [item]);

  useEffect(() => {
    setExpanded(false);
  }, [item.id, item.visibility, item.shared_with_team_id, item.shared_with_user_id]);

  useLayoutEffect(() => {
    if (item.visibility === "global" || people.length <= 1) {
      setVisibleCount(people.length);
      return;
    }
    const host = hostRef.current;
    const measure = measureRef.current;
    if (!host || !measure) return;

    const recalc = () => {
      const avail = host.clientWidth;
      if (avail <= 0) return;
      const chipEls = Array.from(measure.querySelectorAll<HTMLElement>("[data-chip]"));
      const gap = 5;
      const moreReserve = 56;
      const widths = chipEls.map((el) => Math.ceil(el.getBoundingClientRect().width));
      const totalWidth = widths.reduce((sum, w, i) => sum + w + (i > 0 ? gap : 0), 0);
      if (totalWidth <= avail) {
        setVisibleCount(people.length);
        return;
      }
      let used = 0;
      let count = 0;
      for (let i = 0; i < widths.length; i++) {
        const nextUsed = used + widths[i] + (i > 0 ? gap : 0);
        if (nextUsed + gap + moreReserve <= avail) {
          used = nextUsed;
          count = i + 1;
        } else {
          break;
        }
      }
      setVisibleCount(Math.max(1, count));
    };

    recalc();
    if (typeof ResizeObserver !== "undefined") {
      const ro = new ResizeObserver(recalc);
      ro.observe(host);
      return () => ro.disconnect();
    }
  }, [item.visibility, people]);

  if (item.visibility === "global") {
    return (
      <span
        className="pill pill-pfizer"
        style={{ fontSize: 11 }}
        title="Public (Global) — visible to everyone in Optimus"
      >
        <Icon name="globe" size={11} /> Global
      </span>
    );
  }

  if (people.length === 0) {
    return (
      <span className="pill pill-teal" style={{ fontSize: 11 }} title={item.shared_with_label}>
        {trimChars(item.shared_with_label, 20)}
      </span>
    );
  }

  const shown = expanded ? people : people.slice(0, visibleCount);
  const hiddenCount = Math.max(0, people.length - visibleCount);

  return (
    <div ref={hostRef} className="library-shared-with-host">
      <div ref={measureRef} className="library-shared-with-measure" aria-hidden="true">
        {people.map((p, idx) => (
          <span key={`m-${p.id}-${idx}`} data-chip="" className="library-person-chip">
            {firstNameOf(p)}
          </span>
        ))}
      </div>

      <div className={`library-shared-with-list${expanded ? " is-expanded" : ""}`}>
        {shown.map((p, idx) => {
          const tooltip = p.email
            ? item.shared_with_team_name
              ? `${p.name} (${p.email}) · Team: ${item.shared_with_team_name}`
              : `${p.name} (${p.email})`
            : p.name;
          return (
            <span key={`${p.id}-${idx}`} className="library-person-chip" title={tooltip}>
              {firstNameOf(p)}
            </span>
          );
        })}
        {!expanded && hiddenCount > 0 ? (
          <button
            type="button"
            className="library-more-link"
            onClick={() => setExpanded(true)}
            title={`Show ${hiddenCount} more recipient${hiddenCount === 1 ? "" : "s"}`}
          >
            +{hiddenCount} more
          </button>
        ) : null}
        {expanded && people.length > visibleCount ? (
          <button type="button" className="library-more-link" onClick={() => setExpanded(false)}>
            less
          </button>
        ) : null}
      </div>
    </div>
  );
}

export function LibraryView({ onBack }: { onBack: () => void }) {
  const [tab, setTab] = useState<LibraryTab>("shared_by_me");
  const [query, setQuery] = useState("");
  const [busyId, setBusyId] = useState<number | null>(null);
  const [editingRow, setEditingRow] = useState<SharedResourceItem | null>(null);
  const [editVis, setEditVis] = useState<"user" | "team" | "global">("global");
  const [editTeamId, setEditTeamId] = useState<number | "">("");
  const [editUserId, setEditUserId] = useState<number | "">("");
  const [previewItem, setPreviewItem] = useState<SharedResourceItem | null>(null);
  const [previewHtml, setPreviewHtml] = useState("");
  const [previewLoading, setPreviewLoading] = useState(false);
  const [feedback, setFeedback] = useState<{ ok: boolean; text: string } | null>(null);

  const qs = new URLSearchParams({ tab, ...(query.trim() ? { q: query.trim() } : {}) }).toString();
  const { data, mutate, isLoading } = useSWR<LibraryResponse>(`/api/library?${qs}`, apiGet);
  const { data: recipients } = useSWR<ShareRecipientsPayload>(
    editingRow ? "/api/library/recipients" : null,
    apiGet,
  );

  useEffect(() => {
    if (!previewItem) {
      setPreviewHtml("");
      return;
    }
    let cancelled = false;
    setPreviewLoading(true);
    const token = getToken();
    fetch(previewItem.preview_url, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
      cache: "no-store",
    })
      .then((res) => (res.ok ? res.text() : Promise.reject(new Error(`HTTP ${res.status}`))))
      .then((txt) => {
        if (!cancelled) setPreviewHtml(txt);
      })
      .catch(() => {
        if (!cancelled) {
          setPreviewHtml(
            "<html><body style='font-family:sans-serif;padding:24px'>Could not load preview.</body></html>",
          );
        }
      })
      .finally(() => {
        if (!cancelled) setPreviewLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [previewItem]);

  async function handleDownload(item: SharedResourceItem) {
    const token = getToken();
    const res = await fetch(item.download_url, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!res.ok) return;
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = item.filename;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  async function handleStopSharing(item: SharedResourceItem) {
    setBusyId(item.id);
    setFeedback(null);
    try {
      await apiRequest("DELETE", `/api/library/${item.id}`);
      if (editingRow?.id === item.id) setEditingRow(null);
      await mutate();
      setFeedback({ ok: true, text: `Stopped sharing "${item.title}".` });
    } catch (err) {
      setFeedback({ ok: false, text: err instanceof Error ? err.message : "Could not stop sharing" });
    } finally {
      setBusyId(null);
    }
  }

  function startChangeVisibility(item: SharedResourceItem) {
    setEditingRow(item);
    setEditVis(item.visibility);
    setEditTeamId(item.shared_with_team_id ?? "");
    setEditUserId(item.shared_with_user_id ?? "");
    setFeedback(null);
  }

  async function saveVisibility() {
    if (!editingRow) return;
    setBusyId(editingRow.id);
    setFeedback(null);
    try {
      await apiRequest("PATCH", `/api/library/${editingRow.id}`, {
        visibility: editVis,
        shared_with_team_id: editVis === "team" && editTeamId ? Number(editTeamId) : null,
        shared_with_user_id: editVis === "user" && editUserId ? Number(editUserId) : null,
      });
      setEditingRow(null);
      await mutate();
      setFeedback({ ok: true, text: `Updated sharing visibility for "${editingRow.title}".` });
    } catch (err) {
      setFeedback({ ok: false, text: err instanceof Error ? err.message : "Could not update visibility" });
    } finally {
      setBusyId(null);
    }
  }

  const counts = data?.counts ?? { shared_by_me: 0, shared_with_me: 0, global: 0 };
  const items = data?.items ?? [];
  const colSpan = tab === "shared_with_me" ? 6 : 5;

  return (
    <div className="screen-shell">
      {/* Screen Header */}
      <div className="screen-header">
        <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
          <button
            type="button"
            className="btn-back"
            onClick={() => (previewItem ? setPreviewItem(null) : onBack())}
          >
            <Icon name="back" size={14} /> {previewItem ? "Back to Library" : "Back"}
          </button>
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              <h1 style={{ margin: 0, fontSize: 20, fontWeight: 700, color: "var(--ink-deep)", letterSpacing: "-0.02em" }}>
                {previewItem ? previewItem.title : "Shared Library"}
              </h1>
              <span className="pill pill-pfizer" style={{ fontSize: 11 }}>
                <Icon name="book" size={11} /> {previewItem ? resourceTypeBadge(previewItem.resource_type) : "Resources"}
              </span>
            </div>
            <p style={{ margin: "2px 0 0", fontSize: 13, color: "var(--steel)" }}>
              {previewItem
                ? `${previewItem.filename} · ${formatBytes(previewItem.size_bytes)} · Shared by ${previewItem.owner?.name ?? "User"} on ${formatShortDate(previewItem.created_at)}`
                : "Browse, preview, and manage shared Presentations, Visualizations, Dashboards & HTML artifacts."}
            </p>
          </div>
        </div>

        <div style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
          {previewItem ? (
            <button type="button" className="btn btn-primary btn-sm" onClick={() => void handleDownload(previewItem)}>
              <Icon name="download" size={13} /> Download {previewItem.filename}
            </button>
          ) : (
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => void mutate()}>
              <Icon name="refresh" size={13} /> Refresh
            </button>
          )}
        </div>
      </div>

      {previewItem ? (
        <div className="board-card" style={{ padding: 14 }}>
          {previewLoading ? (
            <div style={{ padding: 64, textAlign: "center", color: "var(--steel)" }}>
              <Icon name="loader" size={18} className="spin" /> Loading preview…
            </div>
          ) : (
            <iframe
              title={`Shared preview of ${previewItem.title}`}
              sandbox="allow-scripts allow-forms"
              srcDoc={previewHtml}
              style={{
                width: "100%",
                height: "74vh",
                border: "1px solid var(--hairline)",
                borderRadius: "var(--r-lg)",
                background: "#ffffff",
              }}
            />
          )}
        </div>
      ) : (
        <>
          {/* KPI Summary Strip */}
          <div className="screen-kpi-strip">
            <button
              type="button"
              className="board-card"
              onClick={() => {
                setTab("shared_by_me");
                setEditingRow(null);
              }}
              style={{
                padding: "12px 14px",
                textAlign: "left",
                cursor: "pointer",
                borderColor: tab === "shared_by_me" ? "rgba(0, 0, 201, 0.35)" : undefined,
              }}
            >
              <div style={{ fontSize: 11.5, color: "var(--steel)", fontWeight: 600 }}>Shared by Me</div>
              <div style={{ display: "flex", alignItems: "baseline", gap: 8, marginTop: 4 }}>
                <strong style={{ fontSize: 22, color: "var(--ink-deep)" }}>{counts.shared_by_me}</strong>
                <span style={{ fontSize: 11.5, color: "var(--steel)" }}>published items</span>
              </div>
            </button>

            <button
              type="button"
              className="board-card"
              onClick={() => {
                setTab("shared_with_me");
                setEditingRow(null);
              }}
              style={{
                padding: "12px 14px",
                textAlign: "left",
                cursor: "pointer",
                borderColor: tab === "shared_with_me" ? "rgba(0, 0, 201, 0.35)" : undefined,
              }}
            >
              <div style={{ fontSize: 11.5, color: "var(--steel)", fontWeight: 600 }}>Shared With Me</div>
              <div style={{ display: "flex", alignItems: "baseline", gap: 8, marginTop: 4 }}>
                <strong style={{ fontSize: 22, color: "var(--ink-deep)" }}>{counts.shared_with_me}</strong>
                <span style={{ fontSize: 11.5, color: "var(--steel)" }}>direct &amp; team shares</span>
              </div>
            </button>

            <button
              type="button"
              className="board-card"
              onClick={() => {
                setTab("global");
                setEditingRow(null);
              }}
              style={{
                padding: "12px 14px",
                textAlign: "left",
                cursor: "pointer",
                borderColor: tab === "global" ? "rgba(0, 0, 201, 0.35)" : undefined,
              }}
            >
              <div style={{ fontSize: 11.5, color: "var(--steel)", fontWeight: 600 }}>Global Library</div>
              <div style={{ display: "flex", alignItems: "baseline", gap: 8, marginTop: 4 }}>
                <strong style={{ fontSize: 22, color: "var(--ink-deep)" }}>{counts.global}</strong>
                <span style={{ fontSize: 11.5, color: "var(--steel)" }}>public across Optimus</span>
              </div>
            </button>
          </div>

          {/* Main Card */}
          <div className="board-card" style={{ padding: 0, overflow: "hidden" }}>
            <div className="library-toolbar">
              <div className="pill-tabs" style={{ marginBottom: 0 }}>
                <button
                  type="button"
                  className="pill-tab"
                  aria-pressed={tab === "shared_by_me"}
                  onClick={() => {
                    setTab("shared_by_me");
                    setEditingRow(null);
                  }}
                >
                  Shared by Me ({counts.shared_by_me})
                </button>
                <button
                  type="button"
                  className="pill-tab"
                  aria-pressed={tab === "shared_with_me"}
                  onClick={() => {
                    setTab("shared_with_me");
                    setEditingRow(null);
                  }}
                >
                  Shared With Me ({counts.shared_with_me})
                </button>
                <button
                  type="button"
                  className="pill-tab"
                  aria-pressed={tab === "global"}
                  onClick={() => {
                    setTab("global");
                    setEditingRow(null);
                  }}
                >
                  <Icon name="globe" size={12} /> Global ({counts.global})
                </button>
              </div>

              <label className="search-pill library-search-input">
                <Icon name="search" size={14} />
                <input
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="Search by title, filename, or author…"
                />
              </label>
            </div>

            {feedback ? (
              <div style={{ padding: "0 18px 12px" }}>
                <div
                  className={`pill ${feedback.ok ? "pill-success" : "pill-coral"}`}
                  style={{ borderRadius: "var(--r-md)", padding: "8px 12px", fontSize: 12.5 }}
                >
                  {feedback.text}
                </div>
              </div>
            ) : null}

            {editingRow ? (
              <div className="library-edit-banner">
                <div style={{ minWidth: 160 }}>
                  <strong style={{ display: "block", fontSize: 13, color: "var(--ink-deep)" }} title={editingRow.title}>
                    Change Visibility: {trimChars(editingRow.title, 30)}
                  </strong>
                  <small style={{ color: "var(--slate)" }}>Update who can access this resource</small>
                </div>
                <select
                  className="select"
                  style={{ height: 34, width: 155, fontSize: 12.5 }}
                  value={editVis}
                  onChange={(e) => setEditVis(e.target.value as "user" | "team" | "global")}
                >
                  <option value="team">Whole Team</option>
                  <option value="user">Specific User</option>
                  <option value="global">Public (Global)</option>
                </select>
                {editVis === "team" ? (
                  <select
                    className="select"
                    style={{ height: 34, minWidth: 180, fontSize: 12.5 }}
                    value={editTeamId}
                    onChange={(e) => setEditTeamId(e.target.value ? Number(e.target.value) : "")}
                  >
                    <option value="">Select team…</option>
                    {(recipients?.teams ?? []).map((t) => (
                      <option key={t.id} value={t.id}>
                        {t.name}
                      </option>
                    ))}
                  </select>
                ) : null}
                {editVis === "user" ? (
                  <select
                    className="select"
                    style={{ height: 34, minWidth: 200, fontSize: 12.5 }}
                    value={editUserId}
                    onChange={(e) => setEditUserId(e.target.value ? Number(e.target.value) : "")}
                  >
                    <option value="">Select user…</option>
                    {(recipients?.users ?? []).map((u) => (
                      <option key={u.id} value={u.id}>
                        {u.name} ({u.email})
                      </option>
                    ))}
                  </select>
                ) : null}
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  disabled={busyId === editingRow.id}
                  onClick={() => void saveVisibility()}
                >
                  Save
                </button>
                <button type="button" className="btn btn-secondary btn-sm" onClick={() => setEditingRow(null)}>
                  Cancel
                </button>
              </div>
            ) : null}

            <div className="data-table-wrap">
              <table className="data-table library-table">
                <thead>
                  <tr>
                    <th>Resource</th>
                    <th style={{ whiteSpace: "nowrap" }}>Type</th>
                    <th className="library-col-people">{tab === "shared_by_me" ? "Shared With" : "Shared By"}</th>
                    {tab === "shared_with_me" ? <th style={{ whiteSpace: "nowrap" }}>Scope</th> : null}
                    <th style={{ whiteSpace: "nowrap" }}>Date Shared</th>
                    <th style={{ textAlign: "right", whiteSpace: "nowrap" }}>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {isLoading ? (
                    <tr>
                      <td colSpan={colSpan} style={{ textAlign: "center", padding: 36, color: "var(--steel)" }}>
                        <Icon name="loader" size={16} className="spin" /> Loading library…
                      </td>
                    </tr>
                  ) : items.length === 0 ? (
                    <tr>
                      <td colSpan={colSpan} style={{ textAlign: "center", padding: 36, color: "var(--steel)" }}>
                        {tab === "shared_by_me"
                          ? "You haven’t shared any presentations or visualizations yet. Click Share inside any Live Preview to publish here."
                          : tab === "shared_with_me"
                            ? "No resources have been shared directly with you or your teams yet."
                            : "No globally shared resources yet."}
                      </td>
                    </tr>
                  ) : (
                    items.map((item) => (
                      <tr key={item.id}>
                        <td>
                          <div style={{ display: "flex", flexDirection: "column", gap: 2, minWidth: 0 }}>
                            <strong
                              className="library-resource-title"
                              title={item.title}
                              style={{ fontSize: 13.5, color: "var(--ink-deep)" }}
                            >
                              {trimChars(item.title, 26)}
                            </strong>
                            {item.note ? (
                              <span style={{ fontSize: 12, color: "var(--slate)" }} title={item.note}>
                                {trimChars(item.note, 42)}
                              </span>
                            ) : null}
                          </div>
                        </td>
                        <td style={{ whiteSpace: "nowrap" }}>
                          <div style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                            <span
                              className="pill pill-pfizer"
                              style={{ fontSize: 10.5, padding: "2px 8px" }}
                              title={item.filename}
                            >
                              {resourceTypeBadge(item.resource_type)}
                            </span>
                            <span className="mono" style={{ fontSize: 11.5, color: "var(--steel)" }}>
                              {formatBytes(item.size_bytes)}
                            </span>
                          </div>
                        </td>
                        <td className="library-col-people">
                          {tab === "shared_by_me" ? (
                            <SharedWithCell item={item} />
                          ) : item.owner ? (
                            <span
                              className="library-person-chip"
                              title={item.owner.email ? `${item.owner.name} (${item.owner.email})` : item.owner.name}
                            >
                              {firstNameOf(item.owner)}
                            </span>
                          ) : (
                            <span className="library-person-chip">User</span>
                          )}
                        </td>
                        {tab === "shared_with_me" ? (
                          <td style={{ whiteSpace: "nowrap" }}>
                            <span
                              className={`pill ${item.visibility === "team" ? "pill-teal" : "pill-neutral"}`}
                              style={{ fontSize: 11 }}
                              title={item.shared_with_label}
                            >
                              {item.visibility === "team"
                                ? trimChars(item.shared_with_team_name || item.shared_with_label, 20)
                                : "Direct"}
                            </span>
                          </td>
                        ) : null}
                        <td style={{ whiteSpace: "nowrap", fontSize: 12.5, color: "var(--slate)" }}>
                          {formatShortDate(item.created_at)}
                        </td>
                        <td style={{ textAlign: "right", whiteSpace: "nowrap" }}>
                          <div style={{ display: "inline-flex", gap: 6, alignItems: "center" }}>
                            <button
                              type="button"
                              className="btn btn-secondary btn-sm"
                              style={{ height: 28, fontSize: 11.5 }}
                              onClick={() => setPreviewItem(item)}
                            >
                              Preview
                            </button>
                            <button
                              type="button"
                              className="btn btn-secondary btn-sm"
                              style={{ height: 28, fontSize: 11.5 }}
                              onClick={() => void handleDownload(item)}
                              title={`Download ${item.filename}`}
                              aria-label={`Download ${item.filename}`}
                            >
                              <Icon name="download" size={13} />
                            </button>
                            {tab === "shared_by_me" ? (
                              <>
                                <button
                                  type="button"
                                  className="btn btn-secondary btn-sm"
                                  style={{ height: 28, fontSize: 11.5 }}
                                  onClick={() => startChangeVisibility(item)}
                                  title="Change sharing visibility"
                                >
                                  Visibility
                                </button>
                                <button
                                  type="button"
                                  className="btn btn-danger btn-sm"
                                  style={{ height: 28, fontSize: 11.5 }}
                                  disabled={busyId === item.id}
                                  onClick={() => void handleStopSharing(item)}
                                  title="Stop sharing this resource"
                                >
                                  Stop Sharing
                                </button>
                              </>
                            ) : null}
                          </div>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
