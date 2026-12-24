"""Domain exceptions and standardized FastAPI error handlers."""

from __future__ import annotations

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse

from fraudshield.core.logging import request_id_ctx


class FraudShieldError(Exception):
    """Base domain exception."""

    status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR
    error_code: str = "INTERNAL_ERROR"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class ArtifactIntegrityError(FraudShieldError):
    status_code = status.HTTP_500_INTERNAL_SERVER_ERROR
    error_code = "ARTIFACT_INTEGRITY_ERROR"


class ModelNotFoundError(FraudShieldError):
    status_code = status.HTTP_404_NOT_FOUND
    error_code = "MODEL_NOT_FOUND"


class RuleNotFoundError(FraudShieldError):
    status_code = status.HTTP_404_NOT_FOUND
    error_code = "RULE_NOT_FOUND"


class ValidationDomainError(FraudShieldError):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    error_code = "VALIDATION_ERROR"


class RateLimitExceededError(FraudShieldError):
    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    error_code = "RATE_LIMIT_EXCEEDED"


def register_exception_handlers(app: FastAPI) -> None:
    """Register global JSON exception handlers on the FastAPI app."""

    @app.exception_handler(FraudShieldError)
    async def handle_domain_error(request: Request, exc: FraudShieldError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error_code": exc.error_code,
                "message": exc.message,
                "request_id": request_id_ctx.get(),
            },
        )
