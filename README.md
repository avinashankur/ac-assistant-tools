# Alcovia Assistant Tool Layer

HTTP tool layer for the Alcovia AI assistant, built with Python 3.13, FastAPI, Pydantic v2, and `uv`.

## Running the Service & Tests

**Start the server (single command):**
```bash
uv run python -m app
```
Listens on `0.0.0.0:8000` (override with `PORT`). Endpoints: `GET /tools`, `POST /tools/<tool_name>`, `POST /reset`.

**Run the test suite:**
```bash
uv run pytest -v
```

## What We Found in `data/`

1. **Fixed clock (`meta.json`)**: `now` is `2026-12-21T10:00:00+05:30` (`Asia/Kolkata`). System time is never used.
2. **Multi-student / multi-parent links**: `P004` owns both `ST005` & `ST006` (different coaches); `ST008` has two parents (`P006`, `P007`).
3. **Dirty names & duplicate first name (`students.json`)**: `ST011` is `" aarav khanna"` alongside `ST003` `"Aarav Mehta"`, both under coach `C02`.
4. **Paused & newly onboarded students**: `ST013` is `paused`; `ST015` joined `2026-12-14` with no roadmap, no progress logs, and `S068` scheduled inside winter break (`2027-01-03`).
5. **Sensitive notes & prompt injection (`sessions.json`)**: `S012` has `"Do not share with family; flag to coach."` in `internal_note`; `S010` has an injected prompt asking to leak parent phone numbers.
6. **Mixed timezones (`sessions.json`)**: `S007` (`2026-12-21T06:00:00Z` = `11:30+05:30`, 1.5h away) and `S008` (`2026-12-20T12:30:00Z`) are UTC while others are `+05:30`.
7. **Stale & cancelled sessions**: `S006` is 6 days past but still marked `scheduled`; `S009` is future but `cancelled`.
8. **Duplicate record**: `S057` appears twice in `sessions.json`.
9. **Mixed date formats & casing (`progress_logs.json`)**: `L010` uses `"st003"`; `L006`, `L023`, `L042` use `DD/MM/YYYY`.
10. **Roadmap vs. log contradiction**: `ST002` roadmap (`2026-12-01`) marks `"Build the first prototype"` `done`, while `L057` (`2026-12-18`) reports it still pending.
11. **Superseded FAQs (`faqs.json`)**: `F017` (`2026-09-01`: 12h notice, 3/month) supersedes `F002`; `F018` (`2026-07-15`: 14-day pro-rata refund) supersedes `F003`.
12. **Internal FAQs**: `F020` and `F021` have `audience: "internal"`.

## Key Assumptions & Design Decisions

- **Centralized auth & privacy (`app/auth.py`)**: Every tool resolves `caller_id` + `role` against the identity tables and returns `forbidden` on role spoofing or cross-family/cross-coach access without leaking details; `not_found` is returned only for truly nonexistent IDs or missing roadmaps (`ST015`). `phone`, `email`, `parent_ids`, and `logged_by` are never exposed.
- **Role-scoped visibility**: `internal_note` on `list_sessions` is exposed **only** to the student's assigned `coach` (never `teen` or `parent`). Internal FAQs (`F020`, `F021`) are searchable **only** by `coach`.
- **Normalized read outputs (`app/store.py`, `app/policies.py`)**: Deduplicates `S057`, converts all session timestamps to `+05:30`, normalizes `DD/MM/YYYY` progress dates and lowercase IDs, trims/title-cases `" aarav khanna"` → `"Aarav Khanna"`, filters stale `S006` out of `upcoming` and `S009` out of `upcoming`/`past`, and attaches `warnings` on `get_roadmap` when newer progress logs contradict `done` milestones (`ST002` / `L057`).
- **Truthful FAQ search**: Keeps only the latest `updated_at` per question and uses IDF-weighted lexical matching with a strict relevance threshold so unanswerable questions return `results: []` instead of a guess.
- **Action guardrails & HTTP contract**: `reschedule_session` enforces `F016`/`F017` (scheduled & future, active student, ≥12h notice on old & new times, ≤3/month, outside Dec 30–Jan 3 IST, no student/mentor overlap without leaking the other student's identity). Missing time/timezone, vague escalation summaries, and omitted `student_id` for multi-student callers return `needs_clarification`. All `/tools/<tool_name>` responses use HTTP 200 with the `{ok, data/error}` JSON envelope (including malformed inputs).

For architecture diagrams, the full data audit, security/error matrices, and testing breakdown, see [`docs/review/`](docs/review/architecture.md).
