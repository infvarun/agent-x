"""End-to-end backend tests covering auth, teams/RBAC, apps/CMDB, telemetry, BYOK, and approval-gated Agent Harness."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine

import app.db as db_mod
import app.harness.browser_engine as browser_mod
import app.harness.file_store as file_store_mod
import app.harness.skill_store as skill_store_mod
import app.routers.skills as skills_router_mod
import app.integrations.dynatrace_mock as dt_mock_mod
import app.integrations.servicenow_mock as sn_mock_mod
import app.main as main_mod
import app.routers.apps as apps_mod
import app.routers.chat as chat_mod
from app.harness.providers import ProviderRegistry, get_provider_registry
from app.harness.tools import schemas_for_mode
from app.models import TeamApplication
from app.seed import seed


def _parse_sse(raw: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    event_name = "message"
    for block in raw.strip().split("\n\n"):
        if not block.strip():
            continue
        data_lines: list[str] = []
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].strip())
        if data_lines:
            events.append((event_name, json.loads("\n".join(data_lines))))
    return events


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "test.db"
    test_engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    monkeypatch.setattr(db_mod, "engine", test_engine)
    monkeypatch.setattr(main_mod, "engine", test_engine)
    monkeypatch.setattr(apps_mod, "engine", test_engine)
    monkeypatch.setattr(chat_mod, "engine", test_engine)
    monkeypatch.setattr(sn_mock_mod, "engine", test_engine)
    monkeypatch.setattr(dt_mock_mod, "engine", test_engine)
    monkeypatch.setattr(file_store_mod, "WORKSPACE_ROOT", tmp_path / "workspace_files")
    monkeypatch.setattr(skill_store_mod, "SKILLS_ROOT", tmp_path / "skills_store")
    monkeypatch.setattr(skills_router_mod, "SKILLS_ROOT", tmp_path / "skills_store")

    # Isolated BYOK provider config copy
    providers_copy = tmp_path / "providers.json"
    providers_copy.write_text(
        (Path(__file__).resolve().parent.parent / "providers.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    reg = ProviderRegistry(providers_copy)
    monkeypatch.setattr("app.harness.providers._registry", reg)

    SQLModel.metadata.create_all(test_engine)
    with Session(test_engine) as s:
        seed(s)

    with TestClient(main_mod.create_app()) as c:
        yield c, reg


def _login(client: TestClient, email: str = "alex.kim@pfizer.com") -> dict[str, str]:
    resp = client.post("/api/auth/dev-login", json={"email": email})
    assert resp.status_code == 200
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_auth_and_teams_rbac(client):
    c, _ = client
    assert c.get("/api/health").status_code == 200
    users = c.get("/api/auth/users").json()
    assert len(users) >= 5

    # Alex logs in and requests to create a new team -> enters Pending Approval until Admin/Site Manager approves
    alex = _login(c, "alex.kim@pfizer.com")
    jordan = _login(c, "jordan.lee@pfizer.com")
    me = c.get("/api/auth/me", headers=alex).json()
    assert me["name"] == "Alex Kim"
    assert me["title"] == ""

    created = c.post("/api/teams", json={"name": "Oncology Digital", "description": "Oncology apps"}, headers=alex)
    assert created.status_code == 201
    team = created.json()
    assert team["approval_status"] == "pending"
    assert team["my_approval_status"] == "pending"
    assert team["my_role"] is None

    # Admin approves Alex's team creation request -> Alex becomes Lead
    pending = c.get("/api/approvals?status=pending", headers=jordan).json()["items"]
    req = next(r for r in pending if r["request_type"] == "team_create" and r["team_id"] == team["id"])
    dec = c.post(f"/api/approvals/{req['id']}/decision", json={"decision": "approve", "note": "Approved"}, headers=jordan)
    assert dec.status_code == 200

    approved_team = next(t for t in c.get("/api/teams", headers=alex).json() if t["id"] == team["id"])
    assert approved_team["approval_status"] == "approved"
    assert approved_team["my_role"] == "lead"
    assert len(approved_team["leads"]) == 1

    # Add Maya as member, promote to lead, then Alex can leave
    added = c.post(
        f"/api/teams/{team['id']}/members",
        json={"email": "maya.chen@pfizer.com", "role": "member"},
        headers=alex,
    )
    assert added.status_code == 200
    maya_row = next(m for m in added.json()["members"] if m["email"] == "maya.chen@pfizer.com")
    assert maya_row["role"] == "member"

    # Non-lead Maya cannot add members
    maya = _login(c, "maya.chen@pfizer.com")
    denied = c.post(
        f"/api/teams/{team['id']}/members",
        json={"email": "nina.patel@pfizer.com", "role": "member"},
        headers=maya,
    )
    assert denied.status_code == 403

    # Alex promotes Maya to lead
    promoted = c.patch(
        f"/api/teams/{team['id']}/members/{maya_row['id']}",
        json={"role": "lead"},
        headers=alex,
    )
    assert promoted.status_code == 200
    assert len(promoted.json()["leads"]) == 2

    # Now Maya (as lead) can add Nina
    allowed = c.post(
        f"/api/teams/{team['id']}/members",
        json={"email": "nina.patel@pfizer.com", "role": "member"},
        headers=maya,
    )
    assert allowed.status_code == 200
    assert allowed.json()["member_count"] == 3


def test_cmdb_app_config_and_workspace_snapshot(client):
    c, _ = client
    member_headers = _login(c, "alex.kim@pfizer.com")
    lead_headers = _login(c, "maya.chen@pfizer.com")
    admin_headers = _login(c, "jordan.lee@pfizer.com")
    teams = c.get("/api/teams", headers=lead_headers).json()
    dpe = next(t for t in teams if t["name"] == "Digital Patient Experience")

    # Search CMDB
    cis = c.get("/api/cmdb/search?q=Lab", headers=lead_headers).json()
    assert any(ci["number"] == "CI-11204" for ci in cis)

    # Regular team member CANNOT onboard apps (403)
    denied = c.post(f"/api/teams/{dpe['id']}/apps", json={"ci_sys_id": "ci-lab"}, headers=member_headers)
    assert denied.status_code == 403

    # Lead requests Lab Data Exchange onboarding -> pending until Admin/Site Manager approves
    linked = c.post(f"/api/teams/{dpe['id']}/apps", json={"ci_sys_id": "ci-lab"}, headers=lead_headers)
    assert linked.status_code == 201
    assert linked.json()["approval_status"] == "pending"
    app_id = linked.json()["id"]

    # Approve the onboarding request as Admin
    pending = c.get("/api/approvals?status=pending", headers=admin_headers).json()["items"]
    app_req = next(r for r in pending if r["request_type"] == "app_onboard" and r["team_app_id"] == app_id)
    assert c.post(f"/api/approvals/{app_req['id']}/decision", json={"decision": "approve"}, headers=admin_headers).status_code == 200

    # Fetch existing Patient Services Portal workspace snapshot as Member (Members CAN access Command Center!)
    apps = c.get(f"/api/teams/{dpe['id']}/apps", headers=member_headers).json()
    psp = next(a for a in apps if a["number"] == "CI-10428")
    snap = c.get(f"/api/apps/{psp['id']}/workspace", headers=member_headers)
    assert snap.status_code == 200
    data = snap.json()
    assert len(data["incidents"]) >= 3
    assert len(data["changes"]) >= 2
    assert data["dynatrace"]["entity"]["health"] in ("DEGRADED", "CRITICAL")
    assert len(data["dynatrace"]["problems"]) >= 1
    assert len(data["dynatrace"]["metric"]["points"]) > 10

    # Update runbook as Lead (default App Manager) and verify persistence
    updated = c.patch(f"/api/apps/{app_id}", json={"runbook": "# Custom Runbook\nStep 1: check logs."}, headers=lead_headers)
    assert updated.status_code == 200
    assert "Custom Runbook" in updated.json()["runbook"]


def test_byok_provider_configuration(client):
    c, _ = client
    member_headers = _login(c, "alex.kim@pfizer.com")
    headers = _login(c, "jordan.lee@pfizer.com")
    listing = c.get("/api/providers", headers=headers).json()
    assert any(p["id"] == "ollama" for p in listing["providers"])
    assert any(p["id"] == "pfizer-mule" for p in listing["providers"])

    # Non-Admin cannot mutate model providers (403)
    assert c.put("/api/providers/pfizer-mule", json={"enabled": True}, headers=member_headers).status_code == 403

    # Configure Pfizer Mule passthrough via BYOK endpoint as Admin
    updated = c.put(
        "/api/providers/pfizer-mule",
        json={
            "enabled": True,
            "base_url": "https://mule.internal.pfizer.com/ai/v1",
            "api_key": "sk-secret-mule-key-9999",
            "headers": {"client_id": "abc", "client_secret": "xyz"},
        },
        headers=headers,
    )
    assert updated.status_code == 200
    mule = next(p for p in updated.json()["providers"] if p["id"] == "pfizer-mule")
    assert mule["ready"] is True
    assert mule["api_key_configured"] is True
    # Raw key must never be returned
    assert "sk-secret" not in json.dumps(mule)
    assert mule["api_key_preview"].endswith("9999")


def test_agent_harness_read_and_human_approved_write(client, monkeypatch: pytest.MonkeyPatch):
    c, reg = client
    headers = _login(c)

    # Pick Digital Patient Experience + Patient Services Portal
    teams = c.get("/api/teams", headers=headers).json()
    dpe = next(t for t in teams if t["name"] == "Digital Patient Experience")
    apps = c.get(f"/api/teams/{dpe['id']}/apps", headers=headers).json()
    psp = next(a for a in apps if a["number"] == "CI-10428")

    # Deterministic scripted LLM stream:
    # Call 1: read incident + Dynatrace metrics
    # Call 2: propose write tool `add_work_note` (must pause for human approval!)
    # Call 3 (after approval): final summary
    call_idx = {"n": 0}

    async def fake_stream_chat(model_ref, messages, tools=None):
        call_idx["n"] += 1
        if call_idx["n"] == 1:
            yield {
                "type": "tool_calls",
                "calls": [
                    {
                        "id": "call_read_1",
                        "type": "function",
                        "function": {"name": "get_incident", "arguments": json.dumps({"number": "INC0012948"})},
                    },
                    {
                        "id": "call_read_2",
                        "type": "function",
                        "function": {"name": "get_dynatrace_metrics", "arguments": json.dumps({"metric": "response_time", "hours": 6})},
                    },
                ],
            }
            yield {"type": "finish", "reason": "tool_calls", "usage": None}
        elif call_idx["n"] == 2:
            yield {
                "type": "tool_calls",
                "calls": [
                    {
                        "id": "call_write_1",
                        "type": "function",
                        "function": {
                            "name": "add_work_note",
                            "arguments": json.dumps({
                                "number": "INC0012948",
                                "note": "Confirmed response_time spike correlated with payments-db pool exhaustion.",
                            }),
                        },
                    }
                ],
            }
            yield {"type": "finish", "reason": "tool_calls", "usage": None}
        else:
            yield {"type": "token", "text": "Work note added to INC0012948 after your approval."}
            yield {"type": "finish", "reason": "stop", "usage": None}

    monkeypatch.setattr(reg, "stream_chat", fake_stream_chat)

    conv = c.post("/api/conversations", json={"team_id": dpe["id"], "team_app_id": psp["id"]}, headers=headers).json()
    resp = c.post(
        f"/api/conversations/{conv['id']}/messages",
        json={"prompt": "Investigate INC0012948 and document findings in a work note", "mode": "Agent"},
        headers=headers,
    )
    assert resp.status_code == 200
    events = _parse_sse(resp.text)
    names = [e[0] for e in events]
    assert "tool_result" in names
    assert "approval_required" in names
    done_ev = next(d for name, d in events if name == "done")
    assert done_ev["awaiting_approval"] is True
    action_id = done_ev["pending_action_ids"][0]

    # Before approval, the new work note must NOT exist yet in ServiceNow
    inc_before = c.get(f"/api/apps/{psp['id']}/incidents/INC0012948", headers=headers).json()
    assert not any("Confirmed response_time spike" in n["text"] for n in inc_before["work_notes"])

    # Approve the action -> executes write tool + streams continuation
    decide = c.post(
        f"/api/actions/{action_id}/decide",
        json={"approved": True, "comment": "Looks accurate", "mode": "Agent"},
        headers=headers,
    )
    assert decide.status_code == 200
    dec_events = _parse_sse(decide.text)
    assert any(n == "action_resolved" and d["status"] == "approved" for n, d in dec_events)
    assert any(n == "token" and "INC0012948" in d["text"] for n, d in dec_events)

    # After approval, the work note IS persisted in ServiceNow & audit log recorded
    inc_after = c.get(f"/api/apps/{psp['id']}/incidents/INC0012948", headers=headers).json()
    assert any("Confirmed response_time spike" in n["text"] for n in inc_after["work_notes"])
    audit = c.get("/api/audit", headers=headers).json()
    assert any(a["action"] == "action.approved" and a["target"] == "add_work_note" for a in audit)


def test_config_copilot_adds_connection_skill_and_tool(client, monkeypatch: pytest.MonkeyPatch):
    c, reg = client
    headers = _login(c, "maya.chen@pfizer.com")
    teams = c.get("/api/teams", headers=headers).json()
    dpe = next(t for t in teams if t["name"] == "Digital Patient Experience")
    apps = c.get(f"/api/teams/{dpe['id']}/apps", headers=headers).json()
    psp = next(a for a in apps if a["number"] == "CI-10428")

    step = {"n": 0}

    async def fake_stream(model_ref, messages, tools=None):
        step["n"] += 1
        if step["n"] == 1:
            yield {
                "type": "tool_calls",
                "calls": [
                    {
                        "id": "cfg_1",
                        "type": "function",
                        "function": {
                            "name": "add_connection",
                            "arguments": json.dumps({
                                "environment": "Production",
                                "name": "Splunk Logs",
                                "type": "Splunk",
                                "endpoint": "https://splunk.pfizer.com",
                                "detail": "index=psp_prod",
                            }),
                        },
                    },
                    {
                        "id": "cfg_2",
                        "type": "function",
                        "function": {
                            "name": "add_app_skill",
                            "arguments": json.dumps({
                                "name": "DB Pool Triage",
                                "description": "Handle checkout DB pool spikes",
                                "content": "1. Verify wait time in Dynatrace. 2. Raise Normal CHG.",
                            }),
                        },
                    },
                    {
                        "id": "cfg_3",
                        "type": "function",
                        "function": {
                            "name": "add_custom_tool",
                            "arguments": json.dumps({
                                "name": "query_splunk_logs",
                                "description": "Search Splunk checkout logs",
                                "source": "Splunk",
                                "kind": "read",
                                "endpoint": "https://splunk.pfizer.com/services/search",
                            }),
                        },
                    },
                ],
            }
            yield {"type": "finish", "reason": "tool_calls", "usage": None}
        else:
            yield {"type": "token", "text": "Added Splunk Logs, DB Pool Triage skill, and query_splunk_logs tool."}
            yield {"type": "finish", "reason": "stop", "usage": None}

    monkeypatch.setattr(reg, "stream_chat", fake_stream)

    resp = c.post(
        f"/api/apps/{psp['id']}/config-copilot",
        json={"prompt": "Add Splunk, DB Pool Triage skill, and query_splunk_logs tool", "environment": "Production"},
        headers=headers,
    )
    assert resp.status_code == 200
    events = _parse_sse(resp.text)
    assert any(name == "app_updated" for name, _ in events)
    done_app = next(data["app"] for name, data in events if name == "done")
    assert any(conn["name"] == "Splunk Logs" for conn in done_app["config"]["Production"]["connections"])
    assert any(sk["name"] == "DB Pool Triage" for sk in done_app["config"]["skills"])
    assert any(tl["name"] == "query_splunk_logs" for tl in done_app["config"]["tools"])

    # Confirm custom tool is dynamically exposed to the Workspace Agent Harness!
    with Session(db_mod.engine) as s:
        live_app = s.get(TeamApplication, psp["id"])
        tool_names = [t["function"]["name"] for t in schemas_for_mode("Ask", has_app=True, app=live_app)]
        assert "query_splunk_logs" in tool_names


def test_agent_file_generation_preview_and_download(client, monkeypatch: pytest.MonkeyPatch):
    c, reg = client
    headers = _login(c)
    teams = c.get("/api/teams", headers=headers).json()
    dpe = next(t for t in teams if t["name"] == "Digital Patient Experience")
    apps = c.get(f"/api/teams/{dpe['id']}/apps", headers=headers).json()
    psp = next(a for a in apps if a["number"] == "CI-10428")

    # Verify filename sanitization blocks path traversal
    assert file_store_mod.sanitize_filename("../../etc/passwd") == "passwd"

    step = {"n": 0}
    csv_body = "number,priority,state\nINC0012948,1 - Critical,In Progress\n"

    async def fake_stream(model_ref, messages, tools=None):
        step["n"] += 1
        if step["n"] == 1:
            yield {
                "type": "tool_calls",
                "calls": [
                    {
                        "id": "inc_list_nulls",
                        "type": "function",
                        "function": {
                            "name": "list_incidents",
                            "arguments": json.dumps({"state": "all", "priority": "null", "query": "PSP"}),
                        },
                    },
                    {
                        # Even if a model prematurely calls write_session_file in parallel, harness defers it
                        "id": "file_write_premature",
                        "type": "function",
                        "function": {
                            "name": "write_session_file",
                            "arguments": json.dumps({"filename": "incidents-report.csv", "content": "stub"}),
                        },
                    },
                ],
            }
            yield {"type": "finish", "reason": "tool_calls", "usage": None}
        elif step["n"] == 2:
            yield {
                "type": "tool_calls",
                "calls": [
                    {
                        "id": "file_write_1",
                        "type": "function",
                        "function": {
                            "name": "write_session_file",
                            "arguments": json.dumps({
                                "filename": "incidents-report.csv",
                                "content": csv_body,
                                "description": "Exported ServiceNow incidents",
                            }),
                        },
                    },
                    {
                        "id": "file_list_1",
                        "type": "function",
                        "function": {"name": "list_session_files", "arguments": "{}"},
                    },
                ],
            }
            yield {"type": "finish", "reason": "tool_calls", "usage": None}
        else:
            yield {"type": "token", "text": "Generated incidents-report.csv in the Files tab."}
            yield {"type": "finish", "reason": "stop", "usage": None}

    monkeypatch.setattr(reg, "stream_chat", fake_stream)

    conv = c.post("/api/conversations", json={"team_id": dpe["id"], "team_app_id": psp["id"]}, headers=headers).json()
    resp = c.post(
        f"/api/conversations/{conv['id']}/messages",
        json={"prompt": "Export incidents to incidents-report.csv", "mode": "Agent"},
        headers=headers,
    )
    assert resp.status_code == 200
    events = _parse_sse(resp.text)
    inc_artifacts = [
        d["artifact"]
        for name, d in events
        if name == "tool_result" and isinstance(d.get("artifact"), dict) and d["artifact"].get("kind") == "incidents"
    ]
    assert len(inc_artifacts) == 1
    assert len(inc_artifacts[0]["data"]) >= 3
    file_artifacts = [
        d["artifact"]
        for name, d in events
        if name == "tool_result" and isinstance(d.get("artifact"), dict) and d["artifact"].get("kind") == "file"
    ]
    assert len(file_artifacts) == 1
    assert file_artifacts[0]["data"]["filename"] == "incidents-report.csv"

    done_ev = next(d for name, d in events if name == "done")
    assert any(f["filename"] == "incidents-report.csv" for f in done_ev["files"])

    # List, preview, and download via authenticated endpoints
    listed = c.get(f"/api/conversations/{conv['id']}/files", headers=headers).json()
    assert len(listed) == 1
    file_id = listed[0]["id"]

    dl = c.get(f"/api/conversations/{conv['id']}/files/{file_id}/download", headers=headers)
    assert dl.status_code == 200
    assert "attachment" in dl.headers.get("content-disposition", "")
    assert dl.text == csv_body

    preview = c.get(f"/api/conversations/{conv['id']}/files/{file_id}/content", headers=headers)
    assert preview.status_code == 200
    assert preview.text == csv_body

    # Conversation detail also returns files
    detail = c.get(f"/api/conversations/{conv['id']}", headers=headers).json()
    assert len(detail["files"]) == 1


def test_agent_browser_use_and_approval_gated_python_script(client, monkeypatch: pytest.MonkeyPatch):
    c, reg = client
    headers = _login(c)
    teams = c.get("/api/teams", headers=headers).json()
    dpe = next(t for t in teams if t["name"] == "Digital Patient Experience")
    apps = c.get(f"/api/teams/{dpe['id']}/apps", headers=headers).json()
    psp = next(a for a in apps if a["number"] == "CI-10428")

    # Minimal 1x1 transparent PNG bytes
    tiny_png = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
        b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
    )

    class FakeBrowserEngine:
        async def open_url(self, session: Session, conversation_id: int, url: str, *, local_only: bool = False):
            saved = file_store_mod.save_bytes_file(
                session, conversation_id, "browser_step_01.png", tiny_png, description=f"Opened {url}", source="browser"
            )
            result = {
                "url": url,
                "title": "Optimus Operations Copilot",
                "step": 1,
                "screenshot_file": saved["filename"],
                "console_errors": [],
                "failed_requests": [],
            }
            artifact = {
                "kind": "browser_frame",
                "title": "Browser · Optimus Operations Copilot",
                "data": {
                    "step": 1,
                    "label": f"Opened {url}",
                    "url": url,
                    "title": "Optimus Operations Copilot",
                    "file": saved,
                    "console_errors": [],
                    "failed_requests": [],
                },
            }
            return result, artifact

    monkeypatch.setattr(browser_mod, "_engine", FakeBrowserEngine())

    step = {"n": 0}
    py_script = (
        "import json\n"
        "with open('triage-summary.json', 'w') as f:\n"
        "    json.dump({'status': 'ok', 'checked': 3}, f)\n"
        "print('Wrote triage-summary.json')\n"
    )

    async def fake_stream(model_ref, messages, tools=None):
        step["n"] += 1
        if step["n"] == 1:
            yield {
                "type": "tool_calls",
                "calls": [
                    {
                        "id": "br_1",
                        "type": "function",
                        "function": {"name": "browser_open", "arguments": json.dumps({"url": "http://localhost:8443"})},
                    }
                ],
            }
            yield {"type": "finish", "reason": "tool_calls", "usage": None}
        elif step["n"] == 2:
            yield {
                "type": "tool_calls",
                "calls": [
                    {
                        "id": "py_1",
                        "type": "function",
                        "function": {
                            "name": "run_python_script",
                            "arguments": json.dumps({"code": py_script, "description": "Generate JSON triage summary"}),
                        },
                    }
                ],
            }
            yield {"type": "finish", "reason": "tool_calls", "usage": None}
        else:
            yield {"type": "token", "text": "Verified UI in browser and generated triage-summary.json via Python."}
            yield {"type": "finish", "reason": "stop", "usage": None}

    monkeypatch.setattr(reg, "stream_chat", fake_stream)

    conv = c.post("/api/conversations", json={"team_id": dpe["id"], "team_app_id": psp["id"]}, headers=headers).json()
    resp = c.post(
        f"/api/conversations/{conv['id']}/messages",
        json={"prompt": "Open the app in browser and run a Python analysis script", "mode": "Agent"},
        headers=headers,
    )
    assert resp.status_code == 200
    events = _parse_sse(resp.text)

    # Browser frame auto-executed and screenshot persisted immediately
    browser_arts = [
        d["artifact"]
        for name, d in events
        if name == "tool_result" and isinstance(d.get("artifact"), dict) and d["artifact"].get("kind") == "browser_frame"
    ]
    assert len(browser_arts) == 1
    screenshot_id = browser_arts[0]["data"]["file"]["id"]
    img_resp = c.get(f"/api/conversations/{conv['id']}/files/{screenshot_id}/content", headers=headers)
    assert img_resp.status_code == 200
    assert img_resp.content == tiny_png

    # Python script paused for human approval and has NOT created triage-summary.json yet
    done_ev = next(d for name, d in events if name == "done")
    assert done_ev["awaiting_approval"] is True
    action_id = done_ev["pending_action_ids"][0]
    files_before = c.get(f"/api/conversations/{conv['id']}/files", headers=headers).json()
    assert not any(f["filename"] == "triage-summary.json" for f in files_before)

    # Approve Python script execution -> runs in conv workspace and auto-registers output file
    dec = c.post(
        f"/api/actions/{action_id}/decide",
        json={"approved": True, "comment": "Safe script", "mode": "Agent"},
        headers=headers,
    )
    assert dec.status_code == 200
    files_after = c.get(f"/api/conversations/{conv['id']}/files", headers=headers).json()
    triage_file = next((f for f in files_after if f["filename"] == "triage-summary.json"), None)
    assert triage_file is not None
    assert triage_file["source"] == "script"

    dl_json = c.get(f"/api/conversations/{conv['id']}/files/{triage_file['id']}/download", headers=headers)
    assert dl_json.status_code == 200
    assert json.loads(dl_json.text) == {"status": "ok", "checked": 3}


def test_oauth2_network_id_cn_group_provisioning_and_team_mapping(client):
    from app.auth import parse_cn_groups, sync_user_from_oauth_claims

    c, _ = client
    # Parse AD Distinguished Names and bare CNs
    parsed = parse_cn_groups([
        "CN=PFZ-OPT-BASE-USER,OU=Security Groups,DC=pfizer,DC=com",
        "CN=PFZ-OPT-CLINICAL-LEAD,OU=Security Groups,DC=pfizer,DC=com",
        "PFZ-OPT-DPE-MEMBER",
        "CN=pfz-opt-base-user,DC=pfizer,DC=com",  # duplicate case-insensitive
    ])
    assert parsed == ["PFZ-OPT-BASE-USER", "PFZ-OPT-CLINICAL-LEAD", "PFZ-OPT-DPE-MEMBER"]

    # Auto-provision brand-new PingFederate OAuth 2.0 user by Network ID + sync CN groups to Team roles
    with Session(db_mod.engine) as s:
        user, synced = sync_user_from_oauth_claims(
            s,
            {
                "ntid": "DAVISR7",
                "email": "rachel.davis@pfizer.com",
                "name": "Rachel Davis",
                "jobTitle": "Cloud Operations Lead",
                "memberOf": [
                    "CN=PFZ-OPT-BASE-USER,OU=Security Groups,DC=pfizer,DC=com",
                    "CN=PFZ-OPT-CLINICAL-LEAD,OU=Security Groups,DC=pfizer,DC=com",
                    "CN=PFZ-OPT-DPE-MEMBER,OU=Security Groups,DC=pfizer,DC=com",
                ],
            },
        )
        assert user.network_id == "DAVISR7"
        assert "PFZ-OPT-CLINICAL-LEAD" in user.cn_groups
        roles = {row["team"]: row["role"] for row in synced}
        assert roles["Clinical Platforms"] == "lead"
        assert roles["Digital Patient Experience"] == "member"

    # Log in as newly provisioned user and verify /api/auth/me + PATCH team CN group mapping (lead-only)
    rachel = _login(c, "rachel.davis@pfizer.com")
    me = c.get("/api/auth/me", headers=rachel).json()
    assert me["network_id"] == "DAVISR7"
    assert "PFZ-OPT-CLINICAL-LEAD" in me["cn_groups"]

    teams = c.get("/api/teams", headers=rachel).json()
    clinical = next(t for t in teams if t["name"] == "Clinical Platforms")
    dpe = next(t for t in teams if t["name"] == "Digital Patient Experience")
    assert clinical["my_role"] == "lead"
    assert dpe["my_role"] == "member"

    # /api/my-apps aggregates onboarded apps across all teams Rachel belongs to
    my_apps = c.get("/api/my-apps", headers=rachel).json()
    assert len(my_apps) >= 3
    assert all("team_name" in a for a in my_apps)
    assert any(a["team_name"] == "Clinical Platforms" for a in my_apps)
    assert any(a["team_name"] == "Digital Patient Experience" for a in my_apps)

    # Lead can update CN group mappings (full LDAP DN gets normalized to bare CN)
    upd = c.patch(
        f"/api/teams/{clinical['id']}",
        json={
            "lead_cn_group": "CN=PFZ-CLINICAL-ADMINS,OU=Security,DC=pfizer,DC=com",
            "member_cn_group": "PFZ-CLINICAL-USERS",
        },
        headers=rachel,
    )
    assert upd.status_code == 200
    assert upd.json()["lead_cn_group"] == "PFZ-CLINICAL-ADMINS"
    assert upd.json()["member_cn_group"] == "PFZ-CLINICAL-USERS"

    # Non-lead member cannot update another team's CN group mappings
    denied = c.patch(
        f"/api/teams/{dpe['id']}",
        json={"lead_cn_group": "PFZ-HACK"},
        headers=rachel,
    )
    assert denied.status_code == 403


def test_admin_agents_crud_and_catalog(client):
    c, _ = client
    headers = _login(c, "jordan.lee@pfizer.com")

    # Seeded orchestrator + 5 inbuilt specialists
    agents = c.get("/api/agents?include_disabled=true", headers=headers).json()
    slugs = {a["slug"] for a in agents}
    assert {"prime", "itsm", "analyzer", "configuration", "formatting", "browser"}.issubset(slugs)

    catalog = c.get("/api/agents/catalog", headers=headers).json()
    tool_names = {t["name"] for t in catalog["tools"]}
    assert {"query_dynatrace_dql", "search_dynatrace_logs", "run_shell_command", "config_onboard_app"}.issubset(tool_names)
    assert len(catalog["skills"]) >= 5

    # Create Custom-Built Agent
    created = c.post(
        "/api/agents",
        json={
            "name": "Splunk Ops Agent",
            "role": "Log & Alert Specialist",
            "description": "Investigates Splunk and Dynatrace logs for checkout errors.",
            "icon": "terminal",
            "default_model": "ollama/qwen3:8b",
            "tools": ["query_dynatrace_dql", "search_dynatrace_logs"],
            "skills": ["dynatrace_dql", "executive_formatting"],
        },
        headers=headers,
    )
    assert created.status_code == 201
    custom = created.json()
    assert custom["slug"] == "splunk-ops-agent"
    assert custom["kind"] == "custom"
    assert custom["is_inbuilt"] is False
    assert custom["default_model"] == "ollama/qwen3:8b"

    # Admin customizes an inbuilt agent (ITSM Agent) and resets it back to default
    itsm = next(a for a in agents if a["slug"] == "itsm")
    patched = c.patch(
        f"/api/agents/{itsm['id']}",
        json={"default_model": "ollama/qwen3:8b", "tools": ["list_incidents", "get_incident"]},
        headers=headers,
    )
    assert patched.status_code == 200
    assert patched.json()["tools"] == ["list_incidents", "get_incident"]

    reset = c.post(f"/api/agents/{itsm['id']}/reset", headers=headers)
    assert reset.status_code == 200
    assert "add_work_note" in reset.json()["tools"]
    assert reset.json()["default_model"] == ""

    # Deleting inbuilt agent must be rejected
    cant_del = c.delete(f"/api/agents/{itsm['id']}", headers=headers)
    assert cant_del.status_code == 400

    # Deleting custom agent succeeds (204 No Content)
    deleted = c.delete(f"/api/agents/{custom['id']}", headers=headers)
    assert deleted.status_code == 204
    after_slugs = {a["slug"] for a in c.get("/api/agents?include_disabled=true", headers=headers).json()}
    assert "splunk-ops-agent" not in after_slugs


def test_analyzer_dql_and_formatting_agent_cleanup(client, monkeypatch: pytest.MonkeyPatch):
    c, reg = client
    headers = _login(c)
    teams = c.get("/api/teams", headers=headers).json()
    dpe = next(t for t in teams if t["name"] == "Digital Patient Experience")
    apps = c.get(f"/api/teams/{dpe['id']}/apps", headers=headers).json()
    psp = next(a for a in apps if a["number"] == "CI-10428")

    step = {"n": 0}

    async def fake_stream(model_ref, messages, tools=None):
        step["n"] += 1
        if step["n"] == 1:
            yield {
                "type": "tool_calls",
                "calls": [
                    {
                        "id": "dql_1",
                        "type": "function",
                        "function": {
                            "name": "query_dynatrace_dql",
                            "arguments": json.dumps({
                                "dql": 'fetch logs | filter level == "ERROR" | sort timestamp desc | limit 10'
                            }),
                        },
                    }
                ],
            }
            yield {"type": "finish", "reason": "tool_calls", "usage": None}
        else:
            # Deliberately emit filler + emojis to verify Formatting Agent deterministic cleanup
            yield {
                "type": "token",
                "text": "Sure! 😊 Here is your summary 🚀\n\n## Findings\n- Checkout DB pool exhausted ✅\n",
            }
            yield {"type": "finish", "reason": "stop", "usage": None}

    monkeypatch.setattr(reg, "stream_chat", fake_stream)

    conv = c.post("/api/conversations", json={"team_id": dpe["id"], "team_app_id": psp["id"]}, headers=headers).json()
    resp = c.post(
        f"/api/conversations/{conv['id']}/messages",
        json={"prompt": "Run DQL on ERROR logs", "mode": "Agent", "agent_slug": "analyzer"},
        headers=headers,
    )
    assert resp.status_code == 200
    events = _parse_sse(resp.text)

    # Live Copilot activity steps emitted with icons
    activities = [d["activity"] for name, d in events if name == "activity"]
    assert len(activities) >= 3
    assert any(a["agent"] == "Analyzer Agent" for a in activities)
    assert any(a["agent"] == "Formatting Agent" for a in activities)

    # Real Dynatrace Grail DQL artifact with rows
    dql_arts = [
        d["artifact"]
        for name, d in events
        if name == "tool_result" and isinstance(d.get("artifact"), dict) and d["artifact"].get("kind") == "dql_result"
    ]
    assert len(dql_arts) == 1
    assert dql_arts[0]["data"]["row_count"] >= 2

    # Formatting Agent stripped filler + emojis and emitted replace_text
    replaced = [d["text"] for name, d in events if name == "replace_text"]
    assert len(replaced) == 1
    assert "😊" not in replaced[0]
    assert "🚀" not in replaced[0]
    assert "✅" not in replaced[0]
    assert not replaced[0].lower().startswith("sure!")
    assert "Checkout DB pool exhausted" in replaced[0]


def test_destructive_command_blocker_and_allow_for_session(client, monkeypatch: pytest.MonkeyPatch):
    c, reg = client
    headers = _login(c)
    teams = c.get("/api/teams", headers=headers).json()
    dpe = next(t for t in teams if t["name"] == "Digital Patient Experience")
    apps = c.get(f"/api/teams/{dpe['id']}/apps", headers=headers).json()
    psp = next(a for a in apps if a["number"] == "CI-10428")

    # Phase 1: Destructive command is hard-blocked without creating a PendingAction;
    #          Safe shell command pauses for Allow Once / Allow for Session / Reject.
    step = {"n": 0}

    async def fake_stream(model_ref, messages, tools=None):
        step["n"] += 1
        if step["n"] == 1:
            yield {
                "type": "tool_calls",
                "calls": [
                    {
                        "id": "cmd_bad",
                        "type": "function",
                        "function": {
                            "name": "run_shell_command",
                            "arguments": json.dumps({"shell": "bash", "command": "rm -rf /"}),
                        },
                    },
                    {
                        "id": "cmd_safe_1",
                        "type": "function",
                        "function": {
                            "name": "run_shell_command",
                            "arguments": json.dumps({
                                "shell": "bash",
                                "command": "echo 'sandbox-ok-1' > diag.txt && cat diag.txt",
                                "description": "Write diagnostic marker",
                            }),
                        },
                    },
                ],
            }
            yield {"type": "finish", "reason": "tool_calls", "usage": None}
        elif step["n"] == 2:
            yield {"type": "token", "text": "Diagnostic diag.txt created after session approval."}
            yield {"type": "finish", "reason": "stop", "usage": None}
        elif step["n"] == 3:
            # Second turn in SAME conversation -> must auto-run because run_shell_command was Allowed for Session!
            yield {
                "type": "tool_calls",
                "calls": [
                    {
                        "id": "cmd_safe_2",
                        "type": "function",
                        "function": {
                            "name": "run_shell_command",
                            "arguments": json.dumps({
                                "shell": "bash",
                                "command": "echo 'sandbox-ok-2' > diag2.txt && cat diag2.txt",
                                "description": "Write second diagnostic marker",
                            }),
                        },
                    }
                ],
            }
            yield {"type": "finish", "reason": "tool_calls", "usage": None}
        else:
            yield {"type": "token", "text": "Second diagnostic diag2.txt ran automatically via session permission."}
            yield {"type": "finish", "reason": "stop", "usage": None}

    monkeypatch.setattr(reg, "stream_chat", fake_stream)

    conv = c.post("/api/conversations", json={"team_id": dpe["id"], "team_app_id": psp["id"]}, headers=headers).json()
    resp1 = c.post(
        f"/api/conversations/{conv['id']}/messages",
        json={"prompt": "Run diagnostics", "mode": "Agent"},
        headers=headers,
    )
    assert resp1.status_code == 200
    ev1 = _parse_sse(resp1.text)

    # Destructive command was hard-blocked and audited
    audit = c.get("/api/audit", headers=headers).json()
    assert any(a["action"] == "command.blocked" and a["target"] == "run_shell_command" for a in audit)

    # Only the safe command created a PendingAction
    approvals = [d["action"] for name, d in ev1 if name == "approval_required"]
    assert len(approvals) == 1
    assert "diag.txt" in approvals[0]["arguments"]["command"]
    action_id = approvals[0]["id"]

    # Approve with decision="allow_session"
    dec = c.post(
        f"/api/actions/{action_id}/decide",
        json={"approved": True, "decision": "allow_session", "comment": "Trusted diagnostic session", "mode": "Agent"},
        headers=headers,
    )
    assert dec.status_code == 200
    dec_events = _parse_sse(dec.text)
    resolved = next(d for name, d in dec_events if name == "action_resolved")
    assert resolved["status"] == "approved"
    assert "run_shell_command" in resolved["session_permissions"]

    # Verify diag.txt was created in sandbox and registered as a downloadable session file
    files1 = c.get(f"/api/conversations/{conv['id']}/files", headers=headers).json()
    assert any(f["filename"] == "diag.txt" for f in files1)

    # Turn 2 in same conversation: second safe shell command auto-executes WITHOUT pausing!
    resp2 = c.post(
        f"/api/conversations/{conv['id']}/messages",
        json={"prompt": "Write diag2.txt", "mode": "Agent"},
        headers=headers,
    )
    assert resp2.status_code == 200
    ev2 = _parse_sse(resp2.text)
    assert not any(name == "approval_required" for name, _ in ev2)
    done2 = next(d for name, d in ev2 if name == "done")
    assert done2["awaiting_approval"] is False
    files2 = c.get(f"/api/conversations/{conv['id']}/files", headers=headers).json()
    assert any(f["filename"] == "diag2.txt" for f in files2)


def test_data_analyst_agent_sql_engine_and_dialects(client, monkeypatch: pytest.MonkeyPatch):
    from app.harness.sql_engine import check_readonly_sql, validate_sql_dialect

    c, reg = client
    headers = _login(c)

    # 1. Confirm Data Analyst is seeded as an inbuilt agent with SQL tools
    agents = c.get("/api/agents?include_disabled=true", headers=headers).json()
    analyst = next((a for a in agents if a["slug"] == "data-analyst"), None)
    assert analyst is not None
    assert analyst["name"] == "Data Analyst"
    assert analyst["is_inbuilt"] is True
    assert {"inspect_database_schema", "run_readonly_sql_query", "validate_sql_dialect"}.issubset(set(analyst["tools"]))

    # 2. Verify read-only SQL guard blocks mutating DDL/DML and stacked batches
    assert check_readonly_sql("DROP TABLE sn_incident") is not None
    assert check_readonly_sql("DELETE FROM sn_incident WHERE 1=1") is not None
    assert check_readonly_sql("SELECT 1; DROP TABLE sn_incident") is not None
    assert check_readonly_sql("WITH cte AS (SELECT number, priority FROM sn_incident) SELECT * FROM cte") is None

    # 3. Verify multi-dialect linter catches cross-dialect pitfalls (MSSQL / Oracle / MySQL / PostgreSQL)
    bad_mssql, _ = validate_sql_dialect("SELECT number FROM sn_incident LIMIT 5", dialect="MSSQL")
    assert bad_mssql["compatible"] is False
    assert any("TOP" in w for w in bad_mssql["warnings"])

    good_mssql, art_mssql = validate_sql_dialect(
        "WITH ranked AS (SELECT number, priority, ROW_NUMBER() OVER (PARTITION BY priority ORDER BY updated_at DESC) AS rn FROM sn_incident) "
        "SELECT TOP 10 number, priority FROM ranked WHERE rn <= 3",
        dialect="MSSQL",
    )
    assert good_mssql["compatible"] is True
    assert good_mssql["dialect"] == "MSSQL (T-SQL)"
    assert art_mssql is not None and art_mssql["kind"] == "sql_result"

    good_oracle, _ = validate_sql_dialect(
        "SELECT number, NVL(assigned_to, 'Unassigned') AS owner FROM sn_incident ORDER BY updated_at DESC FETCH FIRST 10 ROWS ONLY",
        dialect="Oracle",
    )
    assert good_oracle["compatible"] is True
    assert good_oracle["dialect"] == "Oracle"

    # 4. Run Data Analyst end-to-end: inspect schema + execute real CTE/window query
    teams = c.get("/api/teams", headers=headers).json()
    dpe = next(t for t in teams if t["name"] == "Digital Patient Experience")
    apps = c.get(f"/api/teams/{dpe['id']}/apps", headers=headers).json()
    psp = next(a for a in apps if a["number"] == "CI-10428")

    step = {"n": 0}
    cte_sql = (
        "WITH inc_rank AS ("
        " SELECT number, priority, state, assignment_group,"
        " ROW_NUMBER() OVER (PARTITION BY assignment_group ORDER BY priority ASC) AS grp_rank"
        " FROM sn_incident"
        ") SELECT number, priority, state, assignment_group, grp_rank FROM inc_rank WHERE grp_rank <= 2 ORDER BY assignment_group, grp_rank"
    )

    async def fake_stream(model_ref, messages, tools=None):
        step["n"] += 1
        if step["n"] == 1:
            yield {
                "type": "tool_calls",
                "calls": [
                    {
                        "id": "sql_schema_1",
                        "type": "function",
                        "function": {"name": "inspect_database_schema", "arguments": json.dumps({"table_filter": "sn_"})},
                    },
                    {
                        # Even if a model prematurely calls run_readonly_sql_query alongside inspect_database_schema, harness defers it
                        "id": "sql_premature",
                        "type": "function",
                        "function": {"name": "run_readonly_sql_query", "arguments": json.dumps({"sql": "SELECT bad_col FROM sn_incident"})},
                    },
                ],
            }
            yield {"type": "finish", "reason": "tool_calls", "usage": None}
        elif step["n"] == 2:
            yield {
                "type": "tool_calls",
                "calls": [
                    {
                        "id": "sql_run_1",
                        "type": "function",
                        "function": {"name": "run_readonly_sql_query", "arguments": json.dumps({"sql": cte_sql, "limit": 20})},
                    },
                ],
            }
            yield {"type": "finish", "reason": "tool_calls", "usage": None}
        else:
            yield {"type": "token", "text": "## Incident Priority Ranking\nExecuted CTE window query cleanly across sn_incident."}
            yield {"type": "finish", "reason": "stop", "usage": None}

    monkeypatch.setattr(reg, "stream_chat", fake_stream)

    conv = c.post("/api/conversations", json={"team_id": dpe["id"], "team_app_id": psp["id"]}, headers=headers).json()
    resp = c.post(
        f"/api/conversations/{conv['id']}/messages",
        json={"prompt": "Rank incidents per assignment group with a CTE window query", "mode": "Agent", "agent_slug": "data-analyst"},
        headers=headers,
    )
    assert resp.status_code == 200
    events = _parse_sse(resp.text)
    sql_arts = [
        d["artifact"]
        for name, d in events
        if name == "tool_result" and isinstance(d.get("artifact"), dict) and d["artifact"].get("kind") == "sql_result"
    ]
    assert len(sql_arts) == 1
    assert sql_arts[0]["data"]["row_count"] >= 2
    assert "grp_rank" in sql_arts[0]["data"]["columns"]
    activities = [d["activity"] for name, d in events if name == "activity"]
    assert any(a["agent"] == "Data Analyst" and a["icon"] == "database" for a in activities)


def _minimal_pdf_bytes(text_line: str) -> bytes:
    """Create a minimal valid 1-page PDF containing extractable text for pypdf testing."""
    esc = text_line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 72 720 Td ({esc}) Tj ET\n".encode("latin-1")
    objs = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>\nendobj\n",
        f"4 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("latin-1") + stream + b"endstream\nendobj\n",
        b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("latin-1"))
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    out.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("latin-1")
    )
    return bytes(out)


def test_skill_generator_pdf_code_browser_edit_zip_and_agent_read(client, monkeypatch: pytest.MonkeyPatch):
    c, reg = client
    headers = _login(c, "jordan.lee@pfizer.com")

    # 1. Default multi-file Skill Packages are seeded on startup
    seeded = c.get("/api/skills", headers=headers).json()
    slugs = {s["slug"] for s in seeded}
    assert {"pfizer-p1-incident-triage", "dynatrace-grail-dql", "multi-dialect-sql-analytics"}.issubset(slugs)

    # 2. Generate a standard multi-file Skill Package from PDF SOP + Python script + raw instructions
    pdf_bytes = _minimal_pdf_bytes("SOP-DB-99: Drain HikariPool before switching payments-db primary.")
    py_bytes = b"def check_pool(active, max_conn):\n    return active / max_conn > 0.85\n"

    gen_resp = c.post(
        "/api/skills/generate",
        data={
            "name": "Payments DB Failover SOP",
            "description": "Guided HikariPool and payments-db failover procedure.",
            "raw_instructions": "1. Verify replication lag < 500ms.\n2. Open Emergency CHG before failover.",
            "scope": "global",
            "target_agents": json.dumps(["prime", "analyzer", "data-analyst"]),
            "license": "Pfizer Internal",
            "use_ai": "false",
        },
        files=[
            ("files", ("payments-failover-sop.pdf", pdf_bytes, "application/pdf")),
            ("files", ("check_pool.py", py_bytes, "text/x-python")),
        ],
        headers=headers,
    )
    assert gen_resp.status_code == 201
    pkg = gen_resp.json()
    assert pkg["slug"] == "payments-db-failover-sop"
    paths = {f["path"]: f["content"] for f in pkg["files"]}
    assert "SKILL.md" in paths
    assert "references/sop-reference.md" in paths
    assert "references/runtime.md" in paths
    assert "references/provenance.md" in paths
    assert "examples/EXAMPLES.md" in paths
    assert "scripts/check_pool.py" in paths
    assert "upstream/SHA256SUMS" in paths
    # PDF text extracted cleanly into sop-reference.md & upstream extract
    assert "SOP-DB-99: Drain HikariPool" in paths["references/sop-reference.md"]
    assert "Verify replication lag < 500ms" in paths["references/sop-reference.md"]
    assert "name: payments-db-failover-sop" in paths["SKILL.md"]
    assert "check_pool.py" in paths["upstream/SHA256SUMS"]

    # 3. Skill Browser edits: add a custom file, edit SKILL.md, protect SKILL.md from deletion
    added = c.put(
        f"/api/skills/{pkg['id']}/file",
        json={"path": "references/escalation.md", "content": "# Escalation\nPage DBA on-call immediately.\n"},
        headers=headers,
    )
    assert added.status_code == 200
    assert any(f["path"] == "references/escalation.md" for f in added.json()["files"])

    cant_del_root = c.delete(f"/api/skills/{pkg['id']}/file?path=SKILL.md", headers=headers)
    assert cant_del_root.status_code == 400

    del_extra = c.delete(f"/api/skills/{pkg['id']}/file?path=references/escalation.md", headers=headers)
    assert del_extra.status_code == 200
    assert not any(f["path"] == "references/escalation.md" for f in del_extra.json()["files"])

    # 4. Export as standard .zip AND re-import via /api/skills/import-zip
    zip_resp = c.get(f"/api/skills/{pkg['id']}/export", headers=headers)
    assert zip_resp.status_code == 200
    assert zip_resp.headers["content-type"] == "application/zip"

    imp_resp = c.post(
        "/api/skills/import-zip",
        files={"file": ("payments-db-failover-sop.zip", zip_resp.content, "application/zip")},
        data={"scope": "global", "target_agents": "prime"},
        headers=headers,
    )
    assert imp_resp.status_code == 201
    imported = imp_resp.json()
    assert imported["slug"] == "payments-db-failover-sop-2"
    assert any(f["path"] == "SKILL.md" for f in imported["files"])
    assert any(f["path"] == "scripts/check_pool.py" for f in imported["files"])

    # 5. Agents can discover and progressively read files from the generated Skill Package
    step = {"n": 0}

    async def fake_stream(model_ref, messages, tools=None):
        step["n"] += 1
        if step["n"] == 1:
            # Verify generated skill package slug is advertised in the agent's system prompt
            sys_prompt = messages[0]["content"]
            assert "payments-db-failover-sop" in sys_prompt
            yield {
                "type": "tool_calls",
                "calls": [
                    {
                        "id": "sk_read_1",
                        "type": "function",
                        "function": {
                            "name": "read_skill_file",
                            "arguments": json.dumps({"skill_slug": "payments-db-failover-sop", "path": "references/sop-reference.md"}),
                        },
                    }
                ],
            }
            yield {"type": "finish", "reason": "tool_calls", "usage": None}
        else:
            yield {"type": "token", "text": "Followed SOP-DB-99: Drain HikariPool and verify replication lag < 500ms."}
            yield {"type": "finish", "reason": "stop", "usage": None}

    monkeypatch.setattr(reg, "stream_chat", fake_stream)
    conv = c.post("/api/conversations", json={}, headers=headers).json()
    chat_resp = c.post(
        f"/api/conversations/{conv['id']}/messages",
        json={"prompt": "What is our Payments DB failover SOP?", "mode": "Agent", "agent_slug": "prime"},
        headers=headers,
    )
    assert chat_resp.status_code == 200
    ev = _parse_sse(chat_resp.text)
    assert any(n == "tool_result" and d.get("tool") == "read_skill_file" and d.get("status") == "ok" for n, d in ev)
    assert any(n == "token" and "SOP-DB-99" in d.get("text", "") for n, d in ev)

    # 6. Verify home_only conversation filter & preview metadata for Home History Modal
    teams = c.get("/api/teams", headers=headers).json()
    dpe = next(t for t in teams if t["name"] == "Digital Patient Experience")
    apps = c.get(f"/api/teams/{dpe['id']}/apps", headers=headers).json()
    psp = next(a for a in apps if a["number"] == "CI-10428")
    app_conv = c.post("/api/conversations", json={"team_id": dpe["id"], "team_app_id": psp["id"], "title": "App Command Chat"}, headers=headers).json()

    home_list = c.get("/api/conversations?home_only=true", headers=headers).json()
    home_ids = {item["id"] for item in home_list}
    assert conv["id"] in home_ids
    assert app_conv["id"] not in home_ids
    home_row = next(item for item in home_list if item["id"] == conv["id"])
    assert "SOP-DB-99" in home_row["preview"]
    assert home_row["message_count"] >= 2


def test_chat_attachments_screenshot_multimodal_and_text_files(client, monkeypatch: pytest.MonkeyPatch):
    c, reg = client
    headers = _login(c)

    # Minimal 1x1 PNG bytes + log snippet + minimal PDF
    tiny_png = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
        b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    log_bytes = b"2026-12-01 ERROR HikariPool-1 timeout on payments-db-prod (504 Gateway Timeout)\n"
    pdf_bytes = _minimal_pdf_bytes("Runbook Attachment: Check Hikari maxPoolSize before failover.")

    conv = c.post("/api/conversations", json={"title": "Attachment Test"}, headers=headers).json()
    up = c.post(
        f"/api/conversations/{conv['id']}/attachments",
        files=[
            ("files", ("screenshot-error.png", tiny_png, "image/png")),
            ("files", ("gateway.log", log_bytes, "text/plain")),
            ("files", ("triage.pdf", pdf_bytes, "application/pdf")),
        ],
        headers=headers,
    )
    assert up.status_code == 201
    uploaded = up.json()
    assert len(uploaded) == 3
    img_att = next(a for a in uploaded if a["filename"] == "screenshot-error.png")
    assert img_att["is_image"] is True
    att_ids = [a["id"] for a in uploaded]

    captured_messages: list[dict[str, Any]] = []

    async def fake_stream(model_ref, messages, tools=None):
        captured_messages.extend(messages)
        yield {"type": "token", "text": "Analyzed screenshot-error.png, gateway.log (504 HikariPool timeout), and triage.pdf."}
        yield {"type": "finish", "reason": "stop", "usage": None}

    monkeypatch.setattr(reg, "stream_chat", fake_stream)

    # Empty prompt with attachments should still work cleanly
    resp = c.post(
        f"/api/conversations/{conv['id']}/messages",
        json={"prompt": "", "mode": "Agent", "agent_slug": "prime", "attachment_ids": att_ids},
        headers=headers,
    )
    assert resp.status_code == 200
    events = _parse_sse(resp.text)

    # Verify multimodal image_url + extracted log & PDF text were sent to the LLM
    user_llm_msg = next(m for m in captured_messages if m["role"] == "user")
    assert isinstance(user_llm_msg["content"], list)
    text_part = next(p["text"] for p in user_llm_msg["content"] if p["type"] == "text")
    image_parts = [p for p in user_llm_msg["content"] if p["type"] == "image_url"]
    assert len(image_parts) == 1
    assert image_parts[0]["image_url"]["url"].startswith("data:image/png;base64,")
    assert "HikariPool-1 timeout on payments-db-prod" in text_part
    assert "Check Hikari maxPoolSize" in text_part

    # Verify attachment metadata persisted on user message & activity step emitted
    assert any(n == "activity" and "screenshot" in d["activity"]["label"].lower() for n, d in events)
    detail = c.get(f"/api/conversations/{conv['id']}", headers=headers).json()
    saved_user = next(m for m in detail["messages"] if m["role"] == "user")
    assert len(saved_user["meta"]["attachments"]) == 3
    assert len(detail["files"]) == 3


def test_db_backed_model_providers_crud_encryption_and_reset(client):
    from sqlmodel import select
    from app.models import ModelProvider, SystemSetting

    c, _ = client
    headers = _login(c, "jordan.lee@pfizer.com")

    # 1. Verify inbuilt providers are seeded into the DB
    with Session(db_mod.engine) as s:
        rows = list(s.exec(select(ModelProvider)).all())
        ids = {r.provider_id for r in rows}
        assert {"ollama", "pfizer-mule", "gemini", "azure-openai"}.issubset(ids)

    # 2. Create a custom OpenAI-compatible provider with encrypted API key & headers
    create_resp = c.post(
        "/api/providers",
        json={
            "label": "Pfizer LiteLLM Gateway",
            "type": "openai-compatible",
            "base_url": "https://litellm.pfizer.internal/v1",
            "api_key": "sk-pfizer-super-secret-7788",
            "headers": {"X-Pfizer-Tenant": "digital-ops-prod"},
            "enabled": True,
            "temperature": 0.35,
            "max_tokens": 4096,
            "notes": "Enterprise multi-model gateway",
            "models": [
                {"id": "claude-sonnet-4-5", "label": "Claude Sonnet 4.5", "vision": True, "tools": True},
                {"id": "gpt-4.1-mini", "label": "GPT-4.1 Mini", "vision": False, "tools": True},
            ],
        },
        headers=headers,
    )
    assert create_resp.status_code == 201
    payload = create_resp.json()
    created_id = payload["created_id"]
    assert created_id == "pfizer-litellm-gateway"

    # Raw secrets must never leak in API response
    serialized = json.dumps(payload)
    assert "sk-pfizer-super-secret" not in serialized
    assert "digital-ops-prod" not in serialized

    custom = next(p for p in payload["providers"] if p["id"] == created_id)
    assert custom["is_inbuilt"] is False
    assert custom["ready"] is True
    assert custom["api_key_configured"] is True
    assert custom["api_key_preview"].endswith("7788")
    assert custom["headers_configured"]["X-Pfizer-Tenant"] is True
    assert custom["temperature"] == 0.35
    assert custom["max_tokens"] == 4096
    assert any(m["ref"] == f"{created_id}/claude-sonnet-4-5" and m["vision"] is True for m in payload["available_models"])

    # Verify secrets are encrypted at rest in DB (enc:v1: ciphertext, never plaintext)
    with Session(db_mod.engine) as s:
        row = s.exec(select(ModelProvider).where(ModelProvider.provider_id == created_id)).first()
        assert row is not None
        assert row.api_key_enc.startswith("enc:v1:")
        assert "7788" not in row.api_key_enc
        assert row.headers_enc["X-Pfizer-Tenant"].startswith("enc:v1:")
        assert "digital-ops-prod" not in row.headers_enc["X-Pfizer-Tenant"]

    # 3. Set default model (persisted in SystemSetting) & clear API key & remove custom header
    upd = c.put(
        f"/api/providers/{created_id}",
        json={
            "default_model": f"{created_id}/claude-sonnet-4-5",
            "clear_api_key": True,
            "headers": {"X-Pfizer-Tenant": None, "X-Pfizer-Region": "us-east"},
        },
        headers=headers,
    )
    assert upd.status_code == 200
    upd_body = upd.json()
    assert upd_body["default_model"] == f"{created_id}/claude-sonnet-4-5"
    custom_after = next(p for p in upd_body["providers"] if p["id"] == created_id)
    assert custom_after["api_key_configured"] is False
    assert "X-Pfizer-Tenant" not in custom_after["headers_configured"]
    assert custom_after["headers_configured"]["X-Pfizer-Region"] is True

    with Session(db_mod.engine) as s:
        setting = s.get(SystemSetting, "default_model")
        assert setting is not None and setting.value == f"{created_id}/claude-sonnet-4-5"

    # 4. Inbuilt provider update + reset restores defaults cleanly
    c.put(
        "/api/providers/pfizer-mule",
        json={"label": "Custom Mule Override", "base_url": "https://override.local/v1", "api_key": "sk-override-1111"},
        headers=headers,
    )
    reset = c.post("/api/providers/pfizer-mule/reset", headers=headers)
    assert reset.status_code == 200
    mule = next(p for p in reset.json()["providers"] if p["id"] == "pfizer-mule")
    assert mule["label"] == "Pfizer Mule AI Passthrough"
    assert mule["api_key_configured"] is False

    # 5. Inbuilt providers cannot be deleted (400), custom providers CAN be deleted (200)
    cant_del = c.delete("/api/providers/ollama", headers=headers)
    assert cant_del.status_code == 400

    del_custom = c.delete(f"/api/providers/{created_id}", headers=headers)
    assert del_custom.status_code == 200
    assert not any(p["id"] == created_id for p in del_custom.json()["providers"])


def test_copilot_sdk_byok_config_and_permission_gate(client, tmp_path: Path):
    from copilot.generated.rpc import PermissionDecisionApproveOnce, PermissionDecisionReject
    from copilot.generated.session_events import PermissionRequestCustomTool, PermissionRequestRead, PermissionRequestShell
    from app.harness.copilot_sdk_runtime import _evaluate_sdk_permission
    from app.harness.tools import ToolContext
    from app.models import User
    from sqlmodel import select

    c, reg = client
    headers = _login(c, "jordan.lee@pfizer.com")

    # 1. Health & /api/providers expose official github-copilot-sdk BYOK metadata
    health = c.get("/api/health").json()
    assert health["copilot_sdk"]["package"] == "github-copilot-sdk"
    assert health["copilot_sdk"]["engine"] == "copilot-sdk"
    assert health["copilot_sdk"]["byok"] is True

    sdk_st = c.get("/api/providers/sdk-status", headers=headers).json()
    assert sdk_st["sdk_version"]
    assert sdk_st["mode"] == "empty"

    listing = c.get("/api/providers", headers=headers).json()
    assert listing["sdk_status"]["package"] == "github-copilot-sdk"

    # 2. Ollama BYOK ProviderConfig (docs/auth/byok.md: type="openai", model_provider="ollama")
    ollama_byok = reg.build_copilot_byok_config("ollama/qwen3:8b")
    assert ollama_byok["provider_config"]["type"] == "openai"
    assert ollama_byok["provider_config"]["model_provider"] == "ollama"
    assert ollama_byok["provider_config"]["wire_api"] == "completions"
    assert ollama_byok["supports_tools"] is True

    # 3. Pfizer Mule AI Passthrough BYOK with encrypted custom headers
    c.put(
        "/api/providers/pfizer-mule",
        json={
            "enabled": True,
            "base_url": "https://mule.pfizer.internal/ai/v1",
            "api_key": "sk-mule-token-4422",
            "headers": {"client_id": "pfz-cid-1", "client_secret": "pfz-csec-9"},
        },
        headers=headers,
    )
    mule_byok = reg.build_copilot_byok_config("pfizer-mule/gpt-4o")
    assert mule_byok["provider_config"]["type"] == "openai"
    assert mule_byok["provider_config"]["api_key"] == "sk-mule-token-4422"
    assert mule_byok["provider_config"]["headers"]["client_id"] == "pfz-cid-1"
    assert mule_byok["provider_config"]["headers"]["client_secret"] == "pfz-csec-9"
    assert mule_byok["supports_vision"] is True

    # 4. Azure Foundry BYOK with wire_api="responses" and azure.api_version
    az_resp = c.post(
        "/api/providers",
        json={
            "label": "Pfizer Azure Foundry",
            "type": "azure",
            "wire_api": "responses",
            "azure_api_version": "2024-10-21",
            "base_url": "https://pfizer-ai.openai.azure.com",
            "api_key": "az-key-1234",
            "models": [{"id": "gpt-4.1", "label": "GPT-4.1", "vision": True, "tools": True}],
        },
        headers=headers,
    )
    assert az_resp.status_code == 201
    az_id = az_resp.json()["created_id"]
    az_byok = reg.build_copilot_byok_config(f"{az_id}/gpt-4.1")
    assert az_byok["provider_config"]["type"] == "azure"
    assert az_byok["provider_config"]["wire_api"] == "responses"
    assert az_byok["provider_config"]["azure"] == {"api_version": "2024-10-21"}

    # 5. Copilot SDK native on_permission_request gate blocks destructive shell & custom tool commands
    emitted: list[str] = []
    with Session(db_mod.engine) as s:
        user = s.exec(select(User)).first()
        assert user is not None
        ctx = ToolContext(user=user, team=None, app=None, conversation_id=1)

        def fake_emit(kind, icon, agent_label, label, detail="", status="done"):
            emitted.append(f"{kind}:{label}")
            return ""

        shell_req = PermissionRequestShell(
            can_offer_session_approval=False,
            commands=[],
            full_command_text="rm -rf /etc/passwd",
            has_write_file_redirection=False,
            intention="Delete system files",
            possible_paths=[],
            possible_urls=[],
        )
        res_shell = _evaluate_sdk_permission(
            shell_req,
            sandbox_dir=str(tmp_path),
            session=s,
            ctx=ctx,
            owner_agent="Prime",
            emit_activity=fake_emit,
            push_sse=lambda _: None,
        )
        assert isinstance(res_shell, PermissionDecisionReject)
        assert any(e.startswith("blocked:") for e in emitted)

        custom_bad = PermissionRequestCustomTool(
            tool_name="run_shell_command",
            tool_description="Run shell",
            args={"command": "DROP TABLE sn_incident;"},
        )
        res_custom = _evaluate_sdk_permission(
            custom_bad,
            sandbox_dir=str(tmp_path),
            session=s,
            ctx=ctx,
            owner_agent="Prime",
            emit_activity=fake_emit,
            push_sse=lambda _: None,
        )
        assert isinstance(res_custom, PermissionDecisionReject)

        sandbox_file = tmp_path / "notes.txt"
        sandbox_file.write_text("ok", encoding="utf-8")
        read_ok = PermissionRequestRead(intention="Read sandbox file", path=str(sandbox_file), resolved_path=str(sandbox_file))
        res_read_ok = _evaluate_sdk_permission(
            read_ok,
            sandbox_dir=str(tmp_path),
            session=s,
            ctx=ctx,
            owner_agent="Prime",
            emit_activity=fake_emit,
            push_sse=lambda _: None,
        )
        assert isinstance(res_read_ok, PermissionDecisionApproveOnce)

        read_outside = PermissionRequestRead(intention="Read host file", path="/etc/hosts", resolved_path="/etc/hosts")
        res_read_bad = _evaluate_sdk_permission(
            read_outside,
            sandbox_dir=str(tmp_path),
            session=s,
            ctx=ctx,
            owner_agent="Prime",
            emit_activity=fake_emit,
            push_sse=lambda _: None,
        )
        assert isinstance(res_read_bad, PermissionDecisionReject)


def test_copilot_sdk_approval_pause_and_config_offboard_app(client):
    import asyncio
    from copilot import ToolInvocation
    from app.harness.agents import get_agent_by_slug
    from app.harness.copilot_sdk_runtime import _wrap_optimus_tools
    from app.harness.tools import ToolContext, schemas_for_mode
    from app.models import Conversation, PendingAction, Team, TeamApplication, User
    from sqlmodel import select

    c, _ = client
    headers = _login(c, "maya.chen@pfizer.com")

    # Link CI-10562 (Clinical Trial Hub) onto Maya's Digital Patient Experience team first
    teams = c.get("/api/teams", headers=headers).json()
    dpe = next(t for t in teams if t["name"] == "Digital Patient Experience")
    linked = c.post(f"/api/teams/{dpe['id']}/apps", json={"ci_sys_id": "ci-cth"}, headers=headers)
    assert linked.status_code == 201
    cth_id = linked.json()["id"]

    # Exercise the official Copilot SDK wrapped `config_offboard_app` tool handler directly
    emitted_sse: list[str] = []
    pending_created: list[PendingAction] = []
    pending_holder: dict[str, Any] = {"assistant_msg": None}

    with Session(db_mod.engine) as s:
        user = s.exec(select(User).where(User.email == "maya.chen@pfizer.com")).first()
        team = s.get(Team, dpe["id"])
        assert user and team
        conv = Conversation(user_id=user.id, team_id=team.id, title="Offboard CI-10562")
        s.add(conv)
        s.commit()
        s.refresh(conv)

        prime = get_agent_by_slug(s, "prime")
        assert prime is not None
        ctx = ToolContext(user=user, team=team, app=None, conversation_id=conv.id)
        schemas = schemas_for_mode("Agent", has_app=False, app=None, allowed_tools={"config_offboard_app"})
        sdk_tools, _ = _wrap_optimus_tools(
            schemas=schemas,
            custom_map={},
            session=s,
            conversation=conv,
            ctx=ctx,
            active_agent=prime,
            mode="Agent",
            db_lock=asyncio.Lock(),
            artifacts=[],
            tool_trace=[],
            pending_created=pending_created,
            pending_holder=pending_holder,
            session_perms=set(),
            push_sse=emitted_sse.append,
            emit_activity=lambda *a, **kw: "",
            icon_for_tool=lambda *a: "sliders",
            owner_agent_for_tool=lambda *a: "Configuration Agent",
            delegation_runner=None,
        )
        offboard_tool = next(t for t in sdk_tools if t.name == "config_offboard_app")
        assert offboard_tool.is_terminal is True
        assert offboard_tool.skip_permission is False

        inv = ToolInvocation(
            session_id="test-sdk-sess",
            tool_call_id="call_offboard_1",
            tool_name="config_offboard_app",
            arguments={"ci_query": "CI-10562", "team_name": "Digital Patient Experience"},
        )
        res = asyncio.run(offboard_tool.handler(inv))
        assert res.result_type == "success"
        assert len(pending_created) == 1
        action_id = pending_created[0].id
        assert pending_created[0].message_id is not None
        assert any("approval_required" in ev for ev in emitted_sse)

        # Before approval, Clinical Trial Hub is STILL onboarded
        assert s.get(TeamApplication, cth_id) is not None

    # Execute approval directly via /api/actions/{action_id}/decide (with mocked stream for continuation)
    async def fake_stream(model_ref, messages, tools=None):
        yield {"type": "token", "text": "Clinical Trial Hub (CI-10562) has been offboarded from Digital Patient Experience."}
        yield {"type": "finish", "reason": "stop", "usage": None}

    from app.harness.providers import get_provider_registry
    reg = get_provider_registry()
    orig = reg.stream_chat
    reg.stream_chat = fake_stream  # type: ignore[method-assign]
    try:
        dec = c.post(
            f"/api/actions/{action_id}/decide",
            json={"approved": True, "decision": "allow_once", "mode": "Agent"},
            headers=headers,
        )
    finally:
        reg.stream_chat = orig  # type: ignore[method-assign]

    assert dec.status_code == 200
    dec_ev = _parse_sse(dec.text)
    assert any(n == "action_resolved" and d["status"] == "approved" for n, d in dec_ev)
    with Session(db_mod.engine) as s:
        assert s.get(TeamApplication, cth_id) is None


def test_vault_dbcode_connectors_and_reusable_python_connectors(client, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import sqlite3
    from app.models import CustomConnector, VaultSecret
    from sqlmodel import select

    c, reg = client
    headers = _login(c, "maya.chen@pfizer.com")

    # 1. Credential Vault: encrypt at rest, never return plaintext, support rotation
    sec_resp = c.post(
        "/api/vault",
        json={
            "name": "Clinical Billing DB Password",
            "value": "Pfz-Super-Secret-9988!",
            "secret_type": "password",
            "scope": "team",
            "scope_team_id": 1,
        },
        headers=headers,
    )
    assert sec_resp.status_code == 201
    sec = sec_resp.json()
    assert "Pfz-Super-Secret" not in json.dumps(sec)
    assert sec["preview"].endswith("88!")

    with Session(db_mod.engine) as s:
        row = s.get(VaultSecret, sec["id"])
        assert row is not None
        assert row.value_enc.startswith("enc:v1:")
        assert "Pfz-Super-Secret" not in row.value_enc

    rot = c.patch(f"/api/vault/{sec['id']}", json={"value": "Rotated-Pass-4455"}, headers=headers)
    assert rot.status_code == 200
    assert rot.json()["preview"].endswith("4455")

    # 2. DBCode-style 24+ Multi-DB catalog + live SQLite test, schema explorer & read-only query
    cat = c.get("/api/connectors/db-catalog", headers=headers).json()
    cat_ids = {e["id"] for e in cat}
    assert {"postgresql", "mssql", "oracle", "mysql", "snowflake", "databricks", "mongodb", "redis", "sap_hana", "sqlite"}.issubset(cat_ids)

    sample_db = tmp_path / "billing_demo.db"
    conn = sqlite3.connect(sample_db)
    conn.execute("CREATE TABLE orders (id INTEGER PRIMARY KEY, region TEXT, total_usd REAL)")
    conn.execute("INSERT INTO orders (region, total_usd) VALUES ('US-East', 4200.50), ('EU-West', 1980.00)")
    conn.commit()
    conn.close()

    t_res = c.post("/api/connectors/db/test", json={"db_type": "sqlite", "database": str(sample_db)}, headers=headers).json()
    assert t_res["ok"] is True
    assert t_res["table_count"] == 1

    s_res = c.post("/api/connectors/db/schema", json={"db_type": "sqlite", "database": str(sample_db)}, headers=headers).json()
    assert s_res["ok"] is True
    assert s_res["tables"][0]["table"] == "orders"
    assert any(col_item["name"] == "total_usd" for col_item in s_res["tables"][0]["columns"])

    q_res = c.post(
        "/api/connectors/db/query",
        json={"db_type": "sqlite", "database": str(sample_db), "sql": "SELECT region, total_usd FROM orders ORDER BY id"},
        headers=headers,
    ).json()
    assert q_res["ok"] is True
    assert q_res["row_count"] == 2

    q_blocked = c.post(
        "/api/connectors/db/query",
        json={"db_type": "sqlite", "database": str(sample_db), "sql": "DROP TABLE orders"},
        headers=headers,
    ).json()
    assert q_blocked["ok"] is False

    # 3. Reusable Custom Python Connectors: AST safety blocks subprocess; safe connector runs with Vault injection + redaction
    inbuilt = c.get("/api/connectors/custom", headers=headers).json()
    assert any(x["slug"] == "postgres-health-probe" for x in inbuilt)

    bad_conn = c.post(
        "/api/connectors/custom",
        json={
            "name": "Unsafe Connector",
            "code": "import subprocess\ndef test_connection(c, s):\n    return {'ok': True}\n",
        },
        headers=headers,
    )
    assert bad_conn.status_code == 400

    good_code = (
        "def test_connection(config, secrets):\n"
        "    return {'ok': True, 'host': config.get('host'), 'has_pw': bool(secrets.get('password')), 'echo': secrets.get('password', '')}\n"
        "def execute(config, secrets, params):\n"
        "    return {'ok': True, 'env': config.get('env', 'prod'), 'checked': params.get('target', 'all')}\n"
    )
    created_py = c.post(
        "/api/connectors/custom",
        json={
            "name": "Pfizer SLA Probe",
            "category": "observability",
            "scope": "global",
            "config_schema": [{"key": "host", "label": "Host", "required": True}],
            "secret_keys": ["password"],
            "code": good_code,
        },
        headers=headers,
    )
    assert created_py.status_code == 201
    py_conn = created_py.json()

    run_test = c.post(
        f"/api/connectors/custom/{py_conn['id']}/test",
        json={"config": {"host": "sla.pfizer.internal"}, "vault_bindings": {"password": sec["slug"]}},
        headers=headers,
    ).json()
    assert run_test["ok"] is True
    assert run_test["data"]["has_pw"] is True
    # Verify secret scrubbing prevents leaking raw Vault secret even if connector echoes it!
    assert "Rotated-Pass-4455" not in json.dumps(run_test)
    assert run_test["data"]["echo"] == "[REDACTED]"

    # 4. Config Copilot adds encrypted DB node + creates reusable Python connector + second app reuses it
    teams = c.get("/api/teams", headers=headers).json()
    dpe = next(t for t in teams if t["name"] == "Digital Patient Experience")
    apps = c.get(f"/api/teams/{dpe['id']}/apps", headers=headers).json()
    psp = next(a for a in apps if a["number"] == "CI-10428")
    mic = next(a for a in apps if a["number"] == "CI-10831")

    step = {"n": 0}

    async def fake_cfg_stream(model_ref, messages, tools=None):
        step["n"] += 1
        if step["n"] == 1:
            yield {
                "type": "tool_calls",
                "calls": [
                    {
                        "id": "db_1",
                        "type": "function",
                        "function": {
                            "name": "add_db_connection",
                            "arguments": json.dumps({
                                "environment": "Production",
                                "name": "Payments Oracle DB",
                                "db_type": "oracle",
                                "host": "ora-pay.pfizer.internal",
                                "port": "1521",
                                "database": "PAYPDB1",
                                "username": "PAY_RO",
                                "password": "Oracle-Inline-Secret-77",
                            }),
                        },
                    },
                    {
                        "id": "py_1",
                        "type": "function",
                        "function": {
                            "name": "create_python_connector",
                            "arguments": json.dumps({
                                "name": "Copilot Queue Depth Probe",
                                "category": "messaging",
                                "scope": "global",
                                "description": "Checks RabbitMQ / Kafka lag",
                                "config_schema": [{"key": "broker", "label": "Broker Host"}],
                                "secret_keys": ["token"],
                                "code": "def test_connection(config, secrets):\n    return {'ok': True, 'broker': config.get('broker')}\n",
                                "attach_to_environment": "Production",
                                "instance_config": {"broker": "kafka.pfizer.internal:9092"},
                            }),
                        },
                    },
                ],
            }
            yield {"type": "finish", "reason": "tool_calls", "usage": None}
        else:
            yield {"type": "token", "text": "Added Payments Oracle DB (password encrypted in Vault) and Copilot Queue Depth Probe."}
            yield {"type": "finish", "reason": "stop", "usage": None}

    monkeypatch.setattr(reg, "stream_chat", fake_cfg_stream)

    resp = c.post(
        f"/api/apps/{psp['id']}/config-copilot",
        json={"prompt": "Add Payments Oracle DB and create a reusable Queue Depth Probe connector", "environment": "Production"},
        headers=headers,
    )
    assert resp.status_code == 200
    events = _parse_sse(resp.text)
    assert any(n == "vault_updated" for n, _ in events)
    assert any(n == "connectors_updated" for n, _ in events)
    assert "Oracle-Inline-Secret-77" not in resp.text  # Never echoed in SSE!

    done_app = next(d["app"] for n, d in events if n == "done")
    prod_conns = done_app["config"]["Production"]["connections"]
    ora_node = next(x for x in prod_conns if x["name"] == "Payments Oracle DB")
    assert ora_node["category"] == "database"
    assert ora_node["db_type"] == "oracle"
    assert ora_node["vault_secret_slug"]
    assert "Oracle-Inline-Secret-77" not in json.dumps(done_app)

    py_node = next(x for x in prod_conns if x["name"] == "Copilot Queue Depth Probe")
    assert py_node["category"] == "python_connector"
    reusable_slug = py_node["connector_slug"]

    # Reuse that exact Copilot-created Python connector on a second app (Medical Information Cloud)!
    step2 = {"n": 0}

    async def fake_reuse_stream(model_ref, messages, tools=None):
        step2["n"] += 1
        if step2["n"] == 1:
            yield {
                "type": "tool_calls",
                "calls": [
                    {
                        "id": "reuse_1",
                        "type": "function",
                        "function": {
                            "name": "attach_reusable_connector",
                            "arguments": json.dumps({
                                "environment": "Production",
                                "connector_slug": reusable_slug,
                                "instance_name": "MIC Queue Lag Monitor",
                                "instance_config": {"broker": "kafka-mic.pfizer.internal:9092"},
                            }),
                        },
                    }
                ],
            }
            yield {"type": "finish", "reason": "tool_calls", "usage": None}
        else:
            yield {"type": "token", "text": "Attached reusable Copilot Queue Depth Probe onto Medical Information Cloud."}
            yield {"type": "finish", "reason": "stop", "usage": None}

    monkeypatch.setattr(reg, "stream_chat", fake_reuse_stream)
    resp2 = c.post(
        f"/api/apps/{mic['id']}/config-copilot",
        json={"prompt": f"Reuse {reusable_slug} for MIC", "environment": "Production"},
        headers=headers,
    )
    assert resp2.status_code == 200
    mic_app = next(d["app"] for n, d in _parse_sse(resp2.text) if n == "done")
    assert any(x["connector_slug"] == reusable_slug for x in mic_app["config"]["Production"]["connections"])

    with Session(db_mod.engine) as s:
        assert s.exec(select(CustomConnector).where(CustomConnector.slug == reusable_slug)).first() is not None


def test_multi_team_duplicate_app_guard_env_vault_rbac_and_20_colors(client, monkeypatch: pytest.MonkeyPatch):
    c, reg = client
    maya = _login(c, "maya.chen@pfizer.com")   # Team Lead (non-admin)
    jordan = _login(c, "jordan.lee@pfizer.com")  # Platform Admin (`PFZ-OPT-ADMIN`)
    omar = _login(c, "omar.haddad@pfizer.com")  # Member of Digital Patient Experience & Global Supply Operations

    # Verify admin flag exposed cleanly on /api/auth/me
    assert c.get("/api/auth/me", headers=maya).json()["is_admin"] is False
    assert c.get("/api/auth/me", headers=jordan).json()["is_admin"] is True

    # 1. Cross-team duplicate-app guard: Member Omar gets 403; once promoted to Lead on GSO, adding CI-10428 (already on Omar's DPE team) is rejected (409)
    teams = c.get("/api/teams", headers=omar).json()
    dpe = next(t for t in teams if t["name"] == "Digital Patient Experience")
    gso = next(t for t in teams if t["name"] == "Global Supply Operations")
    psp = next(a for a in c.get(f"/api/teams/{dpe['id']}/apps", headers=omar).json() if a["number"] == "CI-10428")

    # Member Omar cannot onboard apps
    assert c.post(f"/api/teams/{gso['id']}/apps", json={"ci_sys_id": psp["ci_sys_id"]}, headers=omar).status_code == 403

    # Admin promotes Omar to Lead on Global Supply Operations -> now cross-team duplicate guard (409) fires
    omar_row = next(m for m in gso["members"] if m["email"] == "omar.haddad@pfizer.com")
    assert c.patch(f"/api/teams/{gso['id']}/members/{omar_row['id']}", json={"role": "lead"}, headers=jordan).status_code == 200
    dup_resp = c.post(f"/api/teams/{gso['id']}/apps", json={"ci_sys_id": psp["ci_sys_id"]}, headers=omar)
    assert dup_resp.status_code == 409
    assert "already onboarded in another team you belong to" in dup_resp.json()["detail"].lower()

    # 2. 20 reserved unique environment colors + newly onboarded app starts with environments=[]
    palette = c.get("/api/environments/palette", headers=maya).json()
    assert len(palette) == 20
    assert len({p["hex"].lower() for p in palette}) == 20

    # Lead Maya requests Lab Data Exchange -> Admin approves so Maya can configure environments
    new_app = c.post(f"/api/teams/{dpe['id']}/apps", json={"ci_sys_id": "ci-lab"}, headers=maya)
    assert new_app.status_code == 201
    new_app_data = new_app.json()
    assert new_app_data["approval_status"] == "pending"
    assert new_app_data["environments"] == []
    assert new_app_data["config"]["environments"] == []

    pending_reqs = c.get("/api/approvals?status=pending", headers=jordan).json()["items"]
    lab_req = next(r for r in pending_reqs if r["request_type"] == "app_onboard" and r["team_app_id"] == new_app_data["id"])
    assert c.post(f"/api/approvals/{lab_req['id']}/decision", json={"decision": "approve"}, headers=jordan).status_code == 200

    # Duplicate environment color on PATCH must fail with 400
    bad_colors = c.patch(
        f"/api/apps/{new_app_data['id']}",
        json={
            "config": {
                "environments": [
                    {"id": "e1", "name": "Prod", "color": "#0000c9"},
                    {"id": "e2", "name": "QA", "color": "#0000c9"},
                ],
                "Prod": {"assignment_group": "Lab Ops", "service": "Lab", "offering": "", "dynatrace_entity": ""},
                "QA": {"assignment_group": "Lab QA", "service": "Lab", "offering": "", "dynatrace_entity": ""},
            }
        },
        headers=maya,
    )
    assert bad_colors.status_code == 400
    assert "unique color" in bad_colors.json()["detail"].lower()

    # Unique colors succeed
    good_colors = c.patch(
        f"/api/apps/{new_app_data['id']}",
        json={
            "config": {
                "environments": [
                    {"id": "e1", "name": "Prod", "color": "#0000c9"},
                    {"id": "e2", "name": "QA", "color": "#059669"},
                ],
                "enabled_agents": ["prime", "data-analyst"],
                "Prod": {"assignment_group": "Lab Ops", "service": "Lab", "offering": "", "dynatrace_entity": ""},
                "QA": {"assignment_group": "Lab QA", "service": "Lab", "offering": "", "dynatrace_entity": ""},
            }
        },
        headers=maya,
    )
    assert good_colors.status_code == 200
    assert len(good_colors.json()["environments"]) == 2

    # 3. Vault RBAC: Global is Admin-only; User scope is strictly private; Vault is env-specific!
    non_admin_global = c.post(
        "/api/vault",
        json={"name": "Lead Global Attempt", "value": "nope-123", "scope": "global"},
        headers=maya,
    )
    assert non_admin_global.status_code == 403

    admin_global = c.post(
        "/api/vault",
        json={"name": "Org Global Token", "value": "org-global-9999", "scope": "global"},
        headers=jordan,
    )
    assert admin_global.status_code == 201
    global_id = admin_global.json()["id"]

    # Non-admin cannot rotate or delete a Global secret
    assert c.patch(f"/api/vault/{global_id}", json={"value": "hack"}, headers=maya).status_code == 403
    assert c.delete(f"/api/vault/{global_id}", headers=maya).status_code == 403

    # User-scoped private secret visible only to Maya, never to Jordan
    maya_priv = c.post(
        "/api/vault",
        json={"name": "Maya Private Pat", "value": "pat-maya-7777", "scope": "user", "scope_env": "Prod"},
        headers=maya,
    )
    assert maya_priv.status_code == 201
    maya_slug = maya_priv.json()["slug"]
    assert any(s["slug"] == maya_slug for s in c.get(f"/api/vault?team_id={dpe['id']}&app_id={new_app_data['id']}&env=Prod", headers=maya).json())
    assert not any(s["slug"] == maya_slug for s in c.get(f"/api/vault?team_id={dpe['id']}&app_id={new_app_data['id']}&env=Prod", headers=jordan).json())

    # Env-specific Vault isolation: QA secret should NOT appear when listing Prod secrets
    qa_sec = c.post(
        "/api/vault",
        json={
            "name": "Lab QA DB Pass",
            "value": "qa-db-pass-4321",
            "scope": "app",
            "scope_team_id": dpe["id"],
            "scope_app_id": new_app_data["id"],
            "scope_env": "QA",
        },
        headers=maya,
    )
    assert qa_sec.status_code == 201
    qa_slug = qa_sec.json()["slug"]
    assert any(s["slug"] == qa_slug for s in c.get(f"/api/vault?team_id={dpe['id']}&app_id={new_app_data['id']}&env=QA", headers=maya).json())
    assert not any(s["slug"] == qa_slug for s in c.get(f"/api/vault?team_id={dpe['id']}&app_id={new_app_data['id']}&env=Prod", headers=maya).json())

    # 4. Config Copilot creates a UAT environment, adds a NAS connector, and activates agents
    step = {"n": 0}

    async def fake_studio_stream(model_ref, messages, tools=None):
        step["n"] += 1
        if step["n"] == 1:
            yield {
                "type": "tool_calls",
                "calls": [
                    {
                        "id": "st_1",
                        "type": "function",
                        "function": {
                            "name": "create_environment",
                            "arguments": json.dumps({"name": "UAT"}),
                        },
                    },
                    {
                        "id": "st_2",
                        "type": "function",
                        "function": {
                            "name": "add_nas_connection",
                            "arguments": json.dumps({
                                "environment": "UAT",
                                "name": "Lab UAT Exports NAS",
                                "protocol": "SMB",
                                "host": "nas-uat.pfizer.internal",
                                "mount_path": "/exports/uat",
                                "password": "uat-nas-secret-55",
                            }),
                        },
                    },
                    {
                        "id": "st_3",
                        "type": "function",
                        "function": {
                            "name": "configure_app_agents",
                            "arguments": json.dumps({
                                "add_agents": ["analyzer"],
                            }),
                        },
                    },
                ],
            }
            yield {"type": "finish", "reason": "tool_calls", "usage": None}
        else:
            yield {"type": "token", "text": "Created UAT with unique color, wired Lab UAT Exports NAS, and activated Log Analyzer."}
            yield {"type": "finish", "reason": "stop", "usage": None}

    monkeypatch.setattr(reg, "stream_chat", fake_studio_stream)
    cop_resp = c.post(
        f"/api/apps/{new_app_data['id']}/config-copilot",
        json={"prompt": "Create UAT env, add SMB NAS share, and enable log-analyzer", "environment": "Prod"},
        headers=maya,
    )
    assert cop_resp.status_code == 200
    done_app = next(d["app"] for n, d in _parse_sse(cop_resp.text) if n == "done")
    assert any(e["name"] == "UAT" for e in done_app["environments"])
    assert len({e["color"].lower() for e in done_app["environments"]}) == len(done_app["environments"])
    uat_conns = done_app["config"]["UAT"]["connections"]
    assert any(x["category"] == "nas" and x["name"] == "Lab UAT Exports NAS" and x["vault_secret_slug"] for x in uat_conns)
    assert "uat-nas-secret-55" not in json.dumps(done_app)
    assert "analyzer" in done_app["config"]["enabled_agents"]


def test_user_management_admin_dashboard_site_manager_approvals_and_app_manager_delegation(client):
    c, _ = client
    admin = _login(c, "jordan.lee@pfizer.com")      # Admin Super User
    lead_maya = _login(c, "maya.chen@pfizer.com")   # Team Lead (Digital Patient Experience)
    priya = _login(c, "priya.shah@pfizer.com")      # Will be promoted to Site Manager by Admin
    alex = _login(c, "alex.kim@pfizer.com")         # Normal Member on Digital Patient Experience
    grace = _login(c, "grace.liu@pfizer.com")       # Normal Member on Global Supply Ops

    # 1. Zero job-title tags returned on /api/auth/users or /api/auth/me
    roster = c.get("/api/auth/users").json()
    assert all(u["title"] == "" for u in roster)
    assert c.get("/api/auth/me", headers=admin).json()["is_admin"] is True

    # 2. Admin Control Center endpoints locked to Admins (non-Admin -> 403)
    assert c.get("/api/admin/overview", headers=lead_maya).status_code == 403
    assert c.get("/api/admin/users", headers=alex).status_code == 403
    assert c.patch("/api/admin/features", json={"flags": {"browser_use": False}}, headers=alex).status_code == 403
    assert c.get("/api/approvals", headers=alex).status_code == 403

    # Admin reads overview + toggles feature flags + enables/disables individual model
    ov = c.get("/api/admin/overview", headers=admin)
    assert ov.status_code == 200
    assert ov.json()["admin_count"] >= 1
    feat_upd = c.patch("/api/admin/features", json={"flags": {"browser_use": False}}, headers=admin)
    assert feat_upd.status_code == 200
    assert next(f for f in feat_upd.json() if f["key"] == "browser_use")["enabled"] is False
    # Re-enable
    c.patch("/api/admin/features", json={"flags": {"browser_use": True}}, headers=admin)

    # Admin cannot remove the last Admin flag from themselves (400)
    admin_users = c.get("/api/admin/users", headers=admin).json()
    jordan_row = next(u for u in admin_users if u["email"] == "jordan.lee@pfizer.com")
    assert c.patch(f"/api/admin/users/{jordan_row['id']}/roles", json={"is_admin": False}, headers=admin).status_code == 400

    # 3. Admin promotes Priya Shah to Site Manager -> Priya can now access Approvals Queue (still not Admin!)
    priya_row = next(u for u in admin_users if u["email"] == "priya.shah@pfizer.com")
    promo = c.patch(f"/api/admin/users/{priya_row['id']}/roles", json={"is_site_manager": True}, headers=admin)
    assert promo.status_code == 200
    assert promo.json()["is_site_manager"] is True
    assert c.get("/api/auth/me", headers=priya).json()["is_site_manager"] is True
    assert c.get("/api/admin/overview", headers=priya).status_code == 403  # Site Manager != Admin
    assert c.get("/api/approvals", headers=priya).status_code == 200       # Site Manager CAN approve!

    # 4. Self-service SSO user (Grace) requests Create Team -> Pending -> Site Manager approves -> Grace is Lead!
    new_team_resp = c.post("/api/teams", json={"name": "BioTech Reliability", "description": "BioTech ops"}, headers=grace)
    assert new_team_resp.status_code == 201
    bio_team = new_team_resp.json()
    assert bio_team["approval_status"] == "pending"
    assert bio_team["can_onboard_app"] is False

    # Grace cannot onboard an app while team is pending
    assert c.post(f"/api/teams/{bio_team['id']}/apps", json={"ci_sys_id": "ci-lab"}, headers=grace).status_code == 403

    # Site Manager Priya approves BioTech Reliability
    queue = c.get("/api/approvals?status=pending", headers=priya).json()["items"]
    t_req = next(r for r in queue if r["request_type"] == "team_create" and r["team_id"] == bio_team["id"])
    assert c.post(f"/api/approvals/{t_req['id']}/decision", json={"decision": "approve", "note": "Looks great"}, headers=priya).status_code == 200

    # Now Grace is approved Lead and CAN request App Onboarding!
    bio_after = next(t for t in c.get("/api/teams", headers=grace).json() if t["id"] == bio_team["id"])
    assert bio_after["my_role"] == "lead"
    assert bio_after["can_onboard_app"] is True

    # 5. Another user (Alex) requests to Join BioTech Reliability -> Pending -> Site Manager approves -> Alex is Member!
    join_resp = c.post(f"/api/teams/{bio_team['id']}/join", headers=alex)
    assert join_resp.status_code == 200
    assert join_resp.json()["my_approval_status"] == "pending"
    queue2 = c.get("/api/approvals?status=pending", headers=priya).json()["items"]
    j_req = next(r for r in queue2 if r["request_type"] == "team_join" and r["team_id"] == bio_team["id"])
    assert c.post(f"/api/approvals/{j_req['id']}/decision", json={"decision": "approve"}, headers=priya).status_code == 200

    # 6. Lead Grace requests App Onboarding (CI-11204 Lab Data Exchange) -> Pending (Configure & Command Center locked) -> Site Manager approves
    app_req_resp = c.post(f"/api/teams/{bio_team['id']}/apps", json={"ci_sys_id": "ci-lab"}, headers=grace)
    assert app_req_resp.status_code == 201
    lab_app = app_req_resp.json()
    assert lab_app["approval_status"] == "pending"
    assert lab_app["can_configure"] is False
    assert lab_app["can_access_workspace"] is False
    assert c.patch(f"/api/apps/{lab_app['id']}", json={"runbook": "blocked"}, headers=grace).status_code == 403
    assert c.get(f"/api/apps/{lab_app['id']}/workspace", headers=alex).status_code == 403

    queue3 = c.get("/api/approvals?status=pending", headers=priya).json()["items"]
    a_req = next(r for r in queue3 if r["request_type"] == "app_onboard" and r["team_app_id"] == lab_app["id"])
    assert c.post(f"/api/approvals/{a_req['id']}/decision", json={"decision": "approve"}, headers=priya).status_code == 200

    # 7. Per-App App Manager Delegation:
    #    - Member Alex CANNOT onboard apps (403) and CANNOT configure Lab Data Exchange initially (403), but CAN open Command Center (200)
    assert c.post(f"/api/teams/{bio_team['id']}/apps", json={"ci_sys_id": "ci-cth"}, headers=alex).status_code == 403
    assert c.get(f"/api/apps/{lab_app['id']}/workspace", headers=alex).status_code == 200
    assert c.patch(f"/api/apps/{lab_app['id']}", json={"runbook": "nope"}, headers=alex).status_code == 403

    #    - Lead Grace delegates App Manager to Member Alex specifically on Lab Data Exchange
    alex_id = next(u["id"] for u in admin_users if u["email"] == "alex.kim@pfizer.com")
    del_resp = c.post(f"/api/apps/{lab_app['id']}/managers", json={"user_id": alex_id}, headers=grace)
    assert del_resp.status_code == 201
    assert any(m["user_id"] == alex_id for m in del_resp.json()["app_managers"])

    #    - Now Member Alex CAN configure Lab Data Exchange (200), while still CANNOT configure Patient Services Portal on DPE (403)!
    assert c.patch(f"/api/apps/{lab_app['id']}", json={"runbook": "# Delegated App Manager Edit"}, headers=alex).status_code == 200
    dpe = next(t for t in c.get("/api/teams", headers=alex).json() if t["name"] == "Digital Patient Experience")
    psp = next(a for a in c.get(f"/api/teams/{dpe['id']}/apps", headers=alex).json() if a["number"] == "CI-10428")
    assert psp["can_configure"] is False
    assert c.patch(f"/api/apps/{psp['id']}", json={"runbook": "still blocked"}, headers=alex).status_code == 403

    #    - Lead Grace revokes App Manager from Alex -> Alex is blocked (403) again!
    rev = c.delete(f"/api/apps/{lab_app['id']}/managers/{alex_id}", headers=grace)
    assert rev.status_code == 200
    assert c.patch(f"/api/apps/{lab_app['id']}", json={"runbook": "revoked"}, headers=alex).status_code == 403

    # 8. Admin enables/disables an individual model and verifies it disappears from available_models
    prov_before = c.get("/api/providers", headers=admin).json()
    ollama = next(p for p in prov_before["providers"] if p["id"] == "ollama")
    if ollama["models"]:
        target_mid = ollama["models"][0]["id"]
        toggled_models = [
            {**m, "enabled": (False if m["id"] == target_mid else m.get("enabled", True))}
            for m in ollama["models"]
        ]
        upd = c.put("/api/providers/ollama", json={"models": toggled_models}, headers=admin)
        assert upd.status_code == 200
        assert not any(m["id"] == target_mid and m["provider_id"] == "ollama" for m in upd.json()["available_models"])


def test_first_comer_guardrails_global_guide_xlsx_sandbox_and_playwright_html(client):
    import asyncio
    import io
    import openpyxl
    from sqlmodel import select
    from app.harness.browser_engine import BrowserError, get_browser_engine
    from app.harness.file_store import extract_xlsx_summary
    from app.harness.tools import ToolContext, execute_tool, schemas_for_mode
    from app.models import User

    c, _ = client
    sam = _login(c, "sam.taylor@pfizer.com")       # First-Time / Unassigned SSO User (0 approved teams)
    admin = _login(c, "jordan.lee@pfizer.com")     # Admin Super User

    # 1. /api/auth/me flags Sam as unassigned (has_approved_team=False) and Jordan as approved (True)
    sam_me = c.get("/api/auth/me", headers=sam).json()
    assert sam_me["has_approved_team"] is False
    assert sam_me["is_admin"] is False
    assert c.get("/api/auth/me", headers=admin).json()["has_approved_team"] is True

    # 2. Team directory redacts private members, leads, CN groups, and app counts for unassigned outsiders
    sam_teams = c.get("/api/teams", headers=sam).json()
    dpe_sam = next(t for t in sam_teams if t["name"] == "Digital Patient Experience")
    assert dpe_sam["members"] == []
    assert dpe_sam["leads"] == []
    assert dpe_sam["lead_cn_group"] == ""
    assert dpe_sam["app_count"] == 0

    # 3. Both Admin-editable Global Skills are seeded: `optimus-platform-guide` & `interactive-html-dashboard`
    skills = c.get("/api/skills", headers=sam).json()
    slugs = {s["slug"] for s in skills}
    assert "optimus-platform-guide" in slugs
    assert "interactive-html-dashboard" in slugs
    guide = next(s for s in skills if s["slug"] == "optimus-platform-guide")
    assert guide["scope"] == "global"
    assert "references/contacts-and-escalation.md" in guide["file_paths"]
    # First-Comer cannot edit Global skills (403); Admin CAN edit them (200)
    assert c.put(
        f"/api/skills/{guide['id']}/file",
        json={"path": "references/contacts-and-escalation.md", "content": "# Hacked"},
        headers=sam,
    ).status_code == 403
    assert c.put(
        f"/api/skills/{guide['id']}/file",
        json={"path": "references/contacts-and-escalation.md", "content": "# Contacts\n- Admin: jordan.lee@pfizer.com\n"},
        headers=admin,
    ).status_code == 200

    # 4. Day-0 Feature Controls exist in /api/features
    feats = {f["key"]: f["enabled"] for f in c.get("/api/features", headers=sam).json()}
    assert feats["first_comer_dashboard_studio"] is True
    assert feats["first_comer_code_sandbox"] is True

    # 5. Tool Schema & Runtime Guardrails for First-Comers
    fc_tools = {t["function"]["name"] for t in schemas_for_mode("Agent", has_app=False, is_first_comer=True)}
    for forbidden in (
        "get_incident",
        "list_incidents",
        "get_change",
        "search_cmdb",
        "query_dynatrace_dql",
        "search_dynatrace_logs",
        "inspect_database_schema",
        "run_readonly_sql_query",
        "run_shell_command",
        "delegate_to_agent",
        "config_onboard_app",
        "config_offboard_app",
        "get_team_directory",
    ):
        assert forbidden not in fc_tools
    assert {"list_joinable_teams", "config_request_join_team", "config_onboard_team", "get_my_onboarding_status", "write_session_file", "generate_html_dashboard", "update_html_dashboard", "run_python_script", "browser_open"}.issubset(fc_tools)

    # Create a Home conversation for Sam
    conv = c.post("/api/conversations", json={"title": "Day-0 Sandbox Test"}, headers=sam).json()

    # Upload a real .xlsx workbook and verify extraction + isolated Python sandbox processing
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "SLA_Metrics"
    ws.append(["Region", "Availability", "MTTR_Mins"])
    ws.append(["North America", 99.95, 14])
    ws.append(["Europe", 99.91, 21])
    buf = io.BytesIO()
    wb.save(buf)
    xlsx_bytes = buf.getvalue()
    assert "SLA_Metrics" in extract_xlsx_summary(xlsx_bytes)
    assert "North America" in extract_xlsx_summary(xlsx_bytes)

    up = c.post(
        f"/api/conversations/{conv['id']}/attachments",
        files=[("files", ("metrics.xlsx", xlsx_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))],
        headers=sam,
    )
    assert up.status_code == 201

    with Session(db_mod.engine) as s:
        sam_user = s.exec(select(User).where(User.email == "sam.taylor@pfizer.com")).first()
        assert sam_user is not None
        fc_ctx = ToolContext(user=sam_user, team=None, app=None, conversation_id=conv["id"], is_first_comer=True)

        # Hard runtime block on operational tools
        blocked_inc, _ = asyncio.run(execute_tool(s, fc_ctx, "get_incident", {"number": "INC0012948"}))
        assert "restricted" in blocked_inc["error"].lower()
        blocked_sh, _ = asyncio.run(execute_tool(s, fc_ctx, "run_shell_command", {"command": "ls"}))
        assert "restricted" in blocked_sh["error"].lower()

        # Safe onboarding tools work without exposing member emails
        jt, _ = asyncio.run(execute_tool(s, fc_ctx, "list_joinable_teams", {}))
        assert jt["count"] >= 3
        assert "@pfizer.com" not in json.dumps(jt)

        join_res, _ = asyncio.run(execute_tool(s, fc_ctx, "config_request_join_team", {"team_name": "Digital Patient Experience"}))
        assert join_res["status"] == "join_pending_approval"

        st_res, _ = asyncio.run(execute_tool(s, fc_ctx, "get_my_onboarding_status", {}))
        assert st_res["count"] >= 1
        assert st_res["requests"][0]["request_type"] == "team_join"

        # Isolated Python sandbox: blocks subprocess/socket/path traversal, allows openpyxl inside conv_dir
        bad_py, _ = asyncio.run(execute_tool(s, fc_ctx, "run_python_script", {"code": "import socket\nprint('bad')"}))
        assert "blocked" in bad_py["error"].lower()

        good_py, _ = asyncio.run(
            execute_tool(
                s,
                fc_ctx,
                "run_python_script",
                {
                    "code": (
                        "import openpyxl\n"
                        "wb = openpyxl.load_workbook('metrics.xlsx', data_only=True)\n"
                        "ws = wb['SLA_Metrics']\n"
                        "rows = list(ws.iter_rows(min_row=2, values_only=True))\n"
                        "avg_mttr = sum(r[2] for r in rows) / len(rows)\n"
                        "print(f'AVG_MTTR={avg_mttr:.1f}')\n"
                    )
                },
            )
        )
        assert good_py["exit_code"] == 0
        assert "AVG_MTTR=17.5" in good_py["stdout"]

        # Write a single-file HTML dashboard -> emits `html_preview` artifact
        html_doc = (
            "<!doctype html><html><head><title>SLA Dashboard</title>"
            "<style>body{font-family:sans-serif;padding:24px}.kpi{font-size:28px;color:#0000c9}</style></head>"
            "<body><h1>Quarterly SLA</h1><div class='kpi' id='val'>99.93%</div>"
            "<button id='btn' onclick=\"document.getElementById('val').textContent='99.95%'\">Filter NA</button>"
            "</body></html>"
        )
        w_res, w_art = asyncio.run(
            execute_tool(s, fc_ctx, "write_session_file", {"filename": "dashboard.html", "content": html_doc, "description": "Animated SLA dashboard"})
        )
        assert w_res["status"] == "file_written"
        assert w_art is not None and w_art["kind"] == "html_preview"

        # Generate a complete single-file animated HTML dashboard directly from metrics.xlsx
        g_res, g_art = asyncio.run(
            execute_tool(
                s,
                fc_ctx,
                "generate_html_dashboard",
                {"source_file": "metrics.xlsx", "filename": "xlsx-dashboard.html", "title": "SLA Excel Dashboard"},
            )
        )
        assert g_res["status"] == "dashboard_generated"
        assert g_art is not None and g_art["kind"] == "html_preview"
        assert g_res["metadata"]["charts"] == ["bar", "donut"]
        assert g_res["metadata"]["table_filters"] is False

        # Iteratively update the existing dashboard in place: add line graph + table filters + dark theme
        u_res, u_art = asyncio.run(
            execute_tool(
                s,
                fc_ctx,
                "update_html_dashboard",
                {
                    "filename": "xlsx-dashboard.html",
                    "add_charts": ["line"],
                    "table_filters": True,
                    "theme": "dark",
                    "add_insights": ["MTTR lowest in North America"],
                },
            )
        )
        assert u_res["status"] == "dashboard_updated"
        assert u_art is not None and u_art["kind"] == "html_preview"
        assert "line" in u_res["metadata"]["charts"]
        assert "bar" in u_res["metadata"]["charts"]
        assert u_res["metadata"]["table_filters"] is True
        assert u_res["metadata"]["theme"] == "dark"
        from app.harness.file_store import read_text_file

        updated_html = read_text_file(conv["id"], "xlsx-dashboard.html")
        assert '"line"' in updated_html
        assert '"tableFilters": true' in updated_html
        assert "tbl-filter-row" in updated_html
        assert 'data-theme="dark"' in updated_html and "#070b18" in updated_html
        assert "MTTR lowest in North America" in updated_html

        # Local-only lock: external & intranet URLs are HARD-BLOCKED for First-Comers!
        ext_res, _ = asyncio.run(execute_tool(s, fc_ctx, "browser_open", {"url": "https://example.com"}))
        assert "restricted" in ext_res["error"].lower()
        intranet_res, _ = asyncio.run(execute_tool(s, fc_ctx, "browser_open", {"url": "http://127.0.0.1:8008/api/health"}))
        assert "restricted" in intranet_res["error"].lower()

        # Local visual verification of both `dashboard.html` and the updated `xlsx-dashboard.html` works with 0 console errors!
        async def _verify_both():
            try:
                r1, a1 = await execute_tool(s, fc_ctx, "browser_open", {"url": "dashboard.html"})
                r2, a2 = await execute_tool(s, fc_ctx, "browser_open", {"url": "xlsx-dashboard.html"})
                return r1, a1, r2, a2
            finally:
                await get_browser_engine().close(conv["id"])

        b_res, b_art, b2_res, b2_art = asyncio.run(_verify_both())
        assert b_res.get("verified_ok") is True
        assert b_res.get("local_file") == "dashboard.html"
        assert b_res.get("console_errors") == []
        assert "99.93%" in b_res.get("visible_text_excerpt", "")
        assert b_art is not None and b_art["kind"] == "browser_frame"

        assert b2_res.get("verified_ok") is True
        assert b2_res.get("local_file") == "xlsx-dashboard.html"
        assert b2_res.get("console_errors") == []
        assert "Trend (Line Graph)" in b2_res.get("visible_text_excerpt", "")
        assert b2_art is not None and b2_art["kind"] == "browser_frame"


def test_pdf_infographic_dashboard_escaped_csv_and_admin_model_routing(client):
    import asyncio
    from pathlib import Path
    from sqlmodel import select
    from app.harness.file_store import read_text_file
    from app.harness.model_routing import resolve_task_model
    from app.harness.tools import ToolContext, execute_tool
    from app.models import User

    c, _ = client
    admin = _login(c, "jordan.lee@pfizer.com")
    sam = _login(c, "sam.taylor@pfizer.com")

    # 1. Admin Model Routing API: non-admin rejected (403), Admin can read & save capability routes
    assert c.get("/api/admin/model-routing", headers=sam).status_code == 403
    r_init = c.get("/api/admin/model-routing", headers=admin)
    assert r_init.status_code == 200
    slot_keys = {s["key"] for s in r_init.json()["slots"]}
    assert {"pdf_model", "dashboard_model", "vision_model", "code_model"}.issubset(slot_keys)

    r_upd = c.patch(
        "/api/admin/model-routing",
        json={
            "routes": {
                "pdf_model": "gemini/gemini-2.5-pro",
                "dashboard_model": "pfizer-mule/claude-sonnet-4-5",
                "vision_model": "ollama/gemma3:4b",
                "code_model": "ollama/qwen2.5-coder:7b",
            }
        },
        headers=admin,
    )
    assert r_upd.status_code == 200
    assert r_upd.json()["routes"]["pdf_model"] == "gemini/gemini-2.5-pro"

    with Session(db_mod.engine) as s:
        # When gemini provider is enabled, PDF attachment routes to gemini/gemini-2.5-pro
        m_pdf, slot_pdf = resolve_task_model(
            s,
            agent_default_model="",
            requested_model="ollama/qwen3:8b",
            fallback_default="ollama/qwen3:8b",
            prompt_text="Create infographic dashboard",
            attachments=[{"filename": "Site_Summary_Report.pdf", "mime_type": "application/pdf"}],
            enabled_provider_ids={"ollama", "gemini"},
        )
        assert m_pdf == "gemini/gemini-2.5-pro"
        assert slot_pdf == "pdf_model"

        # When gemini provider is disabled, gracefully falls back to default (never breaks!)
        m_fb, slot_fb = resolve_task_model(
            s,
            agent_default_model="",
            requested_model="ollama/qwen3:8b",
            fallback_default="ollama/qwen3:8b",
            prompt_text="Summarize this PDF",
            attachments=[{"filename": "Site_Summary_Report.pdf", "mime_type": "application/pdf"}],
            enabled_provider_ids={"ollama"},
        )
        assert m_fb == "ollama/qwen3:8b"
        assert slot_fb == "default"

        # Code/SQL prompt routes to ollama/qwen2.5-coder:7b when ollama is enabled
        m_code, slot_code = resolve_task_model(
            s,
            agent_default_model="",
            requested_model="ollama/qwen3:8b",
            fallback_default="ollama/qwen3:8b",
            prompt_text="Write a PostgreSQL CTE window function SQL query",
            attachments=[],
            enabled_provider_ids={"ollama"},
        )
        assert m_code == "ollama/qwen2.5-coder:7b"
        assert slot_code == "code_model"

    # 2. Double-escaped `\n` CSV recovery in write_session_file + generate_html_dashboard
    conv = c.post("/api/conversations", json={"title": "PDF Infographic Test"}, headers=sam).json()
    with Session(db_mod.engine) as s:
        sam_user = s.exec(select(User).where(User.email == "sam.taylor@pfizer.com")).first()
        assert sam_user is not None
        fc_ctx = ToolContext(user=sam_user, team=None, app=None, conversation_id=conv["id"], is_first_comer=True)

        esc_csv = r'Region,Availability_Pct,MTTR_Mins\nNorth America,99.95,14\nEurope,99.91,21\nAPAC,99.97,11'
        w_csv, _ = asyncio.run(
            execute_tool(s, fc_ctx, "write_session_file", {"filename": "escaped.csv", "content": esc_csv})
        )
        assert w_csv["status"] == "file_written"
        assert "\n" in read_text_file(conv["id"], "escaped.csv")

        g_csv, g_csv_art = asyncio.run(
            execute_tool(s, fc_ctx, "generate_html_dashboard", {"source_file": "escaped.csv", "filename": "esc-dash.html"})
        )
        assert g_csv["status"] == "dashboard_generated"
        assert g_csv["metadata"]["row_count"] == 3
        assert g_csv_art is not None and g_csv_art["kind"] == "html_preview"

        # 3. Native PDF Infographic Dashboard generation (if real sample PDF exists, or synthetic minimal PDF)
        real_pdf = Path(__file__).resolve().parents[1] / "workspace_files" / "conv_55" / "Site_Summary_Report.pdf"
        if real_pdf.exists():
            pdf_bytes = real_pdf.read_bytes()
        else:
            # Minimal valid 1-page PDF with text content
            stream = b"BT /F1 12 Tf 50 700 Td (Study Code: B0000000) Tj 0 -20 Td (Kit Status Discrete Bulk Total) Tj 0 -20 Td (AVAILABLE 12 4 16) Tj 0 -20 Td (DISPENSED 8 2 10) Tj ET"
            pdf_bytes = (
                b"%PDF-1.4\n"
                b"1 0 obj<< /Type /Catalog /Pages 2 0 R >>endobj\n"
                b"2 0 obj<< /Type /Pages /Kids [3 0 R] /Count 1 >>endobj\n"
                b"3 0 obj<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>endobj\n"
                + f"4 0 obj<< /Length {len(stream)} >>stream\n".encode()
                + stream
                + b"\nendstream endobj\n"
                b"5 0 obj<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>endobj\n"
                b"xref\n0 6\n0000000000 65535 f \n0000000009 00000 n \n0000000058 00000 n \n0000000115 00000 n \n0000000241 00000 n \n0000000400 00000 n \n"
                b"trailer<< /Size 6 /Root 1 0 R >>\nstartxref\n460\n%%EOF"
            )

        up = c.post(
            f"/api/conversations/{conv['id']}/attachments",
            files=[("files", ("Site_Summary_Report.pdf", pdf_bytes, "application/pdf"))],
            headers=sam,
        )
        assert up.status_code == 201

        g_pdf, g_pdf_art = asyncio.run(
            execute_tool(
                s,
                fc_ctx,
                "generate_html_dashboard",
                {"source_file": "Site_Summary_Report.pdf", "filename": "pdf-infographic.html", "style": "infographic"},
            )
        )
        assert g_pdf["status"] == "dashboard_generated"
        assert g_pdf["metadata"]["style"] == "infographic"
        assert g_pdf["metadata"]["row_count"] >= 2
        assert g_pdf_art is not None and g_pdf_art["kind"] == "html_preview"
        pdf_html = read_text_file(conv["id"], "pdf-infographic.html")
        assert "is-infographic" in pdf_html
        assert "OPTIMUS ANIMATED INFOGRAPHIC STUDIO" in pdf_html
        assert "B0000000" in pdf_html


def test_session_memory_todo_unique_folders_and_48h_cleanup(client, tmp_path: Path):
    import asyncio
    import os
    import time
    from sqlmodel import select
    from app.harness.copilot_sdk_runtime import _looks_like_premature_giveup
    from app.harness.file_store import conv_dir, read_text_file
    from app.harness.session_cleanup import cleanup_expired_session_folders
    from app.harness.tools import ToolContext, execute_tool
    from app.models import User

    c, _ = client
    admin = _login(c, "jordan.lee@pfizer.com")
    maya = _login(c, "maya.chen@pfizer.com")

    # 1. Creating a conversation allocates a unique per-user temporary server folder (`u{uid}_s{cid}_{token}`)
    conv = c.post("/api/conversations", json={"title": "Apple Watch Price Search"}, headers=maya).json()
    folder_name = conv["workspace_folder"]
    assert folder_name.startswith(f"u") and f"_s{conv['id']}_" in folder_name
    assert conv_dir(conv["id"]).name == folder_name

    # 2. Session memory tools: init_task_plan -> TODO.md & context.md, update_todo_step -> marks [x] & logs evidence
    with Session(db_mod.engine) as s:
        maya_user = s.exec(select(User).where(User.email == "maya.chen@pfizer.com")).first()
        assert maya_user is not None
        ctx = ToolContext(user=maya_user, team=None, app=None, conversation_id=conv["id"], is_first_comer=False)

        plan_res, _ = asyncio.run(
            execute_tool(
                s,
                ctx,
                "init_task_plan",
                {
                    "goal": "Find the cheapest Apple Watch with exact price and URL",
                    "steps": [
                        "Open Apple Store accessories page and inspect links",
                        "Navigate to Apple Watch lineup and extract all live model prices",
                        "Compare prices and identify the cheapest watch",
                    ],
                    "success_criteria": "Exact model name, dollar price, and direct URL verified live",
                },
            )
        )
        assert plan_res["status"] == "plan_initialized"
        assert plan_res["total_steps"] == 3
        assert plan_res["remaining_steps"] == 3
        assert "- [ ] 1. Open Apple Store accessories page" in read_text_file(conv["id"], "TODO.md")
        assert "Find the cheapest Apple Watch" in read_text_file(conv["id"], "context.md")

        s1, _ = asyncio.run(
            execute_tool(
                s,
                ctx,
                "update_todo_step",
                {"step_number": 1, "status": "done", "evidence": "Found Watch store link /shop/buy-watch"},
            )
        )
        assert s1["completed"] == 1
        assert s1["remaining"] == 2
        assert s1["all_done"] is False
        assert "- [x] 1." in read_text_file(conv["id"], "TODO.md")
        assert "/shop/buy-watch" in read_text_file(conv["id"], "context.md")

        asyncio.run(
            execute_tool(
                s,
                ctx,
                "update_session_context",
                {"heading": "Live Watch Prices", "content": "Apple Watch SE: $249; Series 10: $399; Ultra 2: $799"},
            )
        )
        assert "$249" in read_text_file(conv["id"], "context.md")

        asyncio.run(execute_tool(s, ctx, "update_todo_step", {"step_number": 2, "status": "done", "evidence": "Extracted SE $249, Series $399"}))
        s3, _ = asyncio.run(execute_tool(s, ctx, "update_todo_step", {"step_number": 3, "status": "done", "evidence": "Cheapest is SE at $249"}))
        assert s3["all_done"] is True
        assert s3["remaining"] == 0

    # 3. Premature give-up detector catches lazy 1-step responses and accepts real grounded price comparisons
    lazy_reply = "The Apple Store accessories page is now open. The cheapest Apple Watch depends on current promotions, but you can check the specific product pages."
    assert _looks_like_premature_giveup(
        lazy_reply,
        [{"tool": "browser_open", "status": "ok"}],
        "go to https://www.apple.com/shop/accessories/all and find cheapest watch",
    ) is True
    good_reply = "The cheapest Apple Watch is Apple Watch SE starting at $249 (compared to Series 10 at $399 and Ultra 2 at $799)."
    assert _looks_like_premature_giveup(
        good_reply,
        [{"tool": "browser_open"}, {"tool": "browser_query"}, {"tool": "browser_open"}],
        "go to https://www.apple.com/shop/accessories/all and find cheapest watch",
    ) is False

    # 4. 48-hour session folder cleanup deletes expired (>48h) folders and preserves active (<48h) folders
    ws_test = tmp_path / "cleanup_ws"
    old_dir = ws_test / "u4_s10_deadbeef"
    fresh_dir = ws_test / "u4_s11_cafebabe"
    old_dir.mkdir(parents=True)
    fresh_dir.mkdir(parents=True)
    old_ctx = old_dir / "context.md"
    fresh_ctx = fresh_dir / "context.md"
    old_ctx.write_text("old session", encoding="utf-8")
    fresh_ctx.write_text("active session", encoding="utf-8")

    # Backdate old_dir and its file to 50 hours ago (> 48h TTL)
    old_ts = time.time() - (50 * 3600)
    os.utime(old_ctx, (old_ts, old_ts))
    os.utime(old_dir, (old_ts, old_ts))

    res = cleanup_expired_session_folders(ttl_hours=48, root=ws_test)
    assert res["removed_count"] == 1
    assert res["kept_count"] == 1
    assert "u4_s10_deadbeef" in res["removed_folders"]
    assert not old_dir.exists()
    assert fresh_dir.exists()

    # Admin cleanup status & manual trigger APIs
    assert c.get("/api/admin/session-cleanup", headers=maya).status_code == 403
    st = c.get("/api/admin/session-cleanup", headers=admin)
    assert st.status_code == 200
    assert st.json()["ttl_hours"] == 48
    run_res = c.post("/api/admin/session-cleanup/run?dry_run=true", headers=admin)
    assert run_res.status_code == 200
    assert run_res.json()["dry_run"] is True


def test_config_copilot_memory_todo_sse_and_sdk_coverage(client, tmp_path: Path):
    """Verify Config Copilot has TODO/memory tools, emits todo_update & activity SSE, and 48h cleanup covers u*_cfg* & skill_gen_*."""
    import os
    import time
    from app.harness.config_copilot import CONFIG_TOOLS
    from app.harness.session_cleanup import cleanup_expired_session_folders

    c, reg = client
    headers = _login(c, "maya.chen@pfizer.com")

    # 1. Config Copilot exposes all 4 session memory & planning tools alongside canvas tools
    tool_names = {t["function"]["name"] for t in CONFIG_TOOLS}
    assert {"init_task_plan", "update_todo_step", "update_session_context", "read_session_memory"}.issubset(tool_names)

    # 2. Streaming Config Copilot turn invokes init_task_plan -> create_environment -> update_todo_step
    #    and emits live `activity` and `todo_update` SSE events!
    step_counter = {"n": 0}

    async def fake_stream(model_ref, messages, tools=None):
        step_counter["n"] += 1
        if step_counter["n"] == 1:
            yield {
                "type": "tool_calls",
                "calls": [
                    {
                        "id": "cfg_plan_1",
                        "type": "function",
                        "function": {
                            "name": "init_task_plan",
                            "arguments": json.dumps({
                                "goal": "Create QA environment on canvas",
                                "steps": ["Create QA environment", "Record confirmation in memory"],
                            }),
                        },
                    }
                ],
            }
        elif step_counter["n"] == 2:
            yield {
                "type": "tool_calls",
                "calls": [
                    {
                        "id": "cfg_env_1",
                        "type": "function",
                        "function": {
                            "name": "create_environment",
                            "arguments": json.dumps({"name": "QA"}),
                        },
                    },
                    {
                        "id": "cfg_done_1",
                        "type": "function",
                        "function": {
                            "name": "update_todo_step",
                            "arguments": json.dumps({"step_number": 1, "status": "done", "evidence": "Created QA env"}),
                        },
                    },
                    {
                        "id": "cfg_done_2",
                        "type": "function",
                        "function": {
                            "name": "update_todo_step",
                            "arguments": json.dumps({"step_number": 2, "status": "done", "evidence": "Verified live"}),
                        },
                    },
                ],
            }
        else:
            yield {"type": "token", "text": "Created the QA environment and updated your live canvas."}

    orig = reg.stream_chat
    reg.stream_chat = fake_stream  # type: ignore[method-assign]
    try:
        r = c.post(
            "/api/apps/1/config-copilot",
            json={"prompt": "Create a QA environment", "environment": "Production"},
            headers=headers,
        )
    finally:
        reg.stream_chat = orig  # type: ignore[method-assign]

    assert r.status_code == 200
    events = _parse_sse(r.text)
    activity_events = [d for name, d in events if name == "activity"]
    todo_events = [d for name, d in events if name == "todo_update"]
    done_events = [d for name, d in events if name == "done"]

    assert len(activity_events) >= 3
    assert all("activity" in ev for ev in activity_events)
    assert len(todo_events) >= 2
    assert todo_events[-1]["todo"]["completed"] == 2
    assert todo_events[-1]["todo"]["remaining"] == 0
    assert done_events and done_events[-1]["todo"]["total"] == 2

    # 3. 48-hour session cleanup covers u*_cfg* and skill_gen_* temporary workspaces
    ws = tmp_path / "cfg_cleanup_ws"
    old_cfg = ws / "u2_cfg1_abcd1234"
    old_sk = ws / "skill_gen_sre_9988aabb"
    fresh_cfg = ws / "u2_cfg1_fresh999"
    for d in (old_cfg, old_sk, fresh_cfg):
        d.mkdir(parents=True)
        (d / "context.md").write_text("ctx", encoding="utf-8")
    old_ts = time.time() - (50 * 3600)
    for d in (old_cfg, old_sk):
        os.utime(d / "context.md", (old_ts, old_ts))
        os.utime(d, (old_ts, old_ts))

    cleaned = cleanup_expired_session_folders(ttl_hours=48, root=ws)
    assert cleaned["removed_count"] == 2
    assert cleaned["kept_count"] == 1
    assert set(cleaned["removed_folders"]) == {"u2_cfg1_abcd1234", "skill_gen_sre_9988aabb"}
    assert fresh_cfg.exists()


def test_gsap_motion_studio_skill_dark_mode_and_presentation_builder(client):
    """Verify standard GSAP Motion Studio skill, offline GSAP inlining, Light/Dark dashboard & 16:9 presentation."""
    import asyncio
    from app.harness.file_store import read_text_file, save_text_file
    from app.harness.tools import ToolContext, execute_tool
    from app.models import User
    from sqlmodel import select

    c, _ = client
    admin = _login(c, "jordan.lee@pfizer.com")

    # 1. Standard `gsap-motion-studio` global skill is seeded in Skills Studio with Optimus Light & Dark templates
    skills = c.get("/api/skills", headers=admin).json()
    gsap_skill = next((sk for sk in skills if sk["slug"] == "gsap-motion-studio"), None)
    assert gsap_skill is not None
    assert gsap_skill["scope"] == "global"
    assert gsap_skill["enabled"] is True

    detail = c.get(f"/api/skills/{gsap_skill['id']}", headers=admin).json()
    file_map = {f["path"]: f["content"] for f in detail["files"]}
    assert "SKILL.md" in file_map
    assert "references/optimus-design-tokens.md" in file_map
    assert "references/patterns.md" in file_map
    assert "assets/template.html" in file_map
    assert "assets/presentation-template.html" in file_map
    assert '[data-theme="dark"]' in file_map["assets/template.html"]
    assert "#0000c9" in file_map["assets/template.html"]
    assert "<!-- OPTIMUS_GSAP_INLINE -->" in file_map["assets/presentation-template.html"]

    # 2. Create conversation & verify automatic offline GSAP 3 inlining on custom HTML save
    conv = c.post("/api/conversations", json={"title": "GSAP Studio Test"}, headers=admin).json()
    with Session(db_mod.engine) as s:
        u = s.exec(select(User).where(User.email == "jordan.lee@pfizer.com")).first()
        assert u is not None
        save_text_file(
            s,
            conv["id"],
            "custom_motion.html",
            '<!doctype html><html><body><div class="box">Hi</div><script src="https://cdn.jsdelivr.net/npm/gsap@3/dist/gsap.min.js"></script><script>gsap.to(".box",{x:10});</script></body></html>',
        )
        saved_custom = read_text_file(conv["id"], "custom_motion.html")
        assert "cdn.jsdelivr.net" not in saved_custom
        assert "Vendored GSAP 3.12.7" in saved_custom

        # 3. Generate upgraded GSAP dashboard (with Light/Dark toggle) + 16:9 Presentation & verify in Playwright
        save_text_file(
            s,
            conv["id"],
            "ops_metrics.csv",
            "Region,Service,Availability_Pct,MTTR_Mins\nNorth America,Order Portal,99.97,14\nEurope,Analytics Hub,99.91,21\nAPAC,Identity Gateway,99.98,11\n",
            source="upload",
        )
        ctx = ToolContext(user=u, team=None, app=None, conversation_id=conv["id"], is_first_comer=True)

        async def _build_and_verify():
            d_res, d_art = await execute_tool(
                s,
                ctx,
                "generate_html_dashboard",
                {"source_file": "ops_metrics.csv", "filename": "gsap_dash.html", "theme": "dark", "style": "infographic"},
            )
            assert d_res["status"] == "dashboard_generated"
            assert d_art and d_art["kind"] == "html_preview"
            dash_html = read_text_file(conv["id"], "gsap_dash.html", max_chars=200000)
            assert 'data-theme="dark"' in dash_html
            assert 'id="themeToggleBtn"' in dash_html
            assert "Vendored GSAP 3.12.7" in dash_html

            b1, _ = await execute_tool(s, ctx, "browser_open", {"url": "gsap_dash.html"})
            assert b1.get("console_errors") == []
            assert b1.get("failed_requests") == []

            p_res, p_art = await execute_tool(
                s,
                ctx,
                "generate_html_presentation",
                {"filename": "exec_deck.html", "title": "Pfizer Q3 Operations Briefing", "source_file": "ops_metrics.csv", "theme": "dark"},
            )
            assert p_res["status"] == "presentation_generated"
            assert p_res["metadata"]["slide_count"] >= 4
            assert p_art and p_art["kind"] == "html_preview"
            pres_html = read_text_file(conv["id"], "exec_deck.html", max_chars=200000)
            assert 'data-theme="dark"' in pres_html
            assert "Vendored GSAP 3.12.7" in pres_html
            assert 'id="themeBtn"' in pres_html

            b2, _ = await execute_tool(s, ctx, "browser_open", {"url": "exec_deck.html"})
            assert b2.get("console_errors") == []
            assert b2.get("failed_requests") == []

            # Duplicate prefix/value guard: LLM echoing '99.97%' in prefix never renders '99.97%99.97%'
            p_dedup, _ = await execute_tool(
                s,
                ctx,
                "generate_html_presentation",
                {
                    "filename": "dedup_deck.html",
                    "title": "Dedup Check",
                    "slides": [
                        {
                            "title": "KPIs",
                            "layout": "metrics",
                            "metrics": [
                                {"label": "SLA", "value": 99.97, "prefix": "99.97%", "suffix": "%"},
                                {"label": "MTTR", "value": 18.0, "prefix": "18", "suffix": "min"},
                            ],
                        }
                    ],
                },
            )
            assert p_dedup["status"] == "presentation_generated"
            dedup_html = read_text_file(conv["id"], "dedup_deck.html", max_chars=200000)
            assert '"prefix": ""' in dedup_html
            assert '"suffix": " min"' in dedup_html

        asyncio.run(_build_and_verify())


def test_visualizer_agent_mermaid_gsap_and_no_default_md_file(client):
    """Verify Visualizer Agent seeding, offline MermaidJS + GSAP solution visuals, and zero default .md auto-files."""
    import asyncio
    from sqlmodel import Session, select
    from app import db as db_mod
    from app.harness.copilot_sdk_runtime import _looks_like_meta_already_done
    from app.harness.file_store import list_session_files, read_text_file
    from app.harness.tools import ToolContext, execute_tool
    from app.models import User

    c, _ = client
    admin = _login(c, "jordan.lee@pfizer.com")

    # 1. Visualizer Agent is seeded as an inbuilt specialist in /api/agents
    agents = c.get("/api/agents", headers=admin).json()
    vis = next((a for a in agents if a["slug"] == "visualizer"), None)
    assert vis is not None
    assert vis["name"] == "Visualizer Agent"
    assert "generate_solution_visual" in (vis.get("tools") or [])

    # 2. Meta "already executed in previous round" detector catches empty continuation blurbs
    assert _looks_like_meta_already_done(
        "The task plan has already been fully executed in the previous round (Step 1-4 completed)."
    )
    assert not _looks_like_meta_already_done(
        "### Root Cause Analysis for INC0012949\n\n- Response time spiked to 1840 ms due to Redis token cache eviction.\n" * 6
    )

    # 3. Generate both a MermaidJS Sequence Diagram and an Animated Infographic via generate_solution_visual
    conv = c.post("/api/conversations", json={"title": "Visualizer Agent Test"}, headers=admin).json()
    with Session(db_mod.engine) as s:
        u = s.exec(select(User).where(User.email == "jordan.lee@pfizer.com")).first()
        assert u is not None
        # Fresh conversation has ZERO default .md files
        assert list_session_files(s, conv["id"]) == []

        ctx = ToolContext(user=u, team=None, app=None, conversation_id=conv["id"], is_first_comer=False)

        async def _verify_visuals():
            res_seq, art_seq = await execute_tool(
                s,
                ctx,
                "generate_solution_visual",
                {
                    "filename": "inc-sequence.html",
                    "visual_type": "sequence",
                    "title": "INC0012949 Sign-In Failure Resolution Flow",
                    "subtitle": "Correlated ServiceNow, Dynatrace & Runbook Remediation",
                    "summary": "Redis token cache eviction triggered intermittent 503 sign-in errors on SERVICE-PSP-CHECKOUT.",
                    "mermaid_code": (
                        "sequenceDiagram\n"
                        "    participant U as Patient Browser\n"
                        "    participant GW as API Gateway\n"
                        "    participant SSO as Auth Service\n"
                        "    participant R as Redis Cache\n"
                        "    U->>GW: POST /signin\n"
                        "    GW->>SSO: Validate session token\n"
                        "    SSO->>R: GET token_key\n"
                        "    R-->>SSO: Cache miss (evicted)\n"
                        "    SSO-->>U: 503 Retry after pool warm-up\n"
                    ),
                    "kpis": [
                        {"label": "Peak Latency", "value": "1,840 ms", "detail": "SERVICE-PSP-CHECKOUT"},
                        {"label": "Error Rate", "value": "6.8%", "detail": "Window: 14:10-14:40 UTC"},
                        {"label": "Target MTTR", "value": "15 min", "detail": "Runbook mitigation"},
                    ],
                    "steps": [
                        {"title": "Detect", "detail": "Dynatrace P-24108 flagged elevated failure rate", "badge": "Dynatrace"},
                        {"title": "Correlate", "detail": "Linked INC0012949 to Redis eviction spike", "badge": "ServiceNow"},
                        {"title": "Mitigate", "detail": "Scaled Redis pool and restored token TTL", "badge": "Runbook"},
                    ],
                    "highlights": [
                        {"title": "Root Cause", "body": "Token cache eviction under peak login load caused 503 retries.", "tone": "cobalt"},
                        {"title": "Validation", "body": "Failure rate returned below 0.2% after pool expansion.", "tone": "teal"},
                    ],
                    "takeaway": "Expand Redis memory headroom and enforce jittered TTL to prevent synchronized evictions.",
                    "theme": "light",
                },
            )
            assert res_seq["status"] == "visualization_generated"
            assert res_seq["visual_type"] == "sequence"
            assert art_seq and art_seq["kind"] == "html_preview"
            assert (art_seq.get("data") or {}).get("category") == "visualization"

            seq_html = read_text_file(conv["id"], "inc-sequence.html", max_chars=3000000)
            assert "Vendored GSAP 3.12.7" in seq_html
            assert "Vendored MermaidJS 11.4.1" in seq_html
            assert "cdn.jsdelivr.net" not in seq_html
            assert "sequenceDiagram" in seq_html
            assert 'id="themeBtn"' in seq_html

            b_seq, _ = await execute_tool(s, ctx, "browser_open", {"url": "inc-sequence.html"})
            assert b_seq.get("console_errors") == []
            assert b_seq.get("failed_requests") == []

            res_info, art_info = await execute_tool(
                s,
                ctx,
                "generate_solution_visual",
                {
                    "filename": "inc-infographic.html",
                    "visual_type": "infographic",
                    "title": "Checkout Reliability Infographic",
                    "summary": "Executive summary of checkout optimization and observability gates.",
                    "kpis": [
                        {"label": "Availability", "value": "99.96%", "detail": "Post-fix"},
                        {"label": "P95 Latency", "value": "210 ms", "detail": "-62% improvement"},
                    ],
                    "steps": [
                        {"title": "Audit", "detail": "Inspect SQL & DQL logs"},
                        {"title": "Optimize", "detail": "Add composite index & warm pool"},
                        {"title": "Verify", "detail": "Confirm zero errors in staging"},
                    ],
                    "theme": "dark",
                },
            )
            assert res_info["status"] == "visualization_generated"
            assert res_info["visual_type"] == "infographic"
            assert art_info and art_info["kind"] == "html_preview"

            b_info, _ = await execute_tool(s, ctx, "browser_open", {"url": "inc-infographic.html"})
            assert b_info.get("console_errors") == []
            assert b_info.get("failed_requests") == []

            # Confirm ONLY real solution files exist (NO operations-summary.md or plan.md)
            filenames = [f["filename"] for f in list_session_files(s, conv["id"])]
            assert "inc-sequence.html" in filenames
            assert "inc-infographic.html" in filenames
            assert "operations-summary.md" not in filenames
            assert "plan.md" not in filenames

        asyncio.run(_verify_visuals())












