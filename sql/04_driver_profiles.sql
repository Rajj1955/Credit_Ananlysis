-- Step 3: descriptive driver profiles for low utilization, Priority A separation and risk
-- Definitions: clean = no positive repayment status across PAY_0..PAY_6
-- avg_monthly_bill_ntd = mean of max(BILL_AMT1..6, 0) across Apr-Sep
-- Priority A = clean, non-dormant, 1% <= avg_utilization < 10%, LIMIT_BAL >= 150,000

-- @query: 01_clean_by_limit_band
WITH s AS (
  SELECT
    *,
    CASE WHEN GREATEST(PAY_0, PAY_2, PAY_3, PAY_4, PAY_5, PAY_6) > 0 THEN 1 ELSE 0 END AS stressed,
    (GREATEST(BILL_AMT1, 0) + GREATEST(BILL_AMT2, 0) + GREATEST(BILL_AMT3, 0)
     + GREATEST(BILL_AMT4, 0) + GREATEST(BILL_AMT5, 0) + GREATEST(BILL_AMT6, 0)) / 6.0 AS avg_monthly_bill_ntd
  FROM v_credit_base
  WHERE positive_bill_months > 0
)
SELECT
  CASE
    WHEN LIMIT_BAL < 50000 THEN '1 <50K'
    WHEN LIMIT_BAL < 150000 THEN '2 50K-150K'
    WHEN LIMIT_BAL < 300000 THEN '3 150K-300K'
    ELSE '4 300K+'
  END AS limit_band,
  COUNT(*) AS accounts,
  ROUND(AVG(LIMIT_BAL), 0) AS avg_limit_ntd,
  ROUND(AVG(avg_monthly_bill_ntd), 0) AS avg_monthly_bill_ntd,
  ROUND(AVG(avg_utilization) * 100, 1) AS avg_utilization_pct,
  ROUND(AVG(CASE WHEN avg_utilization < 0.10 THEN 1 ELSE 0 END) * 100, 1) AS low_util_share_pct,
  ROUND(AVG(default_flag) * 100, 1) AS default_rate_pct
FROM s
WHERE stressed = 0
GROUP BY 1
ORDER BY 1;

-- @query: 02_clean_by_util_group_payment_behaviour
WITH s AS (
  SELECT
    *,
    CASE WHEN GREATEST(PAY_0, PAY_2, PAY_3, PAY_4, PAY_5, PAY_6) > 0 THEN 1 ELSE 0 END AS stressed,
    ((PAY_0 = -2)::INT + (PAY_2 = -2)::INT + (PAY_3 = -2)::INT
     + (PAY_4 = -2)::INT + (PAY_5 = -2)::INT + (PAY_6 = -2)::INT) AS no_cons_months,
    ((PAY_0 = 0)::INT + (PAY_2 = 0)::INT + (PAY_3 = 0)::INT
     + (PAY_4 = 0)::INT + (PAY_5 = 0)::INT + (PAY_6 = 0)::INT) AS revolving_months,
    ((PAY_0 = -1)::INT + (PAY_2 = -1)::INT + (PAY_3 = -1)::INT
     + (PAY_4 = -1)::INT + (PAY_5 = -1)::INT + (PAY_6 = -1)::INT) AS paid_duly_months,
    CASE
      WHEN avg_utilization < 0.10 THEN '1 low (<10%)'
      WHEN avg_utilization < 0.30 THEN '2 mid (10-30%)'
      ELSE '3 high (30%+)'
    END AS util_group
  FROM v_credit_base
  WHERE positive_bill_months > 0
)
SELECT
  util_group,
  COUNT(*) AS accounts,
  ROUND(AVG(no_cons_months), 2) AS avg_no_cons_months,
  ROUND(AVG(revolving_months), 2) AS avg_revolving_months,
  ROUND(AVG(paid_duly_months), 2) AS avg_paid_duly_months,
  ROUND(AVG(LIMIT_BAL), 0) AS avg_limit_ntd,
  ROUND(AVG(default_flag) * 100, 1) AS default_rate_pct
FROM s
WHERE stressed = 0
GROUP BY 1
ORDER BY 1;

-- @query: 03_priority_a_risk_bins
WITH s AS (
  SELECT
    *,
    CASE WHEN GREATEST(PAY_0, PAY_2, PAY_3, PAY_4, PAY_5, PAY_6) > 0 THEN 1 ELSE 0 END AS stressed
  FROM v_credit_base
),
a AS (
  SELECT *
  FROM s
  WHERE activity_status NOT LIKE '1 Dormant%'
    AND stressed = 0
    AND avg_utilization >= 0.01
    AND avg_utilization < 0.10
    AND LIMIT_BAL >= 150000
)
SELECT
  'limit_band' AS dimension,
  CASE WHEN LIMIT_BAL < 300000 THEN '1 150K-300K' ELSE '2 300K+' END AS bucket,
  COUNT(*) AS accounts,
  ROUND(AVG(default_flag) * 100, 1) AS default_rate_pct
