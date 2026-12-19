# forensic-gl-lab

[![CI](https://github.com/arisu911/forensic-gl-lab/actions/workflows/ci.yml/badge.svg)](https://github.com/arisu911/forensic-gl-lab/actions/workflows/ci.yml)

A DuckDB-backed **General Ledger Forensic Testing (JET) & Earnings-Quality Lab** that bridges **Big Four / internal audit analytics** and **equity research**.

Every test runs on a deterministic, strictly balanced synthetic MYR corporate ledger (`seed=42`) that rolls up cleanly from **General Ledger → Trial Balance → Income Statement / Balance Sheet → Indirect Operating Cash Flow**.

---

## Architecture

```mermaid
flowchart LR
    G["generator.py<br/>(seed=42, integer cents)"] --> P["Parquet Tables<br/>(CoA, Users, Vendors, GL)"]
    P --> W["DuckDB In-Memory<br/>(warehouse.py)"]
    W --> R1["rollup_trial_balance.sql<br/>TB / IS / BS Views"]
    R1 --> R2["earnings_quality.sql<br/>Indirect OCF & Sloan Ratio"]
    W --> J1["jet_rules.sql<br/>WK/Holiday, Round-Sum, SoD, Dup Vendors"]
    J1 --> B["jet.py<br/>Benford's Law (Chi-Sq & Nigrini MAD)"]
    R2 --> O["report.py<br/>Monochrome HTML Workpaper + CSV/Parquet"]
    B --> O
```

---

## Quickstart

```powershell
# 1. Install package (editable, using local dependencies)
py -m pip install -e . --no-build-isolation --no-deps

# 2. Run the full JET + Earnings-Quality pipeline and export workpaper
py -m forensic_gl run --out dist

# 3. Run the automated invariant & forensic recall test suite
py -m pytest -v
```

Outputs are written to:
- `dist/audit_workpaper.html` — print-styled monochrome workpaper (`Ctrl+P` → PDF)
- `dist/exceptions/*.csv` and `dist/exceptions/*.parquet` — full tabular outputs

To generate synthetic Parquet datasets separately:

```powershell
py -m forensic_gl generate --out data/synthetic --seed 42
```

---

## Data Dictionary

| Table | Key Columns | Description |
| :--- | :--- | :--- |
| `chart_of_accounts` | `account_code`, `account_name`, `account_type`, `normal_balance` | 18-account corporate CoA (Assets, Contra-Asset, Liabilities, Equity, Revenue, Expenses) |
| `users` | `user_id`, `full_name`, `title`, `role` | 10 finance/ERP users (`PREPARER`, `APPROVER`, `ADMIN`) |
| `vendors` | `vendor_id`, `vendor_name`, `category`, `bank_account_hash` | 30 synthetic Malaysian vendors including 3 duplicate/collusive pairs |
| `general_ledger` | `je_id`, `line_no`, `posting_date`, `fiscal_year`, `fiscal_period`, `account_code`, `debit`, `credit`, `entry_source`, `description`, `preparer_id`, `approver_id`, `vendor_id` | 2 full fiscal years (FY2025–FY2026) of strictly balanced journal entries |
| `ground_truth` | `rule_tag`, `entity_type`, `entity_id` | Labeled anomaly manifest used **only** by `pytest` recall tests |

---

## Implemented Rules (`v1.0`) vs. Planned (`v1.1`)

### `v1.0` (Included)
- **Accounting-equation invariants:** `Dr == Cr` per JE; `Assets = Liabilities + Equity` across opening, FY2025, and FY2026.
- **Indirect OCF & Sloan Accruals Ratio:** Directly reconciles `Net Income → Indirect OCF → Balance Sheet Cash Change` and flags FY2026 deterioration (`OCF / NI < 0.70`, `Sloan > 8%`).
- **Weekend & Malaysian Public-Holiday Postings:** Flags `MANUAL_JE` posted on Sat/Sun or major fixed MY holidays.
- **Round-Sum Manual Entries:** Flags `MANUAL_JE ≥ RM 10,000` in exact multiples of `RM 1,000`.
- **Segregation-of-Duties (SoD) Conflicts:** Detects self-approvals (`preparer_id == approver_id`) and entries approved by `PREPARER`-only users.
- **Duplicate / Collusive Vendors:** DuckDB `jaro_winkler_similarity` fuzzy name matching (`≥ 0.88`) and identical hashed bank account detection with combined AP spend.
- **Benford's Law First-Digit Test:** `scipy.stats.chisquare` and Nigrini MAD conformity band across non-opening GL lines (`≥ RM 10`).

### `v1.1` (Deferred)
- **Beneish M-Score** and **Altman Z-Score** (from a separate multi-year public-filing dataset)
- Headless PDF export alongside the `@media print` HTML workpaper
- Interactive filtering and custom rule YAML overrides

---

## Domain Assumptions & Disclaimer

- All journal entries, vendors, users, and financial statements are **100% synthetic** (`seed=42`, currency **MYR**) — no confidential or proprietary data is used.
- Public-holiday checks cover major fixed Malaysian national holidays for FY2025–FY2026.
- This repository is an educational and portfolio demonstration tool. It does **not** constitute statutory audit assurance, forensic certification, tax advice, or investment advice.
