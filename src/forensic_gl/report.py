"""Workpaper HTML renderer and CSV/Parquet exception exporter."""

from __future__ import annotations

from datetime import UTC, datetime
from importlib import resources
from pathlib import Path

import pandas as pd
from jinja2 import Environment, PackageLoader, select_autoescape

from forensic_gl import __version__
from forensic_gl.config import AuditConfig
from forensic_gl.financials import FinancialResults
from forensic_gl.jet import JETResults

CONFORMITY_LABELS: dict[str, str] = {
    "CLOSE_CONFORMITY": "Close conformity",
    "ACCEPTABLE_CONFORMITY": "Acceptable conformity",
    "MARGINALLY_ACCEPTABLE": "Marginally acceptable",
    "NONCONFORMITY": "Nonconformity",
}

WEEKEND_LABELS: dict[str, str] = {
    "WEEKEND": "Weekend posting",
    "PUBLIC_HOLIDAY": "Gazetted public holiday",
    "WEEKEND_AND_HOLIDAY": "Weekend and public holiday",
}

SOD_LABELS: dict[str, str] = {
    "SELF_APPROVAL": "Self-approved posting",
    "UNAUTHORIZED_APPROVER": "Non-authorising approver",
}

VENDOR_MATCH_LABELS: dict[str, str] = {
    "FUZZY_NAME_MATCH": "Fuzzy name similarity",
    "SHARED_BANK_HASH": "Identical bank account hash",
    "NAME_AND_BANK_MATCH": "Name similarity and identical bank hash",
}

RISK_LABELS: dict[str, str] = {
    "LOW": "Low risk",
    "ELEVATED": "Elevated risk",
    "HIGH": "High risk",
}

BENEISH_LABELS: dict[str, str] = {
    "LOW": "Unlikely manipulator",
    "ELEVATED": "Borderline",
    "HIGH": "Likely manipulator",
}

MATERIALITY_LABELS: dict[str, str] = {
    "ABOVE_PM": "Above perf. mat.",
    "MONITOR": "Monitor",
    "TRIVIAL": "Clearly trivial",
}

SCENARIO_LABELS: dict[str, str] = {
    "channel-stuffing": "Channel stuffing",
    "clean": "Clean baseline",
    "vendor-kickback": "Vendor kickback",
    "capex-manipulation": "Capitalisation manipulation",
    "blind": "Blind examination",
}

ROLE_LABELS: dict[str, str] = {
    "PREPARER": "Preparer",
    "APPROVER": "Approver",
    "ADMIN": "Administrator",
}


def _fmt_accounting(value: float, decimals: int = 2) -> str:
    """Format numbers using MFRS accounting parentheses for negatives."""
    num = float(value)
    if abs(num) < 10 ** (-(decimals + 1)):
        return f"{0.0:,.{decimals}f}"
    if num < 0:
        return f"({abs(num):,.{decimals}f})"
    return f"{num:,.{decimals}f}"


def _fmt_pct_acct(ratio: float, decimals: int = 2) -> str:
    """Format a decimal ratio as a percentage with parentheses for negatives."""
    pct = float(ratio) * 100.0
    if abs(pct) < 10 ** (-(decimals + 1)):
        return f"{0.0:.{decimals}f}%"
    if pct < 0:
        return f"({abs(pct):.{decimals}f}%)"
    return f"{pct:.{decimals}f}%"


def _fmt_ratio_acct(value: float, decimals: int = 2) -> str:
    """Format a multiple (e.g. OCF/NI) with parentheses for negatives."""
    num = float(value)
    if abs(num) < 10 ** (-(decimals + 1)):
        return f"{0.0:.{decimals}f}x"
    if num < 0:
        return f"({abs(num):.{decimals}f}x)"
    return f"{num:.{decimals}f}x"


