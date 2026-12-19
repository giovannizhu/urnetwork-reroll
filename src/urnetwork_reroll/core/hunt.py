"""Framework-agnostic async Hunt engine (zero web imports)."""

from __future__ import annotations

import asyncio
import contextlib
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

from urnetwork_reroll.core.boundaries import Clock
from urnetwork_reroll.core.locations import LocationStrategy
from urnetwork_reroll.core.models import ExitReport, HuntEvent, ProxySummary, StageOutcome
from urnetwork_reroll.core.screening import ScreeningPipeline, resolve_proxy_url
from urnetwork_reroll.core.urnetwork import (
    RateLimitedError,
    SessionExpiredError,
    URnetworkClient,
    URnetworkError,
)

DEFAULT_WARMUP_SECONDS: float = 6.0
RATE_LIMIT_COOLDOWN_SECONDS: int = 65


@dataclass(frozen=True)
class HuntConfig:
    """Immutable configuration for a single Hunt execution."""

    country_code: str
    country_name: str
    max_rolls: int = 15
    revoke_on_success: bool = False
    warmup_seconds: float = DEFAULT_WARMUP_SECONDS
    rate_limit_cooldown_seconds: int = RATE_LIMIT_COOLDOWN_SECONDS
    hunt_id: str = field(default_factory=lambda: str(uuid.uuid4()))


