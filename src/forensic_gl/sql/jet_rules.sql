-- Named parameterized DuckDB SQL queries for Journal Entry Testing (JET)
-- Loaded by name in jet.py and executed strictly with bound parameters (?).

-- name: weekend_holiday
SELECT
    gl.je_id,
    gl.posting_date,
    gl.fiscal_year,
    CASE
        WHEN ph.holiday_date IS NOT NULL AND extract('isodow' FROM gl.posting_date) IN (6, 7) THEN 'WEEKEND_AND_HOLIDAY'
        WHEN ph.holiday_date IS NOT NULL THEN 'PUBLIC_HOLIDAY'
        ELSE 'WEEKEND'
    END AS flag_reason,
    gl.entry_source,
    gl.description,
    gl.preparer_id,
    gl.approver_id,
    ROUND(SUM(gl.debit), 2) AS je_amount
FROM general_ledger gl
LEFT JOIN public_holidays ph
    ON CAST(gl.posting_date AS DATE) = ph.holiday_date
WHERE gl.entry_source = 'MANUAL_JE'
  AND (
      extract('isodow' FROM gl.posting_date) IN (6, 7)
      OR ph.holiday_date IS NOT NULL
  )
GROUP BY
    gl.je_id,
    gl.posting_date,
    gl.fiscal_year,
    ph.holiday_date,
    gl.entry_source,
    gl.description,
    gl.preparer_id,
    gl.approver_id
ORDER BY gl.posting_date, gl.je_id;

-- name: round_sum
SELECT
    gl.je_id,
    gl.posting_date,
    gl.fiscal_year,
    gl.entry_source,
    gl.description,
    gl.preparer_id,
    gl.approver_id,
    ROUND(SUM(gl.debit), 2) AS je_amount
FROM general_ledger gl
WHERE gl.entry_source = 'MANUAL_JE'
GROUP BY
    gl.je_id,
    gl.posting_date,
    gl.fiscal_year,
    gl.entry_source,
    gl.description,
    gl.preparer_id,
    gl.approver_id
HAVING SUM(gl.debit) >= ?
   AND CAST(ROUND(SUM(gl.debit) * 100) AS BIGINT) % CAST(ROUND(? * 100) AS BIGINT) = 0
ORDER BY je_amount DESC, gl.posting_date, gl.je_id;

-- name: sod_conflicts
SELECT
    gl.je_id,
    gl.posting_date,
    gl.fiscal_year,
    CASE
        WHEN gl.preparer_id = gl.approver_id THEN 'SELF_APPROVAL'
        ELSE 'UNAUTHORIZED_APPROVER'
    END AS conflict_type,
    gl.entry_source,
    gl.description,
    gl.preparer_id,
    prep.role AS preparer_role,
    gl.approver_id,
    appr.role AS approver_role,
    ROUND(SUM(gl.debit), 2) AS je_amount
FROM general_ledger gl
LEFT JOIN users prep
    ON gl.preparer_id = prep.user_id
LEFT JOIN users appr
    ON gl.approver_id = appr.user_id
WHERE gl.entry_source <> 'OPENING'
  AND (
      gl.preparer_id = gl.approver_id
      OR appr.role = 'PREPARER'
  )
GROUP BY
    gl.je_id,
    gl.posting_date,
    gl.fiscal_year,
    gl.entry_source,
    gl.description,
    gl.preparer_id,
    prep.role,
    gl.approver_id,
    appr.role
ORDER BY conflict_type, gl.posting_date, gl.je_id;

-- name: duplicate_vendors
WITH vendor_spend AS (
    SELECT
        vendor_id,
        COUNT(DISTINCT je_id) AS je_count,
        ROUND(SUM(debit), 2) AS total_spend
    FROM general_ledger
    WHERE vendor_id IS NOT NULL
      AND entry_source <> 'OPENING'
    GROUP BY vendor_id
)
SELECT
    a.vendor_id AS vendor_id_a,
    a.vendor_name AS vendor_name_a,
    b.vendor_id AS vendor_id_b,
    b.vendor_name AS vendor_name_b,
    ROUND(jaro_winkler_similarity(lower(a.vendor_name), lower(b.vendor_name)), 4) AS name_similarity,
    (a.bank_account_hash = b.bank_account_hash) AS shared_bank_account,
    CASE
        WHEN a.bank_account_hash = b.bank_account_hash
             AND jaro_winkler_similarity(lower(a.vendor_name), lower(b.vendor_name)) >= ?
            THEN 'NAME_AND_BANK_MATCH'
        WHEN a.bank_account_hash = b.bank_account_hash
            THEN 'SHARED_BANK_HASH'
        ELSE 'FUZZY_NAME_MATCH'
    END AS match_type,
    COALESCE(sa.total_spend, 0.0) AS spend_a,
    COALESCE(sb.total_spend, 0.0) AS spend_b,
    ROUND(COALESCE(sa.total_spend, 0.0) + COALESCE(sb.total_spend, 0.0), 2) AS combined_spend
FROM vendors a
INNER JOIN vendors b
    ON a.vendor_id < b.vendor_id
LEFT JOIN vendor_spend sa
    ON sa.vendor_id = a.vendor_id
LEFT JOIN vendor_spend sb
    ON sb.vendor_id = b.vendor_id
WHERE jaro_winkler_similarity(lower(a.vendor_name), lower(b.vendor_name)) >= ?
   OR a.bank_account_hash = b.bank_account_hash
ORDER BY shared_bank_account DESC, name_similarity DESC, combined_spend DESC;

-- name: benford_digits
SELECT
    CAST(substr(CAST(CAST(ROUND(GREATEST(debit, credit) * 100) AS BIGINT) AS VARCHAR), 1, 1) AS INTEGER) AS leading_digit,
    COUNT(*) AS observed_count
FROM general_ledger
WHERE entry_source <> 'OPENING'
  AND GREATEST(debit, credit) >= ?
GROUP BY leading_digit
HAVING leading_digit BETWEEN 1 AND 9
ORDER BY leading_digit;
