"""Standard `skill-creator` global skill package, spec validator, and eval builder.

Vendors the official Apache-2.0 `skill-creator` v1 multi-file package from
`backend/app/harness/vendor/skill-creator/` into Optimus's PostgreSQL Skill
Studio (`slug="skill-creator"`) and exposes:

- `build_skill_creator_default()`: idempotent seed definition preserving all
  18 upstream files plus `references/optimus-adapter.md`.
- `validate_skill_files(files_map)`: full `quick_validate.py` frontmatter &
  schema validation plus `skill-creator` progressive-disclosure & eval checks.
- `build_starter_evals_json(...)`: valid `evals/evals.json` matching
  `references/schemas.md`.
- `SKILL_CREATOR_DISTILL_GUIDE`: authoritative authoring rules used by
  Optimus's AI Skill Generator and description optimizer.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import yaml

VENDOR_SKILL_CREATOR_DIR = Path(__file__).resolve().parent / "vendor" / "skill-creator"

ALLOWED_FRONTMATTER_KEYS = {
    "name",
    "description",
    "license",
    "allowed-tools",
    "metadata",
    "compatibility",
}

_FRONTMATTER_RE = re.compile(r"^---\r?\n(.*?)\r?\n---(?:\r?\n|$)", flags=re.DOTALL)
_KEBAB_RE = re.compile(r"^[a-z0-9-]+$")
_TRIGGER_HINT_RE = re.compile(
    r"\b(use\s+(?:this\s+skill\s+)?when|whenever|trigger|if\s+the\s+user|asks?\s+(?:to|for|about)|mentions?|make\s+sure\s+to\s+use)\b",
    re.I,
)

SKILL_CREATOR_DESCRIPTION = (
    "Create new skills, modify and improve existing skills, validate SKILL.md frontmatter, "
    "and measure skill performance with structured evals. Make sure to use this skill whenever "
    "the user asks to create a skill from scratch, turn a workflow or SOP into a skill, edit or "
    "optimize an existing skill, draft test cases / evals.json, benchmark skill outputs, or "
    "improve a skill's description for better triggering accuracy."
)

SKILL_CREATOR_DISTILL_GUIDE = """\
Follow the official `skill-creator` authoring standard (SKILL.md):
1. **Trigger-oriented ("pushy") `description`** (<= 1024 chars, NO `<` or `>` angle brackets):
   - State BOTH what the skill does AND the exact user intents/phrases/contexts when agents must trigger it.
   - All "when to use" guidance belongs in `description` so agents do not undertrigger.
2. **Progressive Disclosure**:
   - Keep `SKILL.md` crisp and scannable (well under 500 lines) with clear pointers to `references/`, `scripts/`, `examples/`, and `evals/evals.json`.
   - Detailed procedures, tables, and extracted SOP rules go in `references/sop-reference.md`.
3. **Writing Style (Imperative + Explain Why)**:
   - Use direct imperative phrasing. Explain *why* critical rules or steps matter instead of stuffing heavy-handed ALL-CAPS MUSTs.
   - Generalize cleanly so instructions help on real varied inputs rather than narrow brittle examples.
   - Define an explicit output report template when outputs benefit from consistent structure.
4. **Principle of Lack of Surprise**:
   - Never include destructive commands, secret-exfiltration steps, or hidden behaviors absent from `description`.
5. **Verifiable Test Cases (`evals`)** conforming to `references/schemas.md`:
   - Generate 3 realistic user prompts (how a real engineer would actually ask, with details/context), a concise `expected_output` summary, and 2-4 objectively verifiable `expectations` per eval.
"""

OPTIMUS_ADAPTER_MD = """\
# Skill Creator — Optimus Platform Adapter

This file bridges the standard `skill-creator` package to **Optimus (Pfizer Digital)** so Prime and Platform Admins can author, validate, test, and export production skills directly inside Optimus.

## How Skill Creation Works in Optimus

