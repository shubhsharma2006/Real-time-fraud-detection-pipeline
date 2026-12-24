"""Authentication routes: JWT login, logout (token revocation), and current user info."""

from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from fraudshield.api.dependencies import ServiceContainer, get_container
from fraudshield.core.security import (
    AuthPrincipal,
    create_access_token,
    enforce_rate_limit,
    get_current_principal,
)

router = APIRouter(prefix="/auth", tags=["Authentication"])


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    username: str
    role: str
    expires_in: int


@router.post("/login", response_model=LoginResponse, dependencies=[Depends(enforce_rate_limit)])
def login(
    payload: LoginRequest,
    container: ServiceContainer = Depends(get_container),
) -> LoginResponse:
    user = container.user_repo.authenticate(payload.username, payload.password)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password.",
        )
    token, _jti, expires_in = create_access_token(
        username=user.username,
        role=user.role,  # type: ignore[arg-type]
        settings=container.settings,
    )
    return LoginResponse(
        access_token=token,
        username=user.username,
        role=user.role,
        expires_in=expires_in,
    )


@router.post("/logout")
def logout(
    principal: AuthPrincipal = Depends(get_current_principal),
    container: ServiceContainer = Depends(get_container),
) -> dict[str, str]:
    if principal.jti and principal.exp_ts:
        remaining = max(1, principal.exp_ts - int(time.time()))
        try:
            container.cache_repo.revoke_jti(principal.jti, ttl_seconds=remaining)
        except Exception:
            pass
    return {"status": "logged_out"}


@router.get("/me")
def me(principal: AuthPrincipal = Depends(get_current_principal)) -> dict[str, Any]:
    return {"username": principal.actor_id, "role": principal.role}
