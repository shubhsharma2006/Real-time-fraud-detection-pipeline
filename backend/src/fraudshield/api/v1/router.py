"""Aggregates all API v1 routers."""

from __future__ import annotations

from fastapi import APIRouter

from fraudshield.api.v1.routes import admin, auth, detect, models, rules, transactions

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(auth.router)
api_v1_router.include_router(detect.router)
api_v1_router.include_router(rules.router)
api_v1_router.include_router(models.router)
api_v1_router.include_router(transactions.router)
api_v1_router.include_router(admin.router)
