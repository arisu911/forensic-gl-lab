"""Tests for multi-scenario cases, ISA 320 materiality, Beneish M-Score, DuckDB, and grading."""

from __future__ import annotations

import math
import subprocess
import sys
from pathlib import Path

import duckdb
import pandas as pd
import pytest

from forensic_gl.config import REAL_SCENARIOS, AuditConfig
from forensic_gl.financials import classify_materiality, run_financial_rollups
from forensic_gl.generator import generate_synthetic_dataset
from forensic_gl.jet import run_jet_suite
from forensic_gl.practice import grade_findings, load_case_manifest
from forensic_gl.warehouse import open_warehouse


@pytest.mark.parametrize("scenario", REAL_SCENARIOS)
def test_all_scenarios_preserve_accounting_invariants(tmp_path: Path, scenario: str) -> None:
    data_dir = tmp_path / scenario
    paths = generate_synthetic_dataset(data_dir, seed=42, scenario=scenario)
    gl_df = pd.read_parquet(paths["general_ledger"])

    per_je = gl_df.groupby("je_id")[["debit", "credit"]].sum()
    assert ((per_je["debit"] - per_je["credit"]).abs() < 1e-6).all()

    conn = open_warehouse(data_dir, config=AuditConfig(scenario=scenario))
    try:
        fin = run_financial_rollups(conn, config=AuditConfig(scenario=scenario))
    finally:
        conn.close()

    assert fin.ledger_balanced is True
    assert (fin.balance_sheet["balance_diff"].abs() < 1e-6).all()


def test_clean_scenario_has_zero_exceptions_and_low_risk(tmp_path: Path) -> None:
    data_dir = tmp_path / "clean"
    generate_synthetic_dataset(data_dir, seed=42, scenario="clean")

    cfg = AuditConfig(scenario="clean")
    conn = open_warehouse(data_dir, config=cfg)
    try:
        fin = run_financial_rollups(conn, config=cfg)
        jet = run_jet_suite(conn, config=cfg, materiality=fin.materiality)
    finally:
        conn.close()

    assert jet.weekend_holiday.empty
    assert jet.round_sum.empty
    assert jet.sod_conflicts.empty
    assert jet.duplicate_vendors.empty
    assert (fin.earnings_quality["risk_tier"] == "LOW").all()
    assert float(fin.beneish_m_score.iloc[-1]["m_score"]) <= -1.78


def test_vendor_kickback_targets_procurement_not_earnings(tmp_path: Path) -> None:
    data_dir = tmp_path / "kickback"
    paths = generate_synthetic_dataset(data_dir, seed=42, scenario="vendor-kickback")
    gt_df = pd.read_parquet(paths["ground_truth"])

    cfg = AuditConfig(scenario="vendor-kickback")
    conn = open_warehouse(data_dir, config=cfg)
    try:
        fin = run_financial_rollups(conn, config=cfg)
        jet = run_jet_suite(conn, config=cfg, materiality=fin.materiality)
    finally:
        conn.close()

    assert len(jet.duplicate_vendors) == 3
    assert len(jet.sod_conflicts) >= 11
    expected_dup = set(
        gt_df.loc[gt_df["rule_tag"].str.startswith("DUP_VENDOR"), "entity_id"].tolist()
    )
    detected_dup = {
        f"{r['vendor_id_a']}|{r['vendor_id_b']}" for _, r in jet.duplicate_vendors.iterrows()
    }
    assert expected_dup.issubset(detected_dup)
    assert fin.earnings_quality.set_index("fiscal_year").loc[2026, "risk_tier"] == "LOW"
    assert float(fin.beneish_m_score.iloc[-1]["m_score"]) <= -1.78


def test_capex_manipulation_triggers_beneish_and_ties_cash_flow(tmp_path: Path) -> None:
    data_dir = tmp_path / "capex"
    generate_synthetic_dataset(data_dir, seed=42, scenario="capex-manipulation")

    cfg = AuditConfig(scenario="capex-manipulation")
    conn = open_warehouse(data_dir, config=cfg)
    try:
        fin = run_financial_rollups(conn, config=cfg)
        jet = run_jet_suite(conn, config=cfg, materiality=fin.materiality)
    finally:
        conn.close()

    beneish = fin.beneish_m_score.iloc[-1]
    assert float(beneish["aqi"]) > 2.5
    assert float(beneish["m_score"]) > -1.78
    assert beneish["beneish_risk_tier"] == "HIGH"
    assert len(jet.round_sum) == 8
    assert len(jet.sod_conflicts) == 4

    bs = fin.balance_sheet.set_index("fiscal_year")
    eq = fin.earnings_quality.set_index("fiscal_year")
    delta_deferred_26 = float(
        bs.loc[2026, "deferred_project_costs"] - bs.loc[2025, "deferred_project_costs"]
    )
    delta_cash_26 = float(bs.loc[2026, "cash"] - bs.loc[2025, "cash"])
    expected_cash_26 = (
        float(eq.loc[2026, "operating_cash_flow"]) - 380_000.0 - delta_deferred_26 - 500_000.0
    )
    assert math.isclose(delta_cash_26, expected_cash_26, abs_tol=0.05)


