"""JWT + API-key RBAC authentication and Redis-backed sliding-window rate limiting."""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hmac
import threading
import time
import uuid
from typing import Any, Literal

from fastapi import Depends, Header, HTTPException, Request, status
import jwt

from fraudshield.core.config import Settings, get_settings
from fraudshield.core.exceptions import RateLimitExceededError

Role = Literal["viewer", "analyst", "admin"]


@dataclass(frozen=True)
class AuthPrincipal:
    """Authenticated caller identity, role, and optional JWT metadata."""

    role: Role
    actor_id: str
    jti: str | None = None
    exp_ts: int | None = None


def create_access_token(username: str, role: Role, settings: Settings) -> tuple[str, str, int]:
    """Create a signed HS256 JWT and return (token, jti, expires_in_seconds)."""
    now = datetime.now(timezone.utc)
    expires_in = settings.JWT_EXPIRE_MINUTES * 60
    exp_dt = now + timedelta(seconds=expires_in)
    jti = str(uuid.uuid4())
    payload: dict[str, Any] = {
        "sub": username,
        "role": role,
        "jti": jti,
        "iat": int(now.timestamp()),
        "exp": int(exp_dt.timestamp()),
    }
    token = jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)
    return token, jti, expires_in


def _decode_jwt(token: str, settings: Settings, cache_repo: Any | None) -> AuthPrincipal:
    try:
        payload = jwt.decode(
            token,
            settings.JWT_SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
        )
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token has expired.",
        ) from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token.",
        ) from exc

    jti = payload.get("jti")
    if jti and cache_repo is not None:
        try:
            if cache_repo.is_jti_revoked(str(jti)):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Token has been revoked.",
                )
        except HTTPException:
            raise
        except Exception:
            # If Redis is degraded, continue validating signature/expiry
            pass

    role = payload.get("role")
    sub = payload.get("sub")
    if role not in ("viewer", "analyst", "admin") or not sub:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Malformed token claims.",
        )
    return AuthPrincipal(
        role=role,
        actor_id=str(sub),
        jti=str(jti) if jti else None,
        exp_ts=int(payload["exp"]) if "exp" in payload else None,
    )


def get_current_principal(
    request: Request,
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    authorization: str | None = Header(default=None, alias="Authorization"),
    settings: Settings = Depends(get_settings),
) -> AuthPrincipal:
    """Authenticate caller via Bearer JWT or machine-to-machine X-API-Key."""
    container = getattr(request.app.state, "container", None)
    cache_repo = container.cache_repo if container is not None else None

    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
        if "." in token:
            return _decode_jwt(token, settings, cache_repo)
        x_api_key = token  # fallback for legacy Bearer API-key clients

    if not x_api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required (provide Bearer JWT or X-API-Key).",
        )
    key = x_api_key.strip()
    if hmac.compare_digest(key, settings.API_KEY_ADMIN):
        return AuthPrincipal(role="admin", actor_id="admin-key")
    if hmac.compare_digest(key, settings.API_KEY_ANALYST):
        return AuthPrincipal(role="analyst", actor_id="analyst-key")
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid credentials.",
    )


def require_viewer(
    principal: AuthPrincipal = Depends(get_current_principal),
) -> AuthPrincipal:
    """Allow viewer, analyst, or admin."""
    return principal


def require_analyst(
    principal: AuthPrincipal = Depends(get_current_principal),
) -> AuthPrincipal:
    """Allow analyst or admin (blocks viewer from scoring endpoints)."""
    if principal.role not in ("analyst", "admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Analyst or Admin privileges required.",
        )
    return principal


def require_admin(
    principal: AuthPrincipal = Depends(get_current_principal),
) -> AuthPrincipal:
    """Restrict endpoint to admin role only."""
    if principal.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin privileges required for this operation.",
        )
    return principal


class InMemoryRateLimiter:
    """Thread-safe per-client sliding-window rate limiter (fallback)."""

    def __init__(self, max_per_minute: int = 120) -> None:
        self.max_per_minute = max_per_minute
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, client_id: str) -> bool:
        now = time.monotonic()
        cutoff = now - 60.0
        with self._lock:
            q = self._hits[client_id]
            while q and q[0] < cutoff:
                q.popleft()
            if len(q) >= self.max_per_minute:
                return False
            q.append(now)
            return True


def _check_rate_limit(request: Request, bucket: str, limit: int) -> None:
    container = getattr(request.app.state, "container", None)
    client_host = request.client.host if request.client else "unknown"
    client_key = f"{bucket}:{client_host}"

    if container is not None and container.cache_repo is not None:
        try:
            allowed = container.cache_repo.check_rate_limit(client_key, limit)
            if not allowed:
                raise RateLimitExceededError(f"Rate limit exceeded ({limit} requests/minute).")
            return
        except RateLimitExceededError:
            raise
        except Exception:
            # Fallback to in-process limiter if Redis is unavailable
            pass

    limiter = getattr(request.app.state, f"rate_limiter_{bucket}", None)
    if limiter is None:
        limiter = InMemoryRateLimiter(max_per_minute=limit)
        setattr(request.app.state, f"rate_limiter_{bucket}", limiter)
    limiter.max_per_minute = limit
    if not limiter.check(client_key):
        raise RateLimitExceededError(f"Rate limit exceeded ({limit} requests/minute).")


def enforce_rate_limit(request: Request) -> None:
    """Per-client rate limit for detection and login endpoints."""
    container = getattr(request.app.state, "container", None)
    limit = container.settings.RATE_LIMIT_PER_MINUTE if container is not None else get_settings().RATE_LIMIT_PER_MINUTE
    _check_rate_limit(request, "detect", limit)


def enforce_admin_rate_limit(request: Request) -> None:
    """Stricter rate limit for administrative mutations and DLQ replay."""
    container = getattr(request.app.state, "container", None)
    limit = container.settings.ADMIN_RATE_LIMIT_PER_MINUTE if container is not None else get_settings().ADMIN_RATE_LIMIT_PER_MINUTE
    _check_rate_limit(request, "admin", limit)
