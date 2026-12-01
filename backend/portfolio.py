"""Single-worker portfolio host. Each browser gets an isolated analysis workspace."""
import asyncio
import secrets
from time import monotonic

from fastapi import FastAPI
from fastapi.responses import JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.requests import Request
from models.feature import session_feature_cache
from main import validation_router, dashboard_router, features_router, delete_missing_router
from pathlib import Path

assets = Path(__file__).parent / "dist"
app = FastAPI()
sessions = {}


@app.middleware("http")
async def route_analysis(request: Request, call_next):
    if not request.url.path.startswith("/api/"):
        return await call_next(request)
    now = monotonic()
    for key, (_, _, lock, touched) in list(sessions.items()):
        if now - touched > 900 and not lock.locked():
            sessions.pop(key)
    key = request.cookies.get("analysis")
    if key not in sessions:
        if len(sessions) >= 8:
            return JSONResponse({"detail": "Demo is busy. Please try again later."}, 503)
        key = secrets.token_urlsafe(32)
        workspace = FastAPI()
        workspace.state.portfolio = True
        sessions[key] = workspace, {}, asyncio.Lock(), now
    workspace, cache, lock, _ = sessions[key]
    sessions[key] = workspace, cache, lock, now
    async with lock:
        token = session_feature_cache.set(cache)
        try:
            # Bind the original API routes to this visitor's application state.
            request.scope["app"] = workspace
            response = await call_next(request)
        finally:
            session_feature_cache.reset(token)
    response.set_cookie("analysis", key, max_age=900, httponly=True, secure=request.url.scheme=="https", samesite="lax")
    return response


for router in (validation_router, dashboard_router, features_router, delete_missing_router):
    app.router.routes.extend(route for route in router.routes if route.path.startswith("/api/"))
if assets.exists():
    app.mount("/assets", StaticFiles(directory=assets / "assets"), name="assets")

    @app.get("/{path:path}")
    def frontend(path: str):
        return FileResponse(assets / "index.html")
