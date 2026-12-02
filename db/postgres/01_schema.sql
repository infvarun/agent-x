-- =============================================================================
-- Optimus (Pfizer Digital Application Operations Copilot)
-- PostgreSQL 16 Full Schema DDL (24 Tables, Sequences, Indexes & Foreign Keys)
-- Source of truth: backend/app/models.py + backend/app/db.py
-- Apply on a fresh database:
--   psql "postgresql://optimus:optimus_dev_password@127.0.0.1:5432/optimus" -f db/postgres/01_schema.sql
-- =============================================================================

--
-- PostgreSQL database dump
--


-- Dumped from database version 16.16
-- Dumped by pg_dump version 16.16

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: agentdefinition; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.agentdefinition (
    id integer NOT NULL,
    slug character varying NOT NULL,
    name character varying NOT NULL,
    role character varying NOT NULL,
    description character varying NOT NULL,
    icon character varying NOT NULL,
    kind character varying NOT NULL,
    enabled boolean NOT NULL,
    default_model character varying NOT NULL,
    system_prompt character varying NOT NULL,
    tools json,
    skills json,
    scope_team_id integer,
    scope_app_id integer,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL
);


--
-- Name: agentdefinition_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.agentdefinition_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: agentdefinition_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.agentdefinition_id_seq OWNED BY public.agentdefinition.id;


--
-- Name: appmanager; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.appmanager (
    id integer NOT NULL,
    team_app_id integer NOT NULL,
    user_id integer NOT NULL,
    granted_by_user_id integer,
    created_at timestamp with time zone NOT NULL
);


--
-- Name: appmanager_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.appmanager_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: appmanager_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.appmanager_id_seq OWNED BY public.appmanager.id;


--
-- Name: approvalrequest; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.approvalrequest (
    id integer NOT NULL,
    request_type character varying NOT NULL,
    status character varying NOT NULL,
    requester_user_id integer NOT NULL,
    team_id integer,
    team_app_id integer,
    target_label character varying NOT NULL,
    note character varying NOT NULL,
    decision_note character varying NOT NULL,
    decided_by_user_id integer,
    created_at timestamp with time zone NOT NULL,
    decided_at timestamp with time zone
);


--
-- Name: approvalrequest_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.approvalrequest_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: approvalrequest_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.approvalrequest_id_seq OWNED BY public.approvalrequest.id;


--
-- Name: auditlog; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.auditlog (
    id integer NOT NULL,
    user_id integer,
    action character varying NOT NULL,
    target character varying NOT NULL,
    detail json,
    created_at timestamp with time zone NOT NULL
);


--
-- Name: auditlog_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.auditlog_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: auditlog_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.auditlog_id_seq OWNED BY public.auditlog.id;


--
-- Name: conversation; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.conversation (
    id integer NOT NULL,
    user_id integer NOT NULL,
    team_id integer,
    team_app_id integer,
    title character varying NOT NULL,
    pinned boolean NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    session_permissions json DEFAULT '[]'::json NOT NULL
);


--
-- Name: conversation_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.conversation_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: conversation_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.conversation_id_seq OWNED BY public.conversation.id;


--
-- Name: customconnector; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.customconnector (
    id integer NOT NULL,
    slug character varying NOT NULL,
    name character varying NOT NULL,
    category character varying NOT NULL,
    description character varying NOT NULL,
    icon character varying NOT NULL,
    scope character varying NOT NULL,
    scope_team_id integer,
    scope_app_id integer,
    config_schema json,
    secret_keys json,
    code character varying NOT NULL,
    is_inbuilt boolean NOT NULL,
    enabled boolean NOT NULL,
    created_by character varying NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL
);


--
-- Name: customconnector_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.customconnector_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: customconnector_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.customconnector_id_seq OWNED BY public.customconnector.id;


--
-- Name: dt_log; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.dt_log (
    id integer NOT NULL,
    "timestamp" timestamp with time zone NOT NULL,
    entity character varying NOT NULL,
    service_name character varying NOT NULL,
    loglevel character varying NOT NULL,
    status_code integer NOT NULL,
    trace_id character varying NOT NULL,
    host character varying NOT NULL,
    content character varying NOT NULL,
    attributes json
);


