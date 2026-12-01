"""Parsing helpers shared by the provider adapters."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal
from typing import Any

from deal_hunter.domain.errors import ProviderError


@contextmanager
def expect_format(what: str) -> Iterator[None]:
    """Turn parsing errors (the API changed shape) into one clear ProviderError."""
    try:
        yield
    except (KeyError, TypeError, ValueError, ArithmeticError) as exc:
        raise ProviderError(f"{what}: unexpected format ({type(exc).__name__}: {exc})") from exc


def dec(value: Any) -> Decimal:
    return Decimal(str(value))  # via str: Decimal(float) would keep binary noise
