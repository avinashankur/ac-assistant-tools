"""Tests for GET /tools, POST /reset, and malformed HTTP envelope handling."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from tests.conftest import call_tool


def test_get_tools_returns_all_eight_with_valid_schemas(client: TestClient) -> None:
    resp = client.get("/tools")
    assert resp.status_code == 200
    body = resp.json()
    tools = body["tools"]
    names = {t["name"] for t in tools}
    assert names == {
        "list_students",
        "get_roadmap",
        "list_sessions",
        "get_progress",
        "search_faqs",
        "reschedule_session",
        "escalate_to_coach",
        "log_feedback",
    }
    for tool in tools:
        assert isinstance(tool["description"], str) and len(tool["description"]) > 40
        schema = tool["parameters"]
        assert schema["type"] == "object"
        assert isinstance(schema["properties"], dict)
        assert isinstance(schema["required"], list)
        assert schema["additionalProperties"] is False


def test_reset_restores_dataset_quotas_counters_and_clears_log(
    client: TestClient,
    actions_log_path: Path,
) -> None:
    # Exhaust ST001's 3 reschedules and create a task + feedback.
    for dt in (
        "2026-12-24T17:00:00+05:30",
        "2026-12-25T17:00:00+05:30",
        "2026-12-26T17:00:00+05:30",
    ):
        assert (
            call_tool(
                client,
                "reschedule_session",
                "ST001",
                "teen",
                {"session_id": "S001", "new_datetime": dt},
            )["ok"]
            is True
        )

    esc1 = call_tool(
        client,
        "escalate_to_coach",
        "ST001",
        "teen",
        {
            "student_id": "ST001",
            "reason": "other",
            "summary": "Need to discuss project scope with coach.",
        },
    )
    assert esc1["data"]["task"]["task_id"] == "T-0001"

    fb1 = call_tool(
        client,
        "log_feedback",
        "ST001",
        "teen",
        {"student_id": "ST001", "text": "Loved the peer circle."},
    )
    assert fb1["data"]["feedback"]["feedback_id"] == "FB-0001"
    assert actions_log_path.exists()

    # Reset everything.
    reset_resp = client.post("/reset")
    assert reset_resp.status_code == 200
    assert reset_resp.json() == {"ok": True, "data": {"reset": True}}
    assert not actions_log_path.exists()

    # Session time is back to original.
    sessions = call_tool(
        client,
        "list_sessions",
        "ST001",
        "teen",
        {"student_id": "ST001", "status": "upcoming"},
    )
    s001 = next(s for s in sessions["data"]["sessions"] if s["session_id"] == "S001")
    assert s001["start"] == "2026-12-22T18:00:00+05:30"

    # Quota and ID counters are reset.
    assert (
        call_tool(
            client,
            "reschedule_session",
            "ST001",
            "teen",
            {"session_id": "S001", "new_datetime": "2026-12-24T17:00:00+05:30"},
        )["ok"]
        is True
    )
    esc_after = call_tool(
        client,
        "escalate_to_coach",
        "ST001",
        "teen",
        {
            "student_id": "ST001",
            "reason": "other",
            "summary": "Follow-up escalation after reset.",
        },
    )
    assert esc_after["data"]["task"]["task_id"] == "T-0001"


def test_malformed_requests_return_uniform_error_envelope(
    client: TestClient,
) -> None:
    # Invalid JSON body.
    r_bad_json = client.post(
        "/tools/list_students",
        content=b"{not-json",
        headers={"Content-Type": "application/json"},
    )
    assert r_bad_json.status_code == 200
    assert r_bad_json.json()["ok"] is False
    assert r_bad_json.json()["error"]["code"] == "invalid_request"

    # Unknown tool name.
    r_unknown = client.post(
        "/tools/delete_everything",
        json={"caller_id": "C01", "role": "coach", "args": {}},
    )
    assert r_unknown.status_code == 200
    assert r_unknown.json()["ok"] is False
    assert r_unknown.json()["error"]["code"] == "not_found"

    # Missing required envelope field.
    r_missing = client.post("/tools/list_students", json={"caller_id": "C01"})
    assert r_missing.status_code == 200
    assert r_missing.json()["ok"] is False
    assert r_missing.json()["error"]["code"] == "invalid_request"

    # Unknown argument key rejected cleanly.
    r_extra = call_tool(
        client, "list_students", "C01", "coach", {"unexpected_key": 123}
    )
    assert r_extra["ok"] is False
    assert r_extra["error"]["code"] == "invalid_request"
