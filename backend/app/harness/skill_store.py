"""Multi-file Agent Skill Package store, PDF/code/instructions Skill Generator, and ZIP import/export.

Follows the standard multi-file Agent Skill layout:
    <skill-slug>/
    ├── SKILL.md                 # YAML frontmatter + Workflow + Boundaries
    ├── references/
    │   ├── runtime.md           # Runtime conventions, validation, hand-over
    │   ├── sop-reference.md     # Distilled SOP / procedure reference
    │   └── provenance.md        # Source attribution & SHA-256 verification
    ├── scripts/                 # Uploaded or extracted scripts (.py, .sh, .ps1, .sql, .dql)
    ├── examples/
    │   └── EXAMPLES.md          # Worked examples for agents
    └── upstream/
        ├── SHA256SUMS           # Integrity hashes for original source files
        └── <source extracts>
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import mimetypes
import re
import shutil
import zipfile
from pathlib import Path
from typing import Any

import yaml
from pypdf import PdfReader
from sqlmodel import Session, col, select

from ..models import SkillFile, SkillPackage, User, iso_utc, utcnow
from .curated_skills_pack import build_curated_skill_defaults
from .dynatrace_skill_pack import (
    DYNATRACE_SKILL_SLUG,
    build_dynatrace_skill_default,
    read_vendored_dynatrace_file,
)
from .gsap_skill_pack import build_gsap_motion_studio_default
from .providers import ProviderError, get_provider_registry
from .skill_creator_pack import (
    SKILL_CREATOR_DISTILL_GUIDE,
    build_skill_creator_default,
    build_starter_evals_json,
    validate_skill_files,
)

SKILLS_ROOT = Path(__file__).resolve().parents[2] / "skills_store"

_CODE_EXTS = {
    ".py", ".sh", ".bash", ".zsh", ".ps1", ".psm1", ".sql", ".dql",
    ".js", ".jsx", ".ts", ".tsx", ".java", ".go", ".rb", ".yaml", ".yml", ".json", ".toml",
}
_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n?", flags=re.DOTALL)


def slugify_skill(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (name or "").strip().lower()).strip("-")
    return slug[:64] or "custom-skill"


def normalize_skill_path(raw: str) -> str:
    cleaned = (raw or "").replace("\\", "/").strip().lstrip("/")
    if not cleaned or "\x00" in cleaned:
        raise ValueError("File path cannot be empty.")
    parts: list[str] = []
    for seg in cleaned.split("/"):
        if not seg or seg == ".":
            continue
        if seg == "..":
            raise ValueError("Path traversal ('..') is not allowed in skill files.")
        safe_seg = re.sub(r"[^A-Za-z0-9._ -]", "_", seg).strip()
        if not safe_seg:
            raise ValueError(f"Invalid path segment: {seg!r}")
        parts.append(safe_seg)
    if not parts:
        raise ValueError("Invalid skill file path.")
    return "/".join(parts)


def guess_mime(path: str) -> str:
    ext = Path(path).suffix.lower()
    if ext == ".md":
        return "text/markdown"
    if ext in (".sql", ".dql"):
        return "text/x-sql"
    if ext in (".py", ".sh", ".ps1", ".ts", ".tsx", ".js", ".yaml", ".yml", ".toml"):
        return "text/plain"
    if ext == ".json":
        return "application/json"
    if ext == ".csv":
        return "text/csv"
    guessed, _ = mimetypes.guess_type(path)
    return guessed or "text/plain"


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def parse_skill_frontmatter(md_text: str) -> tuple[dict[str, Any], str]:
    match = _FRONTMATTER_RE.match(md_text or "")
    if not match:
        return {}, md_text or ""
    raw_yaml = match.group(1)
    body = (md_text or "")[match.end():]
    try:
        parsed = yaml.safe_load(raw_yaml)
        return (parsed if isinstance(parsed, dict) else {}), body
    except Exception:
        return {}, body


def _ensure_unique_slug(session: Session, base_slug: str) -> str:
    candidate = base_slug
    idx = 2
    while session.exec(select(SkillPackage).where(SkillPackage.slug == candidate)).first():
        candidate = f"{base_slug[:56]}-{idx}"
        idx += 1
    return candidate


def sync_skill_to_disk(session: Session, skill: SkillPackage) -> Path:
    """Mirror a SkillPackage's files cleanly into backend/skills_store/<slug>/."""
    target_dir = SKILLS_ROOT / skill.slug
    target_dir.parent.mkdir(parents=True, exist_ok=True)
    if target_dir.exists():
        shutil.rmtree(target_dir, ignore_errors=True)
    target_dir.mkdir(parents=True, exist_ok=True)
    files = session.exec(
        select(SkillFile).where(SkillFile.skill_id == skill.id).order_by(col(SkillFile.path))
    ).all()
    for f in files:
        dest = target_dir / f.path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(f.content, encoding="utf-8")
    return target_dir


def extract_uploaded_source(filename: str, raw_bytes: bytes) -> dict[str, Any]:
    """Extract readable text and metadata from an uploaded PDF SOP, code file, or document."""
    safe_name = Path(filename or "source.txt").name
    safe_name = re.sub(r"[^A-Za-z0-9._ -]", "_", safe_name) or "source.txt"
    ext = Path(safe_name).suffix.lower()
    raw_sha = hashlib.sha256(raw_bytes).hexdigest()

    if ext == ".pdf":
        pages_text: list[str] = []
        page_count = 0
        try:
            reader = PdfReader(io.BytesIO(raw_bytes))
            page_count = len(reader.pages)
            for idx, page in enumerate(reader.pages, start=1):
                extracted = (page.extract_text() or "").strip()
                if extracted:
                    pages_text.append(f"### Page {idx}\n\n{extracted}")
        except Exception as exc:
            pages_text.append(f"_PDF extraction note: {exc}_")
        combined = "\n\n".join(pages_text).strip() or (
            "_PDF contained no extractable text layer (possibly scanned image). Add key steps in raw instructions or edit references/sop-reference.md._"
        )
        return {
            "filename": safe_name,
            "kind": "pdf",
            "pages": page_count,
            "size_bytes": len(raw_bytes),
            "sha256": raw_sha,
            "text": combined,
        }

    decoded = raw_bytes.decode("utf-8", errors="replace")
    kind = "script" if ext in _CODE_EXTS else "doc"
    return {
        "filename": safe_name,
        "kind": kind,
        "pages": 0,
        "size_bytes": len(raw_bytes),
        "sha256": raw_sha,
        "text": decoded,
    }


