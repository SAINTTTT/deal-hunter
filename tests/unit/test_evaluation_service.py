from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from deal_hunter.domain.alerts import Alert
from deal_hunter.domain.instruments import Instrument, Kind
from deal_hunter.domain.mapping import CedearUnderlying
from deal_hunter.domain.prices import Bar, Quote
from deal_hunter.domain.rules import (
    Basis,
    DropFromHigh,
    PriceBelow,
    Rule,
    RuleState,
)
from deal_hunter.services.evaluation import EvaluationService, Explainer
from deal_hunter.services.messages import NOT_ADVICE
from tests.fakes import (
    FakeNotifier,
    InMemoryMappingRepository,
    InMemoryPriceRepository,
    InMemoryRuleStore,
)

ART = ZoneInfo("America/Argentina/Buenos_Aires")
NOW = datetime(2026, 12, 1, 15, 0, tzinfo=UTC)  # 12:00 in Argentina, Tuesday
TODAY = date(2026, 12, 1)
NVDA = Instrument("NVDA", Kind.CEDEAR)
NVDA_US = Instrument("NVDA", Kind.US_STOCK)
D = Decimal


def bars(inst: Instrument, closes: list[int], last_day: date = date(2026, 11, 30)) -> list[Bar]:
    """One bar per day, the last one on `last_day`."""
    out = []
    for i, close in enumerate(closes):
        c = D(close)
        day = last_day - timedelta(days=len(closes) - 1 - i)
        out.append(Bar(inst, day, c, c, c, c, D(1)))
    return out


class World:
    def __init__(self, now: datetime = NOW) -> None:
        self.store = InMemoryRuleStore()
        self.prices = InMemoryPriceRepository()
        self.mappings = InMemoryMappingRepository(
            [CedearUnderlying(NVDA, NVDA_US, D(24), date(2025, 1, 1))]
        )
        self.now = now
        self.notifier = FakeNotifier()

    def service(self, explainer: Explainer | None = None) -> EvaluationService:
        return EvaluationService(
            rules=self.store,
            alerts=self.store,
            prices=self.prices,
            mappings=self.mappings,
            now=lambda: self.now,
            tz=ART,
            explainer=explainer,
        )

    async def quote(self, price: int, age: timedelta = timedelta(minutes=5)) -> None:
        await self.prices.upsert_quotes([Quote(NVDA, D(price), self.now - age)])

    async def rule(self, **kw: object) -> Rule:
        values: dict[str, object] = {
            "owner_id": 42,
            "instrument": NVDA,
            "condition": PriceBelow(D(10000)),
        }
        values.update(kw)
        return await self.store.add(Rule(**values))  # type: ignore[arg-type]


async def test_a_price_below_rule_fires_once_and_records_the_numbers() -> None:
    w = World()
    await w.prices.upsert_bars(bars(NVDA, [11000, 11000]))
    await w.quote(9000)
    rule = await w.rule()
    report = await w.service().evaluate_all()
    assert report.fired == [rule.id]
    ((alert, _),) = await w.store.pending()
    assert alert.facts == {"price": D(9000), "threshold": D(10000)}
    assert w.store.rules[rule.id or 0].state is RuleState.FIRED


async def test_running_again_the_same_day_sends_nothing_new() -> None:
    w = World()
    await w.prices.upsert_bars(bars(NVDA, [11000, 11000]))
    await w.quote(9000)
    await w.rule()
    await w.service().evaluate_all()
    again = await w.service().evaluate_all()
    assert again.fired == [] and len(w.store.alerts) == 1


async def test_a_second_worker_firing_the_same_session_is_reported_as_already_done() -> None:
    w = World()
    await w.prices.upsert_bars(bars(NVDA, [11000, 11000]))
    await w.quote(9000)
    rule = await w.rule()
    await w.service().evaluate_all()
    # another worker had evaluated the same stale copy of the rule: put it back to ARMED
    await w.store.save(
        replace(w.store.rules[rule.id or 0], state=RuleState.ARMED, last_fired_at=None)
    )
    report = await w.service().evaluate_all()
    assert report.fired == [] and report.already_fired == [rule.id]
    assert len(w.store.alerts) == 1


