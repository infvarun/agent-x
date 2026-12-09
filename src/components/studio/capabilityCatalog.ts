import type { Glyph } from "../Icons";
import type { AgentCanvasCapabilityConfig } from "../../types";

export type FriendlyKind = "connector" | "tool";

export interface FriendlyCapability {
  id: string;
  kind: FriendlyKind;
  label: string;
  shortDesc: string;
  icon: Glyph;
  underlyingTools: string[];
  writeSensitive?: boolean;
  defaultConfig: AgentCanvasCapabilityConfig;
}

export const FRIENDLY_CONNECTORS: FriendlyCapability[] = [
  {
    id: "conn_snow_read",
    kind: "connector",
    label: "ServiceNow Read-Only",
    shortDesc: "List queue tickets & inspect incident, change, or CMDB details",
    icon: "ticket",
    underlyingTools: ["list_incidents", "get_incident", "list_changes", "get_change", "list_requests", "search_cmdb"],
    defaultConfig: {
      list_queue_tickets: true,
      queues: [],
      ticket_types: ["incidents"],
      fetch_incident_detail: true,
      incident_input_source: "prompt",
      csv_column: "incident_number",
    },
  },
  {
    id: "conn_snow_write",
    kind: "connector",
    label: "ServiceNow Write",
    shortDesc: "Add work notes, update incidents, or raise CAB change requests",
    icon: "ticket",
    underlyingTools: ["add_work_note", "update_incident", "create_incident", "create_change_request"],
    writeSensitive: true,
    defaultConfig: {
      write_actions: ["work_note"],
      require_approval_note: true,
      default_queue: "",
    },
  },
  {
    id: "conn_db_readonly",
    kind: "connector",
    label: "Database Read-Only",
    shortDesc: "Inspect schemas and run safe read-only SQL analytics queries",
    icon: "database",
    underlyingTools: ["inspect_database_schema", "run_readonly_sql_query", "validate_sql_dialect"],
    defaultConfig: {
      db_dialect: "auto",
      allowed_tables: [],
      sql_input_source: "prompt",
      max_rows: 500,
    },
  },
  {
    id: "conn_dynatrace_logs",
    kind: "connector",
    label: "Dynatrace Fetch Logs",
    shortDesc: "Query problems, error logs, and latency metrics from Dynatrace",
    icon: "activity",
    underlyingTools: [
      "list_dynatrace_problems",
      "get_dynatrace_metrics",
      "get_dynatrace_entity",
      "query_dynatrace_dql",
      "search_dynatrace_logs",
    ],
    defaultConfig: {
      dt_targets: ["problems", "logs", "metrics"],
      dt_timeframe: "2h",
      dt_log_level: "error_warn",
      dt_entities: [],
    },
  },
  {
    id: "conn_nas_logs",
    kind: "connector",
    label: "Read NAS Logs",
    shortDesc: "Inspect server log shares or uploaded log archives for errors",
    icon: "server",
    underlyingTools: ["run_shell_command", "read_session_file", "list_session_files"],
    defaultConfig: {
      nas_paths: ["/mnt/nas/app-logs/*.log"],
      nas_mode: "tail_errors",
      nas_max_lines: 300,
    },
  },
  {
    id: "conn_teams_webhook",
    kind: "connector",
    label: "Send Teams Message (Hook)",
    shortDesc: "Post an alert or Adaptive Card digest via Microsoft Teams Webhook",
    icon: "chat",
    underlyingTools: ["run_python_script", "write_session_file"],
    writeSensitive: true,
    defaultConfig: {
      teams_channel: "#ops-incident-updates",
      teams_webhook_alias: "TEAMS_WEBHOOK_OPS",
      teams_format: "adaptive_card",
      teams_trigger: "approval",
    },
  },
];