--
-- Name: dt_log_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.dt_log_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: dt_log_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.dt_log_id_seq OWNED BY public.dt_log.id;


--
-- Name: dt_problem; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.dt_problem (
    problem_id character varying NOT NULL,
    display_id character varying NOT NULL,
    title character varying NOT NULL,
    severity character varying NOT NULL,
    status character varying NOT NULL,
    impact character varying NOT NULL,
    entity character varying NOT NULL,
    root_cause character varying NOT NULL,
    affected_users integer NOT NULL,
    start_time timestamp with time zone NOT NULL,
    end_time timestamp with time zone
);


--
-- Name: message; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.message (
    id integer NOT NULL,
    conversation_id integer NOT NULL,
    role character varying NOT NULL,
    content character varying NOT NULL,
    tool_calls json,
    tool_call_id character varying,
    name character varying,
    meta json,
    created_at timestamp with time zone NOT NULL
);


--
-- Name: message_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.message_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: message_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.message_id_seq OWNED BY public.message.id;


--
-- Name: modelprovider; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.modelprovider (
    id integer NOT NULL,
    provider_id character varying NOT NULL,
    label character varying NOT NULL,
    provider_type character varying NOT NULL,
    base_url character varying NOT NULL,
    base_url_env character varying NOT NULL,
    api_key_enc character varying NOT NULL,
    api_key_env character varying NOT NULL,
    headers_enc json,
    headers_env json,
    enabled boolean NOT NULL,
    discover_models boolean NOT NULL,
    models json,
    temperature double precision NOT NULL,
    max_tokens integer,
    notes character varying NOT NULL,
    is_inbuilt boolean NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    wire_api character varying DEFAULT 'completions'::character varying NOT NULL,
    azure_api_version character varying DEFAULT ''::character varying NOT NULL
);


--
-- Name: modelprovider_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.modelprovider_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: modelprovider_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.modelprovider_id_seq OWNED BY public.modelprovider.id;


--
-- Name: pendingaction; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.pendingaction (
    id integer NOT NULL,
    conversation_id integer NOT NULL,
    message_id integer NOT NULL,
    tool_call_id character varying NOT NULL,
    tool character varying NOT NULL,
    arguments json,
    summary character varying NOT NULL,
    status character varying NOT NULL,
    result json,
    decided_by integer,
    created_at timestamp with time zone NOT NULL,
    decided_at timestamp with time zone
);


--
-- Name: pendingaction_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.pendingaction_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: pendingaction_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.pendingaction_id_seq OWNED BY public.pendingaction.id;


--
-- Name: sessionfile; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.sessionfile (
    id integer NOT NULL,
    conversation_id integer NOT NULL,
    filename character varying NOT NULL,
    mime_type character varying NOT NULL,
    size_bytes integer NOT NULL,
    description character varying NOT NULL,
    source character varying NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL
);


--
-- Name: sessionfile_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.sessionfile_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: sessionfile_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.sessionfile_id_seq OWNED BY public.sessionfile.id;


--
-- Name: skillfile; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.skillfile (
    id integer NOT NULL,
    skill_id integer NOT NULL,
    path character varying NOT NULL,
    content character varying NOT NULL,
    mime_type character varying NOT NULL,
    size_bytes integer NOT NULL,
    sha256 character varying NOT NULL,
    updated_at timestamp with time zone NOT NULL
);


--
-- Name: skillfile_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.skillfile_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: skillfile_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.skillfile_id_seq OWNED BY public.skillfile.id;


--
-- Name: skillpackage; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.skillpackage (
    id integer NOT NULL,
    slug character varying NOT NULL,
    name character varying NOT NULL,
    display_name character varying NOT NULL,
    description character varying NOT NULL,
    compatibility character varying NOT NULL,
    license character varying NOT NULL,
    version character varying NOT NULL,
    scope character varying NOT NULL,
    scope_team_id integer,
    scope_app_id integer,
    target_agents json,
    enabled boolean NOT NULL,
    metadata_json json,
    source_summary character varying NOT NULL,
    created_by character varying NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL
);


