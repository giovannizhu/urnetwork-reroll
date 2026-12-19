"""HTTP routes for Session lifecycle and Proxy overview."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Annotated

import anyio
from fastapi import APIRouter, Body, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from starlette.types import Receive, Scope, Send

from urnetwork_reroll.core.boundaries import Clock
from urnetwork_reroll.core.hunt import HuntConfig, HuntEngine
from urnetwork_reroll.core.locations import (
    ProviderLocationCatalog,
    UniformCountryLocationStrategy,
)
from urnetwork_reroll.core.models import (
    CancelHuntResponse,
    HealthResponse,
    LocationsResponse,
    ProxyCheckResponse,
    ProxySummary,
    RevokeResponse,
    ServerLimits,
    SessionOverviewResponse,
)
from urnetwork_reroll.core.screening import ScreeningPipeline, resolve_proxy_url
from urnetwork_reroll.core.urnetwork import SessionExpiredError, URnetworkClient, URnetworkError
from urnetwork_reroll.web.config import Settings
from urnetwork_reroll.web.errors import error_response, from_urnetwork_error
from urnetwork_reroll.web.guards import (
    ConcurrencyLimitError,
    HuntConcurrencyGuard,
    resolve_client_ip,
)
from urnetwork_reroll.web.sessions import SessionRecord, SessionRegistry

SESSION_COOKIE_NAME = "urnetwork_session"

router = APIRouter(prefix="/api")


class _ManagedStreamingResponse(StreamingResponse):
    """StreamingResponse that guarantees body_iterator.aclose() on disconnect or error."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            aclose = getattr(self.body_iterator, "aclose", None)
            if aclose is not None:
                with anyio.CancelScope(shield=True):
                    await aclose()


class ConnectSessionRequest(BaseModel):
    auth_code: str


class ProxyCheckRequest(BaseModel):
    target_country: str | None = None


class StartHuntRequest(BaseModel):
    country_code: str = "US"
    max_rolls: int | None = None
    confirm_replace: bool = False
    revoke_on_success: bool = False


@router.get("/health", response_model=HealthResponse)
async def get_health(request: Request) -> HealthResponse:
    settings: Settings = request.app.state.settings
    return HealthResponse(status="ok", limits=settings.public_limits())


@router.get("/config", response_model=ServerLimits)
async def get_config(request: Request) -> ServerLimits:
    settings: Settings = request.app.state.settings
    return settings.public_limits()


def _should_set_secure_cookie(request: Request, settings: Settings) -> bool:
    if settings.cookie_secure is not None:
        return settings.cookie_secure
    if request.url.scheme == "https":
        return True
    forwarded_proto = request.headers.get("x-forwarded-proto", "")
    first_proto = forwarded_proto.split(",")[0].strip().lower()
    return first_proto == "https"


def _set_session_cookie(
    response: Response,
    request: Request,
    settings: Settings,
    session_key: str,
) -> None:
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=session_key,
        httponly=True,
        samesite="lax",
        path="/",
        secure=_should_set_secure_cookie(request, settings),
    )


def _clear_session_cookie(
    response: Response,
    request: Request,
    settings: Settings,
) -> None:
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=_should_set_secure_cookie(request, settings),
    )


def _overview_response(
    *,
    connected: bool,
    proxies: list[ProxySummary],
    settings: Settings,
) -> SessionOverviewResponse:
    return SessionOverviewResponse(
        connected=connected,
        proxy_count=len(proxies),
        proxies=proxies,
        pro_multi_proxy_blocked=len(proxies) > 1,
        limits=settings.public_limits(),
    )


async def _lookup_active_session(
    request: Request,
    response: Response,
) -> SessionRecord | None:
    settings: Settings = request.app.state.settings
    sessions: SessionRegistry = request.app.state.sessions
    session_key = request.cookies.get(SESSION_COOKIE_NAME)
    record = await sessions.get_active(session_key, touch=True)
    if record is None and session_key:
        _clear_session_cookie(response, request, settings)
    return record


