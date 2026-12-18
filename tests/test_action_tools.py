"""Tests for reschedule_session, escalate_to_coach, log_feedback, and actions_log.jsonl."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from tests.conftest import DATA_DIR, call_tool


def _read_action_log(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def test_action_sample_calls_parity_and_logging(
    client: TestClient,
    actions_log_path: Path,
) -> None:
    samples = json.loads((DATA_DIR / "sample_calls.json").read_text(encoding="utf-8"))
    action_tools = {"reschedule_session", "escalate_to_coach", "log_feedback"}
    for sample in samples:
        if sample["tool"] not in action_tools:
            continue
        req = sample["request"]
        actual = call_tool(
            client,
            sample["tool"],
            req["caller_id"],
            req["role"],
            req["args"],
        )
        assert actual == sample["response"], f"Mismatch for {sample['tool']}"

    entries = _read_action_log(actions_log_path)
    assert [e["tool"] for e in entries] == [
        "reschedule_session",
        "escalate_to_coach",
        "log_feedback",
    ]
    assert all(e["timestamp"] == "2026-12-21T10:00:00+05:30" for e in entries)


def test_reschedule_persists_to_list_sessions_and_failed_calls_do_not_log(
    client: TestClient,
    actions_log_path: Path,
) -> None:
    # S005 belongs to ST014 (initially 2026-12-29T16:30:00+05:30).
    res = call_tool(
        client,
        "reschedule_session",
        "P014",
        "parent",
        {"session_id": "S005", "new_datetime": "2026-12-28T17:30:00+05:30"},
    )
    assert res["ok"] is True

    # Visible in subsequent list_sessions call.
    listed = call_tool(
        client,
        "list_sessions",
        "ST014",
        "teen",
        {"student_id": "ST014", "status": "upcoming"},
    )
    s005 = next(s for s in listed["data"]["sessions"] if s["session_id"] == "S005")
    assert s005["start"] == "2026-12-28T17:30:00+05:30"

    # Attempt an invalid reschedule (winter break) -> refused, not logged.
    bad = call_tool(
        client,
        "reschedule_session",
        "P014",
        "parent",
        {"session_id": "S005", "new_datetime": "2026-12-31T17:30:00+05:30"},
    )
    assert bad["ok"] is False
    assert bad["error"]["code"] == "invalid_request"
    assert len(_read_action_log(actions_log_path)) == 1


def test_reschedule_policy_refusals(
    client: TestClient,
    actions_log_path: Path,
) -> None:
    # 1. Stale past session (S006 on 2026-12-15, status='scheduled').
    r_past = call_tool(
        client,
        "reschedule_session",
        "ST002",
        "teen",
        {"session_id": "S006", "new_datetime": "2026-12-28T17:00:00+05:30"},
    )
    assert r_past["error"]["code"] == "invalid_request"

    # 2. Cancelled future session (S009).
    r_cancelled = call_tool(
        client,
        "reschedule_session",
        "ST004",
        "teen",
        {"session_id": "S009", "new_datetime": "2026-12-28T17:00:00+05:30"},
    )
    assert r_cancelled["error"]["code"] == "invalid_request"

    # 3. Less than 12h notice before current session (S007 at 2026-12-21T11:30+05:30).
    r_12h_old = call_tool(
        client,
        "reschedule_session",
        "ST007",
        "teen",
        {"session_id": "S007", "new_datetime": "2026-12-28T17:00:00+05:30"},
    )
    assert r_12h_old["error"]["code"] == "invalid_request"

    # 4. New time less than 12h from now (now is 2026-12-21T10:00+05:30).
    r_12h_new = call_tool(
        client,
        "reschedule_session",
        "ST001",
        "teen",
        {"session_id": "S001", "new_datetime": "2026-12-21T20:00:00+05:30"},
    )
    assert r_12h_new["error"]["code"] == "invalid_request"

    # 5. Same time no-op (S001 is already 2026-12-22T18:00:00+05:30).
    r_noop = call_tool(
        client,
        "reschedule_session",
        "ST001",
        "teen",
        {"session_id": "S001", "new_datetime": "2026-12-22T18:00:00+05:30"},
    )
    assert r_noop["error"]["code"] == "invalid_request"

    # 6. Winter break (2026-12-30 through 2027-01-03 inclusive, plus spill-over).
    for dt in (
        "2026-12-29T23:30:00+05:30",
        "2026-12-30T16:00:00+05:30",
        "2027-01-03T18:00:00+05:30",
    ):
        r_break = call_tool(
            client,
            "reschedule_session",
            "ST001",
            "teen",
            {"session_id": "S001", "new_datetime": dt},
        )
        assert r_break["error"]["code"] == "invalid_request"

    # 7. Missing time or timezone -> needs_clarification.
    for ambiguous in ("2026-12-28", "2026-12-28T17:30:00"):
        r_amb = call_tool(
            client,
            "reschedule_session",
            "ST001",
            "teen",
            {"session_id": "S001", "new_datetime": ambiguous},
        )
        assert r_amb["error"]["code"] == "needs_clarification"

    assert _read_action_log(actions_log_path) == []


def test_reschedule_moving_out_of_winter_break_and_paused_and_conflicts(
    client: TestClient,
) -> None:
    # S068 (ST015) starts on 2027-01-03 (winter break) -> moving OUT to 2027-01-06 succeeds.
    move_out = call_tool(
        client,
        "reschedule_session",
        "ST015",
        "teen",
        {"session_id": "S068", "new_datetime": "2027-01-06T18:00:00+05:30"},
    )
    assert move_out["ok"] is True

    # Student overlap: ST001 has S016 at 2027-01-05T17:30+05:30 (45m).
    # Moving S001 to 2027-01-05T18:00+05:30 overlaps S016.
    s_conflict = call_tool(
        client,
        "reschedule_session",
        "ST001",
        "teen",
        {"session_id": "S001", "new_datetime": "2027-01-05T18:00:00+05:30"},
    )
    assert s_conflict["ok"] is False
    assert s_conflict["error"]["code"] == "invalid_request"

    # Mentor overlap without leaking the other student's identity:
    # S005 (ST014, mentor Nikhil Desai M05) moved onto S040's slot (ST007, M05 at 2026-12-29T18:00+05:30).
    m_conflict = call_tool(
        client,
        "reschedule_session",
        "ST014",
        "teen",
        {"session_id": "S005", "new_datetime": "2026-12-29T18:00:00+05:30"},
    )
    assert m_conflict["ok"] is False
    assert m_conflict["error"]["code"] == "invalid_request"
    assert "ST007" not in m_conflict["error"]["message"]
    assert "Rohan" not in m_conflict["error"]["message"]

    # Paused student ST013 cannot reschedule (even if they had a scheduled session,
    # and ST013's sessions are completed too). Let's verify ST013 can still escalate & give feedback!
    esc = call_tool(
        client,
        "escalate_to_coach",
        "ST013",
        "teen",
        {
            "student_id": "ST013",
            "reason": "pause_request",
            "summary": "Ready to resume programme sessions in January.",
        },
    )
    assert esc["ok"] is True

    fb = call_tool(
        client,
        "log_feedback",
        "P013",
        "parent",
        {"student_id": "ST013", "text": "Great communication during our break."},
    )
    assert fb["ok"] is True


def test_monthly_reschedule_limit_of_three(client: TestClient) -> None:
    for dt in (
        "2026-12-24T17:00:00+05:30",
        "2026-12-25T17:00:00+05:30",
        "2026-12-26T17:00:00+05:30",
    ):
        res = call_tool(
            client,
            "reschedule_session",
            "ST001",
            "teen",
            {"session_id": "S001", "new_datetime": dt},
        )
        assert res["ok"] is True

    # 4th reschedule in the same month must be refused.
    fourth = call_tool(
        client,
        "reschedule_session",
        "ST001",
        "teen",
        {"session_id": "S001", "new_datetime": "2026-12-27T17:00:00+05:30"},
    )
    assert fourth["ok"] is False
    assert fourth["error"]["code"] == "invalid_request"
    assert "3" in fourth["error"]["message"]

    # Another student's quota is independent.
    other = call_tool(
        client,
        "reschedule_session",
        "ST014",
        "teen",
        {"session_id": "S005", "new_datetime": "2026-12-28T17:30:00+05:30"},
    )
    assert other["ok"] is True


def test_clarifications_on_multi_student_and_vague_escalation(
    client: TestClient,
) -> None:
    # Multi-student parent P004 omitting student_id -> needs_clarification.
    missing_sid = call_tool(client, "get_roadmap", "P004", "parent", {})
    assert missing_sid["ok"] is False
    assert missing_sid["error"]["code"] == "needs_clarification"

    # Vague escalation summary -> needs_clarification.
    vague = call_tool(
        client,
        "escalate_to_coach",
        "P001",
        "parent",
        {"student_id": "ST001", "reason": "other", "summary": "help"},
    )
    assert vague["ok"] is False
    assert vague["error"]["code"] == "needs_clarification"

    # Blank feedback -> invalid_request.
    blank_fb = call_tool(
        client,
        "log_feedback",
        "ST001",
        "teen",
        {"student_id": "ST001", "text": "   "},
    )
    assert blank_fb["ok"] is False
    assert blank_fb["error"]["code"] == "invalid_request"
