"""The dashboard's server, used the way the web page uses it."""

import hashlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from planner.server import create_app

WEB = Path(__file__).resolve().parents[1] / "web"


@pytest.fixture
def web():
    return TestClient(create_app())


def suggestion(state, incident_id):
    s = next(s for s in state["plan"]["suggestions"] if s["incident_id"] == incident_id)
    return {
        "boat_id": s["boat_id"],
        "incident_id": incident_id,
        "plan_version": state["plan"]["version"],
    }


def test_the_urgent_message_is_reported_as_a_change(web):
    for _ in range(6):
        state = web.post("/api/next-message", json={}).json()
    assert state["newest_message"]["message_id"] == "D-07"
    assert state["last_change"]["cause"] == "D-07 arrived."
    assert any("Boat 2 is now suggested for DAY-6" in x for x in state["last_change"]["lines"])
    assert state["dispatches"] == []


def test_approving_needs_a_name_and_the_current_plan(web):
    choice = suggestion(web.get("/api/state").json(), "DAY-1")
    assert web.post("/api/approve", json=choice).status_code == 422
    assert web.post("/api/approve", json=choice | {"by": "  "}).status_code == 422
    web.post("/api/next-message", json={})
    old = web.post("/api/approve", json=choice | {"by": "Asha"})
    assert old.status_code == 409 and "changed" in old.json()["detail"]
    assert web.get("/api/state").json()["dispatches"] == []

    choice = suggestion(web.get("/api/state").json(), "DAY-1")
    state = web.post("/api/approve", json=choice | {"by": "Asha"}).json()
    assert [(d["boat_id"], d["by"]) for d in state["dispatches"]] == [("Boat 2", "Asha")]


def test_reject_block_undo_merge_and_undo(web):
    for _ in range(8):
        state = web.post("/api/next-message", json={}).json()
    who = {"by": "Asha"}
    reject = suggestion(state, "DAY-1") | who | {"why": "check_first"}
    assert web.post("/api/reject", json=reject).status_code == 200
    block = who | {"link_id": "W6", "reason": "Fallen trees"}
    state = web.post("/api/block-route", json=block).json()
    assert [x["link_id"] for x in state["links"] if x["blocked"]] == ["W6"]
    split = who | {"incident_id": "DAY-1", "message_id": "D-09", "reason": "Another house"}
    state = web.post("/api/undo-merge", json=split).json()
    assert "DAY-1 / D-09" in [i["incident_id"] for i in state["incidents"]]
    state = web.post("/api/undo", json=who | {"number": 3}).json()
    assert "DAY-1 / D-09" not in [i["incident_id"] for i in state["incidents"]]
    assert len(state["log"]) == 4
    state = web.post("/api/start-over", json={}).json()
    assert state["replay"]["number"] == 1 and state["log"] == []


def test_the_last_message_cannot_be_passed(web):
    for _ in range(11):
        assert web.post("/api/next-message", json={}).status_code == 200
    assert web.post("/api/next-message", json={}).status_code == 409


def test_other_websites_cannot_use_the_server(web):
    assert web.get("/api/state", headers={"host": "example.com"}).status_code == 400
    form = web.post("/api/next-message", content="{}", headers={"content-type": "text/plain"})
    assert form.status_code == 422


def test_the_online_copy_also_answers_to_its_own_address_only(monkeypatch, capsys):
    monkeypatch.setenv("CODESPACE_NAME", "quiet-boat")
    monkeypatch.setenv("GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN", "app.github.dev")
    web = TestClient(create_app())
    for host, status in [("quiet-boat-8010.app.github.dev", 200), ("other-8010.app.github.dev", 400)]:
        assert web.get("/api/state", headers={"host": host}).status_code == status
    web.post("/api/next-message", json={})
    assert "D-02 arrived." in capsys.readouterr().out


def source_code():
    """One code for all dashboard source, the same on Windows and Linux."""
    files = [WEB / "index.html", *sorted((WEB / "src").rglob("*"), key=lambda p: p.as_posix())]
    text = "".join(p.read_text(encoding="utf-8") for p in files if p.is_file())
    return hashlib.sha256(text.replace("\r\n", "\n").encode()).hexdigest()


def test_the_built_dashboard_matches_its_source(web):
    page = web.get("/")
    assert page.status_code == 200 and "CrisisFusion" in page.text
    built = (WEB / "built" / "source-code.txt").read_text(encoding="utf-8").strip()
    assert built == source_code(), "Run 'npm run build' in web/ after changing the dashboard."
