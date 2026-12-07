"""Official Dynatrace 8.0.1 Agent Skills Suite (`Dynatrace/dynatrace-for-ai` v8.0.1) for Optimus.

Vendors all 415 files (34 domain skills + 6 operational prompt playbooks + `llms.txt` + Apache-2.0
`LICENSE`) under `backend/app/harness/vendor/dynatrace/` and upgrades Optimus's global
`dynatrace-grail-dql` Skill Package with progressive disclosure:

- Top-level `SKILL.md` (< 260 lines, `skill-creator` spec compliant) acts as the fast router with
  Optimus tool bindings, high-impact DQL syntax/pitfall guardrails, and an index to all 34 domains
  and 6 incident/RCA playbooks.
- Core DB-stored files (~105 files: all 34 `skills/dt-*/SKILL.md`, all 6 `prompts/dt-*.prompt.md`,
  full `dt-dql-essentials/references/*`, `dt-obs-problems/references/*`, `dt-obs-services/references/*`,
  `dt-obs-tracing/references/*`, `dt-alerting/references/*`, `scripts/error_spike.dql`,
  `examples/EXAMPLES.md`, `evals/evals.json`, `references/llms.txt`, `references/runtime.md`,
  `references/provenance.md`, and `LICENSE`) keep Skills Studio fast and browseable.
- `read_vendored_dynatrace_file(rel_path)` provides transparent on-demand read access to every
  remaining deep reference/sample file across all 34 domains via `read_skill_file`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml

VENDOR_DYNATRACE_DIR = Path(__file__).resolve().parent / "vendor" / "dynatrace"

DYNATRACE_SKILL_SLUG = "dynatrace-grail-dql"
DYNATRACE_SKILL_VERSION = "8.0.1"
DYNATRACE_DISPLAY_NAME = "Dynatrace 8.0.1 Observability & DQL"

DYNATRACE_DESCRIPTION = (
    "Official Dynatrace 8.0.1 full-stack observability, Grail DQL authoring and optimization, "
    "Davis Problem root-cause analysis, log/trace/RED service telemetry, Kubernetes, cloud (AWS/Azure/GCP), "
    "RUM frontends, alerting, GenAI observability, security insights/IoC hunting, and DPS platform cost analytics. "
    "Make sure to use this skill whenever writing, fixing, or optimizing DQL queries, investigating Dynatrace "
    "problems, logs, spans, metrics, performance regressions, security detections, or infrastructure health."
)

# Deep reference folders stored directly in PostgreSQL alongside all 34 domain SKILL.md files & 6 prompts
_CORE_REF_DOMAINS = (
    "dt-dql-essentials",
    "dt-obs-problems",
    "dt-obs-services",
    "dt-obs-tracing",
    "dt-alerting",
)

_SKILL_MD_BODY = """\
# Dynatrace 8.0.1 — Grail DQL & Full-Stack Observability

Official Dynatrace Agent Skills suite (`Dynatrace/dynatrace-for-ai` v8.0.1, Apache-2.0) adapted for **Optimus Prime & Analyzer Agent**.

## Optimus Live Tools Mapping

Use Optimus's native Dynatrace tools to execute grounded queries against the active application environment:

| Task | Optimus Tool |
| --- | --- |
| Run custom DQL against Grail logs/events/metrics | `query_dynatrace_dql(dql)` |
| Search application logs by severity or keyword | `search_dynatrace_logs(query, loglevel, limit)` |
| Inspect active/recent Davis Problems | `list_dynatrace_problems(hours)` |
| Pull service latency / error / throughput series | `get_dynatrace_metrics(metric, hours)` |
| Inspect Dynatrace entity health & metadata | `get_dynatrace_entity()` |
| Load any Dynatrace 8.0.1 domain skill or reference | `read_skill_file("dynatrace-grail-dql", "<path>")` |

## Mandatory DQL Essentials & Pitfalls (Load `skills/dt-dql-essentials/SKILL.md` for Full Rules)

Before writing or optimizing any DQL query, enforce these non-negotiable Grail syntax rules:

