# forensic-gl-lab

[![CI](https://github.com/arisu911/forensic-gl-lab/actions/workflows/ci.yml/badge.svg)](https://github.com/arisu911/forensic-gl-lab/actions/workflows/ci.yml)

A DuckDB-backed **General Ledger Forensic Testing (JET), Earnings-Quality & Audit Practice Lab** (`v1.1.0`) that bridges **Big Four / internal audit analytics** and **equity research**.

Every run generates a deterministic, strictly balanced synthetic MYR corporate ledger that rolls up cleanly from **General Ledger → Trial Balance → Income Statement / Balance Sheet → Indirect Operating Cash Flow (MFRS 107) → Beneish M-Score**, exports a persistent **`audit_lab.duckdb`** practice database, and produces a print-ready **Loom-styled audit working paper**.

---

## Architecture

```mermaid
flowchart LR
    G["generator.py<br/>(seed + scenario)"] --> P["Parquet Tables<br/>(CoA, Users, Vendors, GL)"]
    P --> W["DuckDB<br/>(audit_lab.duckdb)"]
    W --> R1["rollup_trial_balance.sql<br/>TB / IS / BS Views"]
    R1 --> R2["earnings_quality.sql<br/>Indirect OCF & Sloan Ratio"]
    R2 --> R3["beneish_m_score.sql<br/>8-Factor M-Score"]
    W --> J1["jet_rules.sql<br/>WK/Holiday, Round-Sum, SoD, Dup Vendors"]
    J1 --> B["jet.py<br/>Benford's Law & ISA 320 Tiering"]
    R3 --> O["report.py<br/>Loom Audit Working Paper + CSV/Parquet"]
    B --> O
```

---

## Quickstart

```powershell
# 1. Install package (editable, using local dependencies)
py -m pip install -e . --no-build-isolation --no-deps

# 2. Run default scenario and export working paper + audit_lab.duckdb
py -m forensic_gl run --out dist

# 3. Practice mode: generate a blind case, investigate audit_lab.duckdb, then grade & reveal
py -m forensic_gl run --out dist_blind --scenario blind --seed 99
py -m forensic_gl grade --out dist_blind --findings my_flags.csv
py -m forensic_gl reveal --out dist_blind

# 4. Run the automated invariant, scenario & forensic recall test suite
py -m pytest -v
```

### Available Scenarios (`--scenario`)

| Scenario | Description |
| :--- | :--- |
| `channel-stuffing` *(default)* | Late-period revenue acceleration, slow AR collection, top-side entries, SoD bypasses, and duplicate vendors |
| `clean` | Healthy baseline entity with zero injected management override or vendor duplication anomalies |
| `vendor-kickback` | Duplicate/shared-bank vendors, split AP invoices under RM 50,000 (Benford digit-4 spike), and SoD conflicts |
| `capex-manipulation` | Improper FY2026 capitalisation of routine OpEx into Deferred Project Costs (`1600`), spiking Beneish `AQI` |
| `blind` | Deterministically selects a hidden scenario from `--seed` and hides its label until `reveal` is run |

Outputs written to `--out`:
- `audit_workpaper.html` — print-ready Loom-styled audit working paper (`Ctrl+P` → PDF)
- `audit_lab.duckdb` — persistent DuckDB database with all 4 base tables and 5 SQL views (**excludes `ground_truth`** so blind practice stays spoiler-free)
- `exceptions/*.csv` and `exceptions/*.parquet` — full machine-readable schedules including `beneish_m_score`

---

## Data Dictionary

| Table / View | Key Columns | Description |
| :--- | :--- | :--- |
| `chart_of_accounts` | `account_code`, `account_name`, `account_type`, `normal_balance` | 19-account corporate CoA (including `1590` Accum. Depr. and `1600` Deferred Project Costs) |
| `users` | `user_id`, `full_name`, `title`, `role` | 10 finance/ERP users (`PREPARER`, `APPROVER`, `ADMIN`) |
| `vendors` | `vendor_id`, `vendor_name`, `category`, `bank_account_hash` | 24–30 synthetic Malaysian vendors (3 duplicate/collusive pairs in applicable scenarios) |
| `general_ledger` | `je_id`, `line_no`, `posting_date`, `fiscal_year`, `fiscal_period`, `account_code`, `debit`, `credit`, `entry_source`, `description`, `preparer_id`, `approver_id`, `vendor_id` | 2 full fiscal years (FY2025–FY2026) of strictly balanced journal entries |
| `v_beneish_m_score` | `fiscal_year`, `dsri`, `gmi`, `aqi`, `sgi`, `depi`, `sgai`, `lvgi`, `tata`, `m_score` | Organic 8-factor Beneish M-Score computed directly from rolled-up statements |
| `ground_truth` *(file only)* | `rule_tag`, `entity_type`, `entity_id` | Labeled anomaly manifest used **only** by `pytest`, `grade`, and `reveal` |

---

## Implemented Rules (`v1.1.0`)

- **Accounting-equation invariants:** `Dr == Cr` per JE; `Assets = Liabilities + Equity` across opening, FY2025, and FY2026 for every scenario.
- **ISA 320 Materiality:** Overall Materiality (`5%` of Profit Before Tax, `1%` Revenue fallback), Performance Materiality (`75%` of OM), and Clearly Trivial Threshold (`5%` of OM), tiering and sorting Schedules C1–C4.
- **Indirect OCF & Sloan Accruals Ratio (MFRS 107):** Reconciles `Net Income → Indirect OCF → Balance Sheet Cash Change`.
- **Beneish M-Score (8-Factor):** Organic DuckDB SQL screen flagging scores above `-1.78`.
- **Weekend & Malaysian Public-Holiday Postings:** Flags `MANUAL_JE` posted on Sat/Sun or major fixed MY holidays.
- **Round-Sum Manual Entries:** Flags `MANUAL_JE ≥ RM 10,000` in exact multiples of `RM 1,000`.
- **Segregation-of-Duties (SoD) Conflicts:** Detects self-approvals (`preparer_id == approver_id`) and entries approved by `PREPARER`-only users.
- **Duplicate / Collusive Vendors:** DuckDB `jaro_winkler_similarity` fuzzy name matching (`≥ 0.88`) and identical hashed bank account detection with combined AP spend.
- **Benford's Law First-Digit Test (ISA 520):** `scipy.stats.chisquare` and Nigrini MAD conformity band across non-opening GL lines (`≥ RM 10`).

---

## Domain Assumptions & Disclaimer

- All journal entries, vendors, users, and financial statements are **100% synthetic** (currency **MYR**) — no confidential or proprietary data is used.
- Public-holiday checks cover major fixed Malaysian national holidays for FY2025–FY2026.
- This repository is an educational and portfolio demonstration tool. It does **not** constitute statutory audit assurance, forensic certification, tax advice, or investment advice.
