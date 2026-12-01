"""PostgreSQL implementations of the rule, alert and mapping ports."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from decimal import Decimal

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from deal_hunter.adapters.db.condition_codec import condition_from_json, condition_to_json
from deal_hunter.adapters.db.models import (
    AlertRow,
    CedearUnderlyingRow,
    InstrumentRow,
    RuleRow,
)
from deal_hunter.adapters.db.repositories import ensure_instrument_ids
from deal_hunter.domain.alerts import Alert
from deal_hunter.domain.instruments import Instrument, Kind
from deal_hunter.domain.mapping import CedearUnderlying
from deal_hunter.domain.rules import Basis, Rule, RuleState

Sessions = async_sessionmaker[AsyncSession]


def _to_rule(row: RuleRow, inst: InstrumentRow) -> Rule:
    return Rule(
        id=row.id,
        owner_id=row.owner_id,
        instrument=Instrument(inst.ticker, Kind(inst.kind)),
        basis=Basis(row.basis),
        condition=condition_from_json(row.condition),
        cooldown_days=row.cooldown_days,
        state=RuleState(row.state),
        last_fired_at=row.last_fired_at,
        source_text=row.source_text,
    )


def _to_alert(row: AlertRow) -> Alert:
    return Alert(
        id=row.id,
        rule_id=row.rule_id,
        dedupe_key=row.dedupe_key,
        fired_at=row.fired_at,
        facts={k: Decimal(v) for k, v in row.facts.items()},
        delivered_at=row.delivered_at,
    )


class PostgresRuleRepository:
    def __init__(self, session_factory: Sessions) -> None:
        self._sessions = session_factory

    async def _select(self, session: AsyncSession, *where: object) -> list[Rule]:
        query = (
            select(RuleRow, InstrumentRow)
            .join(InstrumentRow, InstrumentRow.id == RuleRow.instrument_id)
            .where(*where)  # type: ignore[arg-type]
            .order_by(RuleRow.id)
        )
        return [_to_rule(r, i) for r, i in (await session.execute(query)).all()]

    async def add(self, rule: Rule) -> Rule:
        async with self._sessions() as session, session.begin():
            ids = await ensure_instrument_ids(session, [rule.instrument])
            row = RuleRow(
                owner_id=rule.owner_id,
                instrument_id=ids[rule.instrument],
                basis=rule.basis.value,
                condition=condition_to_json(rule.condition),
                cooldown_days=rule.cooldown_days,
                state=rule.state.value,
                last_fired_at=rule.last_fired_at,
                source_text=rule.source_text,
            )
            session.add(row)
            await session.flush()
            return replace(rule, id=row.id)

    async def get(self, rule_id: int) -> Rule | None:
        async with self._sessions() as session:
            found = await self._select(session, RuleRow.id == rule_id)
        return found[0] if found else None

    async def list_for_owner(self, owner_id: int) -> list[Rule]:
        async with self._sessions() as session:
            return await self._select(session, RuleRow.owner_id == owner_id)

    async def list_active(self) -> list[Rule]:
        async with self._sessions() as session:
            return await self._select(session, RuleRow.state != RuleState.MUTED.value)

    async def save(self, rule: Rule) -> None:
        async with self._sessions() as session, session.begin():
            await self._update_state(session, rule)

    @staticmethod
    async def _update_state(session: AsyncSession, rule: Rule) -> None:
        await session.execute(
            update(RuleRow)
            .where(RuleRow.id == rule.id)
            .values(state=rule.state.value, last_fired_at=rule.last_fired_at)
        )

    async def delete(self, rule_id: int, owner_id: int) -> bool:
        async with self._sessions() as session, session.begin():
            result = await session.execute(
                delete(RuleRow).where(RuleRow.id == rule_id, RuleRow.owner_id == owner_id)
            )
            return bool(result.rowcount)  # type: ignore[attr-defined]

    async def fire(self, rule: Rule, alert: Alert) -> Alert | None:
        async with self._sessions() as session, session.begin():
            inserted_id = await session.scalar(
                insert(AlertRow)
                .values(
                    rule_id=alert.rule_id,
                    dedupe_key=alert.dedupe_key,
                    fired_at=alert.fired_at,
                    facts={k: str(v) for k, v in alert.facts.items()},
                )
                .on_conflict_do_nothing(index_elements=["dedupe_key"])
                .returning(AlertRow.id)
            )
            if inserted_id is None:
                return None  # someone else already recorded this (rule, session)
            await self._update_state(session, rule)  # same transaction: all or nothing
            return replace(alert, id=inserted_id)


class PostgresAlertRepository:
    def __init__(self, session_factory: Sessions) -> None:
        self._sessions = session_factory

    async def pending(self) -> list[tuple[Alert, Rule]]:
        async with self._sessions() as session:
            query = (
                select(AlertRow, RuleRow, InstrumentRow)
                .join(RuleRow, RuleRow.id == AlertRow.rule_id)
                .join(InstrumentRow, InstrumentRow.id == RuleRow.instrument_id)
                .where(AlertRow.delivered_at.is_(None))
                .order_by(AlertRow.id)
            )
            rows = (await session.execute(query)).all()
        return [(_to_alert(a), _to_rule(r, i)) for a, r, i in rows]

    async def mark_delivered(self, alert_id: int, at: datetime) -> None:
        async with self._sessions() as session, session.begin():
            await session.execute(
                update(AlertRow).where(AlertRow.id == alert_id).values(delivered_at=at)
            )


class PostgresMappingRepository:
    def __init__(self, session_factory: Sessions) -> None:
        self._sessions = session_factory

    async def add(self, mapping: CedearUnderlying) -> None:
        async with self._sessions() as session, session.begin():
            ids = await ensure_instrument_ids(session, [mapping.cedear, mapping.underlying])
            stmt = insert(CedearUnderlyingRow).values(
                cedear_instrument_id=ids[mapping.cedear],
                underlying_instrument_id=ids[mapping.underlying],
                ratio=mapping.ratio,
                valid_from=mapping.valid_from,
            )
            await session.execute(
                stmt.on_conflict_do_update(
                    constraint="uq_cedear_underlying_valid",
                    set_={
                        "ratio": stmt.excluded.ratio,
                        "underlying_instrument_id": stmt.excluded.underlying_instrument_id,
                    },
                )
            )

    async def list_all(self) -> list[CedearUnderlying]:
        async with self._sessions() as session:
            ced = InstrumentRow.__table__.alias("ced")
            und = InstrumentRow.__table__.alias("und")
            query = (
                select(
                    ced.c.ticker.label("ced_ticker"),
                    und.c.ticker.label("und_ticker"),
                    CedearUnderlyingRow.ratio,
                    CedearUnderlyingRow.valid_from,
                )
                .join(ced, ced.c.id == CedearUnderlyingRow.cedear_instrument_id)
                .join(und, und.c.id == CedearUnderlyingRow.underlying_instrument_id)
                .order_by(CedearUnderlyingRow.valid_from)
            )
            rows = (await session.execute(query)).all()
        return [
            CedearUnderlying(
                Instrument(r.ced_ticker, Kind.CEDEAR),
                Instrument(r.und_ticker, Kind.US_STOCK),
                r.ratio,
                r.valid_from,
            )
            for r in rows
        ]
