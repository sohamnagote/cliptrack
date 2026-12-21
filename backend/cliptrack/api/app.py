"""FastAPI application factory with lifespan, static frontend serving, and token enforcement."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from cliptrack.api.deps import AppRuntime
from cliptrack.api.routes import api_router, public_router
from cliptrack.config import AppConfig
from cliptrack.db import Database
from cliptrack.providers.graph_provider import GraphApiProvider
from cliptrack.providers.manager import ProviderManager
from cliptrack.providers.manual_provider import ManualProvider
from cliptrack.providers.session_provider import SessionProvider
from cliptrack.providers.ytdlp_provider import YtDlpProvider
from cliptrack.scheduler import TrackingScheduler
from cliptrack.secrets_store import SecretsStore
from cliptrack.updater.engine import UpdateEngine
from cliptrack.version import read_app_version

UPDATE_LOCK_WHITELIST: frozenset[str] = frozenset(
    {
        "/api/health",
        "/api/version",
        "/api/update/status",
        "/api/update/check",
        "/api/update/start",
        "/api/backup/export",
        "/api/app/quit",
    }
)


def create_app(
    config: AppConfig | None = None,
    *,
    db: Database | None = None,
    secrets: SecretsStore | None = None,
    updater: UpdateEngine | None = None,
    on_notify: Callable[[str, str], None] | None = None,
    start_scheduler: bool = True,
) -> FastAPI:
    """Create configured FastAPI app bound to ClipTrack runtime services."""
    cfg = config or AppConfig()
    database = db or Database(cfg.sqlite_url, db_path=cfg.db_path)
    sec = secrets or SecretsStore()

    session_prov = SessionProvider(sec, cfg.data_dir)
    ytdlp_prov = YtDlpProvider(sec)
    graph_prov = GraphApiProvider(sec)
    manual_prov = ManualProvider()

    manager = ProviderManager(
        session_provider=session_prov,
        ytdlp_provider=ytdlp_prov,
        graph_provider=graph_prov,
        manual_provider=manual_prov,
        on_notify=on_notify,
    )
    scheduler = TrackingScheduler(
        database,
        cfg,
        manager,
        on_notify=on_notify,
    )
    upd = updater or UpdateEngine(
        data_dir=cfg.data_dir,
        backups_dir=cfg.backups_dir,
        logs_dir=cfg.logs_dir,
        db_path=cfg.db_path,
        dev_mode=cfg.dev_mode,
        on_notify=on_notify,
    )
    runtime = AppRuntime(
        config=cfg,
        db=database,
        secrets=sec,
        providers=manager,
        scheduler=scheduler,
        updater=upd,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        if start_scheduler and not upd.status.is_locked:
            runtime.scheduler.start()
        try:
            yield
        finally:
            if start_scheduler:
                runtime.scheduler.shutdown()
            database.close()

    app = FastAPI(title="ClipTrack Local API", version=read_app_version(), lifespan=lifespan)

    @app.middleware("http")
    async def _update_lock_middleware(request: Any, call_next: Any) -> Any:
        path = request.url.path
        if (
            runtime.updater is not None
            and runtime.updater.status.is_locked
            and path.startswith("/api/")
            and path not in UPDATE_LOCK_WHITELIST
        ):
            runtime.scheduler.set_paused(True)
            return JSONResponse(
                status_code=426,
                content={
                    "detail": "Update required before ClipTrack can be used.",
                    "state": runtime.updater.status.state.value,
                    "current_version": runtime.updater.status.current_version,
                    "latest_version": runtime.updater.status.latest_version,
                },
            )
        return await call_next(request)

    @app.middleware("http")
    async def _timing_middleware(request: Any, call_next: Any) -> Any:
        import time as _time

        t0 = _time.perf_counter()
        response = await call_next(request)
        if request.method in ("POST", "PATCH", "PUT", "DELETE") and response.status_code < 400:
            runtime.cache_version += 1
            runtime.response_cache.clear()
        elapsed_ms = (_time.perf_counter() - t0) * 1000.0
        response.headers["X-Process-Time-Ms"] = f"{elapsed_ms:.2f}"
        return response
    app.state.runtime = runtime

    app.include_router(api_router)
    app.include_router(public_router)

    # Serve built Vite static files when not in Vite HMR dev mode
    dist_dir = cfg.frontend_dist_dir
    assets_dir = dist_dir / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa_fallback(full_path: str) -> FileResponse:
        if full_path.startswith("api/") or full_path == "api":
            raise HTTPException(status_code=404, detail="API route not found")
        if not dist_dir.is_dir():
            raise HTTPException(status_code=404, detail="Frontend bundle not built yet.")
        candidate = (dist_dir / full_path).resolve()
        if full_path and candidate.is_file() and dist_dir.resolve() in candidate.parents:
            return FileResponse(str(candidate))
        index_file = dist_dir / "index.html"
        if not index_file.is_file():
            raise HTTPException(status_code=404, detail="Frontend index.html missing.")
        return FileResponse(str(index_file))

    return app
