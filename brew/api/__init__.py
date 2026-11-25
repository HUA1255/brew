"""Router aggregation for the versioned HTTP API."""

from fastapi import APIRouter

from brew.api import health, jobs

api_router = APIRouter(prefix="/v1")
api_router.include_router(health.router, tags=["health"])
api_router.include_router(jobs.router, tags=["jobs"])
