"""Router aggregation for the versioned HTTP API."""

from fastapi import APIRouter, Security
from fastapi.security import HTTPBearer

from brew.api import capabilities, cookies, files, health, jobs, resolve

# Documents the runtime BearerAuthMiddleware in the OpenAPI snapshot. Runtime
# auth still happens in the middleware; auto_error=False keeps this dependency
# from changing the 401 response shape.
bearer_scheme = HTTPBearer(auto_error=False)

api_router = APIRouter(
    prefix="/v1", dependencies=[Security(bearer_scheme)]
)
api_router.include_router(capabilities.router, tags=["capabilities"])
api_router.include_router(health.router, tags=["health"])
api_router.include_router(jobs.router, tags=["jobs"])
api_router.include_router(resolve.router, tags=["resolve"])
api_router.include_router(cookies.router, tags=["xiaohongshu"])
api_router.include_router(files.router, tags=["files"])
