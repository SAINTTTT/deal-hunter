"""End to end against PostgreSQL: evaluation + delivery with real repositories.

Run: uv run pytest -m integration
"""

import asyncio
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from deal_hunter.adapters.db.repositories import PostgresPriceRepository
from deal_hunter.adapters.db.rule_repository import (
    PostgresAlertRepository,
    PostgresMappingRepository,
    PostgresRuleRepository,
)
from deal_hunter.domain.instruments import Instrument, Kind
from deal_hunter.domain.prices import Bar, Quote
from deal_hunter.domain.rules import PriceBelow, Rule, RuleState
from deal_hunter.services.evaluation import EvaluationService
from tests.fakes import FakeNotifier

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 1, 15, 0, tzinfo=UTC)
NVDA = Instrument("NVDA", Kind.CEDEAR)


def service(session_factory) -> tuple[EvaluationService, PostgresRuleRepository]:  # type: ignore[no-untyped-def]
    rules = PostgresRuleRepository(session_factory)
    svc = EvaluationService(
        rules=rules,
        alerts=PostgresAlertRepository(session_factory),
        prices=PostgresPriceRepository(session_factory),
        mappings=PostgresMappingRepository(session_factory),
        now=lambda: NOW,
        tz=ZoneInfo("America/Argentina/Buenos_Aires"),
    )
    return svc, rules


async def test_two_workers_evaluating_at_once_deliver_a_single_alert(session_factory) -> None:  # type: ignore[no-untyped-def]
    prices = PostgresPriceRepository(session_factory)
    close = Decimal(11000)
    await prices.upsert_bars(
        [Bar(NVDA, date(2026, 11, 30), close, close, close, close, Decimal(1))]
    )
    await prices.upsert_quotes([Quote(NVDA, Decimal(9000), NOW - timedelta(minutes=5))])
    svc_a, rules = service(session_factory)
    svc_b, _ = service(session_factory)
    await rules.add(Rule(owner_id=1, instrument=NVDA, condition=PriceBelow(Decimal(10000))))

    report_a, report_b = await asyncio.gather(svc_a.evaluate_all(), svc_b.evaluate_all())

    assert len(report_a.fired) + len(report_b.fired) == 1  # exactly one worker won
    notifier = FakeNotifier()
    delivered = await svc_a.deliver_pending(notifier)
    assert delivered.sent == 1 and len(notifier.sent) == 1
    assert (await svc_b.deliver_pending(notifier)).sent == 0  # already delivered
    (rule,) = await rules.list_for_owner(1)
    assert rule.state is RuleState.FIRED