FROM a GROUP BY 2
UNION ALL
SELECT
  'utilization_sub_band',
  CASE WHEN avg_utilization < 0.03 THEN '1 1-3%' WHEN avg_utilization < 0.05 THEN '2 3-5%' ELSE '3 5-10%' END,
  COUNT(*), ROUND(AVG(default_flag) * 100, 1)
FROM a GROUP BY 2
UNION ALL
SELECT
  'age_band',
  CASE WHEN AGE < 30 THEN '1 <30' WHEN AGE < 40 THEN '2 30-39' WHEN AGE < 50 THEN '3 40-49' ELSE '4 50+' END,
  COUNT(*), ROUND(AVG(default_flag) * 100, 1)
FROM a GROUP BY 2
UNION ALL
SELECT
  'marriage',
  CASE WHEN MARRIAGE = 1 THEN '1 married' WHEN MARRIAGE = 2 THEN '2 single' ELSE '3 other/unknown' END,
  COUNT(*), ROUND(AVG(default_flag) * 100, 1)
FROM a GROUP BY 2
UNION ALL
SELECT
  'sex',
  CASE WHEN SEX = 1 THEN '1 male' ELSE '2 female' END,
  COUNT(*), ROUND(AVG(default_flag) * 100, 1)
FROM a GROUP BY 2
UNION ALL
SELECT
  'education',
  CASE WHEN EDUCATION IN (1, 2) THEN '1 university+' WHEN EDUCATION = 3 THEN '2 high school' ELSE '3 other/unknown' END,
  COUNT(*), ROUND(AVG(default_flag) * 100, 1)
FROM a GROUP BY 2
UNION ALL
SELECT
  'positive_bill_months',
  CAST(positive_bill_months AS VARCHAR),
  COUNT(*), ROUND(AVG(default_flag) * 100, 1)
FROM a GROUP BY 2
ORDER BY dimension, bucket;

-- @query: 04_priority_a_vs_other_high_limit_profile
WITH s AS (
  SELECT
    *,
    CASE WHEN GREATEST(PAY_0, PAY_2, PAY_3, PAY_4, PAY_5, PAY_6) > 0 THEN 1 ELSE 0 END AS stressed,
    (GREATEST(BILL_AMT1, 0) + GREATEST(BILL_AMT2, 0) + GREATEST(BILL_AMT3, 0)
     + GREATEST(BILL_AMT4, 0) + GREATEST(BILL_AMT5, 0) + GREATEST(BILL_AMT6, 0)) / 6.0 AS avg_monthly_bill_ntd,
    ((PAY_0 = -2)::INT + (PAY_2 = -2)::INT + (PAY_3 = -2)::INT
     + (PAY_4 = -2)::INT + (PAY_5 = -2)::INT + (PAY_6 = -2)::INT) AS no_cons_months,
    ((PAY_0 = 0)::INT + (PAY_2 = 0)::INT + (PAY_3 = 0)::INT
     + (PAY_4 = 0)::INT + (PAY_5 = 0)::INT + (PAY_6 = 0)::INT) AS revolving_months,
    ((PAY_0 = -1)::INT + (PAY_2 = -1)::INT + (PAY_3 = -1)::INT
     + (PAY_4 = -1)::INT + (PAY_5 = -1)::INT + (PAY_6 = -1)::INT) AS paid_duly_months
  FROM v_credit_base
  WHERE activity_status NOT LIKE '1 Dormant%'
    AND GREATEST(PAY_0, PAY_2, PAY_3, PAY_4, PAY_5, PAY_6) <= 0
    AND LIMIT_BAL >= 150000
)
SELECT
  CASE
    WHEN avg_utilization >= 0.01 AND avg_utilization < 0.10 THEN '1 Priority A'
    ELSE '2 Other clean high-limit accounts'
  END AS comparison_group,
  COUNT(*) AS accounts,
  ROUND(AVG(default_flag) * 100, 1) AS default_rate_pct,
  ROUND(AVG(LIMIT_BAL), 0) AS avg_limit_ntd,
  ROUND(AVG(avg_utilization) * 100, 1) AS avg_utilization_pct,
  ROUND(AVG(avg_monthly_bill_ntd), 0) AS avg_monthly_bill_ntd,
  ROUND(AVG(positive_bill_months), 2) AS avg_positive_bill_months,
  ROUND(AVG(revolving_months), 2) AS avg_revolving_months,
  ROUND(AVG(no_cons_months), 2) AS avg_no_cons_months,
  ROUND(AVG(paid_duly_months), 2) AS avg_paid_duly_months,
  ROUND(AVG(AGE), 1) AS avg_age,
  ROUND(AVG(CASE WHEN SEX = 1 THEN 1 ELSE 0 END) * 100, 1) AS male_pct,
  ROUND(AVG(CASE WHEN EDUCATION IN (1, 2) THEN 1 ELSE 0 END) * 100, 1) AS university_plus_pct,
  ROUND(AVG(CASE WHEN MARRIAGE = 1 THEN 1 ELSE 0 END) * 100, 1) AS married_pct