async def test_no_alert_when_the_condition_is_false() -> None:
    w = World()
    await w.prices.upsert_bars(bars(NVDA, [11000, 11000]))
    await w.quote(10500)
    await w.rule()
    report = await w.service().evaluate_all()
    assert report.fired == [] and await w.store.pending() == []


async def test_a_stale_quote_skips_the_rule_instead_of_guessing() -> None:
    w = World()
    await w.prices.upsert_bars(bars(NVDA, [11000, 11000]))
    await w.quote(9000, age=timedelta(days=2))
    rule = await w.rule()
    report = await w.service().evaluate_all()
    assert report.fired == [] and "quote" in report.skipped[rule.id or 0]


async def test_a_missing_quote_skips_the_rule() -> None:
    w = World()
    await w.prices.upsert_bars(bars(NVDA, [11000]))
    rule = await w.rule()
    report = await w.service().evaluate_all()
    assert "quote" in report.skipped[rule.id or 0]


async def test_todays_provisional_bar_is_not_used_for_history_conditions() -> None:
    w = World()
    # closed bars: high 100, last closed 95 (5% drop). Today's provisional bar: 80 (20% drop).
    closed = bars(NVDA, [100] * 9 + [95], last_day=date(2026, 11, 30))
    today_bar = bars(NVDA, [80], last_day=TODAY)
    await w.prices.upsert_bars(closed + today_bar)
    rule = await w.rule(condition=DropFromHigh(D(10), 8))
    report = await w.service().evaluate_all()
    assert report.fired == [] and rule.id not in report.skipped  # 5% < 10%: evaluated, not fired


async def test_not_enough_history_skips_the_rule_with_a_reason() -> None:
    w = World()
    await w.prices.upsert_bars(bars(NVDA, [100, 90]))
    rule = await w.rule(condition=DropFromHigh(D(10), 90))
    report = await w.service().evaluate_all()
    assert "history" in report.skipped[rule.id or 0]


async def test_underlying_rules_use_the_us_series_through_the_mapping() -> None:
    w = World()
    await w.prices.upsert_bars(bars(NVDA_US, [120, 120, 90]))  # USD closes
    rule = await w.rule(basis=Basis.UNDERLYING_USD, condition=PriceBelow(D(100)))
    report = await w.service().evaluate_all()
    assert report.fired == [rule.id]
    ((alert, _),) = await w.store.pending()
    assert alert.facts["price"] == D(90)  # the USD close, not an ARS quote


async def test_underlying_rule_without_a_mapping_is_skipped() -> None:
    w = World()
    w.mappings.mappings.clear()
    rule = await w.rule(basis=Basis.UNDERLYING_USD)
    report = await w.service().evaluate_all()
    assert "mapping" in report.skipped[rule.id or 0]


async def test_muted_rules_are_not_evaluated() -> None:
    w = World()
    await w.prices.upsert_bars(bars(NVDA, [11000, 11000]))
    await w.quote(9000)
    await w.rule(state=RuleState.MUTED)
    assert (await w.service().evaluate_all()).fired == []


async def test_a_fired_rule_resolves_when_the_condition_goes_away_then_waits_the_cooldown() -> None:
    w = World()
    await w.prices.upsert_bars(bars(NVDA, [11000, 11000]))
    await w.quote(9000)
    rule = await w.rule()
    await w.service().evaluate_all()
    w.now += timedelta(days=1)
    await w.quote(10500)  # recovered
    await w.service().evaluate_all()
    assert w.store.rules[rule.id or 0].state is RuleState.RESOLVED
    w.now += timedelta(days=1)
    await w.quote(9000)  # falls again, but only 2 days after the first alert (cooldown 7)
    assert (await w.service().evaluate_all()).fired == []
    w.now += timedelta(days=6)
    await w.quote(9000)
    assert (await w.service().evaluate_all()).fired == [rule.id]


