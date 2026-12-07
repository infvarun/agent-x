import { Suspense, lazy, useEffect, useMemo, useState } from "react";
import { apiGet } from "../api";
import type { SkillPackageDetail, SlashCommandsPayload, SlashSkillCommand } from "../types";
import { Icon, type Glyph } from "./Icons";
import { Modal } from "./Modal";

const MarkdownBody = lazy(() => import("./MarkdownBody"));

interface SkillHelpModalProps {
  initialCommand?: string;
  onClose: () => void;
  onTryCommand: (cmd: SlashSkillCommand) => void;
}

interface GoalPreset {
  id: string;
  label: string;
  icon: Glyph;
  commands: string[];
  hint: string;
}

const GOAL_PRESETS: GoalPreset[] = [
  {
    id: "cab",
    label: "CAB Change",
    icon: "shield",
    commands: ["/change-request", "/runbook", "/risk-assessment", "/compliance"],
    hint: "Draft rollback-ready ServiceNow CAB RFCs and operational runbooks",
  },
  {
    id: "triage",
    label: "Triage / Escalate",
    icon: "ticket",
    commands: ["/triage", "/escalate", "/kb-article", "/research"],
    hint: "Classify P1/P2 tickets, package L3 escalations, and author KB articles",
  },
  {
    id: "dynatrace",
    label: "Dynatrace DQL",
    icon: "activity",
    commands: ["/dql", "/dt-incident", "/status-report", "/debug"],
    hint: "Investigate Grail logs/metrics/spans and summarize P1 incident cadence",
  },
  {
    id: "playground",
    label: "Interactive Playground",
    icon: "layout",
    commands: ["/playground", "/dashboard", "/presentation", "/visualize"],
    hint: "Generate self-contained interactive HTML sandboxes and live executive views",
  },
  {
    id: "humanize",
    label: "Humanize Text",
    icon: "sparkle",
    commands: ["/humanize", "/draft-response"],
    hint: "Strip AI clichés for crisp, natural stakeholder & ServiceNow notes",
  },
  {
    id: "sql",
    label: "Slow SQL Tuning",
    icon: "database",
    commands: ["/sql", "/db-optimize", "/data-analytics", "/capacity-plan"],
    hint: "Diagnose slow PostgreSQL/MySQL/Oracle/MSSQL plans & forecast capacity",
  },
];

const VALID_GLYPHS = new Set<string>([
  "arrow",
  "back",
  "plus",
  "close",
  "check",
  "chevron",
  "search",
  "send",
  "stop",
  "team",
  "app",
  "database",
  "activity",
  "layers",
  "sliders",
  "sparkle",
  "pin",
  "chat",
  "file",
  "download",
  "shield",
  "key",
  "refresh",
  "trash",
  "book",
  "alert",
  "loader",
  "logout",
  "star",
  "ticket",
  "terminal",
  "layout",
  "globe",
  "copy",
  "history",
  "paperclip",
  "image",
  "lock",
  "code",
  "play",
  "maximize",
  "folder",
  "cpu",
  "plug",
]);

function safeGlyph(icon?: string): Glyph {
  if (icon && VALID_GLYPHS.has(icon)) {
    return icon as Glyph;
  }
  return "sparkle";
}

