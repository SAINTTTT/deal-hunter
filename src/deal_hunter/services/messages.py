"""Text the bot sends. Pure functions: easy to test, no Telegram imports."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, tzinfo
from decimal import Decimal

from deal_hunter.domain.alerts import Alert
from deal_hunter.domain.instruments import Instrument
from deal_hunter.domain.prices import Bar, FxSnapshot, Quote
from deal_hunter.domain.rules import (
    Basis,
    DropFromHigh,
    PctChange,
    PriceBelow,
    Rsi,
    Rule,
    SimpleCondition,
    parts,
)

NOT_ADVICE = "Not financial advice. This bot only reports prices and rules you set."

START_TEXT = (
    "Hi! I am Deal Hunter. I watch prices of Argentine stocks and CEDEARs.\n"
    "Try /price GGAL or /help.\n\n" + NOT_ADVICE
)

_HELP_TEMPLATE = (
    "Commands:\n"
    "/price TICKER - latest price I have (example: /price NVDA)\n"
    "/alert - create an alert rule (examples below)\n"
    "/rules - list your rules with their ids and state\n"
    "/mute ID - pause a rule\n"
    "/unmute ID - resume a paused rule\n"
    "/delete ID - delete a rule\n"
    "/help - this message\n"
    "\n"
    "Alert examples (prices in pesos):\n"
    "  /alert NVDA below 10000 - price below 10,000\n"
    "  /alert NVDA drop 10 90 - falls 10% from its 90-day high\n"
    "  /alert NVDA rsi below 30 - RSI(14) below 30 (use above for the other side)\n"
    "  /alert NVDA change -10 30 - falls 10% over 30 days (use +10 for a rise)\n"
    "Add usd at the end to watch the US stock behind a CEDEAR, in dollars:\n"
    "  /alert NVDA below 120 usd - US stock below USD 120\n"
    "\n"
    "{natural_language}"
    "Notes:\n"
    "- After an alert fires, that rule stays quiet for 7 days.\n"
    "- Decimals with a dot or a comma, no thousands separators (10000.5 or 10000,5).\n"
    "- RSI, highs and changes use closed trading days only. History needs enough days.\n"
    "- Prices come from free public sources and can be delayed or wrong.\n"
    "\n" + NOT_ADVICE
)

NATURAL_LANGUAGE_HELP = (
    "Natural language (beta): write the rule in your own words, in Spanish or English, "
    'for example "avisame si NVDA cae 10% desde su maximo de 3 meses". '
    "I show what I understood and you confirm before it is saved. "
    "You can combine 2 or 3 conditions with AND (not OR).\n"
    "Privacy: your text is sent to Google Gemini (free tier). Google may use it to improve "
    "its products and people may review it. Do not write personal data.\n"
    "\n"
)
HELP_TEXT = _HELP_TEMPLATE.format(natural_language="")


def help_text(natural_language: bool) -> str:
    """The help message. The natural language section only shows when the feature is on."""
    return _HELP_TEMPLATE.format(natural_language=NATURAL_LANGUAGE_HELP if natural_language else "")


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
    lines = (_part_detail(c, rule.basis, alert.facts) for c in parts(rule.condition))
    return "\n".join(line for line in lines if line)


def _part_detail(condition: SimpleCondition, basis: Basis, f: Mapping[str, Decimal]) -> str:
    money = "USD" if basis is Basis.UNDERLYING_USD else "ARS"
    match condition:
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


def format_alert(rule: Rule, alert: Alert, tz: tzinfo, explanation: str | None = None) -> str:
    local = alert.fired_at.astimezone(tz)
    what = f"{rule.instrument.ticker}"
    if rule.basis is Basis.UNDERLYING_USD:
        what += " (US stock, USD)"
    lines = [
        f"ALERT {what}: {rule.condition.describe()}",
        _detail(rule, alert),
        *([f"Why: {explanation}"] if explanation else []),
        f"Checked {local:%Y-%m-%d %H:%M} {local:%Z} (rule #{rule.id})",
    ]
    return "\n".join(lines) + f"\n\n{NOT_ADVICE}"