async def _require_active_session(
    request: Request,
) -> tuple[SessionRecord | None, Response | None]:
    settings: Settings = request.app.state.settings
    sessions: SessionRegistry = request.app.state.sessions
    session_key = request.cookies.get(SESSION_COOKIE_NAME)
    record = await sessions.get_active(session_key, touch=True)
    if record is None:
        err = error_response(
            "SESSION_EXPIRED",
            "Session has expired or is not connected.",
            status_code=401,
        )
        if session_key:
            _clear_session_cookie(err, request, settings)
        return None, err
    return record, None


def _handle_upstream_session_expired(
    request: Request,
    session_key: str,
) -> Response:
    settings: Settings = request.app.state.settings
    sessions: SessionRegistry = request.app.state.sessions
    sessions.evict(session_key)
    err = error_response(
        "SESSION_EXPIRED",
        "Session has expired or was revoked upstream.",
        status_code=401,
    )
    _clear_session_cookie(err, request, settings)
    return err


@router.post("/sessions", response_model=SessionOverviewResponse)
async def create_session(
    payload: ConnectSessionRequest,
    request: Request,
    response: Response,
) -> SessionOverviewResponse | Response:
    settings: Settings = request.app.state.settings
    urnetwork: URnetworkClient = request.app.state.urnetwork
    sessions: SessionRegistry = request.app.state.sessions

    auth_code = payload.auth_code.strip()
    if not auth_code:
        return error_response(
            "INVALID_AUTH_CODE",
            "Auth Code is required.",
            status_code=400,
        )

    existing_key = request.cookies.get(SESSION_COOKIE_NAME)
    if existing_key:
        await sessions.revoke(existing_key)

    try:
        redeemed = await urnetwork.redeem_auth_code(auth_code)
    except URnetworkError as exc:
        return from_urnetwork_error(exc)

    record = sessions.create(
        by_jwt=redeemed.by_jwt,
        upstream_session_id=redeemed.upstream_session_id,
    )

    try:
        proxies = await urnetwork.list_proxies(record.by_jwt)
    except URnetworkError as exc:
        await sessions.revoke(record.session_key)
        return from_urnetwork_error(exc)

    _set_session_cookie(response, request, settings, record.session_key)
    return _overview_response(connected=True, proxies=proxies, settings=settings)


@router.get("/sessions/current", response_model=SessionOverviewResponse)
async def get_current_session(
    request: Request,
    response: Response,
) -> SessionOverviewResponse | Response:
    settings: Settings = request.app.state.settings
    urnetwork: URnetworkClient = request.app.state.urnetwork
    sessions: SessionRegistry = request.app.state.sessions

    record = await _lookup_active_session(request, response)
    if record is None:
        return _overview_response(connected=False, proxies=[], settings=settings)

    try:
        proxies = await urnetwork.list_proxies(record.by_jwt)
    except SessionExpiredError:
        sessions.evict(record.session_key)
        _clear_session_cookie(response, request, settings)
        return _overview_response(connected=False, proxies=[], settings=settings)
    except URnetworkError as exc:
        return from_urnetwork_error(exc)

    return _overview_response(connected=True, proxies=proxies, settings=settings)


@router.post("/sessions/revoke", response_model=RevokeResponse)
async def revoke_session(
    request: Request,
    response: Response,
    reason: str | None = None,
) -> RevokeResponse:
    settings: Settings = request.app.state.settings
    sessions: SessionRegistry = request.app.state.sessions

    session_key = request.cookies.get(SESSION_COOKIE_NAME)
    if reason == "unload":
        if session_key:
            await sessions.schedule_unload_revoke(session_key)
        return RevokeResponse(revoked=True)

    if session_key:
        await sessions.revoke(session_key)

    _clear_session_cookie(response, request, settings)
    return RevokeResponse(revoked=True)


