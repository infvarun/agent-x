import { useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { getToken } from "../api";
import type { BrowserFrameData, SessionFile } from "../types";
import { Icon } from "./Icons";
import { ShareResourceModal } from "./ShareResourceModal";

type PaneTab = "live" | "source";

const SCRATCH_HTML_RE = /(?:^|\/)(?:renderer-check|check-|test-|debug-|tmp-)|(?:-check|-test|-debug|-tmp)\.html?$/i;

function isScratchHtml(filename: string): boolean {
  return SCRATCH_HTML_RE.test(filename || "");
}

function fileTimestamp(sf: SessionFile): number {
  const t = Date.parse(sf.updated_at || sf.created_at || "");
  return Number.isFinite(t) ? t : 0;
}

export function HtmlPreviewPane({
  htmlFiles,
  browserFrames,
  activeFileId,
  refreshKey = 0,
  onSelectFile,
  onClose,
}: {
  htmlFiles: SessionFile[];
  browserFrames: BrowserFrameData[];
  activeFileId: number | null;
  refreshKey?: number;
  onSelectFile: (id: number) => void;
  onClose: () => void;
}) {
  const [tab, setTab] = useState<PaneTab>("live");
  const [fullscreen, setFullscreen] = useState(false);
  const [htmlSource, setHtmlSource] = useState<string>("");
  const [loading, setLoading] = useState(false);
  const [loadErr, setLoadErr] = useState("");
  const [copied, setCopied] = useState(false);
  const [reloadNonce, setReloadNonce] = useState(0);
  const [shareOpen, setShareOpen] = useState(false);

  // Order files so the final deliverable copy is always first (and selected by default),
  // while scratch/check HTML files stay accessible in the dropdown below it.
  const orderedFiles = useMemo(() => {
    const byName = new Map<string, SessionFile>();
    for (const sf of htmlFiles) {
      const key = sf.filename.toLowerCase();
      const prev = byName.get(key);
      if (!prev || fileTimestamp(sf) > fileTimestamp(prev) || (fileTimestamp(sf) === fileTimestamp(prev) && sf.id > prev.id)) {
        byName.set(key, sf);
      }
    }
    return Array.from(byName.values()).sort((a, b) => {
      const aScratch = isScratchHtml(a.filename) ? 1 : 0;
      const bScratch = isScratchHtml(b.filename) ? 1 : 0;
      if (aScratch !== bScratch) return aScratch - bScratch;
      const dt = fileTimestamp(b) - fileTimestamp(a);
      if (dt !== 0) return dt;
      return b.id - a.id;
    });
  }, [htmlFiles]);

  const finalCopyId = orderedFiles[0]?.id ?? null;
  const activeFile =
    (activeFileId ? orderedFiles.find((f) => f.id === activeFileId) : null) ??
    orderedFiles[0] ??
    null;

  const latestFrame = browserFrames[browserFrames.length - 1] ?? null;
  const hasVerification = Boolean(latestFrame);
  const consoleErrCount = latestFrame?.console_errors?.length ?? 0;
  const failedReqCount = latestFrame?.failed_requests?.length ?? 0;
  const visualAudit = latestFrame?.visual_audit;
  const visionCritique = visualAudit?.vision_critique ?? null;
  const visualIssueCount = visualAudit?.issue_count ?? 0;
  const verifiedClean =
    hasVerification &&
    consoleErrCount === 0 &&
    failedReqCount === 0 &&
    (visualAudit ? visualAudit.passed : true);

  useEffect(() => {
    if (!fullscreen) return;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setFullscreen(false);
    };
    const onMsg = (e: MessageEvent) => {
      if (e.data && typeof e.data === "object" && (e.data as { type?: string }).type === "optimus-exit-fullscreen") {
        setFullscreen(false);
      }
    };
    window.addEventListener("keydown", onKey);
    window.addEventListener("message", onMsg);
    return () => {
      document.body.style.overflow = prevOverflow;
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("message", onMsg);
    };
  }, [fullscreen]);

  useEffect(() => {
    if (!activeFile) {
      setHtmlSource("");
      return;
    }
    let cancelled = false;
    setLoading(true);
    setLoadErr("");
    const token = getToken();
    const sep = activeFile.preview_url.includes("?") ? "&" : "?";
    fetch(`${activeFile.preview_url}${sep}_v=${refreshKey}-${reloadNonce}`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
      cache: "no-store",
    })
      .then((res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return res.text();
      })
      .then((text) => {
        if (!cancelled) setHtmlSource(text);
      })
      .catch((err) => {
        if (!cancelled) setLoadErr(err instanceof Error ? err.message : "Could not load HTML preview");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [activeFile?.id, activeFile?.preview_url, activeFile?.updated_at, refreshKey, reloadNonce]);

  async function handleDownload() {
    if (!activeFile) return;
    const token = getToken();
    const res = await fetch(activeFile.download_url, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!res.ok) return;
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = activeFile.filename;
    a.click();
    URL.revokeObjectURL(url);
  }

  async function handleCopySource() {
    if (!htmlSource) return;
    try {
      await navigator.clipboard.writeText(htmlSource);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      // ignore clipboard errors
    }
  }

  if (!activeFile) return null;

  const paneContent = (
    <section
      className={`html-preview-pane${fullscreen ? " is-fullscreen" : ""}`}
      aria-label="Interactive HTML Preview Canvas"
    >
      <div className="html-preview-bar">
        <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0, flex: 1 }}>
          <span className="tile-icon" style={{ width: 28, height: 28, flexShrink: 0 }}>
            <Icon name="layout" size={14} />
          </span>
          {orderedFiles.length > 1 ? (
            <label
              className="model-pill-select html-file-select"
              title={`Previewing ${activeFile.filename} (${orderedFiles.length} HTML files in session)`}
            >
              <span className="pill-select-value">{activeFile.filename}</span>
              <span className="html-file-count">{orderedFiles.length}</span>
              <Icon name="chevron" size={11} className="pill-select-caret" />
              <select
                value={activeFile.id}
                onChange={(e) => onSelectFile(Number(e.target.value))}
                aria-label="Select generated HTML file"
              >
                {orderedFiles.map((f) => (
                  <option key={f.id} value={f.id}>
                    {f.filename}
                    {f.id === finalCopyId ? " (Final)" : ""}
                  </option>
                ))}
              </select>
            </label>
          ) : (
            <span className="html-file-single" title={activeFile.filename}>
              {activeFile.filename}
            </span>
          )}
          {hasVerification ? (
            <span
              className={`pill ${verifiedClean ? "pill-success" : "pill-yellow"}`}
              style={{ fontSize: 10.5, padding: "2px 8px", flexShrink: 0 }}
              title={
                verifiedClean
                  ? `Verified (${visualAudit?.slides_checked ?? 1} view(s) checked · 0 console & 0 visual issues${visionCritique ? ` · Vision QA ${visionCritique.score}/10` : ""})`
                  : `${consoleErrCount} console error(s), ${visualIssueCount} visual issue(s) detected${visionCritique ? ` · Vision QA ${visionCritique.score}/10` : ""}`
              }
            >
              <Icon name={verifiedClean ? "check" : "alert"} size={11} />{" "}
              {verifiedClean
                ? visionCritique
                  ? `Verified · ${visionCritique.score}/10`
                  : "Verified"
                : visionCritique
                  ? `Needs Fix · ${visionCritique.score}/10`
                  : "Needs Check"}
            </span>
          ) : null}
        </div>

        <div style={{ display: "inline-flex", alignItems: "center", gap: 6, flexShrink: 0 }}>
          <div className="pill-tabs" style={{ marginBottom: 0 }}>
            <button
              type="button"
              className="pill-tab"
              aria-pressed={tab === "live"}
              onClick={() => setTab("live")}
              style={{ height: 26, padding: "0 9px", fontSize: 11 }}
            >
              Live Preview
            </button>
            <button
              type="button"
              className="pill-tab"
              aria-pressed={tab === "source"}
              onClick={() => setTab("source")}
              style={{ height: 26, padding: "0 9px", fontSize: 11 }}
            >
              HTML Source
            </button>
          </div>

          <button
            type="button"
            className="btn-icon"
            style={{ width: 28, height: 28 }}
            title="Reload preview"
            aria-label="Reload preview"
            onClick={() => setReloadNonce((n) => n + 1)}
          >
            <Icon name="refresh" size={13} />
          </button>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            style={{ height: 28, padding: "0 10px", fontSize: 11.5 }}
            onClick={() => setShareOpen(true)}
            title="Share with a teammate, whole team, or globally in Library"
          >
            <Icon name="share" size={12} /> Share
          </button>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            style={{ height: 28, padding: "0 10px", fontSize: 11.5 }}
            onClick={() => void handleDownload()}
            title="Download standalone single-file HTML dashboard"
          >
            <Icon name="download" size={12} /> Download .html
          </button>
          {fullscreen ? (
            <button
              type="button"
              className="btn btn-primary btn-sm preview-exit-fs-btn"
              title="Exit fullscreen (Esc)"
              aria-label="Exit fullscreen"
              onClick={() => setFullscreen(false)}
            >
              <Icon name="close" size={13} />
              <span>Exit Fullscreen</span>
              <kbd className="preview-kbd">Esc</kbd>
            </button>
          ) : (
            <button
              type="button"
              className="btn-icon"
              style={{ width: 28, height: 28 }}
              title="Fullscreen preview"
              aria-label="Fullscreen preview"
              onClick={() => setFullscreen(true)}
            >
              <Icon name="maximize" size={13} />
            </button>
          )}
          {!fullscreen ? (
            <button
              type="button"
              className="btn-icon"
              style={{ width: 28, height: 28 }}
              title="Hide preview pane"
              aria-label="Hide preview pane"
              onClick={onClose}
            >
              <Icon name="close" size={13} />
            </button>
          ) : null}
        </div>
      </div>

      <div className="html-preview-stage">
        {loading && !htmlSource ? (
          <div style={{ display: "flex", alignItems: "center", justifyContent: "center", height: "100%", gap: 10, color: "var(--steel)" }}>
            <Icon name="loader" size={18} className="spin" /> Rendering interactive dashboard…
          </div>
        ) : loadErr ? (
          <div style={{ padding: 24 }}>
            <div className="pill pill-coral" style={{ borderRadius: "var(--r-md)", padding: "10px 14px" }}>
              <Icon name="alert" size={15} /> {loadErr}
            </div>
          </div>
        ) : tab === "live" ? (
          <iframe
            key={`${activeFile.id}-${reloadNonce}-${refreshKey}`}
            className="html-preview-iframe"
            title={`Live preview of ${activeFile.filename}`}
            sandbox="allow-scripts allow-forms"
            srcDoc={htmlSource}
          />
        ) : (
          <div style={{ display: "flex", flexDirection: "column", height: "100%" }}>
            <div
              style={{
                padding: "8px 14px",
                borderBottom: "1px solid var(--hairline)",
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                background: "var(--surface-soft)",
              }}
            >
              <span className="mono" style={{ fontSize: 11.5, color: "var(--steel)" }}>
                {activeFile.filename} · {(htmlSource.length / 1024).toFixed(1)} KB
              </span>
              <button type="button" className="btn btn-secondary btn-sm" style={{ height: 26, fontSize: 11 }} onClick={() => void handleCopySource()}>
                <Icon name={copied ? "check" : "copy"} size={12} /> {copied ? "Copied" : "Copy HTML"}
              </button>
            </div>
            <pre
              className="mono"
              style={{
                flex: 1,
                margin: 0,
                padding: 16,
                overflow: "auto",
                fontSize: 12,
                lineHeight: 1.5,
                color: "var(--ink-deep)",
                background: "#fafbfe",
              }}
            >
              {htmlSource}
            </pre>
          </div>
        )}
      </div>
    </section>
  );

  if (fullscreen && typeof document !== "undefined") {
    return (
      <>
        {createPortal(paneContent, document.body)}
        <ShareResourceModal open={shareOpen} onClose={() => setShareOpen(false)} file={activeFile} />
      </>
    );
  }
  return (
    <>
      {paneContent}
      <ShareResourceModal open={shareOpen} onClose={() => setShareOpen(false)} file={activeFile} />
    </>
  );
}
