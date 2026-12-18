"""Business policies: reschedule guardrails, roadmap checks, and FAQ search."""

from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta

from app.models import FAQ, ErrorCode, ProgressLog, Roadmap, Session, Student, ToolError
from app.store import IST, DataStore

WINTER_BREAK_START = date(2026, 12, 30)
WINTER_BREAK_END = date(2027, 1, 3)
RESCHEDULE_MIN_NOTICE = timedelta(hours=12)
MAX_RESCHEDULES_PER_MONTH = 3

_NEGATIVE_MILESTONE_MARKERS = (
    "pending",
    "not submitted",
    "not done",
    "incomplete",
    "not completed",
    "still working",
    "overdue",
    "delayed",
)

_DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TOKEN_RE = re.compile(r"[a-z0-9]+")

_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "can",
        "do",
        "does",
        "for",
        "from",
        "get",
        "have",
        "how",
        "i",
        "if",
        "in",
        "is",
        "it",
        "me",
        "my",
        "of",
        "on",
        "or",
        "our",
        "the",
        "there",
        "their",
        "this",
        "to",
        "up",
        "we",
        "what",
        "when",
        "where",
        "which",
        "who",
        "will",
        "with",
        "you",
        "your",
    }
)

_STEM_OVERRIDES = {
    "applications": "application",
    "applying": "application",
    "apply": "application",
    "break": "break",
    "breaks": "break",
    "cancelled": "cancel",
    "cancelling": "cancel",
    "cards": "card",
    "certificates": "certificate",
    "changed": "change",
    "changing": "change",
    "checkins": "checkin",
    "coaches": "coach",
    "completed": "complete",
    "completing": "complete",
    "contacting": "contact",
    "discounts": "discount",
    "downloading": "download",
    "escalated": "escalate",
    "escalations": "escalate",
    "families": "family",
    "goals": "goal",
    "holidays": "holiday",
    "hours": "hour",
    "instalments": "instalment",
    "installment": "instalment",
    "installments": "instalment",
    "mentors": "mentor",
    "milestones": "milestone",
    "minutes": "minute",
    "missed": "miss",
    "misses": "miss",
    "missing": "miss",
    "months": "month",
    "monthly": "month",
    "moved": "move",
    "moving": "move",
    "parents": "parent",
    "paused": "pause",
    "pausing": "pause",
    "paying": "payment",
    "payments": "payment",
    "program": "programme",
    "protected": "protect",
    "protection": "protect",
    "refunded": "refund",
    "refunds": "refund",
    "renewal": "renew",
    "reports": "report",
    "rescheduled": "reschedule",
    "reschedules": "reschedule",
    "rescheduling": "reschedule",
    "sessions": "session",
    "siblings": "sibling",
    "students": "student",
    "tracked": "track",
    "tracking": "track",
    "universities": "university",
    "weeks": "week",
    "workshops": "workshop",
}

# Maps user phrasing tokens to canonical FAQ vocabulary.
_SYNONYMS: dict[str, tuple[str, ...]] = {
    "move": ("reschedule",),
    "postpone": ("reschedule",),
    "shift": ("reschedule",),
    "rebook": ("reschedule",),
    "change": ("reschedule", "change"),
    "duration": ("long", "minute"),
    "length": ("long", "minute"),
    "minute": ("long", "minute"),
    "holiday": ("winter", "break"),
    "vacation": ("winter", "break"),
    "christmas": ("winter", "break"),
    "december": ("winter", "break"),
    "january": ("winter", "break"),
    "college": ("university",),
    "admission": ("university", "application"),
    "freeze": ("pause",),
    "hold": ("pause",),
    "brother": ("sibling",),
    "sister": ("sibling",),
    "twin": ("sibling",),
    "absent": ("miss",),
    "skip": ("miss",),
    "noshow": ("miss",),
    "upi": ("payment",),
    "card": ("payment",),
    "instalment": ("payment",),
    "pay": ("payment",),
    "reach": ("contact",),
    "message": ("contact",),
    "call": ("contact",),
    "privacy": ("protect", "data"),
    "private": ("protect", "data"),
    "confidential": ("protect", "data"),
    "money": ("refund",),
    "cancel": ("refund",),
    "sla": ("sla", "escalation"),
    "response": ("sla", "reply"),
    "retention": ("retention", "renew"),
    "renew": ("retention", "renew"),
    "app": ("app", "download"),
    "install": ("app", "download"),
    "syllabus": ("roadmap",),
    "plan": ("roadmap",),
    "timings": ("hour", "support"),
    "timing": ("hour", "support"),
    "support": ("support", "whatsapp"),
}