--
-- Name: skillpackage_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.skillpackage_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: skillpackage_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.skillpackage_id_seq OWNED BY public.skillpackage.id;


--
-- Name: sn_change_request; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.sn_change_request (
    sys_id character varying NOT NULL,
    number character varying NOT NULL,
    short_description character varying NOT NULL,
    description character varying NOT NULL,
    type character varying NOT NULL,
    state character varying NOT NULL,
    risk character varying NOT NULL,
    assignment_group character varying NOT NULL,
    requested_by character varying NOT NULL,
    cmdb_ci character varying NOT NULL,
    implementation_plan character varying NOT NULL,
    backout_plan character varying NOT NULL,
    test_plan character varying NOT NULL,
    planned_start timestamp with time zone,
    planned_end timestamp with time zone,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL
);


--
-- Name: sn_cmdb_ci; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.sn_cmdb_ci (
    sys_id character varying NOT NULL,
    number character varying NOT NULL,
    name character varying NOT NULL,
    kind character varying NOT NULL,
    description character varying NOT NULL,
    owner character varying NOT NULL,
    support_group character varying NOT NULL,
    service character varying NOT NULL,
    offering character varying NOT NULL,
    dynatrace_entity character varying NOT NULL,
    environment character varying NOT NULL
);


--
-- Name: sn_incident; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.sn_incident (
    sys_id character varying NOT NULL,
    number character varying NOT NULL,
    short_description character varying NOT NULL,
    description character varying NOT NULL,
    priority character varying NOT NULL,
    state character varying NOT NULL,
    assignment_group character varying NOT NULL,
    assigned_to character varying NOT NULL,
    caller character varying NOT NULL,
    opened_by character varying NOT NULL,
    service character varying NOT NULL,
    offering character varying NOT NULL,
    cmdb_ci character varying NOT NULL,
    category character varying NOT NULL,
    work_notes json,
    opened_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    resolved_at timestamp with time zone
);


--
-- Name: sn_request_item; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.sn_request_item (
    sys_id character varying NOT NULL,
    number character varying NOT NULL,
    short_description character varying NOT NULL,
    state character varying NOT NULL,
    assignment_group character varying NOT NULL,
    requested_for character varying NOT NULL,
    cmdb_ci character varying NOT NULL,
    opened_at timestamp with time zone NOT NULL
);


--
-- Name: systemsetting; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.systemsetting (
    key character varying NOT NULL,
    value character varying NOT NULL,
    updated_at timestamp with time zone NOT NULL
);


--
-- Name: team; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.team (
    id integer NOT NULL,
    name character varying NOT NULL,
    description character varying NOT NULL,
    created_at timestamp with time zone NOT NULL,
    lead_cn_group character varying DEFAULT ''::character varying NOT NULL,
    member_cn_group character varying DEFAULT ''::character varying NOT NULL,
    approval_status character varying DEFAULT 'approved'::character varying NOT NULL,
    requested_by_user_id integer
);


--
-- Name: team_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.team_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: team_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.team_id_seq OWNED BY public.team.id;


--
-- Name: teamapplication; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.teamapplication (
    id integer NOT NULL,
    team_id integer NOT NULL,
    ci_sys_id character varying NOT NULL,
    name character varying NOT NULL,
    number character varying NOT NULL,
    kind character varying NOT NULL,
    config json,
    runbook character varying NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    approval_status character varying DEFAULT 'approved'::character varying NOT NULL,
    requested_by_user_id integer
);


--
-- Name: teamapplication_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.teamapplication_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: teamapplication_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.teamapplication_id_seq OWNED BY public.teamapplication.id;


--
-- Name: teammember; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.teammember (
    id integer NOT NULL,
    team_id integer NOT NULL,
    user_id integer NOT NULL,
    role character varying NOT NULL,
    joined_at timestamp with time zone NOT NULL,
    approval_status character varying DEFAULT 'approved'::character varying NOT NULL
);