export function SkillHelpModal({ initialCommand, onClose, onTryCommand }: SkillHelpModalProps) {
  const [commands, setCommands] = useState<SlashSkillCommand[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [selectedCategory, setSelectedCategory] = useState<string>("All");
  const [activeGoalId, setActiveGoalId] = useState<string | null>(null);
  const [activeCmd, setActiveCmd] = useState<SlashSkillCommand | null>(null);
  const [skillDetail, setSkillDetail] = useState<SkillPackageDetail | null>(null);
  const [docLoading, setDocLoading] = useState(false);
  const [docError, setDocError] = useState<string | null>(null);
  const [docTab, setDocTab] = useState<"skill" | "connectors">("skill");
  const [copiedCmd, setCopiedCmd] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    apiGet<SlashCommandsPayload>("/api/skills/commands")
      .then((res) => {
        if (cancelled) return;
        const list = res.commands || [];
        setCommands(list);
        if (initialCommand) {
          const norm = initialCommand.trim().toLowerCase();
          const match = list.find(
            (c) => c.command.toLowerCase() === norm || c.slug.toLowerCase() === norm.replace(/^\//, ""),
          );
          if (match) {
            setActiveCmd(match);
          }
        }
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setError(err instanceof Error ? err.message : "Failed to load Optimus skill catalog.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [initialCommand]);

  useEffect(() => {
    if (!activeCmd?.skill_id) {
      setSkillDetail(null);
      setDocError(null);
      return;
    }
    let cancelled = false;
    setDocLoading(true);
    setDocError(null);
    setDocTab("skill");
    apiGet<SkillPackageDetail>(`/api/skills/${activeCmd.skill_id}`)
      .then((detail) => {
        if (!cancelled) setSkillDetail(detail);
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setDocError(err instanceof Error ? err.message : "Unable to load SKILL.md documentation.");
        }
      })
      .finally(() => {
        if (!cancelled) setDocLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [activeCmd?.skill_id, activeCmd?.skill_file]);

  const categories = useMemo(() => {
    const seen = new Set<string>();
    const out = ["All"];
    for (const c of commands) {
      if (c.category && !seen.has(c.category)) {
        seen.add(c.category);
        out.push(c.category);
      }
    }
    return out;
  }, [commands]);

  const activeGoal = useMemo(
    () => GOAL_PRESETS.find((g) => g.id === activeGoalId) || null,
    [activeGoalId],
  );

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return commands.filter((c) => {
      if (selectedCategory !== "All" && c.category !== selectedCategory) return false;
      if (activeGoal && !activeGoal.commands.includes(c.command)) return false;
      if (!q) return true;
      const hay = [
        c.command,
        c.title,
        c.category,
        c.summary,
        c.when_to_use,
        c.output_format,
        ...c.connectors,
      ]
        .join(" ")
        .toLowerCase();
      return hay.includes(q);
    });
  }, [commands, search, selectedCategory, activeGoal]);

  const docFiles = useMemo(() => {
    if (!skillDetail || !activeCmd) return { skillDoc: "", connectorDoc: "" };
    const normTarget = activeCmd.skill_file.replace(/^\/+/, "");
    const primary =
      skillDetail.files.find((f) => f.path === normTarget) ||
      skillDetail.files.find((f) => f.path === "SKILL.md");
    const connectors =
      skillDetail.files.find((f) => f.path === "references/optimus-connectors.md") ||
      skillDetail.files.find((f) => f.path.endsWith("optimus-connectors.md"));
    return {
      skillDoc: primary?.content || "",
      connectorDoc: connectors?.content || "",
    };
  }, [skillDetail, activeCmd]);

  const handleCopyExample = (cmd: SlashSkillCommand) => {
    const text = `${cmd.command} ${cmd.example_prompt}`.trim();
    navigator.clipboard?.writeText(text).catch(() => {});
    setCopiedCmd(cmd.command);
    window.setTimeout(() => {
      setCopiedCmd((cur) => (cur === cmd.command ? null : cur));
    }, 1600);
  };

  return (
    <Modal
      title="Skill Guide — Know What Skill to Use"
      subtitle="Type / in the Prime composer for instant skill routing, or browse workflows, connectors, and live SKILL.md docs below."
      onClose={onClose}
      extraWide
    >
      <div className="skill-help-shell">
        <div className="skill-help-howto">
          <div className="skill-help-howto-step">
            <span className="skill-help-step-num">1</span>
            <div>
              <strong>Type <code>/</code> in Chat</strong>
              <span>Open Prime&apos;s slash command palette anywhere on Home or Command Center.</span>
            </div>
          </div>
          <div className="skill-help-howto-step">
            <span className="skill-help-step-num">2</span>
            <div>
              <strong>Pick a Goal Below</strong>
              <span>Match your task to verified ServiceNow, Dynatrace, SQL, or HTML skills.</span>
            </div>
          </div>
          <div className="skill-help-howto-step">
            <span className="skill-help-step-num">3</span>
            <div>
              <strong>One-Click Insert</strong>
              <span>Click <em>Try in chat</em> to prefill the exact command and prompt template.</span>
            </div>
          </div>
        </div>

        <div className="skill-help-goals" aria-label="Quick goal matchers">
          <span className="skill-help-goals-label">Quick match:</span>
          {GOAL_PRESETS.map((goal) => {
            const active = activeGoalId === goal.id;
            return (
              <button
                key={goal.id}
                type="button"
                className={`skill-goal-pill ${active ? "is-active" : ""}`}
                title={goal.hint}
                onClick={() => {
                  if (active) {
                    setActiveGoalId(null);
                  } else {
                    setActiveGoalId(goal.id);
                    setSelectedCategory("All");
                  }
                }}
              >
                <Icon name={goal.icon} size={13} />
                <span>{goal.label}</span>
              </button>
            );
          })}
          {activeGoal ? (
            <button
              type="button"
              className="skill-goal-clear"
              onClick={() => setActiveGoalId(null)}
            >
              Clear match
            </button>
          ) : null}
        </div>

        <div className="skill-help-toolbar">
          <label className="skill-help-search">
            <Icon name="search" size={14} />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search skills by /command, connector (ServiceNow, Dynatrace, SQL), or task..."
              aria-label="Search slash skills"
            />
            {search ? (
              <button
                type="button"
                className="skill-help-search-clear"
                onClick={() => setSearch("")}
                aria-label="Clear search"
              >
                <Icon name="close" size={12} />
              </button>
            ) : null}
          </label>
          <div className="skill-help-cats" role="tablist" aria-label="Skill categories">
            {categories.map((cat) => (
              <button
                key={cat}
                type="button"
                role="tab"
                aria-selected={selectedCategory === cat}
                className={`skill-cat-pill ${selectedCategory === cat ? "is-active" : ""}`}
                onClick={() => setSelectedCategory(cat)}
              >
                {cat}
              </button>
            ))}
          </div>
        </div>

        {loading ? (
          <div className="skill-help-state">
            <Icon name="loader" size={18} />
            <span>Loading Optimus slash skill catalog...</span>
          </div>
        ) : error ? (
          <div className="skill-help-state is-error">
            <Icon name="alert" size={18} />
            <span>{error}</span>
          </div>
        ) : (
          <div className={`skill-help-body ${activeCmd ? "has-drawer" : ""}`}>
            <div className="skill-help-grid" aria-label="Available slash commands">
              {filtered.length === 0 ? (
                <div className="skill-help-empty">
                  <Icon name="search" size={20} />
                  <strong>No matching skills found</strong>
                  <p>Try clearing the category or quick-match filter to see all available skills.</p>
                </div>
              ) : (
                filtered.map((cmd) => {
                  const isOpen = activeCmd?.command === cmd.command;
                  return (
                    <article
                      key={cmd.command}
                      className={`skill-help-card ${isOpen ? "is-selected" : ""}`}
                    >
                      <div className="skill-help-card-head">
                        <div className="skill-help-card-title-row">
                          <span className="skill-help-cmd-icon">
                            <Icon name={safeGlyph(cmd.icon)} size={14} />
                          </span>
                          <code className="skill-help-cmd-code">{cmd.command}</code>
                          <span className="skill-help-cat-badge">{cmd.category}</span>
                        </div>
                        <h4 className="skill-help-card-title">{cmd.title}</h4>
                      </div>

                      <p className="skill-help-card-summary">{cmd.summary}</p>

                      <div className="skill-help-meta-block">
                        <span className="skill-help-meta-label">When to use:</span>
                        <span className="skill-help-meta-text">{cmd.when_to_use}</span>
                      </div>

                      {cmd.connectors.length > 0 ? (
                        <div className="skill-help-conns">
                          {cmd.connectors.map((conn) => (
                            <span key={conn} className="slash-conn-chip">
                              <Icon name="plug" size={10} />
                              {conn}
                            </span>
                          ))}
                        </div>
                      ) : null}

                      <div className="skill-help-example">
                        <div className="skill-help-example-head">
                          <span>Example prompt · Output: {cmd.output_format}</span>
                          <button
                            type="button"
                            className="skill-help-copy-btn"
                            onClick={() => handleCopyExample(cmd)}
                            title="Copy example prompt"
                          >
                            <Icon name={copiedCmd === cmd.command ? "check" : "copy"} size={11} />
                            <span>{copiedCmd === cmd.command ? "Copied" : "Copy"}</span>
                          </button>
                        </div>
                        <code>
                          {cmd.command} {cmd.example_prompt}
                        </code>
                      </div>

                      <div className="skill-help-card-actions">
                        <button
                          type="button"
                          className={`btn btn-secondary skill-help-doc-btn ${isOpen ? "is-active" : ""}`}
                          onClick={() => setActiveCmd(isOpen ? null : cmd)}
                        >
                          <Icon name="book" size={13} />
                          <span>{isOpen ? "Hide docs" : "View docs"}</span>
                        </button>
                        <button
                          type="button"
                          className="btn btn-primary skill-help-try-btn"
                          onClick={() => onTryCommand(cmd)}
                        >
                          <Icon name="play" size={12} />
                          <span>Try in chat</span>
                        </button>
                      </div>
                    </article>
                  );
                })
              )}
            </div>

            {activeCmd ? (
              <aside className="skill-help-drawer" aria-label="Skill documentation drawer">
                <div className="skill-help-drawer-head">
                  <div>
                    <div className="skill-help-drawer-eyebrow">
                      <code>{activeCmd.command}</code> · {activeCmd.skill_slug}
                    </div>
                    <h4>{activeCmd.title}</h4>
                  </div>
                  <button
                    type="button"
                    className="skill-help-drawer-close"
                    onClick={() => setActiveCmd(null)}
                    aria-label="Close documentation drawer"
                  >
                    <Icon name="close" size={14} />
                  </button>
                </div>

                <div className="skill-help-drawer-tabs">
                  <button
                    type="button"
                    className={`skill-cat-pill ${docTab === "skill" ? "is-active" : ""}`}
                    onClick={() => setDocTab("skill")}
                  >
                    <Icon name="file" size={12} />
                    <span>{activeCmd.skill_file}</span>
                  </button>
                  {docFiles.connectorDoc ? (
                    <button
                      type="button"
                      className={`skill-cat-pill ${docTab === "connectors" ? "is-active" : ""}`}
                      onClick={() => setDocTab("connectors")}
                    >
                      <Icon name="plug" size={12} />
                      <span>Optimus Connectors</span>
                    </button>
                  ) : null}
                </div>

                <div className="skill-help-drawer-content">
                  {docLoading ? (
                    <div className="skill-help-state">
                      <Icon name="loader" size={16} />
                      <span>Loading markdown documentation...</span>
                    </div>
                  ) : docError ? (
                    <div className="skill-help-state is-error">
                      <Icon name="alert" size={16} />
                      <span>{docError}</span>
                    </div>
                  ) : (
                    <Suspense
                      fallback={
                        <div className="skill-help-state">
                          <Icon name="loader" size={15} />
                          <span>Rendering documentation...</span>
                        </div>
                      }
                    >
                      <MarkdownBody
                        content={
                          docTab === "connectors" && docFiles.connectorDoc
                            ? docFiles.connectorDoc
                            : docFiles.skillDoc || activeCmd.when_to_use
                        }
                      />
                    </Suspense>
                  )}
                </div>

                <div className="skill-help-drawer-foot">
                  <button
                    type="button"
                    className="btn btn-primary"
                    onClick={() => onTryCommand(activeCmd)}
                  >
                    <Icon name="send" size={13} />
                    <span>Insert {activeCmd.command} into composer</span>
                  </button>
                </div>
              </aside>
            ) : null}
          </div>
        )}
      </div>
    </Modal>
  );
}

export default SkillHelpModal;
