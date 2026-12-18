"""Shared fixtures for testing the Alcovia assistant tool layer."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


@pytest.fixture()
def actions_log_path(tmp_path: Path) -> Path:
    return tmp_path / "actions_log.jsonl"


@pytest.fixture()
def client(actions_log_path: Path) -> TestClient:
    app = create_app(data_dir=DATA_DIR, actions_log_path=actions_log_path)
    return TestClient(app)


def call_tool(
    client: TestClient,
    tool_name: str,
    caller_id: str,
    role: str,
    args: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "caller_id": caller_id,
        "role": role,
        "args": {} if args is None else args,
    }
    response = client.post(f"/tools/{tool_name}", json=payload)
    assert response.status_code == 200
    return response.json()
