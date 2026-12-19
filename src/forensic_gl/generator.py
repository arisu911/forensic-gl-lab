"""Deterministic multi-scenario synthetic general-ledger generator (MYR corporate entity)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from forensic_gl.config import (
    DEFAULT_MALAYSIAN_HOLIDAYS,
    REAL_SCENARIOS,
    VALID_SCENARIOS,
)

SCENARIO_METADATA: dict[str, dict[str, object]] = {
    "channel-stuffing": {
        "thesis": (
            "Late-period revenue acceleration via uncollected credit sales, top-side manual "
            "receivable entries, weekend/holiday postings, SoD bypasses, and duplicate vendors."
        ),
        "expected_signals": [
            "FY2026 Sloan accruals ratio above 8% and OCF/NI below 0.70x",
            "Beneish M-Score above -1.78 driven by elevated DSRI and TATA",
            "Non-business-day, round-sum, and SoD-conflicted manual entries",
            "Duplicate/collusive vendor pairs and split invoices under RM 50,000",
        ],
    },
    "clean": {
        "thesis": (
            "Healthy baseline entity with normal operating variability, timely cash collection, "
            "and zero injected management override, SoD bypass, or vendor duplication anomalies."
        ),
        "expected_signals": [
            "Zero JET exceptions across Schedules C1 to C4",
            "LOW earnings-quality risk in both FY2025 and FY2026",
            "Beneish M-Score at or below -1.78 (unlikely manipulator)",
        ],
    },
    "vendor-kickback": {
        "thesis": (
            "Procurement collusion involving duplicate/shell vendors sharing bank details, "
            "split AP invoices immediately below RM 50,000, SoD overrides, and off-hours postings."
        ),
        "expected_signals": [
            "Healthy revenue, cash conversion, and Beneish M-Score (at or below -1.78)",
            "Three flagged duplicate or shared-bank vendor pairs with elevated AP spend",
            "Benford digit-4 spike from split invoices below approval thresholds",
            "SoD self-approvals, non-authorising approvers, and weekend/holiday AP postings",
        ],
    },
    "capex-manipulation": {
        "thesis": (
            "Improper capitalisation of recurring overhead and consulting expenses into "
            "Deferred Project Costs (1600) in FY2026 to inflate earnings and deteriorate asset quality."
        ),
        "expected_signals": [
            "Beneish M-Score above -1.78 driven by elevated AQI and positive accruals",
            "Large manual reclassification entries debiting account 1600",
            "Round-sum, weekend, and self-approved SoD entries in FY2026 Q3 to Q4",
        ],
    },
}


def resolve_scenario(scenario: str, seed: int) -> tuple[str, bool]:
    """Validate scenario name and resolve `blind` deterministically from seed."""
    normalized = scenario.strip().lower()
    if normalized not in VALID_SCENARIOS:
        raise ValueError(
            f"Unknown scenario {scenario!r}. Expected one of: {', '.join(VALID_SCENARIOS)}."
        )
    if normalized == "blind":
        digest = hashlib.sha256(f"blind:{seed}".encode()).digest()
        chosen = REAL_SCENARIOS[digest[0] % len(REAL_SCENARIOS)]
        return chosen, True
    return normalized, False


def _hash_bank_account(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _cents_to_float(cents: int) -> float:
    return round(cents / 100.0, 2)


def _is_business_day(d: date, holidays: set[date]) -> bool:
    return d.weekday() < 5 and d not in holidays


def _business_days_in_month(year: int, month: int, holidays: set[date]) -> list[date]:
    cur = date(year, month, 1)
    days: list[date] = []
    while cur.month == month:
        if _is_business_day(cur, holidays):
            days.append(cur)
        cur += timedelta(days=1)
    return days


@dataclass
class _JEBuilder:
    """Helper that appends strictly balanced journal entries using integer cents."""

    lines: list[dict[str, object]]
    ground_truth: list[dict[str, object]]
    je_counter: int = 1

    def add_je(
        self,
        posting_date: date,
        entry_source: str,
        description: str,
        preparer_id: str,
        approver_id: str,
        entries: list[tuple[str, int, int, str | None]],
        *,
        fiscal_period_override: int | None = None,
        anomaly_tags: tuple[str, ...] = (),
    ) -> str:
        """Append a balanced JE. Each tuple is (account_code, dr_cents, cr_cents, vendor_id)."""
        dr_total = sum(e[1] for e in entries)
        cr_total = sum(e[2] for e in entries)
        if dr_total != cr_total:
            raise ValueError(
                f"Unbalanced JE ({description}): debit={dr_total} cents != credit={cr_total} cents"
            )
        if dr_total <= 0:
            raise ValueError(f"JE ({description}) must have positive total amount")

        je_id = f"JE-{posting_date.year}-{self.je_counter:05d}"
        self.je_counter += 1
        fiscal_year = posting_date.year
        fiscal_period = (
            fiscal_period_override if fiscal_period_override is not None else posting_date.month
        )

        for line_no, (account_code, dr_cents, cr_cents, vendor_id) in enumerate(entries, start=1):
            self.lines.append(
                {
                    "je_id": je_id,
                    "line_no": line_no,
                    "posting_date": pd.Timestamp(posting_date),
                    "fiscal_year": int(fiscal_year),
                    "fiscal_period": int(fiscal_period),
                    "account_code": str(account_code),
                    "debit": _cents_to_float(dr_cents),
                    "credit": _cents_to_float(cr_cents),
                    "entry_source": str(entry_source),
                    "description": str(description),
                    "preparer_id": str(preparer_id),
                    "approver_id": str(approver_id),
                    "vendor_id": vendor_id,
                }
            )

        for tag in anomaly_tags:
            self.ground_truth.append(
                {
                    "rule_tag": tag,
                    "entity_type": "JE",
                    "entity_id": je_id,
                }
            )

        return je_id


def _build_chart_of_accounts() -> pd.DataFrame:
    rows = [
        ("1000", "Cash and Bank", "ASSET", "DR"),
        ("1100", "Trade Receivables", "ASSET", "DR"),
        ("1200", "Inventory", "ASSET", "DR"),
        ("1500", "Property Plant and Equipment", "ASSET", "DR"),
        ("1590", "Accumulated Depreciation", "ASSET", "CR"),
        ("1600", "Deferred Project Costs", "ASSET", "DR"),
        ("2000", "Trade Payables", "LIABILITY", "CR"),
        ("2100", "Accrued Expenses", "LIABILITY", "CR"),
        ("2200", "Tax Payable", "LIABILITY", "CR"),
        ("2500", "Long-Term Loan", "LIABILITY", "CR"),
        ("3000", "Share Capital", "EQUITY", "CR"),
        ("3100", "Retained Earnings", "EQUITY", "CR"),
        ("4000", "Sales Revenue", "REVENUE", "CR"),
        ("5000", "Cost of Goods Sold", "EXPENSE", "DR"),
        ("6000", "Salaries and Wages", "EXPENSE", "DR"),
        ("6100", "Utilities and Overhead", "EXPENSE", "DR"),
        ("6200", "Professional and Consulting Fees", "EXPENSE", "DR"),
        ("6300", "Depreciation Expense", "EXPENSE", "DR"),
        ("7000", "Income Tax Expense", "EXPENSE", "DR"),
    ]
    return pd.DataFrame(
        rows,
        columns=["account_code", "account_name", "account_type", "normal_balance"],
    )


def _build_users() -> pd.DataFrame:
    rows = [
        ("USR-01", "Aina Rahman", "AP Clerk", "PREPARER"),
        ("USR-02", "Boon Lee Tan", "AR Accountant", "PREPARER"),
        ("USR-03", "Chitra Nair", "GL Accountant", "PREPARER"),
        ("USR-04", "Daniel Lim", "Staff Accountant", "PREPARER"),
        ("USR-05", "Farah Aziz", "AP Analyst", "PREPARER"),
        ("USR-06", "Goh Wei Ming", "Senior Accountant", "APPROVER"),
        ("USR-07", "Hafiz Ismail", "Accounting Manager", "APPROVER"),
        ("USR-08", "Irene Chong", "Financial Controller", "APPROVER"),
        ("USR-09", "Jason Wong", "VP Finance", "APPROVER"),
        ("USR-10", "Kavita Rao", "ERP System Admin", "ADMIN"),
    ]
    return pd.DataFrame(rows, columns=["user_id", "full_name", "title", "role"])


def _build_vendors(include_duplicates: bool) -> tuple[pd.DataFrame, list[tuple[str, str, str]]]:
    base_vendors = [
        ("VND-001", "Petaling Packaging Sdn Bhd", "Packaging", "MYBANK-10001"),
        ("VND-002", "Selangor Freight Services Sdn Bhd", "Logistics", "MYBANK-10002"),
        ("VND-003", "Penang Precision Parts Sdn Bhd", "Components", "MYBANK-10003"),
        ("VND-004", "Johor Chemical Supply Sdn Bhd", "Materials", "MYBANK-10004"),
        ("VND-005", "Tenaga Industrial Energy Bhd", "Utilities", "MYBANK-10005"),
        ("VND-006", "Kuala Lumpur Cloud Systems Sdn Bhd", "IT Services", "MYBANK-10006"),
        ("VND-007", "Ipoh Timber & Crates Sdn Bhd", "Packaging", "MYBANK-10007"),
        ("VND-008", "Melaka Industrial Hardware Sdn Bhd", "Maintenance", "MYBANK-10008"),
        ("VND-009", "Shah Alam Cold Chain Sdn Bhd", "Logistics", "MYBANK-10009"),
        ("VND-010", "Bintulu Resin Trading Sdn Bhd", "Materials", "MYBANK-10010"),
        ("VND-011", "Perak Steel Fasteners Sdn Bhd", "Components", "MYBANK-10011"),
        ("VND-012", "Seremban Facility Care Sdn Bhd", "Maintenance", "MYBANK-10012"),
        ("VND-013", "Cyberjaya Audit & Advisory PLT", "Consulting", "MYBANK-10013"),
        ("VND-014", "Subang Office Furnishings Sdn Bhd", "Admin", "MYBANK-10014"),
        ("VND-015", "Kuching Maritime Cargo Sdn Bhd", "Logistics", "MYBANK-10015"),
        ("VND-016", "Kota Kinabalu Distribution Sdn Bhd", "Logistics", "MYBANK-10016"),
        ("VND-017", "Putrajaya Legal Partners LLP", "Consulting", "MYBANK-10017"),
        ("VND-018", "Bangsar Creative Print Sdn Bhd", "Marketing", "MYBANK-10018"),
        ("VND-019", "Cheras Safety Gear Sdn Bhd", "Maintenance", "MYBANK-10019"),
        ("VND-020", "Puchong Electronics Components Sdn Bhd", "Components", "MYBANK-10020"),
        ("VND-021", "Nilai Pallet Manufacturing Sdn Bhd", "Packaging", "MYBANK-10021"),
        ("VND-022", "Batu Caves Polymers Sdn Bhd", "Materials", "MYBANK-10022"),
        ("VND-023", "Rawang Machinery Rental Sdn Bhd", "Equipment", "MYBANK-10023"),
        ("VND-024", "Bukit Mertajam Labeling Sdn Bhd", "Packaging", "MYBANK-10024"),
    ]
    injected_pairs: list[tuple[str, str, str]] = []
    if include_duplicates:
        base_vendors.extend(
            [
                # Duplicate Pair 1: punctuation variation
                ("VND-025", "Syarikat Maju Jaya Sdn Bhd", "Consulting", "MYBANK-20025"),
                ("VND-026", "Syarikat Maju Jaya Sdn. Bhd.", "Consulting", "MYBANK-20026"),
                # Duplicate Pair 2: typo variation
                ("VND-027", "Klang Valley Logistics Trading", "Logistics", "MYBANK-20027"),
                ("VND-028", "Klang Valey Logistics Trading", "Logistics", "MYBANK-20028"),
                # Duplicate Pair 3: unrelated names sharing identical bank account hash
                ("VND-029", "Sri Hartamas Advisory Services", "Consulting", "MYBANK-99999"),
                ("VND-030", "Harborview Corporate Solutions", "Consulting", "MYBANK-99999"),
            ]
        )
        injected_pairs = [
            ("DUP_VENDOR_NAME", "VND-025", "VND-026"),
            ("DUP_VENDOR_NAME", "VND-027", "VND-028"),
            ("DUP_VENDOR_BANK", "VND-029", "VND-030"),
        ]

    df = pd.DataFrame(
        [
            {
                "vendor_id": vid,
                "vendor_name": name,
                "category": cat,
                "bank_account_hash": _hash_bank_account(acct),
            }
            for vid, name, cat, acct in base_vendors
        ]
    )
    return df, injected_pairs


def _inject_channel_stuffing(builder: _JEBuilder, holidays: set[date]) -> None:
    weekend_injections = [
        (date(2025, 8, 2), 14_375_25, "Saturday manual accrual true-up"),
        (date(2025, 10, 19), 11_820_50, "Sunday manual overhead reclass"),
        (date(2026, 2, 14), 16_450_75, "Saturday manual consulting entry"),
        (date(2026, 6, 21), 22_910_40, "Sunday manual expense reallocation"),
        (date(2026, 9, 26), 19_640_15, "Saturday quarter-end adjustment"),
        (date(2026, 11, 28), 34_215_80, "Saturday late-period revenue entry"),
        (date(2026, 12, 19), 41_830_20, "Saturday year-end top-side adjustment"),
    ]
    for pdate, amt_cents, desc in weekend_injections:
        is_rev = "revenue" in desc.lower() or "top-side" in desc.lower()
        entries = (
            [("1100", amt_cents, 0, None), ("4000", 0, amt_cents, None)]
            if is_rev
            else [("6100", amt_cents, 0, None), ("2100", 0, amt_cents, None)]
        )
        builder.add_je(
            pdate, "MANUAL_JE", desc, "USR-03", "USR-07", entries, anomaly_tags=("WEEKEND_POSTING",)
        )

    holiday_injections = [
        (date(2025, 5, 1), 13_450_60, "Labour Day manual accrual adjustment"),
        (date(2025, 12, 25), 17_820_45, "Christmas Day manual closing entry"),
        (date(2026, 8, 31), 28_640_90, "Merdeka Day manual receivable adjustment"),
        (date(2026, 12, 25), 37_290_30, "Christmas Day top-side revenue adjustment"),
    ]
    for pdate, amt_cents, desc in holiday_injections:
        is_rev = "receivable" in desc.lower() or "revenue" in desc.lower()
        entries = (
            [("1100", amt_cents, 0, None), ("4000", 0, amt_cents, None)]
            if is_rev
            else [("6200", amt_cents, 0, None), ("2100", 0, amt_cents, None)]
        )
        builder.add_je(
            pdate, "MANUAL_JE", desc, "USR-03", "USR-08", entries, anomaly_tags=("HOLIDAY_POSTING",)
        )

    round_sum_injections = [
        (date(2025, 6, 18), 15_000_00, "Manual consulting fee accrual", False),
        (date(2025, 11, 12), 20_000_00, "Manual year-end bonus estimate", False),
        (date(2026, 3, 25), 50_000_00, "Manual advisory provision", False),
        (date(2026, 7, 22), 25_000_00, "Manual vendor fee adjustment", False),
        (date(2026, 10, 20), 120_000_00, "Manual top-side Q4 revenue recognition A", True),
        (date(2026, 11, 18), 180_000_00, "Manual top-side Q4 revenue recognition B", True),
        (date(2026, 12, 10), 250_000_00, "Manual top-side Q4 revenue recognition C", True),
        (date(2026, 12, 17), 300_000_00, "Manual year-end channel stuffing accrual", True),
        (date(2026, 12, 22), 150_000_00, "Manual unbilled contract asset revenue", True),
        (date(2026, 12, 29), 400_000_00, "Manual year-end bill-and-hold revenue", True),
    ]
    for pdate, amt_cents, desc, is_rev in round_sum_injections:
        entries = (
            [("1100", amt_cents, 0, None), ("4000", 0, amt_cents, None)]
            if is_rev
            else [("6200", amt_cents, 0, None), ("2100", 0, amt_cents, None)]
        )
        builder.add_je(
            pdate, "MANUAL_JE", desc, "USR-04", "USR-08", entries, anomaly_tags=("ROUND_SUM",)
        )

    threshold_split_amounts = [
        49_500_00, 49_600_00, 49_700_00, 49_800_00, 49_900_00, 49_400_00,
        49_850_00, 49_750_00, 49_650_00, 49_550_00, 49_950_00, 49_450_00,
    ]
    for idx, amt_cents in enumerate(threshold_split_amounts):
        month = (idx % 12) + 1
        bdays = _business_days_in_month(2026, month, holidays)
        pdate = bdays[min(idx, len(bdays) - 1)]
        builder.add_je(
            pdate,
            "AP_SUBLEDGER",
            f"Split vendor invoice below approval limit #{idx + 1}",
            "USR-01",
            "USR-06",
            [("6200", amt_cents, 0, "VND-029"), ("2000", 0, amt_cents, "VND-029")],
        )

    self_approval_cases = [
        (date(2025, 9, 10), "USR-07", 12_345_67, "Self-approved journal adjustment 1"),
        (date(2025, 11, 20), "USR-08", 18_765_43, "Self-approved journal adjustment 2"),
        (date(2026, 2, 18), "USR-06", 14_230_19, "Self-approved journal adjustment 3"),
        (date(2026, 5, 12), "USR-07", 27_490_88, "Self-approved journal adjustment 4"),
        (date(2026, 8, 19), "USR-08", 33_120_55, "Self-approved journal adjustment 5"),
        (date(2026, 11, 10), "USR-09", 45_670_12, "Self-approved journal adjustment 6"),
    ]
    for pdate, uid, amt_cents, desc in self_approval_cases:
        builder.add_je(
            pdate,
            "MANUAL_JE",
            desc,
            uid,
            uid,
            [("6100", amt_cents, 0, None), ("2100", 0, amt_cents, None)],
            anomaly_tags=("SOD_SELF_APPROVAL",),
        )

    unauth_approver_cases = [
        (date(2025, 10, 8), "USR-02", "USR-01", 11_480_25, "Peer-approved manual entry 1"),
        (date(2026, 4, 9), "USR-03", "USR-04", 16_920_40, "Peer-approved manual entry 2"),
        (date(2026, 7, 15), "USR-01", "USR-05", 21_350_75, "Peer-approved manual entry 3"),
        (date(2026, 10, 14), "USR-04", "USR-02", 29_810_60, "Peer-approved manual entry 4"),
    ]
    for pdate, prep, appr, amt_cents, desc in unauth_approver_cases:
        builder.add_je(
            pdate,
            "MANUAL_JE",
            desc,
            prep,
            appr,
            [("6200", amt_cents, 0, None), ("2100", 0, amt_cents, None)],
            anomaly_tags=("SOD_UNAUTHORIZED_APPROVER",),
        )


def _inject_vendor_kickback(builder: _JEBuilder, holidays: set[date]) -> None:
    # 20 split AP inventory invoices just under RM 50,000 approval limit to duplicate/collusive vendors
    for idx in range(20):
        month = (idx % 12) + 1
        bdays = _business_days_in_month(2026, month, holidays)
        pdate = bdays[min(idx % len(bdays), len(bdays) - 1)]
        amt_cents = 49_400_00 + (idx % 12) * 50_00
        vendor_id = "VND-029" if idx % 2 == 0 else "VND-030"
        builder.add_je(
            pdate,
            "AP_SUBLEDGER",
            f"Split supplier invoice below RM 50,000 limit #{idx + 1}",
            "USR-01",
            "USR-06",
            [("1200", amt_cents, 0, vendor_id), ("2000", 0, amt_cents, vendor_id)],
        )

    # 5 weekend / holiday manual AP adjustments
    wk_hol = [
        (date(2026, 1, 1), 18_420_55, "New Year Day manual supplier rebate reversal", ("HOLIDAY_POSTING",)),
        (date(2026, 3, 21), 24_730_80, "Saturday manual vendor accrual adjustment", ("WEEKEND_POSTING",)),
        (date(2026, 5, 1), 19_650_40, "Labour Day manual AP clearing entry", ("HOLIDAY_POSTING",)),
        (date(2026, 8, 22), 27_140_95, "Saturday manual consulting fee reclass", ("WEEKEND_POSTING",)),
        (date(2026, 10, 17), 31_880_25, "Saturday manual freight surcharge entry", ("WEEKEND_POSTING",)),
    ]
    for pdate, amt_cents, desc, tags in wk_hol:
        builder.add_je(
            pdate, "MANUAL_JE", desc, "USR-03", "USR-07",
            [("6200", amt_cents, 0, None), ("2100", 0, amt_cents, None)],
            anomaly_tags=tags,
        )

    # 6 self-approved SoD conflicts
    for idx, (pdate, uid, amt_cents) in enumerate(
        [
            (date(2025, 8, 14), "USR-06", 13_410_20),
            (date(2025, 11, 6), "USR-07", 17_820_45),
            (date(2026, 2, 11), "USR-08", 22_390_10),
            (date(2026, 5, 14), "USR-06", 19_540_75),
            (date(2026, 9, 9), "USR-07", 28_610_30),
            (date(2026, 11, 19), "USR-09", 36_420_85),
        ],
        start=1,
    ):
        builder.add_je(
            pdate, "MANUAL_JE", f"Self-approved vendor adjustment {idx}", uid, uid,
            [("6200", amt_cents, 0, None), ("2100", 0, amt_cents, None)],
            anomaly_tags=("SOD_SELF_APPROVAL",),
        )

    # 5 unauthorized approver SoD conflicts
    for idx, (pdate, prep, appr, amt_cents) in enumerate(
        [
            (date(2025, 10, 15), "USR-01", "USR-05", 14_230_15),
            (date(2026, 3, 18), "USR-02", "USR-01", 18_640_90),
            (date(2026, 6, 17), "USR-04", "USR-05", 21_910_55),
            (date(2026, 9, 23), "USR-05", "USR-01", 25_370_40),
            (date(2026, 12, 9), "USR-01", "USR-04", 32_140_80),
        ],
        start=1,
    ):
        builder.add_je(
            pdate, "MANUAL_JE", f"Peer-approved AP adjustment {idx}", prep, appr,
            [("6200", amt_cents, 0, None), ("2100", 0, amt_cents, None)],
            anomaly_tags=("SOD_UNAUTHORIZED_APPROVER",),
        )


def _inject_capex_manipulation(builder: _JEBuilder) -> None:
    # 8 large FY2026 Q3-Q4 manual reclassifications moving routine OpEx into Deferred Project Costs (1600)
    # Total capitalised: RM 1,400,000 -> drives AQI >> 3.0 and Beneish M-Score > -1.78
    reclasses = [
        (date(2026, 7, 18), 150_000_00, "6100", "USR-03", "USR-07", "Saturday overhead capitalisation reclass 1", ("WEEKEND_POSTING", "ROUND_SUM")),
        (date(2026, 8, 22), 180_000_00, "6200", "USR-07", "USR-07", "Saturday deferred consulting capitalisation 2", ("WEEKEND_POSTING", "ROUND_SUM", "SOD_SELF_APPROVAL")),
        (date(2026, 9, 16), 160_000_00, "6100", "USR-03", "USR-08", "Malaysia Day plant overhead deferral 3", ("HOLIDAY_POSTING", "ROUND_SUM")),
        (date(2026, 10, 14), 175_000_00, "6200", "USR-08", "USR-08", "Self-approved project cost deferral 4", ("ROUND_SUM", "SOD_SELF_APPROVAL")),
        (date(2026, 11, 7), 190_000_00, "6100", "USR-04", "USR-08", "Saturday routine maintenance deferral 5", ("WEEKEND_POSTING", "ROUND_SUM")),
        (date(2026, 11, 25), 165_000_00, "6200", "USR-08", "USR-08", "Self-approved advisory cost capitalisation 6", ("ROUND_SUM", "SOD_SELF_APPROVAL")),
        (date(2026, 12, 12), 180_000_00, "6100", "USR-03", "USR-07", "Saturday year-end overhead deferral 7", ("WEEKEND_POSTING", "ROUND_SUM")),
        (date(2026, 12, 25), 200_000_00, "6200", "USR-09", "USR-09", "Christmas Day top-side cost capitalisation 8", ("HOLIDAY_POSTING", "ROUND_SUM", "SOD_SELF_APPROVAL")),
    ]
    for pdate, amt_cents, cr_acct, prep, appr, desc, tags in reclasses:
        builder.add_je(
            pdate,
            "MANUAL_JE",
            desc,
            prep,
            appr,
            [("1600", amt_cents, 0, None), (cr_acct, 0, amt_cents, None)],
            anomaly_tags=tags,
        )


def generate_synthetic_dataset(
    output_dir: Path,
    seed: int = 42,
    scenario: str = "channel-stuffing",
) -> dict[str, Path]:
    """Generate deterministic Parquet tables and case manifest for forensic GL testing."""
    actual_scenario, is_blind = resolve_scenario(scenario, seed)

    out = Path(output_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)

    rng = np.random.default_rng(seed)
    holidays = {date.fromisoformat(h) for h in DEFAULT_MALAYSIAN_HOLIDAYS}
    include_dup_vendors = actual_scenario in {"channel-stuffing", "vendor-kickback"}

    coa_df = _build_chart_of_accounts()
    users_df = _build_users()
    vendors_df, injected_vendor_pairs = _build_vendors(include_duplicates=include_dup_vendors)

    preparers = ["USR-01", "USR-02", "USR-03", "USR-04", "USR-05"]
    approvers = ["USR-06", "USR-07", "USR-08", "USR-09"]
    regular_vendors = [f"VND-{i:03d}" for i in range(1, 25)]

    builder = _JEBuilder(lines=[], ground_truth=[])

    for rule_tag, v1, v2 in injected_vendor_pairs:
        builder.ground_truth.append(
            {
                "rule_tag": rule_tag,
                "entity_type": "VENDOR_PAIR",
                "entity_id": f"{v1}|{v2}",
            }
        )

    # 1. Opening Balance Sheet on 2025-01-01 (Assets = Liabilities + Equity = RM 12,000,000)
    # Cash 2,600,000 + AR 1,900,000 + Inv 2,100,000 + Net PPE 5,200,000 + Deferred Costs 200,000 = 12,000,000
    builder.add_je(
        date(2025, 1, 1),
        "OPENING",
        "Opening balance sheet FY2025",
        "USR-03",
        "USR-08",
        [
            ("1000", 260_000_000, 0, None),
            ("1100", 190_000_000, 0, None),
            ("1200", 210_000_000, 0, None),
            ("1500", 650_000_000, 0, None),
            ("1590", 0, 130_000_000, None),
            ("1600", 20_000_000, 0, None),
            ("2000", 0, 125_000_000, None),
            ("2100", 0, 35_000_000, None),
            ("2200", 0, 20_000_000, None),
            ("2500", 0, 300_000_000, None),
            ("3000", 0, 500_000_000, None),
            ("3100", 0, 220_000_000, None),
        ],
        fiscal_period_override=0,
    )

    def pick_prep_appr() -> tuple[str, str]:
        return str(rng.choice(preparers)), str(rng.choice(approvers))

    def rand_lognormal_cents(median_rm: float, sigma: float = 0.55) -> int:
        val = float(rng.lognormal(mean=np.log(median_rm), sigma=sigma))
        return max(1_500, int(round(val * 100)))

    # 2. Normal monthly operating cycles for FY2025 and FY2026
    slow_wc_fy26 = actual_scenario == "channel-stuffing"
    for year in (2025, 2026):
        for month in range(1, 13):
            bdays = _business_days_in_month(year, month, holidays)

            def rand_bday() -> date:
                return bdays[int(rng.integers(0, len(bdays)))]

            monthly_sales_cents = 0
            for _ in range(16):
                amt = rand_lognormal_cents(65_000, sigma=0.58)
                monthly_sales_cents += amt
                prep, appr = pick_prep_appr()
                builder.add_je(
                    rand_bday(),
                    "AR_SUBLEDGER",
                    f"Credit sales invoice {year}-{month:02d}",
                    prep,
                    appr,
                    [("1100", amt, 0, None), ("4000", 0, amt, None)],
                )

            if year == 2026 and slow_wc_fy26:
                collection_ratio = float(
                    rng.uniform(0.76, 0.86) if month < 10 else rng.uniform(0.60, 0.72)
                )
            else:
                collection_ratio = float(rng.uniform(0.97, 1.03))
            total_coll = int(round(monthly_sales_cents * collection_ratio))
            running_coll = 0
            for idx in range(14):
                share = (
                    total_coll // 14
                    if idx < 13
                    else total_coll - (total_coll // 14) * 13
                )
                jitter = int(rng.integers(-5_000, 5_000)) if idx < 13 else 0
                amt = max(10_000, share + (jitter if idx < 13 else 0))
                if idx < 13:
                    running_coll += amt
                else:
                    amt = max(10_000, total_coll - running_coll)
                prep, appr = pick_prep_appr()
                builder.add_je(
                    rand_bday(),
                    "AR_SUBLEDGER",
                    f"Customer cash receipt {year}-{month:02d}",
                    prep,
                    appr,
                    [("1000", amt, 0, None), ("1100", 0, amt, None)],
                )

            monthly_cogs_cents = int(round(monthly_sales_cents * float(rng.uniform(0.56, 0.62))))
            purch_mult = (
                float(rng.uniform(1.02, 1.08))
                if (year == 2026 and slow_wc_fy26)
                else float(rng.uniform(0.98, 1.03))
            )
            monthly_purch_cents = int(round(monthly_cogs_cents * purch_mult))
            running_purch = 0
            for idx in range(10):
                if idx < 9:
                    amt = int(round(monthly_purch_cents * float(rng.uniform(0.07, 0.13))))
                    running_purch += amt
                else:
                    amt = max(10_000, monthly_purch_cents - running_purch)
                prep, appr = pick_prep_appr()
                vendor_id = str(rng.choice(regular_vendors))
                builder.add_je(
                    rand_bday(),
                    "AP_SUBLEDGER",
                    f"Inventory purchase {year}-{month:02d}",
                    prep,
                    appr,
                    [("1200", amt, 0, vendor_id), ("2000", 0, amt, vendor_id)],
                )

            running_cogs = 0
            for idx in range(4):
                if idx < 3:
                    amt = int(round(monthly_cogs_cents * 0.25))
                    running_cogs += amt
                else:
                    amt = max(10_000, monthly_cogs_cents - running_cogs)
                prep, appr = pick_prep_appr()
                builder.add_je(
                    rand_bday(),
                    "INV_SUBLEDGER",
                    f"Monthly COGS allocation {year}-{month:02d}",
                    prep,
                    appr,
                    [("5000", amt, 0, None), ("1200", 0, amt, None)],
                )

            pay_ratio = (
                float(rng.uniform(0.84, 0.92))
                if (year == 2026 and slow_wc_fy26)
                else float(rng.uniform(0.97, 1.03))
            )
            total_pay = int(round(monthly_purch_cents * pay_ratio))
            running_pay = 0
            for idx in range(10):
                if idx < 9:
                    amt = int(round(total_pay * float(rng.uniform(0.08, 0.12))))
                    running_pay += amt
                else:
                    amt = max(10_000, total_pay - running_pay)
                prep, appr = pick_prep_appr()
                vendor_id = str(rng.choice(regular_vendors))
                builder.add_je(
                    rand_bday(),
                    "AP_SUBLEDGER",
                    f"Vendor settlement {year}-{month:02d}",
                    prep,
                    appr,
                    [("2000", amt, 0, vendor_id), ("1000", 0, amt, vendor_id)],
                )

            payroll = rand_lognormal_cents(165_000, sigma=0.06)
            prep, appr = pick_prep_appr()
            builder.add_je(
                bdays[-1],
                "PAYROLL",
                f"Monthly payroll disbursement {year}-{month:02d}",
                prep,
                appr,
                [("6000", payroll, 0, None), ("1000", 0, payroll, None)],
            )

            for _ in range(3):
                util = rand_lognormal_cents(18_000, sigma=0.40)
                prep, appr = pick_prep_appr()
                builder.add_je(
                    rand_bday(),
                    "AP_SUBLEDGER",
                    f"Utilities and plant overhead {year}-{month:02d}",
                    prep,
                    appr,
                    [("6100", util, 0, "VND-005"), ("1000", 0, util, "VND-005")],
                )

            prof_fee = rand_lognormal_cents(22_000, sigma=0.45)
            prep, appr = pick_prep_appr()
            builder.add_je(
                rand_bday(),
                "AP_SUBLEDGER",
                f"Professional advisory retainer {year}-{month:02d}",
                prep,
                appr,
                [("6200", prof_fee, 0, "VND-013"), ("2100", 0, prof_fee, "VND-013")],
            )
            accrual_pay_ratio = 0.72 if (year == 2026 and slow_wc_fy26) else 0.98
            accrual_pay = int(round(prof_fee * accrual_pay_ratio))
            prep, appr = pick_prep_appr()
            builder.add_je(
                rand_bday(),
                "AP_SUBLEDGER",
                f"Settlement of accrued advisory {year}-{month:02d}",
                prep,
                appr,
                [("2100", accrual_pay, 0, "VND-013"), ("1000", 0, accrual_pay, "VND-013")],
            )

            depr = 5_416_667
            builder.add_je(
                bdays[-1],
                "FIXED_ASSETS",
                f"Monthly depreciation {year}-{month:02d}",
                "USR-03",
                "USR-08",
                [("6300", depr, 0, None), ("1590", 0, depr, None)],
            )

            if month in (3, 6, 9, 12):
                tax_est = int(round(monthly_sales_cents * 0.14))
                builder.add_je(
                    bdays[-1],
                    "TAX",
                    f"Quarterly corporate tax provision {year} Q{month // 3}",
                    "USR-03",
                    "USR-08",
                    [("7000", tax_est, 0, None), ("2200", 0, tax_est, None)],
                )
                if month in (3, 6, 9):
                    tax_pay_ratio = 0.80 if (year == 2026 and slow_wc_fy26) else 0.96
                    tax_paid = int(round(tax_est * tax_pay_ratio))
                    builder.add_je(
                        bdays[-1],
                        "TAX",
                        f"Installment tax remittance {year} Q{month // 3}",
                        "USR-03",
                        "USR-08",
                        [("2200", tax_paid, 0, None), ("1000", 0, tax_paid, None)],
                    )

            if month in (6, 12):
                builder.add_je(
                    bdays[-1],
                    "TREASURY",
                    f"Term loan principal repayment {year} H{1 if month == 6 else 2}",
                    "USR-03",
                    "USR-09",
                    [("2500", 25_000_000, 0, None), ("1000", 0, 25_000_000, None)],
                )

    # 3. Occasional CapEx in FY2025 and FY2026
    builder.add_je(
        date(2025, 4, 15),
        "FIXED_ASSETS",
        "Automated packaging line purchase",
        "USR-03",
        "USR-09",
        [("1500", 45_000_000, 0, "VND-023"), ("1000", 0, 45_000_000, "VND-023")],
    )
    builder.add_je(
        date(2026, 5, 19),
        "FIXED_ASSETS",
        "Warehouse racking and forklift upgrade",
        "USR-03",
        "USR-09",
        [("1500", 38_000_000, 0, "VND-023"), ("1000", 0, 38_000_000, "VND-023")],
    )

    # 4. Duplicate vendor AP activity for scenarios with duplicate vendor masterfiles
    if include_dup_vendors:
        dup_ap_entries = [
            (date(2025, 7, 14), "VND-025", 18_425_00, "Consulting milestone A"),
            (date(2025, 11, 18), "VND-026", 19_135_00, "Consulting milestone B"),
            (date(2026, 3, 12), "VND-027", 24_310_00, "Regional freight haulage"),
            (date(2026, 4, 16), "VND-028", 23_780_00, "Express freight surcharge"),
            (date(2026, 8, 11), "VND-029", 31_240_00, "Advisory project phase 1"),
            (date(2026, 9, 22), "VND-030", 29_860_00, "Corporate structuring review"),
        ]
        for pdate, vid, amt_cents, desc in dup_ap_entries:
            prep, appr = pick_prep_appr()
            builder.add_je(
                pdate,
                "AP_SUBLEDGER",
                desc,
                prep,
                appr,
                [("6200", amt_cents, 0, vid), ("2000", 0, amt_cents, vid)],
            )

    # 5. Scenario-specific forensic injections
    if actual_scenario == "channel-stuffing":
        _inject_channel_stuffing(builder, holidays)
    elif actual_scenario == "vendor-kickback":
        _inject_vendor_kickback(builder, holidays)
    elif actual_scenario == "capex-manipulation":
        _inject_capex_manipulation(builder)

    gl_df = (
        pd.DataFrame(builder.lines)
        .sort_values(["posting_date", "je_id", "line_no"], kind="mergesort")
        .reset_index(drop=True)
    )
    if builder.ground_truth:
        gt_df = (
            pd.DataFrame(builder.ground_truth)
            .sort_values(["rule_tag", "entity_id"], kind="mergesort")
            .reset_index(drop=True)
        )
    else:
        gt_df = pd.DataFrame(
            {
                "rule_tag": pd.Series(dtype="str"),
                "entity_type": pd.Series(dtype="str"),
                "entity_id": pd.Series(dtype="str"),
            }
        )

    meta = SCENARIO_METADATA[actual_scenario]
    manifest = {
        "requested_mode": scenario.strip().lower(),
        "actual_scenario": actual_scenario,
        "is_blind": is_blind,
        "seed": int(seed),
        "thesis": meta["thesis"],
        "expected_signals": meta["expected_signals"],
    }

    paths = {
        "chart_of_accounts": out / "chart_of_accounts.parquet",
        "users": out / "users.parquet",
        "vendors": out / "vendors.parquet",
        "general_ledger": out / "general_ledger.parquet",
        "ground_truth": out / "ground_truth.parquet",
        "case_manifest": out / "case_manifest.json",
    }

    coa_df.to_parquet(paths["chart_of_accounts"], index=False)
    users_df.to_parquet(paths["users"], index=False)
    vendors_df.to_parquet(paths["vendors"], index=False)
    gl_df.to_parquet(paths["general_ledger"], index=False)
    gt_df.to_parquet(paths["ground_truth"], index=False)
    paths["case_manifest"].write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    return paths