--
-- Name: teammember_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.teammember_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: teammember_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.teammember_id_seq OWNED BY public.teammember.id;


--
-- Name: user; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public."user" (
    id integer NOT NULL,
    email character varying NOT NULL,
    name character varying NOT NULL,
    title character varying NOT NULL,
    created_at timestamp with time zone NOT NULL,
    network_id character varying DEFAULT ''::character varying NOT NULL,
    cn_groups json DEFAULT '[]'::json NOT NULL,
    is_admin boolean DEFAULT false NOT NULL,
    is_site_manager boolean DEFAULT false NOT NULL
);


--
-- Name: user_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.user_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: user_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.user_id_seq OWNED BY public."user".id;


--
-- Name: vaultsecret; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.vaultsecret (
    id integer NOT NULL,
    slug character varying NOT NULL,
    name character varying NOT NULL,
    secret_type character varying NOT NULL,
    description character varying NOT NULL,
    value_enc character varying NOT NULL,
    scope character varying NOT NULL,
    scope_team_id integer,
    scope_app_id integer,
    created_by character varying NOT NULL,
    last_used_at timestamp with time zone,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    scope_env character varying DEFAULT ''::character varying NOT NULL,
    scope_user_id integer
);


--
-- Name: vaultsecret_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.vaultsecret_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: vaultsecret_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.vaultsecret_id_seq OWNED BY public.vaultsecret.id;


--
-- Name: agentdefinition id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agentdefinition ALTER COLUMN id SET DEFAULT nextval('public.agentdefinition_id_seq'::regclass);


--
-- Name: appmanager id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.appmanager ALTER COLUMN id SET DEFAULT nextval('public.appmanager_id_seq'::regclass);


--
-- Name: approvalrequest id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.approvalrequest ALTER COLUMN id SET DEFAULT nextval('public.approvalrequest_id_seq'::regclass);


--
-- Name: auditlog id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.auditlog ALTER COLUMN id SET DEFAULT nextval('public.auditlog_id_seq'::regclass);


--
-- Name: conversation id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversation ALTER COLUMN id SET DEFAULT nextval('public.conversation_id_seq'::regclass);


--
-- Name: customconnector id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.customconnector ALTER COLUMN id SET DEFAULT nextval('public.customconnector_id_seq'::regclass);


--
-- Name: dt_log id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.dt_log ALTER COLUMN id SET DEFAULT nextval('public.dt_log_id_seq'::regclass);


--
-- Name: message id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.message ALTER COLUMN id SET DEFAULT nextval('public.message_id_seq'::regclass);


--
-- Name: modelprovider id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.modelprovider ALTER COLUMN id SET DEFAULT nextval('public.modelprovider_id_seq'::regclass);


--
-- Name: pendingaction id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.pendingaction ALTER COLUMN id SET DEFAULT nextval('public.pendingaction_id_seq'::regclass);


--
-- Name: sessionfile id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sessionfile ALTER COLUMN id SET DEFAULT nextval('public.sessionfile_id_seq'::regclass);


--
-- Name: skillfile id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.skillfile ALTER COLUMN id SET DEFAULT nextval('public.skillfile_id_seq'::regclass);


--
-- Name: skillpackage id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.skillpackage ALTER COLUMN id SET DEFAULT nextval('public.skillpackage_id_seq'::regclass);


--
-- Name: team id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.team ALTER COLUMN id SET DEFAULT nextval('public.team_id_seq'::regclass);


--
-- Name: teamapplication id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.teamapplication ALTER COLUMN id SET DEFAULT nextval('public.teamapplication_id_seq'::regclass);


--
-- Name: teammember id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.teammember ALTER COLUMN id SET DEFAULT nextval('public.teammember_id_seq'::regclass);


--
-- Name: user id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public."user" ALTER COLUMN id SET DEFAULT nextval('public.user_id_seq'::regclass);


