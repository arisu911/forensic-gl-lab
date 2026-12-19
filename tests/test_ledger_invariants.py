"""Ledger accounting-equation invariants and determinism tests."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from forensic_gl.financials import run_financial_rollups
from forensic_gl.generator import generate_synthetic_dataset
from forensic_gl.warehouse import open_warehouse


def test_every_journal_entry_balances(tmp_path: Path) -> None:
    paths = generate_synthetic_dataset(tmp_path / "data", seed=42)
    gl_df = pd.read_parquet(paths["general_ledger"])

    per_je = gl_df.groupby("je_id")[["debit", "credit"]].sum()
    diffs = (per_je["debit"] - per_je["credit"]).abs()
    assert (diffs < 1e-6).all(), f"Found unbalanced JEs:\n{diffs[diffs >= 1e-6]}"


def test_balance_sheet_equation_holds_all_years(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    generate_synthetic_dataset(data_dir, seed=42)

    conn = open_warehouse(data_dir)
    try:
        financials = run_financial_rollups(conn)
    finally:
        conn.close()

    assert financials.ledger_balanced is True
    bs = financials.balance_sheet
    assert set(bs["fiscal_year"].tolist()) == {2024, 2025, 2026}
    assert (bs["balance_diff"].abs() < 1e-6).all()


def test_generator_is_deterministic(tmp_path: Path) -> None:
    dir_a = tmp_path / "a"
    dir_b = tmp_path / "b"
    paths_a = generate_synthetic_dataset(dir_a, seed=42)
    paths_b = generate_synthetic_dataset(dir_b, seed=42)

    for key in ("chart_of_accounts", "users", "vendors", "general_ledger", "ground_truth"):
        df_a = pd.read_parquet(paths_a[key])
        df_b = pd.read_parquet(paths_b[key])
        pd.testing.assert_frame_equal(df_a, df_b)
