"""Router aggregation for the versioned HTTP API."""

from fastapi import APIRouter

from brew.api import cookies, files, health, jobs, resolve

api_router = APIRouter(prefix="/v1")
api_router.include_router(health.router, tags=["health"])
api_router.include_router(jobs.router, tags=["jobs"])
api_router.include_router(resolve.router, tags=["resolve"])
api_router.include_router(cookies.router, tags=["xiaohongshu"])
api_router.include_router(files.router, tags=["files"])
