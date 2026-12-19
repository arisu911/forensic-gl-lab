"""Interactive practice helpers: blind-case manifests and self-grading against ground truth."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import pandas as pd


@dataclass(frozen=True)
class GradeResult:
    """Self-grading scorecard comparing user-flagged entities against ground_truth.parquet."""

    true_positives: int
    false_positives: int
    false_negatives: int
    precision: float
    recall: float
    f1_score: float
    flagged_exposure_myr: float
    missed_exposure_myr: float
    missed_entity_ids: tuple[str, ...]
    false_positive_ids: tuple[str, ...]


def load_case_manifest(data_dir: Path) -> dict[str, object] | None:
    """Load `case_manifest.json` from a generated data directory if present."""
    manifest_path = Path(data_dir).resolve() / "case_manifest.json"
    if not manifest_path.is_file():
        return None
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"Invalid case manifest format in {manifest_path}")
    return raw


def _build_exposure_map(data_dir: Path, truth_ids: set[str]) -> dict[str, float]:
    """Compute MYR exposure for every JE or vendor pair (`VND-A|VND-B`)."""
    gl_path = data_dir / "general_ledger.parquet"
    if not gl_path.is_file():
        return {}
    gl_df = pd.read_parquet(gl_path)

    exposure: dict[str, float] = {}
    je_totals = gl_df.groupby("je_id")["debit"].sum()
    for je_id, amt in je_totals.items():
        exposure[str(je_id)] = round(float(amt), 2)

    vendor_spend = (
        gl_df.loc[gl_df["vendor_id"].notna() & (gl_df["entry_source"] != "OPENING")]
        .groupby("vendor_id")["debit"]
        .sum()
    )
    for eid in truth_ids:
        if "|" in eid:
            parts = [p.strip() for p in eid.split("|", 1)]
            if len(parts) == 2:
                spend = float(vendor_spend.get(parts[0], 0.0)) + float(
                    vendor_spend.get(parts[1], 0.0)
                )
                exposure[eid] = round(spend, 2)
    return exposure


def _load_submitted_ids(findings_csv: Path) -> set[str]:
    csv_path = Path(findings_csv).resolve()
    if not csv_path.is_file():
        raise FileNotFoundError(f"Findings CSV not found: {csv_path}")
    df = pd.read_csv(csv_path, dtype=str)
    if "entity_id" in df.columns:
        col = "entity_id"
    elif "je_id" in df.columns:
        col = "je_id"
    else:
        raise ValueError(
            "Findings CSV must contain an `entity_id` column (or `je_id` for voucher-only checks)."
        )
    return {
        str(val).strip()
        for val in df[col].dropna().tolist()
        if str(val).strip()
    }


def grade_findings(data_dir: Path, findings_csv: Path) -> GradeResult:
    """Score a user's CSV of flagged vouchers/vendor pairs against ground_truth.parquet."""
    resolved_dir = Path(data_dir).resolve()
    gt_path = resolved_dir / "ground_truth.parquet"
    if not gt_path.is_file():
        raise FileNotFoundError(f"Ground truth manifest not found: {gt_path}")

    gt_df = pd.read_parquet(gt_path)
    truth_ids = {str(v).strip() for v in gt_df["entity_id"].dropna().tolist() if str(v).strip()}
    submitted_ids = _load_submitted_ids(findings_csv)

    tp_ids = truth_ids & submitted_ids
    fp_ids = submitted_ids - truth_ids
    fn_ids = truth_ids - submitted_ids

    tp = len(tp_ids)
    fp = len(fp_ids)
    fn = len(fn_ids)

    if len(truth_ids) == 0 and len(submitted_ids) == 0:
        precision, recall, f1 = 1.0, 1.0, 1.0
    else:
        precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0

    exposure_map = _build_exposure_map(resolved_dir, truth_ids)
    flagged_exposure = round(sum(exposure_map.get(eid, 0.0) for eid in tp_ids), 2)
    missed_exposure = round(sum(exposure_map.get(eid, 0.0) for eid in fn_ids), 2)

    return GradeResult(
        true_positives=tp,
        false_positives=fp,
        false_negatives=fn,
        precision=round(precision, 4),
        recall=round(recall, 4),
        f1_score=round(f1, 4),
        flagged_exposure_myr=flagged_exposure,
        missed_exposure_myr=missed_exposure,
        missed_entity_ids=tuple(sorted(fn_ids)),
        false_positive_ids=tuple(sorted(fp_ids)),
    )
