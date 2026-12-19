"""Financial statement rollups, ISA 320 materiality, and earnings-quality diagnostics."""

from __future__ import annotations

from dataclasses import dataclass

import duckdb
import pandas as pd

from forensic_gl.config import AuditConfig


@dataclass(frozen=True)
class MaterialityBenchmarks:
    """ISA 320 materiality thresholds derived from the latest reporting period."""

    fiscal_year: int
    benchmark_name: str
    benchmark_amount: float
    overall_materiality: float
    performance_materiality: float
    clearly_trivial: float


@dataclass(frozen=True)
class FinancialResults:
    """Container for rolled-up financial statements, materiality, and Beneish M-Score."""

    trial_balance: pd.DataFrame
    income_statement: pd.DataFrame
    balance_sheet: pd.DataFrame
    earnings_quality: pd.DataFrame
    beneish_m_score: pd.DataFrame
    materiality: MaterialityBenchmarks
    total_je_count: int
    total_line_count: int
    ledger_balanced: bool


def _classify_risk(row: pd.Series, cfg: AuditConfig) -> str:
    # In Sloan (1996), high *positive* accruals (NI >> OCF) indicate earnings-quality risk.
    sloan = float(row["sloan_accruals_ratio"])
    ocf_ni = float(row["ocf_to_net_income"]) if pd.notna(row["ocf_to_net_income"]) else 0.0
    if sloan >= cfg.sloan_high_threshold or ocf_ni < cfg.ocf_ni_low_threshold:
        return "HIGH"
    if sloan >= cfg.sloan_elevated_threshold or ocf_ni < 0.85:
        return "ELEVATED"
    return "LOW"


def _classify_beneish(m_score: float, cfg: AuditConfig) -> str:
    if m_score > cfg.beneish_high_threshold:
        return "HIGH"
    if m_score > cfg.beneish_elevated_threshold:
        return "ELEVATED"
    return "LOW"


def compute_materiality(
    income_statement: pd.DataFrame,
    config: AuditConfig | None = None,
) -> MaterialityBenchmarks:
    """Compute ISA 320 materiality benchmarks (5% PBT, fallback 1% revenue)."""
    cfg = config or AuditConfig()
    latest = income_statement.sort_values("fiscal_year").iloc[-1]
    fy = int(latest["fiscal_year"])
    pbt = float(latest["net_income"]) + float(latest["tax_expense"])
    revenue = float(latest["revenue"])

    if pbt > 0:
        benchmark_name = "Profit before tax"
        benchmark_amount = round(pbt, 2)
        overall = round(pbt * cfg.overall_materiality_pbt_pct, 2)
    else:
        benchmark_name = "Revenue"
        benchmark_amount = round(revenue, 2)
        overall = round(revenue * cfg.overall_materiality_rev_fallback_pct, 2)

    perf = round(overall * cfg.performance_materiality_pct, 2)
    trivial = round(overall * cfg.clearly_trivial_pct, 2)
    return MaterialityBenchmarks(
        fiscal_year=fy,
        benchmark_name=benchmark_name,
        benchmark_amount=benchmark_amount,
        overall_materiality=overall,
        performance_materiality=perf,
        clearly_trivial=trivial,
    )


def classify_materiality(amount: float, benchmarks: MaterialityBenchmarks) -> str:
    """Classify a monetary exception amount against ISA 320 thresholds."""
    val = abs(float(amount))
    if val >= benchmarks.performance_materiality:
        return "ABOVE_PM"
    if val >= benchmarks.clearly_trivial:
        return "MONITOR"
    return "TRIVIAL"


def run_financial_rollups(
    conn: duckdb.DuckDBPyConnection,
    config: AuditConfig | None = None,
) -> FinancialResults:
    """Fetch Trial Balance, IS, BS, Earnings-Quality, ISA 320, and Beneish views."""
    cfg = config or AuditConfig()

    trial_balance = conn.execute("SELECT * FROM v_trial_balance").fetch_df()
    income_statement = conn.execute("SELECT * FROM v_income_statement").fetch_df()
    balance_sheet = conn.execute("SELECT * FROM v_balance_sheet").fetch_df()
    earnings_quality = conn.execute("SELECT * FROM v_earnings_quality").fetch_df()
    beneish_m_score = conn.execute("SELECT * FROM v_beneish_m_score").fetch_df()

    earnings_quality = earnings_quality.copy()
    earnings_quality["risk_tier"] = earnings_quality.apply(
        lambda row: _classify_risk(row, cfg),
        axis=1,
    )

    beneish_m_score = beneish_m_score.copy()
    if not beneish_m_score.empty:
        beneish_m_score["beneish_risk_tier"] = beneish_m_score["m_score"].apply(
            lambda val: _classify_beneish(float(val), cfg)
        )
    else:
        beneish_m_score["beneish_risk_tier"] = pd.Series(dtype="str")

    materiality = compute_materiality(income_statement, config=cfg)

    counts = conn.execute(
        "SELECT COUNT(DISTINCT je_id) AS je_cnt, COUNT(*) AS line_cnt FROM general_ledger"
    ).fetchone()
    assert counts is not None
    total_je_count, total_line_count = int(counts[0]), int(counts[1])

    unbalanced_je = conn.execute(
        "SELECT COUNT(*) FROM ("
        "  SELECT je_id FROM general_ledger GROUP BY je_id HAVING ABS(SUM(debit - credit)) > 1e-6"
        ")"
    ).fetchone()
    assert unbalanced_je is not None
    bs_balanced = bool((balance_sheet["balance_diff"].abs() < 1e-6).all())
    ledger_balanced = int(unbalanced_je[0]) == 0 and bs_balanced

    return FinancialResults(
        trial_balance=trial_balance,
        income_statement=income_statement,
        balance_sheet=balance_sheet,
        earnings_quality=earnings_quality,
        beneish_m_score=beneish_m_score,
        materiality=materiality,
        total_je_count=total_je_count,
        total_line_count=total_line_count,
        ledger_balanced=ledger_balanced,
    )
