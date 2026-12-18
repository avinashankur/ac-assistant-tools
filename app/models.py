"""Domain models, error definitions, and uniform response envelopes."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from typing import Any, Literal


class ErrorCode(StrEnum):
    FORBIDDEN = "forbidden"
    NOT_FOUND = "not_found"
    INVALID_REQUEST = "invalid_request"
    NEEDS_CLARIFICATION = "needs_clarification"


Role = Literal["teen", "parent", "coach"]
VALID_ROLES: frozenset[str] = frozenset({"teen", "parent", "coach"})


class ToolError(Exception):
    """Domain/policy error raised by tools and mapped to the JSON error envelope."""

    def __init__(self, code: ErrorCode | str, message: str) -> None:
        self.code = ErrorCode(code)
        self.message = message
        super().__init__(message)


def ok_response(data: dict[str, Any]) -> dict[str, Any]:
    """Return a success envelope."""
    return {"ok": True, "data": data}


def error_response(code: ErrorCode | str, message: str) -> dict[str, Any]:
    """Return a failure envelope."""
    return {
        "ok": False,
        "error": {
            "code": ErrorCode(code).value,
            "message": message,
        },
    }


@dataclass(slots=True)
class Student:
    student_id: str
    name: str
    grade: int
    coach_id: str
    parent_ids: list[str]
    status: str
    joined_on: date
    phone: str


@dataclass(slots=True)
class Parent:
    parent_id: str
    name: str
    student_ids: list[str]
    phone: str
    email: str


@dataclass(slots=True)
class Coach:
    coach_id: str
    name: str
    email: str
    student_ids: list[str]


@dataclass(slots=True)
class Milestone:
    milestone_id: str
    title: str
    status: str
    due_date: str


@dataclass(slots=True)
class Goal:
    goal_id: str
    title: str
    milestones: list[Milestone]


@dataclass(slots=True)
class Roadmap:
    student_id: str
    updated_at: date
    goals: list[Goal]


@dataclass(slots=True)
class Session:
    session_id: str
    student_id: str
    mentor_id: str
    mentor_name: str
    type: str
    start: datetime
    duration_min: int
    status: str
    internal_note: str | None
    summary_for_family: str | None


@dataclass(slots=True)
class ProgressLog:
    log_id: str
    student_id: str
    date: date
    text: str
    logged_by: str


@dataclass(slots=True)
class FAQ:
    faq_id: str
    question: str
    answer: str
    category: str
    updated_at: date
    audience: str


@dataclass(slots=True)
class CallerContext:
    caller_id: str
    role: Role
    allowed_student_ids: frozenset[str] = field(default_factory=frozenset)