@router.post("/proxy/check", response_model=ProxyCheckResponse)
async def check_current_proxy(
    request: Request,
    payload: Annotated[ProxyCheckRequest | None, Body()] = None,
) -> ProxyCheckResponse | Response:
    urnetwork: URnetworkClient = request.app.state.urnetwork
    screening: ScreeningPipeline = request.app.state.screening

    record, err = await _require_active_session(request)
    if err is not None or record is None:
        return err  # type: ignore[return-value]

    try:
        proxies = await urnetwork.list_proxies(record.by_jwt)
    except SessionExpiredError:
        return _handle_upstream_session_expired(request, record.session_key)
    except URnetworkError as exc:
        return from_urnetwork_error(exc)

    if len(proxies) == 0:
        return error_response(
            "NO_ACTIVE_PROXY",
            "No active Proxy is attached to this Session.",
            status_code=404,
        )

    if len(proxies) > 1:
        return error_response(
            "PRO_MULTI_PROXY_UNSUPPORTED",
            "Multiple active Proxies detected; only single-Proxy free-plan flows are supported.",
            status_code=409,
        )

    proxy = proxies[0]
    proxy_url = resolve_proxy_url(proxy)
    if not proxy_url:
        return error_response(
            "UPSTREAM_ERROR",
            "Active Proxy does not expose a usable proxy URL.",
            status_code=502,
        )

    target_country = payload.target_country if payload is not None else None
    report = await screening.evaluate(
        proxy_url,
        target_country=target_country,
        run_all_diagnostics=True,
    )
    return ProxyCheckResponse(proxy=proxy, report=report)


@router.get("/locations", response_model=LocationsResponse)
async def get_locations(request: Request) -> LocationsResponse | Response:
    settings: Settings = request.app.state.settings
    locations: ProviderLocationCatalog = request.app.state.locations

    try:
        countries = await locations.list_countries()
    except URnetworkError as exc:
        return from_urnetwork_error(exc)

    return LocationsResponse(
        countries=countries,
        default_country_code="US",
        limits=settings.public_limits(),
    )


