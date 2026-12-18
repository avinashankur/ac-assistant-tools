# Alcovia Assistant Tools

The tool layer behind the Alcovia assistant—built so teens, parents, and coaches get honest answers and safe schedule updates without privacy leaks.

## Run

With `uv`:

```bash
uv run python -m app
```

Or with `pip`:

```bash
pip install -r requirements.txt
python -m app
```

Runs on port `8000` (set `PORT` to override). Endpoints: `GET /tools`, `POST /tools/<tool_name>`, `POST /reset`.

Run tests with `uv run pytest` (or `python -m pytest`).

## What it handles

- Teens, parents, and coaches only see their own students; private staff notes, internal FAQs, prompt injections, and contact details never reach families.
- Mixed timezones, `DD/MM/YYYY` dates, messy names, duplicate or stale sessions, and outdated FAQs are cleaned on load; missing roadmaps or uncovered questions say so instead of guessing, and stale roadmap milestones get flagged when a newer progress log disagrees.
- Reschedules follow the latest program rules (12-hour notice, 3/month limit, winter break blackout, paused accounts, and conflict checks without naming other students), ask for clarification when details are vague, log to `actions_log.jsonl`, and reset cleanly on `POST /reset`.
