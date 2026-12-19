"""Command-line interface for forensic-gl-lab (`py -m forensic_gl`)."""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from forensic_gl.config import VALID_SCENARIOS, AuditConfig
from forensic_gl.financials import run_financial_rollups
from forensic_gl.generator import generate_synthetic_dataset
from forensic_gl.jet import run_jet_suite
from forensic_gl.practice import grade_findings, load_case_manifest
from forensic_gl.report import export_workpaper
from forensic_gl.warehouse import open_warehouse


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="forensic_gl",
        description="DuckDB-backed General Ledger Forensic Testing (JET) & Earnings Quality Lab",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    run_p = sub.add_parser(
        "run",
        help="Run JET rules, ISA 320 materiality, Beneish M-Score, and export workpaper + DuckDB",
    )
    run_p.add_argument("--out", type=Path, default=Path("dist"), help="Output directory")
    run_p.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="Existing Parquet data directory (generates synthetic data into <out>/data if omitted)",
    )
    run_p.add_argument("--seed", type=int, default=42, help="Random seed for synthetic GL generation")
    run_p.add_argument(
        "--scenario",
        choices=VALID_SCENARIOS,
        default="channel-stuffing",
        help="Audit case scenario (use `blind` for unlabelled practice mode)",
    )

    gen_p = sub.add_parser("generate", help="Generate deterministic synthetic GL Parquet tables")
    gen_p.add_argument(
        "--out",
        type=Path,
        default=Path("data/synthetic"),
        help="Directory to write Parquet tables",
    )
    gen_p.add_argument("--seed", type=int, default=42, help="Random seed for synthetic GL generation")
    gen_p.add_argument(
        "--scenario",
        choices=VALID_SCENARIOS,
        default="channel-stuffing",
        help="Audit case scenario (use `blind` for unlabelled practice mode)",
    )

    rev_p = sub.add_parser("reveal", help="Reveal the underlying scenario for a blind practice run")
    rev_p.add_argument("--out", type=Path, default=Path("dist"), help="Run output directory")
    rev_p.add_argument("--data-dir", type=Path, default=None, help="Explicit Parquet data directory")

    grade_p = sub.add_parser(
        "grade",
        help="Score manually flagged vouchers/vendor pairs CSV against ground_truth.parquet",
    )
    grade_p.add_argument("--findings", type=Path, required=True, help="CSV with entity_id column")
    grade_p.add_argument("--out", type=Path, default=Path("dist"), help="Run output directory")
    grade_p.add_argument("--data-dir", type=Path, default=None, help="Explicit Parquet data directory")
    return parser


def _resolve_data_dir(out_dir: Path, data_dir: Path | None) -> Path:
    if data_dir is not None:
        return data_dir.resolve()
    return out_dir.resolve() / "data"


def _cmd_generate(out_dir: Path, seed: int, scenario: str) -> int:
    paths = generate_synthetic_dataset(out_dir, seed=seed, scenario=scenario)
    label = "blind (hidden)" if scenario == "blind" else scenario
    print(
        f"Generated {len(paths)} artifacts in {out_dir.resolve()} "
        f"(seed={seed}, scenario={label})."
    )
    return 0


