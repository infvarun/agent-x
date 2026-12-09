import { useEffect, useState } from "react";
import useSWR from "swr";
import { apiGet, apiRequest } from "../api";
import type { SessionFile, SharedResourceItem, ShareRecipientsPayload } from "../types";
import { Icon } from "./Icons";
import { Modal } from "./Modal";

export function ShareResourceModal({
  open,
  onClose,
  file,
  resourceType,
  onShared,
}: {
  open: boolean;
  onClose: () => void;
  file: SessionFile | null;
  resourceType?: "presentation" | "visualization" | "dashboard" | "html" | "file";
  onShared?: (item: SharedResourceItem) => void;
}) {
  const [title, setTitle] = useState("");
  const [visibility, setVisibility] = useState<"user" | "team" | "global">("team");
  const [targetUserId, setTargetUserId] = useState<number | "">("");
  const [targetTeamId, setTargetTeamId] = useState<number | "">("");
  const [userSearch, setUserSearch] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<{ ok: boolean; text: string } | null>(null);

  const { data: recipients } = useSWR<ShareRecipientsPayload>(
    open ? "/api/library/recipients" : null,
    apiGet,
  );

  useEffect(() => {
    if (!open || !file) return;
    setTitle(file.description?.trim() || file.filename);
    setNote("");
    setFeedback(null);
    setUserSearch("");
  }, [open, file]);

  useEffect(() => {
    if (!recipients) return;
    if (visibility === "team" && !targetTeamId && recipients.teams.length > 0) {
      setTargetTeamId(recipients.teams[0].id);
    }
    if (visibility === "user" && !targetUserId && recipients.users.length > 0) {
      setTargetUserId(recipients.users[0].id);
    }
  }, [recipients, visibility, targetTeamId, targetUserId]);

  const filteredUsers = (recipients?.users ?? []).filter((u) => {
    const q = userSearch.trim().toLowerCase();
    if (!q) return true;
    return (
      u.name.toLowerCase().includes(q) ||
      u.email.toLowerCase().includes(q) ||
      (u.network_id || "").toLowerCase().includes(q)
    );
  });

  async function submitShare() {
    if (!file) return;
    if (visibility === "user" && !targetUserId) {
      setFeedback({ ok: false, text: "Select a recipient user." });
      return;
    }
    if (visibility === "team" && !targetTeamId) {
      setFeedback({ ok: false, text: "Select a team to share with." });
      return;
    }
    setBusy(true);
    setFeedback(null);
    try {
      const created = await apiRequest<SharedResourceItem>("POST", "/api/library/share", {
        conversation_id: file.conversation_id,
        session_file_id: file.id,
        title: title.trim() || file.filename,
        resource_type: resourceType || "html",
        visibility,
        shared_with_user_id: visibility === "user" ? Number(targetUserId) : null,
        shared_with_team_id: visibility === "team" ? Number(targetTeamId) : null,
        note: note.trim(),
      });
      setFeedback({
        ok: true,
        text: `Shared "${created.title}" with ${created.shared_with_label}. It is now available in the Library.`,
      });
      onShared?.(created);
    } catch (err) {
      setFeedback({
        ok: false,
        text: err instanceof Error ? err.message : "Failed to share resource",
      });
    } finally {
      setBusy(false);
    }
  }

  if (!open) return null;

  return (
    <Modal
      onClose={onClose}
      title="Share to Library"
      subtitle={file ? `Share ${file.filename} with a colleague, your whole team, or globally across Optimus` : undefined}
    >
      <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
        {feedback ? (
          <div
            className={`pill ${feedback.ok ? "pill-success" : "pill-coral"}`}
            style={{ borderRadius: "var(--r-md)", padding: "9px 12px", fontSize: 12.5 }}
          >
            {feedback.text}
          </div>
        ) : null}

        <label className="field">
          Resource Title
          <input
            className="input"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="e.g. Q3 Checkout SLA Executive Deck"
          />
        </label>

        <div className="field">
          <span>Share Visibility</span>
          <div className="pill-tabs" style={{ marginBottom: 0 }}>
            <button
              type="button"
              className="pill-tab"
              aria-pressed={visibility === "team"}
              onClick={() => setVisibility("team")}
            >
              <Icon name="team" size={13} /> Whole Team
            </button>
            <button
              type="button"
              className="pill-tab"
              aria-pressed={visibility === "user"}
              onClick={() => setVisibility("user")}
            >
              <Icon name="chat" size={13} /> Specific User
            </button>
            <button
              type="button"
              className="pill-tab"
              aria-pressed={visibility === "global"}
              onClick={() => setVisibility("global")}
            >
              <Icon name="globe" size={13} /> Public (Global)
            </button>
          </div>
        </div>

        {visibility === "team" ? (
          <label className="field">
            Select Team
            <select
              className="select"
              value={targetTeamId}
              onChange={(e) => setTargetTeamId(e.target.value ? Number(e.target.value) : "")}
            >
              <option value="">Choose a team…</option>
              {(recipients?.teams ?? []).map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
            </select>
          </label>
        ) : null}

        {visibility === "user" ? (
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            <label className="field">
              Find Colleague
              <input
                className="input"
                value={userSearch}
                onChange={(e) => setUserSearch(e.target.value)}
                placeholder="Filter by name, email, or NTID…"
              />
            </label>
            <label className="field">
              Recipient
              <select
                className="select"
                value={targetUserId}
                onChange={(e) => setTargetUserId(e.target.value ? Number(e.target.value) : "")}
              >
                <option value="">Choose a colleague…</option>
                {filteredUsers.map((u) => (
                  <option key={u.id} value={u.id}>
                    {u.name} ({u.email})
                  </option>
                ))}
              </select>
            </label>
          </div>
        ) : null}

        {visibility === "global" ? (
          <div className="pill pill-pfizer" style={{ borderRadius: "var(--r-md)", padding: "8px 12px", fontSize: 12 }}>
            <Icon name="globe" size={13} /> Anyone in Optimus will be able to browse, preview, and download this resource under Library → Global.
          </div>
        ) : null}

        <label className="field">
          Optional Note
          <input
            className="input"
            value={note}
            onChange={(e) => setNote(e.target.value)}
            placeholder="Add brief context for recipients…"
          />
        </label>

        <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, marginTop: 4 }}>
          <button type="button" className="btn btn-secondary btn-sm" onClick={onClose}>
            Close
          </button>
          <button type="button" className="btn btn-primary btn-sm" disabled={busy || !file} onClick={() => void submitShare()}>
            <Icon name="share" size={13} /> {busy ? "Sharing…" : "Share Resource"}
          </button>
        </div>
      </div>
    </Modal>
  );
}
