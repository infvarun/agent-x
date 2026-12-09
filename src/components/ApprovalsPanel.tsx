import { useState } from "react";
import useSWR from "swr";
import { apiGet, apiRequest, formatRelativeTime } from "../api";
import type { ApprovalRequestItem, ApprovalsResponse } from "../types";
import { Icon } from "./Icons";

type StatusFilter = "pending" | "approved" | "rejected" | "all";
type TypeFilter = "all" | "team_create" | "team_join" | "app_onboard" | "agent_global";

const TYPE_META: Record<
  ApprovalRequestItem["request_type"],
  { label: string; pill: string; icon: "team" | "app" | "star" }
> = {
  team_create: { label: "Create Team", pill: "pill-pfizer", icon: "team" },
  team_join: { label: "Join Team", pill: "pill-teal", icon: "team" },
  app_onboard: { label: "Onboard App", pill: "pill-yellow", icon: "app" },
  agent_global: { label: "Global Agent", pill: "pill-pfizer", icon: "star" },
};

export function ApprovalsPanel({
  onDecision,
  compact = false,
}: {
  onDecision?: () => void;
  compact?: boolean;
}) {
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("pending");
  const [typeFilter, setTypeFilter] = useState<TypeFilter>("all");
  const [notes, setNotes] = useState<Record<number, string>>({});
  const [busyId, setBusyId] = useState<number | null>(null);
  const [feedback, setFeedback] = useState<{ ok: boolean; text: string } | null>(null);

  const { data: approvalsData, mutate, isLoading } = useSWR<ApprovalsResponse>(
    "/api/approvals?status=all",
    apiGet,
  );

  const items = approvalsData?.items ?? [];
  const pendingCount = items.filter((r) => r.status === "pending").length;
  const approvedCount = items.filter((r) => r.status === "approved").length;
  const rejectedCount = items.filter((r) => r.status === "rejected").length;

  const visible = items.filter((item) => {
    if (statusFilter !== "all" && item.status !== statusFilter) return false;
    if (typeFilter !== "all" && item.request_type !== typeFilter) return false;
    return true;
  });

  async function decide(item: ApprovalRequestItem, decision: "approve" | "reject") {
    setBusyId(item.id);
    setFeedback(null);
    try {
      await apiRequest("POST", `/api/approvals/${item.id}/decision`, {
        decision,
        note: (notes[item.id] ?? "").trim(),
      });
      await mutate();
      onDecision?.();
      setFeedback({
        ok: true,
        text: `${decision === "approve" ? "Approved" : "Rejected"} ${TYPE_META[item.request_type].label.toLowerCase()} request for "${item.target_label}".`,
      });
    } catch (err) {
      setFeedback({
        ok: false,
        text: err instanceof Error ? err.message : "Failed to process approval decision",
      });
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 10,
          flexWrap: "wrap",
        }}
      >
        <div className="pill-tabs" style={{ marginBottom: 0 }}>
          <button
            type="button"
            className="pill-tab"
            aria-pressed={statusFilter === "pending"}
            onClick={() => setStatusFilter("pending")}
          >
            Pending ({pendingCount})
          </button>
          <button
            type="button"
            className="pill-tab"
            aria-pressed={statusFilter === "approved"}
            onClick={() => setStatusFilter("approved")}
          >
            Approved ({approvedCount})
          </button>
          <button
            type="button"
            className="pill-tab"
            aria-pressed={statusFilter === "rejected"}
            onClick={() => setStatusFilter("rejected")}
          >
            Rejected ({rejectedCount})
          </button>
          <button
            type="button"
            className="pill-tab"
            aria-pressed={statusFilter === "all"}
            onClick={() => setStatusFilter("all")}
          >
            All ({items.length})
          </button>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
          {(["all", "team_create", "team_join", "app_onboard", "agent_global"] as TypeFilter[]).map((t) => (
            <button
              key={t}
              type="button"
              className="btn btn-secondary btn-sm"
              style={{
                height: 28,
                padding: "0 10px",
                fontSize: 11.5,
                borderColor: typeFilter === t ? "var(--pfizer)" : undefined,
                color: typeFilter === t ? "var(--pfizer)" : undefined,
                background: typeFilter === t ? "rgba(0, 0, 201, 0.06)" : undefined,
              }}
              onClick={() => setTypeFilter(t)}
            >
              {t === "all" ? "All Types" : TYPE_META[t].label}
            </button>
          ))}
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            style={{ height: 28, padding: "0 10px", fontSize: 11.5 }}
            onClick={() => void mutate()}
          >
            <Icon name="refresh" size={12} /> Refresh
          </button>
        </div>
      </div>

      {feedback ? (
        <div
          className={`pill ${feedback.ok ? "pill-success" : "pill-coral"}`}
          style={{ borderRadius: "var(--r-md)", padding: "8px 12px", whiteSpace: "normal" }}
        >
          {feedback.text}
        </div>
      ) : null}

      {isLoading ? (
        <div className="board-card" style={{ padding: 28, textAlign: "center", color: "var(--steel)" }}>
          Loading approval requests…
        </div>
      ) : visible.length === 0 ? (
        <div className="board-card" style={{ padding: compact ? 24 : 36, textAlign: "center" }}>
          <div style={{ display: "inline-flex", alignItems: "center", justifyContent: "center", width: 40, height: 40, borderRadius: "50%", background: "rgba(0, 168, 107, 0.1)", color: "#00875a", marginBottom: 10 }}>
            <Icon name="check" size={18} />
          </div>
          <h4 style={{ margin: "0 0 4px", fontSize: 15, color: "var(--ink-deep)" }}>
            {statusFilter === "pending" ? "All caught up" : "No matching requests"}
          </h4>
          <p style={{ margin: 0, fontSize: 13, color: "var(--steel)" }}>
            {statusFilter === "pending"
              ? "There are no pending Team or Application onboarding requests waiting for review."
              : "Switch status or request type filters to view historical decisions."}
          </p>
        </div>
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          {visible.map((req) => {
            const meta = TYPE_META[req.request_type];
            const isPending = req.status === "pending";
            const isBusy = busyId === req.id;
            return (
              <div
                key={req.id}
                className="board-card"
                style={{
                  padding: "14px 16px",
                  display: "flex",
                  flexDirection: "column",
                  gap: 10,
                  borderLeft: `3px solid ${
                    req.status === "pending"
                      ? "#d97706"
                      : req.status === "approved"
                        ? "#059669"
                        : "#dc2626"
                  }`,
                }}
              >
                <div
                  style={{
                    display: "flex",
                    alignItems: "flex-start",
                    justifyContent: "space-between",
                    gap: 12,
                    flexWrap: "wrap",
                  }}
                >
                  <div style={{ display: "flex", flexDirection: "column", gap: 4, minWidth: 0, flex: 1 }}>
                    <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                      <span className={`pill ${meta.pill}`} style={{ fontSize: 11 }}>
                        <Icon name={meta.icon} size={11} /> {meta.label}
                      </span>
                      <span
                        className={`pill ${
                          req.status === "pending"
                            ? "pill-yellow"
                            : req.status === "approved"
                              ? "pill-success"
                              : "pill-coral"
                        }`}
                        style={{ fontSize: 11, textTransform: "capitalize" }}
                      >
                        {req.status}
                      </span>
                      <span style={{ fontSize: 11.5, color: "var(--steel)" }}>
                        Submitted {formatRelativeTime(req.created_at)}
                      </span>
                    </div>
                    <strong style={{ fontSize: 14.5, color: "var(--ink-deep)" }}>{req.target_label}</strong>
                    {req.requester ? (
                      <div style={{ fontSize: 12.5, color: "var(--slate)", display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                        <span>
                          Requested by <strong>{req.requester.name}</strong>
                        </span>
                        {req.requester.network_id ? (
                          <span className="mono" style={{ fontSize: 11.5, color: "var(--steel)" }}>
                            {req.requester.network_id}
                          </span>
                        ) : null}
                        <span style={{ color: "var(--steel)" }}>{req.requester.email}</span>
                      </div>
                    ) : null}
                    {req.note ? (
                      <p style={{ margin: "2px 0 0", fontSize: 12.5, color: "var(--steel)" }}>
                        {req.note}
                      </p>
                    ) : null}
                  </div>

                  {!isPending && req.decided_by ? (
                    <div style={{ textAlign: "right", fontSize: 12, color: "var(--steel)" }}>
                      <div>
                        {req.status === "approved" ? "Approved" : "Rejected"} by{" "}
                        <strong style={{ color: "var(--ink-deep)" }}>{req.decided_by.name}</strong>
                      </div>
                      {req.decided_at ? <div>{formatRelativeTime(req.decided_at)}</div> : null}
                      {req.decision_note ? (
                        <div style={{ marginTop: 2, fontStyle: "italic", color: "var(--slate)" }}>
                          “{req.decision_note}”
                        </div>
                      ) : null}
                    </div>
                  ) : null}
                </div>

                {isPending ? (
                  <div
                    style={{
                      display: "flex",
                      alignItems: "center",
                      gap: 8,
                      flexWrap: "wrap",
                      paddingTop: 6,
                      borderTop: "1px solid var(--hairline)",
                    }}
                  >
                    <input
                      className="input"
                      style={{ flex: 1, minWidth: 200, height: 32, fontSize: 12.5 }}
                      value={notes[req.id] ?? ""}
                      onChange={(e) => setNotes((prev) => ({ ...prev, [req.id]: e.target.value }))}
                      placeholder="Optional approval or rejection note…"
                      disabled={isBusy}
                    />
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      style={{ height: 32, color: "#b91c1c", borderColor: "rgba(185, 28, 28, 0.25)" }}
                      disabled={isBusy}
                      onClick={() => void decide(req, "reject")}
                    >
                      <Icon name="close" size={13} /> Reject
                    </button>
                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      style={{ height: 32 }}
                      disabled={isBusy}
                      onClick={() => void decide(req, "approve")}
                    >
                      <Icon name="check" size={13} /> {isBusy ? "Processing…" : "Approve"}
                    </button>
                  </div>
                ) : null}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
