"""Configuration and thresholds for forensic GL testing."""

from __future__ import annotations

from dataclasses import dataclass

REAL_SCENARIOS: tuple[str, ...] = (
    "channel-stuffing",
    "clean",
    "vendor-kickback",
    "capex-manipulation",
)
VALID_SCENARIOS: tuple[str, ...] = (*REAL_SCENARIOS, "blind")

DEFAULT_MALAYSIAN_HOLIDAYS: tuple[str, ...] = (
    # FY2025 major fixed Malaysian public holidays
    "2025-01-01",
    "2025-05-01",
    "2025-08-31",
    "2025-09-16",
    "2025-12-25",
    # FY2026 major fixed Malaysian public holidays
    "2026-01-01",
    "2026-05-01",
    "2026-08-31",
    "2026-09-16",
    "2026-12-25",
)


@dataclass(frozen=True)
class AuditConfig:
    """Deterministic audit rule thresholds, materiality benchmarks, and calendar settings."""

    seed: int = 42
    scenario: str = "channel-stuffing"
    currency: str = "MYR"
    round_sum_min_amount: float = 10_000.0
    round_sum_multiple: float = 1_000.0
    vendor_similarity_threshold: float = 0.88
    benford_min_amount: float = 10.0
    sloan_elevated_threshold: float = 0.05
    sloan_high_threshold: float = 0.08
    ocf_ni_low_threshold: float = 0.70
    overall_materiality_pbt_pct: float = 0.05
    overall_materiality_rev_fallback_pct: float = 0.01
    performance_materiality_pct: float = 0.75
    clearly_trivial_pct: float = 0.05
    beneish_high_threshold: float = -1.78
    beneish_elevated_threshold: float = -2.22
    malaysian_holidays: tuple[str, ...] = DEFAULT_MALAYSIAN_HOLIDAYS
