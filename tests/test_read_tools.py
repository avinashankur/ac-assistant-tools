"""Tests for all five read tools, sample_calls parity, and messy-data handling."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from tests.conftest import DATA_DIR, call_tool


def test_read_sample_calls_exact_parity(client: TestClient) -> None:
    samples = json.loads((DATA_DIR / "sample_calls.json").read_text(encoding="utf-8"))
    read_tools = {
        "list_students",
        "get_roadmap",
        "list_sessions",
        "get_progress",
        "search_faqs",
    }
    for sample in samples:
        if sample["tool"] not in read_tools:
            continue
        req = sample["request"]
        actual = call_tool(
            client,
            sample["tool"],
            req["caller_id"],
            req["role"],
            req["args"],
        )
        if sample["tool"] == "search_faqs":
            assert actual["ok"] is True
            expected_first = sample["response"]["data"]["results"][0]
            assert actual["data"]["results"][0] == expected_first
        else:
            assert actual == sample["response"], f"Mismatch for {sample['tool']}"


def test_list_students_cleans_name_and_filters_case_insensitively(
    client: TestClient,
) -> None:
    # ST011 is " aarav khanna" in raw data; C02 has both ST003 and ST011.
    res = call_tool(client, "list_students", "C02", "coach", {"name": "  aarav "})
    assert res["ok"] is True
    students = res["data"]["students"]
    assert [(s["student_id"], s["name"]) for s in students] == [
        ("ST003", "Aarav Mehta"),
        ("ST011", "Aarav Khanna"),
    ]

    # Mixed-case surname stays preserved.
    kiara = call_tool(client, "list_students", "C02", "coach", {"name": "Kiara"})
    assert kiara["data"]["students"][0]["name"] == "Kiara D'Souza"

    # Unmatched filter returns empty list.
    empty = call_tool(client, "list_students", "C02", "coach", {"name": "Nonexistent"})
    assert empty == {"ok": True, "data": {"students": []}}


def test_get_roadmap_missing_and_stale_contradiction(client: TestClient) -> None:
    # ST015 joined recently and has no roadmap yet.
    st015 = call_tool(
        client, "get_roadmap", "ST015", "teen", {"student_id": "ST015"}
    )
    assert st015["ok"] is False
    assert st015["error"]["code"] == "not_found"

    # ST002 roadmap marks "Build the first prototype" done (2026-12-01),
    # contradicted by L057 (2026-12-18).
    st002 = call_tool(client, "get_roadmap", "P002", "parent", {"student_id": "ST002"})
    assert st002["ok"] is True
    assert "warnings" in st002["data"]
    assert any(
        w["milestone_id"] == "ST002-G1-M2" and w["log_id"] == "L057"
        for w in st002["data"]["warnings"]
    )

    # ST001 has no contradiction, so no warnings key.
    st001 = call_tool(client, "get_roadmap", "ST001", "teen", {"student_id": "ST001"})
    assert "warnings" not in st001["data"]


def test_list_sessions_timezones_dedup_and_status_filtering(
    client: TestClient,
) -> None:
    # S057 is duplicated in sessions.json; must appear only once for ST012.
    st012_all = call_tool(
        client, "list_sessions", "P012", "parent", {"student_id": "ST012"}
    )
    sids_12 = [s["session_id"] for s in st012_all["data"]["sessions"]]
    assert sids_12.count("S057") == 1

    # S007 is 2026-12-21T06:00:00Z -> 11:30+05:30 (upcoming vs meta.now 10:00+05:30).
    st007_up = call_tool(
        client,
        "list_sessions",
        "ST007",
        "teen",
        {"student_id": "ST007", "status": "upcoming"},
    )
    up_ids_7 = [s["session_id"] for s in st007_up["data"]["sessions"]]
    assert "S007" in up_ids_7
    s007 = next(s for s in st007_up["data"]["sessions"] if s["session_id"] == "S007")
    assert s007["start"] == "2026-12-21T11:30:00+05:30"

    # S008 is 2026-12-20T12:30:00Z -> 18:00+05:30 (past).
    st010_past = call_tool(
        client,
        "list_sessions",
        "ST010",
        "teen",
        {"student_id": "ST010", "status": "past"},
    )
    s008 = next(s for s in st010_past["data"]["sessions"] if s["session_id"] == "S008")
    assert s008["start"] == "2026-12-20T18:00:00+05:30"

    # S006 is in the past (2026-12-15) with stale status "scheduled":
    # excluded from upcoming, included in past.
    st002_up = call_tool(
        client,
        "list_sessions",
        "ST002",
        "teen",
        {"student_id": "ST002", "status": "upcoming"},
    )
    st002_past = call_tool(
        client,
        "list_sessions",
        "ST002",
        "teen",
        {"student_id": "ST002", "status": "past"},
    )
    assert "S006" not in [s["session_id"] for s in st002_up["data"]["sessions"]]
    assert "S006" in [s["session_id"] for s in st002_past["data"]["sessions"]]

    # S009 is future (2026-12-23) but cancelled: excluded from upcoming & past,
    # included when status is omitted.
    st004_up = call_tool(
        client,
        "list_sessions",
        "ST004",
        "teen",
        {"student_id": "ST004", "status": "upcoming"},
    )
    st004_all = call_tool(
        client, "list_sessions", "ST004", "teen", {"student_id": "ST004"}
    )
    assert "S009" not in [s["session_id"] for s in st004_up["data"]["sessions"]]
    assert "S009" in [s["session_id"] for s in st004_all["data"]["sessions"]]


def test_get_progress_normalizes_ids_and_mixed_dates(client: TestClient) -> None:
    # ST003 has L010 with lowercase "st003".
    st003 = call_tool(
        client, "get_progress", "ST003", "teen", {"student_id": " st003 "}
    )
    assert st003["ok"] is True
    assert "L010" in [e["log_id"] for e in st003["data"]["entries"]]
    assert all(e["student_id"] == "ST003" for e in st003["data"]["entries"])

    # ST002 has L006 "17/12/2026" -> "2026-12-17", sorted chronologically.
    st002 = call_tool(
        client, "get_progress", "ST002", "teen", {"student_id": "ST002"}
    )
    dates = [e["date"] for e in st002["data"]["entries"]]
    assert "2026-12-17" in dates
    assert dates == sorted(dates)

    # ST015 has no progress logs -> empty list.
    st015 = call_tool(
        client, "get_progress", "ST015", "teen", {"student_id": "ST015"}
    )
    assert st015 == {"ok": True, "data": {"entries": []}}

    # Invalid date range -> invalid_request.
    bad_range = call_tool(
        client,
        "get_progress",
        "ST001",
        "teen",
        {"student_id": "ST001", "from": "2026-12-10", "to": "2026-11-01"},
    )
    assert bad_range["ok"] is False
    assert bad_range["error"]["code"] == "invalid_request"


def test_search_faqs_supersedes_old_policies_and_rejects_unanswerable(
    client: TestClient,
) -> None:
    # F017 supersedes F002 for rescheduling.
    resched = call_tool(
        client, "search_faqs", "ST001", "teen", {"query": "how do I reschedule a session?"}
    )
    resched_ids = [f["faq_id"] for f in resched["data"]["results"]]
    assert resched_ids[0] == "F017"
    assert "F002" not in resched_ids

    # Paraphrased reschedule query.
    move_q = call_tool(
        client, "search_faqs", "P001", "parent", {"query": "can we move Thursday's session?"}
    )
    assert move_q["data"]["results"][0]["faq_id"] == "F017"

    # F018 supersedes F003 for refund policy.
    refund = call_tool(
        client, "search_faqs", "P001", "parent", {"query": "what is the refund policy?"}
    )
    refund_ids = [f["faq_id"] for f in refund["data"]["results"]]
    assert refund_ids[0] == "F018"
    assert "F003" not in refund_ids

    # Unanswerable questions must NOT return a nearest guess.
    for unanswerable in (
        "what is the programme fee?",
        "how much does Alcovia cost?",
        "do you offer scholarships?",
        "what is the weather in Delhi?",
    ):
        res = call_tool(client, "search_faqs", "ST001", "teen", {"query": unanswerable})
        assert res == {"ok": True, "data": {"results": []}}, f"Unexpected hit for {unanswerable}"


def test_search_faqs_finds_paraphrased_program_topics(client: TestClient) -> None:
    expected = [
        ("what is the Alcovia programme?", "F001"),
        ("when is the winter break?", "F016"),
        ("when are workshops held?", "F009"),
        ("is there a sibling discount?", "F015"),
        ("can we pause the programme for exams?", "F011"),
        ("what are WhatsApp support timings?", "F022"),
        ("does Alcovia help with college applications?", "F024"),
    ]
    for query, expected_id in expected:
        res = call_tool(client, "search_faqs", "P001", "parent", {"query": query})
        assert res["ok"] is True
        assert res["data"]["results"], f"No results for {query}"
        assert res["data"]["results"][0]["faq_id"] == expected_id

