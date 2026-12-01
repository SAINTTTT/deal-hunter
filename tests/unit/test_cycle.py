from datetime import UTC, date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from deal_hunter.adapters.providers.fake import FakeProvider
from deal_hunter.domain.alerts import Alert, dedupe_key
from deal_hunter.domain.instruments import Instrument, Kind
from deal_hunter.domain.mapping import CedearUnderlying
from deal_hunter.domain.rules import Basis, PriceBelow, Rule, RuleState
from deal_hunter.services.cycle import Cycle, needed_underlyings
from deal_hunter.services.evaluation import EvaluationService
from deal_hunter.services.sync import HistorySyncService, PriceSyncService
from tests.fakes import (
    FakeNotifier,
    InMemoryMappingRepository,
    InMemoryPriceRepository,
    InMemoryRuleStore,
)

ART = ZoneInfo("America/Argentina/Buenos_Aires")
NOW = datetime(2026, 12, 1, 15, 0, tzinfo=UTC)
TODAY = date(2026, 12, 1)
NVDA = Instrument("NVDA", Kind.CEDEAR)
NVDA_US = Instrument("NVDA", Kind.US_STOCK)
AAPL = Instrument("AAPL", Kind.CEDEAR)
MAPPINGS = [CedearUnderlying(NVDA, NVDA_US, Decimal(24), date(2025, 1, 1))]
D = Decimal


class Setup:
    def __init__(self, provider: FakeProvider | None = None) -> None:
        self.store = InMemoryRuleStore()
        self.prices = InMemoryPriceRepository()
        self.mappings = InMemoryMappingRepository(MAPPINGS)
        self.notifier = FakeNotifier()
        self.provider = provider or FakeProvider(today=TODAY, now=lambda: NOW)
        evaluation = EvaluationService(
            self.store, self.store, self.prices, self.mappings, lambda: NOW, ART
        )
        self.cycle = Cycle(
            price_sync=PriceSyncService(self.provider, self.prices, [NVDA]),
            us_sync=HistorySyncService(self.provider, self.prices),
            rules=self.store,
            mappings=self.mappings,
            evaluation=evaluation,
            notifier=self.notifier,
            now=lambda: NOW,
            tz=ART,
        )


async def test_a_full_cycle_syncs_evaluates_and_delivers() -> None:
    s = Setup()
    await s.store.add(Rule(7, NVDA, PriceBelow(D(10**9))))  # always true with the fake prices
    report = await s.cycle.run()
    assert report.errors == []
    assert len(report.evaluation.fired) == 1
    assert report.delivery.sent == 1 and s.notifier.sent[0][0] == 7


async def test_us_history_is_downloaded_only_for_underlyings_that_rules_need() -> None:
    s = Setup()
    await s.store.add(Rule(7, NVDA, PriceBelow(D(100)), basis=Basis.UNDERLYING_USD))
    await s.cycle.run()
    assert len(await s.prices.get_bars(NVDA_US)) > 0


async def test_without_underlying_rules_no_us_history_is_requested() -> None:
    s = Setup()
    await s.store.add(Rule(7, NVDA, PriceBelow(D(100))))
    await s.cycle.run()
    assert await s.prices.get_bars(NVDA_US) == []


async def test_an_unexpected_sync_crash_does_not_stop_evaluation_or_delivery() -> None:
    class Crashing(FakeProvider):
        async def get_daily_bars(self, instrument):  # type: ignore[no-untyped-def]
            raise RuntimeError("boom")

    s = Setup(Crashing(today=TODAY, now=lambda: NOW))
    # an alert recorded by an earlier run that could not be delivered then
    rule = await s.store.add(Rule(7, NVDA, PriceBelow(D(100)), state=RuleState.FIRED))
    assert rule.id is not None
    await s.store.fire(
        rule,
        Alert(
            rule.id,
            dedupe_key(rule.id, date(2026, 11, 30)),
            NOW,
            {"price": D(90), "threshold": D(100)},
        ),
    )
    report = await s.cycle.run()
    assert any("sync" in e for e in report.errors)
    assert report.delivery.sent == 1  # the old pending alert still goes out


async def test_provider_outage_is_reported_by_the_sync_and_rules_wait() -> None:
    s = Setup(FakeProvider(today=TODAY, now=lambda: NOW, unknown={"NVDA"}))
    rule = await s.store.add(Rule(7, NVDA, PriceBelow(D(10**9))))
    report = await s.cycle.run()
    assert report.sync_live.missing == [NVDA]
    assert rule.id in report.evaluation.skipped  # no fresh quote: skipped, not guessed


# ---- which US instruments are needed ---------------------------------------------------
def test_needed_underlyings_are_unique_mapped_and_from_active_usd_rules() -> None:
    rules = [
        Rule(1, NVDA, PriceBelow(D(100)), basis=Basis.UNDERLYING_USD),
        Rule(2, NVDA, PriceBelow(D(90)), basis=Basis.UNDERLYING_USD),  # same underlying
        Rule(3, NVDA, PriceBelow(D(1)), basis=Basis.UNDERLYING_USD, state=RuleState.MUTED),
        Rule(4, AAPL, PriceBelow(D(100)), basis=Basis.UNDERLYING_USD),  # no mapping
        Rule(5, NVDA, PriceBelow(D(10000))),  # ARS rule
    ]
    assert needed_underlyings(rules, MAPPINGS, TODAY) == [NVDA_US]