--
-- Name: vaultsecret id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.vaultsecret ALTER COLUMN id SET DEFAULT nextval('public.vaultsecret_id_seq'::regclass);


--
-- Name: agentdefinition agentdefinition_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agentdefinition
    ADD CONSTRAINT agentdefinition_pkey PRIMARY KEY (id);


--
-- Name: appmanager appmanager_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.appmanager
    ADD CONSTRAINT appmanager_pkey PRIMARY KEY (id);


--
-- Name: appmanager appmanager_team_app_id_user_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.appmanager
    ADD CONSTRAINT appmanager_team_app_id_user_id_key UNIQUE (team_app_id, user_id);


--
-- Name: approvalrequest approvalrequest_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.approvalrequest
    ADD CONSTRAINT approvalrequest_pkey PRIMARY KEY (id);


--
-- Name: auditlog auditlog_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.auditlog
    ADD CONSTRAINT auditlog_pkey PRIMARY KEY (id);


--
-- Name: conversation conversation_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversation
    ADD CONSTRAINT conversation_pkey PRIMARY KEY (id);


--
-- Name: customconnector customconnector_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.customconnector
    ADD CONSTRAINT customconnector_pkey PRIMARY KEY (id);


--
-- Name: dt_log dt_log_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.dt_log
    ADD CONSTRAINT dt_log_pkey PRIMARY KEY (id);


--
-- Name: dt_problem dt_problem_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.dt_problem
    ADD CONSTRAINT dt_problem_pkey PRIMARY KEY (problem_id);


--
-- Name: message message_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.message
    ADD CONSTRAINT message_pkey PRIMARY KEY (id);


--
-- Name: modelprovider modelprovider_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.modelprovider
    ADD CONSTRAINT modelprovider_pkey PRIMARY KEY (id);


--
-- Name: pendingaction pendingaction_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.pendingaction
    ADD CONSTRAINT pendingaction_pkey PRIMARY KEY (id);


--
-- Name: sessionfile sessionfile_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sessionfile
    ADD CONSTRAINT sessionfile_pkey PRIMARY KEY (id);


--
-- Name: skillfile skillfile_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.skillfile
    ADD CONSTRAINT skillfile_pkey PRIMARY KEY (id);


--
-- Name: skillpackage skillpackage_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.skillpackage
    ADD CONSTRAINT skillpackage_pkey PRIMARY KEY (id);


--
-- Name: sn_change_request sn_change_request_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sn_change_request
    ADD CONSTRAINT sn_change_request_pkey PRIMARY KEY (sys_id);


--
-- Name: sn_cmdb_ci sn_cmdb_ci_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sn_cmdb_ci
    ADD CONSTRAINT sn_cmdb_ci_pkey PRIMARY KEY (sys_id);


--
-- Name: sn_incident sn_incident_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sn_incident
    ADD CONSTRAINT sn_incident_pkey PRIMARY KEY (sys_id);


--
-- Name: sn_request_item sn_request_item_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sn_request_item
    ADD CONSTRAINT sn_request_item_pkey PRIMARY KEY (sys_id);


--
-- Name: systemsetting systemsetting_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.systemsetting
    ADD CONSTRAINT systemsetting_pkey PRIMARY KEY (key);


--
-- Name: team team_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.team
    ADD CONSTRAINT team_pkey PRIMARY KEY (id);


--
-- Name: teamapplication teamapplication_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.teamapplication
    ADD CONSTRAINT teamapplication_pkey PRIMARY KEY (id);


--
-- Name: teamapplication teamapplication_team_id_ci_sys_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.teamapplication
    ADD CONSTRAINT teamapplication_team_id_ci_sys_id_key UNIQUE (team_id, ci_sys_id);


--
-- Name: teammember teammember_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.teammember
    ADD CONSTRAINT teammember_pkey PRIMARY KEY (id);


--
-- Name: teammember teammember_team_id_user_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.teammember
    ADD CONSTRAINT teammember_team_id_user_id_key UNIQUE (team_id, user_id);


--
-- Name: user user_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public."user"
    ADD CONSTRAINT user_pkey PRIMARY KEY (id);