def test_isa320_materiality_and_tier_classification(tmp_path: Path) -> None:
    data_dir = tmp_path / "mat"
    generate_synthetic_dataset(data_dir, seed=42, scenario="channel-stuffing")

    conn = open_warehouse(data_dir)
    try:
        fin = run_financial_rollups(conn)
    finally:
        conn.close()

    m = fin.materiality
    latest_is = fin.income_statement.sort_values("fiscal_year").iloc[-1]
    expected_pbt = float(latest_is["net_income"]) + float(latest_is["tax_expense"])
    assert math.isclose(m.benchmark_amount, expected_pbt, abs_tol=0.01)
    assert math.isclose(m.overall_materiality, expected_pbt * 0.05, abs_tol=0.02)
    assert math.isclose(m.performance_materiality, m.overall_materiality * 0.75, abs_tol=0.02)
    assert math.isclose(m.clearly_trivial, m.overall_materiality * 0.05, abs_tol=0.02)

    assert classify_materiality(m.performance_materiality + 1.0, m) == "ABOVE_PM"
    assert classify_materiality(m.clearly_trivial + 1.0, m) == "MONITOR"
    assert classify_materiality(max(0.0, m.clearly_trivial - 1.0), m) == "TRIVIAL"


def test_blind_mode_hides_scenario_and_duckdb_excludes_ground_truth(tmp_path: Path) -> None:
    out_dir = tmp_path / "blind_dist"
    run_proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "forensic_gl",
            "run",
            "--out",
            str(out_dir),
            "--scenario",
            "blind",
            "--seed",
            "99",
        ],
        capture_output=True,
        text=True,
        shell=False,
        check=False,
    )
    assert run_proc.returncode == 0, run_proc.stderr

    manifest = load_case_manifest(out_dir / "data")
    assert manifest is not None
    assert manifest["is_blind"] is True
    actual = str(manifest["actual_scenario"])

    html = (out_dir / "audit_workpaper.html").read_text(encoding="utf-8")
    assert "Blind examination" in html
    assert str(manifest["thesis"]) not in html

    # Verify persistent DuckDB excludes ground_truth to avoid spoiling blind cases
    db_path = out_dir / "audit_lab.duckdb"
    conn = duckdb.connect(database=str(db_path), read_only=True)
    try:
        objects = {row[0] for row in conn.execute("SHOW TABLES").fetchall()}
    finally:
        conn.close()
    assert "general_ledger" in objects
    assert "v_beneish_m_score" in objects
    assert "ground_truth" not in objects

    rev_proc = subprocess.run(
        [sys.executable, "-m", "forensic_gl", "reveal", "--out", str(out_dir)],
        capture_output=True,
        text=True,
        shell=False,
        check=False,
    )
    assert rev_proc.returncode == 0, rev_proc.stderr
    assert f"Actual Scenario   : {actual}" in rev_proc.stdout


def test_grade_scores_perfect_and_partial_findings(tmp_path: Path) -> None:
    out_dir = tmp_path / "grade_dist"
    data_dir = out_dir / "data"
    paths = generate_synthetic_dataset(data_dir, seed=42, scenario="channel-stuffing")
    gt_df = pd.read_parquet(paths["ground_truth"])
    truth_ids = sorted(set(gt_df["entity_id"].tolist()))

    perfect_csv = tmp_path / "perfect.csv"
    pd.DataFrame({"entity_id": truth_ids}).to_csv(perfect_csv, index=False)
    perfect = grade_findings(data_dir, perfect_csv)
    assert perfect.precision == 1.0
    assert perfect.recall == 1.0
    assert perfect.f1_score == 1.0
    assert perfect.false_negatives == 0
    assert perfect.missed_exposure_myr == 0.0

    partial_csv = tmp_path / "partial.csv"
    submitted = truth_ids[:5] + ["JE-2026-99999"]
    pd.DataFrame({"entity_id": submitted}).to_csv(partial_csv, index=False)
    partial = grade_findings(data_dir, partial_csv)
    assert partial.true_positives == 5
    assert partial.false_positives == 1
    assert partial.false_negatives == len(truth_ids) - 5
    assert partial.missed_exposure_myr > 0.0

    cli_proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "forensic_gl",
            "grade",
            "--out",
            str(out_dir),
            "--findings",
            str(partial_csv),
        ],
        capture_output=True,
        text=True,
        shell=False,
        check=False,
    )
    assert cli_proc.returncode == 0, cli_proc.stderr
    assert "Forensic GL Lab — Findings Scorecard" in cli_proc.stdout
    assert "Precision" in cli_proc.stdout
