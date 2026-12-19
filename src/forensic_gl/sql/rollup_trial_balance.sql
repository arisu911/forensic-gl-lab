-- GL -> Trial Balance -> Income Statement -> Balance Sheet rollup views
-- Expects registered tables: chart_of_accounts, general_ledger

CREATE OR REPLACE VIEW v_trial_balance AS
WITH years AS (
    SELECT DISTINCT fiscal_year
    FROM general_ledger
    WHERE entry_source <> 'OPENING'
),
period_activity AS (
    SELECT
        fiscal_year,
        account_code,
        ROUND(SUM(debit), 2) AS total_debit,
        ROUND(SUM(credit), 2) AS total_credit,
        ROUND(SUM(debit - credit), 2) AS net_activity
    FROM general_ledger
    WHERE entry_source <> 'OPENING'
    GROUP BY fiscal_year, account_code
),
cum_bs AS (
    SELECT
        y.fiscal_year,
        c.account_code,
        ROUND(COALESCE(SUM(gl.debit - gl.credit), 0.0), 2) AS dr_minus_cr
    FROM years y
    CROSS JOIN chart_of_accounts c
    LEFT JOIN general_ledger gl
        ON gl.account_code = c.account_code
       AND gl.fiscal_year <= y.fiscal_year
    WHERE c.account_type IN ('ASSET', 'LIABILITY', 'EQUITY')
    GROUP BY y.fiscal_year, c.account_code
)
SELECT
    y.fiscal_year,
    c.account_code,
    c.account_name,
    c.account_type,
    c.normal_balance,
    COALESCE(pa.total_debit, 0.0) AS total_debit,
    COALESCE(pa.total_credit, 0.0) AS total_credit,
    COALESCE(pa.net_activity, 0.0) AS net_activity,
    CASE
        WHEN c.account_type IN ('ASSET', 'LIABILITY', 'EQUITY') THEN
            CASE
                WHEN c.normal_balance = 'DR' THEN cb.dr_minus_cr
                ELSE ROUND(-cb.dr_minus_cr, 2)
            END
        WHEN c.account_type = 'REVENUE' THEN ROUND(-COALESCE(pa.net_activity, 0.0), 2)
        ELSE COALESCE(pa.net_activity, 0.0)
    END AS ending_balance
FROM years y
CROSS JOIN chart_of_accounts c
LEFT JOIN period_activity pa
    ON pa.fiscal_year = y.fiscal_year
   AND pa.account_code = c.account_code
LEFT JOIN cum_bs cb
    ON cb.fiscal_year = y.fiscal_year
   AND cb.account_code = c.account_code
ORDER BY y.fiscal_year, c.account_code;


CREATE OR REPLACE VIEW v_income_statement AS
WITH raw AS (
    SELECT
        fiscal_year,
        ROUND(COALESCE(SUM(CASE WHEN account_code = '4000' THEN credit - debit ELSE 0 END), 0), 2) AS revenue,
        ROUND(COALESCE(SUM(CASE WHEN account_code = '5000' THEN debit - credit ELSE 0 END), 0), 2) AS cogs,
        ROUND(COALESCE(SUM(CASE WHEN account_code IN ('6000', '6100', '6200') THEN debit - credit ELSE 0 END), 0), 2) AS operating_expenses,
        ROUND(COALESCE(SUM(CASE WHEN account_code = '6300' THEN debit - credit ELSE 0 END), 0), 2) AS depreciation,
        ROUND(COALESCE(SUM(CASE WHEN account_code = '7000' THEN debit - credit ELSE 0 END), 0), 2) AS tax_expense
    FROM general_ledger
    WHERE entry_source <> 'OPENING'
    GROUP BY fiscal_year
)
SELECT
    fiscal_year,
    revenue,
    cogs,
    ROUND(revenue - cogs, 2) AS gross_profit,
    operating_expenses,
    depreciation,
    tax_expense,
    ROUND(revenue - cogs - operating_expenses - depreciation - tax_expense, 2) AS net_income
FROM raw
ORDER BY fiscal_year;