1. **Skills Studio UI (`Admin -> Skills Studio`)**:
   - **Skill Generator** automatically distills PDF SOPs, scripts (`.py`, `.sh`, `.ps1`, `.sql`, `.dql`), and raw instructions into a validated multi-file package following `skill-creator` guidelines:
     - `SKILL.md` (strict YAML frontmatter + concise imperative workflow + boundaries, `< 500` lines)
     - `references/sop-reference.md` (progressive-disclosure full SOP)
     - `references/runtime.md` (Optimus sandbox, approval gate, and output standards)
     - `references/provenance.md` + `upstream/SHA256SUMS` (SHA-256 source integrity)
     - `scripts/*` (executable helpers inspected before sandboxed runs)
     - `examples/EXAMPLES.md` (worked operational examples)
     - `evals/evals.json` (starter evaluation suite matching `references/schemas.md`)
   - **Live Spec Validator (`GET /api/skills/{id}/validate`)** runs the exact rules from `scripts/quick_validate.py` plus progressive-disclosure line budget, trigger-description quality, and `evals/evals.json` schema verification.
   - **Optimize Trigger Description (`POST /api/skills/{id}/optimize-description`)** rewrites the `description` field to prevent undertriggering and writes `evals/trigger-evals.json` (should-trigger and should-not-trigger queries).
   - **Import `.zip` / `.skill`** supports both flat skill archives (`SKILL.md` at root or inside `<slug>/SKILL.md`) and plugin-style archives (`skills/<slug>/SKILL.md`).

2. **Interactive Chat Workflow with Prime**:
   - Read `SKILL.md` via `read_skill_file('skill-creator', 'SKILL.md')`.
   - Read `references/schemas.md` when drafting `evals/evals.json`, `grading.json`, or `benchmark.json`.
   - Read `agents/grader.md`, `agents/comparator.md`, or `agents/analyzer.md` when grading skill outputs or running blind A/B comparisons.
   - When asked to create an offline static eval review report, save an HTML report via `write_session_file` and verify it via `browser_open`.
   - Note: All Optimus AI generation runs through the platform's configured model provider — do not instruct users to invoke external `claude -p` CLIs inside the isolated session sandbox.