def _cmd_run(out_dir: Path, data_dir: Path | None, seed: int, scenario: str) -> int:
    cfg = AuditConfig(seed=seed, scenario=scenario)
    resolved_out = out_dir.resolve()
    resolved_out.mkdir(parents=True, exist_ok=True)
    if data_dir is None:
        resolved_data = resolved_out / "data"
        generate_synthetic_dataset(resolved_data, seed=seed, scenario=scenario)
    else:
        resolved_data = data_dir.resolve()

    manifest = load_case_manifest(resolved_data)
    db_path = resolved_out / "audit_lab.duckdb"
    conn = open_warehouse(resolved_data, config=cfg, db_path=db_path)
    try:
        financials = run_financial_rollups(conn, config=cfg)
        jet = run_jet_suite(conn, config=cfg, materiality=financials.materiality)
    finally:
        conn.close()

    exported = export_workpaper(
        resolved_out,
        financials,
        jet,
        config=cfg,
        manifest=manifest,
    )
    latest_eq = financials.earnings_quality.iloc[-1]
    case_label = (
        "blind (run `py -m forensic_gl reveal` when finished)"
        if (manifest is not None and bool(manifest.get("is_blind")))
        else str(manifest.get("actual_scenario", scenario) if manifest else scenario)
    )
    beneish_line = "n/a"
    if not financials.beneish_m_score.empty:
        latest_b = financials.beneish_m_score.iloc[-1]
        beneish_line = f"{latest_b['m_score']:.3f} [{latest_b['beneish_risk_tier']}]"

    print("Forensic GL Lab — Run Complete")
    print(f"  Case Scenario     : {case_label}")
    print(f"  JEs / Lines       : {financials.total_je_count:,} / {financials.total_line_count:,}")
    print(f"  Ledger Balanced   : {'PASS' if financials.ledger_balanced else 'FAIL'}")
    print(
        f"  ISA 320 OM / PM   : MYR {financials.materiality.overall_materiality:,.2f} / "
        f"MYR {financials.materiality.performance_materiality:,.2f}"
    )
    print(f"  Weekend/Holiday   : {len(jet.weekend_holiday)}")
    print(f"  Round-Sum Manual  : {len(jet.round_sum)}")
    print(f"  SoD Conflicts     : {len(jet.sod_conflicts)}")
    print(f"  Duplicate Vendors : {len(jet.duplicate_vendors)}")
    print(f"  Benford MAD       : {jet.benford.mad:.5f} ({jet.benford.conformity_band})")
    print(
        f"  FY{int(latest_eq['fiscal_year'])} Sloan / OCF: "
        f"{latest_eq['sloan_accruals_ratio'] * 100:.2f}% / {latest_eq['ocf_to_net_income']:.2f}x "
        f"[{latest_eq['risk_tier']}]"
    )
    print(f"  Beneish M-Score   : {beneish_line}")
    print(f"  Audit Lab DuckDB  : {db_path}")
    print(f"  Workpaper HTML    : {exported['workpaper_html']}")
    return 0


def _cmd_reveal(out_dir: Path, data_dir: Path | None) -> int:
    resolved_data = _resolve_data_dir(out_dir, data_dir)
    manifest = load_case_manifest(resolved_data)
    if manifest is None:
        raise FileNotFoundError(f"case_manifest.json not found in {resolved_data}")

    print("Forensic GL Lab — Case Reveal")
    print(f"  Actual Scenario   : {manifest['actual_scenario']}")
    print(f"  Requested Mode    : {manifest['requested_mode']} (seed={manifest['seed']})")
    print(f"  Thesis            : {manifest['thesis']}")
    signals = manifest.get("expected_signals", [])
    if isinstance(signals, list) and signals:
        print("  Expected Signals  :")
        for sig in signals:
            print(f"    - {sig}")

    gt_path = resolved_data / "ground_truth.parquet"
    if gt_path.is_file():
        gt_df = pd.read_parquet(gt_path)
        print(f"  Ground Truth Rows : {len(gt_df)}")
        if not gt_df.empty:
            for tag, count in gt_df["rule_tag"].value_counts().sort_index().items():
                print(f"    - {tag}: {int(count)}")
    return 0


def _cmd_grade(out_dir: Path, data_dir: Path | None, findings_csv: Path) -> int:
    resolved_data = _resolve_data_dir(out_dir, data_dir)
    result = grade_findings(resolved_data, findings_csv)
    print("Forensic GL Lab — Findings Scorecard")
    print(f"  True Positives    : {result.true_positives}")
    print(f"  False Positives   : {result.false_positives}")
    print(f"  False Negatives   : {result.false_negatives}")
    print(f"  Precision         : {result.precision * 100:.2f}%")
    print(f"  Recall            : {result.recall * 100:.2f}%")
    print(f"  F1 Score          : {result.f1_score * 100:.2f}%")
    print(f"  Flagged Exposure  : MYR {result.flagged_exposure_myr:,.2f}")
    print(f"  Missed Exposure   : MYR {result.missed_exposure_myr:,.2f}")
    if result.missed_entity_ids:
        preview = ", ".join(result.missed_entity_ids[:10])
        suffix = "..." if len(result.missed_entity_ids) > 10 else ""
        print(f"  Missed IDs        : {preview}{suffix}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command == "generate":
        return _cmd_generate(args.out, args.seed, args.scenario)
    if args.command == "run":
        return _cmd_run(args.out, args.data_dir, args.seed, args.scenario)
    if args.command == "reveal":
        return _cmd_reveal(args.out, args.data_dir)
    if args.command == "grade":
        return _cmd_grade(args.out, args.data_dir, args.findings)
    parser.error(f"Unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