CREATE OR REPLACE VIEW v_balance_sheet AS
WITH opening_snapshot AS (
    SELECT
        (SELECT MIN(fiscal_year) - 1 FROM general_ledger WHERE entry_source = 'OPENING') AS fiscal_year,
        ROUND(COALESCE(SUM(CASE WHEN account_code = '1000' THEN debit - credit ELSE 0 END), 0), 2) AS cash,
        ROUND(COALESCE(SUM(CASE WHEN account_code = '1100' THEN debit - credit ELSE 0 END), 0), 2) AS trade_receivables,
        ROUND(COALESCE(SUM(CASE WHEN account_code = '1200' THEN debit - credit ELSE 0 END), 0), 2) AS inventory,
        ROUND(COALESCE(SUM(CASE WHEN account_code = '1500' THEN debit - credit ELSE 0 END), 0), 2) AS gross_ppe,
        ROUND(COALESCE(SUM(CASE WHEN account_code = '1590' THEN debit - credit ELSE 0 END), 0), 2) AS accum_depr,
        ROUND(COALESCE(SUM(CASE WHEN account_code = '1600' THEN debit - credit ELSE 0 END), 0), 2) AS deferred_project_costs,
        ROUND(COALESCE(SUM(CASE WHEN account_code = '2000' THEN credit - debit ELSE 0 END), 0), 2) AS trade_payables,
        ROUND(COALESCE(SUM(CASE WHEN account_code = '2100' THEN credit - debit ELSE 0 END), 0), 2) AS accrued_expenses,
        ROUND(COALESCE(SUM(CASE WHEN account_code = '2200' THEN credit - debit ELSE 0 END), 0), 2) AS tax_payable,
        ROUND(COALESCE(SUM(CASE WHEN account_code = '2500' THEN credit - debit ELSE 0 END), 0), 2) AS long_term_loan,
        ROUND(COALESCE(SUM(CASE WHEN account_code = '3000' THEN credit - debit ELSE 0 END), 0), 2) AS share_capital,
        ROUND(COALESCE(SUM(CASE WHEN account_code = '3100' THEN credit - debit ELSE 0 END), 0), 2) AS posted_retained_earnings,
        0.0 AS cumulative_net_income
    FROM general_ledger
    WHERE entry_source = 'OPENING'
),
years AS (
    SELECT DISTINCT fiscal_year
    FROM general_ledger
    WHERE entry_source <> 'OPENING'
),
year_end_bs AS (
    SELECT
        y.fiscal_year,
        ROUND(COALESCE(SUM(CASE WHEN gl.account_code = '1000' THEN gl.debit - gl.credit ELSE 0 END), 0), 2) AS cash,
        ROUND(COALESCE(SUM(CASE WHEN gl.account_code = '1100' THEN gl.debit - gl.credit ELSE 0 END), 0), 2) AS trade_receivables,
        ROUND(COALESCE(SUM(CASE WHEN gl.account_code = '1200' THEN gl.debit - gl.credit ELSE 0 END), 0), 2) AS inventory,
        ROUND(COALESCE(SUM(CASE WHEN gl.account_code = '1500' THEN gl.debit - gl.credit ELSE 0 END), 0), 2) AS gross_ppe,
        ROUND(COALESCE(SUM(CASE WHEN gl.account_code = '1590' THEN gl.debit - gl.credit ELSE 0 END), 0), 2) AS accum_depr,
        ROUND(COALESCE(SUM(CASE WHEN gl.account_code = '1600' THEN gl.debit - gl.credit ELSE 0 END), 0), 2) AS deferred_project_costs,
        ROUND(COALESCE(SUM(CASE WHEN gl.account_code = '2000' THEN gl.credit - gl.debit ELSE 0 END), 0), 2) AS trade_payables,
        ROUND(COALESCE(SUM(CASE WHEN gl.account_code = '2100' THEN gl.credit - gl.debit ELSE 0 END), 0), 2) AS accrued_expenses,
        ROUND(COALESCE(SUM(CASE WHEN gl.account_code = '2200' THEN gl.credit - gl.debit ELSE 0 END), 0), 2) AS tax_payable,
        ROUND(COALESCE(SUM(CASE WHEN gl.account_code = '2500' THEN gl.credit - gl.debit ELSE 0 END), 0), 2) AS long_term_loan,
        ROUND(COALESCE(SUM(CASE WHEN gl.account_code = '3000' THEN gl.credit - gl.debit ELSE 0 END), 0), 2) AS share_capital,
        ROUND(COALESCE(SUM(CASE WHEN gl.account_code = '3100' THEN gl.credit - gl.debit ELSE 0 END), 0), 2) AS posted_retained_earnings,
        ROUND(COALESCE((
            SELECT SUM(i.net_income)
            FROM v_income_statement i
            WHERE i.fiscal_year <= y.fiscal_year
        ), 0), 2) AS cumulative_net_income
    FROM years y
    LEFT JOIN general_ledger gl
        ON gl.fiscal_year <= y.fiscal_year
    GROUP BY y.fiscal_year
),
all_periods AS (
    SELECT * FROM opening_snapshot
    UNION ALL
    SELECT * FROM year_end_bs
)
SELECT
    fiscal_year,
    cash,
    trade_receivables,
    inventory,
    ROUND(cash + trade_receivables + inventory, 2) AS current_assets,
    gross_ppe,
    accum_depr,
    ROUND(gross_ppe + accum_depr, 2) AS net_ppe,
    deferred_project_costs,
    ROUND(cash + trade_receivables + inventory + gross_ppe + accum_depr + deferred_project_costs, 2) AS total_assets,
    trade_payables,
    accrued_expenses,
    tax_payable,
    ROUND(trade_payables + accrued_expenses + tax_payable, 2) AS current_liabilities,
    long_term_loan,
    ROUND(trade_payables + accrued_expenses + tax_payable + long_term_loan, 2) AS total_liabilities,
    share_capital,
    ROUND(posted_retained_earnings + cumulative_net_income, 2) AS retained_earnings_total,
    ROUND(share_capital + posted_retained_earnings + cumulative_net_income, 2) AS total_equity,
    ROUND(
        (cash + trade_receivables + inventory + gross_ppe + accum_depr + deferred_project_costs)
        - (
            (trade_payables + accrued_expenses + tax_payable + long_term_loan)
            + (share_capital + posted_retained_earnings + cumulative_net_income)
        ),
        2
    ) AS balance_diff
FROM all_periods
ORDER BY fiscal_year;
