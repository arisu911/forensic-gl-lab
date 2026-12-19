"""Journal Entry Testing (JET) rules and Benford's Law first-digit analysis."""

from __future__ import annotations

from dataclasses import dataclass

import duckdb
import numpy as np
import pandas as pd
from scipy.stats import chisquare

from forensic_gl.config import AuditConfig
from forensic_gl.financials import MaterialityBenchmarks, classify_materiality
from forensic_gl.warehouse import load_sql_resource, parse_named_sql


@dataclass(frozen=True)
class BenfordSummary:
    """Summary metrics for Benford's Law first-digit conformity."""

    digits_df: pd.DataFrame
    sample_size: int
    chi_square: float
    p_value: float
    mad: float
    conformity_band: str


@dataclass(frozen=True)
class JETResults:
    """Container for all Journal Entry Testing outputs."""

    weekend_holiday: pd.DataFrame
    round_sum: pd.DataFrame
    sod_conflicts: pd.DataFrame
    duplicate_vendors: pd.DataFrame
    benford: BenfordSummary


def _nigrini_band(mad: float) -> str:
    if mad < 0.006:
        return "CLOSE_CONFORMITY"
    if mad < 0.012:
        return "ACCEPTABLE_CONFORMITY"
    if mad < 0.015:
        return "MARGINALLY_ACCEPTABLE"
    return "NONCONFORMITY"


def _attach_materiality(
    df: pd.DataFrame,
    amount_col: str,
    materiality: MaterialityBenchmarks | None,
) -> pd.DataFrame:
    out = df.copy()
    if materiality is None:
        return out
    if out.empty:
        out["materiality_tier"] = pd.Series(dtype="str")
        return out
    out["materiality_tier"] = out[amount_col].apply(
        lambda val: classify_materiality(float(val), materiality)
    )
    tier_rank = {"ABOVE_PM": 0, "MONITOR": 1, "TRIVIAL": 2}
    out["_mat_rank"] = out["materiality_tier"].map(tier_rank).fillna(3)
    out = (
        out.sort_values(["_mat_rank", amount_col], ascending=[True, False], kind="mergesort")
        .drop(columns=["_mat_rank"])
        .reset_index(drop=True)
    )
    return out


def run_benford_test(conn: duckdb.DuckDBPyConnection, sql: str, min_amount: float) -> BenfordSummary:
    """Evaluate leading-digit distribution against Benford's Law (digits 1-9)."""
    observed_df = conn.execute(sql, [min_amount]).fetch_df()
    counts_map = {
        int(row["leading_digit"]): int(row["observed_count"])
        for _, row in observed_df.iterrows()
    }

    digits = np.arange(1, 10)
    expected_pct = np.log10(1.0 + 1.0 / digits)
    observed_counts = np.array([counts_map.get(int(d), 0) for d in digits], dtype=float)
    sample_size = int(observed_counts.sum())

    if sample_size == 0:
        raise ValueError("No eligible GL lines found for Benford's Law analysis.")

    observed_pct = observed_counts / sample_size
    expected_counts = expected_pct * sample_size
    chi_stat, p_val = chisquare(f_obs=observed_counts, f_exp=expected_counts)
    mad = float(np.mean(np.abs(observed_pct - expected_pct)))

    digits_df = pd.DataFrame(
        {
            "leading_digit": digits.astype(int),
            "observed_count": observed_counts.astype(int),
            "expected_count": np.round(expected_counts, 2),
            "observed_pct": np.round(observed_pct, 6),
            "expected_pct": np.round(expected_pct, 6),
            "diff_pct": np.round(observed_pct - expected_pct, 6),
        }
    )

    return BenfordSummary(
        digits_df=digits_df,
        sample_size=sample_size,
        chi_square=round(float(chi_stat), 4),
        p_value=float(p_val),
        mad=round(mad, 6),
        conformity_band=_nigrini_band(mad),
    )


def run_jet_suite(
    conn: duckdb.DuckDBPyConnection,
    config: AuditConfig | None = None,
    materiality: MaterialityBenchmarks | None = None,
) -> JETResults:
    """Execute all SQL JET checks plus Benford's Law analysis, optionally tiered by ISA 320."""
    cfg = config or AuditConfig()
    queries = parse_named_sql(load_sql_resource("jet_rules.sql"))

    weekend_holiday = _attach_materiality(
        conn.execute(queries["weekend_holiday"]).fetch_df(),
        "je_amount",
        materiality,
    )
    round_sum = _attach_materiality(
        conn.execute(
            queries["round_sum"],
            [cfg.round_sum_min_amount, cfg.round_sum_multiple],
        ).fetch_df(),
        "je_amount",
        materiality,
    )
    sod_conflicts = _attach_materiality(
        conn.execute(queries["sod_conflicts"]).fetch_df(),
        "je_amount",
        materiality,
    )
    duplicate_vendors = _attach_materiality(
        conn.execute(
            queries["duplicate_vendors"],
            [cfg.vendor_similarity_threshold, cfg.vendor_similarity_threshold],
        ).fetch_df(),
        "combined_spend",
        materiality,
    )
    benford = run_benford_test(conn, queries["benford_digits"], cfg.benford_min_amount)

    return JETResults(
        weekend_holiday=weekend_holiday,
        round_sum=round_sum,
        sod_conflicts=sod_conflicts,
        duplicate_vendors=duplicate_vendors,
        benford=benford,
    )
