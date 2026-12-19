"""Financial statement rollups and earnings-quality diagnostics."""

from __future__ import annotations

from dataclasses import dataclass

import duckdb
import pandas as pd

from forensic_gl.config import AuditConfig


@dataclass(frozen=True)
class FinancialResults:
    """Container for rolled-up financial statements and earnings-quality bridge."""

    trial_balance: pd.DataFrame
    income_statement: pd.DataFrame
    balance_sheet: pd.DataFrame
    earnings_quality: pd.DataFrame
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


def run_financial_rollups(
    conn: duckdb.DuckDBPyConnection,
    config: AuditConfig | None = None,
) -> FinancialResults:
    """Fetch Trial Balance, IS, BS, and Earnings-Quality views from DuckDB."""
    cfg = config or AuditConfig()

    trial_balance = conn.execute("SELECT * FROM v_trial_balance").fetch_df()
    income_statement = conn.execute("SELECT * FROM v_income_statement").fetch_df()
    balance_sheet = conn.execute("SELECT * FROM v_balance_sheet").fetch_df()
    earnings_quality = conn.execute("SELECT * FROM v_earnings_quality").fetch_df()

    earnings_quality = earnings_quality.copy()
    earnings_quality["risk_tier"] = earnings_quality.apply(
        lambda row: _classify_risk(row, cfg),
        axis=1,
    )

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
        total_je_count=total_je_count,
        total_line_count=total_line_count,
        ledger_balanced=ledger_balanced,
    )
