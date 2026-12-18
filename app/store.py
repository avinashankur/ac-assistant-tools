"""Single source of truth for loading, cleaning, mutating, and resetting data."""

from __future__ import annotations

import json
import threading
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from app.models import (
    FAQ,
    Coach,
    Goal,
    Milestone,
    Parent,
    ProgressLog,
    Roadmap,
    Session,
    Student,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATA_DIR = PROJECT_ROOT / "data"
DEFAULT_ACTIONS_LOG_PATH = PROJECT_ROOT / "actions_log.jsonl"
IST = ZoneInfo("Asia/Kolkata")


def normalize_id(raw_id: str) -> str:
    """Strip whitespace and uppercase an entity identifier."""
    return raw_id.strip().upper()


def clean_student_name(raw_name: str) -> str:
    """Strip whitespace and title-case names that are entirely lowercase."""
    cleaned = raw_name.strip()
    if cleaned and cleaned == cleaned.lower():
        return cleaned.title()
    return cleaned


def clean_optional_text(value: str | None) -> str | None:
    """Normalize empty/whitespace strings to None."""
    if value is None:
        return None
    stripped = value.strip()
    return stripped if stripped else None


def parse_iso_datetime_to_ist(raw_dt: str) -> datetime:
    """Parse an ISO-8601 timestamp (including 'Z' or offset) and convert to IST."""
    normalized = raw_dt.strip()
    if normalized.endswith("Z") or normalized.endswith("z"):
        normalized = normalized[:-1] + "+00:00"
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=IST)
    return dt.astimezone(IST)