--
-- Name: vaultsecret vaultsecret_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.vaultsecret
    ADD CONSTRAINT vaultsecret_pkey PRIMARY KEY (id);


--
-- Name: ix_agentdefinition_scope_app_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agentdefinition_scope_app_id ON public.agentdefinition USING btree (scope_app_id);


--
-- Name: ix_agentdefinition_scope_team_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agentdefinition_scope_team_id ON public.agentdefinition USING btree (scope_team_id);


--
-- Name: ix_agentdefinition_slug; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_agentdefinition_slug ON public.agentdefinition USING btree (slug);


--
-- Name: ix_appmanager_team_app_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_appmanager_team_app_id ON public.appmanager USING btree (team_app_id);


--
-- Name: ix_appmanager_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_appmanager_user_id ON public.appmanager USING btree (user_id);


--
-- Name: ix_approvalrequest_request_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_approvalrequest_request_type ON public.approvalrequest USING btree (request_type);


--
-- Name: ix_approvalrequest_requester_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_approvalrequest_requester_user_id ON public.approvalrequest USING btree (requester_user_id);


--
-- Name: ix_approvalrequest_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_approvalrequest_status ON public.approvalrequest USING btree (status);


--
-- Name: ix_approvalrequest_team_app_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_approvalrequest_team_app_id ON public.approvalrequest USING btree (team_app_id);


--
-- Name: ix_approvalrequest_team_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_approvalrequest_team_id ON public.approvalrequest USING btree (team_id);


--
-- Name: ix_conversation_team_app_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_conversation_team_app_id ON public.conversation USING btree (team_app_id);


--
-- Name: ix_conversation_team_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_conversation_team_id ON public.conversation USING btree (team_id);


--
-- Name: ix_conversation_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_conversation_user_id ON public.conversation USING btree (user_id);


--
-- Name: ix_customconnector_scope; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_customconnector_scope ON public.customconnector USING btree (scope);


--
-- Name: ix_customconnector_scope_app_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_customconnector_scope_app_id ON public.customconnector USING btree (scope_app_id);


--
-- Name: ix_customconnector_scope_team_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_customconnector_scope_team_id ON public.customconnector USING btree (scope_team_id);


--
-- Name: ix_customconnector_slug; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_customconnector_slug ON public.customconnector USING btree (slug);


--
-- Name: ix_dt_log_entity; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_dt_log_entity ON public.dt_log USING btree (entity);


--
-- Name: ix_dt_log_loglevel; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_dt_log_loglevel ON public.dt_log USING btree (loglevel);


--
-- Name: ix_dt_log_timestamp; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_dt_log_timestamp ON public.dt_log USING btree ("timestamp");


--
-- Name: ix_dt_problem_entity; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_dt_problem_entity ON public.dt_problem USING btree (entity);


--
-- Name: ix_message_conversation_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_message_conversation_id ON public.message USING btree (conversation_id);


--
-- Name: ix_modelprovider_provider_id; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_modelprovider_provider_id ON public.modelprovider USING btree (provider_id);


--
-- Name: ix_pendingaction_conversation_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_pendingaction_conversation_id ON public.pendingaction USING btree (conversation_id);


--
-- Name: ix_sessionfile_conversation_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_sessionfile_conversation_id ON public.sessionfile USING btree (conversation_id);


--
-- Name: ix_sessionfile_filename; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_sessionfile_filename ON public.sessionfile USING btree (filename);


--
-- Name: ix_skillfile_path; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_skillfile_path ON public.skillfile USING btree (path);


--
-- Name: ix_skillfile_skill_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_skillfile_skill_id ON public.skillfile USING btree (skill_id);


--
-- Name: ix_skillpackage_scope; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_skillpackage_scope ON public.skillpackage USING btree (scope);


--
-- Name: ix_skillpackage_scope_app_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_skillpackage_scope_app_id ON public.skillpackage USING btree (scope_app_id);