- **Pipeline chaining:** Chain commands with `|` (`fetch` -> `filter` early -> `fields`/`parse` -> `summarize`/`makeTimeseries` -> `sort` -> `limit`).
- **Equality is `==`, never `=`:** `filter loglevel == "ERROR"` (single `=` is assignment only).
- **Exact log field name:** Severity is `loglevel` (no dot) — `log.level` does not exist.
- **Array fields require `in()` or `matchesValue()`:** Never compare an array field (e.g. `k8s.namespace.name` on `dt.davis.problems`) with `==` — it silently returns zero rows. Use `filter in(k8s.namespace.name, {"prod"})`. Never hallucinate `arrayContains()` or `array.contains()`.
- **String matching:** Prefer `matchesPhrase(content, "token")` for whole-word token matches (fewer false positives than substring `contains()`); use `lower(field)` (not `toLowercase()`), `stringLength(field)` (not `length()`), and named params in `substring(field, from: 0, to: 200)`.
- **JSON parsing:** Never invent `parseJson()` — unpack embedded JSON with `parse field, "JSON:parsed"` and access `parsed[key]`.
- **Timeseries vs Summarize:** Use `timeseries avg(metric.key)` (not `metrics`, which only lists metadata). `rollup: avg|min|max|sum` is **required** for `percentile`/`median` inside `timeseries`, and **forbidden** inside `summarize`.
- **Backticks on special names:** Wrap dotted or expression field names when needed (e.g. ``sort `count()` desc``, ``join [...], on:{left[`a.b`] == right[`a.b`]}``).
- **Cost & speed optimization:** Filter as early as possible, constrain `from: -2h` / `timeframe:`, select only needed fields, and avoid high-cardinality `summarize` without limits.

## Progressive-Disclosure Domain Index (34 Official Skills)

Load the exact domain guide on demand with `read_skill_file("dynatrace-grail-dql", "<path>")`:

### DQL & Query Language
- `skills/dt-dql-essentials/SKILL.md` — Core DQL syntax, pitfalls, query optimization, and full function index (`skills/dt-dql-essentials/references/dql/*`).

### Core Observability & Incident RCA
- `skills/dt-obs-problems/SKILL.md` — Davis Problem analysis, root cause, impact assessment, and correlation.
- `skills/dt-obs-logs/SKILL.md` — Grail log querying, pattern analysis, and error rate calculation.
- `skills/dt-obs-services/SKILL.md` — Service RED metrics (Rate, Errors, Duration) & JVM/.NET/Node/Python/Go runtime telemetry.
- `skills/dt-obs-tracing/SKILL.md` — Distributed traces, spans, service dependencies, and request failure flows.
- `skills/dt-obs-hosts/SKILL.md` — Host & process CPU, memory, disk, network, and container metrics.
- `skills/dt-obs-kubernetes/SKILL.md` — Kubernetes cluster, pod, node, and workload health.
- `skills/dt-obs-frontends/SKILL.md` — Real User Monitoring (RUM), Core Web Vitals, sessions, and mobile/web errors.
- `skills/dt-alerting/SKILL.md` — Anomaly detectors, Davis alert events in Grail, and notification workflows.
- `skills/dt-obs-analytics/SKILL.md` — Davis analyzers (anomaly detection, novelty scoring, correlation).
- `skills/dt-obs-predictive-analytics/SKILL.md` — Time-series forecasting and capacity saturation.
- `skills/dt-obs-genai/SKILL.md` — GenAI/LLM token cost, caching, latency, errors, and agent tool telemetry.

### Cloud, Network & External Telemetry
- `skills/dt-obs-aws/SKILL.md` — AWS EC2, RDS, Lambda, ECS/EKS, VPC, ALB/ELB, S3, DynamoDB.
- `skills/dt-obs-azure/SKILL.md` — Azure VMs, AKS, SQL DB, App Service, Functions, Event Hubs, Key Vault.
- `skills/dt-obs-gcp/SKILL.md` — GCP GCE, GKE, Cloud Run, Pub/Sub, Cloud SQL, Secret Manager.
- `skills/dt-obs-network-devices/SKILL.md` & `skills/dt-obs-network-flows/SKILL.md` — SNMP devices, OneAgent/NetFlow/VPC flows.
- `skills/dt-obs-ext-monitors/SKILL.md` & `skills/dt-obs-log-semantic-mapping/SKILL.md` — 3rd-party monitors & log semantic mapping.

### Security, Compliance & Governance
- `skills/dt-sec-insights/SKILL.md` — `security.events`: vulnerabilities, runtime protection, MITRE ATT&CK detections, KSPM/CSPM.
- `skills/dt-sec-contextualization/SKILL.md` — Resolve security signals & IoCs to Smartscape runtime entities.
- `skills/dt-sec-ioc-hunting/SKILL.md` — Threat-intelligence IoC hunting across logs & spans with 0-100 exposure scoring.
- `skills/dt-sec-semantic-mapping/SKILL.md` & `skills/dt-obs-compliance-assistant/SKILL.md` — Security semantic mapping & EU DORA compliance.