def parse_flexible_date(raw_date: str) -> date:
    """Parse dates in either YYYY-MM-DD or DD/MM/YYYY format."""
    cleaned = raw_date.strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(cleaned, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Unsupported date format: {raw_date!r}")


class DataStore:
    """Thread-safe in-memory store hydrated from data/*.json + actions_log.jsonl."""

    def __init__(
        self,
        data_dir: Path | str | None = None,
        actions_log_path: Path | str | None = None,
    ) -> None:
        self.data_dir = Path(data_dir) if data_dir is not None else DEFAULT_DATA_DIR
        self.actions_log_path = (
            Path(actions_log_path)
            if actions_log_path is not None
            else DEFAULT_ACTIONS_LOG_PATH
        )
        self.lock = threading.RLock()

        self.now: datetime = datetime.min.replace(tzinfo=IST)
        self.timezone_name: str = "Asia/Kolkata"
        self.students: dict[str, Student] = {}
        self.parents: dict[str, Parent] = {}
        self.coaches: dict[str, Coach] = {}
        self.roadmaps: dict[str, Roadmap] = {}
        self.sessions: dict[str, Session] = {}
        self.progress_logs: dict[str, list[ProgressLog]] = {}
        self.faqs: list[FAQ] = []

        self.task_counter: int = 0
        self.feedback_counter: int = 0
        self.reschedule_counts: dict[tuple[str, str], int] = {}

        self._load_all()

    def _read_json(self, filename: str) -> Any:
        with (self.data_dir / filename).open("r", encoding="utf-8") as fh:
            return json.load(fh)

    def _load_all(self) -> None:
        meta = self._read_json("meta.json")
        self.timezone_name = str(meta.get("timezone", "Asia/Kolkata"))
        self.now = parse_iso_datetime_to_ist(meta["now"])

        self.students = {}
        for row in self._read_json("students.json"):
            sid = normalize_id(row["student_id"])
            self.students[sid] = Student(
                student_id=sid,
                name=clean_student_name(row["name"]),
                grade=int(row["grade"]),
                coach_id=normalize_id(row["coach_id"]),
                parent_ids=[normalize_id(pid) for pid in row.get("parent_ids", [])],
                status=str(row["status"]).strip().lower(),
                joined_on=parse_flexible_date(row["joined_on"]),
                phone=str(row["phone"]).strip(),
            )

        self.parents = {}
        for row in self._read_json("parents.json"):
            pid = normalize_id(row["parent_id"])
            self.parents[pid] = Parent(
                parent_id=pid,
                name=row["name"].strip(),
                student_ids=[normalize_id(sid) for sid in row.get("student_ids", [])],
                phone=str(row["phone"]).strip(),
                email=str(row["email"]).strip(),
            )

        self.coaches = {}
        for row in self._read_json("coaches.json"):
            cid = normalize_id(row["coach_id"])
            self.coaches[cid] = Coach(
                coach_id=cid,
                name=row["name"].strip(),
                email=str(row["email"]).strip(),
                student_ids=[normalize_id(sid) for sid in row.get("student_ids", [])],
            )

        self.roadmaps = {}
        for row in self._read_json("roadmaps.json"):
            sid = normalize_id(row["student_id"])
            goals = [
                Goal(
                    goal_id=normalize_id(g["goal_id"]),
                    title=g["title"].strip(),
                    milestones=[
                        Milestone(
                            milestone_id=normalize_id(m["milestone_id"]),
                            title=m["title"].strip(),
                            status=str(m["status"]).strip().lower(),
                            due_date=str(m["due_date"]).strip(),
                        )
                        for m in g.get("milestones", [])
                    ],
                )
                for g in row.get("goals", [])
            ]
            self.roadmaps[sid] = Roadmap(
                student_id=sid,
                updated_at=parse_flexible_date(row["updated_at"]),
                goals=goals,
            )

        # Deduplicate sessions by normalized session_id (first occurrence wins).
        self.sessions = {}
        for row in self._read_json("sessions.json"):
            sess_id = normalize_id(row["session_id"])
            if sess_id in self.sessions:
                continue
            self.sessions[sess_id] = Session(
                session_id=sess_id,
                student_id=normalize_id(row["student_id"]),
                mentor_id=normalize_id(row["mentor_id"]),
                mentor_name=row["mentor_name"].strip(),
                type=str(row["type"]).strip(),
                start=parse_iso_datetime_to_ist(row["start"]),
                duration_min=int(row["duration_min"]),
                status=str(row["status"]).strip().lower(),
                internal_note=clean_optional_text(row.get("internal_note")),
                summary_for_family=clean_optional_text(row.get("summary_for_family")),
            )

        self.progress_logs = {}
        for row in self._read_json("progress_logs.json"):
            sid = normalize_id(row["student_id"])
            entry = ProgressLog(
                log_id=normalize_id(row["log_id"]),
                student_id=sid,
                date=parse_flexible_date(row["date"]),
                text=row["text"].strip(),
                logged_by=normalize_id(row["logged_by"]),
            )
            self.progress_logs.setdefault(sid, []).append(entry)

        # Keep only the most recent updated_at per normalized FAQ question.
        latest_by_question: dict[str, FAQ] = {}
        for row in self._read_json("faqs.json"):
            faq = FAQ(
                faq_id=normalize_id(row["faq_id"]),
                question=row["question"].strip(),
                answer=row["answer"].strip(),
                category=str(row["category"]).strip().lower(),
                updated_at=parse_flexible_date(row["updated_at"]),
                audience=str(row["audience"]).strip().lower(),
            )
            q_key = " ".join(faq.question.lower().split())
            existing = latest_by_question.get(q_key)
            if existing is None or faq.updated_at > existing.updated_at:
                latest_by_question[q_key] = faq
        self.faqs = sorted(latest_by_question.values(), key=lambda f: f.faq_id)

        self.task_counter = 0
        self.feedback_counter = 0
        self.reschedule_counts = {}

    def reset(self) -> None:
        """Restore original dataset state and clear the action log."""
        with self.lock:
            self._load_all()
            if self.actions_log_path.exists():
                self.actions_log_path.unlink()

    def get_reschedule_count(self, student_id: str, month_key: str) -> int:
        """Return how many reschedules a student has used in a YYYY-MM month."""
        return self.reschedule_counts.get((student_id, month_key), 0)

    def increment_reschedule_count(self, student_id: str, month_key: str) -> None:
        key = (student_id, month_key)
        self.reschedule_counts[key] = self.reschedule_counts.get(key, 0) + 1

    def next_task_id(self) -> str:
        self.task_counter += 1
        return f"T-{self.task_counter:04d}"

    def next_feedback_id(self) -> str:
        self.feedback_counter += 1
        return f"FB-{self.feedback_counter:04d}"

    def append_action(
        self,
        tool: str,
        caller_id: str,
        role: str,
        args: dict[str, Any],
        result: dict[str, Any],
    ) -> None:
        """Append one successful action record to actions_log.jsonl."""
        record = {
            "timestamp": self.now.isoformat(),
            "tool": tool,
            "caller_id": caller_id,
            "role": role,
            "args": args,
            "result": result,
        }
        self.actions_log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.actions_log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