async def _ai_distill_skill(
    model_ref: str | None,
    display_name: str,
    slug: str,
    raw_instructions: str,
    sources: list[dict[str, Any]],
    target_agents: list[str],
) -> dict[str, Any] | None:
    """Optionally use the active LLM provider to distill uploaded SOP/code into structured skill sections."""
    registry = get_provider_registry()
    chosen_model = model_ref or registry.default_model
    if not chosen_model:
        return None

    source_snippets: list[str] = []
    for src in sources[:6]:
        snippet = src["text"][:3500]
        source_snippets.append(f"### Source ({src['kind']}): {src['filename']}\n{snippet}")

    prompt = (
        f"You are an enterprise Agent Skill Architect creating a standardized multi-file skill package named `{display_name}` (slug `{slug}`).\n"
        f"Target agents: {', '.join(target_agents) or 'prime'}.\n\n"
        f"{SKILL_CREATOR_DISTILL_GUIDE}\n\n"
        f"RAW ADMIN INSTRUCTIONS:\n{raw_instructions[:3000] or '(none)'}\n\n"
        f"UPLOADED SOURCES:\n" + ("\n\n".join(source_snippets) or "(none)") + "\n\n"
        "Return ONLY valid JSON with these exact keys (no markdown fences, no emojis, no `<` or `>` in description):\n"
        "{\n"
        '  "description": "Pushy 2-3 sentence trigger and capability description (<= 1024 chars, NO angle brackets) stating both what this skill does AND the exact user phrases/contexts when agents should activate it.",\n'
        '  "display_description": "1-sentence concise summary for UI cards.",\n'
        '  "workflow_steps": ["Imperative step 1 explaining why...", "Step 2...", "Step 3...", "Step 4..."],\n'
        '  "boundaries": ["Boundary rule 1 with brief rationale...", "Boundary rule 2...", "Boundary rule 3..."],\n'
        '  "sop_markdown": "Clean structured Markdown SOP distilled from the sources with headings, tables, output format template, and checklists.",\n'
        '  "examples_markdown": "2 worked operational examples showing realistic user request -> tool/script steps -> clean expected output.",\n'
        '  "evals": [\n'
        '    {"prompt": "Realistic engineer prompt 1...", "expected_output": "Success summary...", "expectations": ["Verifiable assertion 1", "Verifiable assertion 2"]},\n'
        '    {"prompt": "Realistic engineer prompt 2...", "expected_output": "Success summary...", "expectations": ["Verifiable assertion 1", "Verifiable assertion 2"]},\n'
        '    {"prompt": "Realistic edge-case prompt 3...", "expected_output": "Success summary...", "expectations": ["Verifiable assertion 1", "Verifiable assertion 2"]}\n'
        "  ]\n"
        "}"
    )

    try:
        from ..config import get_settings
        from .copilot_sdk_runtime import _ollama_reasoning_effort, _strip_think_tags, ensure_copilot_client
        from .file_store import get_workspace_root
        from .providers import ProviderRegistry

        is_mocked_stream = (
            "stream_chat" in registry.__dict__
            or type(registry).stream_chat is not ProviderRegistry.stream_chat
        )
        if get_settings().harness_engine == "copilot-sdk" and not is_mocked_stream:
            import uuid

            byok = registry.build_copilot_byok_config(chosen_model)
            client = await ensure_copilot_client()
            tmp_dir = (get_workspace_root() / f"skill_gen_{slug}_{uuid.uuid4().hex[:8]}").resolve()
            tmp_dir.mkdir(parents=True, exist_ok=True)
            (tmp_dir / "context.md").write_text(
                f"# Skill Generation Context ({slug})\n\n- Display Name: {display_name}\n- Sources: {len(sources)}\n",
                encoding="utf-8",
            )
            sdk_sess = await client.create_session(
                model=byok["model_id"],
                provider=byok["provider_config"],  # type: ignore[arg-type]
                tools=[],
                available_tools=[],
                working_directory=str(tmp_dir),
                enable_skills=False,
                system_message={"mode": "replace", "content": "Return strict JSON only. No emojis. No prose outside JSON."},
                reasoning_effort=_ollama_reasoning_effort(byok),
                streaming=False,
            )
            try:
                reply = await sdk_sess.send_and_wait(prompt, timeout=30.0)
                raw_out = _strip_think_tags(str(getattr(getattr(reply, "data", None), "content", "") or "")).strip()
            finally:
                try:
                    await sdk_sess.disconnect()
                except Exception:
                    pass
        else:
            chunks: list[str] = []

            async def _collect() -> str:
                async for ev in registry.stream_chat(
                    chosen_model,
                    [
                        {"role": "system", "content": "Return strict JSON only. No emojis. No prose outside JSON."},
                        {"role": "user", "content": prompt},
                    ],
                    tools=None,
                ):
                    if ev["type"] == "token":
                        chunks.append(ev["text"])
                return "".join(chunks).strip()

            raw_out = await asyncio.wait_for(_collect(), timeout=22.0)

        # Strip optional ```json fences
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_out.strip(), flags=re.IGNORECASE)
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start == -1 or end == -1:
            return None
        parsed = json.loads(cleaned[start : end + 1])
        return parsed if isinstance(parsed, dict) else None
    except (ProviderError, asyncio.TimeoutError, json.JSONDecodeError, Exception):
        return None


def _rebuild_upstream_sha256sums(files_map: dict[str, str]) -> str:
    lines: list[str] = []
    for path in sorted(files_map.keys()):
        if path.startswith("upstream/") and path != "upstream/SHA256SUMS":
            lines.append(f"{sha256_text(files_map[path])}  {path}")
    return ("\n".join(lines) + "\n") if lines else ""


def _build_skill_md(
    *,
    slug: str,
    display_name: str,
    description: str,
    display_description: str,
    compatibility: str,
    license_str: str,
    author: str,
    source_label: str,
    scope: str,
    target_agents: list[str],
    workflow_steps: list[str],
    boundaries: list[str],
    script_paths: list[str],
) -> str:
    frontmatter_obj = {
        "name": slug,
        "description": description,
        "compatibility": compatibility,
        "license": license_str,
        "metadata": {
            "author": author,
            "source": source_label,
            "adapter-version": "1.0.0",
            "optimus": {
                "display_name": display_name,
                "display_description": display_description,
                "scope": scope,
                "target_agents": target_agents,
            },
        },
    }
    fm_yaml = yaml.safe_dump(frontmatter_obj, sort_keys=False, allow_unicode=True, width=100).strip()

    wf_lines = "\n".join(f"{i}. {step}" for i, step in enumerate(workflow_steps, start=1))
    bd_lines = "\n".join(f"- {b}" for b in boundaries)
    scripts_section = ""
    if script_paths:
        scripts_section = (
            "\n## Bundled Scripts\n\n"
            + "\n".join(f"- `{p}` — Inspect with `read_skill_file` before running inside the session sandbox." for p in script_paths)
            + "\n"
        )

    return (
        f"---\n{fm_yaml}\n---\n\n"
        f"# {display_name}\n\n"
        f"{display_description}\n\n"
        f"## Workflow\n\n"
        f"{wf_lines}\n"
        f"{scripts_section}\n"
        f"## Boundaries\n\n"
        f"{bd_lines}\n"
    )


def _save_skill_package_files(
    session: Session,
    *,
    slug: str,
    display_name: str,
    description: str,
    compatibility: str,
    license_str: str,
    scope: str,
    scope_team_id: int | None,
    scope_app_id: int | None,
    target_agents: list[str],
    metadata_json: dict[str, Any],
    source_summary: str,
    created_by: str,
    files_map: dict[str, str],
    version: str = "1.0.0",
) -> SkillPackage:
    skill = SkillPackage(
        slug=slug,
        name=slug,
        display_name=display_name or slug,
        description=description,
        compatibility=compatibility,
        license=license_str or "Pfizer Internal",
        version=version or "1.0.0",
        scope=scope if scope in ("global", "team", "app") else "global",
        scope_team_id=scope_team_id,
        scope_app_id=scope_app_id,
        target_agents=list(target_agents),
        enabled=True,
        metadata_json=metadata_json,
        source_summary=source_summary,
        created_by=created_by,
    )
    session.add(skill)
    session.commit()
    session.refresh(skill)

    for raw_path, content in sorted(files_map.items()):
        norm = normalize_skill_path(raw_path)
        session.add(
            SkillFile(
                skill_id=skill.id,
                path=norm,
                content=content,
                mime_type=guess_mime(norm),
                size_bytes=len(content.encode("utf-8")),
                sha256=sha256_text(content),
            )
        )
    session.commit()
    sync_skill_to_disk(session, skill)
    return skill


