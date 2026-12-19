"""Pluggable LocationStrategy abstraction and cached provider-locations catalog."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from urnetwork_reroll.core.boundaries import Clock
from urnetwork_reroll.core.models import LocationOption
from urnetwork_reroll.core.urnetwork import URnetworkClient


@dataclass(frozen=True)
class LocationTarget:
    """Resolved location target for a single Roll."""

    location_id: str
    country_code: str
    label: str


@runtime_checkable
class LocationStrategy(Protocol):
    """Pluggable strategy returning the target location for each Roll."""

    async def next_location(self, roll_number: int) -> LocationTarget: ...


class UniformCountryLocationStrategy:
    """v1 strategy: targets the same country-level location_id for every Roll."""

    def __init__(self, country: LocationOption) -> None:
        self._target = LocationTarget(
            location_id=country.location_id,
            country_code=country.country_code,
            label=country.name,
        )

    async def next_location(self, roll_number: int) -> LocationTarget:
        return self._target


class ProviderLocationCatalog:
    """In-memory TTL cache for URnetwork's GET /network/provider-locations catalog."""

    def __init__(
        self,
        *,
        urnetwork: URnetworkClient,
        clock: Clock,
        ttl_seconds: float = 600.0,
    ) -> None:
        self._urnetwork = urnetwork
        self._clock = clock
        self._ttl_seconds = ttl_seconds
        self._cached_at: float | None = None
        self._countries: list[LocationOption] = []
        self._lock = asyncio.Lock()

    async def list_countries(self, *, force_refresh: bool = False) -> list[LocationOption]:
        now = self._clock.now()
        if (
            not force_refresh
            and self._cached_at is not None
            and (now - self._cached_at) < self._ttl_seconds
            and self._countries
        ):
            return list(self._countries)

        async with self._lock:
            now = self._clock.now()
            if (
                not force_refresh
                and self._cached_at is not None
                and (now - self._cached_at) < self._ttl_seconds
                and self._countries
            ):
                return list(self._countries)

            countries = await self._urnetwork.get_provider_locations()
            self._countries = countries
            self._cached_at = self._clock.now()
            return list(self._countries)

    async def resolve_country(self, country_code: str) -> LocationOption | None:
        normalized = country_code.strip().upper()
        if not normalized:
            return None
        countries = await self.list_countries()
        for option in countries:
            if option.country_code == normalized:
                return option
        return None
