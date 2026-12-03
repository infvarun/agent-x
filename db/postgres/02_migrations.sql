-- =============================================================================
-- Optimus — Idempotent PostgreSQL Incremental Schema Migrations
-- Mirrors backend/app/db.py::_ensure_schema_columns()
-- Safe to run repeatedly on an existing PostgreSQL database without data loss.
-- =============================================================================

BEGIN;

-- User SSO, RBAC & Site Manager columns
ALTER TABLE IF EXISTS public."user" ADD COLUMN IF NOT EXISTS network_id VARCHAR NOT NULL DEFAULT '';
ALTER TABLE IF EXISTS public."user" ADD COLUMN IF NOT EXISTS cn_groups JSON NOT NULL DEFAULT '[]'::json;
ALTER TABLE IF EXISTS public."user" ADD COLUMN IF NOT EXISTS is_admin BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE IF EXISTS public."user" ADD COLUMN IF NOT EXISTS is_site_manager BOOLEAN NOT NULL DEFAULT FALSE;

-- Team CN group mappings & onboarding approval workflow columns
ALTER TABLE IF EXISTS public.team ADD COLUMN IF NOT EXISTS lead_cn_group VARCHAR NOT NULL DEFAULT '';
ALTER TABLE IF EXISTS public.team ADD COLUMN IF NOT EXISTS member_cn_group VARCHAR NOT NULL DEFAULT '';
ALTER TABLE IF EXISTS public.team ADD COLUMN IF NOT EXISTS approval_status VARCHAR NOT NULL DEFAULT 'approved';
ALTER TABLE IF EXISTS public.team ADD COLUMN IF NOT EXISTS requested_by_user_id INTEGER;

-- TeamMember approval workflow column
ALTER TABLE IF EXISTS public.teammember ADD COLUMN IF NOT EXISTS approval_status VARCHAR NOT NULL DEFAULT 'approved';

-- TeamApplication approval workflow columns
ALTER TABLE IF EXISTS public.teamapplication ADD COLUMN IF NOT EXISTS approval_status VARCHAR NOT NULL DEFAULT 'approved';
ALTER TABLE IF EXISTS public.teamapplication ADD COLUMN IF NOT EXISTS requested_by_user_id INTEGER;

-- Conversation per-session auto-allow permissions & unique temporary session workspace folder
ALTER TABLE IF EXISTS public.conversation ADD COLUMN IF NOT EXISTS session_permissions JSON NOT NULL DEFAULT '[]'::json;
ALTER TABLE IF EXISTS public.conversation ADD COLUMN IF NOT EXISTS workspace_folder VARCHAR NOT NULL DEFAULT '';

-- ModelProvider BYOK wire API & Azure version columns
ALTER TABLE IF EXISTS public.modelprovider ADD COLUMN IF NOT EXISTS wire_api VARCHAR NOT NULL DEFAULT 'completions';
ALTER TABLE IF EXISTS public.modelprovider ADD COLUMN IF NOT EXISTS azure_api_version VARCHAR NOT NULL DEFAULT '';

-- VaultSecret environment & per-user private scope columns
ALTER TABLE IF EXISTS public.vaultsecret ADD COLUMN IF NOT EXISTS scope_env VARCHAR NOT NULL DEFAULT '';
ALTER TABLE IF EXISTS public.vaultsecret ADD COLUMN IF NOT EXISTS scope_user_id INTEGER;

COMMIT;
