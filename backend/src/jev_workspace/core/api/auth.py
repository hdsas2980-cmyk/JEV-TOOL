"""Shared service authentication helpers for every server-to-server capability."""

from __future__ import annotations

from fastapi import Request
from fastapi.responses import JSONResponse

from jev_workspace.core.api.nx_auth import NxAccessTokenService

NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}


def get_access_tokens(request: Request) -> NxAccessTokenService:
    """Return the one process-wide token service shared by all V1 capabilities."""
    return request.app.state.access_tokens


def presented_access_token(request: Request) -> str | None:
    """Return one access token from the supported transport locations.

    NX/OCR integrations historically send ``access_token`` in the query string.
    New callers may send the same opaque short-lived token as
    ``Authorization: Bearer <token>``.  If both are present they must agree;
    silently preferring one would make a proxy or client configuration error
    difficult to diagnose.
    """
    query_tokens = request.query_params.getlist("access_token")
    if len(query_tokens) > 1 or (query_tokens and not query_tokens[0]):
        return None
    query_token = query_tokens[0] if query_tokens else None
    headers = request.headers.getlist("Authorization")
    if len(headers) > 1:
        return None
    authorization = headers[0].strip() if headers else ""
    if headers and not authorization:
        return None
    header_token: str | None = None
    if authorization:
        scheme, separator, value = authorization.partition(" ")
        if scheme.casefold() != "bearer" or not separator or not value.strip():
            return None
        header_token = value.strip()
    if query_token and header_token and query_token != header_token:
        return None
    return query_token or header_token


def has_valid_access_token(request: Request) -> bool:
    """Validate a short-lived token from query or ``Authorization: Bearer``."""
    token = presented_access_token(request)
    return token is not None and get_access_tokens(request).validate_access_token(token)


# Keep the old helper name as a source-compatible alias for the route modules
# and third-party integrations.  Its behavior is intentionally no longer
# query-only.
def has_valid_query_access_token(request: Request) -> bool:
    return has_valid_access_token(request)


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
