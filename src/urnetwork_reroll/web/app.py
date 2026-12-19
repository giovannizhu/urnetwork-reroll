"""FastAPI application factory wiring the two confirmed seams and static SPA assets."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from urnetwork_reroll.core.boundaries import Clock, OutboundTransport, SystemClock
from urnetwork_reroll.core.hunt import HuntEngine
from urnetwork_reroll.core.locations import ProviderLocationCatalog
from urnetwork_reroll.core.screening import ScreeningPipeline
from urnetwork_reroll.core.transport_httpx import HttpxOutboundTransport
from urnetwork_reroll.core.urnetwork import URnetworkClient
from urnetwork_reroll.web.config import Settings, default_frontend_dist_dir
from urnetwork_reroll.web.guards import HuntConcurrencyGuard
from urnetwork_reroll.web.routes import router as api_router
from urnetwork_reroll.web.sessions import SessionRegistry


def _mount_frontend(app: FastAPI, dist_dir: Path) -> None:
    if not dist_dir.is_dir():
        return

    index_html = dist_dir / "index.html"
    if not index_html.is_file():
        return

    assets_dir = dist_dir / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="frontend-assets")

    resolved_dist = dist_dir.resolve()

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str):
        if full_path.startswith("api/") or full_path == "api":
            return JSONResponse(status_code=404, content={"detail": "Not Found"})

        if full_path:
            candidate = (resolved_dist / full_path).resolve()
            if resolved_dist in candidate.parents and candidate.is_file():
                return FileResponse(candidate)

        return FileResponse(index_html)


def create_app(
    *,
    transport: OutboundTransport | None = None,
    clock: Clock | None = None,
    settings: Settings | None = None,
) -> FastAPI:
    resolved_settings = settings or Settings.from_env()
    resolved_transport = transport or HttpxOutboundTransport()
    resolved_clock = clock or SystemClock()

    urnetwork = URnetworkClient(
        transport=resolved_transport,
        base_url=resolved_settings.urnetwork_api_base,
    )
    session_registry = SessionRegistry(
        urnetwork=urnetwork,
        clock=resolved_clock,
        idle_timeout_seconds=resolved_settings.session_idle_timeout_seconds,
        unload_grace_seconds=resolved_settings.unload_revoke_grace_seconds,
    )
    screening_pipeline = ScreeningPipeline(
        transport=resolved_transport,
        proxycheck_api_key=resolved_settings.proxycheck_api_key,
    )
    location_catalog = ProviderLocationCatalog(
        urnetwork=urnetwork,
        clock=resolved_clock,
    )
    hunt_engine = HuntEngine(
        urnetwork=urnetwork,
        screening=screening_pipeline,
        clock=resolved_clock,
    )
    concurrency_guard = HuntConcurrencyGuard(
        max_per_ip=resolved_settings.max_concurrent_hunts_per_ip,
        max_global=resolved_settings.max_concurrent_hunts_global,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        stop_event = asyncio.Event()
        reaper_task = asyncio.create_task(
            session_registry.run_reaper_loop(
                stop_event=stop_event,
                interval_seconds=resolved_settings.session_reaper_interval_seconds,
            )
        )
        try:
            yield
        finally:
            stop_event.set()
            reaper_task.cancel()
            try:
                await reaper_task
            except asyncio.CancelledError:
                pass
            await session_registry.revoke_all()

    app = FastAPI(
        title="URnetwork Residential Proxy Reroller",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.settings = resolved_settings
    app.state.transport = resolved_transport
    app.state.clock = resolved_clock
    app.state.urnetwork = urnetwork
    app.state.sessions = session_registry
    app.state.screening = screening_pipeline
    app.state.locations = location_catalog
    app.state.hunt_engine = hunt_engine
    app.state.concurrency_guard = concurrency_guard

    app.include_router(api_router)

    dist_dir = resolved_settings.frontend_dist_dir or default_frontend_dist_dir()
    _mount_frontend(app, dist_dir)

    return app


app = create_app()
