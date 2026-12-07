# Optimus — GitHub Copilot Selective Merge & Change Manifest

> **Git Baseline:** `82e47e6` (`origin/main` — *"Redesign Command Center with Solution Overview, Human in loop, and Visualizer Agent (MermaidJS + GSAP)"*)
> **Delta Summary:** **27 modified files** + **11 net-new files/directories** (`+8,484 / -752` lines across tracked files, plus vendored skill & GSAP assets).
> **Purpose:** Safely port ONLY the new improvements from this branch onto your Pfizer laptop codebase **without overriding** any Pfizer-specific changes (SSO/PingFed, Mule headers, provider keys, custom connectors, or local UI tweaks) you made after downloading the last zip.

---

## 1. Recommended Safe Check-In & Merge Workflow

> [!TIP]
> **Push to a feature branch (or PR) instead of force-overwriting your Pfizer laptop branch:**
> 1. Check in and push these changes from this machine (e.g., to `main` or a dedicated branch like `feat/optimus-v2-upgrades`).
> 2. On your Pfizer laptop, fetch/pull that branch as a reference (e.g., `git fetch origin` or download the updated branch into a side-by-side folder) while keeping your Pfizer working branch checked out.
> 3. Give GitHub Copilot the **Ready-to-Paste Copilot Prompt** in Section 5 along with this manifest so it surgically ports each module while preserving your local Pfizer edits.

---

## 2. Net-New Files & Directories (Zero Conflict Risk — Safe to Copy Directly)

These files did **not** exist at commit `82e47e6`. Unless you created identically named files on your Pfizer laptop, they can be copied directly:

| Path | Feature Module | Purpose |
|---|---|---|
| `backend/app/harness/vision_qa.py` | Module 8 (Vision Self-Critique) | Multimodal Vision QA Critic inspecting Playwright PNGs via `/v1/responses` or `/v1/chat/completions` |
| `backend/app/harness/curated_skills_pack.py` | Module 4 (Curated Skills & `/slash`) | 4 curated skill packs, 27 `/slash` command definitions, Day-0 filtering, composer rotating hints |
| `backend/app/harness/dynatrace_skill_pack.py` | Module 3 (Dynatrace 8.0.1 Skill) | Official Dynatrace 8.0.1 Grail & DQL skill pack seeder/upgrader |
| `backend/app/harness/skill_creator_pack.py` | Module 2 (Skill Creator Studio) | Skill Creator global seed, deterministic `SKILL.md` validator (`validate_skill_files`), description optimizer |
| `backend/app/harness/vendor/DrawSVGPlugin.min.js` | Module 5 (GSAP Motion Studio v2) | Vendored offline GSAP DrawSVG plugin for self-contained HTML decks |
| `backend/app/harness/vendor/MotionPathPlugin.min.js` | Module 5 (GSAP Motion Studio v2) | Vendored offline GSAP MotionPath plugin for animated dataflow packets |
| `backend/app/harness/vendor/curated_skills/` | Module 4 (Curated Skills) | Vendored markdown packages (`operations/`, `support/`, `humanize/`, `playground/`, `ai_engineering/`) |
| `backend/app/harness/vendor/dynatrace/` | Module 3 (Dynatrace 8.0.1 Skill) | Vendored Dynatrace 8.0.1 progressive-disclosure skill references & prompts |
| `backend/app/harness/vendor/skill-creator/` | Module 2 (Skill Creator Studio) | Vendored Skill Creator package (`SKILL.md`, eval scripts, references, viewer) |
| `src/components/SkillHelpModal.tsx` | Module 4 (Skill Help & Discovery) | Searchable Help modal ("Know what skill to use") with examples & one-click "Try in chat" insertion |
| `src/lib/skillBus.ts` | Module 4 (Skill Help & Discovery) | Lightweight event bus (`emitOpenSkillHelp`, `onOpenSkillHelp`, `emitComposerInsert`, `onComposerInsert`) |

*(Optional dev skill folder: `.agents/skills/skill-creator/` — workspace agent skill only, not required by the Optimus runtime.)*

---

## 3. Feature-by-Feature Change Manifest (27 Modified Files)

Use this breakdown to cherry-pick all 13 modules or select only the modules you want.

