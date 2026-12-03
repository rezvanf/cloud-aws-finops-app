"""Report configuration, loadable from a TOML file with CLI overrides."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

VALID_METRICS = ("NetAmortizedCost", "AmortizedCost", "UnblendedCost", "NetUnblendedCost", "BlendedCost")

METRIC_DEFINITIONS: dict[str, str] = {
    "NetAmortizedCost": (
        "Amortized cost after negotiated discounts (e.g. EDP, private pricing). Upfront and recurring "
        "Savings Plan / RI fees are spread across the usage they cover. Best view of true run cost."
    ),
    "AmortizedCost": (
        "Upfront and recurring Savings Plan / RI fees spread across the usage they cover, before "
        "negotiated discounts."
    ),
    "UnblendedCost": (
        "Charges as incurred on the day, before negotiated discounts. Upfront commitment fees land in the "
        "purchasing account in the purchase month. Closest to the line items on the invoice."
    ),
    "NetUnblendedCost": "Unblended cost after negotiated discounts.",
    "BlendedCost": "Legacy averaged rate across consolidated billing. Not recommended for reporting.",
}


@dataclass
class Thresholds:
    pct: Decimal = Decimal("20")  # percentage change that counts as notable
    abs_floor: Decimal = Decimal("500")  # minimum absolute change (currency units) to flag


@dataclass
class ReportConfig:
    metric: str = "NetAmortizedCost"
    appendix_metrics: tuple[str, ...] = ("UnblendedCost", "AmortizedCost", "NetAmortizedCost")
    currency: str = "USD"
    top_n: int = 10
    thresholds: Thresholds = field(default_factory=Thresholds)
    # Record types reported as separate adjustment lines rather than service spend.
    adjustment_record_types: tuple[str, ...] = ("Credit", "Refund", "Tax")
    reconciliation_tolerance: Decimal = Decimal("0.01")
    top_movers: int = 5

    def __post_init__(self) -> None:
        if self.metric not in VALID_METRICS:
            raise ValueError(f"metric must be one of {VALID_METRICS}, got {self.metric!r}")
        for m in self.appendix_metrics:
            if m not in VALID_METRICS:
                raise ValueError(f"appendix metric {m!r} not in {VALID_METRICS}")
        if self.top_n < 1:
            raise ValueError("top_n must be >= 1")

    @property
    def query_metrics(self) -> list[str]:
        """All metrics requested from Cost Explorer (one call returns them all)."""
        out = [self.metric]
        out += [m for m in self.appendix_metrics if m not in out]
        return out

    @classmethod
    def from_toml(cls, path: Path) -> "ReportConfig":
        with path.open("rb") as fh:
            data: dict[str, Any] = tomllib.load(fh)
        th = data.pop("thresholds", {})
        thresholds = Thresholds(
            pct=Decimal(str(th.get("pct", Thresholds.pct))),
            abs_floor=Decimal(str(th.get("abs_floor", Thresholds.abs_floor))),
        )
        kwargs: dict[str, Any] = {"thresholds": thresholds}
        for key in ("metric", "currency", "top_n", "top_movers"):
            if key in data:
                kwargs[key] = data[key]
        for key in ("appendix_metrics", "adjustment_record_types"):
            if key in data:
                kwargs[key] = tuple(data[key])
        if "reconciliation_tolerance" in data:
            kwargs["reconciliation_tolerance"] = Decimal(str(data["reconciliation_tolerance"]))
        return cls(**kwargs)