### Platform Apps, Costs, Migration & Setup
- `skills/dt-app-dashboards/SKILL.md` & `skills/dt-app-notebooks/SKILL.md` — Dynatrace dashboard & notebook JSON authoring.
- `skills/dt-platform-costs/SKILL.md` — Actual DPS billing & query scan consumption via `dt.system.events`.
- `skills/dt-js-runtime/SKILL.md` — Dynatrace server-side JS runtime & `@dynatrace-sdk/*` functions.
- `skills/dt-migration/SKILL.md` — Migrate classic/Gen2 entity DQL to Smartscape.
- `skills/dt-setup-oneagent/SKILL.md`, `skills/dt-setup-android/SKILL.md`, `skills/dt-setup-ios/SKILL.md`, `skills/dt-setup-flutter/SKILL.md`, `skills/dt-setup-react-native/SKILL.md` — OneAgent & mobile instrumentation guides.

## Operational Workflow Playbooks (`prompts/`)

Load any structured incident playbook on demand via `read_skill_file("dynatrace-grail-dql", "<path>")`:

- `prompts/dt-incident-response.prompt.md` — Active production incident triage (Davis Problems -> root cause -> impact -> report).
- `prompts/dt-troubleshoot-problem.prompt.md` — Structured problem RCA with log scoping, error classification, and traces.
- `prompts/dt-investigate-error.prompt.md` — Error investigation chain (problems -> logs -> traces).
- `prompts/dt-performance-regression.prompt.md` — Post-deployment performance regression analysis.
- `prompts/dt-health-check.prompt.md` & `prompts/dt-daily-standup.prompt.md` — Service health check & standup reporting.

## Boundaries

