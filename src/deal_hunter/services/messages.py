"""Text the bot sends. Pure functions: easy to test, no Telegram imports."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, tzinfo

from deal_hunter.domain.instruments import Instrument
from deal_hunter.domain.prices import Bar, FxSnapshot, Quote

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
