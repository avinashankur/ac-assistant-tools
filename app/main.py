"""FastAPI application exposing GET /tools, POST /tools/{tool_name}, and POST /reset."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.models import ErrorCode, ToolError, error_response, ok_response
from app.store import DataStore
from app.tools import TOOL_DEFINITIONS, execute_tool


def create_app(
    data_dir: Path | str | None = None,
    actions_log_path: Path | str | None = None,
) -> FastAPI:
    """Create and configure the FastAPI app with an isolated DataStore."""
    app = FastAPI(title="Alcovia Assistant Tool Layer", version="0.1.0")
    store = DataStore(data_dir=data_dir, actions_log_path=actions_log_path)
    app.state.store = store

    @app.exception_handler(ToolError)
    async def tool_error_handler(_request: Request, exc: ToolError) -> JSONResponse:
        return JSONResponse(
            status_code=200,
            content=error_response(exc.code, exc.message),
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        _request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=200,
            content=error_response(
                ErrorCode.INVALID_REQUEST,
                f"Malformed request payload: {exc.errors()}",
            ),
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(
        _request: Request,
        exc: StarletteHTTPException,
    ) -> JSONResponse:
        code = (
            ErrorCode.NOT_FOUND
            if exc.status_code == 404
            else ErrorCode.INVALID_REQUEST
        )
        return JSONResponse(
            status_code=200,
            content=error_response(code, str(exc.detail)),
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(
        _request: Request,
        _exc: Exception,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=200,
            content=error_response(
                ErrorCode.INVALID_REQUEST,
                "Internal request processing error.",
            ),
        )

    @app.get("/tools")
    async def get_tools() -> dict[str, Any]:
        return {"tools": TOOL_DEFINITIONS}

    @app.post("/reset")
    async def reset_state() -> dict[str, Any]:
        store.reset()
        return ok_response({"reset": True})

    @app.post("/tools/{tool_name}")
    async def call_tool(tool_name: str, request: Request) -> JSONResponse:
        try:
            body = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError) as exc:
            raise ToolError(
                ErrorCode.INVALID_REQUEST,
                "Request body must be valid JSON.",
            ) from exc

        if not isinstance(body, dict):
            raise ToolError(
                ErrorCode.INVALID_REQUEST,
                "Request body must be a JSON object with 'caller_id', 'role', and 'args'.",
            )

        if "caller_id" not in body or "role" not in body:
            raise ToolError(
                ErrorCode.INVALID_REQUEST,
                "Request body must include 'caller_id' and 'role'.",
            )

        data = execute_tool(
            store=store,
            tool_name=tool_name,
            caller_id=body.get("caller_id"),
            role=body.get("role"),
            args=body.get("args"),
        )
        return JSONResponse(status_code=200, content=ok_response(data))

    return app


app = create_app()