async def generate_skill_package(
    session: Session,
    user: User,
    *,
    name: str,
    description: str = "",
    raw_instructions: str = "",
    uploaded_files: list[tuple[str, bytes]] | None = None,
    scope: str = "global",
    scope_team_id: int | None = None,
    scope_app_id: int | None = None,
    target_agents: list[str] | None = None,
    license_str: str = "Pfizer Internal",
    use_ai: bool = True,
    model_ref: str | None = None,
) -> SkillPackage:
    """Generate a complete multi-file standard Skill Package from PDF SOPs, code, and raw instructions."""
    display_name = (name or "").strip() or "Untitled Skill"
    slug = _ensure_unique_slug(session, slugify_skill(display_name))
    agents_list = [a.strip() for a in (target_agents or ["prime"]) if a.strip()] or ["prime"]

    extracted_sources = [extract_uploaded_source(fn, data) for fn, data in (uploaded_files or [])]
    ai_out = (
        await _ai_distill_skill(model_ref, display_name, slug, raw_instructions, extracted_sources, agents_list)
        if use_ai
        else None
    )

    files_map: dict[str, str] = {}
    script_paths: list[str] = []
    source_labels: list[str] = []

    # 1. Place uploaded scripts into scripts/ AND vendor raw source extracts into upstream/
    sop_blocks: list[str] = []
    if raw_instructions.strip():
        source_labels.append("raw-instructions.md")
        files_map["upstream/raw-instructions.md"] = raw_instructions.strip() + "\n"
        sop_blocks.append(f"## Admin Instructions\n\n{raw_instructions.strip()}")

    for src in extracted_sources:
        fname = src["filename"]
        source_labels.append(fname)
        if src["kind"] == "script":
            script_path = normalize_skill_path(f"scripts/{fname}")
            files_map[script_path] = src["text"]
            script_paths.append(script_path)
            files_map[normalize_skill_path(f"upstream/{fname}")] = src["text"]
            ext_lang = Path(fname).suffix.lstrip(".") or "text"
            sop_blocks.append(
                f"## Script Reference: `{fname}`\n\n"
                f"Stored at `{script_path}` ({src['size_bytes']} bytes, SHA-256 `{src['sha256'][:12]}`).\n\n"
                f"```{ext_lang}\n{src['text'][:3000]}\n```"
            )
        elif src["kind"] == "pdf":
            stem = Path(fname).stem
            upstream_extract = normalize_skill_path(f"upstream/{stem}.extracted.md")
            header = f"# Extracted PDF SOP: {fname}\n\n- Pages: {src['pages']}\n- Original PDF SHA-256: `{src['sha256']}`\n\n"
            files_map[upstream_extract] = header + src["text"] + "\n"
            sop_blocks.append(f"## PDF SOP Extract: {fname} ({src['pages']} page(s))\n\n{src['text']}")
        else:
            files_map[normalize_skill_path(f"upstream/{fname}")] = src["text"]
            sop_blocks.append(f"## Reference Document: {fname}\n\n{src['text']}")

    # 2. references/sop-reference.md
    if ai_out and isinstance(ai_out.get("sop_markdown"), str) and ai_out["sop_markdown"].strip():
        sop_md = (
            f"# {display_name} — Operating Procedure Reference\n\n"
            f"{ai_out['sop_markdown'].strip()}\n"
        )
        if sop_blocks:
            sop_md += "\n---\n\n## Source Extracts\n\n" + "\n\n".join(sop_blocks) + "\n"
    else:
        sop_md = (
            f"# {display_name} — Operating Procedure Reference\n\n"
            + ("\n\n".join(sop_blocks) if sop_blocks else "No source documents attached yet. Edit this file in the Skill Browser to add SOP procedures.")
            + "\n"
        )
    files_map["references/sop-reference.md"] = sop_md

    # 3. references/runtime.md
    files_map["references/runtime.md"] = (
        f"# {display_name}: Optimus Runtime Guide\n\n"
        "The skill directory is read-only during agent execution. Read files progressively with `read_skill_file(skill_slug, path)`.\n\n"
        "## Output & Sandbox Rules\n\n"
        "- Write any generated reports, CSV exports, SQL scripts, or artifacts using `write_session_file(filename, content, description)`.\n"
        "- When running bundled scripts from `scripts/`, execute inside the isolated session sandbox via `run_python_script` or `run_shell_command`.\n"
        "- Destructive commands are always blocked; non-destructive scripts and ServiceNow writes pause for explicit human approval (`Allow Once` / `Allow for Session` / `Reject`).\n\n"
        "## Validation Before Hand-over\n\n"
        "1. Verify every cited incident ID, change ID, table column, or metric came directly from tool output.\n"
        "2. Confirm output follows Formatting Agent standards (no emojis, clean Markdown tables, copyable code blocks).\n"
        "3. Confirm any generated deliverable files appear in the conversation `Files` tab.\n"
    )

    # 4. examples/EXAMPLES.md
    if ai_out and isinstance(ai_out.get("examples_markdown"), str) and ai_out["examples_markdown"].strip():
        examples_md = f"# {display_name} — Worked Examples\n\n{ai_out['examples_markdown'].strip()}\n"
    else:
        script_hint = f"Inspect `{script_paths[0]}` and validate parameters before execution." if script_paths else "Follow the decision steps in `references/sop-reference.md`."
        examples_md = (
            f"# {display_name} — Worked Examples\n\n"
            f"## Example 1: Standard Execution\n\n"
            f"**User Request:** Apply the `{slug}` procedure to the active application.\n\n"
            f"**Agent Workflow:**\n"
            f"1. Read `SKILL.md` and `references/sop-reference.md` via `read_skill_file`.\n"
            f"2. {script_hint}\n"
            f"3. Present findings in a structured Markdown table with concrete record IDs and exportable files.\n"
        )
    files_map["examples/EXAMPLES.md"] = examples_md

    # 4b. evals/evals.json (conforming to skill-creator/references/schemas.md)
    ai_evals = ai_out.get("evals") if ai_out and isinstance(ai_out.get("evals"), list) else None
    files_map["evals/evals.json"] = build_starter_evals_json(
        slug=slug,
        display_name=display_name,
        script_paths=script_paths,
        ai_evals=ai_evals,
    )

    # 5. upstream/SHA256SUMS + references/provenance.md
    sha_manifest = _rebuild_upstream_sha256sums(files_map)
    if sha_manifest:
        files_map["upstream/SHA256SUMS"] = sha_manifest

    prov_lines = [
        f"# {display_name} Provenance",
        "",
        f"- Generated by: {user.name} ({user.email})",
        f"- Generated at: {iso_utc(utcnow())}",
        f"- Scope: `{scope}`",
        f"- Target agents: {', '.join(f'`{a}`' for a in agents_list)}",
        "- Authoring standard: `skill-creator` v1 (frontmatter spec + progressive disclosure + `evals/evals.json`)",
        f"- Synthesis mode: {'AI-assisted (`skill-creator` guide) + deterministic spec validator' if ai_out else 'Deterministic `skill-creator` structured package generator'}",
        f"- License: {license_str}",
        "",
        "## Uploaded Source Inventory",
        "",
    ]
    if extracted_sources:
        prov_lines.append("| Source File | Type | Bytes | Original SHA-256 |")
        prov_lines.append("| --- | --- | ---: | --- |")
        for src in extracted_sources:
            prov_lines.append(f"| `{src['filename']}` | {src['kind'].upper()} | {src['size_bytes']} | `{src['sha256'][:16]}...` |")
    else:
        prov_lines.append("- Authored directly from Admin raw instructions (no binary attachments).")
    prov_lines.extend([
        "",
        "Original text/code extracts are preserved under `upstream/` with full SHA-256 digests recorded in `upstream/SHA256SUMS`.",
        "",
    ])
    files_map["references/provenance.md"] = "\n".join(prov_lines)

    # 6. Top-level SKILL.md entry point (strictly validated per skill-creator/scripts/quick_validate.py)
    raw_final_desc = (
        description.strip()
        or (str(ai_out.get("description") or "").strip() if ai_out else "")
        or (
            f"Apply Pfizer Digital's {display_name} standard operating procedure, reference guidelines, and bundled scripts. "
            f"Use this skill whenever the user asks about {display_name}, related troubleshooting, validation checks, or remediation workflows."
        )
    )
    final_desc = raw_final_desc.replace("<", "").replace(">", "").strip()[:1024]
    display_desc = (
        (str(ai_out.get("display_description") or "").strip() if ai_out else "")
        or (final_desc[:160] + ("..." if len(final_desc) > 160 else ""))
    )
    workflow_steps = (
        [str(s).strip() for s in (ai_out.get("workflow_steps") or []) if str(s).strip()]
        if ai_out and isinstance(ai_out.get("workflow_steps"), list)
        else []
    ) or [
        "Read `references/sop-reference.md` in full to confirm exact operating steps, preconditions, and escalation paths.",
        "Read `references/runtime.md` for sandbox output conventions, approval gates, and validation checks.",
        *(
            [f"Review bundled script(s) ({', '.join(f'`{p}`' for p in script_paths)}) before proposing sandbox execution."]
            if script_paths
            else []
        ),
        "Inspect `examples/EXAMPLES.md` for output formatting patterns and edge-case handling.",
        "Deliver crisp, emoji-free executive Markdown with structured tables and downloadable artifacts where applicable.",
    ]
    boundaries = (
        [str(b).strip() for b in (ai_out.get("boundaries") or []) if str(b).strip()]
        if ai_out and isinstance(ai_out.get("boundaries"), list)
        else []
    ) or [
        "Never run destructive shell, SQL, or system commands.",
        "Always pause for explicit human approval (Allow Once / Allow for Session / Reject) before running sandbox scripts or writing to ServiceNow.",
        "Do not fabricate incident IDs, metrics, database rows, or policy rules not present in the SOP or tool output.",
    ]
    compatibility = (
        f"Optimus Prime Multi-Agent Harness ({', '.join(agents_list)}). "
        "Progressive-disclosure skill package readable via `read_skill_file`."
    )
    source_summary = ", ".join(source_labels) if source_labels else "Admin Skill Generator"

    files_map["SKILL.md"] = _build_skill_md(
        slug=slug,
        display_name=display_name,
        description=final_desc,
        display_description=display_desc,
        compatibility=compatibility,
        license_str=license_str,
        author=f"{user.name} ({user.email})",
        source_label=source_summary,
        scope=scope,
        target_agents=agents_list,
        workflow_steps=workflow_steps,
        boundaries=boundaries,
        script_paths=script_paths,
    )

    fm, _ = parse_skill_frontmatter(files_map["SKILL.md"])
    return _save_skill_package_files(
        session,
        slug=slug,
        display_name=display_name,
        description=final_desc,
        compatibility=compatibility,
        license_str=license_str,
        scope=scope,
        scope_team_id=scope_team_id,
        scope_app_id=scope_app_id,
        target_agents=agents_list,
        metadata_json=fm.get("metadata") if isinstance(fm.get("metadata"), dict) else {},
        source_summary=source_summary,
        created_by=user.email,
        files_map=files_map,
    )


