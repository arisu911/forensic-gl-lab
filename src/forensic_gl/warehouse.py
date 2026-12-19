"""DuckDB in-memory warehouse loader for forensic GL Parquet tables."""

from __future__ import annotations

from importlib import resources
from pathlib import Path

import duckdb
import pandas as pd

from forensic_gl.config import AuditConfig


def load_sql_resource(filename: str) -> str:
    """Load a packaged SQL file from forensic_gl.sql."""
    return resources.files("forensic_gl.sql").joinpath(filename).read_text(encoding="utf-8")


def parse_named_sql(sql_text: str) -> dict[str, str]:
    """Split a SQL file annotated with `-- name: <query_name>` blocks."""
    queries: dict[str, str] = {}
    current_name: str | None = None
    buffer: list[str] = []

    for line in sql_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("-- name:"):
            if current_name is not None:
                queries[current_name] = "\n".join(buffer).strip()
            current_name = stripped.split(":", 1)[1].strip()
            buffer = []
        else:
            buffer.append(line)

    if current_name is not None:
        queries[current_name] = "\n".join(buffer).strip()

    return queries


def _resolve_table_path(data_dir: Path, stem: str) -> Path:
    base = data_dir.resolve()
    candidate = (base / f"{stem}.parquet").resolve()
    if not candidate.is_relative_to(base):
        raise ValueError(f"Invalid table path outside data directory: {candidate}")
    if not candidate.is_file():
        raise FileNotFoundError(f"Required Parquet file not found: {candidate}")
    return candidate


def open_warehouse(data_dir: Path, config: AuditConfig | None = None) -> duckdb.DuckDBPyConnection:
    """Open an in-memory DuckDB connection, load Parquet tables, and build rollup views."""
    cfg = config or AuditConfig()
    conn = duckdb.connect(database=":memory:")

    required_tables = ("chart_of_accounts", "users", "vendors", "general_ledger")
    for table_name in required_tables:
        table_path = _resolve_table_path(data_dir, table_name)
        conn.execute(
            f"CREATE OR REPLACE TABLE {table_name} AS SELECT * FROM read_parquet(?)",
            [str(table_path)],
        )

    holidays_df = pd.DataFrame(
        {"holiday_date": pd.to_datetime(list(cfg.malaysian_holidays)).date}
    )
    conn.register("_holidays_df", holidays_df)
    conn.execute(
        "CREATE OR REPLACE TABLE public_holidays AS "
        "SELECT CAST(holiday_date AS DATE) AS holiday_date FROM _holidays_df"
    )
    conn.unregister("_holidays_df")

    conn.execute(load_sql_resource("rollup_trial_balance.sql"))
    conn.execute(load_sql_resource("earnings_quality.sql"))
    return conn