def detect_roadmap_warnings(
    roadmap: Roadmap,
    logs: list[ProgressLog],
) -> list[dict[str, str]]:
    """Flag done milestones contradicted by newer progress logs."""
    newer_logs = [entry for entry in logs if entry.date > roadmap.updated_at]
    if not newer_logs:
        return []

    warnings: list[dict[str, str]] = []
    for goal in roadmap.goals:
        for milestone in goal.milestones:
            if milestone.status != "done":
                continue
            title_lower = milestone.title.lower()
            for entry in sorted(newer_logs, key=lambda l: (l.date, l.log_id)):
                text_lower = entry.text.lower()
                if title_lower in text_lower and any(
                    marker in text_lower for marker in _NEGATIVE_MILESTONE_MARKERS
                ):
                    warnings.append(
                        {
                            "milestone_id": milestone.milestone_id,
                            "log_id": entry.log_id,
                            "log_date": entry.date.isoformat(),
                            "message": (
                                f"Milestone '{milestone.title}' is marked 'done' as of "
                                f"{roadmap.updated_at.isoformat()}, but progress log "
                                f"{entry.log_id} ({entry.date.isoformat()}) states: "
                                f"{entry.text}"
                            ),
                        }
                    )
    return warnings


def _stem_token(tok: str) -> str:
    if tok in _STEM_OVERRIDES:
        return _STEM_OVERRIDES[tok]
    if len(tok) > 4 and tok.endswith("ies"):
        return tok[:-3] + "y"
    if len(tok) > 4 and tok.endswith("s") and not tok.endswith("ss"):
        return tok[:-1]
    return tok


_BACKGROUND_TERMS = frozenset(
    {
        "alcovia",
        "programme",
        "program",
        "much",
        "many",
        "tell",
        "explain",
        "know",
        "need",
        "want",
        "please",
        "help",
        "about",
    }
)


def _tokenize(text: str) -> list[str]:
    raw = _TOKEN_RE.findall(text.lower())
    tokens: list[str] = []
    for tok in raw:
        if tok in _STOPWORDS:
            continue
        stemmed = _stem_token(tok)
        if stemmed not in _STOPWORDS:
            tokens.append(stemmed)
    return tokens


def _expand_query_tokens(tokens: list[str]) -> tuple[set[str], list[set[str]]]:
    """Return expanded search tokens and per-query-term equivalence groups."""
    expanded: set[str] = set()
    groups: list[set[str]] = []
    for tok in tokens:
        group = {tok}
        if tok in _SYNONYMS:
            group.update(_SYNONYMS[tok])
        expanded.update(group)
        groups.append(group)
    return expanded, groups


