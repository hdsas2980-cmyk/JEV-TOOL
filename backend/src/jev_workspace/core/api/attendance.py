"""NX-facing, read-only attendance cache routes.

Collection is intentionally controlled by the Jev workbench or its scheduler. The
external API only exposes cached facts and read-only job status; it must never be
used by NX to trigger a DingTalk request.
"""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from jev_workspace.core.api.auth import (
    has_valid_query_access_token,
    invalid_access_token_response,
)
from jev_workspace.core.services.attendance import AttendanceService

attendance_router = APIRouter(prefix="/v1/nx/attendance", tags=["nx-attendance"])
NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}
def get_attendance_service(request: Request) -> AttendanceService:
    return request.app.state.attendance_service


def _nx_authorized(request: Request) -> bool:
    return has_valid_query_access_token(request)


def _nx_auth_error() -> JSONResponse:
    return invalid_access_token_response(
        "考勤接口需要有效、未过期的 access_token 查询参数或 Authorization: Bearer 请求头。"
    )


@attendance_router.get("/people")
async def list_people(
    request: Request,
    updated_since: str | None = Query(default=None),
    cursor: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    include_inactive: bool = Query(default=False),
    sync_batch_id: str | None = Query(default=None),
) -> JSONResponse:
    if not _nx_authorized(request):
        return _nx_auth_error()
    # sync_batch_id is retained as a contract parameter; the cache is versioned by updated_at.
    del sync_batch_id
    people, next_cursor = get_attendance_service(request).store.list_people(
        updated_since=updated_since,
        cursor=cursor,
        limit=limit,
        include_inactive=include_inactive,
    )
    return JSONResponse(
        headers=NO_STORE,
        content={
            "data_version": people[-1]["updated_at"] if people else None,
            "items": people,
            "next_cursor": next_cursor,
            "source": "jev_cache",
        },
    )


@attendance_router.get("/records")
async def list_records(
    request: Request,
    work_date_from: date | None = None,
    work_date_to: date | None = None,
    ding_userid: str | None = Query(default=None, max_length=128),
    cursor: str | None = Query(default=None, max_length=512),
    limit: int = Query(default=100, ge=1, le=500),
) -> JSONResponse:
    if not _nx_authorized(request):
        return _nx_auth_error()
    if work_date_from and work_date_to and work_date_from > work_date_to:
        raise HTTPException(422, "查询开始日期不能晚于结束日期。")
    records, next_cursor = get_attendance_service(request).store.list_records(
        work_date_from=work_date_from.isoformat() if work_date_from else None,
        work_date_to=work_date_to.isoformat() if work_date_to else None,
        ding_userid=ding_userid,
        cursor=cursor,
        limit=limit,
    )
    return JSONResponse(
        headers=NO_STORE,
        content={
            "items": records,
            "next_cursor": next_cursor,
            "source": "jev_cache",
        },
    )


@attendance_router.get("/sync-jobs/{job_id}")
async def get_sync_job(request: Request, job_id: str) -> JSONResponse:
    if not _nx_authorized(request):
        return _nx_auth_error()
    job = get_attendance_service(request).store.get_job(job_id)
    if job is None:
        return JSONResponse(
            status_code=404,
            headers=NO_STORE,
            content={"error": "attendance_job_not_found", "message": "采集任务不存在。", "details": {}},
        )
    return JSONResponse(headers=NO_STORE, content=job)


@attendance_router.get("/health")
async def attendance_health(request: Request) -> JSONResponse:
    if not _nx_authorized(request):
        return _nx_auth_error()
    service = get_attendance_service(request)
    return JSONResponse(
        headers=NO_STORE,
        content={
            "status": "ok",
            "cache": service.store.stats(),
            "dingtalk_configured": bool(getattr(service.source, "configured", False)),
            "nx_sink_configured": service.nx_sink is not None,
            "scheduler": service.scheduler_status(),
        },
    )
