"""Fake Clock / Sleep boundary for deterministic timeout and cooldown tests."""

from __future__ import annotations

import asyncio


class FakeClock:
    """Deterministic virtual clock supporting manual time advancement and cancellation."""

    def __init__(self, start: float = 1_000.0) -> None:
        self._now = float(start)
        self._waiters: list[tuple[float, asyncio.Future[None]]] = []
        self.sleep_calls: list[float] = []

    def now(self) -> float:
        return self._now

    async def sleep(
        self,
        seconds: float,
        *,
        cancel_event: asyncio.Event | None = None,
    ) -> bool:
        self.sleep_calls.append(seconds)
        if cancel_event is not None and cancel_event.is_set():
            return False
        if seconds <= 0:
            return True

        loop = asyncio.get_running_loop()
        wake_fut: asyncio.Future[None] = loop.create_future()
        wake_at = self._now + seconds
        self._waiters.append((wake_at, wake_fut))

        if cancel_event is None:
            try:
                await wake_fut
                return True
            finally:
                self._remove_waiter(wake_fut)

        cancel_task = asyncio.create_task(cancel_event.wait())
        try:
            done, _ = await asyncio.wait(
                {wake_fut, cancel_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            if wake_fut in done and not wake_fut.cancelled():
                return True
            return False
        finally:
            self._remove_waiter(wake_fut)
            if not cancel_task.done():
                cancel_task.cancel()
                try:
                    await cancel_task
                except asyncio.CancelledError:
                    pass

    async def advance(self, seconds: float) -> None:
        """Advance virtual time and wake all sleepers whose deadline has elapsed."""
        self._now += seconds
        ready: list[asyncio.Future[None]] = []
        remaining: list[tuple[float, asyncio.Future[None]]] = []
        for wake_at, fut in self._waiters:
            if fut.done():
                continue
            if wake_at <= self._now:
                ready.append(fut)
            else:
                remaining.append((wake_at, fut))
        self._waiters = remaining
        for fut in ready:
            if not fut.done():
                fut.set_result(None)
        # Allow woken background coroutines to run deterministically.
        for _ in range(5):
            await asyncio.sleep(0)

    def _remove_waiter(self, target: asyncio.Future[None]) -> None:
        self._waiters = [(t, f) for t, f in self._waiters if f is not target]