def search_faqs_policy(
    faqs: list[FAQ],
    query: str,
    allow_internal: bool,
) -> list[FAQ]:
    """Deterministic, thresholded lexical search over active FAQs."""
    eligible = [
        faq for faq in faqs if allow_internal or faq.audience == "all"
    ]
    if not eligible:
        return []

    query_tokens = _tokenize(query)
    if not query_tokens:
        return []

    _, query_groups = _expand_query_tokens(query_tokens)

    # Compute IDF across eligible FAQ documents.
    doc_freq: dict[str, int] = {}
    faq_q_tokens: dict[str, set[str]] = {}
    faq_a_tokens: dict[str, set[str]] = {}
    for faq in eligible:
        q_toks = set(_tokenize(faq.question))
        a_toks = set(_tokenize(faq.answer))
        faq_q_tokens[faq.faq_id] = q_toks
        faq_a_tokens[faq.faq_id] = a_toks
        for tok in q_toks | a_toks:
            doc_freq[tok] = doc_freq.get(tok, 0) + 1

    num_docs = len(eligible)

    def is_specific_token(tok: str) -> bool:
        df = doc_freq.get(tok, 0)
        return tok not in _BACKGROUND_TERMS and 0 < df < 4

    def idf(tok: str) -> float:
        df = doc_freq.get(tok, 0)
        if df == 0:
            return 0.0
        base = math.log((num_docs + 1) / (df + 0.5)) + 0.5
        # Down-weight ubiquitous or brand terms so queries like "Alcovia cost"
        # or "programme fee" do not spuriously match unrelated FAQs.
        if tok in _BACKGROUND_TERMS or df >= 4:
            return base * 0.25
        return base

    # Check if the query contains any non-background terms (even if absent from corpus,
    # e.g. "cost" in "how much does Alcovia cost?").
    non_bg_groups = [
        group
        for group in query_groups
        if not all(tok in _BACKGROUND_TERMS for tok in group)
    ]
    has_specific_query_term = len(non_bg_groups) > 0

    scored: list[tuple[float, FAQ]] = []
    for faq in eligible:
        q_toks = faq_q_tokens[faq.faq_id]
        a_toks = faq_a_tokens[faq.faq_id]

        q_score = 0.0
        a_score = 0.0
        matched_groups = 0
        matched_specific_groups = 0
        matched_specific_q_groups = 0

        for group in query_groups:
            best_group_q = 0.0
            best_group_a = 0.0
            is_specific_match = False
            is_specific_q_match = False
            for candidate in group:
                tok_idf = idf(candidate)
                if candidate in q_toks:
                    best_group_q = max(best_group_q, tok_idf)
                    if is_specific_token(candidate):
                        is_specific_match = True
                        is_specific_q_match = True
                elif candidate in a_toks:
                    best_group_a = max(best_group_a, tok_idf)
                    if is_specific_token(candidate):
                        is_specific_match = True

            if best_group_q > 0 or best_group_a > 0:
                matched_groups += 1
                if is_specific_match:
                    matched_specific_groups += 1
                if is_specific_q_match:
                    matched_specific_q_groups += 1
                q_score += 2.5 * best_group_q
                a_score += 1.0 * best_group_a

        if matched_groups == 0:
            continue

        if has_specific_query_term:
            # Must match at least one specific (non-background, non-ubiquitous) term;
            # if it only matches in the answer body, require >= 2 specific terms to
            # avoid false positives on incidental answer words (e.g. "programme fee").
            if matched_specific_groups == 0:
                continue
            if matched_specific_q_groups == 0 and matched_specific_groups < 2:
                continue

        coverage = matched_groups / len(query_groups)
        total_score = q_score + a_score + (coverage * 1.5)
        min_score = 3.0 if has_specific_query_term else 1.0
        if total_score < min_score:
            continue

        # Slight boost when the FAQ question itself is strongly covered.
        if q_toks:
            q_overlap = sum(
                1 for qt in q_toks if any(qt in g for g in query_groups)
            )
            total_score += (q_overlap / len(q_toks)) * 2.0

        # Exact normalized substring match boost for precision.
        if " ".join(query.lower().split()) in faq.question.lower():
            total_score += 5.0

        scored.append((total_score, faq))

    scored.sort(key=lambda item: (-item[0], -item[1].updated_at.toordinal(), item[1].faq_id))
    return [faq for _, faq in scored]


def _in_winter_break(start_ist: datetime, duration_min: int) -> bool:
    """Return True if any part of the session falls within Dec 30 - Jan 3 IST."""
    end_ist = start_ist + timedelta(minutes=duration_min) - timedelta(seconds=1)
    return (
        WINTER_BREAK_START <= start_ist.date() <= WINTER_BREAK_END
        or WINTER_BREAK_START <= end_ist.date() <= WINTER_BREAK_END
    )


