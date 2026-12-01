"""Interfaces the domain needs. Adapters implement them; the domain never imports adapters."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any, Protocol

from deal_hunter.domain.alerts import Alert
from deal_hunter.domain.instruments import Instrument
from deal_hunter.domain.llm import LlmResponse
from deal_hunter.domain.mapping import CedearUnderlying
from deal_hunter.domain.prices import Bar, FxSnapshot, Quote
from deal_hunter.domain.rules import Rule


class HistoryProvider(Protocol):
    """A source that only gives daily history (e.g. the US underlying stocks)."""

    async def get_daily_bars(self, instrument: Instrument) -> list[Bar]:
        """Daily history, oldest first. Raises if the source has no history for it."""
        ...


class MarketDataProvider(Protocol):
    async def get_quotes(self, instruments: Sequence[Instrument]) -> list[Quote]:
        """Latest price of each instrument.

        Instruments the source does not know are left out of the result (the caller
        compares and decides). A failing source raises, it never returns "nothing".
        """
        ...

    async def get_daily_bars(self, instrument: Instrument) -> list[Bar]:
        """Daily history, oldest first. Raises if the source has no history for it."""
        ...

    async def get_fx(self) -> list[FxSnapshot]:
        """Current CCL and MEP dollar."""
        ...


class PriceRepository(Protocol):
    async def upsert_bars(self, bars: Sequence[Bar]) -> None:
        """Store bars. Loading the same (instrument, day) again updates it (idempotent)."""
        ...

    async def get_bars(self, instrument: Instrument, limit: int | None = None) -> list[Bar]:
        """Oldest first. With `limit`, the latest `limit` bars (still oldest first)."""
        ...

    async def upsert_quotes(self, quotes: Sequence[Quote]) -> None: ...

    async def get_latest_quote(self, instrument: Instrument) -> Quote | None: ...

    async def add_fx(self, snapshots: Sequence[FxSnapshot]) -> None:
        """Append to our own dollar series. Exact duplicates (series, time) are ignored."""
        ...

    async def get_latest_fx(self, series: str) -> FxSnapshot | None: ...


class RuleRepository(Protocol):
    async def add(self, rule: Rule) -> Rule:
        """Store a new rule and return it with its id."""
        ...

    async def get(self, rule_id: int) -> Rule | None: ...

    async def list_for_owner(self, owner_id: int) -> list[Rule]: ...

    async def list_active(self) -> list[Rule]:
        """Every rule that is not muted (the ones the worker must evaluate)."""
        ...

    async def save(self, rule: Rule) -> None:
        """Persist the rule's state and last_fired_at."""
        ...

    async def delete(self, rule_id: int, owner_id: int) -> bool:
        """Delete a rule if it belongs to `owner_id`. False if not found or not theirs."""
        ...

    async def fire(self, rule: Rule, alert: Alert) -> Alert | None:
        """Atomically store the alert AND save the rule's new state.

        Returns None (and changes nothing) if an alert with the same dedupe_key already
        exists: that is how retries and concurrent workers stay idempotent.
        """
        ...


class AlertRepository(Protocol):
    async def pending(self) -> list[tuple[Alert, Rule]]:
        """Alerts not delivered yet, oldest first, with their rule."""
        ...

    async def mark_delivered(self, alert_id: int, at: datetime) -> None: ...


class MappingRepository(Protocol):
    async def add(self, mapping: CedearUnderlying) -> None:
        """Store a mapping. The same (cedear, valid_from) again replaces the ratio."""
        ...

    async def list_all(self) -> list[CedearUnderlying]: ...


class Notifier(Protocol):
    async def send(self, chat_id: int, text: str) -> None:
        """Deliver a message. Raises NotificationError if it was not delivered."""
        ...


class LlmClient(Protocol):
    """Provider-agnostic language model. Swapping Gemini for another vendor is a new adapter."""

    async def complete_json(
        self, system: str, user: str, json_schema: dict[str, Any] | None = None
    ) -> LlmResponse:
        """Ask for a JSON answer. `json_schema` is a hint for providers with structured output.

        The returned text is UNTRUSTED: the caller must parse and validate it.
        Raises LlmError if the call failed.
        """
        ...