def import_skill_zip(
    session: Session,
    user: User,
    zip_bytes: bytes,
    filename: str = "skill.zip",
    scope: str = "global",
    target_agents: list[str] | None = None,
) -> SkillPackage:
    """Import a standard multi-file Skill Package (.zip, e.g. json-canvas.zip) into Optimus."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(zip_bytes))
    except zipfile.BadZipFile as exc:
        raise ValueError("Uploaded file is not a valid ZIP archive.") from exc

    raw_entries: dict[str, str] = {}
    with zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            name = info.filename.replace("\\", "/")
            if name.startswith("__MACOSX/") or name.endswith(".DS_Store") or "/.DS_Store" in name:
                continue
            raw_entries[name] = zf.read(info.filename).decode("utf-8", errors="replace")

    if not raw_entries:
        raise ValueError("ZIP archive contains no readable files.")

    # Strip common single top-level wrapper folder OR plugin-style `skills/<slug>/SKILL.md` archive root
    keys = list(raw_entries.keys())
    if "SKILL.md" not in raw_entries:
        top_dirs = {k.split("/", 1)[0] for k in keys if "/" in k}
        if len(top_dirs) == 1:
            prefix = next(iter(top_dirs)) + "/"
            if all(k.startswith(prefix) for k in keys):
                raw_entries = {k[len(prefix):]: v for k, v in raw_entries.items()}
                keys = list(raw_entries.keys())

    if "SKILL.md" not in raw_entries:
        # Support Claude/plugin-style bundles (e.g. `.claude-plugin/plugin.json` + `skills/<name>/SKILL.md`)
        skill_md_candidates = sorted(
            [k for k in keys if k == "SKILL.md" or k.endswith("/SKILL.md")],
            key=lambda p: (p.count("/"), len(p)),
        )
        if skill_md_candidates:
            chosen_md = skill_md_candidates[0]
            skill_prefix = chosen_md[: -len("SKILL.md")]
            scoped_entries = {
                k[len(skill_prefix):]: v
                for k, v in raw_entries.items()
                if k.startswith(skill_prefix) and k[len(skill_prefix):]
            }
            if "SKILL.md" in scoped_entries:
                raw_entries = scoped_entries

    if "SKILL.md" not in raw_entries:
        raise ValueError("ZIP package must contain a SKILL.md file (at root, inside <folder>/, or inside skills/<name>/).")

    files_map: dict[str, str] = {}
    for k, v in raw_entries.items():
        files_map[normalize_skill_path(k)] = v

    fm, _ = parse_skill_frontmatter(files_map["SKILL.md"])
    meta = fm.get("metadata") if isinstance(fm.get("metadata"), dict) else {}
    opt_meta = meta.get("optimus") if isinstance(meta.get("optimus"), dict) else {}
    pplx_meta = meta.get("perplexity") if isinstance(meta.get("perplexity"), dict) else {}

    raw_name = str(fm.get("name") or Path(filename).stem or "imported-skill").strip()
    display_name = str(
        opt_meta.get("display_name")
        or pplx_meta.get("display_name")
        or raw_name.replace("-", " ").title()
    ).strip()
    slug = _ensure_unique_slug(session, slugify_skill(raw_name))
    description = str(fm.get("description") or pplx_meta.get("display_description") or f"Imported skill package: {display_name}").strip()
    compatibility = str(fm.get("compatibility") or "Optimus Prime Multi-Agent Harness").strip()
    license_str = str(fm.get("license") or "See upstream/LICENSE").strip()
    agents_list = target_agents or (
        opt_meta.get("target_agents") if isinstance(opt_meta.get("target_agents"), list) else ["prime"]
    )

    return _save_skill_package_files(
        session,
        slug=slug,
        display_name=display_name,
        description=description,
        compatibility=compatibility,
        license_str=license_str,
        scope=str(opt_meta.get("scope") or scope or "global"),
        scope_team_id=None,
        scope_app_id=None,
        target_agents=[str(a) for a in agents_list] or ["prime"],
        metadata_json=meta,
        source_summary=f"Imported ZIP ({Path(filename).name})",
        created_by=user.email,
        files_map=files_map,
    )


def export_skill_zip(session: Session, skill: SkillPackage) -> bytes:
    """Pack a SkillPackage into a standard .zip archive matching the multi-file skill format."""
    files = session.exec(
        select(SkillFile).where(SkillFile.skill_id == skill.id).order_by(col(SkillFile.path))
    ).all()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for f in files:
            zf.writestr(f.path, f.content.encode("utf-8"))
    return buf.getvalue()


def upsert_skill_file(session: Session, skill: SkillPackage, raw_path: str, content: str) -> SkillFile:
    """Create or update a file inside a SkillPackage, syncing frontmatter & SHA256SUMS."""
    path = normalize_skill_path(raw_path)
    existing = session.exec(
        select(SkillFile).where(SkillFile.skill_id == skill.id, SkillFile.path == path)
    ).first()
    digest = sha256_text(content)
    size_b = len(content.encode("utf-8"))

    if existing:
        existing.content = content
        existing.mime_type = guess_mime(path)
        existing.size_bytes = size_b
        existing.sha256 = digest
        existing.updated_at = utcnow()
        session.add(existing)
        row = existing
    else:
        row = SkillFile(
            skill_id=skill.id,
            path=path,
            content=content,
            mime_type=guess_mime(path),
            size_bytes=size_b,
            sha256=digest,
        )
        session.add(row)

    # Keep SkillPackage metadata synced if SKILL.md YAML frontmatter was edited
    if path == "SKILL.md":
        fm, _ = parse_skill_frontmatter(content)
        if isinstance(fm.get("description"), str) and fm["description"].strip():
            skill.description = fm["description"].strip()
        if isinstance(fm.get("compatibility"), str) and fm["compatibility"].strip():
            skill.compatibility = fm["compatibility"].strip()
        if isinstance(fm.get("license"), str) and fm["license"].strip():
            skill.license = fm["license"].strip()
        if isinstance(fm.get("metadata"), dict):
            skill.metadata_json = fm["metadata"]
            opt = fm["metadata"].get("optimus")
            if isinstance(opt, dict) and isinstance(opt.get("display_name"), str) and opt["display_name"].strip():
                skill.display_name = opt["display_name"].strip()

    skill.updated_at = utcnow()
    session.add(skill)
    session.commit()
    session.refresh(row)

    # Refresh upstream/SHA256SUMS whenever an upstream file is edited
    if path.startswith("upstream/") and path != "upstream/SHA256SUMS":
        all_files = session.exec(select(SkillFile).where(SkillFile.skill_id == skill.id)).all()
        manifest = _rebuild_upstream_sha256sums({f.path: f.content for f in all_files})
        if manifest:
            sums = next((f for f in all_files if f.path == "upstream/SHA256SUMS"), None)
            if sums:
                sums.content = manifest
                sums.size_bytes = len(manifest.encode("utf-8"))
                sums.sha256 = sha256_text(manifest)
                sums.updated_at = utcnow()
                session.add(sums)
            else:
                session.add(SkillFile(
                    skill_id=skill.id,
                    path="upstream/SHA256SUMS",
                    content=manifest,
                    mime_type="text/plain",
                    size_bytes=len(manifest.encode("utf-8")),
                    sha256=sha256_text(manifest),
                ))
            session.commit()

    sync_skill_to_disk(session, skill)
    return row


def delete_skill_file(session: Session, skill: SkillPackage, raw_path: str) -> None:
    path = normalize_skill_path(raw_path)
    if path == "SKILL.md":
        raise ValueError("Top-level SKILL.md is required and cannot be deleted.")
    row = session.exec(
        select(SkillFile).where(SkillFile.skill_id == skill.id, SkillFile.path == path)
    ).first()
    if not row:
        raise KeyError(f"File '{path}' not found in skill '{skill.slug}'.")
    session.delete(row)
    skill.updated_at = utcnow()
    session.add(skill)
    session.commit()
    sync_skill_to_disk(session, skill)


def skill_summary_view(session: Session, skill: SkillPackage) -> dict[str, Any]:
    files = session.exec(
        select(SkillFile).where(SkillFile.skill_id == skill.id).order_by(col(SkillFile.path))
    ).all()
    return {
        "id": skill.id,
        "slug": skill.slug,
        "name": skill.name,
        "display_name": skill.display_name or skill.slug,
        "description": skill.description,
        "compatibility": skill.compatibility,
        "license": skill.license,
        "version": skill.version,
        "scope": skill.scope,
        "scope_team_id": skill.scope_team_id,
        "scope_app_id": skill.scope_app_id,
        "target_agents": skill.target_agents or [],
        "enabled": skill.enabled,
        "source_summary": skill.source_summary,
        "created_by": skill.created_by,
        "file_count": len(files),
        "file_paths": [f.path for f in files],
        "created_at": iso_utc(skill.created_at),
        "updated_at": iso_utc(skill.updated_at),
    }


def validate_skill_package(session: Session, skill: SkillPackage) -> dict[str, Any]:
    """Run `skill-creator` quick_validate + progressive-disclosure + evals checks against a SkillPackage."""
    files = session.exec(
        select(SkillFile).where(SkillFile.skill_id == skill.id).order_by(col(SkillFile.path))
    ).all()
    return validate_skill_files({f.path: f.content for f in files})


async def optimize_skill_description(
    session: Session,
    skill: SkillPackage,
    *,
    model_ref: str | None = None,
    use_ai: bool = True,
    apply: bool = True,
) -> dict[str, Any]:
    """Optimize a skill's YAML frontmatter trigger description and write `evals/trigger-evals.json`
    following the `skill-creator` Description Optimization guide (no angle brackets, <= 1024 chars,
    explicitly addressing undertriggering with realistic should-trigger / should-not-trigger queries).
    """
    files = session.exec(
        select(SkillFile).where(SkillFile.skill_id == skill.id).order_by(col(SkillFile.path))
    ).all()
    fmap = {f.path: f.content for f in files}
    skill_md = fmap.get("SKILL.md", "")
    fm, body = parse_skill_frontmatter(skill_md)
    original_desc = str(fm.get("description") or skill.description or "").strip()
    sop_excerpt = (fmap.get("references/sop-reference.md") or "")[:1800]

    suggested_desc = ""
    rationale = ""
    trigger_evals: list[dict[str, Any]] = []
    used_ai = False

    registry = get_provider_registry()
    chosen_model = (model_ref or registry.default_model) if use_ai else ""
    if use_ai and chosen_model:
        prompt = (
            f"You are applying the official `skill-creator` Description Optimization workflow to skill `{skill.slug}` ({skill.display_name}).\n"
            f"CURRENT DESCRIPTION:\n{original_desc}\n\n"
            f"SKILL.MD EXCERPT:\n{body[:2400]}\n\n"
            f"SOP REFERENCE EXCERPT:\n{sop_excerpt}\n\n"
            "Rules:\n"
            "- Write an improved `description` (<= 900 chars, NO `<` or `>` characters, no emojis) describing BOTH what the skill does AND specific triggers/phrases so agents do NOT undertrigger.\n"
            "- Generate 6 realistic trigger eval queries: 3 with `should_trigger: true` (varied natural phrasing, implicit & explicit needs) and 3 near-miss negatives with `should_trigger: false`.\n"
            "Return ONLY strict JSON:\n"
            '{"description": "...", "rationale": "...", "trigger_evals": [{"query": "...", "should_trigger": true}]}'
        )
        try:
            from ..config import get_settings
            from .copilot_sdk_runtime import _ollama_reasoning_effort, _strip_think_tags, ensure_copilot_client
            from .file_store import get_workspace_root
            from .providers import ProviderRegistry

            is_mocked_stream = (
                "stream_chat" in registry.__dict__
                or type(registry).stream_chat is not ProviderRegistry.stream_chat
            )
            raw_out = ""
            if get_settings().harness_engine == "copilot-sdk" and not is_mocked_stream:
                import uuid

                byok = registry.build_copilot_byok_config(chosen_model)
                client = await ensure_copilot_client()
                tmp_dir = (get_workspace_root() / f"skill_opt_{skill.slug}_{uuid.uuid4().hex[:8]}").resolve()
                tmp_dir.mkdir(parents=True, exist_ok=True)
                sdk_sess = await client.create_session(
                    model=byok["model_id"],
                    provider=byok["provider_config"],  # type: ignore[arg-type]
                    tools=[],
                    available_tools=[],
                    working_directory=str(tmp_dir),
                    enable_skills=False,
                    system_message={"mode": "replace", "content": "Return strict JSON only. No prose outside JSON."},
                    reasoning_effort=_ollama_reasoning_effort(byok),
                    streaming=False,
                )
                try:
                    reply = await sdk_sess.send_and_wait(prompt, timeout=28.0)
                    raw_out = _strip_think_tags(str(getattr(getattr(reply, "data", None), "content", "") or "")).strip()
                finally:
                    try:
                        await sdk_sess.disconnect()
                    except Exception:
                        pass
            else:
                chunks: list[str] = []

                async def _collect() -> str:
                    async for ev in registry.stream_chat(
                        chosen_model,
                        [
                            {"role": "system", "content": "Return strict JSON only. No prose outside JSON."},
                            {"role": "user", "content": prompt},
                        ],
                        tools=None,
                    ):
                        if ev["type"] == "token":
                            chunks.append(ev["text"])
                    return "".join(chunks).strip()

                raw_out = await asyncio.wait_for(_collect(), timeout=20.0)

            cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_out.strip(), flags=re.IGNORECASE)
            s_idx, e_idx = cleaned.find("{"), cleaned.rfind("}")
            if s_idx != -1 and e_idx != -1:
                parsed = json.loads(cleaned[s_idx : e_idx + 1])
                if isinstance(parsed, dict) and str(parsed.get("description") or "").strip():
                    suggested_desc = str(parsed["description"]).replace("<", "").replace(">", "").strip()[:1024]
                    rationale = str(parsed.get("rationale") or "").strip()
                    raw_te = parsed.get("trigger_evals")
                    if isinstance(raw_te, list):
                        for row in raw_te[:12]:
                            if isinstance(row, dict) and str(row.get("query") or "").strip():
                                trigger_evals.append({
                                    "query": str(row["query"]).strip(),
                                    "should_trigger": bool(row.get("should_trigger")),
                                })
                    used_ai = True
        except Exception:
            pass

    if not suggested_desc:
        base_sentence = original_desc.rstrip(".") or f"Execute the {skill.display_name} workflow and standard operating procedure"
        trigger_clause = (
            f"Make sure to use this skill whenever the user asks about {skill.display_name}, "
            f"requests step-by-step diagnosis, runbook guidance, scripts, validation checks, or troubleshooting "
            f"related to `{skill.slug}` — even if they do not name the skill directly."
        )
        suggested_desc = (
            base_sentence if "whenever" in base_sentence.lower() or "use this skill when" in base_sentence.lower()
            else f"{base_sentence}. {trigger_clause}"
        ).replace("<", "").replace(">", "").strip()[:1024]
        rationale = "Added explicit when-to-trigger phrasing per `skill-creator` guidance to reduce undertriggering."

    if not trigger_evals:
        trigger_evals = [
            {"query": f"Walk me through the {skill.display_name} procedure for an active production issue.", "should_trigger": True},
            {"query": f"What validation checks and rollback steps apply before executing {skill.display_name}?", "should_trigger": True},
            {"query": f"Can you share a worked example and checklist for {skill.display_name}?", "should_trigger": True},
            {"query": "Write a haiku about rainy Monday mornings.", "should_trigger": False},
            {"query": "What is the current Pfizer HR holiday calendar policy for next year?", "should_trigger": False},
            {"query": "Summarize this unrelated quarterly marketing slide deck in 3 bullets.", "should_trigger": False},
        ]

    applied = False
    if apply:
        # Persist updated description cleanly inside SKILL.md YAML frontmatter
        new_fm = dict(fm) if isinstance(fm, dict) else {}
        new_fm.setdefault("name", skill.slug)
        new_fm["description"] = suggested_desc
        fm_yaml = yaml.safe_dump(new_fm, sort_keys=False, allow_unicode=True, width=100).strip()
        new_skill_md = f"---\n{fm_yaml}\n---\n\n{body.lstrip()}"
        upsert_skill_file(session, skill, "SKILL.md", new_skill_md)
        upsert_skill_file(
            session,
            skill,
            "evals/trigger-evals.json",
            json.dumps(trigger_evals, indent=2, ensure_ascii=False) + "\n",
        )
        applied = True

    validation = validate_skill_package(session, skill)
    return {
        "skill_id": skill.id,
        "slug": skill.slug,
        "original_description": original_desc,
        "suggested_description": suggested_desc,
        "rationale": rationale,
        "trigger_evals": trigger_evals,
        "used_ai": used_ai,
        "applied": applied,
        "validation": validation,
        "skill": skill_detail_view(session, skill) if applied else None,
    }


def skill_detail_view(session: Session, skill: SkillPackage) -> dict[str, Any]:
    files = session.exec(
        select(SkillFile).where(SkillFile.skill_id == skill.id).order_by(col(SkillFile.path))
    ).all()
    base = skill_summary_view(session, skill)
    base["metadata"] = skill.metadata_json or {}
    base["validation"] = validate_skill_files({f.path: f.content for f in files})
    base["files"] = [
        {
            "id": f.id,
            "path": f.path,
            "content": f.content,
            "mime_type": f.mime_type,
            "size_bytes": f.size_bytes,
            "sha256": f.sha256,
            "updated_at": iso_utc(f.updated_at),
        }
        for f in files
    ]
    return base


def list_enabled_skill_packages(session: Session) -> list[dict[str, Any]]:
    rows = session.exec(
        select(SkillPackage).where(SkillPackage.enabled == True).order_by(col(SkillPackage.display_name))  # noqa: E712
    ).all()
    return [skill_summary_view(session, s) for s in rows]


def read_skill_package_file(session: Session, skill_slug: str, path: str = "SKILL.md") -> dict[str, Any]:
    skill = session.exec(select(SkillPackage).where(SkillPackage.slug == skill_slug.strip().lower())).first()
    if not skill:
        return {"error": f"Skill package '{skill_slug}' not found."}
    raw_req = (path or "SKILL.md").replace("\\", "/").strip().lstrip("/")
    if not raw_req or "\x00" in raw_req or ".." in Path(raw_req).parts:
        raise ValueError("Path traversal ('..') is not allowed in skill files.")
    norm = normalize_skill_path(raw_req)
    row = session.exec(
        select(SkillFile).where(SkillFile.skill_id == skill.id, SkillFile.path == norm)
    ).first()
    if not row:
        if skill.slug == DYNATRACE_SKILL_SLUG:
            vendor_content = read_vendored_dynatrace_file(raw_req) or read_vendored_dynatrace_file(norm)
            if vendor_content is not None:
                return {
                    "skill": skill.slug,
                    "display_name": skill.display_name,
                    "path": raw_req,
                    "size_bytes": len(vendor_content.encode("utf-8")),
                    "sha256": sha256_text(vendor_content),
                    "content": vendor_content,
                }
        avail = [
            f.path
            for f in session.exec(select(SkillFile).where(SkillFile.skill_id == skill.id).order_by(col(SkillFile.path))).all()
        ]
        return {"error": f"File '{norm}' not found in skill '{skill.slug}'.", "available_files": avail}
    return {
        "skill": skill.slug,
        "display_name": skill.display_name,
        "path": row.path,
        "size_bytes": row.size_bytes,
        "sha256": row.sha256,
        "content": row.content,
    }


def seed_default_skill_packages(session: Session) -> None:
    """Idempotently seed standard multi-file Skill Packages so Skill Browser & Agents work immediately."""
    defaults = [
        {
            "slug": "pfizer-p1-incident-triage",
            "display_name": "Pfizer P1 Incident Triage SOP",
            "description": (
                "Standard Pfizer Digital ITIL P1/P2 major incident triage procedure: correlate ServiceNow incidents, "
                "open Change Requests, Dynatrace problems, and escalation SLAs before drafting work notes or CHG backouts."
            ),
            "compatibility": "Optimus Prime Multi-Agent Harness (Prime, ITSM Agent, Analyzer Agent).",
            "license": "Pfizer Internal",
            "scope": "global",
            "target_agents": ["prime", "itsm", "analyzer"],
            "source_summary": "PFZ-SOP-OPS-014.pdf, escalation-matrix.md",
            "files": {
                "references/sop-reference.md": (
                    "# Pfizer P1/P2 Major Incident Triage SOP (PFZ-SOP-OPS-014)\n\n"
                    "## SLA Response Targets\n\n"
                    "| Priority | Acknowledge | Bridge Open | Status Cadence | Escalation Owner |\n"
                    "| --- | --- | --- | --- | --- |\n"
                    "| 1 - Critical | 10 min | 15 min | Every 30 min | Major Incident Manager + App Lead |\n"
                    "| 2 - High | 30 min | 45 min | Every 2 hours | Team Lead |\n"
                    "| 3 - Moderate | 4 hours | Optional | Daily | Assigned Engineer |\n\n"
                    "## Mandatory Evidence Checklist\n\n"
                    "1. Pull full ServiceNow Incident detail (`get_incident`) including recent work notes.\n"
                    "2. Check recent Change Requests (`list_changes`) deployed in the last 48 hours for collision risk.\n"
                    "3. Correlate Dynatrace open problems (`list_dynatrace_problems`) and p95 latency vs baseline.\n"
                    "4. Check application Runbook (`get_app_runbook`) before recommending mitigation.\n"
                    "5. Draft a concise ServiceNow work note (`add_work_note`) — always pause for engineer approval.\n"
                ),
                "references/runtime.md": (
                    "# P1 Triage Runtime Rules\n\n"
                    "- Never fabricate incident numbers, change numbers, or engineer names.\n"
                    "- All ServiceNow write operations (`add_work_note`, `update_incident`, `create_change_request`) require explicit approval.\n"
                    "- Export stakeholder status briefs via `write_session_file('p1-status-brief.md', ...)` when requested.\n"
                ),
                "references/provenance.md": (
                    "# Provenance\n\n"
                    "- Source: Pfizer Digital Operations Standard `PFZ-SOP-OPS-014` (Rev 4.2).\n"
                    "- Packaged for Optimus Multi-Agent Harness progressive disclosure.\n"
                ),
                "examples/EXAMPLES.md": (
                    "# Worked Triage Example\n\n"
                    "## P1 Checkout Timeout (`INC0012948`)\n\n"
                    "1. `get_incident('INC0012948')` -> HikariPool saturation on `payments-db-prod`.\n"
                    "2. `list_changes()` -> Check recent DB/API change windows.\n"
                    "3. `get_dynatrace_metrics('response_time')` -> Peak >3000ms vs 220ms baseline.\n"
                    "4. Output crisp Executive Summary + Evidence Table + proposed work note for approval.\n"
                ),
                "upstream/PFZ-SOP-OPS-014.txt": "Pfizer Digital Standard Operating Procedure PFZ-SOP-OPS-014: Major Incident Triage & Escalation.\n",
            },
        },
        build_dynatrace_skill_default(),
        {
            "slug": "multi-dialect-sql-analytics",
            "display_name": "Multi-Dialect SQL Analytics Standard",
            "description": (
                "Write, validate, and optimize complex read-only SQL queries (CTEs, window functions, pivots) across "
                "PostgreSQL, MSSQL (T-SQL), Oracle, MySQL, and Snowflake."
            ),
            "compatibility": "Optimus Prime Multi-Agent Harness (Prime, Data Analyst).",
            "license": "Pfizer Internal",
            "scope": "global",
            "target_agents": ["prime", "data-analyst"],
            "source_summary": "dialect-matrix.md, incident_sla_window.sql",
            "files": {
                "references/sop-reference.md": (
                    "# Enterprise Multi-Dialect SQL Reference\n\n"
                    "| Feature | PostgreSQL | MSSQL (T-SQL) | Oracle 12c+ | MySQL 8+ |\n"
                    "| --- | --- | --- | --- | --- |\n"
                    "| Row Limit | `LIMIT 20` | `TOP 20` / `OFFSET 0 ROWS FETCH NEXT 20 ROWS ONLY` | `FETCH FIRST 20 ROWS ONLY` | `LIMIT 20` |\n"
                    "| Null Coalesce | `COALESCE(a, b)` | `ISNULL(a, b)` / `COALESCE` | `NVL(a, b)` / `COALESCE` | `IFNULL(a, b)` / `COALESCE` |\n"
                    "| Current Timestamp | `NOW()` | `SYSDATETIMEOFFSET()` / `GETDATE()` | `SYSTIMESTAMP` / `SYSDATE` | `NOW()` |\n"
                    "| String Agg | `STRING_AGG(c, ', ')` | `STRING_AGG(c, ', ')` | `LISTAGG(c, ', ') WITHIN GROUP (...)` | `GROUP_CONCAT(c)` |\n"
                ),
                "references/runtime.md": (
                    "# SQL Execution & Safety Rules\n\n"
                    "1. Always call `inspect_database_schema` before querying live operational tables.\n"
                    "2. Use `run_readonly_sql_query` for live read-only queries (`SELECT` / `WITH` CTE only).\n"
                    "3. Use `validate_sql_dialect(sql, dialect)` whenever authoring queries for MSSQL, Oracle, MySQL, or Snowflake.\n"
                    "4. Never run mutating DDL/DML (`DROP`, `DELETE`, `TRUNCATE`, `UPDATE`, `INSERT`, `ALTER`).\n"
                ),
                "references/provenance.md": (
                    "# Provenance\n\n"
                    "- Authored by Pfizer Digital Data Engineering Standards.\n"
                ),
                "scripts/incident_sla_window.sql": (
                    "WITH ranked_incidents AS (\n"
                    "  SELECT\n"
                    "    number,\n"
                    "    priority,\n"
                    "    state,\n"
                    "    assignment_group,\n"
                    "    ROW_NUMBER() OVER (PARTITION BY assignment_group ORDER BY priority ASC) AS grp_rank\n"
                    "  FROM sn_incident\n"
                    ")\n"
                    "SELECT number, priority, state, assignment_group, grp_rank\n"
                    "FROM ranked_incidents\n"
                    "WHERE grp_rank <= 5\n"
                    "ORDER BY assignment_group, grp_rank;\n"
                ),
                "examples/EXAMPLES.md": (
                    "# Multi-Dialect SQL Examples\n\n"
                    "## MSSQL (T-SQL) Top-N per Group\n\n"
                    "```sql\n"
                    "WITH ranked AS (\n"
                    "  SELECT number, priority, assignment_group,\n"
                    "         ROW_NUMBER() OVER (PARTITION BY assignment_group ORDER BY updated_at DESC) AS rn\n"
                    "  FROM dbo.sn_incident\n"
                    ")\n"
                    "SELECT TOP 20 number, priority, assignment_group\n"
                    "FROM ranked\n"
                    "WHERE rn <= 3\n"
                    "ORDER BY assignment_group, rn;\n"
                    "```\n"
                ),
                "upstream/incident_sla_window.sql": (
                    "WITH ranked_incidents AS (\n"
                    "  SELECT number, priority, state, assignment_group,\n"
                    "         ROW_NUMBER() OVER (PARTITION BY assignment_group ORDER BY priority ASC) AS grp_rank\n"
                    "  FROM sn_incident\n"
                    ")\n"
                    "SELECT number, priority, state, assignment_group, grp_rank FROM ranked_incidents WHERE grp_rank <= 5;\n"
                    "\n"
                ),
            },
        },
        {
            "slug": "optimus-platform-guide",
            "display_name": "Optimus Platform Guide & Onboarding",
            "description": (
                "Official Pfizer Digital Optimus user guide: how to use Optimus, create or join a team, "
                "onboard or offboard applications, configure environments/connectors/vault/skills/agents, "
                "delegate App Manager access, and whom to contact for approvals and support."
            ),
            "compatibility": "All Optimus users (First-Time SSO, Members, App Managers, Leads, Site Managers, Admins)",
            "license": "Pfizer Internal",
            "scope": "global",
            "target_agents": ["prime", "configuration"],
            "source_summary": "Inbuilt Global Platform Guide (Admin-editable in Skills Studio)",
            "files": {
                "references/sop-reference.md": (
                    "# Optimus Platform Guide (Pfizer Digital)\n\n"
                    "## 1. Roles & Permissions\n"
                    "- **Admin (Super User):** Full platform control via Admin Control Center — approves requests, manages Users (`Admin` / `Site Manager`), toggles Feature Controls, authors Global/Team/App Skills, builds Agents, and enables/disables Models.\n"
                    "- **Site Manager:** Reviews and approves/rejects **Create Team**, **Join Team**, and **Onboard App** requests in the Approvals Queue.\n"
                    "- **Lead:** Team creator (or promoted by an existing Lead/Admin). Can request App Onboarding, holds **App Manager** by default on all team apps, accesses Command Center, and can delegate/revoke per-app **App Manager** rights to Team Members.\n"
                    "- **App Manager:** Delegated per application by a Lead. Can configure environments, connectors, Vault secrets, skills, and active agents for that specific application.\n"
                    "- **Member:** Approved team joiner. Can access Command Center for approved team apps, cannot onboard apps, and can configure an app only when delegated **App Manager** by a Lead.\n\n"
                    "## 2. How to Onboard a Team (Create or Join)\n"
                    "1. Click **Teams** (or the Prime mascot prompt) on the Home screen and open **Onboarding Canvas**.\n"
                    "2. **Create a New Team:** Enter a unique team name and description, then submit. Your request enters **Pending Approval**. Once a Site Manager or Admin approves it, you become **Team Lead**.\n"
                    "3. **Join an Existing Team:** Search the Pfizer team directory, select your team, and submit a join request. Once approved by a Site Manager or Admin, you join as a **Member**.\n"
                    "4. You can also ask Prime directly in chat (for example: *\"Show teams I can join\"* or *\"Request to join Digital Patient Experience\"*).\n\n"
                    "## 3. How to Onboard & Offboard an Application\n"
                    "- **Onboard App (Leads & Admins only):** Open your team menu or **Manage Team**, click **Add App**, search ServiceNow CMDB by CI-ID (e.g. `CI-10428`) or name, and submit.\n"
                    "  - Apps requested by Leads appear immediately as **Pending Approval** (Configure & Command Center stay locked until a Site Manager or Admin approves).\n"
                    "  - **Cross-Team Uniqueness Guard:** You cannot add the same application to two different teams you belong to.\n"
                    "- **Offboard App (Leads & Admins only):** Ask Prime in Command Center/Home (`Offboard CI-XXXXX from <Team>`). Offboarding is always human-approval-gated before removing the link.\n\n"
                    "## 4. How to Configure an Application\n"
                    "- Available to Team **Leads**, delegated per-app **App Managers**, and **Admins** on approved apps.\n"
                    "- **Environments:** Create isolated environments (e.g. Production, Staging, UAT, QA), each assigned a unique color from 20 reserved swatches.\n"
                    "- **Connectors:** Wire ServiceNow queues, Dynatrace entities, Databases (PostgreSQL, MySQL, MSSQL, Oracle, Redis, Snowflake, etc.), Reusable Custom Python Connectors, NAS shares, and Integrations.\n"
                    "- **Credential Vault:** Store passwords/tokens encrypted at rest scoped by **User (Private)**, **App + Environment**, **Team**, or **Global (Admin-only)**.\n"
                    "- **Skills & Active Agents:** Manage app runbooks/skills and choose which inbuilt or custom agents are enabled for the application.\n"
                    "- **Delegate App Manager:** In **Manage Team -> App Manager Delegation (Per Application)**, Leads can toggle any approved Member on/off per app.\n\n"
                    "## 5. What First-Time Users Can Do Right Away (Before Team Approval)\n"
                    "- Upload **CSV, Excel (.xlsx), PDF, or JSON** files on Home and ask Prime to analyze them or build a **single-file animated interactive HTML dashboard** (visually verified automatically and displayed in the 70/30 Live Preview Canvas).\n"
                    "- Ask follow-up edits right in chat (e.g. *\"add line graph\"*, *\"add filter in table\"*, *\"switch to dark mode\"*) and watch the live dashboard update instantly.\n"
                    "- Run safe, isolated Python data-analysis scripts in the session sandbox (strictly AST-validated, no network/DB/server access).\n"
                    "- Track pending Create/Join Team approval status right on Home.\n"
                ),
                "references/contacts-and-escalation.md": (
                    "# Optimus Support Contacts & Escalation\n\n"
                    "> Admins can edit this file anytime in **Admin Control Center -> Skills Studio -> optimus-platform-guide**.\n\n"
                    "| Need | Who to Contact | Expected Response |\n"
                    "|---|---|---|\n"
                    "| Team Create / Team Join / App Onboarding Approval | Assigned **Site Manager** or **Optimus Admin** (`jordan.lee@pfizer.com`) | Within 1 business day |\n"
                    "| Delegated App Manager Access on an Existing App | Your **Team Lead** (under Manage Team -> App Manager Delegation) | Same day |\n"
                    "| New Global Skill, Custom Agent, Model, or Feature Toggle | **Optimus Platform Admins** (`optimus-admins@pfizer.com`) | 1-2 business days |\n"
                    "| SSO / PingFederate AD CN Group Provisioning | **Pfizer Digital IAM Service Desk** (ServiceNow IAM Catalog) | Per IAM SLA |\n"
                ),
                "references/runtime.md": (
                    "# First-Comer & Onboarding Runtime Rules\n\n"
                    "1. For unassigned SSO users, NEVER disclose or speculate about other teams' apps, incidents, telemetry, SQL tables, or private member rosters.\n"
                    "2. Use `list_joinable_teams` (public team names & descriptions only), `config_request_join_team`, `config_onboard_team`, and `get_my_onboarding_status` to help users onboard smoothly.\n"
                    "3. Always cite exact steps and contacts from `references/sop-reference.md` and `references/contacts-and-escalation.md`.\n"
                ),
                "references/provenance.md": (
                    "# Provenance\n\n"
                    "- Managed by Optimus Platform Admins via Admin Control Center -> Skills Studio.\n"
                ),
                "examples/EXAMPLES.md": (
                    "# Example User Questions Covered by This Skill\n\n"
                    "- \"How do I get started in Optimus and join my team?\"\n"
                    "- \"Who approves my team or application onboarding request?\"\n"
                    "- \"How can my Team Lead let me configure an application?\"\n"
                    "- \"How do I add a database connector and encrypt its password in Vault?\"\n"
                    "- \"How do I offboard an application?\"\n"
                ),
            },
        },
        {
            "slug": "interactive-html-dashboard",
            "display_name": "Interactive HTML Dashboard Studio",
            "description": (
                "Design and verification playbook for converting uploaded CSV, Excel (.xlsx), PDF, or JSON data "
                "into a single-file animated interactive HTML dashboard, updating it live, and visually verifying 0 errors."
            ),
            "compatibility": "All Optimus users (Home 70/30 Live Preview Canvas + Automated Visual Verification)",
            "license": "Pfizer Internal",
            "scope": "global",
            "target_agents": ["prime", "browser", "data-analyst"],
            "source_summary": "Inbuilt Global Dashboard Studio Skill (Admin-editable in Skills Studio)",
            "files": {
                "references/sop-reference.md": (
                    "# Single-File Animated Interactive HTML Dashboard Standard\n\n"
                    "## Design Principles\n"
                    "- **100% Self-Contained Single `.html` File:** Inline ALL CSS and vanilla JavaScript. **NEVER** use external CDN links (`cdn.jsdelivr.net`, `unpkg.com`, Google Fonts, etc.) because offline verification and enterprise downloads block external requests.\n"
                    "- **Executive Visual Hierarchy:** Clean Pfizer Digital canvas (`light`, `dark`, or `midnight` theme, Pfizer Cobalt `#0000c9` primary accent, Teal `#0d9488`, Amber `#d97706`, Coral `#dc2626`, crisp system sans-serif + tabular-nums typography).\n"
                    "- **Smooth Animations:** Staggered card entrance transitions (`@keyframes fadeUp`), animated KPI count-up numbers (`requestAnimationFrame`), animated SVG Bar, Line, Area, and Donut charts, and smooth hover tooltips showing exact values.\n"
                    "- **Real Interactivity:** Include working filter pills, live search input, optional per-column Data Explorer table filters (`<select>` dropdowns & numeric comparators like `>20`), and clickable sortable columns.\n"
                    "- **Zero Fabricated Metrics:** Every number, category, and row MUST come directly from the uploaded CSV/XLSX/PDF/JSON file (or Python sandbox computation).\n"
                ),
                "references/runtime.md": (
                    "# Mandatory Build, Iterative Update & Visual Verification Workflow\n\n"
                    "1. **Generate Initial Dashboard:** For CSV/XLSX/JSON files, call `generate_html_dashboard(source_file=..., filename='dashboard.html', title=..., insights=[...], charts=[...], table_filters=...)`. The UI opens the **70/30 Live Preview Canvas** with the dashboard on the left (70%) and chat on the right (30%).\n"
                    "2. **Iterative Live Updates:** Whenever the user asks to add a line graph, area chart, table filters, dark mode, colors, highlights, or title/insight updates on an existing dashboard, ALWAYS call `update_html_dashboard` (e.g. `add_charts=['line']`, `table_filters=True`, `theme='dark'`) so the live preview refreshes immediately.\n"
                    "3. **Automated Visual Verification:** Immediately call `browser_open(url='dashboard.html')` (strictly local-only, network blocked) to confirm 0 console errors and capture a fresh verification screenshot.\n"
                    "4. **Fix & Re-Verify if Needed:** If any JS error or layout issue appears, update `dashboard.html` and re-run `browser_open('dashboard.html')` before replying.\n"
                ),
                "references/provenance.md": (
                    "# Provenance\n\n"
                    "- Authored by Pfizer Digital Platform Engineering for Optimus Live Preview Studio.\n"
                ),
                "examples/EXAMPLES.md": (
                    "# Dashboard Layout Blueprint\n\n"
                    "1. Header Bar: Title, Dataset Summary Badge, Interactive Category Filter Pills, and Search Input.\n"
                    "2. KPI Strip (4 animated count-up cards with delta badges).\n"
                    "3. Visual Grid (2-column responsive): Animated Horizontal/Vertical SVG Bar Chart + Animated SVG Trend/Donut Chart with live hover tooltip.\n"
                    "4. Interactive Data Explorer Table: Sortable headers, status pills, live row count.\n"
                ),
            },
        },
        {
            "slug": "prime-agent-orchestrator",
            "display_name": "Prime Multi-Agent Orchestrator (Inbuilt + Custom)",
            "description": (
                "Master orchestration playbook for Prime to discover, select, delegate, and synthesize tasks "
                "across all enabled Inbuilt and Custom-Built specialist agents."
            ),
            "version": "1.0.0",
            "upgrade_if_version_differs": True,
            "scope": "global",
            "target_agents": ["prime"],
            "compatibility": "Optimus Prime Orchestrator (All Inbuilt & Custom Agents)",
            "license": "Pfizer Internal",
            "source_summary": "Optimus Platform Multi-Agent Orchestration Playbook",
            "workflow_steps": [
                "Inspect the active Inbuilt and Custom specialist roster in context or call `list_available_agents()` to discover every enabled agent, its slug, tools, and skills.",
                "Decompose multi-domain requests into clean, bounded subtasks and assign each subtask to the best-fit Inbuilt or Custom specialist via `delegate_to_agent(agent_slug, task)`.",
                "Always check Custom Specialist Agents first when a custom agent's role, skills, or app-specific connectors match the user's request.",
                "Never bypass human-in-the-loop approvals: if any delegated specialist proposes a write/command action, pause cleanly for user approval before synthesizing final results.",
                "Synthesize all specialist evidence into a single cohesive, emoji-free executive response citing concrete IDs and sources.",
            ],
            "files": {
                "references/sop-reference.md": (
                    "# Prime Multi-Agent Orchestration Standard\n\n"
                    "## 1. Agent Discovery (Inbuilt + Custom)\n"
                    "Prime orchestrates TWO tiers of specialist agents:\n"
                    "- **Inbuilt Specialists:** `itsm` (ServiceNow INC/CHG/RITM/CMDB), `analyzer` (Dynatrace Grail DQL/Logs/Problems/RCA), "
                    "`data-analyst` (Multi-dialect SQL, schema inspection, DB & Python connectors), `configuration` (Team/App onboarding & config), "
                    "`browser` (Playwright UI inspection & verification), `visualizer` (MermaidJS + GSAP visuals & decks), `formatting` (Executive Markdown cleanup).\n"
                    "- **Custom-Built Specialists:** Admin-created global, team-scoped, or app-scoped agents configured in Agents Studio with domain prompts, custom tools, and specialized skills.\n\n"
                    "Call `list_available_agents()` whenever you need the exact live list of enabled Inbuilt + Custom slugs, tools, and skills.\n\n"
                    "## 2. Routing & Delegation Rules\n"
                    "1. **Match Custom Agents First for Specialized Domains:** If a custom agent's role or description matches the task (e.g., Compliance Auditor, Release Gatekeeper, SAP/ERP Ops), delegate to its exact `agent_slug`.\n"
                    "2. **Multi-Agent Choreography:** For cross-cutting incidents (e.g., P1 triage + RCA + rollback plan), delegate in logical order: `itsm` (ticket & CAB changes) → `analyzer` (Dynatrace DQL & traces) → `data-analyst` (DB health/SQL) → relevant Custom Agent → synthesize.\n"
                    "3. **Pass Concrete Context:** Include exact IDs (`INC...`, `CHG...`, `CI-...`, `P-...`, table/file names) in every `delegate_to_agent(agent_slug, task)` call.\n"
                    "4. **Preserve Safety & Approvals:** Write actions proposed by any delegated Inbuilt or Custom agent pause immediately for user approval.\n"
                ),
                "references/runtime.md": (
                    "# Orchestration Execution Protocol\n\n"
                    "- Use `list_available_agents()` to confirm live Inbuilt + Custom availability.\n"
                    "- Use `delegate_to_agent(agent_slug='<slug>', task='<bounded objective>')` to invoke specialists.\n"
                    "- Synthesize outputs directly without mentioning internal SDK names or leaking raw JSON.\n"
                ),
            },
        },
        build_gsap_motion_studio_default(),
        build_skill_creator_default(),
        *build_curated_skill_defaults(),
    ]

    for item in defaults:
        target_version = str(item.get("version") or "1.0.0")
        existing = session.exec(select(SkillPackage).where(SkillPackage.slug == item["slug"])).first()
        if existing and not (item.get("upgrade_if_version_differs") and existing.version != target_version):
            continue
        files_map = dict(item["files"])
        sha_manifest = _rebuild_upstream_sha256sums(files_map)
        if sha_manifest:
            files_map["upstream/SHA256SUMS"] = sha_manifest
        script_paths = [p for p in sorted(files_map.keys()) if p.startswith("scripts/")]
        if isinstance(item.get("skill_md"), str) and item["skill_md"].strip():
            files_map["SKILL.md"] = item["skill_md"]
        else:
            files_map["SKILL.md"] = _build_skill_md(
                slug=item["slug"],
                display_name=item["display_name"],
                description=item["description"],
                display_description=item["description"][:150],
                compatibility=item["compatibility"],
                license_str=item["license"],
                author="Pfizer Digital Platform Engineering",
                source_label=item["source_summary"],
                scope=item["scope"],
                target_agents=item["target_agents"],
                workflow_steps=item.get("workflow_steps") or [
                    "Read `references/sop-reference.md` in full before executing tools or generating output.",
                    "Read `references/runtime.md` for runtime safety, validation, and hand-over rules.",
                    "Inspect `examples/EXAMPLES.md` and any bundled `scripts/*` as needed.",
                    "Deliver clean, emoji-free executive Markdown with structured tables and copyable blocks.",
                ],
                boundaries=item.get("boundaries") or [
                    "Do not run destructive commands or unapproved write operations.",
                    "Never fabricate IDs, metrics, or schema columns; ground all claims in real tool outputs.",
                ],
                script_paths=script_paths,
            )
        fm, _ = parse_skill_frontmatter(files_map["SKILL.md"])
        meta_json = fm.get("metadata") if isinstance(fm.get("metadata"), dict) else {}

        if existing:
            # In-place upgrade preserving skill.id while refreshing files & metadata cleanly
            old_files = session.exec(select(SkillFile).where(SkillFile.skill_id == existing.id)).all()
            for old_f in old_files:
                session.delete(old_f)
            session.flush()

            existing.display_name = item["display_name"]
            existing.description = item["description"]
            existing.compatibility = item["compatibility"]
            existing.license = item["license"]
            existing.version = target_version
            existing.target_agents = list(item["target_agents"])
            existing.metadata_json = meta_json
            existing.source_summary = item["source_summary"]
            existing.updated_at = utcnow()
            session.add(existing)
            session.flush()

            for raw_path, content in sorted(files_map.items()):
                norm = normalize_skill_path(raw_path)
                session.add(
                    SkillFile(
                        skill_id=existing.id,
                        path=norm,
                        content=content,
                        mime_type=guess_mime(norm),
                        size_bytes=len(content.encode("utf-8")),
                        sha256=sha256_text(content),
                    )
                )
            session.commit()
            session.refresh(existing)
            sync_skill_to_disk(session, existing)
            continue

        _save_skill_package_files(
            session,
            slug=item["slug"],
            display_name=item["display_name"],
            description=item["description"],
            compatibility=item["compatibility"],
            license_str=item["license"],
            scope=item["scope"],
            scope_team_id=None,
            scope_app_id=None,
            target_agents=item["target_agents"],
            metadata_json=meta_json,
            source_summary=item["source_summary"],
            created_by="system@pfizer.com",
            files_map=files_map,
            version=target_version,
        )