export const FRIENDLY_TOOLS: FriendlyCapability[] = [
  {
    id: "tool_use_browser",
    kind: "tool",
    label: "Use Browser",
    shortDesc: "Open live pages, extract content, check UI & capture screenshots",
    icon: "globe",
    underlyingTools: [
      "browser_open",
      "browser_query",
      "browser_click",
      "browser_scroll",
      "browser_type",
      "browser_extract",
      "browser_screenshot",
    ],
    defaultConfig: {
      browser_url_source: "prompt",
      browser_urls: [],
      browser_actions: ["extract", "screenshot"],
    },
  },
  {
    id: "tool_html_presentation",
    kind: "tool",
    label: "Create HTML Presentation",
    shortDesc: "Build an interactive 16:9 animated HTML slide deck",
    icon: "layers",
    underlyingTools: ["generate_html_presentation", "write_session_file", "browser_open"],
    defaultConfig: {
      pres_source: "prompt_findings",
      pres_slides: "5-8",
      pres_theme: "pfizer_light",
    },
  },
  {
    id: "tool_presentation",
    kind: "tool",
    label: "Create Presentation",
    shortDesc: "Draft a structured executive slide deck with KPIs & takeaways",
    icon: "fileOutput",
    underlyingTools: ["generate_html_presentation", "write_session_file"],
    defaultConfig: {
      pres_audience: "executive",
      pres_slides: "5-8",
      pres_sections: ["Executive Summary", "Key Metrics", "Risks & Next Steps"],
    },
  },
  {
    id: "tool_create_visuals",
    kind: "tool",
    label: "Create Visuals",
    shortDesc: "Generate interactive KPI dashboards, flowcharts & infographics",
    icon: "layout",
    underlyingTools: [
      "generate_html_dashboard",
      "update_html_dashboard",
      "generate_solution_visual",
      "write_session_file",
      "browser_open",
    ],
    defaultConfig: {
      visual_type: "dashboard",
      visual_data_source: "live_tools",
      visual_verify: true,
    },
  },
  {
    id: "tool_python_sandbox",
    kind: "tool",
    label: "Analyze Data (Python Sandbox)",
    shortDesc: "Run isolated Python analysis on CSV/Excel & export clean results",
    icon: "code",
    underlyingTools: ["run_python_script", "install_sandbox_packages", "write_session_file", "read_session_file"],
    writeSensitive: true,
    defaultConfig: {
      py_tasks: ["profiling", "anomaly"],
      py_allow_venv_install: true,
    },
  },
];

export const ALL_FRIENDLY_CAPABILITIES: FriendlyCapability[] = [
  ...FRIENDLY_CONNECTORS,
  ...FRIENDLY_TOOLS,
];

export const FRIENDLY_BY_ID: Record<string, FriendlyCapability> = Object.fromEntries(
  ALL_FRIENDLY_CAPABILITIES.map((c) => [c.id, c]),
);

/** Infer friendly blocks cleanly when loading a legacy agent that only stored raw tools[]. */
export function inferFriendlyFromRawTools(rawTools: string[]): string[] {
  const set = new Set(rawTools);
  const inferred: string[] = [];
  if (set.has("list_incidents") || set.has("get_incident") || set.has("list_changes")) {
    inferred.push("conn_snow_read");
  }
  if (set.has("add_work_note") || set.has("update_incident") || set.has("create_incident") || set.has("create_change_request")) {
    inferred.push("conn_snow_write");
  }
  if (set.has("run_readonly_sql_query") || set.has("inspect_database_schema")) {
    inferred.push("conn_db_readonly");
  }
  if (set.has("list_dynatrace_problems") || set.has("query_dynatrace_dql") || set.has("search_dynatrace_logs")) {
    inferred.push("conn_dynatrace_logs");
  }
  if (set.has("generate_html_presentation")) {
    inferred.push("tool_html_presentation");
  }
  if (set.has("generate_html_dashboard") || set.has("generate_solution_visual")) {
    inferred.push("tool_create_visuals");
  }
  if (set.has("browser_open") && !inferred.includes("tool_html_presentation") && !inferred.includes("tool_create_visuals")) {
    inferred.push("tool_use_browser");
  }
  if (set.has("run_python_script")) {
    inferred.push("tool_python_sandbox");
  }
  return inferred;
}

