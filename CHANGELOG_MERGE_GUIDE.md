# Optimus — Comprehensive GitHub Copilot Merge Guide (`82e47e6` → Latest)

> **Baseline Commit Downloaded in Pfizer:** `82e47e6` (*"Redesign Command Center with Solution Overview, Human in loop, and Visualizer Agent (MermaidJS + GSAP)"*)
> **Scope of This Guide:** Covers **ALL** changes made after `82e47e6` — both commit `0026a4e` (Modules 1–13) and the latest Agent Studio, Guardrails, Library, User Settings & Sandbox commit (Modules 14–20).
> **Dependencies:** **ZERO** new `package.json` or `backend/pyproject.toml` dependencies were added since `82e47e6`.
> **Goal:** Safely bring every new feature from this repo into your Pfizer codebase **without losing any Pfizer-specific changes** (Login/SSO, User Roles & User Management, Branding/UI, VoX Model Provider, or ServiceNow & Dynatrace integrations).

---

## 1. Pfizer-Protected Files (DO NOT OVERWRITE)

Good news: **none of the core auth, provider, or ServiceNow/Dynatrace integration files were modified since `82e47e6`!** Keep your Pfizer versions of these files **100% untouched**:

| Pfizer Customization Area | Protected Files (Keep Pfizer's Version 100% Untouched) |
|---|---|
| **Login, SSO / PingFed & Auth** | `backend/app/auth.py`, `backend/app/routers/auth.py`, `src/views/LoginView.tsx` |
| **VoX Model Provider & Secrets** | `backend/app/harness/providers.py`, `backend/app/routers/providers.py`, `backend/providers.json`, `backend/providers.local.json`, `backend/.env`, `backend/app/config.py`, `src/components/ProviderSettingsModal.tsx` |
| **ServiceNow & Dynatrace Integrations** | `backend/app/integrations/servicenow_rest.py`, `backend/app/integrations/servicenow_mock.py`, `backend/app/integrations/dynatrace_rest.py`, `backend/app/integrations/dynatrace_mock.py`, `backend/app/integrations/registry.py` |
| **Seed Data & Local Env** | `backend/app/seed.py`, `.env`, `vite.config.ts` |

### Integration Touchpoints Copilot MUST Verify Against Pfizer's Code
1. **Auth / Role Helpers:** New and modified routers (`backend/app/routers/admin.py`, `backend/app/routers/agents.py`, `backend/app/routers/library.py`) import `get_current_user`, `is_admin_user`, `is_site_manager_user`, `require_admin`, `require_approver`, and `record_audit` from `backend/app/auth.py`. If Pfizer renamed or expanded any role check (e.g. custom RBAC roles), Copilot must adapt those imports/checks to Pfizer's `auth.py` rather than changing `auth.py`.
2. **VoX Model Provider:** All new AI modules (`guardrails.py`, `browser_script_studio.py`, `workflow_runtime.py`, `vision_qa.py`) call `get_provider_registry().stream_chat(...)`. Verify `vision_qa.py` matches Pfizer's VoX vision API payload format (it supports both `/v1/responses` and `/v1/chat/completions`), and **preserve** any VoX headers/auth/routing logic in `backend/app/harness/model_routing.py` and `backend/app/harness/copilot_sdk_runtime.py`.
3. **ServiceNow & Dynatrace:** Agent Studio's **Guided Connectors** (`src/components/studio/capabilityCatalog.ts`) are a pure UX layer over existing backend tool names (`list_incidents`, `get_incident`, `list_changes`, `add_work_note`, `list_dynatrace_problems`, `query_dynatrace_dql`, etc.). They do **not** modify any ServiceNow or Dynatrace integration code.

---

## 2. Recommended Safe Download & Merge Workflow

1. Download or `git fetch` this latest commit into a **separate reference folder** (e.g. `../optimus-incoming`) alongside your Pfizer working repo.
2. Create a fresh merge branch in your Pfizer repo first so you can always roll back cleanly:
   ```bash
   git checkout -b feat/merge-optimus-updates
   ```
3. Run the merge in **4 small, verifiable waves** using the Copilot prompt in **Section 7** (never ask Copilot to merge 60+ files in a single turn).
4. After each wave, verify with `pnpm exec tsc --noEmit && pnpm run build` and `uv run pytest -q`.

---

## 3. Net-New Files & Directories (Safe to Copy Directly — Zero Conflict Risk)

None of these files existed at `82e47e6`. Verify none exist locally with the same name, then copy them directly:

### Backend (New Files & Vendored Assets)
| Path | Module | Purpose |
|---|---|---|
| `backend/app/harness/vision_qa.py` | M8 (Vision QA) | Multimodal Vision Self-Critique loop inspecting Playwright PNGs |
| `backend/app/harness/curated_skills_pack.py` | M4 (Curated Skills) | 4 curated skill packs, 27 `/slash` commands, rotating composer hints |
| `backend/app/harness/dynatrace_skill_pack.py` | M3 (Dynatrace Skill) | Official Dynatrace 8.0.1 Grail & DQL skill pack |
| `backend/app/harness/skill_creator_pack.py` | M2 (Skill Creator) | Skill Creator global seed, `SKILL.md` validator & description optimizer |
| `backend/app/harness/guardrails.py` | M14 (Guardrails) | Pfizer Workplace Scope guardrails engine (deterministic + optional LLM classifier) |
| `backend/app/routers/library.py` | M15 (Shared Library) | `/api/library` CRUD, sharing with User / Team / Global, content & download endpoints |
| `backend/app/harness/browser_script_studio.py` | M18 (Browsing Script) | Plain-English + TXT/CSV/Excel → Playwright script generator, live DOM fuzzy matcher, headless test & auto-fix |
| `backend/app/harness/workflow_runtime.py` | M19 (Workflow Engine) | Phase 2 multi-step DAG validator, parallel `asyncio.gather`, If/Else branching, Approval/Input gates, Run History & AI Workflow Co-Builder |
| `backend/app/harness/vendor/DrawSVGPlugin.min.js` | M5 (GSAP v2) | Offline GSAP DrawSVG plugin |
| `backend/app/harness/vendor/MotionPathPlugin.min.js` | M5 (GSAP v2) | Offline GSAP MotionPath plugin |
| `backend/app/harness/vendor/curated_skills/` | M4 (Curated Skills) | Vendored markdown skill packages (`operations/`, `support/`, `humanize/`, `playground/`, `ai_engineering/`) |
| `backend/app/harness/vendor/dynatrace/` | M3 (Dynatrace Skill) | Vendored Dynatrace 8.0.1 skill references |
| `backend/app/harness/vendor/skill-creator/` | M2 (Skill Creator) | Vendored Skill Creator package |

### Frontend (New Files)
| Path | Module | Purpose |
|---|---|---|
| `src/components/SkillHelpModal.tsx` | M4 (Skill Help) | Searchable `/slash` skill guide modal ("Know what skill to use") |
| `src/lib/skillBus.ts` | M4 (Skill Help) | Event bus for opening Skill Help & inserting prompts into Composer |
| `src/lib/notifications.ts` | M17 (Notifications) | Browser desktop notification helper (`notifyIfUnfocused`) |
| `src/components/GuardrailsPanel.tsx` | M14 (Guardrails) | Admin Dashboard Guardrails policy editor, live simulator & blocked/monitored audit log |
| `src/components/PromptLibraryModal.tsx` | M17 (Prompt Gallery) | Categorized prompt gallery modal on Home & Command Center |
| `src/components/ShareResourceModal.tsx` | M15 (Shared Library) | Share HTML decks/visuals/files with a teammate, team, or globally |
| `src/views/LibraryView.tsx` | M15 (Shared Library) | Shared Library page (preview, filter, download, manage shares) |
| `src/views/UserSettingsView.tsx` | M16 (User Settings) | Personal Settings hub (`Audit Log`, `My Teams`, `My Skills`, `My Custom Agents`) |
| `src/views/AgentStudioView.tsx` | M18–M20 (Agent Studio) | Dual-mode visual whiteboard: Phase 1 Specialist Hub-and-Spoke + Phase 2 Multi-Step Workflows |
| `src/components/studio/capabilityCatalog.ts` | M18 (Guided Connectors) | Intuitive Connectors & Simple Tools UX layer over existing backend tools |
| `src/components/studio/CapabilityConfigEditor.tsx` | M18 (Guided Connectors) | Guided node config panels (e.g. ServiceNow Read-Only multi-queue chips & incident source) |
| `src/components/studio/BrowserScriptStudioTab.tsx` | M18 (Browsing Script) | Full-tab Playwright Browsing Script builder, uploader, live test & one-click Auto-Fix |
| `src/components/studio/WorkflowNodes.tsx` | M19 (Workflow Canvas) | Tactile calm-pastel workflow step cards with aligned `True`/`False` ports & live status pills |
| `src/components/studio/WorkflowInspector.tsx` | M19 (Workflow Canvas) | Guided workflow step configurator, `{{variable}}` chips & Last Run Step I/O card |
| `src/components/studio/workflowTemplates.ts` | M19 (Workflow Canvas) | 4 starter workflow templates, cycle check (`wouldCreateCycle`), and `autoLayoutWorkflowNodes` |
| `src/components/studio/StudioEdge.tsx` | M20 (Edge Polish) | Smooth rounded-step workflow edges, silky bezier hub edges, crisp arrowheads & hover `×` disconnect |

---

## 4. Complete Feature-by-Feature Manifest (Modules 1–20)

### Batch A — Commit `0026a4e` (Modules 1–13)
- **M1 — Home App Pulse & Landing:** `backend/app/routers/apps.py` (`GET /api/my-apps/pulse`), `src/types.ts` (`AppPulseItem`), `src/views/HomeView.tsx`.
- **M2 — Skill Creator Validator & Optimizer:** `backend/app/harness/skill_store.py`, `backend/app/routers/skills.py` (`GET /{id}/validate`, `POST /{id}/optimize-description`), `src/components/SkillStudioPanel.tsx`.
- **M3 — Dynatrace 8.0.1 Skill Pack:** `backend/app/harness/skill_store.py` auto-seeding/upgrading `dynatrace-grail-dql`.
- **M4 — Curated Skills & 27 `/slash` Commands:** `backend/app/routers/skills.py` (`GET /api/skills/commands`), `src/components/Composer.tsx` (slash popover & rotating hints), `src/App.tsx` (SkillHelpModal).
- **M5 — GSAP Motion Studio v2.0:** `backend/app/harness/gsap_vendor.py`, `backend/app/harness/gsap_skill_pack.py`.
- **M6 — Animated Presentation Dataflow & Fullscreen Exit:** `backend/app/harness/presentation_builder.py`, `src/components/HtmlPreviewPane.tsx`, `src/components/ResultView.tsx`.
- **M7 — Visualizer MermaidJS + GSAP Fixes:** `backend/app/harness/visual_builder.py` (Mermaid `;`/`#` sanitization, opacity-only GSAP animation, cleaner labels).
- **M8 — Playwright DOM/SVG QA + Vision Self-Critique:** `backend/app/harness/browser_engine.py`, `backend/app/harness/copilot_sdk_runtime.py` (`ToolBinaryResult` PNGs + Continuation #0), `src/types.ts`.
- **M9 — Hardened Approval Guard + Batch Session Approval + Sticky Composer Dock:** `backend/app/harness/copilot_sdk_runtime.py`, `backend/app/harness/runtime.py`, `backend/app/routers/chat.py` (`approve_all_pending`, `reject_all_pending`), `src/components/Composer.tsx`, `src/views/HomeView.tsx`, `src/views/WorkspaceView.tsx`, `src/components/ResultView.tsx`.
- **M10 — Composer UX Overhaul:** Compact `Ask/Plan/Agent` dropdown, Model + Effort (`reasoning_effort`) selectors, Context Window % donut, unified `+` menu across `src/components/Composer.tsx`, `src/App.tsx`, `src/views/HomeView.tsx`, `src/views/WorkspaceView.tsx`, `backend/app/harness/model_routing.py`, `backend/app/routers/chat.py`, `backend/app/harness/runtime.py`, `backend/app/harness/copilot_sdk_runtime.py`.
- **M11 — Bold Markdown Fix & 10-Row Table Cap + CSV/XLSX Export:** `backend/app/harness/agents.py` (`_normalize_bold_spans`), `backend/app/routers/chat.py` (`POST /api/export/table-xlsx`), `src/components/MarkdownBody.tsx`.
- **M12 — 8-Second Transient Mascot Status Bubble:** `src/lib/mascotBus.ts`, `src/App.tsx`, `src/views/HomeView.tsx`, `src/views/WorkspaceView.tsx`.
- **M13 — Preview File Dropdown & 24h Screenshot Cleanup:** `src/components/HtmlPreviewPane.tsx`, `backend/app/harness/session_cleanup.py` (`cleanup_expired_visual_checks`).

### Batch B — Latest Commit (Modules 14–20)
- **M14 — Pfizer Workplace Guardrails & Admin Controls:**
  - `backend/app/harness/guardrails.py` *(new)*, `src/components/GuardrailsPanel.tsx` *(new)*.
  - `backend/app/routers/admin.py`: Added `GET/PATCH /api/admin/guardrails` and `POST /api/admin/guardrails/test`.
  - `backend/app/harness/runtime.py`: Pre-turn `evaluate_prompt_guardrail` check, system guardrail block injection, and `guardrail.blocked` / `guardrail.monitored` audit logging.
  - `src/views/AdminDashboardView.tsx`: Added **Guardrails** tab.
- **M15 — Shared Library (Presentations, Visuals & Files):**
  - `backend/app/models.py`: Added `SharedResource` table (`sharedresource`).
  - `backend/app/routers/library.py` *(new)*, `backend/app/main.py` (mounts `library.router`), `.gitignore` (`backend/shared_library/`).
  - `src/views/LibraryView.tsx` *(new)*, `src/components/ShareResourceModal.tsx` *(new)*, `src/components/AppRail.tsx` (**Library** button), `src/components/HtmlPreviewPane.tsx` & `src/components/ResultView.tsx` (**Share** button).
- **M16 — Personal User Settings & Approval-Gated Custom Agents RBAC:**
  - `backend/app/models.py` & `backend/app/db.py`: Added `visibility`, `approval_status`, `created_by_user_id`, `canvas_config` to `AgentDefinition` and `agent_id` to `ApprovalRequest` (`request_type="agent_global"`).
  - `backend/app/routers/admin.py` & `src/components/ApprovalsPanel.tsx`: Added `agent_global` approval queue filtering & Admin-only approve/reject handling.
  - `src/views/UserSettingsView.tsx` *(new)* & `src/App.tsx`: Unified **Settings** screen (`Audit Log`, `My Teams`, `My Skills`, `My Custom Agents`).
- **M17 — Hardened Per-Session Python `.venv` Sandbox, Prompt Gallery, Notification Bell & Desktop Alerts:**
  - `backend/app/harness/python_sandbox.py`, `backend/app/harness/tools.py`, `backend/app/harness/runtime.py`, `backend/app/harness/agents.py`: Strict session-folder jail, `filename` execution for saved `.py` files, and approval-gated `install_sandbox_packages` into per-session `.venv`.
  - `src/components/PromptLibraryModal.tsx` *(new)* wired into `src/views/HomeView.tsx` and `src/views/WorkspaceView.tsx`.
  - `src/lib/notifications.ts` *(new)* wired into `src/lib/mascotBus.ts` and `src/components/Composer.tsx`; Topbar Notification Bell (`bell` icon in `src/components/Icons.tsx`) in `src/App.tsx`; standardized `.btn-back` across `AppConfigView.tsx`, `AppSetupView.tsx`, `TeamSetupView.tsx`, `App.tsx`.
- **M18 — Agent Studio Phase 1 & 1.5 (Miro-Inspired Pfizer Blue Whiteboard, Guided Connectors & Playwright Browsing Script Tab):**
  - `backend/app/routers/agents.py`: Added `GET /api/agents/mine`, `POST /api/agents/studio/generate`, `scope=studio` skill filtering (`STUDIO_EXCLUDED_SKILLS`), and 4 `/api/agents/studio/browser-script/*` endpoints (`generate`, `parse`, `test`, `refine`).
  - `backend/app/harness/browser_script_studio.py` *(new)*, `src/views/AgentStudioView.tsx` *(new)*, `src/components/studio/capabilityCatalog.ts`, `CapabilityConfigEditor.tsx`, `BrowserScriptStudioTab.tsx` *(new)*, `src/components/AppRail.tsx` (**Studio** rail button).
- **M19 — Agent Studio Phase 2 (Multi-Step Visual Workflows, Parallel Fan-Out, If/Else Branching, Approval/Input Gates & Run History Replay):**
  - `backend/app/models.py`: Added `WorkflowRun` (`workflowrun`) and `WorkflowStepRun` (`workflowsteprun`) tables.
  - `backend/app/harness/workflow_runtime.py` *(new)*, `backend/app/harness/agents.py` (`kind == "workflow"` RBAC), `backend/app/routers/agents.py` (`POST /studio/validate-workflow`, `POST /studio/generate-workflow`, `GET /{id}/workflow-runs`), `backend/app/routers/chat.py` (routes `kind == "workflow"` to `stream_workflow_turn` and `workflow_gate` to `stream_workflow_resume`).
  - `src/components/studio/WorkflowNodes.tsx`, `WorkflowInspector.tsx`, `workflowTemplates.ts` *(new)*, `src/views/AgentStudioView.tsx`, `src/components/Composer.tsx` (`Workflows (Flow)` optgroup + inline gate input), `src/components/ResultView.tsx` & `src/views/WorkspaceView.tsx` (horizontal `wf-progress-strip` + `workflow_gate` approval heading).
- **M20 — Refined Studio Edges, Ports & Spacing:**
  - `src/components/studio/StudioEdge.tsx` *(new)*: Rounded-step workflow edges (`18px` radius), bezier hub edges, crisp arrowheads, hover `×` disconnect button, aligned `True`/`False` condition port rows, and wider `356px` column spacing.

---

## 5. High-Conflict Files Watchlist (Surgical 3-Way Merge Only)

Do **NOT** blindly overwrite these files in your Pfizer repo — tell Copilot to merge ONLY the specific hunks while preserving all Pfizer customizations:

| File | What Pfizer Likely Customized (KEEP) | What to Merge From Incoming |
|---|---|---|
| `backend/app/routers/admin.py` | User management endpoints, role assignment, Pfizer RBAC checks | `agent_global` approval handling in `_serialize_approval` / `list_approvals` / `decide_approval` + bottom Guardrails routes (`/admin/guardrails*`) |
| `backend/app/routers/agents.py` & `backend/app/harness/agents.py` | Custom role/visibility checks if modified | `visibility`/`approval_status`/`canvas_config`/`kind="workflow"`, `STUDIO_EXCLUDED_SKILLS`, `/mine`, `/studio/*`, `/{id}/workflow-runs`, `install_sandbox_packages`, `_normalize_bold_spans` |
| `backend/app/routers/chat.py` | Custom auth/headers/context if modified | `studio_test`, `reasoning_effort`, `approve_all_pending`/`reject_all_pending`, `POST /api/export/table-xlsx`, `stream_workflow_turn` / `stream_workflow_resume` hooks |
| `backend/app/harness/copilot_sdk_runtime.py` & `model_routing.py` | **VoX provider BYOK config, custom headers, model mapping** | `reasoning_effort`, delegated subagent `on_approval_pause`, `ToolBinaryResult` PNG vision feedback, Vision QA Continuation #0, `"auto"`/`"user_override"` routing |
| `backend/app/harness/runtime.py` | Custom system prompt/branding or role checks | Guardrail pre-check + system block, subagent approval early-break, batch `stream_action_decision`, `install_sandbox_packages` prompt guidance |
| `backend/app/models.py` & `backend/app/db.py` | Any Pfizer-added User/Role columns | New columns on `AgentDefinition` & `ApprovalRequest`, `_ensure_schema_columns()` entries, and new `WorkflowRun`, `WorkflowStepRun`, `SharedResource` tables |
| `src/App.tsx` | **Pfizer branding/logo, Login/SSO flow, custom User role checks/menus** | Views (`agent-studio`, `library`, `settings`), `SkillHelpModal`, Mascot status bubble, Topbar Notification Bell, `effort` state, `AppRail` callbacks (`onOpenLibrary`, `onOpenAgentStudio`) |
| `src/views/AdminDashboardView.tsx` | **Pfizer User Management tab & role controls** | Add `"guardrails"` tab (`<GuardrailsPanel />`) — do NOT touch Users/Roles tab |
| `src/views/HomeView.tsx` & `src/views/WorkspaceView.tsx` | **Pfizer branding, landing copy, ServiceNow/Dynatrace cards** | Sticky approval dock wiring, `effort`, `contextUsedTokens`, Mascot status emits, `PromptLibraryModal`, `workflowSteps` progress strip |
| `src/components/Composer.tsx` | Any Pfizer UI/model label tweaks | Compact mode dropdown, Model + Effort selectors, Context % donut, unified `+` menu, `/` slash picker, sticky Approval Dock (with `workflow_gate` input), `Workflows (Flow)` optgroup |
| `src/components/ResultView.tsx` & `HtmlPreviewPane.tsx` | Any Pfizer branding/export tweaks | Fullscreen portal + `Esc` exit, final-copy file dropdown, `ShareResourceModal`, `workflowSteps` progress strip, `workflow_gate` heading |
| `src/index.css` | **Pfizer brand tokens, login/topbar/UI overrides** | Keep all Pfizer CSS rules intact; append the new feature CSS blocks at the bottom (Agent Studio, Workflow nodes/edges, Browsing Script, Guardrails, Library, Notification Bell, Mascot bubble, `.btn-back`) |

---

## 6. Database & Runtime Checklist (PostgreSQL & SQLite Safe)

- **Schema Migrations:** `backend/app/db.py` (`_ensure_schema_columns`) automatically runs idempotent `ALTER TABLE ... ADD COLUMN` statements on startup for both SQLite and PostgreSQL, and `SQLModel.metadata.create_all(engine)` creates the 3 new tables (`workflowrun`, `workflowsteprun`, `sharedresource`). No manual SQL migration is required.
- **New Storage Folder:** `backend/shared_library/` is created automatically by `backend/app/routers/library.py` and ignored in `.gitignore`.
- **Zero New Dependencies:** All new features use libraries already in `package.json` (`@xyflow/react`, `swr`, `react`) and `backend/pyproject.toml` (`openpyxl`, `playwright`, `sqlmodel`, `fastapi`).

---

## 7. Ready-to-Paste Master Prompt for GitHub Copilot (Pfizer Laptop)

Paste this prompt into GitHub Copilot Chat in your Pfizer workspace (replace `<INCOMING_PATH_OR_BRANCH>` with the downloaded folder path or git branch/commit):

```text
I am merging new Optimus features from `<INCOMING_PATH_OR_BRANCH>` (which diverged from baseline commit `82e47e6`) into my current Pfizer working branch.

CRITICAL — PRESERVE ALL PFIZER-SPECIFIC CHANGES:
Since `82e47e6`, I made extensive Pfizer-specific changes in my current branch for:
- User roles, Login/SSO, and User Management
- Pfizer branding and custom UI tweaks
- VoX Model Provider configuration & routing
- ServiceNow and Dynatrace integrations

STRICT RULES:
1. NEVER overwrite or modify these Pfizer-owned files:
   - backend/app/auth.py, backend/app/routers/auth.py, src/views/LoginView.tsx
   - backend/app/harness/providers.py, backend/app/routers/providers.py, backend/providers.json, backend/providers.local.json, backend/.env, backend/app/config.py, src/components/ProviderSettingsModal.tsx
   - backend/app/integrations/* (ServiceNow & Dynatrace connectors)
   - backend/app/seed.py
2. Read `CHANGELOG_MERGE_GUIDE.md` from `<INCOMING_PATH_OR_BRANCH>` first.
3. Before editing any modified file, compare my local file against `82e47e6` so you can see my Pfizer edits, and merge ONLY the new feature hunks without reverting my Pfizer changes.
4. If any incoming router/component calls auth/role helpers (e.g. `is_admin_user`, `is_site_manager_user`, `require_approver`) or VoX model calls (`vision_qa.py`, `model_routing.py`, `copilot_sdk_runtime.py`), adapt the incoming code to match my Pfizer implementation — never weaken or replace my Pfizer auth/VoX code.
5. In `src/index.css`, keep all my Pfizer branding/theme/layout rules intact and only append/merge the new feature CSS classes.

EXECUTE IN 4 SAFE WAVES (pause and ask me to confirm after each wave):

- **Wave 1 (Zero-Conflict New Files & Schema):**
  1. Copy all net-new backend & frontend files and vendored assets listed in Section 3 of `CHANGELOG_MERGE_GUIDE.md` (verify none collide locally first).
  2. Merge `backend/app/models.py`, `backend/app/db.py`, `backend/app/main.py`, and `.gitignore`.
  3. Verify `uv run python -c "from app.main import create_app; create_app()"` succeeds.

- **Wave 2 (Backend Harness & Routers):**
  Surgically merge hunks into:
  - `backend/app/harness/`: `agents.py`, `browser_engine.py`, `copilot_sdk_runtime.py`, `gsap_skill_pack.py`, `gsap_vendor.py`, `model_routing.py`, `presentation_builder.py`, `python_sandbox.py`, `runtime.py`, `session_cleanup.py`, `skill_store.py`, `tools.py`, `visual_builder.py`
  - `backend/app/routers/`: `admin.py` (preserve my User Management endpoints!), `agents.py`, `apps.py`, `chat.py`, `skills.py`
  Run `uv run pytest -q` (focusing on core + new tests) and report any failures.

- **Wave 3 (Frontend Types, Shared Components & Styles):**
  Surgically merge hunks into:
  - `src/types.ts`, `src/lib/mascotBus.ts`, `src/components/Icons.tsx`
  - `src/components/`: `AppRail.tsx`, `ApprovalsPanel.tsx`, `Composer.tsx`, `HtmlPreviewPane.tsx`, `MarkdownBody.tsx`, `ResultView.tsx`, `SkillStudioPanel.tsx`
  - `src/index.css` (append new feature styles without overriding my Pfizer branding/UI rules)

- **Wave 4 (Frontend Views & Final Verification):**
  Surgically merge hunks into:
  - `src/App.tsx` (preserve my Pfizer branding, login flow & role logic; wire `agent-studio`, `library`, `settings`, `SkillHelpModal`, Notification Bell, Mascot bubble, `effort`)
  - `src/views/`: `AdminDashboardView.tsx` (add Guardrails tab only — keep my Users/Roles tab!), `HomeView.tsx`, `WorkspaceView.tsx`, `AppConfigView.tsx`, `AppSetupView.tsx`, `TeamSetupView.tsx`
  Run `pnpm exec tsc --noEmit && pnpm run build` and `uv run pytest -q`, and summarize any manual checks needed for VoX, SSO/roles, ServiceNow, and Dynatrace.

Start by reading `CHANGELOG_MERGE_GUIDE.md` and inspecting my local `git diff 82e47e6 --stat` so you can present a conflict-aware plan for Wave 1.
```