# ---- delivery --------------------------------------------------------------------------
async def test_pending_alerts_are_sent_to_the_owner_and_marked_delivered() -> None:
    w = World()
    await w.prices.upsert_bars(bars(NVDA, [11000, 11000]))
    await w.quote(9000)
    await w.rule(owner_id=42)
    service = w.service()
    await service.evaluate_all()
    report = await service.deliver_pending(w.notifier)
    assert report.sent == 1 and report.failed == 0
    ((chat_id, text),) = w.notifier.sent
    assert chat_id == 42 and "NVDA" in text and NOT_ADVICE in text
    assert (await service.deliver_pending(w.notifier)).sent == 0  # nothing left to send


async def test_a_failed_delivery_stays_pending_and_is_retried_later() -> None:
    w = World()
    await w.prices.upsert_bars(bars(NVDA, [11000, 11000]))
    await w.quote(9000)
    await w.rule()
    service = w.service()
    await service.evaluate_all()
    down = FakeNotifier(fail=True)
    report = await service.deliver_pending(down)
    assert report.failed == 1 and report.sent == 0 and len(await w.store.pending()) == 1
    assert (await service.deliver_pending(w.notifier)).sent == 1  # Telegram is back


async def test_delivery_adds_the_explanation_when_there_is_one() -> None:
    w = World()
    await w.prices.upsert_bars(bars(NVDA, [11000, 11000]))
    await w.quote(9000)
    await w.rule()
    await w.service().evaluate_all()

    async def explainer(rule: Rule, alert: Alert) -> str | None:
        return "It is under the threshold."

    svc = w.service(explainer)
    await svc.deliver_pending(w.notifier)
    assert "Why: It is under the threshold." in w.notifier.sent[0][1]


async def test_delivery_works_without_or_when_the_explainer_has_nothing() -> None:
    w = World()
    await w.prices.upsert_bars(bars(NVDA, [11000, 11000]))
    await w.quote(9000)
    await w.rule()
    await w.service().evaluate_all()

    async def silent(rule: Rule, alert: Alert) -> str | None:
        return None

    svc = w.service(silent)
    await svc.deliver_pending(w.notifier)
    assert "Why:" not in w.notifier.sent[0][1] and NOT_ADVICE in w.notifier.sent[0][1]


# ---- AllOf in the service --------------------------------------------------------------
async def test_all_of_fires_when_every_part_is_true() -> None:
    from deal_hunter.domain.rules import AllOf

    w = World()
    await w.prices.upsert_bars(bars(NVDA, [100] * 9 + [85]))
    await w.quote(80)
    rule = await w.rule(condition=AllOf((DropFromHigh(D(10), 8), PriceBelow(D(90)))))
    report = await w.service().evaluate_all()
    assert report.fired == [rule.id]
    ((alert, _),) = await w.store.pending()
    assert {"drop_pct", "price", "threshold"} <= set(alert.facts)


async def test_all_of_does_not_fire_if_one_part_is_false() -> None:
    from deal_hunter.domain.rules import AllOf

    w = World()
    await w.prices.upsert_bars(bars(NVDA, [100] * 9 + [85]))
    await w.quote(95)  # not below 90
    await w.rule(condition=AllOf((DropFromHigh(D(10), 8), PriceBelow(D(90)))))
    assert (await w.service().evaluate_all()).fired == []


async def test_all_of_with_a_live_price_part_skips_on_a_stale_quote() -> None:
    from deal_hunter.domain.rules import AllOf

    w = World()
    await w.prices.upsert_bars(bars(NVDA, [100] * 9 + [85]))
    await w.quote(80, age=timedelta(hours=7))
    rule = await w.rule(condition=AllOf((DropFromHigh(D(10), 8), PriceBelow(D(90)))))
    report = await w.service().evaluate_all()
    assert rule.id in report.skipped and report.fired == []


async def test_all_of_skips_when_one_part_lacks_history() -> None:
    from deal_hunter.domain.rules import AllOf

    w = World()
    await w.prices.upsert_bars(bars(NVDA, [100] * 5))
    await w.quote(80)
    rule = await w.rule(condition=AllOf((DropFromHigh(D(10), 90), PriceBelow(D(90)))))
    report = await w.service().evaluate_all()
    assert rule.id in report.skipped and "not enough history" in report.skipped[rule.id or 0]
