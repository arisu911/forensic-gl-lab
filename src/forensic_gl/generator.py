"""Deterministic synthetic general-ledger dataset generator (MYR corporate entity)."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from forensic_gl.config import DEFAULT_MALAYSIAN_HOLIDAYS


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


def _build_vendors() -> tuple[pd.DataFrame, list[tuple[str, str, str]]]:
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
    injected_pairs = [
        ("DUP_VENDOR_NAME", "VND-025", "VND-026"),
        ("DUP_VENDOR_NAME", "VND-027", "VND-028"),
        ("DUP_VENDOR_BANK", "VND-029", "VND-030"),
    ]
    return df, injected_pairs


def generate_synthetic_dataset(output_dir: Path, seed: int = 42) -> dict[str, Path]:
    """Generate deterministic Parquet tables for forensic GL testing."""
    out = Path(output_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)

    rng = np.random.default_rng(seed)
    holidays = {date.fromisoformat(h) for h in DEFAULT_MALAYSIAN_HOLIDAYS}

    coa_df = _build_chart_of_accounts()
    users_df = _build_users()
    vendors_df, injected_vendor_pairs = _build_vendors()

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
    # Gross PPE 6,500,000 - Accum Depr 1,300,000 = Net PPE 5,200,000
    # Total Assets = 2,800,000 + 1,900,000 + 2,100,000 + 5,200,000 = 12,000,000
    # Total Liab   = 1,250,000 +   350,000 +   200,000 + 3,000,000 =  4,800,000
    # Total Equity = 5,000,000 + 2,200,000                         =  7,200,000
    builder.add_je(
        date(2025, 1, 1),
        "OPENING",
        "Opening balance sheet FY2025",
        "USR-03",
        "USR-08",
        [
            ("1000", 280_000_000, 0, None),
            ("1100", 190_000_000, 0, None),
            ("1200", 210_000_000, 0, None),
            ("1500", 650_000_000, 0, None),
            ("1590", 0, 130_000_000, None),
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
    for year in (2025, 2026):
        ar_open = 190_000_000 if year == 2025 else None
        _ = ar_open
        for month in range(1, 13):
            bdays = _business_days_in_month(year, month, holidays)

            def rand_bday() -> date:
                return bdays[int(rng.integers(0, len(bdays)))]

            # Credit Sales (16 entries/month) -> natural Benford lognormal distribution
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

            # Customer Cash Collections
            # FY2025: healthy ~100% collection; FY2026: slowing collection -> rising AR
            collection_ratio = (
                float(rng.uniform(0.97, 1.03))
                if year == 2025
                else float(rng.uniform(0.76, 0.86) if month < 10 else rng.uniform(0.60, 0.72))
            )
            total_coll = int(round(monthly_sales_cents * collection_ratio))
            for idx in range(14):
                share = (
                    total_coll // 14
                    if idx < 13
                    else total_coll - (total_coll // 14) * 13
                )
                jitter = int(rng.integers(-5_000, 5_000)) if idx < 13 else 0
                amt = max(10_000, share + (jitter if idx < 13 else 0))
                if idx == 0:
                    running_coll = 0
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

            # Inventory Purchases on credit (10 entries/month)
            monthly_cogs_cents = int(round(monthly_sales_cents * float(rng.uniform(0.56, 0.62))))
            monthly_purch_cents = int(
                round(
                    monthly_cogs_cents
                    * (float(rng.uniform(0.98, 1.03)) if year == 2025 else float(rng.uniform(1.02, 1.08)))
                )
            )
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

            # Cost of Goods Sold recognition (4 entries/month)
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

            # Vendor AP Payments (10 entries/month)
            pay_ratio = (
                float(rng.uniform(0.97, 1.03)) if year == 2025 else float(rng.uniform(0.84, 0.92))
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

            # Salaries & Wages (paid from Cash)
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

            # Utilities & Overhead (3 entries/month)
            for _ in range(3):
                util = rand_lognormal_cents(18_000, sigma=0.40)
                prep, appr = pick_prep_appr()
                vendor_id = "VND-005"
                builder.add_je(
                    rand_bday(),
                    "AP_SUBLEDGER",
                    f"Utilities and plant overhead {year}-{month:02d}",
                    prep,
                    appr,
                    [("6100", util, 0, vendor_id), ("1000", 0, util, vendor_id)],
                )

            # Consulting / Professional Fees (accrued then partially settled)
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
            accrual_pay = int(round(prof_fee * (0.98 if year == 2025 else 0.72)))
            prep, appr = pick_prep_appr()
            builder.add_je(
                rand_bday(),
                "AP_SUBLEDGER",
                f"Settlement of accrued advisory {year}-{month:02d}",
                prep,
                appr,
                [("2100", accrual_pay, 0, "VND-013"), ("1000", 0, accrual_pay, "VND-013")],
            )

            # Monthly Depreciation (straight line on PPE)
            depr = 5_416_667  # RM 54,166.67 / month (~RM 650,000 / year)
            builder.add_je(
                bdays[-1],
                "FIXED_ASSETS",
                f"Monthly depreciation {year}-{month:02d}",
                "USR-03",
                "USR-08",
                [("6300", depr, 0, None), ("1590", 0, depr, None)],
            )

            # Quarterly Income Tax accrual & payment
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
                    tax_paid = int(round(tax_est * (0.96 if year == 2025 else 0.80)))
                    builder.add_je(
                        bdays[-1],
                        "TAX",
                        f"Installment tax remittance {year} Q{month // 3}",
                        "USR-03",
                        "USR-08",
                        [("2200", tax_paid, 0, None), ("1000", 0, tax_paid, None)],
                    )

            # Semi-annual Loan Principal Repayment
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

    # 4. AP activity on BOTH sides of every injected duplicate vendor pair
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

    # 5. Injected Forensic Red Flags (FY2026 focus + spread)
    # 5a. Weekend MANUAL_JE postings (7 entries)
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
            pdate,
            "MANUAL_JE",
            desc,
            "USR-03",
            "USR-07",
            entries,
            anomaly_tags=("WEEKEND_POSTING",),
        )

    # 5b. Malaysian public-holiday MANUAL_JE postings (4 entries)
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
            pdate,
            "MANUAL_JE",
            desc,
            "USR-03",
            "USR-08",
            entries,
            anomaly_tags=("HOLIDAY_POSTING",),
        )

    # 5c. Round-sum MANUAL_JE postings (>= RM 10,000, exact multiple of RM 1,000) — 10 entries
    # Also includes Q4 FY2026 top-side uncollected revenue to amplify OCF/NI & Sloan accruals gap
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
            pdate,
            "MANUAL_JE",
            desc,
            "USR-04",
            "USR-08",
            entries,
            anomaly_tags=("ROUND_SUM",),
        )

    # 5d. Threshold-splitting entries just below RM 50,000 approval limit (Benford digit-4 spike)
    threshold_split_amounts = [
        49_500_00,
        49_600_00,
        49_700_00,
        49_800_00,
        49_900_00,
        49_400_00,
        49_850_00,
        49_750_00,
        49_650_00,
        49_550_00,
        49_950_00,
        49_450_00,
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

    # 5e. Segregation-of-Duties (SoD) conflicts
    # Self-approved JEs (6 entries)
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

    # Approved by PREPARER-only role (4 entries)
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

    gl_df = pd.DataFrame(builder.lines).sort_values(
        ["posting_date", "je_id", "line_no"], kind="mergesort"
    ).reset_index(drop=True)
    gt_df = pd.DataFrame(builder.ground_truth).sort_values(
        ["rule_tag", "entity_id"], kind="mergesort"
    ).reset_index(drop=True)

    paths = {
        "chart_of_accounts": out / "chart_of_accounts.parquet",
        "users": out / "users.parquet",
        "vendors": out / "vendors.parquet",
        "general_ledger": out / "general_ledger.parquet",
        "ground_truth": out / "ground_truth.parquet",
    }

    coa_df.to_parquet(paths["chart_of_accounts"], index=False)
    users_df.to_parquet(paths["users"], index=False)
    vendors_df.to_parquet(paths["vendors"], index=False)
    gl_df.to_parquet(paths["general_ledger"], index=False)
    gt_df.to_parquet(paths["ground_truth"], index=False)

    return paths
