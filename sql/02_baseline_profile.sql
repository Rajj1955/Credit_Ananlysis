-- Step 1 baseline profile on v_credit_base
-- @query: 01_portfolio_overview
SELECT
  COUNT(*) AS accounts,
  ROUND(AVG(default_flag) * 100, 2) AS default_rate_pct,
  ROUND(AVG(LIMIT_BAL), 0) AS avg_limit,
  ROUND(MEDIAN(LIMIT_BAL), 0) AS median_limit,
  ROUND(AVG(AGE), 1) AS avg_age,
  ROUND(AVG(avg_utilization) * 100, 1) AS avg_utilization_pct
FROM v_credit_base;

-- @query: 02_activity_status
SELECT
  activity_status,
  COUNT(*) AS accounts,
  ROUND(COUNT(*) * 100.0 / SUM(COUNT(*)) OVER (), 1) AS share_pct,
  ROUND(AVG(default_flag) * 100, 1) AS default_rate_pct,
  ROUND(AVG(LIMIT_BAL), 0) AS avg_limit,
  ROUND(AVG(BILL_AMT1), 0) AS avg_sep_bill
FROM v_credit_base
GROUP BY activity_status
ORDER BY activity_status;

-- @query: 03_utilization_bands
SELECT
  utilization_band,
  COUNT(*) AS accounts,
  ROUND(COUNT(*) * 100.0 / SUM(COUNT(*)) OVER (), 1) AS share_pct,
  ROUND(AVG(avg_utilization) * 100, 1) AS avg_utilization_pct,
  ROUND(AVG(default_flag) * 100, 1) AS default_rate_pct,
  ROUND(AVG(LIMIT_BAL), 0) AS avg_limit
FROM v_credit_base
GROUP BY utilization_band
ORDER BY utilization_band;

-- @query: 04_limit_bands
SELECT
  CASE
    WHEN LIMIT_BAL < 50000 THEN '1 <50K'
    WHEN LIMIT_BAL < 150000 THEN '2 50K-150K'
    WHEN LIMIT_BAL < 300000 THEN '3 150K-300K'
    ELSE '4 300K+'
  END AS limit_band,
  COUNT(*) AS accounts,
  ROUND(AVG(default_flag) * 100, 1) AS default_rate_pct,
  ROUND(AVG(avg_utilization) * 100, 1) AS avg_utilization_pct
FROM v_credit_base
GROUP BY 1
ORDER BY 1;

-- @query: 05_risk_sanity_check_pay0
SELECT
  CASE
    WHEN PAY_0 <= 0 THEN '1 0 or negative'
    WHEN PAY_0 = 1 THEN '2 1 month delay'
    WHEN PAY_0 = 2 THEN '3 2 months delay'
    ELSE '4 3+ months delay'
  END AS sep_repayment_status,
  COUNT(*) AS accounts,
  ROUND(AVG(default_flag) * 100, 1) AS default_rate_pct
FROM credit_clients
GROUP BY 1
ORDER BY 1;

-- @query: 06_dormant_diagnostics
SELECT
  PAY_0 AS sep_repayment_status,
  COUNT(*) AS accounts,
  ROUND(AVG(default_flag) * 100, 1) AS default_rate_pct,
  ROUND(AVG(LIMIT_BAL), 0) AS avg_limit
FROM v_credit_base
WHERE positive_bill_months = 0
GROUP BY 1
ORDER BY 1;
