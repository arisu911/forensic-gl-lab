"""End-to-end CLI and HTML/CSV/Parquet/DuckDB workpaper smoke tests."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def test_cli_run_exports_workpaper_and_exceptions(tmp_path: Path) -> None:
    out_dir = tmp_path / "dist"
    proc = subprocess.run(
        [sys.executable, "-m", "forensic_gl", "run", "--out", str(out_dir), "--seed", "42"],
        capture_output=True,
        text=True,
        shell=False,
        check=False,
    )
    assert proc.returncode == 0, f"CLI failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "Ledger Balanced   : PASS" in proc.stdout
    assert "ISA 320 OM / PM" in proc.stdout
    assert "Beneish M-Score" in proc.stdout

    db_path = out_dir / "audit_lab.duckdb"
    assert db_path.is_file() and db_path.stat().st_size > 0

    html_path = out_dir / "audit_workpaper.html"
    assert html_path.is_file()
    html = html_path.read_text(encoding="utf-8")
    assert "General ledger journal entry testing working paper" in html
    assert "Beneish M-Score earnings manipulation screen" in html
    assert "ISA 320 materiality thresholds" in html
    assert "Basis of preparation, scope limitations, and non-advisory notice" in html
    assert "Hallmark" in html
    assert "(75,423.96)" in html
    assert "<script" not in html.lower()

    expected_tables = (
        "trial_balance",
        "income_statement",
        "balance_sheet",
        "earnings_quality",
        "beneish_m_score",
        "benford_digits",
        "weekend_holiday",
        "round_sum",
        "sod_conflicts",
        "duplicate_vendors",
    )
    exc_dir = out_dir / "exceptions"
    for name in expected_tables:
        csv_file = exc_dir / f"{name}.csv"
        pq_file = exc_dir / f"{name}.parquet"
        assert csv_file.is_file() and csv_file.stat().st_size > 0
        assert pq_file.is_file() and pq_file.stat().st_size > 0
