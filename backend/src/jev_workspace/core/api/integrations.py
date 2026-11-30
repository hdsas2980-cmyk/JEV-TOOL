"""Shared-auth, read-only integration run feedback. Never starts collection or dispatch."""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from jev_workspace.core.api.auth import (
    NO_STORE,
    has_valid_access_token,
    invalid_access_token_response,
)

integration_router = APIRouter(prefix="/v1/integrations", tags=["integrations"])


@integration_router.get("/runs/{run_id}")
def integration_run_status(
    request: Request, run_id: str,
) -> JSONResponse:
    if not has_valid_access_token(request):
        return invalid_access_token_response("运行记录查询需要有效的 JWT Authorization: Bearer 请求头。")
    summary = request.app.state.kingdee_service.store.integration_run(run_id)
    if summary is None:
        return JSONResponse(status_code=404, headers=NO_STORE, content={"error": "run_not_found"})
    return JSONResponse(headers=NO_STORE, content=summary)
