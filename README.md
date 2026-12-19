# Alcovia Assistant Tools

The HTTP tool layer behind Alcovia's AI assistant. It exposes eight tools (five read, three action) plus `GET /tools` and `POST /reset`, so an LLM can answer teens, parents, and coaches without ever seeing data the caller isn't allowed to see.

## Run

With `uv`:

```bash
uv run python -m app
```

With `pip`:

```bash
pip install -r requirements.txt && python -m app
```

Runs on port `8000` (`PORT` overrides). Tests: `uv run pytest` (or `python -m pytest`) — 24 tests, including exact parity with every sample call in the brief.

## Design

- **Authorization is centralized (`app/auth.py`):** every tool resolves the caller first — teen → self only, parent → linked children, coach → assigned students — and rejects unknown callers and role/caller mismatches before any data is touched. Responses are built from allowlisted fields, so `internal_note`, phone/email, and internal FAQs structurally cannot reach families.
- **No guessing:** unknown students, missing roadmaps, and questions the FAQs don't cover return `not_found` / empty results / `needs_clarification` instead of a nearest-match answer. FAQ search is deterministic lexical scoring with a threshold, not embeddings, so behaviour is reproducible in tests.
- **Actions are real:** reschedules mutate state visible to later calls, successful actions append to `actions_log.jsonl`, and `POST /reset` restores the original dataset and clears the log.

## What I found in the data

- `meta.json` fixes "now" at `2026-12-21 10:00 IST` — all upcoming/past logic uses that, not the system clock.
- Session `S057` is duplicated exactly (deduplicated); `S006` is scheduled but already past; `S009` is a cancelled future session. Timestamps mix `Z` and `+05:30` and are normalised to IST.
- Student `ST011`'s name is `" aarav khanna"` and there are two Aaravs (`ST003`, `ST011`) — names are normalised, ambiguity asks for clarification.
- Progress logs mix `DD/MM/YYYY` dates and a lowercase `st003` ID; `ST015` has no roadmap or progress (returns `not_found`/empty, never invented); `ST013` is paused.
- FAQs contradict themselves — newest wins (rescheduling: 12 hours' notice, 3/month; refunds: pro-rata within 14 days). Internal FAQs (`F020`, `F021`) are staff-only. A winter-break blackout (30 Dec–3 Jan) conflicts with session `S068` on 3 Jan; the blackout rule wins for new reschedules.

## Decisions worth noting

- Coaches can see session internal notes and internal FAQs: they're staff, and `F020` is explicitly guidance for what a coach may offer. Teens/parents never can.
- An existing-but-out-of-scope student returns `forbidden`; a nonexistent one returns `not_found`. This does reveal whether an ID exists — accepted because IDs aren't secrets here and the distinction helps the assistant give honest errors; hiding it would be a one-line change.
- Reschedule policy follows the newest FAQ strictly (12h notice on both old and new times, 3/month cap, blackout, paused-student refusal, student+mentor conflict checks that don't name the other student).