--
-- Name: ix_skillpackage_scope_team_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_skillpackage_scope_team_id ON public.skillpackage USING btree (scope_team_id);


--
-- Name: ix_skillpackage_slug; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_skillpackage_slug ON public.skillpackage USING btree (slug);


--
-- Name: ix_sn_change_request_assignment_group; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_sn_change_request_assignment_group ON public.sn_change_request USING btree (assignment_group);


--
-- Name: ix_sn_change_request_number; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_sn_change_request_number ON public.sn_change_request USING btree (number);


--
-- Name: ix_sn_cmdb_ci_number; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_sn_cmdb_ci_number ON public.sn_cmdb_ci USING btree (number);


--
-- Name: ix_sn_incident_assignment_group; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_sn_incident_assignment_group ON public.sn_incident USING btree (assignment_group);


--
-- Name: ix_sn_incident_number; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_sn_incident_number ON public.sn_incident USING btree (number);


--
-- Name: ix_sn_request_item_assignment_group; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_sn_request_item_assignment_group ON public.sn_request_item USING btree (assignment_group);


--
-- Name: ix_sn_request_item_number; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_sn_request_item_number ON public.sn_request_item USING btree (number);


--
-- Name: ix_team_name; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_team_name ON public.team USING btree (name);


--
-- Name: ix_teamapplication_ci_sys_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_teamapplication_ci_sys_id ON public.teamapplication USING btree (ci_sys_id);


--
-- Name: ix_teamapplication_team_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_teamapplication_team_id ON public.teamapplication USING btree (team_id);


--
-- Name: ix_teammember_team_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_teammember_team_id ON public.teammember USING btree (team_id);


--
-- Name: ix_teammember_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_teammember_user_id ON public.teammember USING btree (user_id);


--
-- Name: ix_user_email; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_user_email ON public."user" USING btree (email);


--
-- Name: ix_vaultsecret_scope; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_vaultsecret_scope ON public.vaultsecret USING btree (scope);


--
-- Name: ix_vaultsecret_scope_app_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_vaultsecret_scope_app_id ON public.vaultsecret USING btree (scope_app_id);


--
-- Name: ix_vaultsecret_scope_team_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_vaultsecret_scope_team_id ON public.vaultsecret USING btree (scope_team_id);


--
-- Name: ix_vaultsecret_slug; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_vaultsecret_slug ON public.vaultsecret USING btree (slug);


--
-- Name: agentdefinition agentdefinition_scope_app_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agentdefinition
    ADD CONSTRAINT agentdefinition_scope_app_id_fkey FOREIGN KEY (scope_app_id) REFERENCES public.teamapplication(id);


--
-- Name: agentdefinition agentdefinition_scope_team_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agentdefinition
    ADD CONSTRAINT agentdefinition_scope_team_id_fkey FOREIGN KEY (scope_team_id) REFERENCES public.team(id);


--
-- Name: appmanager appmanager_granted_by_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.appmanager
    ADD CONSTRAINT appmanager_granted_by_user_id_fkey FOREIGN KEY (granted_by_user_id) REFERENCES public."user"(id);


--
-- Name: appmanager appmanager_team_app_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.appmanager
    ADD CONSTRAINT appmanager_team_app_id_fkey FOREIGN KEY (team_app_id) REFERENCES public.teamapplication(id);


--
-- Name: appmanager appmanager_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.appmanager
    ADD CONSTRAINT appmanager_user_id_fkey FOREIGN KEY (user_id) REFERENCES public."user"(id);


--
-- Name: approvalrequest approvalrequest_decided_by_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.approvalrequest
    ADD CONSTRAINT approvalrequest_decided_by_user_id_fkey FOREIGN KEY (decided_by_user_id) REFERENCES public."user"(id);


--
-- Name: approvalrequest approvalrequest_requester_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.approvalrequest
    ADD CONSTRAINT approvalrequest_requester_user_id_fkey FOREIGN KEY (requester_user_id) REFERENCES public."user"(id);