def parse_new_datetime_ist(raw_dt: object) -> datetime:
    """Validate and parse new_datetime, requesting clarification if underspecified."""
    if raw_dt is None or (isinstance(raw_dt, str) and not raw_dt.strip()):
        raise ToolError(
            ErrorCode.NEEDS_CLARIFICATION,
            "Please provide 'new_datetime' with date, time, and timezone offset "
            "(e.g. '2026-12-28T17:30:00+05:30').",
        )
    if not isinstance(raw_dt, str):
        raise ToolError(
            ErrorCode.INVALID_REQUEST,
            "Invalid 'new_datetime': expected an ISO-8601 datetime string.",
        )

    cleaned = raw_dt.strip()
    if _DATE_ONLY_RE.match(cleaned):
        raise ToolError(
            ErrorCode.NEEDS_CLARIFICATION,
            f"'{cleaned}' specifies a date without a time or timezone. Please provide "
            "a full ISO-8601 datetime with offset (e.g. '2026-12-28T17:30:00+05:30').",
        )

    normalized = cleaned[:-1] + "+00:00" if cleaned.endswith(("Z", "z")) else cleaned
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise ToolError(
            ErrorCode.INVALID_REQUEST,
            f"Invalid 'new_datetime' format: {raw_dt!r}. Expected ISO-8601 datetime "
            "with timezone offset, e.g. '2026-12-28T17:30:00+05:30'.",
        ) from exc

    if dt.tzinfo is None:
        raise ToolError(
            ErrorCode.NEEDS_CLARIFICATION,
            f"'{cleaned}' is missing a timezone offset. Please include the timezone "
            "(e.g. '+05:30' for IST) so the wrong hour is not booked.",
        )

    return dt.astimezone(IST)


def validate_reschedule(
    store: DataStore,
    student: Student,
    session: Session,
    raw_new_datetime: object,
) -> datetime:
    """Enforce all reschedule policies and return the validated new IST start."""
    new_start = parse_new_datetime_ist(raw_new_datetime)

    if student.status == "paused":
        raise ToolError(
            ErrorCode.INVALID_REQUEST,
            "Cannot reschedule: student's programme is currently paused.",
        )

    if session.status != "scheduled":
        raise ToolError(
            ErrorCode.INVALID_REQUEST,
            f"Cannot reschedule session '{session.session_id}' because its status is "
            f"'{session.status}'. Only upcoming scheduled sessions can be rescheduled.",
        )

    if session.start < store.now:
        raise ToolError(
            ErrorCode.INVALID_REQUEST,
            f"Cannot reschedule session '{session.session_id}' because its scheduled "
            "time has already passed.",
        )

    if session.start - store.now < RESCHEDULE_MIN_NOTICE:
        raise ToolError(
            ErrorCode.INVALID_REQUEST,
            f"Cannot reschedule session '{session.session_id}': sessions require at "
            "least 12 hours' notice before the scheduled start time.",
        )

    if new_start <= store.now:
        raise ToolError(
            ErrorCode.INVALID_REQUEST,
            "Cannot reschedule a session to a time in the past.",
        )

    if new_start - store.now < RESCHEDULE_MIN_NOTICE:
        raise ToolError(
            ErrorCode.INVALID_REQUEST,
            "New session time must be at least 12 hours from now.",
        )

    if new_start == session.start:
        raise ToolError(
            ErrorCode.INVALID_REQUEST,
            "Session is already scheduled for that date and time.",
        )

    if _in_winter_break(new_start, session.duration_min):
        raise ToolError(
            ErrorCode.INVALID_REQUEST,
            "Cannot reschedule into the winter break (30 December to 3 January IST).",
        )

    month_key = store.now.strftime("%Y-%m")
    if store.get_reschedule_count(student.student_id, month_key) >= MAX_RESCHEDULES_PER_MONTH:
        raise ToolError(
            ErrorCode.INVALID_REQUEST,
            f"Student '{student.student_id}' has reached the monthly limit of "
            f"{MAX_RESCHEDULES_PER_MONTH} reschedules.",
        )

    new_end = new_start + timedelta(minutes=session.duration_min)
    for other in store.sessions.values():
        if other.session_id == session.session_id or other.status == "cancelled":
            continue
        other_end = other.start + timedelta(minutes=other.duration_min)
        if not (new_start < other_end and other.start < new_end):
            continue

        if other.student_id == session.student_id:
            raise ToolError(
                ErrorCode.INVALID_REQUEST,
                f"Requested time overlaps with existing session '{other.session_id}' "
                "for this student.",
            )
        if other.mentor_id == session.mentor_id:
            # Never disclose the other student's name or ID.
            raise ToolError(
                ErrorCode.INVALID_REQUEST,
                f"Mentor {session.mentor_name} is not available at the requested time.",
            )

    return new_start
