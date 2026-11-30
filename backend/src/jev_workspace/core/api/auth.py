"""Shared service authentication helpers for every server-to-server capability."""

from __future__ import annotations

from fastapi import Request
from fastapi.responses import JSONResponse

from jev_workspace.security import bearer_token

NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}


def get_access_tokens(request: Request):
    return request.app.state.auth


def presented_access_token(request: Request) -> str | None:
    return bearer_token(request)


def has_valid_access_token(request: Request) -> bool:
    """Validate a JWT from Authorization: Bearer only."""
    token = presented_access_token(request)
    return token is not None and get_access_tokens(request).validate_access_token(token)


def invalid_access_token_response(message: str) -> JSONResponse:
    return JSONResponse(
        status_code=401,
        headers={**NO_STORE, "WWW-Authenticate": "Bearer"},
        content={
            "error": "invalid_access_token",
            "message": message,
            "details": {},
        },
    )
