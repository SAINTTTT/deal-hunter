"""Text the bot sends. Pure functions: easy to test, no Telegram imports."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, tzinfo

from deal_hunter.domain.alerts import Alert
from deal_hunter.domain.instruments import Instrument
from deal_hunter.domain.prices import Bar, FxSnapshot, Quote
from deal_hunter.domain.rules import Basis, DropFromHigh, PctChange, PriceBelow, Rsi, Rule

NOT_ADVICE = "Not financial advice. This bot only reports prices and rules you set."

START_TEXT = (
    "Hi! I am Deal Hunter. I watch prices of Argentine stocks and CEDEARs.\n"
    "Try /price GGAL or /help.\n\n" + NOT_ADVICE
)

HELP_TEXT = (
    "Commands:\n"
    "/price TICKER - latest price I have (example: /price NVDA)\n"
    "/help - this message\n\n"
    "Prices come from free public sources and can be delayed or wrong.\n" + NOT_ADVICE
)


def last_closed_bar(bars: Sequence[Bar], today: date) -> Bar | None:
    """Latest bar of a finished session. Today's bar is provisional while we fetch it."""
    closed = [b for b in bars if b.day < today]
    return max(closed, key=lambda b: b.day, default=None)


def format_price(
    instrument: Instrument,
    quote: Quote | None,
    last_bar: Bar | None,
    ccl: FxSnapshot | None,
    tz: tzinfo,
) -> str:
    if quote is None and last_bar is None:
        return f"No data yet for {instrument.ticker}.\n\n{NOT_ADVICE}"
    lines = [f"{instrument.ticker} ({instrument.kind.value})"]
    if quote is not None:
        local = quote.as_of.astimezone(tz)
        lines.append(f"Last price: ARS {quote.price:,.2f} (at {local:%Y-%m-%d %H:%M} {local:%Z})")
    if last_bar is not None:
        lines.append(f"Last close: ARS {last_bar.close:,.2f} ({last_bar.day.isoformat()})")
    if ccl is not None:
        lines.append(f"CCL dollar: ARS {ccl.value:,.2f}")
    return "\n".join(lines) + f"\n\n{NOT_ADVICE}"


def _detail(rule: Rule, alert: Alert) -> str:
    """The numbers behind the decision, taken from the alert facts (never recomputed)."""
    f = alert.facts
    money = "USD" if rule.basis is Basis.UNDERLYING_USD else "ARS"
    match rule.condition:
        case PriceBelow():
            return f"Price: {money} {f['price']:,.2f} (threshold {money} {f['threshold']:,.2f})"
        case DropFromHigh(window_days=days):
            return (
                f"Last close {money} {f['last_close']:,.2f} is {f['drop_pct']:.1f}% below "
                f"its {days}-day high of {money} {f['high']:,.2f}"
            )
        case Rsi(period=period):
            return f"RSI({period}) is {f['rsi']:.1f}"
        case PctChange(window_days=days):
            return f"Changed {f['change_pct']:+.1f}% over {days} days"
    return ""


def format_alert(rule: Rule, alert: Alert, tz: tzinfo) -> str:
    local = alert.fired_at.astimezone(tz)
    what = f"{rule.instrument.ticker}"
    if rule.basis is Basis.UNDERLYING_USD:
        what += " (US stock, USD)"
    lines = [
        f"ALERT {what}: {rule.condition.describe()}",
        _detail(rule, alert),
        f"Checked {local:%Y-%m-%d %H:%M} {local:%Z} (rule #{rule.id})",
    ]
    return "\n".join(lines) + f"\n\n{NOT_ADVICE}"
