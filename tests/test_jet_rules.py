"""Journal Entry Testing (JET) recall and Benford's Law tests."""

from __future__ import annotations

import math
from pathlib import Path

import pandas as pd

from forensic_gl.generator import generate_synthetic_dataset
from forensic_gl.jet import run_jet_suite
from forensic_gl.warehouse import open_warehouse


def _expected_ids(gt_df: pd.DataFrame, rule_tag: str) -> set[str]:
    return set(gt_df.loc[gt_df["rule_tag"] == rule_tag, "entity_id"].tolist())


def test_jet_rules_detect_all_injected_anomalies(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    paths = generate_synthetic_dataset(data_dir, seed=42)
    gt_df = pd.read_parquet(paths["ground_truth"])

    conn = open_warehouse(data_dir)
    try:
        jet = run_jet_suite(conn)
    finally:
        conn.close()

    # Weekend & Holiday
    detected_wk_hol = set(jet.weekend_holiday["je_id"].tolist())
    assert _expected_ids(gt_df, "WEEKEND_POSTING").issubset(detected_wk_hol)
    assert _expected_ids(gt_df, "HOLIDAY_POSTING").issubset(detected_wk_hol)

    # Round-sum manual JEs
    detected_round = set(jet.round_sum["je_id"].tolist())
    assert _expected_ids(gt_df, "ROUND_SUM").issubset(detected_round)

    # SoD conflicts
    self_detected = set(
        jet.sod_conflicts.loc[
            jet.sod_conflicts["conflict_type"] == "SELF_APPROVAL", "je_id"
        ].tolist()
    )
    unauth_detected = set(
        jet.sod_conflicts.loc[
            jet.sod_conflicts["conflict_type"] == "UNAUTHORIZED_APPROVER", "je_id"
        ].tolist()
    )
    assert _expected_ids(gt_df, "SOD_SELF_APPROVAL").issubset(self_detected)
    assert _expected_ids(gt_df, "SOD_UNAUTHORIZED_APPROVER").issubset(unauth_detected)

    # Duplicate vendor pairs (fuzzy name + shared bank hash)
    detected_pairs = {
        f"{row['vendor_id_a']}|{row['vendor_id_b']}"
        for _, row in jet.duplicate_vendors.iterrows()
    }
    assert _expected_ids(gt_df, "DUP_VENDOR_NAME").issubset(detected_pairs)
    assert _expected_ids(gt_df, "DUP_VENDOR_BANK").issubset(detected_pairs)


def test_benford_first_digit_summary_is_valid(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    generate_synthetic_dataset(data_dir, seed=42)

    conn = open_warehouse(data_dir)
    try:
        jet = run_jet_suite(conn)
    finally:
        conn.close()

    benford = jet.benford
    assert benford.digits_df["leading_digit"].tolist() == list(range(1, 10))
    assert math.isclose(float(benford.digits_df["observed_pct"].sum()), 1.0, abs_tol=1e-4)
    assert math.isclose(float(benford.digits_df["expected_pct"].sum()), 1.0, abs_tol=1e-4)
    assert benford.sample_size > 1000
    assert math.isfinite(benford.chi_square)
    assert math.isfinite(benford.p_value)
    assert benford.conformity_band in {
        "CLOSE_CONFORMITY",
        "ACCEPTABLE_CONFORMITY",
        "MARGINALLY_ACCEPTABLE",
        "NONCONFORMITY",
    }
