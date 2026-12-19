-- Organic 8-factor Beneish M-Score computed directly from rolled-up statements
-- Depends on v_income_statement, v_balance_sheet, and v_earnings_quality

CREATE OR REPLACE VIEW v_beneish_m_score AS
WITH joined AS (
    SELECT
        i.fiscal_year,
        i.revenue,
        i.cogs,
        i.gross_profit,
        i.operating_expenses,
        i.depreciation,
        i.net_income,
        b.current_assets,
        b.trade_receivables,
        b.net_ppe,
        b.total_assets,
        b.current_liabilities,
        b.long_term_loan,
        e.operating_cash_flow
    FROM v_income_statement i
    INNER JOIN v_balance_sheet b
        ON b.fiscal_year = i.fiscal_year
    INNER JOIN v_earnings_quality e
        ON e.fiscal_year = i.fiscal_year
),
lagged AS (
    SELECT
        fiscal_year,
        revenue,
        gross_profit,
        operating_expenses,
        depreciation,
        net_income,
        current_assets,
        trade_receivables,
        net_ppe,
        total_assets,
        current_liabilities,
        long_term_loan,
        operating_cash_flow,
        LAG(revenue) OVER (ORDER BY fiscal_year) AS prev_revenue,
        LAG(gross_profit) OVER (ORDER BY fiscal_year) AS prev_gross_profit,
        LAG(operating_expenses) OVER (ORDER BY fiscal_year) AS prev_operating_expenses,
        LAG(depreciation) OVER (ORDER BY fiscal_year) AS prev_depreciation,
        LAG(current_assets) OVER (ORDER BY fiscal_year) AS prev_current_assets,
        LAG(trade_receivables) OVER (ORDER BY fiscal_year) AS prev_trade_receivables,
        LAG(net_ppe) OVER (ORDER BY fiscal_year) AS prev_net_ppe,
        LAG(total_assets) OVER (ORDER BY fiscal_year) AS prev_total_assets,
        LAG(current_liabilities) OVER (ORDER BY fiscal_year) AS prev_current_liabilities,
        LAG(long_term_loan) OVER (ORDER BY fiscal_year) AS prev_long_term_loan
    FROM joined
),
indices AS (
    SELECT
        fiscal_year,
        (trade_receivables / NULLIF(revenue, 0))
            / NULLIF(prev_trade_receivables / NULLIF(prev_revenue, 0), 0) AS dsri,
        (prev_gross_profit / NULLIF(prev_revenue, 0))
            / NULLIF(gross_profit / NULLIF(revenue, 0), 0) AS gmi,
        COALESCE(
            (1.0 - (current_assets + net_ppe) / NULLIF(total_assets, 0))
            / NULLIF(1.0 - (prev_current_assets + prev_net_ppe) / NULLIF(prev_total_assets, 0), 0),
            1.0
        ) AS aqi,
        revenue / NULLIF(prev_revenue, 0) AS sgi,
        (prev_depreciation / NULLIF(prev_depreciation + prev_net_ppe, 0))
            / NULLIF(depreciation / NULLIF(depreciation + net_ppe, 0), 0) AS depi,
        (operating_expenses / NULLIF(revenue, 0))
            / NULLIF(prev_operating_expenses / NULLIF(prev_revenue, 0), 0) AS sgai,
        ((current_liabilities + long_term_loan) / NULLIF(total_assets, 0))
            / NULLIF((prev_current_liabilities + prev_long_term_loan) / NULLIF(prev_total_assets, 0), 0) AS lvgi,
        (net_income - operating_cash_flow) / NULLIF(total_assets, 0) AS tata
    FROM lagged
    WHERE prev_revenue IS NOT NULL
)
SELECT
    fiscal_year,
    ROUND(dsri, 4) AS dsri,
    ROUND(gmi, 4) AS gmi,
    ROUND(aqi, 4) AS aqi,
    ROUND(sgi, 4) AS sgi,
    ROUND(depi, 4) AS depi,
    ROUND(sgai, 4) AS sgai,
    ROUND(lvgi, 4) AS lvgi,
    ROUND(tata, 4) AS tata,
    ROUND(
        -4.84
        + 0.920 * dsri
        + 0.528 * gmi
        + 0.404 * aqi
        + 0.892 * sgi
        + 0.115 * depi
        - 0.172 * sgai
        + 4.679 * tata
        - 0.327 * lvgi,
        3
    ) AS m_score
FROM indices
ORDER BY fiscal_year;