def _format_date_col(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    if "posting_date" in out.columns and not out.empty:
        out["posting_date_str"] = pd.to_datetime(out["posting_date"]).dt.strftime("%Y-%m-%d")
    elif "posting_date" in out.columns:
        out["posting_date_str"] = pd.Series(dtype="str")
    return out


def _map_label(value: object, mapping: dict[str, str]) -> str:
    key = str(value)
    return mapping.get(key, key.replace("_", " ").capitalize())


def _build_jinja_env() -> Environment:
    env = Environment(
        loader=PackageLoader("forensic_gl", "templates"),
        autoescape=select_autoescape(["html", "xml", "j2"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["acct"] = _fmt_accounting
    env.filters["pct_acct"] = _fmt_pct_acct
    env.filters["ratio_acct"] = _fmt_ratio_acct
    return env


def _build_financial_schedule_rows(
    financials: FinancialResults,
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    """Merge Income Statement and Earnings-Quality rows by fiscal year for Schedule A."""
    is_df = financials.income_statement.copy()
    eq_df = financials.earnings_quality.copy()
    merged = is_df.merge(
        eq_df,
        on=["fiscal_year", "revenue", "depreciation", "net_income"],
        how="inner",
    ).sort_values("fiscal_year")
    merged["risk_label"] = merged["risk_tier"].apply(lambda v: _map_label(v, RISK_LABELS))

    bs_rows = financials.balance_sheet.sort_values("fiscal_year").to_dict(orient="records")
    for row in bs_rows:
        fy = int(row["fiscal_year"])
        row["period_label"] = (
            f"Opening ({fy})" if fy == int(bs_rows[0]["fiscal_year"]) else f"Year {fy}"
        )
    return merged.to_dict(orient="records"), bs_rows


def _prepare_beneish_rows(df: pd.DataFrame) -> list[dict[str, object]]:
    if df.empty:
        return []
    out = df.copy()
    out["risk_label"] = out["beneish_risk_tier"].apply(lambda v: _map_label(v, BENEISH_LABELS))
    return out.to_dict(orient="records")


def _prepare_benford_rows(benford_df: pd.DataFrame) -> list[dict[str, object]]:
    rows = benford_df.to_dict(orient="records")
    max_pct = max(
        float(benford_df["observed_pct"].max()),
        float(benford_df["expected_pct"].max()),
        0.35,
    )
    axis_max = max(0.35, round((max_pct + 0.04) * 20) / 20)
    plot_width = 460.0
    for row in rows:
        obs_w = max(0.0, (float(row["observed_pct"]) / axis_max) * plot_width)
        exp_x = max(0.0, (float(row["expected_pct"]) / axis_max) * plot_width)
        row["bar_width_px"] = round(obs_w, 1)
        row["exp_marker_x"] = round(exp_x, 1)
        row["axis_max_pct"] = int(round(axis_max * 100))
    return rows


def _attach_mat_label(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    if "materiality_tier" in out.columns and not out.empty:
        out["materiality_label"] = out["materiality_tier"].apply(
            lambda v: _map_label(v, MATERIALITY_LABELS)
        )
    else:
        out["materiality_label"] = pd.Series(dtype="str")
        if "materiality_tier" not in out.columns:
            out["materiality_tier"] = pd.Series(dtype="str")
    return out


def export_workpaper(
    output_dir: Path,
    financials: FinancialResults,
    jet: JETResults,
    config: AuditConfig | None = None,
    *,
    manifest: dict[str, object] | None = None,
) -> dict[str, Path]:
    """Export Loom-styled HTML working paper plus CSV and Parquet exception tables."""
    cfg = config or AuditConfig()
    out = Path(output_dir).resolve()
    exc_dir = out / "exceptions"
    exc_dir.mkdir(parents=True, exist_ok=True)

    tables: dict[str, pd.DataFrame] = {
        "trial_balance": financials.trial_balance,
        "income_statement": financials.income_statement,
        "balance_sheet": financials.balance_sheet,
        "earnings_quality": financials.earnings_quality,
        "beneish_m_score": financials.beneish_m_score,
        "benford_digits": jet.benford.digits_df,
        "weekend_holiday": jet.weekend_holiday,
        "round_sum": jet.round_sum,
        "sod_conflicts": jet.sod_conflicts,
        "duplicate_vendors": jet.duplicate_vendors,
    }

    exported: dict[str, Path] = {}
    for name, df in tables.items():
        csv_path = exc_dir / f"{name}.csv"
        pq_path = exc_dir / f"{name}.parquet"
        df.to_csv(csv_path, index=False)
        df.to_parquet(pq_path, index=False)
        exported[f"{name}_csv"] = csv_path
        exported[f"{name}_parquet"] = pq_path

    schedule_rows, bs_rows = _build_financial_schedule_rows(financials)
    latest_eq = schedule_rows[-1]
    beneish_rows = _prepare_beneish_rows(financials.beneish_m_score)
    period_span = f"FY{int(schedule_rows[0]['fiscal_year'])} to FY{int(latest_eq['fiscal_year'])}"

    # Never leak the hidden scenario when running in blind practice mode.
    if manifest is not None and bool(manifest.get("is_blind")):
        case_display_label = SCENARIO_LABELS["blind"]
    elif manifest is not None and manifest.get("actual_scenario"):
        case_display_label = _map_label(manifest["actual_scenario"], SCENARIO_LABELS)
    else:
        case_display_label = _map_label(cfg.scenario, SCENARIO_LABELS)

    wk_df = _attach_mat_label(_format_date_col(jet.weekend_holiday))
    if not wk_df.empty:
        wk_df["flag_reason_label"] = wk_df["flag_reason"].apply(
            lambda v: _map_label(v, WEEKEND_LABELS)
        )
    else:
        wk_df["flag_reason_label"] = pd.Series(dtype="str")

    round_df = _attach_mat_label(_format_date_col(jet.round_sum))

    sod_df = _attach_mat_label(_format_date_col(jet.sod_conflicts))
    if not sod_df.empty:
        sod_df["conflict_type_label"] = sod_df["conflict_type"].apply(
            lambda v: _map_label(v, SOD_LABELS)
        )
        sod_df["preparer_role_label"] = sod_df["preparer_role"].apply(
            lambda v: _map_label(v, ROLE_LABELS)
        )
        sod_df["approver_role_label"] = sod_df["approver_role"].apply(
            lambda v: _map_label(v, ROLE_LABELS)
        )
    else:
        sod_df["conflict_type_label"] = pd.Series(dtype="str")
        sod_df["preparer_role_label"] = pd.Series(dtype="str")
        sod_df["approver_role_label"] = pd.Series(dtype="str")

    dup_df = _attach_mat_label(jet.duplicate_vendors)
    if not dup_df.empty:
        dup_df["match_type_label"] = dup_df["match_type"].apply(
            lambda v: _map_label(v, VENDOR_MATCH_LABELS)
        )
    else:
        dup_df["match_type_label"] = pd.Series(dtype="str")

    benford_rows = _prepare_benford_rows(jet.benford.digits_df)
    axis_max_pct = int(benford_rows[0]["axis_max_pct"]) if benford_rows else 35

    summary = {
        "weekend_holiday_count": int(len(jet.weekend_holiday)),
        "weekend_holiday_exposure": float(jet.weekend_holiday["je_amount"].sum())
        if not jet.weekend_holiday.empty
        else 0.0,
        "round_sum_count": int(len(jet.round_sum)),
        "round_sum_exposure": float(jet.round_sum["je_amount"].sum())
        if not jet.round_sum.empty
        else 0.0,
        "sod_count": int(len(jet.sod_conflicts)),
        "sod_exposure": float(jet.sod_conflicts["je_amount"].sum())
        if not jet.sod_conflicts.empty
        else 0.0,
        "dup_vendor_count": int(len(jet.duplicate_vendors)),
        "dup_vendor_exposure": float(jet.duplicate_vendors["combined_spend"].sum())
        if not jet.duplicate_vendors.empty
        else 0.0,
        "total_exceptions": int(
            len(jet.weekend_holiday)
            + len(jet.round_sum)
            + len(jet.sod_conflicts)
            + len(jet.duplicate_vendors)
        ),
        "period_span": period_span,
        "case_display_label": case_display_label,
        "benford_conformity_label": _map_label(jet.benford.conformity_band, CONFORMITY_LABELS),
        "benford_axis_max_pct": axis_max_pct,
        "benford_ticks": [
            {"pct": int(round(axis_max_pct * frac)), "x": round(460.0 * frac, 1)}
            for frac in (0.0, 0.25, 0.5, 0.75, 1.0)
        ],
    }

    env = _build_jinja_env()
    template = env.get_template("workpaper.html.j2")
    html = template.render(
        version=__version__,
        config=cfg,
        generated_at=datetime.now(UTC).strftime("%Y-%m-%d %H:%M"),
        financials=financials,
        materiality=financials.materiality,
        schedule_rows=schedule_rows,
        bs_rows=bs_rows,
        beneish_rows=beneish_rows,
        latest_eq=latest_eq,
        benford=jet.benford,
        benford_rows=benford_rows,
        weekend_holiday_rows=wk_df.to_dict(orient="records"),
        round_sum_rows=round_df.to_dict(orient="records"),
        sod_rows=sod_df.to_dict(orient="records"),
        dup_vendor_rows=dup_df.to_dict(orient="records"),
        summary=summary,
    )

    _ = resources.files("forensic_gl.templates").joinpath("workpaper.html.j2")

    workpaper_path = out / "audit_workpaper.html"
    workpaper_path.write_text(html, encoding="utf-8")
    exported["workpaper_html"] = workpaper_path
    return exported
