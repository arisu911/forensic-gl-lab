"""Financial statement rollup, indirect OCF, and Sloan accruals tests."""

from __future__ import annotations

import math
from pathlib import Path

from forensic_gl.financials import run_financial_rollups
from forensic_gl.generator import generate_synthetic_dataset
from forensic_gl.warehouse import open_warehouse


def test_indirect_ocf_and_sloan_accruals_formula(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    generate_synthetic_dataset(data_dir, seed=42)

    conn = open_warehouse(data_dir)
    try:
        fin = run_financial_rollups(conn)
    finally:
        conn.close()

    eq = fin.earnings_quality.set_index("fiscal_year")
    assert set(eq.index.tolist()) == {2025, 2026}

    for year in (2025, 2026):
        row = eq.loc[year]
        expected_sloan = (row["net_income"] - row["operating_cash_flow"]) / row[
            "average_total_assets"
        ]
        assert math.isclose(float(row["sloan_accruals_ratio"]), float(expected_sloan), abs_tol=1e-3)

    # FY2025 should look healthy; FY2026 should trigger earnings-quality warnings
    fy25 = eq.loc[2025]
    fy26 = eq.loc[2026]
    assert fy25["risk_tier"] == "LOW"
    assert fy26["ocf_to_net_income"] < 0.70
    assert fy26["sloan_accruals_ratio"] > 0.08
    assert fy26["risk_tier"] == "HIGH"


def test_cash_flow_ties_to_balance_sheet_cash_change(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    generate_synthetic_dataset(data_dir, seed=42)

    conn = open_warehouse(data_dir)
    try:
        fin = run_financial_rollups(conn)
    finally:
        conn.close()

    bs = fin.balance_sheet.set_index("fiscal_year")
    eq = fin.earnings_quality.set_index("fiscal_year")

    # FY2025: CapEx = RM 450,000; Loan repayment = RM 500,000
    delta_cash_25 = float(bs.loc[2025, "cash"] - bs.loc[2024, "cash"])
    expected_25 = float(eq.loc[2025, "operating_cash_flow"]) - 450_000.0 - 500_000.0
    assert math.isclose(delta_cash_25, expected_25, abs_tol=0.05)

    # FY2026: CapEx = RM 380,000; Loan repayment = RM 500,000
    delta_cash_26 = float(bs.loc[2026, "cash"] - bs.loc[2025, "cash"])
    expected_26 = float(eq.loc[2026, "operating_cash_flow"]) - 380_000.0 - 500_000.0
    assert math.isclose(delta_cash_26, expected_26, abs_tol=0.05)