### Module 1 — Home App Pulse & Landing Modernization
- **`backend/app/routers/apps.py`**: Added `GET /api/my-apps/pulse` returning per-app incident/problem counts and configuration health across teams.
- **`src/views/HomeView.tsx`**: Added live App Pulse summary strip, "Jump back in" conversation resume cards, quick sample SLA dashboard launcher, and refined chat-open vs idle layout.
- **`src/types.ts`**: Added `AppPulseItem` type and `file_count` / `has_html` fields on `ConversationSummary`.

### Module 2 — Skill Creator Global Seed, Validator & Description Optimizer
- **`backend/app/harness/skill_creator_pack.py`** *(new)* + **`backend/app/harness/vendor/skill-creator/`** *(new)*.
- **`backend/app/harness/skill_store.py`**: Auto-seeds global `skill-creator` package, supports `upgrade_if_version_differs`, and exposes validation/optimization helpers.
- **`backend/app/routers/skills.py`**: Added `GET /api/skills/{skill_id}/validate` and `POST /api/skills/{skill_id}/optimize-description`.
- **`src/components/SkillStudioPanel.tsx`**: Added **Validate** badge/panel and **Optimize Description** workflow in Skill Studio.

### Module 3 — Dynatrace 8.0.1 Grail & DQL Skill Upgrade
- **`backend/app/harness/dynatrace_skill_pack.py`** *(new)* + **`backend/app/harness/vendor/dynatrace/`** *(new)*.
- **`backend/app/harness/skill_store.py`**: Auto-seeds/upgrades `dynatrace-grail-dql` to v8.0.1 with progressive-disclosure references.

### Module 4 — Curated Enterprise Skills Pack, 27 `/slash` Commands & Help Modal
- **`backend/app/harness/curated_skills_pack.py`** *(new)* + **`backend/app/harness/vendor/curated_skills/`** *(new)*.
- **`backend/app/routers/skills.py`**: Added `GET /api/skills/commands` returning RBAC/Day-0-scoped slash commands and rotating composer hints.
- **`src/components/SkillHelpModal.tsx`** *(new)* + **`src/lib/skillBus.ts`** *(new)*.
- **`src/App.tsx`**: Added topbar **Help** button, featured **"Know what skill to use"** item in Mascot menu, and mounted `<SkillHelpModal>`.
- **`src/components/Composer.tsx`**: Added live `/` slash-command autocomplete portal popover, active leading `/command` badge bar, rotating skill hints, and `onComposerInsert` subscription.
- **`src/types.ts`**: Added `SlashSkillCommand` and `SlashCommandsPayload`.

### Module 5 — GSAP Motion Studio v2.0 + Offline DrawSVG & MotionPath Plugins
- **`backend/app/harness/vendor/DrawSVGPlugin.min.js`** *(new)* & **`MotionPathPlugin.min.js`** *(new)*.
- **`backend/app/harness/gsap_vendor.py`**: Updated `gsap_inline_tag()` and HTML post-processor (`inline_vendor_scripts()`) to inline `DrawSVGPlugin` and `MotionPathPlugin` offline (zero CDN calls).
- **`backend/app/harness/gsap_skill_pack.py`**: Upgraded `gsap-motion-studio` to `v2.0.0` with `references/keynote-deck-playbook.md` and `upgrade_if_version_differs: True`.

### Module 6 — Animated Presentation Dataflow Engine & Fullscreen Preview Exit
- **`backend/app/harness/presentation_builder.py`**:
  - Added rich conceptual animated SVG dataflow layouts (`pipeline`, `hub`, `cause_effect`, `loop`) and topic-aware Slide 1 cover visual (`buildTopicCoverVisual`).
  - Fixed inactive slide ghost-box leakage (`display: none` instead of `visibility: hidden`).
  - Fixed invisible flat SVG connectors (`gradientUnits="userSpaceOnUse"`), protruding top card stripes (`<clipPath>`), SVG multi-line `<tspan>` text wrapping, and Dark Mode contrast tokens.
  - Added `Escape` key `postMessage({ type: "optimus-exit-fullscreen" })` bridge.
- **`src/components/HtmlPreviewPane.tsx`** & **`src/components/ResultView.tsx`**: Portaled fullscreen preview into `document.body` (`z-index: 1300`), added explicit `Exit Fullscreen [Esc]` button, and wired `Escape` + iframe `postMessage` listener.

