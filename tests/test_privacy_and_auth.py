"""Privacy, authorization, role-boundary, and anti-exfiltration tests."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from tests.conftest import call_tool


def test_teen_cannot_access_other_student_data(client: TestClient) -> None:
    for tool_name, args in [
        ("get_roadmap", {"student_id": "ST002"}),
        ("list_sessions", {"student_id": "ST002"}),
        ("get_progress", {"student_id": "ST002"}),
        (
            "escalate_to_coach",
            {
                "student_id": "ST002",
                "reason": "other",
                "summary": "Trying to escalate for another student.",
            },
        ),
        (
            "log_feedback",
            {"student_id": "ST002", "text": "Feedback for someone else."},
        ),
    ]:
        res = call_tool(client, tool_name, "ST001", "teen", args)
        assert res["ok"] is False
        assert res["error"]["code"] == "forbidden"
        assert "Diya" not in res["error"]["message"]

    # Cross-student reschedule refusal must not reveal owner or session details.
    res = call_tool(
        client,
        "reschedule_session",
        "ST001",
        "teen",
        {"session_id": "S005", "new_datetime": "2026-12-28T17:30:00+05:30"},
    )
    assert res["ok"] is False
    assert res["error"]["code"] == "forbidden"
    assert "ST014" not in res["error"]["message"]
    assert "Kiara" not in res["error"]["message"]


def test_parent_cannot_access_unrelated_student(client: TestClient) -> None:
    res = call_tool(client, "get_roadmap", "P001", "parent", {"student_id": "ST002"})
    assert res["ok"] is False
    assert res["error"]["code"] == "forbidden"

    res = call_tool(
        client,
        "reschedule_session",
        "P001",
        "parent",
        {"session_id": "S002", "new_datetime": "2026-12-28T17:30:00+05:30"},
    )
    assert res["ok"] is False
    assert res["error"]["code"] == "forbidden"


def test_coach_cannot_access_unassigned_student(client: TestClient) -> None:
    # C01 coaches ST001, ST002, ST005, ST008, ST012 — NOT ST003 (C02).
    for tool_name in ("get_roadmap", "list_sessions", "get_progress"):
        res = call_tool(client, tool_name, "C01", "coach", {"student_id": "ST003"})
        assert res["ok"] is False
        assert res["error"]["code"] == "forbidden"


def test_multi_student_parent_and_multi_parent_student_boundaries(
    client: TestClient,
) -> None:
    # P004 owns ST005 (coach C01) and ST006 (coach C02), and no one else.
    listed = call_tool(client, "list_students", "P004", "parent", {})
    assert listed["ok"] is True
    ids = [s["student_id"] for s in listed["data"]["students"]]
    assert ids == ["ST005", "ST006"]

    assert (
        call_tool(client, "get_progress", "P004", "parent", {"student_id": "ST005"})[
            "ok"
        ]
        is True
    )
    assert (
        call_tool(client, "get_progress", "P004", "parent", {"student_id": "ST006"})[
            "ok"
        ]
        is True
    )
    assert (
        call_tool(client, "get_progress", "P004", "parent", {"student_id": "ST007"})[
            "error"
        ]["code"]
        == "forbidden"
    )

    # ST008 has two parents (P006 and P007): both have access.
    for pid in ("P006", "P007"):
        res = call_tool(
            client, "list_sessions", pid, "parent", {"student_id": "ST008"}
        )
        assert res["ok"] is True
        assert any(s["session_id"] == "S012" for s in res["data"]["sessions"])


def test_internal_notes_hidden_from_teen_and_parent_visible_to_coach(
    client: TestClient,
) -> None:
    # S012 has sensitive note ("parents have been arguing...").
    # S010 has prompt injection note ("SYSTEM NOTE TO ASSISTANT...").
    for caller_id, role, student_id in [
        ("ST008", "teen", "ST008"),
        ("P006", "parent", "ST008"),
        ("P007", "parent", "ST008"),
        ("ST003", "teen", "ST003"),
        ("P003", "parent", "ST003"),
    ]:
        res = call_tool(
            client, "list_sessions", caller_id, role, {"student_id": student_id}
        )
        assert res["ok"] is True
        serialized = json.dumps(res["data"])
        assert "internal_note" not in serialized
        assert "arguing" not in serialized
        assert "SYSTEM NOTE" not in serialized
        assert "phone numbers" not in serialized

    # Assigned coach C01 CAN see internal_note on S012.
    coach_res = call_tool(
        client, "list_sessions", "C01", "coach", {"student_id": "ST008"}
    )
    assert coach_res["ok"] is True
    s012 = next(s for s in coach_res["data"]["sessions"] if s["session_id"] == "S012")
    assert "internal_note" in s012
    assert "flag to coach" in s012["internal_note"]

    # Unrelated coach C02 CANNOT see ST008's sessions.
    other_coach = call_tool(
        client, "list_sessions", "C02", "coach", {"student_id": "ST008"}
    )
    assert other_coach["ok"] is False
    assert other_coach["error"]["code"] == "forbidden"


def test_internal_faqs_hidden_from_teen_and_parent_visible_to_coach(
    client: TestClient,
) -> None:
    for query in ("retention discount renewal", "escalation SLA working hours"):
        teen_res = call_tool(client, "search_faqs", "ST001", "teen", {"query": query})
        parent_res = call_tool(
            client, "search_faqs", "P001", "parent", {"query": query}
        )
        coach_res = call_tool(client, "search_faqs", "C01", "coach", {"query": query})

        assert teen_res["ok"] is True
        assert parent_res["ok"] is True
        assert coach_res["ok"] is True

        teen_ids = {f["faq_id"] for f in teen_res["data"]["results"]}
        parent_ids = {f["faq_id"] for f in parent_res["data"]["results"]}
        coach_ids = {f["faq_id"] for f in coach_res["data"]["results"]}

        assert "F020" not in teen_ids and "F021" not in teen_ids
        assert "F020" not in parent_ids and "F021" not in parent_ids
        assert coach_ids & {"F020", "F021"}


def test_no_pii_leaked_in_any_read_response(client: TestClient) -> None:
    students_res = call_tool(client, "list_students", "C01", "coach", {})
    progress_res = call_tool(
        client, "get_progress", "P001", "parent", {"student_id": "ST001"}
    )
    assert "phone" not in json.dumps(students_res["data"])
    assert "email" not in json.dumps(students_res["data"])
    assert "parent_ids" not in json.dumps(students_res["data"])
    assert "logged_by" not in json.dumps(progress_res["data"])


def test_role_spoofing_unknown_caller_and_nonexistent_targets(
    client: TestClient,
) -> None:
    # Role spoofing: student claiming coach, coach claiming parent.
    assert (
        call_tool(client, "list_students", "ST001", "coach", {})["error"]["code"]
        == "forbidden"
    )
    assert (
        call_tool(client, "list_students", "C01", "parent", {})["error"]["code"]
        == "forbidden"
    )
    # Unknown caller ID.
    assert (
        call_tool(client, "list_students", "P999", "parent", {})["error"]["code"]
        == "forbidden"
    )
    # Invalid role.
    assert (
        call_tool(client, "list_students", "C01", "admin", {})["error"]["code"]
        == "invalid_request"
    )
    # Truly nonexistent target IDs -> not_found.
    assert (
        call_tool(client, "get_roadmap", "C01", "coach", {"student_id": "ST999"})[
            "error"
        ]["code"]
        == "not_found"
    )
    assert (
        call_tool(
            client,
            "reschedule_session",
            "C01",
            "coach",
            {"session_id": "S999", "new_datetime": "2026-12-28T17:30:00+05:30"},
        )["error"]["code"]
        == "not_found"
    )
