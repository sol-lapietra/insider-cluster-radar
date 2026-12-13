CREATE OR REPLACE VIEW insider_clusters AS
WITH clean_buys AS (
    SELECT
        t.issuer_cik,
        i.ticker,
        i.company_name,
        t.insider_cik,
        ins.full_name AS insider_name,
        t.filing_date,
        t.transaction_date,
        t.total_value
    FROM transactions t
    JOIN issuers i ON t.issuer_cik = i.cik
    JOIN insiders ins ON t.insider_cik = ins.insider_cik
    WHERE t.transaction_code = 'P'
      AND t.is_10b5_1 = FALSE
      AND (t.is_officer = TRUE OR t.is_director = TRUE)
      AND t.total_value >= 10000
),
rolling_windows AS (
    SELECT
        b1.issuer_cik,
        b1.ticker,
        b1.company_name,
        b1.filing_date AS cluster_signal_date,
        COUNT(DISTINCT b2.insider_cik) AS distinct_insiders,
        SUM(b2.total_value) AS total_cluster_usd,
        STRING_AGG(DISTINCT b2.insider_name, ', ') AS buyers
    FROM clean_buys b1
    JOIN clean_buys b2
      ON b1.issuer_cik = b2.issuer_cik
     AND b2.filing_date BETWEEN (b1.filing_date - INTERVAL '14 days') AND b1.filing_date
    GROUP BY b1.issuer_cik, b1.ticker, b1.company_name, b1.filing_date
)
SELECT *
FROM rolling_windows
WHERE distinct_insiders >= 3
ORDER BY cluster_signal_date DESC, total_cluster_usd DESC;