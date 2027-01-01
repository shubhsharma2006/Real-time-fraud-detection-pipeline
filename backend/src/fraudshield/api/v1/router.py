"""Aggregates all API v1 routers."""

from __future__ import annotations

from fastapi import APIRouter

from fraudshield.api.v1.routes import admin, alerts, auth, cases, detect, explain, graph, models, rules, stream, transactions, webhooks

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(auth.router)
api_v1_router.include_router(detect.router)
api_v1_router.include_router(rules.router)
api_v1_router.include_router(models.router)
api_v1_router.include_router(transactions.router)
api_v1_router.include_router(explain.router)
api_v1_router.include_router(graph.router)
api_v1_router.include_router(cases.router)
api_v1_router.include_router(webhooks.router)
api_v1_router.include_router(alerts.router)
api_v1_router.include_router(stream.router)
api_v1_router.include_router(admin.router)
