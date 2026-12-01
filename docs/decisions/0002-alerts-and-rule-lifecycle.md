# ADR 0002: Alerts without duplicates and the rule lifecycle

- **Status:** Accepted on 2026-12-01 (design agreed with Aaron before building)
- **Date:** 2026-12-01
- **Evidence:** unit tests of the state machine and the service, and integration tests against PostgreSQL (`tests/integration/test_rule_repository.py`, `test_evaluation_flow.py`).

## Context

A worker evaluates rules twice per trading day. A retry, a crash after sending, or two workers running at once must never send the same alert twice, and a rule that stays true must not alert every run. The result of a rule must not depend on a language model: the LLM (stage 3) only proposes rules.

## Decisions

1. **Dedupe key per (rule, session).** `rule:<id>:<local trading date>`, with a `UNIQUE` constraint in the `alerts` table. The database is the source of truth, not worker memory.
2. **One transaction to fire.** Inserting the alert (`ON CONFLICT DO NOTHING ... RETURNING id`) and saving the rule's new state happen together. If the insert is ignored, nothing else changes: another run already did it.
3. **Evaluate and deliver are separate steps.** Evaluation only records alerts. Delivery sends the recorded, not delivered ones. A failed Telegram call leaves the alert pending and the next run retries it, without evaluating again.
4. **Rule states:** `armed -> fired -> resolved -> armed`, plus `muted` (user). `fired -> resolved` when the condition is false at an evaluation. `resolved -> armed` after the cooldown (default 7 days, per rule). The cooldown is counted from the last firing.
5. **Closed sessions only** for history conditions (RSI, high, percent change). Today's bar is provisional while the market is open. Only `price below` on the peso price uses the live quote, and a quote older than 6 hours makes the rule skip instead of guessing.
6. **Skipping is explicit.** When a rule cannot be evaluated (no fresh quote, short history, no underlying mapping) it is reported with the reason. It is never treated as "false" or "true".
7. **Indicators refuse to guess.** They raise `InsufficientDataError` when the history does not cover the window. A 90-day high from 30 days of data would be a wrong number.
8. **Stages of a cycle are isolated.** If the sync crashes, evaluation and delivery still run. Alerts recorded earlier are delivered even if today's sync failed.

## Alternatives considered

- **Dedupe in worker memory or a lock.** Breaks with two processes or a restart. Rejected.
- **PostgreSQL advisory locks for a single worker.** Works, but hides the problem: if the lock fails, duplicates appear. The unique key protects every path.
- **Exactly-once delivery.** Not possible with Telegram: after a timeout we cannot know whether the message arrived. We chose at-least-once.
- **Fire on the provisional intraday bar and fix later.** Rejected for history conditions; accepted only for `price below` (see trade-offs).

## Trade-offs we accept

- **At-least-once delivery.** If the message is sent and the process dies before marking it delivered, the user gets it twice. We prefer a repeated alert to a lost one.
- **A provisional alert cannot be taken back.** A `price below` alert fired after the open stays fired even if the price recovers. The message says when the price was checked.
- **One alert per rule and session.** If the condition becomes true in the morning run and still holds in the afternoon, there is a single alert. A rule that keeps falling does not warn again until it resolves and the cooldown ends.
- **Holidays are not modeled.** On a holiday the worker runs and finds no new data. A run is weekdays only; the dedupe key uses the local date.
- **The schedule is our own small loop** (no APScheduler). Less code and no dependency, at the cost of handling only weekdays and fixed times.

## Consequences

- A new notification channel is an implementation of the `Notifier` port.
- Stage 3 (LLM) can add rules without touching evaluation: it only creates `Rule` objects, validated by the same domain rules as the commands.
- The numbers in an alert come from the `facts` stored with it, so an explanation written later cannot invent values.

## Interview sentence

"Duplicate alerts are prevented by a unique key in the database and a single transaction that records the alert and changes the rule's state together, so retries and concurrent workers are safe by construction, not by luck."
