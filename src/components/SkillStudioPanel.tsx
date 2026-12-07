import { lazy, Suspense, useEffect, useMemo, useRef, useState } from "react";
import useSWR from "swr";
import { apiGet, apiRequest, apiUploadForm, downloadAuthenticatedFile, formatBytes } from "../api";
import type {
  AgentDefinition,
  ModelOption,
  SkillFileItem,
  SkillPackageDetail,
  SkillPackageSummary,
} from "../types";
import { Icon } from "./Icons";

const MarkdownBody = lazy(() => import("./MarkdownBody"));

type StudioMode = "browser" | "generator";

function splitYamlFrontmatter(md: string): { frontmatter: string | null; body: string } {
  const m = md.match(/^---\r?\n([\s\S]*?)\r?\n---\r?\n?([\s\S]*)$/);
  if (!m) return { frontmatter: null, body: md };
  return { frontmatter: m[1].trim(), body: m[2] };
}

function fileKindTag(filename: string): { label: string; cls: string } {
  const lower = filename.toLowerCase();
  if (lower.endsWith(".pdf")) return { label: "PDF SOP", cls: "pill-coral" };
  if (/\.(py|sh|bash|ps1|sql|dql|js|ts|tsx|java|go|yaml|yml|json)$/.test(lower)) {
    return { label: "Code / Script", cls: "pill-pfizer" };
  }
  return { label: "Document", cls: "pill-teal" };
}

function slugPreview(name: string): string {
  return (
    name
      .trim()
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "")
      .slice(0, 64) || "my-skill-package"
  );
}

function groupFilesByFolder(files: SkillFileItem[]): { folder: string; items: SkillFileItem[] }[] {
  const map = new Map<string, SkillFileItem[]>();
  for (const f of files) {
    const idx = f.path.lastIndexOf("/");
    const folder = idx === -1 ? "/" : `${f.path.slice(0, idx)}/`;
    const list = map.get(folder) ?? [];
    list.push(f);
    map.set(folder, list);
  }
  const order = [
    "/",
    "prompts/",
    "skills/",
    "references/",
    "agents/",
    "evals/",
    "eval-viewer/",
    "scripts/",
    "assets/",
    "examples/",
    "upstream/",
  ];
  const entries = Array.from(map.entries()).map(([folder, items]) => ({
    folder,
    items: items.sort((a, b) => a.path.localeCompare(b.path)),
  }));
  entries.sort((a, b) => {
    const ia = order.indexOf(a.folder);
    const ib = order.indexOf(b.folder);
    if (ia !== -1 && ib !== -1) return ia - ib;
    if (ia !== -1) return -1;
    if (ib !== -1) return 1;
    return a.folder.localeCompare(b.folder);
  });
  return entries;
}