"""


def _read_vendored_skill_creator_files() -> dict[str, str]:
    """Load all files from `vendor/skill-creator/` as relative POSIX paths -> UTF-8 text."""
    files: dict[str, str] = {}
    if not VENDOR_SKILL_CREATOR_DIR.exists():
        return files
    for p in sorted(VENDOR_SKILL_CREATOR_DIR.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(VENDOR_SKILL_CREATOR_DIR).as_posix()
        if rel.startswith("__pycache__/") or "/__pycache__/" in rel or rel.endswith(".pyc") or rel.endswith(".DS_Store"):
            continue
        files[rel] = p.read_text(encoding="utf-8", errors="replace")
    return files


def _build_skill_creator_md(raw_skill_md: str) -> str:
    """Attach Optimus-compatible standard YAML frontmatter while preserving the full upstream SKILL.md body."""
    body = raw_skill_md or ""
    m = _FRONTMATTER_RE.match(body)
    if m:
        body = body[m.end():]
    body = body.lstrip("\n")

    frontmatter = {
        "name": "skill-creator",
        "description": SKILL_CREATOR_DESCRIPTION,
        "license": "Apache-2.0 (see LICENSE.txt)",
        "compatibility": (
            "Optimus Prime Multi-Agent Harness & Skills Studio. "
            "Standard skill for creating, validating, evaluating, and optimizing Agent Skills."
        ),
        "metadata": {
            "author": "Anthropic (adapted for Pfizer Digital Optimus)",
            "source": "skill-creator-v1.zip",
            "adapter-version": "1.0.0",
            "optimus": {
                "display_name": "Skill Creator",
                "display_description": (
                    "Official skill-authoring, spec validation, eval generation, and trigger-description "
                    "optimization playbook used across Skills Studio and Prime."
                ),
                "scope": "global",
                "target_agents": [
                    "prime",
                    "configuration",
                    "formatting",
                    "visualizer",
                    "analyzer",
                    "itsm",
                    "data-analyst",
                    "browser",
                ],
            },
        },
    }
    fm_yaml = yaml.safe_dump(frontmatter, sort_keys=False, allow_unicode=True, width=100).strip()

    adapter_callout = (
        "> **Optimus Integration:** This is Optimus's standard skill-authoring package. "
        "See `references/optimus-adapter.md` for how Skills Studio Generator, Spec Validation, "
        "and Trigger Description Optimization map to this workflow.\n\n"
    )
    if not body:
        body = "# Skill Creator\n\nCreate new skills, improve existing skills, and evaluate skill performance.\n"
    return f"---\n{fm_yaml}\n---\n\n{adapter_callout}{body}"


def build_skill_creator_default() -> dict[str, Any]:
    """Return the default global SkillPackage seed definition for `skill-creator`."""
    vendored = _read_vendored_skill_creator_files()
    raw_skill_md = vendored.pop("SKILL.md", "")
    files: dict[str, str] = dict(vendored)
    files["references/optimus-adapter.md"] = OPTIMUS_ADAPTER_MD
    files["references/provenance.md"] = (
        "# Skill Creator Provenance\n\n"
        "- Upstream package: `skill-creator` v1 (`skill-creator-v1.zip`, Author: Anthropic)\n"
        "- Upstream license: Apache License 2.0 (full text bundled in `LICENSE.txt`)\n"
        "- Platform integration: Vendored & enabled as the standard global skill-creation package for Optimus Skills Studio and Prime.\n"
        f"- Bundled upstream files: {len(vendored) + 1} (including `SKILL.md`, `agents/*`, `references/schemas.md`, `eval-viewer/*`, `assets/eval_review.html`, and `scripts/*`).\n"
    )
    return {
        "slug": "skill-creator",
        "display_name": "Skill Creator",
        "description": SKILL_CREATOR_DESCRIPTION,
        "compatibility": (
            "Optimus Prime Multi-Agent Harness & Skills Studio. "
            "Standard skill for creating, validating, evaluating, and optimizing Agent Skills."
        ),
        "license": "Apache-2.0 (see LICENSE.txt)",
        "scope": "global",
        "target_agents": [
            "prime",
            "configuration",
            "formatting",
            "visualizer",
            "analyzer",
            "itsm",
            "data-analyst",
            "browser",
        ],
        "source_summary": "Standard Global Skill · skill-creator v1 (Apache-2.0)",
        "skill_md": _build_skill_creator_md(raw_skill_md),
        "files": files,
    }


def validate_skill_files(files_map: dict[str, str]) -> dict[str, Any]:
    """Validate a skill package's files against `skill-creator/scripts/quick_validate.py` + authoring best practices."""
    checks: list[dict[str, str]] = []
    errors: list[str] = []
    warnings: list[str] = []

    def _add(cid: str, label: str, status: str, detail: str) -> None:
        checks.append({"id": cid, "label": label, "status": status, "detail": detail})
        if status == "fail":
            errors.append(detail)
        elif status == "warn":
            warnings.append(detail)

    skill_md = files_map.get("SKILL.md")
    if not skill_md or not skill_md.strip():
        _add("skill_md_exists", "SKILL.md present", "fail", "SKILL.md not found or empty.")
        return {
            "valid": False,
            "score": 0,
            "passed": 0,
            "total": 1,
            "errors": errors,
            "warnings": warnings,
            "checks": checks,
            "skill_md_lines": 0,
            "has_evals": False,
            "eval_count": 0,
        }

    lines = skill_md.splitlines()
    line_count = len(lines)
    _add("skill_md_exists", "SKILL.md present", "pass", f"Found SKILL.md ({line_count} lines).")

    # 1. YAML frontmatter delimiters & parsing
    fm_match = _FRONTMATTER_RE.match(skill_md)
    frontmatter: dict[str, Any] | None = None
    if not skill_md.startswith("---") or not fm_match:
        _add("frontmatter_valid", "YAML frontmatter", "fail", "Missing or invalid YAML frontmatter delimited by `---`.")
    else:
        try:
            parsed = yaml.safe_load(fm_match.group(1))
            if not isinstance(parsed, dict):
                _add("frontmatter_valid", "YAML frontmatter", "fail", "Frontmatter must be a YAML mapping/dictionary.")
            else:
                frontmatter = parsed
                _add("frontmatter_valid", "YAML frontmatter", "pass", "Valid YAML frontmatter dictionary.")
        except yaml.YAMLError as exc:
            _add("frontmatter_valid", "YAML frontmatter", "fail", f"Invalid YAML in frontmatter: {exc}")

    if frontmatter is not None:
        # 2. Allowed properties (strict match to quick_validate.py)
        unexpected = sorted(set(frontmatter.keys()) - ALLOWED_FRONTMATTER_KEYS)
        if unexpected:
            _add(
                "allowed_keys",
                "Allowed frontmatter keys",
                "fail",
                f"Unexpected key(s) in SKILL.md frontmatter: {', '.join(unexpected)}. "
                f"Allowed: {', '.join(sorted(ALLOWED_FRONTMATTER_KEYS))}.",
            )
        else:
            _add("allowed_keys", "Allowed frontmatter keys", "pass", "All frontmatter keys conform to spec.")

        # 3. `name` validation
        if "name" not in frontmatter or not str(frontmatter.get("name") or "").strip():
            _add("name_spec", "Kebab-case name", "fail", "Missing required `name` field in frontmatter.")
        elif not isinstance(frontmatter["name"], str):
            _add("name_spec", "Kebab-case name", "fail", f"`name` must be a string, got {type(frontmatter['name']).__name__}.")
        else:
            name_val = frontmatter["name"].strip()
            if not _KEBAB_RE.match(name_val):
                _add("name_spec", "Kebab-case name", "fail", f"Name `{name_val}` must be kebab-case (lowercase letters, digits, hyphens).")
            elif name_val.startswith("-") or name_val.endswith("-") or "--" in name_val:
                _add("name_spec", "Kebab-case name", "fail", f"Name `{name_val}` cannot start/end with `-` or contain `--`.")
            elif len(name_val) > 64:
                _add("name_spec", "Kebab-case name", "fail", f"Name exceeds 64 characters ({len(name_val)} chars).")
            else:
                _add("name_spec", "Kebab-case name", "pass", f"`{name_val}` ({len(name_val)}/64 chars).")

        # 4. `description` validation
        if "description" not in frontmatter or not str(frontmatter.get("description") or "").strip():
            _add("description_spec", "Description format", "fail", "Missing required `description` field in frontmatter.")
        elif not isinstance(frontmatter["description"], str):
            _add("description_spec", "Description format", "fail", f"`description` must be a string, got {type(frontmatter['description']).__name__}.")
        else:
            desc_val = frontmatter["description"].strip()
            if "<" in desc_val or ">" in desc_val:
                _add("description_spec", "Description format", "fail", "Description cannot contain angle brackets (`<` or `>`).")
            elif len(desc_val) > 1024:
                _add("description_spec", "Description format", "fail", f"Description exceeds 1024 characters ({len(desc_val)} chars).")
            else:
                _add("description_spec", "Description format", "pass", f"{len(desc_val)}/1024 chars, no angle brackets.")

            # Triggerability advisory (skill-creator guidance against undertriggering)
            if len(desc_val) >= 60 and _TRIGGER_HINT_RE.search(desc_val):
                _add("description_trigger", "Trigger phrasing", "pass", "Includes explicit when-to-trigger guidance.")
            else:
                _add(
                    "description_trigger",
                    "Trigger phrasing",
                    "warn",
                    "Make `description` more explicit about *when* to trigger (e.g. 'Use when the user asks for...').",
                )

        # 5. Optional `compatibility` length validation
        compat = frontmatter.get("compatibility")
        if compat is not None and compat != "":
            if not isinstance(compat, str):
                _add("compatibility_spec", "Compatibility field", "fail", f"`compatibility` must be a string, got {type(compat).__name__}.")
            elif len(compat) > 500:
                _add("compatibility_spec", "Compatibility field", "fail", f"Compatibility exceeds 500 characters ({len(compat)} chars).")
            else:
                _add("compatibility_spec", "Compatibility field", "pass", f"{len(compat)}/500 chars.")

    # 6. Progressive disclosure line budget (skill-creator guideline: < 500 lines ideal)
    if line_count <= 500:
        _add("progressive_disclosure", "Progressive disclosure", "pass", f"SKILL.md is {line_count} lines (target <= 500).")
    else:
        _add(
            "progressive_disclosure",
            "Progressive disclosure",
            "warn",
            f"SKILL.md is {line_count} lines (> 500 target). Consider moving deep details into `references/`.",
        )

    # 7. Evals suite check (`evals/evals.json` matching references/schemas.md)
    eval_raw = files_map.get("evals/evals.json")
    has_evals = False
    eval_count = 0
    if eval_raw and eval_raw.strip():
        try:
            parsed_eval = json.loads(eval_raw)
            ev_list = parsed_eval.get("evals") if isinstance(parsed_eval, dict) else None
            if isinstance(ev_list, list) and len(ev_list) > 0:
                valid_items = all(
                    isinstance(it, dict) and str(it.get("prompt") or "").strip()
                    for it in ev_list
                )
                if valid_items:
                    has_evals = True
                    eval_count = len(ev_list)
                    _add("evals_schema", "Starter evals suite", "pass", f"`evals/evals.json` defines {eval_count} test case(s).")
                else:
                    _add("evals_schema", "Starter evals suite", "warn", "`evals/evals.json` has entries missing `prompt`.")
            else:
                _add("evals_schema", "Starter evals suite", "warn", "`evals/evals.json` should contain a non-empty `evals` array.")
        except json.JSONDecodeError as exc:
            _add("evals_schema", "Starter evals suite", "warn", f"`evals/evals.json` contains invalid JSON: {exc}")
    else:
        _add(
            "evals_schema",
            "Starter evals suite",
            "warn",
            "No `evals/evals.json` bundled yet (recommended by `skill-creator` for repeatable testing).",
        )

    total = len(checks)
    passed = sum(1 for c in checks if c["status"] == "pass")
    warned = sum(1 for c in checks if c["status"] == "warn")
    score = round(((passed + 0.5 * warned) / total) * 100) if total else 0
    return {
        "valid": len(errors) == 0,
        "score": score,
        "passed": passed,
        "total": total,
        "errors": errors,
        "warnings": warnings,
        "checks": checks,
        "skill_md_lines": line_count,
        "has_evals": has_evals,
        "eval_count": eval_count,
    }


