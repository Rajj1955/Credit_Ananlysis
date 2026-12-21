-- Step 2: segmentation, risk guardrail and priority groups
-- Base view v_credit_base is created in sql/01_base_view.sql

-- @query: 01_dormant_split
SELECT
  CASE
    WHEN PAY_0 = -2 THEN '1 Dormant - no consumption (PAY_0=-2)'
    WHEN PAY_0 > 0 THEN '2 Dormant - delinquent (PAY_0>0)'
    ELSE '3 Dormant - other'
  END AS dormant_type,
  COUNT(*) AS accounts,
  ROUND(AVG(default_flag) * 100, 1) AS default_rate_pct,
  ROUND(AVG(LIMIT_BAL), 0) AS avg_limit,
  ROUND(AVG(AGE), 1) AS avg_age
FROM v_credit_base
WHERE activity_status = '1 Dormant (no positive bill in 6m)'
GROUP BY 1
ORDER BY 1;

-- @query: 02_clean_vs_stressed_by_utilization
WITH s AS (
  SELECT
    *,
    CASE
      WHEN avg_utilization < 0.10 THEN '1 low (<10%)'
      WHEN avg_utilization < 0.30 THEN '2 mid (10-30%)'
      ELSE '3 high (30%+)'
    END AS util_group,
    CASE
      WHEN GREATEST(PAY_0, PAY_2, PAY_3, PAY_4, PAY_5, PAY_6) > 0
        THEN '2 stressed (any delay)'
      ELSE '1 clean (no delay)'
    END AS pay_group
  FROM v_credit_base
  WHERE positive_bill_months > 0
)
SELECT
  util_group,
  pay_group,
  COUNT(*) AS accounts,
  ROUND(COUNT(*) * 100.0 / SUM(COUNT(*)) OVER (), 1) AS share_of_nondormant_pct,
  ROUND(AVG(default_flag) * 100, 1) AS default_rate_pct,
  ROUND(AVG(avg_utilization) * 100, 1) AS avg_utilization_pct,
  ROUND(AVG(LIMIT_BAL), 0) AS avg_limit
FROM s
GROUP BY 1, 2
ORDER BY 1, 2;

-- @query: 03_limit_utilization_matrix
SELECT
  CASE
    WHEN LIMIT_BAL < 50000 THEN '1 <50K'
    WHEN LIMIT_BAL < 150000 THEN '2 50K-150K'
    WHEN LIMIT_BAL < 300000 THEN '3 150K-300K'
    ELSE '4 300K+'
  END AS limit_band,
  utilization_band,
  COUNT(*) AS accounts,
  ROUND(AVG(default_flag) * 100, 1) AS default_rate_pct,
  ROUND(AVG(avg_utilization) * 100, 1) AS avg_utilization_pct
FROM v_credit_base
GROUP BY 1, 2
ORDER BY 1, 2;

-- @query: 04_priority_groups
WITH s AS (
  SELECT
    *,
    CASE
      WHEN GREATEST(PAY_0, PAY_2, PAY_3, PAY_4, PAY_5, PAY_6) > 0 THEN 1
      ELSE 0
    END AS stressed
  FROM v_credit_base
)
SELECT
  CASE
    WHEN activity_status LIKE '1 Dormant%' AND PAY_0 = -2
      THEN 'X1 Dormant no-consumption (anomaly)'
    WHEN activity_status LIKE '1 Dormant%'
      THEN 'X2 Dormant delinquent'
    WHEN stressed = 1
      THEN 'X3 Stressed (any delay)'
    WHEN avg_utilization < 0.01
      THEN 'R Review clean ~0% utilization'
    WHEN avg_utilization < 0.10 AND LIMIT_BAL >= 150000
      THEN 'A Clean low-util 1-10%, limit 150K+'
    WHEN avg_utilization < 0.10
      THEN 'B Clean low-util 1-10%, limit <150K'
    WHEN avg_utilization < 0.30
      THEN 'C Clean mid-util 10-30% (already using)'
    ELSE 'D Clean high-util 30%+ (already using)'
  END AS priority_group,
  COUNT(*) AS accounts,
  ROUND(COUNT(*) * 100.0 / SUM(COUNT(*)) OVER (), 1) AS share_pct,
  ROUND(AVG(default_flag) * 100, 1) AS default_rate_pct,
  ROUND(AVG(avg_utilization) * 100, 1) AS avg_utilization_pct,
  ROUND(AVG(LIMIT_BAL), 0) AS avg_limit,
  ROUND(SUM(LIMIT_BAL * (1 - avg_utilization)), 0) AS unused_headroom_ntd
FROM s
GROUP BY 1
ORDER BY 1;

-- @query: 05_priority_a_profile
WITH s AS (
  SELECT
    *,
    CASE
      WHEN GREATEST(PAY_0, PAY_2, PAY_3, PAY_4, PAY_5, PAY_6) > 0 THEN 1
      ELSE 0
    END AS stressed
  FROM v_credit_base
)
SELECT
  COUNT(*) AS accounts,
  ROUND(AVG(AGE), 1) AS avg_age,
  ROUND(AVG(LIMIT_BAL), 0) AS avg_limit,
  ROUND(AVG(avg_utilization) * 100, 1) AS avg_utilization_pct,
  ROUND(AVG(CASE WHEN SEX = 1 THEN 1 ELSE 0 END) * 100, 1) AS male_pct,
  ROUND(AVG(CASE WHEN EDUCATION IN (1, 2) THEN 1 ELSE 0 END) * 100, 1) AS university_plus_pct,
  ROUND(AVG(CASE WHEN MARRIAGE = 2 THEN 1 ELSE 0 END) * 100, 1) AS single_pct,
  ROUND(AVG(default_flag) * 100, 1) AS default_rate_pct
FROM s
WHERE activity_status NOT LIKE '1 Dormant%'
  AND stressed = 0
  AND avg_utilization >= 0.01
  AND avg_utilization < 0.10
  AND LIMIT_BAL >= 150000;

-- @query: 06_clean_low_util_by_limit
WITH s AS (
  SELECT
    *,
    CASE
      WHEN GREATEST(PAY_0, PAY_2, PAY_3, PAY_4, PAY_5, PAY_6) > 0 THEN 1
      ELSE 0
    END AS stressed
  FROM v_credit_base
)
SELECT
  CASE
    WHEN LIMIT_BAL < 150000 THEN '1 <150K'
    WHEN LIMIT_BAL < 300000 THEN '2 150K-300K'
    ELSE '3 300K+'
  END AS limit_band,
  COUNT(*) AS accounts,
  ROUND(AVG(default_flag) * 100, 1) AS default_rate_pct,
  ROUND(AVG(avg_utilization) * 100, 1) AS avg_utilization_pct,
  ROUND(AVG(LIMIT_BAL), 0) AS avg_limit
FROM s
WHERE activity_status NOT LIKE '1 Dormant%'
  AND stressed = 0
  AND avg_utilization >= 0.01
  AND avg_utilization < 0.10
GROUP BY 1
ORDER BY 1;
