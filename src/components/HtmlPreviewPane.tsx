import { useEffect, useState } from "react";
import { getToken } from "../api";
import type { BrowserFrameData, SessionFile } from "../types";
import { Icon } from "./Icons";

type PaneTab = "live" | "verified" | "source";

function AuthenticatedScreenshot({ file }: { file: SessionFile }) {
  const [blobUrl, setBlobUrl] = useState<string | null>(null);
  const [err, setErr] = useState("");

  useEffect(() => {
    let active = true;
    let created: string | null = null;
    const token = getToken();
    fetch(file.preview_url, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    })
      .then((res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return res.blob();
      })
      .then((blob) => {
        if (!active) return;
        created = URL.createObjectURL(blob);
        setBlobUrl(created);
      })
      .catch((e) => {
        if (active) setErr(e instanceof Error ? e.message : "Failed to load screenshot");
      });
    return () => {
      active = false;
      if (created) URL.revokeObjectURL(created);
    };
  }, [file.id, file.preview_url, file.updated_at]);

  if (err) {
    return <p style={{ color: "var(--coral)", fontSize: 12.5 }}>Could not load verification screenshot: {err}</p>;
  }
  if (!blobUrl) {
    return (
      <div style={{ display: "flex", alignItems: "center", gap: 8, padding: 20, color: "var(--steel)", fontSize: 13 }}>
        <Icon name="loader" size={15} className="spin" /> Loading verification capture…
      </div>
    );
  }
  return (
    <img
      src={blobUrl}
      alt={file.filename}
      style={{
        width: "100%",
        height: "auto",
        borderRadius: "var(--r-lg)",
        border: "1px solid var(--hairline)",
        boxShadow: "0 10px 28px -12px rgba(5, 0, 56, 0.16)",
        display: "block",
      }}
    />
  );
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

  const activeFile =
    (activeFileId ? htmlFiles.find((f) => f.id === activeFileId) : null) ??
    htmlFiles[htmlFiles.length - 1] ??
    null;

  const latestFrame = browserFrames[browserFrames.length - 1] ?? null;
  const hasVerification = Boolean(latestFrame);
  const verifiedClean = hasVerification && (latestFrame?.console_errors?.length ?? 0) === 0;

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

  return (
    <section
      className={`html-preview-pane${fullscreen ? " is-fullscreen" : ""}`}
      aria-label="Interactive HTML Preview Canvas"
    >
      <div className="html-preview-bar">
        <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0, flex: 1 }}>
          <span className="tile-icon" style={{ width: 28, height: 28, flexShrink: 0 }}>
            <Icon name="layout" size={14} />
          </span>
          <div style={{ display: "flex", alignItems: "center", gap: 6, minWidth: 0, overflowX: "auto" }}>
            {htmlFiles.map((f) => {
              const isSelected = f.id === activeFile.id;
              return (
                <button
                  key={f.id}
                  type="button"
                  className="pill-tab"
                  aria-pressed={isSelected}
                  onClick={() => onSelectFile(f.id)}
                  style={{ height: 26, padding: "0 10px", fontSize: 11.5, whiteSpace: "nowrap" }}
                >
                  {f.filename}
                </button>
              );
            })}
          </div>
          {hasVerification ? (
            <span
              className={`pill ${verifiedClean ? "pill-success" : "pill-yellow"}`}
              style={{ fontSize: 10.5, padding: "2px 8px", flexShrink: 0 }}
              title={
                verifiedClean
                  ? "Verified in isolated preview with 0 console errors"
                  : `${latestFrame?.console_errors?.length ?? 0} console error(s) detected`
              }
            >
              <Icon name={verifiedClean ? "check" : "alert"} size={11} />{" "}
              {verifiedClean ? "Verified" : "Needs Check"}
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
            {hasVerification ? (
              <button
                type="button"
                className="pill-tab"
                aria-pressed={tab === "verified"}
                onClick={() => setTab("verified")}
                style={{ height: 26, padding: "0 9px", fontSize: 11 }}
              >
                Visual Check ({browserFrames.length})
              </button>
            ) : null}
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
            onClick={() => void handleDownload()}
            title="Download standalone single-file HTML dashboard"
          >
            <Icon name="download" size={12} /> Download .html
          </button>
          <button
            type="button"
            className="btn-icon"
            style={{ width: 28, height: 28 }}
            title={fullscreen ? "Exit fullscreen" : "Fullscreen preview"}
            aria-label={fullscreen ? "Exit fullscreen" : "Fullscreen preview"}
            onClick={() => setFullscreen((v) => !v)}
          >
            <Icon name={fullscreen ? "close" : "maximize"} size={13} />
          </button>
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
        ) : tab === "verified" && latestFrame ? (
          <div style={{ padding: 20, overflowY: "auto", height: "100%", display: "flex", flexDirection: "column", gap: 14 }}>
            <div
              className="board-card"
              style={{
                padding: "12px 14px",
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                gap: 10,
                flexWrap: "wrap",
              }}
            >
              <div>
                <strong style={{ fontSize: 13.5, color: "var(--ink-deep)" }}>
                  Automated Visual Verification ({browserFrames.length} capture{browserFrames.length === 1 ? "" : "s"})
                </strong>
                <div style={{ fontSize: 12, color: "var(--steel)", marginTop: 2 }}>
                  Local-only isolated sandbox (external &amp; intranet network blocked) · {latestFrame.label}
                </div>
              </div>
              <span className={`pill ${verifiedClean ? "pill-success" : "pill-coral"}`}>
                {verifiedClean
                  ? "0 console errors"
                  : `${latestFrame.console_errors.length} console error(s)`}
              </span>
            </div>
            {latestFrame.console_errors.length > 0 ? (
              <div className="pill pill-coral" style={{ borderRadius: "var(--r-md)", padding: "8px 12px", whiteSpace: "pre-wrap" }}>
                {latestFrame.console_errors.join("\n")}
              </div>
            ) : null}
            {browserFrames.map((fr) => (
              <div key={`${fr.step}-${fr.file.id}`} style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                <div style={{ fontSize: 12, fontWeight: 600, color: "var(--slate)" }}>
                  Step {fr.step}: {fr.label}
                </div>
                <AuthenticatedScreenshot file={fr.file} />
              </div>
            ))}
          </div>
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
}