/** Concise one-line summary rendered directly on the canvas node card. */
export function summarizeCapabilityConfig(
  capId: string,
  cfg?: AgentCanvasCapabilityConfig,
): string {
  const c = { ...(FRIENDLY_BY_ID[capId]?.defaultConfig ?? {}), ...(cfg ?? {}) };
  if (capId === "conn_snow_read") {
    const parts: string[] = [];
    if (c.list_queue_tickets) {
      const qCount = c.queues?.length ?? 0;
      parts.push(qCount > 0 ? `${qCount} queue${qCount === 1 ? "" : "s"}` : "Active queue");
    }
    if (c.fetch_incident_detail) {
      const src =
        c.incident_input_source === "approval_prompt"
          ? "Ask user input"
          : c.incident_input_source === "csv"
            ? "From CSV"
            : "From prompt";
      parts.push(`Incident: ${src}`);
    }
    return parts.join(" · ") || "Click to configure ServiceNow Read";
  }
  if (capId === "conn_snow_write") {
    const count = c.write_actions?.length ?? 1;
    return `${count} write action${count === 1 ? "" : "s"} · Approval gated`;
  }
  if (capId === "conn_db_readonly") {
    const dial = c.db_dialect === "auto" || !c.db_dialect ? "Auto SQL" : c.db_dialect.toUpperCase();
    const tbls = c.allowed_tables?.length ? `${c.allowed_tables.length} tables` : "All schemas";
    return `${dial} · ${tbls}`;
  }
  if (capId === "conn_dynatrace_logs") {
    const tf = c.dt_timeframe || "2h";
    const lvl = c.dt_log_level === "error_only" ? "ERROR only" : c.dt_log_level === "all" ? "All logs" : "ERROR & WARN";
    return `Last ${tf} · ${lvl}`;
  }
  if (capId === "conn_nas_logs") {
    const pCount = c.nas_paths?.length ?? 0;
    const mode = c.nas_mode === "uploaded_archive" ? "Uploaded archive" : c.nas_mode === "search_prompt" ? "Prompt search" : "Tail errors";
    return pCount > 0 ? `${pCount} path${pCount === 1 ? "" : "s"} · ${mode}` : mode;
  }
  if (capId === "conn_teams_webhook") {
    return `${c.teams_channel || "#channel"} · ${c.teams_trigger === "approval" ? "Approval first" : c.teams_trigger === "p1_only" ? "P1 only" : "Auto send"}`;
  }
  if (capId === "tool_use_browser") {
    const sc = c.browser_script;
    if (sc && sc.steps && sc.steps.length > 0) {
      return `${sc.steps.length}-step Playwright script${sc.last_tested_ok ? " · Tested" : ""}`;
    }
    const src =
      c.browser_url_source === "fixed_urls"
        ? `${c.browser_urls?.length ?? 0} fixed URLs`
        : c.browser_url_source === "approval_prompt"
          ? "Ask user for URL"
          : "URL from prompt";
    return src;
  }
  if (capId === "tool_html_presentation") {
    return `${c.pres_slides || "5-8"} slides · ${c.pres_theme === "executive_dark" ? "Dark" : c.pres_theme === "toggle" ? "Light/Dark" : "Pfizer Light"}`;
  }
  if (capId === "tool_presentation") {
    return `${c.pres_audience === "cab_review" ? "CAB Review" : c.pres_audience === "engineering" ? "Engineering" : "Executive"} · ${c.pres_slides || "5-8"} slides`;
  }
  if (capId === "tool_create_visuals") {
    const vt =
      c.visual_type === "architecture"
        ? "Architecture visual"
        : c.visual_type === "sequence"
          ? "Sequence flow"
          : c.visual_type === "infographic"
            ? "Infographic"
            : "KPI Dashboard";
    return vt;
  }
  if (capId === "tool_python_sandbox") {
    return c.py_allow_venv_install ? "Session .venv · Approval for packages" : "Isolated sandbox (stdlib)";
  }
  return FRIENDLY_BY_ID[capId]?.shortDesc || "Click to configure";
}

