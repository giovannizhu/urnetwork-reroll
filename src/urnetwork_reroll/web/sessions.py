"""Ephemeral in-memory Session registry with Clock-driven idle & unload revocation (ADR-0002)."""

from __future__ import annotations

import asyncio
import secrets
from dataclasses import dataclass, field

from urnetwork_reroll.core.boundaries import Clock
from urnetwork_reroll.core.urnetwork import URnetworkClient


@dataclass
class SessionRecord:
    """Active in-memory Session keyed by an opaque cookie token."""

    session_key: str
    by_jwt: str = field(repr=False)
    upstream_session_id: str | None
    created_at: float
    last_active_at: float


class SessionRegistry:
    """RAM-only Session store with explicit, unload, and idle-timeout upstream revocation."""

    def __init__(
        self,
        *,
        urnetwork: URnetworkClient,
        clock: Clock,
        idle_timeout_seconds: int = 900,
        unload_grace_seconds: float = 2.0,
    ) -> None:
        self._urnetwork = urnetwork
        self._clock = clock
        self._idle_timeout_seconds = idle_timeout_seconds
        self._unload_grace_seconds = unload_grace_seconds
        self._sessions: dict[str, SessionRecord] = {}
        self._pending_unloads: dict[str, tuple[asyncio.Event, asyncio.Task[None]]] = {}
        self._active_hunts: dict[str, asyncio.Event] = {}

    def create(self, *, by_jwt: str, upstream_session_id: str | None) -> SessionRecord:
        now = self._clock.now()
        session_key = secrets.token_urlsafe(32)
        record = SessionRecord(
            session_key=session_key,
            by_jwt=by_jwt,
            upstream_session_id=upstream_session_id,
            created_at=now,
            last_active_at=now,
        )
        self._sessions[session_key] = record
        return record

    def _cancel_pending_unload(self, session_key: str) -> None:
        pending = self._pending_unloads.pop(session_key, None)
        if pending is None:
            return
        cancel_event, task = pending
        cancel_event.set()
        if not task.done() and task is not asyncio.current_task():
            task.cancel()

    async def get_active(
        self,
        session_key: str | None,
        *,
        touch: bool = True,
    ) -> SessionRecord | None:
        if not session_key:
            return None
        record = self._sessions.get(session_key)
        if record is None:
            return None
        now = self._clock.now()
        if now - record.last_active_at >= self._idle_timeout_seconds:
            await self.revoke(session_key)
            return None
        if touch:
            self._cancel_pending_unload(session_key)
            record.last_active_at = now
        return record

    def evict(self, session_key: str | None) -> None:
        if session_key:
            self._cancel_pending_unload(session_key)
            self.cancel_hunt(session_key)
            self._sessions.pop(session_key, None)

    def touch(self, session_key: str | None) -> None:
        if not session_key:
            return
        record = self._sessions.get(session_key)
        if record is not None:
            record.last_active_at = self._clock.now()

    def register_hunt(self, session_key: str, cancel_event: asyncio.Event) -> None:
        existing = self._active_hunts.get(session_key)
        if existing is not None and existing is not cancel_event:
            existing.set()
        self._active_hunts[session_key] = cancel_event

    def unregister_hunt(self, session_key: str, cancel_event: asyncio.Event) -> None:
        if self._active_hunts.get(session_key) is cancel_event:
            self._active_hunts.pop(session_key, None)

    def cancel_hunt(self, session_key: str | None) -> bool:
        if not session_key:
            return False
        event = self._active_hunts.get(session_key)
        if event is None:
            return False
        event.set()
        return True

    async def schedule_unload_revoke(self, session_key: str | None) -> bool:
        """Schedule revocation after a short grace window so page refreshes stay alive."""
        if not session_key or session_key not in self._sessions:
            return True
        if self._unload_grace_seconds <= 0:
            return await self.revoke(session_key)

        self._cancel_pending_unload(session_key)
        cancel_event = asyncio.Event()
        deadline = self._clock.now() + self._unload_grace_seconds

        async def _delayed_revoke() -> None:
            try:
                remaining = deadline - self._clock.now()
                elapsed = True
                if remaining > 0:
                    elapsed = await self._clock.sleep(
                        remaining,
                        cancel_event=cancel_event,
                    )
                if elapsed and not cancel_event.is_set():
                    await self.revoke(session_key)
            except asyncio.CancelledError:
                pass
            finally:
                current = self._pending_unloads.get(session_key)
                if current is not None and current[0] is cancel_event:
                    self._pending_unloads.pop(session_key, None)

        task = asyncio.create_task(_delayed_revoke())
        self._pending_unloads[session_key] = (cancel_event, task)
        await asyncio.sleep(0)
        return True

    async def revoke(self, session_key: str | None) -> bool:
        if not session_key:
            return True
        self._cancel_pending_unload(session_key)
        self.cancel_hunt(session_key)
        self._active_hunts.pop(session_key, None)
        record = self._sessions.pop(session_key, None)
        if record is None:
            return True
        try:
            await self._urnetwork.revoke_session(
                record.by_jwt,
                record.upstream_session_id,
            )
        except Exception:
            # Session is already erased from RAM; never surface raw upstream errors or secrets.
            pass
        return True

    async def reap_idle_sessions(self) -> int:
        now = self._clock.now()
        expired_keys = [
            key
            for key, record in list(self._sessions.items())
            if now - record.last_active_at >= self._idle_timeout_seconds
        ]
        for key in expired_keys:
            await self.revoke(key)
        return len(expired_keys)

    async def revoke_all(self) -> int:
        for key in list(self._pending_unloads.keys()):
            self._cancel_pending_unload(key)
        keys = list(self._sessions.keys())
        for key in keys:
            await self.revoke(key)
        return len(keys)

    async def run_reaper_loop(
        self,
        stop_event: asyncio.Event,
        interval_seconds: float = 30.0,
    ) -> None:
        while not stop_event.is_set():
            elapsed = await self._clock.sleep(interval_seconds, cancel_event=stop_event)
            if not elapsed or stop_event.is_set():
                break
            await self.reap_idle_sessions()

    def active_count(self) -> int:
        return len(self._sessions)
