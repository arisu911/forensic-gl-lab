"""Command-line interface for forensic-gl-lab (`py -m forensic_gl`)."""

from __future__ import annotations

import argparse
from pathlib import Path

from forensic_gl.config import AuditConfig
from forensic_gl.financials import run_financial_rollups
from forensic_gl.generator import generate_synthetic_dataset
from forensic_gl.jet import run_jet_suite
from forensic_gl.report import export_workpaper
from forensic_gl.warehouse import open_warehouse


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="forensic_gl",
        description="DuckDB-backed General Ledger Forensic Testing (JET) & Earnings Quality Lab",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    run_p = sub.add_parser("run", help="Run JET rules, earnings-quality checks, and export workpaper")
    run_p.add_argument("--out", type=Path, default=Path("dist"), help="Output directory")
    run_p.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="Existing Parquet data directory (generates synthetic data into <out>/data if omitted)",
    )
    run_p.add_argument("--seed", type=int, default=42, help="Random seed for synthetic GL generation")

    gen_p = sub.add_parser("generate", help="Generate deterministic synthetic GL Parquet tables")
    gen_p.add_argument(
        "--out",
        type=Path,
        default=Path("data/synthetic"),
        help="Directory to write Parquet tables",
    )
    gen_p.add_argument("--seed", type=int, default=42, help="Random seed for synthetic GL generation")
    return parser


def _cmd_generate(out_dir: Path, seed: int) -> int:
    paths = generate_synthetic_dataset(out_dir, seed=seed)
    print(f"Generated {len(paths)} Parquet files in {out_dir.resolve()} (seed={seed}).")
    return 0


def _cmd_run(out_dir: Path, data_dir: Path | None, seed: int) -> int:
    cfg = AuditConfig(seed=seed)
    resolved_out = out_dir.resolve()
    if data_dir is None:
        resolved_data = resolved_out / "data"
        generate_synthetic_dataset(resolved_data, seed=seed)
    else:
        resolved_data = data_dir.resolve()

    conn = open_warehouse(resolved_data, config=cfg)
    try:
        financials = run_financial_rollups(conn, config=cfg)
        jet = run_jet_suite(conn, config=cfg)
    finally:
        conn.close()

    exported = export_workpaper(resolved_out, financials, jet, config=cfg)
    latest_eq = financials.earnings_quality.iloc[-1]

    print("Forensic GL Lab — Run Complete")
    print(f"  JEs / Lines       : {financials.total_je_count:,} / {financials.total_line_count:,}")
    print(f"  Ledger Balanced   : {'PASS' if financials.ledger_balanced else 'FAIL'}")
    print(f"  Weekend/Holiday   : {len(jet.weekend_holiday)}")
    print(f"  Round-Sum Manual  : {len(jet.round_sum)}")
    print(f"  SoD Conflicts     : {len(jet.sod_conflicts)}")
    print(f"  Duplicate Vendors : {len(jet.duplicate_vendors)}")
    print(
        f"  Benford MAD       : {jet.benford.mad:.5f} ({jet.benford.conformity_band})"
    )
    print(
        f"  FY{int(latest_eq['fiscal_year'])} Sloan / OCF: "
        f"{latest_eq['sloan_accruals_ratio'] * 100:.2f}% / {latest_eq['ocf_to_net_income']:.2f}x "
        f"[{latest_eq['risk_tier']}]"
    )
    print(f"  Workpaper HTML    : {exported['workpaper_html']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command == "generate":
        return _cmd_generate(args.out, args.seed)
    if args.command == "run":
        return _cmd_run(args.out, args.data_dir, args.seed)
    parser.error(f"Unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