@router.post("/hunts")
async def start_hunt(
    payload: StartHuntRequest,
    request: Request,
) -> Response:
    settings: Settings = request.app.state.settings
    urnetwork: URnetworkClient = request.app.state.urnetwork
    sessions: SessionRegistry = request.app.state.sessions
    locations: ProviderLocationCatalog = request.app.state.locations

    record, err = await _require_active_session(request)
    if err is not None or record is None:
        return err  # type: ignore[return-value]

    max_rolls = payload.max_rolls if payload.max_rolls is not None else settings.max_rolls_default
    if max_rolls < 1:
        return error_response(
            "INVALID_MAX_ROLLS",
            "max_rolls must be at least 1.",
            status_code=422,
        )
    if max_rolls > settings.max_rolls_hard_limit:
        return error_response(
            "MAX_ROLLS_EXCEEDED",
            (
                f"Requested max_rolls ({max_rolls}) exceeds server limit "
                f"({settings.max_rolls_hard_limit})."
            ),
            status_code=422,
        )

    try:
        country = await locations.resolve_country(payload.country_code)
    except URnetworkError as exc:
        return from_urnetwork_error(exc)

    if country is None:
        return error_response(
            "INVALID_COUNTRY",
            f"Unsupported or unknown target country: {payload.country_code!r}.",
            status_code=422,
        )

    try:
        proxies = await urnetwork.list_proxies(record.by_jwt)
    except SessionExpiredError:
        return _handle_upstream_session_expired(request, record.session_key)
    except URnetworkError as exc:
        return from_urnetwork_error(exc)

    if len(proxies) > 1:
        return error_response(
            "PRO_MULTI_PROXY_UNSUPPORTED",
            "Multiple active Proxies detected; automatic replacement is blocked.",
            status_code=409,
        )

    if len(proxies) == 1 and not payload.confirm_replace:
        return error_response(
            "CONFIRM_REPLACE_REQUIRED",
            "Explicit confirmation is required before replacing your existing Proxy.",
            status_code=409,
        )

    concurrency_guard: HuntConcurrencyGuard = request.app.state.concurrency_guard
    client_ip = resolve_client_ip(
        request,
        trust_cf_connecting_ip=settings.trust_cf_connecting_ip,
    )
    try:
        slot = concurrency_guard.acquire(client_ip)
    except ConcurrencyLimitError as exc:
        return error_response(exc.error_code, exc.message, status_code=429)

    try:
        hunt_engine: HuntEngine = request.app.state.hunt_engine
        clock: Clock = request.app.state.clock
        strategy = UniformCountryLocationStrategy(country)
        config = HuntConfig(
            country_code=country.country_code,
            country_name=country.name,
            max_rolls=max_rolls,
            revoke_on_success=payload.revoke_on_success,
        )

        cancel_event = asyncio.Event()
        stream_done = asyncio.Event()
        sessions.register_hunt(record.session_key, cancel_event)

        queue: asyncio.Queue[tuple[str, bool] | None] = asyncio.Queue()

        async def _run_hunt() -> None:
            try:
                async for event in hunt_engine.run(
                    by_jwt=record.by_jwt,
                    location_strategy=strategy,
                    config=config,
                    initial_proxies=proxies,
                    cancel_event=cancel_event,
                ):
                    sessions.touch(record.session_key)
                    chunk = f"event: {event.event}\ndata: {json.dumps(event.data)}\n\n"
                    await queue.put((chunk, event.event == "hunt_succeeded"))
            except asyncio.CancelledError:
                raise
            except Exception:
                err_payload = {
                    "error_code": "UPSTREAM_ERROR",
                    "message": "Unexpected error while running Hunt.",
                }
                await queue.put(
                    (f"event: hunt_error\ndata: {json.dumps(err_payload)}\n\n", False)
                )
            finally:
                stream_done.set()
                await queue.put(None)

        async def _keepalive_loop() -> None:
            try:
                while not stream_done.is_set():
                    elapsed = await clock.sleep(15.0, cancel_event=stream_done)
                    if not elapsed or stream_done.is_set():
                        break
                    sessions.touch(record.session_key)
                    await queue.put((": keepalive\n\n", False))
            except asyncio.CancelledError:
                pass

        async def event_stream() -> AsyncIterator[str]:
            hunt_task = asyncio.create_task(_run_hunt())
            keepalive_task = asyncio.create_task(_keepalive_loop())
            revoke_after_success = False
            session_revoked = False

            async def _revoke_if_needed() -> None:
                nonlocal session_revoked
                if not revoke_after_success or session_revoked:
                    return
                session_revoked = True
                revoke_task = asyncio.create_task(sessions.revoke(record.session_key))
                with anyio.CancelScope(shield=True):
                    await asyncio.shield(revoke_task)

            try:
                while True:
                    if await request.is_disconnected():
                        cancel_event.set()
                    item = await queue.get()
                    if item is None:
                        break
                    chunk, is_success = item
                    if is_success and payload.revoke_on_success:
                        revoke_after_success = True
                    yield chunk
                    if revoke_after_success and not session_revoked:
                        await _revoke_if_needed()
            except (asyncio.CancelledError, GeneratorExit):
                cancel_event.set()
                raise
            finally:
                try:
                    cancel_event.set()
                    stream_done.set()
                    sessions.unregister_hunt(record.session_key, cancel_event)
                    for task in (keepalive_task, hunt_task):
                        if not task.done():
                            task.cancel()
                    with anyio.CancelScope(shield=True):
                        await asyncio.gather(keepalive_task, hunt_task, return_exceptions=True)
                finally:
                    try:
                        await _revoke_if_needed()
                    finally:
                        slot.release()

        return _ManagedStreamingResponse(
            event_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )
    except Exception:
        slot.release()
        raise


@router.post("/hunts/cancel", response_model=CancelHuntResponse)
async def cancel_hunt(request: Request) -> CancelHuntResponse | Response:
    sessions: SessionRegistry = request.app.state.sessions

    record, err = await _require_active_session(request)
    if err is not None or record is None:
        return err  # type: ignore[return-value]

    cancelled = sessions.cancel_hunt(record.session_key)
    return CancelHuntResponse(cancelled=cancelled)