--
-- Name: approvalrequest approvalrequest_team_app_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.approvalrequest
    ADD CONSTRAINT approvalrequest_team_app_id_fkey FOREIGN KEY (team_app_id) REFERENCES public.teamapplication(id);


--
-- Name: approvalrequest approvalrequest_team_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.approvalrequest
    ADD CONSTRAINT approvalrequest_team_id_fkey FOREIGN KEY (team_id) REFERENCES public.team(id);


--
-- Name: auditlog auditlog_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.auditlog
    ADD CONSTRAINT auditlog_user_id_fkey FOREIGN KEY (user_id) REFERENCES public."user"(id);


--
-- Name: conversation conversation_team_app_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversation
    ADD CONSTRAINT conversation_team_app_id_fkey FOREIGN KEY (team_app_id) REFERENCES public.teamapplication(id);


--
-- Name: conversation conversation_team_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversation
    ADD CONSTRAINT conversation_team_id_fkey FOREIGN KEY (team_id) REFERENCES public.team(id);


--
-- Name: conversation conversation_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversation
    ADD CONSTRAINT conversation_user_id_fkey FOREIGN KEY (user_id) REFERENCES public."user"(id);


--
-- Name: customconnector customconnector_scope_app_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.customconnector
    ADD CONSTRAINT customconnector_scope_app_id_fkey FOREIGN KEY (scope_app_id) REFERENCES public.teamapplication(id);


--
-- Name: customconnector customconnector_scope_team_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.customconnector
    ADD CONSTRAINT customconnector_scope_team_id_fkey FOREIGN KEY (scope_team_id) REFERENCES public.team(id);


--
-- Name: message message_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.message
    ADD CONSTRAINT message_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversation(id);


--
-- Name: pendingaction pendingaction_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.pendingaction
    ADD CONSTRAINT pendingaction_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversation(id);


--
-- Name: pendingaction pendingaction_decided_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.pendingaction
    ADD CONSTRAINT pendingaction_decided_by_fkey FOREIGN KEY (decided_by) REFERENCES public."user"(id);


--
-- Name: pendingaction pendingaction_message_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.pendingaction
    ADD CONSTRAINT pendingaction_message_id_fkey FOREIGN KEY (message_id) REFERENCES public.message(id);


--
-- Name: sessionfile sessionfile_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sessionfile
    ADD CONSTRAINT sessionfile_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversation(id);


--
-- Name: skillfile skillfile_skill_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.skillfile
    ADD CONSTRAINT skillfile_skill_id_fkey FOREIGN KEY (skill_id) REFERENCES public.skillpackage(id);


--
-- Name: skillpackage skillpackage_scope_app_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.skillpackage
    ADD CONSTRAINT skillpackage_scope_app_id_fkey FOREIGN KEY (scope_app_id) REFERENCES public.teamapplication(id);


--
-- Name: skillpackage skillpackage_scope_team_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.skillpackage
    ADD CONSTRAINT skillpackage_scope_team_id_fkey FOREIGN KEY (scope_team_id) REFERENCES public.team(id);


--
-- Name: teamapplication teamapplication_team_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.teamapplication
    ADD CONSTRAINT teamapplication_team_id_fkey FOREIGN KEY (team_id) REFERENCES public.team(id);


--
-- Name: teammember teammember_team_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.teammember
    ADD CONSTRAINT teammember_team_id_fkey FOREIGN KEY (team_id) REFERENCES public.team(id);


--
-- Name: teammember teammember_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.teammember
    ADD CONSTRAINT teammember_user_id_fkey FOREIGN KEY (user_id) REFERENCES public."user"(id);


--
-- Name: vaultsecret vaultsecret_scope_app_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.vaultsecret
    ADD CONSTRAINT vaultsecret_scope_app_id_fkey FOREIGN KEY (scope_app_id) REFERENCES public.teamapplication(id);


--
-- Name: vaultsecret vaultsecret_scope_team_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.vaultsecret
    ADD CONSTRAINT vaultsecret_scope_team_id_fkey FOREIGN KEY (scope_team_id) REFERENCES public.team(id);


--
-- PostgreSQL database dump complete
--