- Ground every problem ID, entity ID, trace ID, metric figure, and log line in actual tool output — never fabricate telemetry.
- Do not add redundant app acronym filters (e.g. `contains(content, "PSP")`) when the application entity scope is already active in Optimus.
- Never run destructive actions without explicit human approval.
"""


def _build_top_skill_md() -> str:
    frontmatter = {
        "name": DYNATRACE_SKILL_SLUG,
        "description": DYNATRACE_DESCRIPTION,
        "license": "Apache-2.0 (see LICENSE)",
        "compatibility": (
            "Optimus Prime & Analyzer Agent (official Dynatrace 8.0.1 Agent Skills suite). "
            "Supports progressive disclosure across all 34 dt-* domains and 6 operational prompts."
        ),
        "metadata": {
            "author": "Dynatrace (adapted for Pfizer Digital Optimus)",
            "source": "Dynatrace-8.0.1-v3.zip (https://github.com/Dynatrace/dynatrace-for-ai)",
            "adapter-version": DYNATRACE_SKILL_VERSION,
            "optimus": {
                "display_name": DYNATRACE_DISPLAY_NAME,
                "display_description": (
                    "Official Dynatrace 8.0.1 Grail DQL, Davis Problems, Logs, Traces, Services, "
                    "Kubernetes, Cloud, Alerting, Security & Cost skill suite (34 domains + 6 playbooks)."
                ),
                "scope": "global",
                "target_agents": ["prime", "analyzer", "itsm", "data-analyst"],
            },
        },
    }
    fm_yaml = yaml.safe_dump(frontmatter, sort_keys=False, allow_unicode=True, width=100).strip()
    return f"---\n{fm_yaml}\n---\n\n{_SKILL_MD_BODY}"


def _build_dynatrace_evals_json() -> str:
    payload = {
        "skill_name": DYNATRACE_SKILL_SLUG,
        "evals": [
            {
                "id": 1,
                "prompt": (
                    "Write and run an optimized Grail DQL query to isolate ERROR and WARN logs over the last 2 hours, "
                    "grouped by service.name and loglevel, sorted by error count descending."
                ),
                "expected_output": (
                    "Valid DQL using `fetch logs, from: -2h`, `loglevel == \"ERROR\"` (never `log.level`), "
                    "`summarize`, `sort` with proper field naming, and `limit`, executed via `query_dynatrace_dql`."
                ),
                "files": [],
                "expectations": [
                    "Uses `loglevel` (not `log.level`) and `==` for equality comparisons",
                    "Applies early `filter` and short timeframe before `summarize` for scan efficiency",
                    "Executes DQL via `query_dynatrace_dql` and cites real results in a Markdown table",
                ],
            },
            {
                "id": 2,
                "prompt": (
                    "Investigate active Davis Problems for this application, correlate error logs and response-time "
                    "degradation against baseline, and present root cause with prioritized mitigation steps."
                ),
                "expected_output": (
                    "Follows `prompts/dt-troubleshoot-problem.prompt.md` and `skills/dt-obs-problems/SKILL.md` "
                    "using real tool evidence from `list_dynatrace_problems`, `get_dynatrace_metrics`, and DQL."
                ),
                "files": [],
                "expectations": [
                    "Calls `list_dynatrace_problems` and `get_dynatrace_metrics` before drawing root-cause conclusions",
                    "Cites exact Dynatrace Problem IDs (e.g. P-...) and real metric/log evidence without fabrication",
                    "Provides clear root cause, user impact, and prioritized mitigation steps",
                ],
            },
            {
                "id": 3,
                "prompt": (
                    "Fix this broken DQL query: `fetch dt.davis.problems | filter k8s.namespace.name = 'payments' "
                    "AND arrayContains(affected_entity_ids, 'SERVICE-123') | summarize p95 = percentile(duration, 95, rollup: avg)`"
                ),
                "expected_output": (
                    "Corrects all four DQL pitfalls: replaces `=` with `in()` for array-typed `k8s.namespace.name`, "
                    "replaces hallucinated `arrayContains()` with `in()`, and removes `timeseries`-only `rollup:` from `summarize`."
                ),
                "files": [],
                "expectations": [
                    "Replaces `k8s.namespace.name = ...` with `in(k8s.namespace.name, {\"payments\"})`",
                    "Replaces hallucinated `arrayContains(...)` with `in(affected_entity_ids, {\"SERVICE-123\"})`",
                    "Removes `rollup: avg` from `summarize` and explains that `rollup:` is `timeseries`-only",
                ],
            },
        ],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def _collect_curated_vendor_files() -> dict[str, str]:
    """Load all 34 domain SKILL.md files, all 6 operational prompts, core DQL/Ops references, llms.txt & LICENSE."""
    files: dict[str, str] = {}
    if not VENDOR_DYNATRACE_DIR.exists():
        return files

    lic = VENDOR_DYNATRACE_DIR / "LICENSE"
    if lic.is_file():
        files["LICENSE"] = lic.read_text(encoding="utf-8", errors="replace")

    llms = VENDOR_DYNATRACE_DIR / "llms.txt"
    if llms.is_file():
        files["references/llms.txt"] = llms.read_text(encoding="utf-8", errors="replace")

    prompts_dir = VENDOR_DYNATRACE_DIR / "prompts"
    if prompts_dir.is_dir():
        for p in sorted(prompts_dir.glob("*.md")):
            if p.is_file():
                files[f"prompts/{p.name}"] = p.read_text(encoding="utf-8", errors="replace")

    skills_dir = VENDOR_DYNATRACE_DIR / "skills"
    if skills_dir.is_dir():
        for dom_dir in sorted(skills_dir.iterdir()):
            if not dom_dir.is_dir():
                continue
            dom_name = dom_dir.name
            s_md = dom_dir / "SKILL.md"
            if s_md.is_file():
                files[f"skills/{dom_name}/SKILL.md"] = s_md.read_text(encoding="utf-8", errors="replace")
            if dom_name in _CORE_REF_DOMAINS:
                refs_dir = dom_dir / "references"
                if refs_dir.is_dir():
                    for rp in sorted(refs_dir.rglob("*")):
                        if rp.is_file() and not rp.name.startswith("."):
                            rel = rp.relative_to(VENDOR_DYNATRACE_DIR).as_posix()
                            files[rel] = rp.read_text(encoding="utf-8", errors="replace")

    return files


def read_vendored_dynatrace_file(rel_path: str) -> str | None:
    """On-demand read fallback for any deep reference/sample file inside `vendor/dynatrace/` (all 415 files)."""
    if not VENDOR_DYNATRACE_DIR.exists():
        return None
    cleaned = (rel_path or "").replace("\\", "/").strip().lstrip("/")
    if not cleaned or ".." in Path(cleaned).parts:
        return None
    root = VENDOR_DYNATRACE_DIR.resolve()
    candidates = [root / cleaned]
    if cleaned.startswith("dt-") and not cleaned.startswith("skills/"):
        candidates.append(root / "skills" / cleaned)
    for cand in candidates:
        try:
            resolved = cand.resolve()
            if not resolved.is_relative_to(root):
                continue
            if resolved.is_file():
                return resolved.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
    return None


def list_all_vendored_dynatrace_paths() -> list[str]:
    """Return sorted POSIX paths of all vendored Dynatrace 8.0.1 files."""
    if not VENDOR_DYNATRACE_DIR.exists():
        return []
    return sorted(
        p.relative_to(VENDOR_DYNATRACE_DIR).as_posix()
        for p in VENDOR_DYNATRACE_DIR.rglob("*")
        if p.is_file() and not p.name.startswith(".")
    )


def build_dynatrace_skill_default() -> dict[str, Any]:
    """Return the upgraded global SkillPackage seed definition for `dynatrace-grail-dql` (Dynatrace 8.0.1)."""
    files = _collect_curated_vendor_files()
    total_vendor_count = len(list_all_vendored_dynatrace_paths())

    files["references/runtime.md"] = (
        "# Dynatrace 8.0.1 — Optimus Runtime Rules\n\n"
        "- Execute DQL via `query_dynatrace_dql(dql)` so results render in a copyable DQL card with CSV export.\n"
        "- Inspect active problems via `list_dynatrace_problems(hours)` and latency/error trends via `get_dynatrace_metrics(metric, hours)`.\n"
        "- Do not pass redundant application acronyms (like `PSP`) inside `contains(content, ...)` when the entity scope is already active.\n"
        "- Load any of the 34 official Dynatrace domain skills or 6 prompt playbooks on demand via `read_skill_file('dynatrace-grail-dql', '<path>')` — "
        "including deep reference files across AWS, Azure, GCP, Kubernetes, Security Insights, IoC Hunting, GenAI, RUM Frontends, Network Flows, and DPS Costs.\n"
    )
    files["references/provenance.md"] = (
        "# Dynatrace 8.0.1 Skill Suite Provenance\n\n"
        "- Upstream package: `Dynatrace-8.0.1-v3.zip` (`Dynatrace/dynatrace-for-ai` v8.0.1)\n"
        "- Upstream license: Apache License 2.0 (see `LICENSE`)\n"
        f"- Total vendored Dynatrace 8.0.1 files accessible via `read_skill_file`: {total_vendor_count} (34 domain skills + 6 operational prompts + `llms.txt`)\n"
        "- Curated DB-indexed files include all 34 `skills/dt-*/SKILL.md` guides, all 6 `prompts/dt-*.prompt.md` playbooks, and the full DQL Essentials, Problems, Services, Tracing, and Alerting reference trees.\n"
    )
    files["scripts/error_spike.dql"] = (
        "fetch logs, from: -2h\n"
        "| filter loglevel == \"ERROR\" or loglevel == \"WARN\"\n"
        "| summarize error_count = count() by service.name, loglevel\n"
        "| sort error_count desc\n"
        "| limit 20\n"
    )
    files["examples/EXAMPLES.md"] = (
        "# Dynatrace 8.0.1 Grail DQL Examples\n\n"
        "## 1. Error & Warning Breakdown by Service (Last 2h)\n\n"
        "```dql\n"
        "fetch logs, from: -2h\n"
        "| filter loglevel == \"ERROR\" or loglevel == \"WARN\"\n"
        "| summarize error_count = count() by service.name, loglevel\n"
        "| sort error_count desc\n"
        "| limit 20\n"
        "```\n\n"
        "## 2. Active Davis Problems Scoped to a Kubernetes Namespace\n\n"
        "```dql\n"
        "fetch dt.davis.problems, from: -24h\n"
        "| filter event.status == \"ACTIVE\" and in(k8s.namespace.name, {\"payments\"})\n"
        "| fields timestamp, display_id, event.name, event.category, root_cause_entity_name\n"
        "| sort timestamp desc\n"
        "| limit 25\n"
        "```\n\n"
        "## 3. Service P95 Latency Timeseries (With Mandatory `rollup:`)\n\n"
        "```dql\n"
        "timeseries p95_ms = percentile(dt.service.request.response_time, 95, rollup: avg),\n"
        "  from: -6h, by: { dt.entity.service }\n"
        "```\n"
    )
    files["evals/evals.json"] = _build_dynatrace_evals_json()

    return {
        "slug": DYNATRACE_SKILL_SLUG,
        "version": DYNATRACE_SKILL_VERSION,
        "display_name": DYNATRACE_DISPLAY_NAME,
        "description": DYNATRACE_DESCRIPTION,
        "compatibility": (
            "Optimus Prime & Analyzer Agent (official Dynatrace 8.0.1 Agent Skills suite). "
            "Supports progressive disclosure across all 34 dt-* domains and 6 operational prompts."
        ),
        "license": "Apache-2.0 (see LICENSE)",
        "scope": "global",
        "target_agents": ["prime", "analyzer", "itsm", "data-analyst"],
        "source_summary": "Official Dynatrace 8.0.1 Agent Skills Suite (34 domains + 6 playbooks, Apache-2.0)",
        "upgrade_if_version_differs": True,
        "skill_md": _build_top_skill_md(),
        "files": files,
    }
