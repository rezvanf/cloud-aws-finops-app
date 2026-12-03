"""Number formatting shared by renderers."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

SYMBOLS = {"USD": "$", "GBP": "£", "EUR": "€"}


def money(v: Decimal, currency: str = "USD", signed: bool = False, decimals: int = 0) -> str:
    sym = SYMBOLS.get(currency, currency + " ")
    q = Decimal(1).scaleb(-decimals)
    v = v.quantize(q, rounding=ROUND_HALF_UP)
    body = f"{sym}{abs(v):,.{decimals}f}"
    if v < 0:
        return f"-{body}"
    return f"+{body}" if signed and v > 0 else body


def pct(v: Decimal | None, signed: bool = True) -> str:
    if v is None:
        return "n/a"
    v = v.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return f"{'+' if signed and v > 0 else ''}{v}%"


def dec(v: Decimal | None, places: int = 2) -> str:
    if v is None:
        return ""
    return str(v.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP))
