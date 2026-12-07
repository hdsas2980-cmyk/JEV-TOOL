"""Shared username/password login; old API-key exchanges are deliberately gone."""
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from .security import COOKIE_NAME, assert_same_origin, request_session, require_management_session

router = APIRouter()

def ui_preferences(request: Request):
    from .settings_api import MODULE_SPECS
    spec = MODULE_SPECS["JEV_UI_NOTIFICATION_POSITION"]
    value = getattr(request.app.state, "module_effective", {}).get("JEV_UI_NOTIFICATION_POSITION", spec["default"])
    return {"notification_position": value if value in spec["options"] else spec["default"]}


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=256)

@router.post("/v1/auth/login")
@router.post("/v1/workspace/login")
def login(request: Request, response: Response, payload: LoginRequest):
    assert_same_origin(request)
    if request.headers.get("JEV-API-KEY") or "access_token" in request.query_params:
        raise HTTPException(400, "旧API-Key/URL令牌链路已停用。")
    auth = request.app.state.auth
    token, current = auth.login(payload.username, payload.password,
                                request.client.host if request.client else "unknown")
    if current.role in {"admin", "collection"}:
        auth.logout(request.cookies.get(COOKIE_NAME, ""))
        response.set_cookie(COOKIE_NAME, token, max_age=auth.lifetime, httponly=True,
                            secure=(request.app.state.settings.secure_cookie or request.url.scheme == "https"), samesite="strict", path="/")
    return {"authenticated": True, "username": current.username, "role": current.role,
            "access_token": token, "token_type": "bearer", "expires_in": auth.lifetime,
            "csrf_token": current.csrf, "ui_preferences": ui_preferences(request)}

@router.get("/v1/workspace/session")
def session(request: Request):
    assert_same_origin(request)
    current, token = request_session(request, allow_cookie=True)
    if not current or current.role not in {"admin", "collection"}:
        return {"authenticated": False, **({"setup_required": True} if not request.app.state.auth.store.read()["password_hash"] else {})}
    return {"authenticated": True, "username": current.username, "role": current.role,
            "access_token": token, "token_type": "bearer", "csrf_token": current.csrf, "ui_preferences": ui_preferences(request)}

@router.post("/v1/auth/logout")
@router.post("/v1/workspace/logout")
def logout(request: Request, response: Response):
    assert_same_origin(request)
    current, token = request_session(request, allow_cookie=True)
    if not current:
        raise HTTPException(401, "登录已失效。", headers={"WWW-Authenticate": "Bearer"})
    if "authorization" not in request.headers:
        require_management_session(request, roles=("admin", "collection"))
    request.app.state.auth.logout(token)
    response.delete_cookie(COOKIE_NAME, path="/", secure=(request.app.state.settings.secure_cookie or request.url.scheme == "https"),
                           httponly=True, samesite="strict")
    return {"authenticated": False}

@router.get("/v1/auth/token-clock")
def token_clock(request: Request):
    current, token = request_session(request)
    if not current:
        raise HTTPException(401, "请携带有效的Bearer JWT。", headers={"WWW-Authenticate": "Bearer"})
    clock = request.app.state.auth.token_clock(token)
    return {"server_timestamp": int(clock.server_at), "issued_timestamp": int(clock.issued_at),
            "expires_timestamp": int(clock.expires_at), "expires_in": clock.remaining_seconds,
            "ttl_seconds": clock.ttl_seconds}

@router.post("/v1/auth/tokens")
def retired_exchange():
    raise HTTPException(410, "API-Key换Token已废除。请POST /v1/auth/login，提供username/password，再使用Bearer JWT。")
