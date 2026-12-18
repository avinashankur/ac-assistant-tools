"""Centralized caller authentication, authorization, and privacy serialization."""

from __future__ import annotations

from typing import Any

from app.models import (
    VALID_ROLES,
    CallerContext,
    ErrorCode,
    Role,
    Session,
    Student,
    ToolError,
)
from app.store import DataStore, normalize_id


def authenticate(store: DataStore, caller_id: Any, role: Any) -> CallerContext:
    """Verify caller_id and role against the authoritative identity tables."""
    if not isinstance(role, str) or role.strip().lower() not in VALID_ROLES:
        raise ToolError(
            ErrorCode.INVALID_REQUEST,
            "Invalid 'role'. Expected one of: teen, parent, coach.",
        )
    normalized_role: Role = role.strip().lower()  # type: ignore[assignment]

    if not isinstance(caller_id, str) or not caller_id.strip():
        raise ToolError(
            ErrorCode.INVALID_REQUEST,
            "Missing or invalid 'caller_id'. Expected a non-empty string.",
        )
    norm_caller_id = normalize_id(caller_id)

    if normalized_role == "teen":
        if norm_caller_id not in store.students:
            raise ToolError(ErrorCode.FORBIDDEN, "Caller is not authorized.")
        allowed = frozenset({norm_caller_id})
    elif normalized_role == "parent":
        parent = store.parents.get(norm_caller_id)
        if parent is None:
            raise ToolError(ErrorCode.FORBIDDEN, "Caller is not authorized.")
        allowed = frozenset(parent.student_ids)
    else:  # coach
        coach = store.coaches.get(norm_caller_id)
        if coach is None:
            raise ToolError(ErrorCode.FORBIDDEN, "Caller is not authorized.")
        allowed = frozenset(coach.student_ids)

    return CallerContext(
        caller_id=norm_caller_id,
        role=normalized_role,
        allowed_student_ids=allowed,
    )


def require_student_access(
    store: DataStore,
    caller: CallerContext,
    raw_student_id: Any,
) -> Student:
    """Resolve and authorize access to a student_id."""
    if raw_student_id is None or (
        isinstance(raw_student_id, str) and not raw_student_id.strip()
    ):
        if len(caller.allowed_student_ids) > 1:
            raise ToolError(
                ErrorCode.NEEDS_CLARIFICATION,
                "Multiple students are associated with your account. Please specify "
                "'student_id' (call list_students first to see the options).",
            )
        raise ToolError(
            ErrorCode.INVALID_REQUEST,
            "Missing required argument: 'student_id'.",
        )

    if not isinstance(raw_student_id, str):
        raise ToolError(
            ErrorCode.INVALID_REQUEST,
            "Invalid 'student_id': expected a string.",
        )

    student_id = normalize_id(raw_student_id)
    student = store.students.get(student_id)
    if student is None:
        raise ToolError(ErrorCode.NOT_FOUND, f"Student '{student_id}' not found.")

    if student_id not in caller.allowed_student_ids:
        raise ToolError(
            ErrorCode.FORBIDDEN,
            "You do not have access to this student.",
        )

    return student


def require_session_access(
    store: DataStore,
    caller: CallerContext,
    raw_session_id: Any,
) -> Session:
    """Resolve and authorize access to a session_id without leaking ownership."""
    if raw_session_id is None or (
        isinstance(raw_session_id, str) and not raw_session_id.strip()
    ):
        raise ToolError(
            ErrorCode.INVALID_REQUEST,
            "Missing required argument: 'session_id'.",
        )
    if not isinstance(raw_session_id, str):
        raise ToolError(
            ErrorCode.INVALID_REQUEST,
            "Invalid 'session_id': expected a string.",
        )

    session_id = normalize_id(raw_session_id)
    session = store.sessions.get(session_id)
    if session is None:
        raise ToolError(ErrorCode.NOT_FOUND, f"Session '{session_id}' not found.")

    if session.student_id not in caller.allowed_student_ids:
        raise ToolError(
            ErrorCode.FORBIDDEN,
            "You do not have access to this session.",
        )

    return session


def serialize_session(session: Session, role: Role) -> dict[str, Any]:
    """Serialize a session with strict role-based privacy filtering."""
    payload: dict[str, Any] = {
        "session_id": session.session_id,
        "student_id": session.student_id,
        "type": session.type,
        "mentor_name": session.mentor_name,
        "start": session.start.isoformat(),
        "duration_min": session.duration_min,
        "status": session.status,
        "summary": session.summary_for_family,
    }
    if role == "coach":
        payload["internal_note"] = session.internal_note
    return payload