### Module 7 — MermaidJS + GSAP Visualizer Fixes
- **`backend/app/harness/visual_builder.py`**:
  - `_clean_mermaid()` now sanitizes `;` and `#` inside `sequenceDiagram` messages/notes so Mermaid 11 never throws `Syntax error in text`.
  - Fixed GSAP entrance animation to animate `opacity` only on Mermaid SVG `.node` / `.actor` elements (never `clearProps: "transform"`, which previously erased Mermaid's `transform="translate(x,y)"` and collapsed nodes to `(0,0)`).
  - Enabled `suppressErrorRendering: true`, removed orphan error SVGs, fixed `.diagram-stage` flex alignment, and surfaced `window.__OPTIMUS_MERMAID_ERROR__` transparently for QA.

### Module 8 — Playwright DOM/SVG QA + Multimodal Vision Self-Critique Loop
- **`backend/app/harness/vision_qa.py`** *(new)*: Multimodal Vision Critic (`run_vision_critique()`) inspecting up to 5 screenshots per verification pass.
- **`backend/app/harness/browser_engine.py`**:
  - Added `_run_visual_audit()` checking multi-slide presentations, SVG connectors, border distortion, text overflow, pairwise overlap, WCAG contrast, Mermaid syntax/bomb errors, and collapsed/clipped Mermaid nodes.
  - Integrated `run_vision_critique()` into both `open_url()` and `click()` on local HTML previews.
- **`backend/app/harness/copilot_sdk_runtime.py`**:
  - Attached rendered PNGs directly to `ToolResult.binary_results_for_llm` (`ToolBinaryResult`) for vision-capable models.
  - Added **Autonomous Continuation #0 (Mandatory Visual & Vision Self-Critique Gate)**: automatically intercepts and forces up to 2 fix-and-reverify passes whenever `verified_ok` is `false`.
- **`src/types.ts`**: Added `VisualAuditIssue`, `VisionCritiqueSummary`, and `VisualAuditReport`.

### Module 9 — Strict Approval Guard Enforcement + Batch Session Approval + Sticky Composer Approval Bar
- **`backend/app/harness/copilot_sdk_runtime.py`**: Added `on_approval_pause` / `pause_for_approval` abort handling so write tools invoked by **delegated subagents** (`delegate_to_agent` or native subagents) immediately halt the parent turn, suppress post-approval streaming/tools, and wait for user approval. Added `"*"` wildcard support in `session_permissions`.
- **`backend/app/harness/runtime.py`**: Fixed `_run_subagent` & `_run_loop` early-break on `pending_created`; updated `stream_action_decision()` to support `approve_all_pending` (resolves all pending actions and grants `"*"` + tool names for the session while keeping destructive commands blocked) and `reject_all_pending`.
- **`backend/app/routers/chat.py`**: Added `approve_all_pending` and `reject_all_pending` to `DecideActionRequest`.
- **`src/components/Composer.tsx`**: Added `.composer-approval-dock` sticky bar attached to the top of the Chat Input box with **Quick Approve**, **Approve All for Session**, **Deny**, count badge, and expandable **Inspect** payload preview.
- **`src/views/HomeView.tsx`**, **`src/views/WorkspaceView.tsx`**, **`src/components/ResultView.tsx`**: Wired combined live + saved `pendingApprovalActions`, instant `action_resolved` upsert, batch options on `decideAction()`, and readable `"All non-destructive tools"` label for `"*"` session permission.

### Module 10 — Composer UX Overhaul (Mode Selector, Model + Effort Selectors, Context Donut, Unified `+` Menu)
- **`src/components/Composer.tsx`**:
  - Converted `Ask | Plan | Agent` 3-button toggle into compact `.composer-mode-select` dropdown.
  - Added **Model Selector** (`Auto` + provider-grouped chat models) and **Effort Selector** (`Auto`, `Low`, `Med`, `High`).
  - Added **Context Window % SVG Donut Chart** right before `+` with live token estimate and threshold colors (Pfizer Blue / Amber / Coral).
  - Replaced separate `/` and paperclip buttons with a single **`+`** button opening a popover for **Use a Skill (`/`)**, **Attach File or Screenshot**, and **Know what skill to use**.
- **`src/views/HomeView.tsx`**: Scoped `History` button inside Composer to the Home idle screen only (`onOpenHistory={isChatOpen ? undefined : ...}`); added `effort` & `contextUsedTokens`.
- **`src/views/WorkspaceView.tsx`** & **`src/App.tsx`**: Added `effort` (`ReasoningEffort`) state and passed `effort`, `onEffort`, `availableModels` (sorted with default provider first), and `contextUsedTokens`.
- **`backend/app/harness/model_routing.py`**: Added `"auto"` and `"user_override"` handling in `resolve_task_model()`.
- **`backend/app/routers/chat.py`**, **`backend/app/harness/runtime.py`**, **`backend/app/harness/copilot_sdk_runtime.py`**: Wired `reasoning_effort` end-to-end into Copilot SDK BYOK sessions (safely skipping incompatible `chat_completions` / non-thinking Ollama models).

### Module 11 — Bold Markdown Fix & 10-Row Table Limit with Native CSV / `.xlsx` Export
- **`backend/app/harness/agents.py`**: Replaced broken `**` regex in `clean_enterprise_markdown()` with balanced `_normalize_bold_spans()` so adjacent bold spans never eat spaces or break CommonMark (`**Check.**Have` → `**Check.** Have`).
- **`backend/app/routers/chat.py`**: Added `POST /api/export/table-xlsx` generating Pfizer-styled `.xlsx` workbooks via `openpyxl`.
- **`src/components/MarkdownBody.tsx`**: Added `normalizeMarkdownBold()` safeguard for existing messages, capped rendered tables at **10 rows** with a `"This table has N rows (showing first 10)..."` banner and **Download CSV** / **Download XLSX** buttons.

### Module 12 — 8-Second Transient Mascot Status Speech Bubble
- **`src/lib/mascotBus.ts`**: Added `MascotBubble`, `emitMascotStatus(text, tone, 8000)`, `dismissMascotStatus()`, and automatic `"I am working on it!"` / `"Completed working!"` announcements in `setMascotWorking()`.
- **`src/App.tsx`**, **`src/views/HomeView.tsx`**, **`src/views/WorkspaceView.tsx`**: Rendered tiny floating `.mascot-status-bubble` directly below the topbar Mascot and emitted `"Please Approve"`, `"Approved — working on it!"`, `"Action denied"`, and error statuses.

### Module 13 — Preview File Dropdown (Default Final Copy), Removed Visual Check Tab & 24h Screenshot Cleanup
- **`src/components/HtmlPreviewPane.tsx`** & **`src/views/HomeView.tsx`**:
  - Removed the `Visual Check` tab (keeping `Live Preview`, `HTML Source`, and the compact `Verified` pill).
  - Replaced horizontal filename pills with a single Pfizer Blue file dropdown that deduplicates files and always selects the **final deliverable copy** by default (ranking scratch `*-check.html` files below it).
- **`backend/app/harness/session_cleanup.py`**: Added `cleanup_expired_visual_checks(ttl_hours=24.0)` deleting `browser_step_*.png` files and `SessionFile(source="browser")` rows older than 1 day on startup and every cleanup cycle.
- **`backend/tests/test_api.py`**: Added comprehensive regression tests covering all modules above.

---

## 4. High-Conflict Files Watchlist (Merge Carefully on Pfizer Laptop)

> [!WARNING]
> Do **NOT** blindly overwrite these files with `git checkout` if you edited them on your Pfizer laptop—merge by feature hunks instead:
> - **Never overwrite local environment/secrets:** `backend/.env`, `backend/providers.json`, `backend/app/config.py`, `backend/app/auth.py` (Note: none of these 4 files were touched in this diff!).
> - **Careful 3-way merge recommended:**
>   1. `src/App.tsx` (topbar Help button, Mascot bubble, `effort` state, sorted `availableModels`)
>   2. `src/index.css` (all new styles were appended cleanly near the bottom of the file, lines ~7200–8640 — very easy to append without colliding with earlier rules!)
>   3. `src/views/HomeView.tsx` & `src/views/WorkspaceView.tsx` (`pendingApprovalActions`, `decideAction` batch flags, `effort`, `contextUsedTokens`, Mascot status emits, App Pulse)
>   4. `src/components/Composer.tsx` (mode selector, model + effort selectors, context donut, unified `+` menu, sticky approval dock, `/` slash autocomplete)
>   5. `backend/app/harness/copilot_sdk_runtime.py` & `backend/app/harness/runtime.py` (delegated approval pause, `ToolBinaryResult` + Vision QA Continuation #0, `reasoning_effort`, batch `stream_action_decision`)
>   6. `backend/app/routers/chat.py` (`reasoning_effort`, `approve_all_pending`/`reject_all_pending`, `POST /api/export/table-xlsx`)

---

## 5. Ready-to-Paste Prompt for GitHub Copilot on Your Pfizer Laptop

Copy and paste the prompt below into GitHub Copilot Chat on your Pfizer laptop (along with this file or the incoming branch/commit SHA):

```text
I have local Pfizer-specific changes in my current workspace that MUST be preserved (never overwrite my auth/SSO, Mule/proxy headers, provider config, custom connectors, or local UI tweaks).

I want you to selectively port ONLY the new feature modules from commit/branch `<NEW_BRANCH_OR_COMMIT>` (compared against base commit `82e47e6`) into my current working branch using the manifest below:

1. Copy all net-new files directly (verify none exist locally first):
   - backend/app/harness/vision_qa.py
   - backend/app/harness/curated_skills_pack.py
   - backend/app/harness/dynatrace_skill_pack.py
   - backend/app/harness/skill_creator_pack.py
   - backend/app/harness/vendor/DrawSVGPlugin.min.js
   - backend/app/harness/vendor/MotionPathPlugin.min.js
   - backend/app/harness/vendor/curated_skills/
   - backend/app/harness/vendor/dynatrace/
   - backend/app/harness/vendor/skill-creator/
   - src/components/SkillHelpModal.tsx
   - src/lib/skillBus.ts

2. Surgically merge ONLY the new hunks (do NOT drop or revert my existing local edits) for these modified files:
   - Backend:
     * backend/app/harness/agents.py (_normalize_bold_spans fix)
     * backend/app/harness/browser_engine.py (_run_visual_audit + Mermaid/Vision QA integration)
     * backend/app/harness/copilot_sdk_runtime.py (delegated approval pause, reasoning_effort, ToolBinaryResult PNG vision feedback, Vision QA Continuation #0)
     * backend/app/harness/runtime.py (subagent approval break, batch approve_all_pending/reject_all_pending + '*' session permission, reasoning_effort)
     * backend/app/harness/session_cleanup.py (24h cleanup_expired_visual_checks)
     * backend/app/harness/visual_builder.py (Mermaid ';' sanitizer, opacity-only GSAP animation, error cleanup)
     * backend/app/harness/presentation_builder.py (dataflow SVG diagrams, clipPath/gradient/tspan fixes, fullscreen Escape bridge)
     * backend/app/harness/gsap_vendor.py & gsap_skill_pack.py (DrawSVG/MotionPath offline inline + v2.0.0 playbook)
     * backend/app/harness/model_routing.py ('auto' + 'user_override')
     * backend/app/harness/skill_store.py & tools.py (curated/dynatrace/skill-creator seeds & tools)
     * backend/app/routers/chat.py (reasoning_effort, approve_all_pending/reject_all_pending, POST /api/export/table-xlsx)
     * backend/app/routers/skills.py (GET /commands, GET /{id}/validate, POST /{id}/optimize-description)
     * backend/app/routers/apps.py (GET /my-apps/pulse)
   - Frontend:
     * src/types.ts (ReasoningEffort, VisualAuditReport/VisionCritiqueSummary, SlashCommandsPayload, AppPulseItem)
     * src/lib/mascotBus.ts (8-second transient MascotBubble status bus)
     * src/components/MarkdownBody.tsx (normalizeMarkdownBold + 10-row table cap + CSV/XLSX download)
     * src/components/HtmlPreviewPane.tsx (fullscreen portal + Esc exit, removed Visual Check tab, single final-copy file dropdown)
     * src/components/Composer.tsx (compact Ask/Plan/Agent dropdown, Model + Effort selectors, Context % donut chart, unified '+' menu, sticky Approval Guard dock, '/' slash picker)
     * src/components/ResultView.tsx (fullscreen exit + '*' session permission label)
     * src/components/SkillStudioPanel.tsx (Validate & Optimize Description)
     * src/App.tsx (Help button, SkillHelpModal, Mascot status bubble, effort state, sorted models)
     * src/views/HomeView.tsx & src/views/WorkspaceView.tsx (sticky approval wiring, effort, contextUsedTokens, Mascot status triggers, App Pulse, Home-only History button)
     * src/index.css (append new CSS blocks without removing my local styles)

Rules:
- Show me a plan first listing any files that have local changes on my branch so we resolve each conflict cleanly.
- Never touch backend/.env, backend/providers.json, backend/app/auth.py, or backend/app/config.py.
- After merging, run `pnpm exec tsc --noEmit && pnpm run build` and `uv run pytest -q` to verify everything compiles and passes.
```