class HuntEngine:
    """Coordinates Rolls: delete-then-create with Single-Exit Lock, warmup, screening, cooldowns."""

    def __init__(
        self,
        *,
        urnetwork: URnetworkClient,
        screening: ScreeningPipeline,
        clock: Clock,
    ) -> None:
        self._urnetwork = urnetwork
        self._screening = screening
        self._clock = clock

    async def run(
        self,
        *,
        by_jwt: str,
        location_strategy: LocationStrategy,
        config: HuntConfig,
        initial_proxies: list[ProxySummary] | None = None,
        cancel_event: asyncio.Event | None = None,
    ) -> AsyncIterator[HuntEvent]:
        if initial_proxies is None:
            try:
                proxies = await self._urnetwork.list_proxies(by_jwt)
            except SessionExpiredError as exc:
                yield HuntEvent(
                    event="hunt_error",
                    data={"error_code": exc.error_code, "message": exc.message},
                )
                return
            except URnetworkError as exc:
                yield HuntEvent(
                    event="hunt_error",
                    data={"error_code": exc.error_code, "message": exc.message},
                )
                return
        else:
            proxies = list(initial_proxies)

        if len(proxies) > 1:
            yield HuntEvent(
                event="hunt_error",
                data={
                    "error_code": "PRO_MULTI_PROXY_UNSUPPORTED",
                    "message": (
                        "Multiple active Proxies detected; automatic replacement is blocked."
                    ),
                },
            )
            return

        active_client_id: str | None = proxies[0].client_id if len(proxies) == 1 else None

        yield HuntEvent(
            event="hunt_started",
            data={
                "hunt_id": config.hunt_id,
                "country_code": config.country_code,
                "country_name": config.country_name,
                "max_rolls": config.max_rolls,
                "revoke_on_success": config.revoke_on_success,
            },
        )

        rolls_attempted = 0

        for roll_number in range(1, config.max_rolls + 1):
            if cancel_event is not None and cancel_event.is_set():
                yield HuntEvent(
                    event="hunt_cancelled",
                    data={"rolls_attempted": rolls_attempted},
                )
                return

            target = await location_strategy.next_location(roll_number)
            yield HuntEvent(
                event="roll_started",
                data={
                    "roll_number": roll_number,
                    "max_rolls": config.max_rolls,
                    "location_id": target.location_id,
                    "location_label": target.label,
                },
            )

            yield HuntEvent(
                event="roll_progress",
                data={
                    "roll_number": roll_number,
                    "max_rolls": config.max_rolls,
                    "phase": "creating_proxy",
                },
            )

            # Delete previous Proxy before creating replacement (free-plan 1-Proxy limit).
            if active_client_id:
                try:
                    await self._urnetwork.remove_client(by_jwt, active_client_id)
                except SessionExpiredError as exc:
                    yield HuntEvent(
                        event="hunt_error",
                        data={"error_code": exc.error_code, "message": exc.message},
                    )
                    return
                except URnetworkError as exc:
                    rolls_attempted = roll_number
                    yield HuntEvent(
                        event="roll_result",
                        data={
                            "roll_number": roll_number,
                            "max_rolls": config.max_rolls,
                            "passed": False,
                            "error": exc.message,
                        },
                    )
                    continue
                active_client_id = None

            # Create replacement Proxy with SINGLE_EXIT_PROFILE, handling 5/min rate limit.
            created_client_id: str | None = None
            roll_create_error: str | None = None
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    yield HuntEvent(
                        event="hunt_cancelled",
                        data={"rolls_attempted": rolls_attempted},
                    )
                    return
                try:
                    created_client_id = await self._urnetwork.create_proxy_client(
                        by_jwt,
                        target.location_id,
                        description=f"HTTPS proxy · {target.label}",
                    )
                    break
                except RateLimitedError as exc:
                    cooldown = config.rate_limit_cooldown_seconds
                    yield HuntEvent(
                        event="rate_limited",
                        data={
                            "roll_number": roll_number,
                            "cooldown_seconds": cooldown,
                            "message": exc.message,
                        },
                    )
                    completed = await self._clock.sleep(
                        cooldown,
                        cancel_event=cancel_event,
                    )
                    if not completed or (cancel_event is not None and cancel_event.is_set()):
                        yield HuntEvent(
                            event="hunt_cancelled",
                            data={"rolls_attempted": rolls_attempted},
                        )
                        return
                except SessionExpiredError as exc:
                    yield HuntEvent(
                        event="hunt_error",
                        data={"error_code": exc.error_code, "message": exc.message},
                    )
                    return
                except URnetworkError as exc:
                    roll_create_error = exc.message
                    break

            if roll_create_error is not None:
                rolls_attempted = roll_number
                yield HuntEvent(
                    event="roll_result",
                    data={
                        "roll_number": roll_number,
                        "max_rolls": config.max_rolls,
                        "passed": False,
                        "error": roll_create_error,
                    },
                )
                continue

            if created_client_id:
                active_client_id = created_client_id

            # Brief warmup wait via Clock seam so the new Proxy comes online.
            yield HuntEvent(
                event="roll_progress",
                data={
                    "roll_number": roll_number,
                    "max_rolls": config.max_rolls,
                    "phase": "warming_up",
                    "warmup_seconds": config.warmup_seconds,
                },
            )
            warmed = await self._clock.sleep(
                config.warmup_seconds,
                cancel_event=cancel_event,
            )
            if not warmed or (cancel_event is not None and cancel_event.is_set()):
                yield HuntEvent(
                    event="hunt_cancelled",
                    data={"rolls_attempted": rolls_attempted},
                )
                return

            # Fetch active Proxy details to resolve https_proxy_url / http_basic_url.
            try:
                current_proxies = await self._urnetwork.list_proxies(by_jwt)
            except SessionExpiredError as exc:
                yield HuntEvent(
                    event="hunt_error",
                    data={"error_code": exc.error_code, "message": exc.message},
                )
                return
            except URnetworkError as exc:
                rolls_attempted = roll_number
                yield HuntEvent(
                    event="roll_result",
                    data={
                        "roll_number": roll_number,
                        "max_rolls": config.max_rolls,
                        "passed": False,
                        "error": exc.message,
                    },
                )
                continue

            proxy = self._select_proxy(current_proxies, created_client_id)
            if proxy is None:
                rolls_attempted = roll_number
                yield HuntEvent(
                    event="roll_result",
                    data={
                        "roll_number": roll_number,
                        "max_rolls": config.max_rolls,
                        "passed": False,
                        "error": "Created Proxy was not returned by URnetwork.",
                    },
                )
                continue

            active_client_id = proxy.client_id
            proxy_url = resolve_proxy_url(proxy)
            if not proxy_url:
                rolls_attempted = roll_number
                yield HuntEvent(
                    event="roll_result",
                    data={
                        "roll_number": roll_number,
                        "max_rolls": config.max_rolls,
                        "passed": False,
                        "proxy": proxy.model_dump(),
                        "error": "Created Proxy does not expose a usable proxy URL.",
                    },
                )
                continue

            # Screen Exit in Hunt mode (run_all_diagnostics=False -> short-circuits on fail).
            report: ExitReport | None = None
            async for item in self._screen_with_progress(
                roll_number=roll_number,
                max_rolls=config.max_rolls,
                proxy_url=proxy_url,
                target_country=target.country_code,
            ):
                if isinstance(item, HuntEvent):
                    yield item
                else:
                    report = item
            assert report is not None

            rolls_attempted = roll_number
            yield HuntEvent(
                event="roll_result",
                data={
                    "roll_number": roll_number,
                    "max_rolls": config.max_rolls,
                    "passed": report.passed,
                    "proxy": proxy.model_dump(),
                    "report": report.model_dump(),
                },
            )

            if report.passed:
                yield HuntEvent(
                    event="hunt_succeeded",
                    data={
                        "roll_number": roll_number,
                        "proxy": proxy.model_dump(),
                        "report": report.model_dump(),
                        "session_revoked": config.revoke_on_success,
                    },
                )
                return

        yield HuntEvent(
            event="hunt_exhausted",
            data={
                "rolls_attempted": rolls_attempted,
                "max_rolls": config.max_rolls,
            },
        )

    async def _screen_with_progress(
        self,
        *,
        roll_number: int,
        max_rolls: int,
        proxy_url: str,
        target_country: str | None,
    ) -> AsyncIterator[HuntEvent | ExitReport]:
        progress_queue: asyncio.Queue[HuntEvent | None] = asyncio.Queue()

        async def _on_stage_event(
            stage_name: str,
            stage_status: str,
            outcome: StageOutcome | None,
        ) -> None:
            payload: dict[str, Any] = {
                "roll_number": roll_number,
                "max_rolls": max_rolls,
                "phase": "screening_stage",
                "stage": stage_name,
                "stage_status": stage_status,
            }
            if outcome is not None:
                ip = outcome.data.get("ip")
                if isinstance(ip, str) and ip.strip():
                    payload["ip"] = ip.strip()
            await progress_queue.put(HuntEvent(event="roll_progress", data=payload))

        async def _run_screening() -> ExitReport:
            try:
                return await self._screening.evaluate(
                    proxy_url,
                    target_country=target_country,
                    run_all_diagnostics=False,
                    on_stage_event=_on_stage_event,
                )
            finally:
                await progress_queue.put(None)

        screening_task = asyncio.create_task(_run_screening())
        try:
            while True:
                progress_event = await progress_queue.get()
                if progress_event is None:
                    break
                yield progress_event
            yield await screening_task
        except BaseException:
            if not screening_task.done():
                screening_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await screening_task
            raise

    @staticmethod
    def _select_proxy(
        proxies: list[ProxySummary],
        created_client_id: str | None,
    ) -> ProxySummary | None:
        if created_client_id:
            for item in proxies:
                if item.client_id == created_client_id:
                    return item
        return proxies[0] if proxies else None
