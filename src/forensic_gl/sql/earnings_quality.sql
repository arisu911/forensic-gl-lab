-- Earnings Quality Bridge: Indirect OCF vs. Net Income & Sloan Accruals Ratio
-- Depends on v_income_statement and v_balance_sheet from rollup_trial_balance.sql

CREATE OR REPLACE VIEW v_earnings_quality AS
WITH bs_with_lag AS (
    SELECT
        fiscal_year,
        total_assets,
        LAG(total_assets) OVER (ORDER BY fiscal_year) AS prev_total_assets,
        trade_receivables - LAG(trade_receivables) OVER (ORDER BY fiscal_year) AS delta_receivables,
        inventory - LAG(inventory) OVER (ORDER BY fiscal_year) AS delta_inventory,
        trade_payables - LAG(trade_payables) OVER (ORDER BY fiscal_year) AS delta_payables,
        accrued_expenses - LAG(accrued_expenses) OVER (ORDER BY fiscal_year) AS delta_accrued_expenses,
        tax_payable - LAG(tax_payable) OVER (ORDER BY fiscal_year) AS delta_tax_payable
    FROM v_balance_sheet
),
bridge AS (
    SELECT
        i.fiscal_year,
        i.revenue,
        i.net_income,
        i.depreciation,
        ROUND(b.delta_receivables, 2) AS delta_receivables,
        ROUND(b.delta_inventory, 2) AS delta_inventory,
        ROUND(b.delta_payables, 2) AS delta_payables,
        ROUND(b.delta_accrued_expenses, 2) AS delta_accrued_expenses,
        ROUND(b.delta_tax_payable, 2) AS delta_tax_payable,
        ROUND(
            i.net_income
            + i.depreciation
            - b.delta_receivables
            - b.delta_inventory
            + b.delta_payables
            + b.delta_accrued_expenses
            + b.delta_tax_payable,
            2
        ) AS operating_cash_flow,
        ROUND((b.total_assets + b.prev_total_assets) / 2.0, 2) AS average_total_assets
    FROM v_income_statement i
    INNER JOIN bs_with_lag b
        ON b.fiscal_year = i.fiscal_year
)
SELECT
    fiscal_year,
    revenue,
    net_income,
    depreciation,
    delta_receivables,
    delta_inventory,
    delta_payables,
    delta_accrued_expenses,
    delta_tax_payable,
    operating_cash_flow,
    average_total_assets,
    ROUND(net_income - operating_cash_flow, 2) AS cash_conversion_gap,
    ROUND(operating_cash_flow / NULLIF(net_income, 0), 4) AS ocf_to_net_income,
    ROUND((net_income - operating_cash_flow) / NULLIF(average_total_assets, 0), 4) AS sloan_accruals_ratio
FROM bridge
ORDER BY fiscal_year;