export function SkillStudioPanel({
  models,
  agents,
  onSkillsChanged,
}: {
  models: ModelOption[];
  agents: AgentDefinition[];
  onSkillsChanged?: () => void;
}) {
  const [studioMode, setStudioMode] = useState<StudioMode>("browser");
  const [search, setSearch] = useState("");
  const [scopeFilter, setScopeFilter] = useState<"all" | "global" | "team" | "app">("all");
  const [selectedSkillId, setSelectedSkillId] = useState<number | null>(null);
  const [selectedPath, setSelectedPath] = useState<string>("SKILL.md");
  const [editorMode, setEditorMode] = useState<"edit" | "preview">("edit");
  const [draftContent, setDraftContent] = useState("");
  const [newFileOpen, setNewFileOpen] = useState(false);
  const [newFilePath, setNewFilePath] = useState("references/");
  const [metaOpen, setMetaOpen] = useState(false);
  const [validationOpen, setValidationOpen] = useState(false);
  const [optimizing, setOptimizing] = useState(false);

  // Metadata edit fields
  const [metaDisplayName, setMetaDisplayName] = useState("");
  const [metaDescription, setMetaDescription] = useState("");
  const [metaScope, setMetaScope] = useState("global");
  const [metaEnabled, setMetaEnabled] = useState(true);
  const [metaAgents, setMetaAgents] = useState<string[]>([]);

  // Generator form fields
  const [genName, setGenName] = useState("");
  const [genDescription, setGenDescription] = useState("");
  const [genScope, setGenScope] = useState<"global" | "team" | "app">("global");
  const [genLicense, setGenLicense] = useState("Pfizer Internal");
  const [genAgents, setGenAgents] = useState<string[]>(["prime"]);
  const [genInstructions, setGenInstructions] = useState("");
  const [genFiles, setGenFiles] = useState<File[]>([]);
  const [genUseAi, setGenUseAi] = useState(true);
  const [genModel, setGenModel] = useState("");
  const [generating, setGenerating] = useState(false);

  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ ok: boolean; text: string } | null>(null);
  const zipInputRef = useRef<HTMLInputElement>(null);
  const srcInputRef = useRef<HTMLInputElement>(null);

  const { data: skills, mutate: refreshSkills } = useSWR<SkillPackageSummary[]>(
    "/api/skills?include_disabled=true",
    apiGet,
  );
  const filteredSkills = useMemo(() => {
    const q = search.trim().toLowerCase();
    return (skills ?? []).filter((s) => {
      if (scopeFilter !== "all" && s.scope !== scopeFilter) return false;
      if (!q) return true;
      return `${s.display_name} ${s.slug} ${s.description} ${s.source_summary}`.toLowerCase().includes(q);
    });
  }, [skills, search, scopeFilter]);

  const effectiveSkillId =
    selectedSkillId && (skills ?? []).some((s) => s.id === selectedSkillId)
      ? selectedSkillId
      : filteredSkills[0]?.id ?? skills?.[0]?.id ?? null;

  const { data: detail, mutate: refreshDetail } = useSWR<SkillPackageDetail>(
    studioMode === "browser" && effectiveSkillId ? `/api/skills/${effectiveSkillId}` : null,
    apiGet,
  );

  // Sync active file content & metadata when switching skills or files
  const activeFile = useMemo(
    () =>
      detail?.files.find((f) => f.path === selectedPath) ??
      detail?.files.find((f) => f.path === "SKILL.md") ??
      detail?.files[0] ??
      null,
    [detail, selectedPath],
  );

  useEffect(() => {
    if (activeFile) {
      setSelectedPath(activeFile.path);
      setDraftContent(activeFile.content);
    }
  }, [activeFile?.id, activeFile?.path, activeFile?.updated_at]);

  useEffect(() => {
    if (detail) {
      setMetaDisplayName(detail.display_name);
      setMetaDescription(detail.description);
      setMetaScope(detail.scope || "global");
      setMetaEnabled(detail.enabled);
      setMetaAgents(detail.target_agents ?? []);
    }
  }, [detail?.id, detail?.updated_at]);

  const isDirty = Boolean(activeFile && draftContent !== activeFile.content);
  const folderGroups = useMemo(() => groupFilesByFolder(detail?.files ?? []), [detail?.files]);

  function toggleListVal(list: string[], val: string, setter: (next: string[]) => void) {
    setter(list.includes(val) ? list.filter((x) => x !== val) : [...list, val]);
  }

  async function handleSaveFile() {
    if (!detail || !activeFile) return;
    setBusy(true);
    setNotice(null);
    try {
      const updated = await apiRequest<SkillPackageDetail>("PUT", `/api/skills/${detail.id}/file`, {
        path: activeFile.path,
        content: draftContent,
      });
      await Promise.all([refreshDetail(updated, false), refreshSkills()]);
      onSkillsChanged?.();
      setNotice({ ok: true, text: `Saved ${detail.slug}/${activeFile.path}.` });
    } catch (err) {
      setNotice({ ok: false, text: err instanceof Error ? err.message : "Failed to save file" });
    } finally {
      setBusy(false);
    }
  }

  async function handleCreateFile() {
    if (!detail) return;
    const clean = newFilePath.trim().replace(/^\/+/, "");
    if (!clean || clean.endsWith("/")) {
      setNotice({ ok: false, text: "Enter a file path such as references/runbook.md or scripts/check.py." });
      return;
    }
    setBusy(true);
    setNotice(null);
    try {
      const starter = clean.endsWith(".md")
        ? `# ${clean.split("/").pop()?.replace(/\.md$/i, "")}\n\nAdd structured guidelines or reference notes here.\n`
        : `# ${clean}\n`;
      const updated = await apiRequest<SkillPackageDetail>("PUT", `/api/skills/${detail.id}/file`, {
        path: clean,
        content: starter,
      });
      await Promise.all([refreshDetail(updated, false), refreshSkills()]);
      setSelectedPath(clean);
      setDraftContent(starter);
      setEditorMode("edit");
      setNewFileOpen(false);
      setNewFilePath("references/");
      setNotice({ ok: true, text: `Created ${clean}.` });
    } catch (err) {
      setNotice({ ok: false, text: err instanceof Error ? err.message : "Failed to create file" });
    } finally {
      setBusy(false);
    }
  }

  async function handleDeleteFile(path: string) {
    if (!detail || path === "SKILL.md") return;
    setBusy(true);
    setNotice(null);
    try {
      const updated = await apiRequest<SkillPackageDetail>(
        "DELETE",
        `/api/skills/${detail.id}/file?path=${encodeURIComponent(path)}`,
      );
      await Promise.all([refreshDetail(updated, false), refreshSkills()]);
      setSelectedPath("SKILL.md");
      setNotice({ ok: true, text: `Removed ${path} from ${detail.display_name}.` });
    } catch (err) {
      setNotice({ ok: false, text: err instanceof Error ? err.message : "Failed to delete file" });
    } finally {
      setBusy(false);
    }
  }

  async function handleSaveMeta() {
    if (!detail) return;
    setBusy(true);
    setNotice(null);
    try {
      const updated = await apiRequest<SkillPackageDetail>("PATCH", `/api/skills/${detail.id}`, {
        display_name: metaDisplayName.trim() || detail.display_name,
        description: metaDescription.trim(),
        scope: metaScope,
        enabled: metaEnabled,
        target_agents: metaAgents,
      });
      await Promise.all([refreshDetail(updated, false), refreshSkills()]);
      onSkillsChanged?.();
      setNotice({ ok: true, text: `Updated skill metadata for "${updated.display_name}".` });
    } catch (err) {
      setNotice({ ok: false, text: err instanceof Error ? err.message : "Failed to update metadata" });
    } finally {
      setBusy(false);
    }
  }

  async function handleDeleteSkill() {
    if (!detail) return;
    setBusy(true);
    setNotice(null);
    try {
      const name = detail.display_name;
      await apiRequest("DELETE", `/api/skills/${detail.id}`);
      const next = await refreshSkills();
      onSkillsChanged?.();
      setSelectedSkillId(next?.[0]?.id ?? null);
      setSelectedPath("SKILL.md");
      setNotice({ ok: true, text: `Deleted skill package "${name}".` });
    } catch (err) {
      setNotice({ ok: false, text: err instanceof Error ? err.message : "Failed to delete skill package" });
    } finally {
      setBusy(false);
    }
  }

  async function handleOptimizeDescription() {
    if (!detail) return;
    setOptimizing(true);
    setNotice(null);
    try {
      const res = await apiRequest<{
        suggested_description: string;
        rationale: string;
        trigger_evals: Array<{ query: string; should_trigger: boolean }>;
        used_ai: boolean;
        skill?: SkillPackageDetail | null;
      }>("POST", `/api/skills/${detail.id}/optimize-description`, {
        apply: true,
        model: genModel || undefined,
      });
      await Promise.all([refreshSkills(), refreshDetail(res.skill ?? undefined, { revalidate: !res.skill })]);
      onSkillsChanged?.();
      setNotice({
        ok: true,
        text: `Optimized trigger description for "${detail.display_name}" and saved ${res.trigger_evals.length} trigger evals to evals/trigger-evals.json.`,
      });
    } catch (err) {
      setNotice({ ok: false, text: err instanceof Error ? err.message : "Failed to optimize trigger description" });
    } finally {
      setOptimizing(false);
    }
  }

  async function handleImportZip(file: File | undefined) {
    if (!file) return;
    setBusy(true);
    setNotice(null);
    try {
      const fd = new FormData();
      fd.append("file", file);
      fd.append("scope", "global");
      fd.append("target_agents", "prime");
      const imported = await apiUploadForm<SkillPackageDetail>("/api/skills/import-zip", fd);
      await refreshSkills();
      onSkillsChanged?.();
      setSelectedSkillId(imported.id);
      setSelectedPath("SKILL.md");
      setStudioMode("browser");
      setNotice({
        ok: true,
        text: `Imported "${imported.display_name}" (${imported.file_count} files) from ${file.name}.`,
      });
    } catch (err) {
      setNotice({ ok: false, text: err instanceof Error ? err.message : "Failed to import skill ZIP" });
    } finally {
      setBusy(false);
      if (zipInputRef.current) zipInputRef.current.value = "";
    }
  }

  async function handleGenerateSkill() {
    if (!genName.trim()) {
      setNotice({ ok: false, text: "Please enter a Skill Name." });
      return;
    }
    if (!genInstructions.trim() && genFiles.length === 0) {
      setNotice({ ok: false, text: "Upload at least one PDF SOP / code file or enter raw instructions." });
      return;
    }
    setGenerating(true);
    setNotice(null);
    try {
      const fd = new FormData();
      fd.append("name", genName.trim());
      fd.append("description", genDescription.trim());
      fd.append("raw_instructions", genInstructions);
      fd.append("scope", genScope);
      fd.append("license", genLicense.trim() || "Pfizer Internal");
      fd.append("target_agents", JSON.stringify(genAgents.length ? genAgents : ["prime"]));
      fd.append("use_ai", genUseAi ? "true" : "false");
      if (genModel) fd.append("model", genModel);
      for (const f of genFiles) {
        fd.append("files", f, f.name);
      }

      const created = await apiUploadForm<SkillPackageDetail>("/api/skills/generate", fd);
      await refreshSkills();
      onSkillsChanged?.();
      setSelectedSkillId(created.id);
      setSelectedPath("SKILL.md");
      setEditorMode("edit");
      setStudioMode("browser");
      // Reset generator inputs cleanly
      setGenName("");
      setGenDescription("");
      setGenInstructions("");
      setGenFiles([]);
      setNotice({
        ok: true,
        text: `Generated standard Skill Package "${created.display_name}" (${created.file_count} files: SKILL.md, references/, examples/, evals/evals.json, upstream/SHA256SUMS).`,
      });
    } catch (err) {
      setNotice({ ok: false, text: err instanceof Error ? err.message : "Skill generation failed" });
    } finally {
      setGenerating(false);
    }
  }

  const agentRoster = agents.length
    ? agents
    : [
        { slug: "prime", name: "Prime" },
        { slug: "itsm", name: "ITSM Agent" },
        { slug: "analyzer", name: "Analyzer Agent" },
        { slug: "data-analyst", name: "Data Analyst" },
        { slug: "configuration", name: "Configuration Agent" },
        { slug: "formatting", name: "Formatting Agent" },
        { slug: "browser", name: "Browser Agent" },
      ];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      {/* Top Studio Header Bar */}
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10, flexWrap: "wrap" }}>
        <div className="mode-toggle" role="group" aria-label="Skill studio mode">
          <button
            type="button"
            aria-pressed={studioMode === "browser"}
            onClick={() => setStudioMode("browser")}
          >
            <Icon name="book" size={13} /> Skill Browser ({skills?.length ?? 0})
          </button>
          <button
            type="button"
            aria-pressed={studioMode === "generator"}
            onClick={() => setStudioMode("generator")}
          >
            <Icon name="sparkle" size={13} /> Skill Generator
          </button>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <input
            ref={zipInputRef}
            type="file"
            accept=".zip,.skill"
            style={{ display: "none" }}
            onChange={(e) => void handleImportZip(e.target.files?.[0])}
          />
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            disabled={busy}
            onClick={() => zipInputRef.current?.click()}
            title="Import a standard multi-file Skill Package (.zip or .skill), including plugin archives containing skills/<name>/SKILL.md"
          >
            <Icon name="plus" size={13} /> Import .zip / .skill
          </button>
          <button
            type="button"
            className="btn btn-primary btn-sm"
            onClick={() => setStudioMode("generator")}
          >
            <Icon name="sparkle" size={13} /> Generate Skill
          </button>
        </div>
      </div>

      {notice ? (
        <div
          className={`pill ${notice.ok ? "pill-success" : "pill-coral"}`}
          style={{ borderRadius: "var(--r-md)", padding: "8px 12px", whiteSpace: "normal", justifyContent: "space-between" }}
        >
          <span>{notice.text}</span>
          <button
            type="button"
            onClick={() => setNotice(null)}
            aria-label="Dismiss notice"
            style={{ border: 0, background: "transparent", color: "inherit", cursor: "pointer", padding: 2 }}
          >
            <Icon name="close" size={13} />
          </button>
        </div>
      ) : null}

      {/* =====================================================================
          MODE A: SKILL BROWSER & INLINE MULTI-FILE EDITOR
          ===================================================================== */}
      {studioMode === "browser" ? (
        <div className="skill-browser-grid">
          {/* Pane 1: Skill Packages List */}
          <div className="skill-pkg-rail">
            <label className="search-pill" style={{ height: 34, padding: "0 10px" }}>
              <Icon name="search" size={14} />
              <input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search skills…"
                style={{ fontSize: 12.5 }}
              />
            </label>

            <div style={{ display: "flex", gap: 4, flexWrap: "wrap" }}>
              {(["all", "global", "team", "app"] as const).map((sc) => (
                <button
                  key={sc}
                  type="button"
                  className="pill-tab"
                  style={{ height: 24, padding: "0 9px", fontSize: 11 }}
                  aria-pressed={scopeFilter === sc}
                  onClick={() => setScopeFilter(sc)}
                >
                  {sc === "all" ? "All" : sc}
                </button>
              ))}
            </div>

            <div style={{ display: "flex", flexDirection: "column", gap: 5, overflowY: "auto", maxHeight: 470 }}>
              {filteredSkills.map((sk) => {
                const isSel = detail?.id === sk.id || effectiveSkillId === sk.id;
                return (
                  <button
                    key={sk.id}
                    type="button"
                    className={`agent-studio-item${isSel ? " is-active" : ""}`}
                    onClick={() => {
                      setSelectedSkillId(sk.id);
                      setSelectedPath("SKILL.md");
                    }}
                  >
                    <span className="tile-icon" style={{ width: 28, height: 28, flexShrink: 0 }}>
                      <Icon name="book" size={14} />
                    </span>
                    <span style={{ minWidth: 0, flex: 1, textAlign: "left" }}>
                      <strong
                        style={{
                          display: "block",
                          fontSize: 12.5,
                          color: "var(--ink-deep)",
                          overflow: "hidden",
                          textOverflow: "ellipsis",
                          whiteSpace: "nowrap",
                        }}
                      >
                        {sk.display_name}
                      </strong>
                      <small style={{ display: "block", fontSize: 10.5, color: "var(--steel)" }}>
                        <span className="mono">{sk.slug}</span> · {sk.file_count} files
                      </small>
                    </span>
                    <span
                      className="dot-indicator"
                      style={{ background: sk.enabled ? "#00a86b" : "#b8c0d4", flexShrink: 0 }}
                      title={sk.enabled ? "Enabled for agents" : "Disabled"}
                    />
                  </button>
                );
              })}
              {filteredSkills.length === 0 ? (
                <p style={{ fontSize: 12, color: "var(--steel)", padding: 12, textAlign: "center" }}>
                  No skill packages match your filter. Click <strong>Generate Skill</strong> to create one.
                </p>
              ) : null}
            </div>
          </div>

          {/* Pane 2 + 3: Selected Skill Package Workspace */}
          <div className="skill-editor-shell">
            {detail ? (
              <>
                {/* Package Header */}
                <div className="skill-pkg-header">
                  <div style={{ minWidth: 0, flex: 1 }}>
                    <div style={{ display: "flex", alignItems: "center", gap: 7, flexWrap: "wrap" }}>
                      <strong style={{ fontSize: 15, color: "var(--ink-deep)" }}>{detail.display_name}</strong>
                      <span className="pill pill-pfizer mono" style={{ fontSize: 10.5, padding: "1px 8px" }}>
                        {detail.slug}
                      </span>
                      <span className="pill pill-neutral" style={{ fontSize: 10.5, padding: "1px 8px" }}>
                        {detail.scope}
                      </span>
                      <span className={`pill ${detail.enabled ? "pill-success" : "pill-neutral"}`} style={{ fontSize: 10.5, padding: "1px 8px" }}>
                        {detail.enabled ? "Active" : "Disabled"}
                      </span>
                      {detail.validation ? (
                        <button
                          type="button"
                          className={`pill ${
                            !detail.validation.valid
                              ? "pill-coral"
                              : detail.validation.warnings.length > 0
                                ? "pill-yellow"
                                : "pill-success"
                          }`}
                          style={{ fontSize: 10.5, padding: "1px 8px", cursor: "pointer", border: 0 }}
                          onClick={() => setValidationOpen((v) => !v)}
                          title="View skill-creator spec validation report"
                        >
                          <Icon name={detail.validation.valid ? "check" : "alert"} size={10} />{" "}
                          {!detail.validation.valid
                            ? `${detail.validation.errors.length} spec error${detail.validation.errors.length === 1 ? "" : "s"}`
                            : detail.validation.warnings.length > 0
                              ? `Valid · ${detail.validation.warnings.length} tip${detail.validation.warnings.length === 1 ? "" : "s"}`
                              : `Spec valid (${detail.validation.passed}/${detail.validation.total})`}
                        </button>
                      ) : null}
                    </div>
                    <p style={{ fontSize: 12, color: "var(--slate)", marginTop: 3 }}>
                      {detail.description}
                    </p>
                  </div>

                  <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      disabled={busy || optimizing}
                      onClick={() => void handleOptimizeDescription()}
                      title="Optimize SKILL.md trigger description & generate evals/trigger-evals.json using skill-creator rules"
                    >
                      <Icon name={optimizing ? "loader" : "sparkle"} size={13} className={optimizing ? "spin" : undefined} />{" "}
                      {optimizing ? "Optimizing…" : "Optimize trigger"}
                    </button>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() => setMetaOpen((v) => !v)}
                    >
                      <Icon name="sliders" size={13} /> {metaOpen ? "Hide settings" : "Settings"}
                    </button>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() =>
                        void downloadAuthenticatedFile(`/api/skills/${detail.id}/export`, `${detail.slug}.zip`)
                      }
                    >
                      <Icon name="download" size={13} /> Export .zip
                    </button>
                    <button
                      type="button"
                      className="btn btn-danger btn-sm"
                      disabled={busy}
                      onClick={() => void handleDeleteSkill()}
                      title="Delete skill package"
                    >
                      <Icon name="trash" size={13} />
                    </button>
                  </div>
                </div>

                {/* Collapsible skill-creator Spec Validation Drawer */}
                {validationOpen && detail.validation ? (
                  <div className="skill-meta-drawer" role="region" aria-label="Skill spec validation report">
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
                      <strong style={{ fontSize: 12.5, color: "var(--ink-deep)" }}>
                        Skill Creator Spec Validation · Score {detail.validation.score}% ({detail.validation.passed}/
                        {detail.validation.total} checks passed)
                      </strong>
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        style={{ height: 24, padding: "0 8px", fontSize: 11 }}
                        onClick={() => setValidationOpen(false)}
                      >
                        Close
                      </button>
                    </div>
                    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(230px, 1fr))", gap: 6 }}>
                      {detail.validation.checks.map((chk) => (
                        <div
                          key={chk.id}
                          style={{
                            display: "flex",
                            alignItems: "flex-start",
                            gap: 7,
                            padding: "6px 9px",
                            borderRadius: "var(--r-md)",
                            background: "var(--canvas)",
                            border: "1px solid var(--hairline)",
                            fontSize: 11.5,
                          }}
                        >
                          <span
                            className={`pill ${
                              chk.status === "pass" ? "pill-success" : chk.status === "warn" ? "pill-yellow" : "pill-coral"
                            }`}
                            style={{ fontSize: 9.5, padding: "1px 6px", flexShrink: 0, marginTop: 1 }}
                          >
                            {chk.status}
                          </span>
                          <div style={{ minWidth: 0 }}>
                            <strong style={{ display: "block", color: "var(--ink-deep)" }}>{chk.label}</strong>
                            <span style={{ color: "var(--slate)", lineHeight: 1.35 }}>{chk.detail}</span>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                ) : null}

                {/* Collapsible Package Metadata & Target Agent Assignment */}
                {metaOpen ? (
                  <div className="skill-meta-drawer">
                    <div style={{ display: "grid", gridTemplateColumns: "1fr 130px auto", gap: 10, alignItems: "end" }}>
                      <label className="field">
                        <span>Display Name</span>
                        <input
                          className="input"
                          style={{ height: 34, fontSize: 13 }}
                          value={metaDisplayName}
                          onChange={(e) => setMetaDisplayName(e.target.value)}
                        />
                      </label>
                      <label className="field">
                        <span>Scope</span>
                        <select
                          className="select"
                          style={{ height: 34, fontSize: 12.5 }}
                          value={metaScope}
                          onChange={(e) => setMetaScope(e.target.value)}
                        >
                          <option value="global">Global</option>
                          <option value="team">Team</option>
                          <option value="app">App</option>
                        </select>
                      </label>
                      <label style={{ display: "inline-flex", alignItems: "center", gap: 6, height: 34, fontSize: 12.5, fontWeight: 600 }}>
                        <input
                          type="checkbox"
                          checked={metaEnabled}
                          onChange={(e) => setMetaEnabled(e.target.checked)}
                          style={{ accentColor: "var(--pfizer)" }}
                        />
                        Enabled
                      </label>
                    </div>

                    <label className="field">
                      <span>Trigger Description</span>
                      <input
                        className="input"
                        style={{ height: 34, fontSize: 12.5 }}
                        value={metaDescription}
                        onChange={(e) => setMetaDescription(e.target.value)}
                      />
                    </label>

                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
                      <div style={{ display: "flex", alignItems: "center", gap: 5, flexWrap: "wrap" }}>
                        <span style={{ fontSize: 11.5, fontWeight: 700, color: "var(--steel)" }}>Target Agents:</span>
                        {agentRoster.map((ag) => {
                          const active = metaAgents.includes(ag.slug);
                          return (
                            <button
                              key={ag.slug}
                              type="button"
                              className="pill-tab"
                              style={{ height: 24, padding: "0 9px", fontSize: 11 }}
                              aria-pressed={active}
                              onClick={() => toggleListVal(metaAgents, ag.slug, setMetaAgents)}
                            >
                              {ag.name}
                            </button>
                          );
                        })}
                      </div>
                      <button
                        type="button"
                        className="btn btn-primary btn-sm"
                        disabled={busy}
                        onClick={() => void handleSaveMeta()}
                      >
                        <Icon name="check" size={13} /> Save settings
                      </button>
                    </div>
                  </div>
                ) : null}

                {/* Inner 2-Pane: Folder File Tree + Code/Markdown Editor */}
                <div className="skill-file-split">
                  {/* File Tree */}
                  <div className="skill-tree-pane">
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "2px 4px 6px" }}>
                      <span style={{ fontSize: 11, fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.06em", color: "var(--steel)" }}>
                        Package Files ({detail.files.length})
                      </span>
                      <button
                        type="button"
                        className="fmt-copy-btn"
                        style={{ height: 22, padding: "0 7px", fontSize: 11 }}
                        onClick={() => setNewFileOpen((v) => !v)}
                      >
                        <Icon name="plus" size={11} /> File
                      </button>
                    </div>

                    {newFileOpen ? (
                      <div style={{ display: "flex", flexDirection: "column", gap: 5, padding: "6px 4px", borderBottom: "1px solid var(--hairline-soft)", marginBottom: 4 }}>
                        <input
                          className="input mono"
                          style={{ height: 28, fontSize: 11.5, padding: "0 8px" }}
                          value={newFilePath}
                          onChange={(e) => setNewFilePath(e.target.value)}
                          placeholder="references/notes.md"
                        />
                        <div style={{ display: "flex", gap: 4 }}>
                          <button
                            type="button"
                            className="btn btn-primary btn-sm"
                            style={{ height: 24, padding: "0 9px", fontSize: 11 }}
                            disabled={busy}
                            onClick={() => void handleCreateFile()}
                          >
                            Add
                          </button>
                          <button
                            type="button"
                            className="btn btn-secondary btn-sm"
                            style={{ height: 24, padding: "0 9px", fontSize: 11 }}
                            onClick={() => setNewFileOpen(false)}
                          >
                            Cancel
                          </button>
                        </div>
                      </div>
                    ) : null}

                    <div style={{ display: "flex", flexDirection: "column", gap: 6, overflowY: "auto", maxHeight: 380 }}>
                      {folderGroups.map((grp) => (
                        <div key={grp.folder}>
                          {grp.folder !== "/" ? (
                            <div className="skill-tree-folder mono">{grp.folder}</div>
                          ) : null}
                          {grp.items.map((f) => {
                            const shortName = grp.folder === "/" ? f.path : f.path.slice(grp.folder.length);
                            const isActive = activeFile?.path === f.path;
                            return (
                              <button
                                key={f.path}
                                type="button"
                                className={`skill-tree-file${isActive ? " is-active" : ""}`}
                                onClick={() => {
                                  setSelectedPath(f.path);
                                  setDraftContent(f.content);
                                }}
                                title={`${f.path} (${formatBytes(f.size_bytes)})`}
                              >
                                <Icon name={f.path.startsWith("scripts/") ? "terminal" : "file"} size={12} />
                                <span className="mono" style={{ flex: 1, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                                  {shortName}
                                </span>
                                <small style={{ fontSize: 10, color: "var(--steel)" }}>
                                  {formatBytes(f.size_bytes)}
                                </small>
                              </button>
                            );
                          })}
                        </div>
                      ))}
                    </div>
                  </div>

                  {/* Active File Viewer / Inline Editor */}
                  <div className="skill-file-editor">
                    {activeFile ? (
                      <>
                        <div className="fmt-block-head" style={{ borderRadius: 0 }}>
                          <div style={{ display: "inline-flex", alignItems: "center", gap: 7, minWidth: 0, flexWrap: "wrap" }}>
                            <strong className="mono" style={{ fontSize: 12, color: "var(--ink-deep)" }}>
                              {activeFile.path}
                            </strong>
                            <span className="pill pill-neutral mono" style={{ fontSize: 10, padding: "1px 6px" }}>
                              sha256:{activeFile.sha256.slice(0, 8)}
                            </span>
                            {isDirty ? (
                              <span className="pill pill-yellow" style={{ fontSize: 10, padding: "1px 7px" }}>
                                Unsaved
                              </span>
                            ) : null}
                          </div>

                          <div style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                            {activeFile.path.endsWith(".md") ? (
                              <div className="mode-toggle composer-mode-toggle">
                                <button
                                  type="button"
                                  aria-pressed={editorMode === "edit"}
                                  onClick={() => setEditorMode("edit")}
                                >
                                  Edit
                                </button>
                                <button
                                  type="button"
                                  aria-pressed={editorMode === "preview"}
                                  onClick={() => setEditorMode("preview")}
                                >
                                  Preview
                                </button>
                              </div>
                            ) : null}
                            {activeFile.path !== "SKILL.md" ? (
                              <button
                                type="button"
                                className="fmt-copy-btn"
                                disabled={busy}
                                onClick={() => void handleDeleteFile(activeFile.path)}
                                title={`Delete ${activeFile.path}`}
                              >
                                <Icon name="trash" size={12} />
                              </button>
                            ) : null}
                            <button
                              type="button"
                              className="btn btn-primary btn-sm"
                              style={{ height: 26, padding: "0 10px", fontSize: 11.5 }}
                              disabled={busy || !isDirty}
                              onClick={() => void handleSaveFile()}
                            >
                              <Icon name="check" size={12} /> Save file
                            </button>
                          </div>
                        </div>

                        {editorMode === "preview" && activeFile.path.endsWith(".md") ? (
                          <div style={{ padding: 14, overflowY: "auto", maxHeight: 370, display: "flex", flexDirection: "column", gap: 12 }}>
                            {(() => {
                              const { frontmatter, body } = splitYamlFrontmatter(draftContent);
                              return (
                                <>
                                  {frontmatter ? (
                                    <div className="fmt-code-card" style={{ margin: 0 }}>
                                      <div className="fmt-block-head">
                                        <span className="fmt-lang-pill mono">YAML FRONTMATTER</span>
                                      </div>
                                      <pre className="dql-query-pre" style={{ borderBottom: 0, maxHeight: 160 }}>
                                        {frontmatter}
                                      </pre>
                                    </div>
                                  ) : null}
                                  <Suspense fallback={<pre className="approval-payload">{body}</pre>}>
                                    <MarkdownBody content={body} />
                                  </Suspense>
                                </>
                              );
                            })()}
                          </div>
                        ) : (
                          <textarea
                            className="skill-code-textarea mono"
                            value={draftContent}
                            onChange={(e) => setDraftContent(e.target.value)}
                            aria-label={`Edit ${activeFile.path}`}
                            spellCheck={false}
                          />
                        )}
                      </>
                    ) : (
                      <p style={{ padding: 16, fontSize: 13, color: "var(--steel)" }}>
                        Select a file on the left to inspect or edit it.
                      </p>
                    )}
                  </div>
                </div>
              </>
            ) : (
              <p style={{ padding: 20, fontSize: 13, color: "var(--steel)" }}>
                Select a skill package to browse its standard multi-file layout, or click <strong>Generate Skill</strong>.
              </p>
            )}
          </div>
        </div>
      ) : (
        /* =====================================================================
           MODE B: STANDARD MULTI-FILE SKILL GENERATOR (PDF SOP + Code + Raw Instructions)
           ===================================================================== */
        <div className="skill-generator-card">
          <div style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", gap: 12, flexWrap: "wrap" }}>
            <div>
              <strong style={{ fontSize: 15.5, color: "var(--ink-deep)" }}>
                Generate Standard Multi-File Skill Package
              </strong>
              <p style={{ fontSize: 12.5, color: "var(--slate)", marginTop: 2 }}>
                Upload PDF SOPs, scripts/code, and raw instructions. Powered by the standard{" "}
                <code className="mono">skill-creator</code> playbook, Optimus generates and validates{" "}
                <code className="mono">SKILL.md</code> + <code className="mono">references/</code> +{" "}
                <code className="mono">scripts/</code> + <code className="mono">examples/</code> +{" "}
                <code className="mono">evals/evals.json</code> + <code className="mono">upstream/SHA256SUMS</code>.
              </p>
            </div>
            <div style={{ display: "inline-flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
              <span className="pill pill-teal" style={{ fontSize: 10.5 }}>
                <Icon name="check" size={11} /> skill-creator spec
              </span>
              <span className="pill pill-pfizer mono" style={{ fontSize: 11 }}>
                /{slugPreview(genName)}/SKILL.md
              </span>
            </div>
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "1fr 140px 160px", gap: 10 }}>
            <label className="field">
              <span>Skill Name *</span>
              <input
                className="input"
                value={genName}
                onChange={(e) => setGenName(e.target.value)}
                placeholder="e.g. Payments DB Failover SOP"
              />
            </label>
            <label className="field">
              <span>Scope</span>
              <select
                className="select"
                value={genScope}
                onChange={(e) => setGenScope(e.target.value as "global" | "team" | "app")}
              >
                <option value="global">Global</option>
                <option value="team">Team</option>
                <option value="app">Application</option>
              </select>
            </label>
            <label className="field">
              <span>License</span>
              <input
                className="input"
                value={genLicense}
                onChange={(e) => setGenLicense(e.target.value)}
                placeholder="Pfizer Internal"
              />
            </label>
          </div>

          <label className="field">
            <span>Trigger Description (optional — auto-synthesized if blank)</span>
            <input
              className="input"
              value={genDescription}
              onChange={(e) => setGenDescription(e.target.value)}
              placeholder="When should agents activate this skill? e.g. Use when troubleshooting HikariPool exhaustion or payments-db failover."
            />
          </label>

          {/* Target Agents Selector */}
          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            <span style={{ fontSize: 12.5, fontWeight: 600, color: "var(--ink-deep)" }}>
              Assign to Agents (agents automatically discover &amp; read this skill)
            </span>
            <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
              {agentRoster.map((ag) => {
                const active = genAgents.includes(ag.slug);
                return (
                  <button
                    key={ag.slug}
                    type="button"
                    className="pill-tab"
                    style={{ height: 28, padding: "0 11px", fontSize: 12 }}
                    aria-pressed={active}
                    onClick={() => toggleListVal(genAgents, ag.slug, setGenAgents)}
                  >
                    {ag.slug === "prime" ? "★ Prime" : ag.name}
                  </button>
                );
              })}
            </div>
          </div>

          {/* Multi-file Upload Zone: PDF SOPs, Code/Scripts, Markdown/Text */}
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            <span style={{ fontSize: 12.5, fontWeight: 600, color: "var(--ink-deep)" }}>
              Upload PDF SOPs, Code / Scripts &amp; Reference Docs
            </span>
            <input
              ref={srcInputRef}
              type="file"
              multiple
              accept=".pdf,.md,.txt,.csv,.py,.sh,.bash,.ps1,.sql,.dql,.js,.ts,.tsx,.java,.go,.yaml,.yml,.json"
              style={{ display: "none" }}
              onChange={(e) => {
                const incoming = Array.from(e.target.files ?? []);
                if (incoming.length) {
                  setGenFiles((prev) => [...prev, ...incoming]);
                }
                e.target.value = "";
              }}
            />
            <div
              className="skill-upload-drop"
              role="button"
              tabIndex={0}
              onClick={() => srcInputRef.current?.click()}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  srcInputRef.current?.click();
                }
              }}
              onDragOver={(e) => e.preventDefault()}
              onDrop={(e) => {
                e.preventDefault();
                const dropped = Array.from(e.dataTransfer.files ?? []);
                if (dropped.length) setGenFiles((prev) => [...prev, ...dropped]);
              }}
            >
              <Icon name="file" size={18} />
              <div>
                <strong style={{ display: "block", fontSize: 13, color: "var(--ink-deep)" }}>
                  Click to select or drag &amp; drop PDF SOPs, scripts (.py, .sh, .ps1, .sql), or docs (.md, .txt)
                </strong>
                <small style={{ fontSize: 11.5, color: "var(--steel)" }}>
                  PDF text is automatically extracted into references/sop-reference.md; code is placed in scripts/ and hashed in upstream/SHA256SUMS.
                </small>
              </div>
            </div>

            {genFiles.length > 0 ? (
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                {genFiles.map((f, idx) => {
                  const tag = fileKindTag(f.name);
                  return (
                    <span
                      key={`${f.name}-${idx}`}
                      className="tool-chip"
                      style={{ padding: "4px 8px 4px 10px", gap: 6 }}
                    >
                      <span className={`pill ${tag.cls}`} style={{ fontSize: 9.5, padding: "1px 6px" }}>
                        {tag.label}
                      </span>
                      <span className="mono">{f.name}</span>
                      <small style={{ color: "var(--steel)" }}>({formatBytes(f.size)})</small>
                      <button
                        type="button"
                        aria-label={`Remove ${f.name}`}
                        onClick={() => setGenFiles((prev) => prev.filter((_, i) => i !== idx))}
                        style={{ border: 0, background: "transparent", cursor: "pointer", display: "grid", placeItems: "center", color: "var(--steel)" }}
                      >
                        <Icon name="close" size={12} />
                      </button>
                    </span>
                  );
                })}
              </div>
            ) : null}
          </div>

          <label className="field">
            <span>Raw Instructions, Escalation Rules &amp; Constraints</span>
            <textarea
              className="textarea"
              rows={5}
              value={genInstructions}
              onChange={(e) => setGenInstructions(e.target.value)}
              placeholder="Paste raw SOP steps, validation checks, SLAs, boundary rules, or example inputs/outputs…"
            />
          </label>

          {/* AI Distillation Option + Generate Button */}
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12, flexWrap: "wrap", paddingTop: 4 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
              <label style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 12.5, fontWeight: 600 }}>
                <input
                  type="checkbox"
                  checked={genUseAi}
                  onChange={(e) => setGenUseAi(e.target.checked)}
                  style={{ accentColor: "var(--pfizer)" }}
                />
                Distill with AI Model Provider
              </label>
              {genUseAi && models.length > 0 ? (
                <select
                  className="select"
                  style={{ height: 30, fontSize: 12, width: "auto", padding: "0 26px 0 10px" }}
                  value={genModel}
                  onChange={(e) => setGenModel(e.target.value)}
                  aria-label="Generator model"
                >
                  <option value="">Default model</option>
                  {models.map((m) => (
                    <option key={m.ref} value={m.ref}>
                      {m.label}
                    </option>
                  ))}
                </select>
              ) : null}
            </div>

            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => setStudioMode("browser")}
                disabled={generating}
              >
                Cancel
              </button>
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={() => void handleGenerateSkill()}
                disabled={generating}
              >
                <Icon name={generating ? "loader" : "sparkle"} size={14} className={generating ? "spin" : undefined} />{" "}
                {generating ? "Generating package…" : "Generate Standard Skill Package"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

export default SkillStudioPanel;