/** Compile friendly node configs into clear runtime instructions (actual backend tools stay unchanged!). */
export function compileCapabilityInstructions(
  friendlyIds: string[],
  configs: Record<string, AgentCanvasCapabilityConfig>,
): string[] {
  const lines: string[] = [];
  for (const id of friendlyIds) {
    const meta = FRIENDLY_BY_ID[id];
    if (!meta) continue;
    const c = { ...meta.defaultConfig, ...(configs[id] ?? {}) };

    if (id === "conn_snow_read") {
      const sub: string[] = [];
      if (c.list_queue_tickets) {
        const types = (c.ticket_types?.length ? c.ticket_types : ["incidents"]).join(", ");
        const qList = c.queues?.length ? `for queues [${c.queues.join(", ")}]` : "for the active app assignment queue";
        sub.push(`list ${types} ${qList}`);
      }
      if (c.fetch_incident_detail) {
        const how =
          c.incident_input_source === "approval_prompt"
            ? "pause and ask the user to enter or confirm the Incident number before calling get_incident"
            : c.incident_input_source === "csv"
              ? `read Incident numbers from the user-uploaded CSV (column '${c.csv_column || "incident_number"}') and inspect each via get_incident`
              : "extract the Incident number from the user's prompt and fetch details via get_incident";
        sub.push(`incident lookup: ${how}`);
      }
      lines.push(`- ServiceNow Read-Only: ${sub.join("; ")}.`);
    } else if (id === "conn_snow_write") {
      const acts = (c.write_actions?.length ? c.write_actions : ["work_note"]).join(", ");
      const qNote = c.default_queue ? ` Default queue: ${c.default_queue}.` : "";
      lines.push(
        `- ServiceNow Write (${acts}): Always pause for human approval before executing any write.${c.require_approval_note ? " Include a concise summary of proposed ticket changes in the approval request." : ""}${qNote}`,
      );
    } else if (id === "conn_db_readonly") {
      const tbls = c.allowed_tables?.length ? ` Limit queries to tables/schemas: ${c.allowed_tables.join(", ")}.` : "";
      const how =
        c.sql_input_source === "approval_prompt"
          ? "Show the generated SQL and ask user confirmation before executing."
          : c.sql_input_source === "csv"
            ? "Join or filter using keys from the user-uploaded CSV."
            : "Author read-only SQL from the user's question.";
      lines.push(`- Database Read-Only (dialect=${c.db_dialect || "auto"}, max_rows=${c.max_rows || 500}): ${how}${tbls}`);
    } else if (id === "conn_dynatrace_logs") {
      const targets = (c.dt_targets?.length ? c.dt_targets : ["problems", "logs"]).join(", ");
      const ents = c.dt_entities?.length ? ` Entities: ${c.dt_entities.join(", ")}.` : "";
      lines.push(`- Dynatrace (${targets}): Lookback ${c.dt_timeframe || "2h"}, log severity=${c.dt_log_level || "error_warn"}.${ents}`);
    } else if (id === "conn_nas_logs") {
      const paths = c.nas_paths?.length ? ` Paths: ${c.nas_paths.join(", ")}.` : "";
      lines.push(`- Read NAS Logs (mode=${c.nas_mode || "tail_errors"}, max_lines=${c.nas_max_lines || 300}):${paths}`);
    } else if (id === "conn_teams_webhook") {
      lines.push(
        `- Send Microsoft Teams Message (channel=${c.teams_channel || "#ops"}, hook_secret=${c.teams_webhook_alias || "TEAMS_WEBHOOK_OPS"}, format=${c.teams_format || "adaptive_card"}, trigger=${c.teams_trigger || "approval"}): Prepare the Adaptive Card payload and require explicit approval before posting.`,
      );
    } else if (id === "tool_use_browser") {
      const urls = c.browser_urls?.length ? ` Starting URLs: ${c.browser_urls.join(", ")}.` : "";
      const sc = c.browser_script;
      if (sc && sc.steps && sc.steps.length > 0) {
        const stepLines = sc.steps
          .map(
            (st, idx) =>
              `  ${idx + 1}. [${st.action}] ${st.target}${st.value ? ` = ${st.value}` : ""}${st.note ? ` (${st.note})` : ""}`,
          )
          .join("\n");
        lines.push(
          `- Use Browser (Playwright Navigation Script: "${sc.name || "Navigation Script"}"):${urls}\n  Follow these verified browser steps cleanly:\n${stepLines}`,
        );
      } else {
        lines.push(
          `- Use Browser (url_source=${c.browser_url_source || "prompt"}, actions=${(c.browser_actions || ["extract"]).join(", ")}):${urls}`,
        );
      }
    } else if (id === "tool_html_presentation") {
      lines.push(`- Create HTML Presentation (source=${c.pres_source || "prompt_findings"}, slides=${c.pres_slides || "5-8"}, theme=${c.pres_theme || "pfizer_light"}).`);
    } else if (id === "tool_presentation") {
      const secs = c.pres_sections?.length ? ` Sections: ${c.pres_sections.join(", ")}.` : "";
      lines.push(`- Create Presentation (audience=${c.pres_audience || "executive"}, slides=${c.pres_slides || "5-8"}).${secs}`);
    } else if (id === "tool_create_visuals") {
      lines.push(`- Create Visuals (type=${c.visual_type || "dashboard"}, data=${c.visual_data_source || "live_tools"}, verify_in_browser=${c.visual_verify !== false}).`);
    } else if (id === "tool_python_sandbox") {
      lines.push(`- Python Sandbox (tasks=${(c.py_tasks || ["profiling"]).join(", ")}, allow_venv_packages=${c.py_allow_venv_install !== false}).`);
    }
  }
  return lines;
}