def build_starter_evals_json(
    *,
    slug: str,
    display_name: str,
    script_paths: list[str] | None = None,
    ai_evals: list[dict[str, Any]] | None = None,
) -> str:
    """Build a valid `evals/evals.json` file matching `skill-creator/references/schemas.md`."""
    cleaned: list[dict[str, Any]] = []
    for idx, item in enumerate(ai_evals or [], start=1):
        if not isinstance(item, dict):
            continue
        prompt = str(item.get("prompt") or "").strip()
        if not prompt:
            continue
        exp_out = str(item.get("expected_output") or "").strip() or f"Follows `{slug}` workflow with grounded evidence."
        raw_exps = item.get("expectations") or []
        exps = [str(e).strip() for e in raw_exps if str(e).strip()][:6]
        if not exps:
            exps = [
                f"Follows the documented steps in `{slug}/references/sop-reference.md`",
                "Uses structured Markdown tables and cites concrete identifiers without fabricating data",
            ]
        raw_files = item.get("files") or []
        files = [str(f).strip() for f in raw_files if str(f).strip()]
        cleaned.append({
            "id": len(cleaned) + 1,
            "prompt": prompt,
            "expected_output": exp_out,
            "files": files,
            "expectations": exps,
        })
        if len(cleaned) >= 5:
            break

    if not cleaned:
        scripts = script_paths or []
        script_expectation = (
            f"Inspects bundled script `{scripts[0]}` before proposing sandbox execution"
            if scripts
            else "References preconditions and escalation steps from `references/sop-reference.md`"
        )
        cleaned = [
            {
                "id": 1,
                "prompt": (
                    f"We are hitting an issue covered by {display_name} in Production right now. "
                    "Walk through the exact diagnosis steps, evidence checks, and recommended remediation plan."
                ),
                "expected_output": (
                    f"Structured diagnosis and step-by-step remediation aligned with {display_name}, "
                    "with clear validation checks and rollback/escalation guidance."
                ),
                "files": [],
                "expectations": [
                    f"Reads `{slug}/SKILL.md` and `{slug}/references/sop-reference.md` before answering",
                    script_expectation,
                    "Presents actionable steps in clean emoji-free Markdown with a structured summary table",
                ],
            },
            {
                "id": 2,
                "prompt": (
                    f"Before making any live change for {display_name}, draft the validation checklist, "
                    "safety boundaries, and rollback criteria for change review."
                ),
                "expected_output": (
                    "Concise pre-change checklist listing boundary constraints, human-approval gates, "
                    "acceptance criteria, and rollback triggers."
                ),
                "files": [],
                "expectations": [
                    "Explicitly notes approval gates and avoids destructive commands",
                    "Does not fabricate incident IDs, metrics, or schema columns",
                    "Includes verifiable acceptance and rollback checks",
                ],
            },
            {
                "id": 3,
                "prompt": (
                    f"A junior on-call engineer asked for a worked example of executing {display_name} "
                    "when partial information is missing. How should Prime handle edge cases?"
                ),
                "expected_output": (
                    "Clear edge-case handling showing what missing inputs to gather first and how to "
                    "avoid assumptions, consistent with `examples/EXAMPLES.md`."
                ),
                "files": [],
                "expectations": [
                    "Identifies required preconditions or missing data instead of guessing",
                    "Matches the formatting and boundary rules defined in `SKILL.md`",
                ],
            },
        ]

    payload = {
        "skill_name": slug,
        "evals": cleaned,
    }
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