FROM s
GROUP BY 1
ORDER BY 1;

-- @query: 05_priority_a_limit_x_util_risk
WITH s AS (
  SELECT
    *,
    CASE WHEN GREATEST(PAY_0, PAY_2, PAY_3, PAY_4, PAY_5, PAY_6) > 0 THEN 1 ELSE 0 END AS stressed
  FROM v_credit_base
),
a AS (
  SELECT *
  FROM s
  WHERE activity_status NOT LIKE '1 Dormant%'
    AND stressed = 0
    AND avg_utilization >= 0.01
    AND avg_utilization < 0.10
    AND LIMIT_BAL >= 150000
)
SELECT
  CASE WHEN LIMIT_BAL < 300000 THEN '1 150K-300K' ELSE '2 300K+' END AS limit_band,
  CASE WHEN avg_utilization < 0.03 THEN '1 1-3%' WHEN avg_utilization < 0.05 THEN '2 3-5%' ELSE '3 5-10%' END AS util_sub_band,
  COUNT(*) AS accounts,
  ROUND(AVG(default_flag) * 100, 1) AS default_rate_pct,
  ROUND(AVG(avg_utilization) * 100, 1) AS avg_utilization_pct,
  ROUND(AVG(LIMIT_BAL * (1 - avg_utilization)), 0) AS avg_unused_headroom_ntd
FROM a
GROUP BY 1, 2
ORDER BY 1, 2;

-- @query: 06_sizing_inputs
WITH s AS (
  SELECT
    *,
    CASE WHEN GREATEST(PAY_0, PAY_2, PAY_3, PAY_4, PAY_5, PAY_6) > 0 THEN 1 ELSE 0 END AS stressed,
    (GREATEST(BILL_AMT1, 0) + GREATEST(BILL_AMT2, 0) + GREATEST(BILL_AMT3, 0)
     + GREATEST(BILL_AMT4, 0) + GREATEST(BILL_AMT5, 0) + GREATEST(BILL_AMT6, 0)) / 6.0 AS avg_monthly_bill_ntd
  FROM v_credit_base
  WHERE activity_status NOT LIKE '1 Dormant%'
    AND GREATEST(PAY_0, PAY_2, PAY_3, PAY_4, PAY_5, PAY_6) <= 0
    AND avg_utilization >= 0.01
    AND avg_utilization < 0.10
    AND LIMIT_BAL >= 150000
)
SELECT
  CASE
    WHEN LIMIT_BAL >= 300000 THEN '1 Priority A - 300K+ phase 1'
    ELSE '2 Priority A - 150K-300K'
  END AS target_group,
  COUNT(*) AS accounts,
  SUM(default_flag) AS default_events,
  ROUND(AVG(default_flag) * 100, 2) AS default_rate_pct,
  ROUND(AVG(LIMIT_BAL), 0) AS avg_limit_ntd,
  ROUND(AVG(avg_utilization) * 100, 2) AS avg_utilization_pct,
  ROUND(AVG(avg_monthly_bill_ntd), 0) AS avg_monthly_bill_ntd,
  ROUND(AVG(LIMIT_BAL * (1 - avg_utilization)), 0) AS avg_unused_headroom_ntd,
  ROUND(SUM(LIMIT_BAL * (1 - avg_utilization)), 0) AS total_unused_headroom_ntd
FROM s
GROUP BY 1
UNION ALL
SELECT
  '0 Priority A - full',
  COUNT(*),
  SUM(default_flag),
  ROUND(AVG(default_flag) * 100, 2),
  ROUND(AVG(LIMIT_BAL), 0),
  ROUND(AVG(avg_utilization) * 100, 2),
  ROUND(AVG(avg_monthly_bill_ntd), 0),
  ROUND(AVG(LIMIT_BAL * (1 - avg_utilization)), 0),
  ROUND(SUM(LIMIT_BAL * (1 - avg_utilization)), 0)
FROM s
ORDER BY target_group;
