-- Step 5: measurement-frame SQL template (design layer, not a finding)
-- The UCI file has no campaign/treatment field. These queries construct the
-- phase-1 experiment frame and show the fields a live experiment would
-- freeze before launch. Outcome windows in a live test must be post-randomisation.

-- @query: 01_phase1_experiment_frame
WITH s AS (
  SELECT
    *,
    CASE WHEN GREATEST(PAY_0, PAY_2, PAY_3, PAY_4, PAY_5, PAY_6) > 0 THEN 1 ELSE 0 END AS stressed,
    (GREATEST(BILL_AMT1, 0) + GREATEST(BILL_AMT2, 0) + GREATEST(BILL_AMT3, 0)
     + GREATEST(BILL_AMT4, 0) + GREATEST(BILL_AMT5, 0) + GREATEST(BILL_AMT6, 0)) / 6.0 AS avg_bill_ntd,
    (GREATEST(BILL_AMT1, 0) + GREATEST(BILL_AMT2, 0) + GREATEST(BILL_AMT3, 0)) AS spend_90d_proxy,
    (GREATEST(BILL_AMT4, 0) + GREATEST(BILL_AMT5, 0) + GREATEST(BILL_AMT6, 0)) AS pre_90d_proxy
  FROM v_credit_base
),
frame AS (
  SELECT
    customer_id,
    LIMIT_BAL,
    avg_utilization,
    avg_bill_ntd,
    LIMIT_BAL - avg_bill_ntd AS unused_headroom_ntd,
    spend_90d_proxy,
    pre_90d_proxy,
    default_flag,
    CASE
      WHEN avg_utilization < 0.03 THEN '1 1-3%'
      WHEN avg_utilization < 0.05 THEN '2 3-5%'
      ELSE '3 5-10%'
    END AS util_sub_band
  FROM s
  WHERE stressed = 0
    AND activity_status NOT LIKE '1 Dormant%'
    AND avg_utilization >= 0.01
    AND avg_utilization < 0.10
    AND LIMIT_BAL >= 300000
)
SELECT
  customer_id,
  LIMIT_BAL,
  ROUND(avg_utilization, 4) AS avg_utilization,
  ROUND(avg_bill_ntd, 0) AS avg_bill_ntd,
  ROUND(unused_headroom_ntd, 0) AS unused_headroom_ntd,
  spend_90d_proxy,
  pre_90d_proxy,
  default_flag,
  util_sub_band,
  NTILE(2) OVER (PARTITION BY util_sub_band ORDER BY pre_90d_proxy) AS pre_spend_half
FROM frame
ORDER BY customer_id;

-- @query: 02_power_inputs_by_target
WITH s AS (
  SELECT
    *,
    CASE WHEN GREATEST(PAY_0, PAY_2, PAY_3, PAY_4, PAY_5, PAY_6) > 0 THEN 1 ELSE 0 END AS stressed,
    (GREATEST(BILL_AMT1, 0) + GREATEST(BILL_AMT2, 0) + GREATEST(BILL_AMT3, 0)
     + GREATEST(BILL_AMT4, 0) + GREATEST(BILL_AMT5, 0) + GREATEST(BILL_AMT6, 0)) / 6.0 AS avg_bill_ntd,
    (GREATEST(BILL_AMT1, 0) + GREATEST(BILL_AMT2, 0) + GREATEST(BILL_AMT3, 0)) AS spend_90d,
    (GREATEST(BILL_AMT1, 0) + GREATEST(BILL_AMT2, 0) + GREATEST(BILL_AMT3, 0)
     + GREATEST(BILL_AMT4, 0) + GREATEST(BILL_AMT5, 0) + GREATEST(BILL_AMT6, 0)) AS spend_180d
  FROM v_credit_base
),
a AS (
  SELECT
    *,
    CASE WHEN LIMIT_BAL >= 300000 THEN '1 Priority A - 300K+' ELSE '2 Priority A - 150K-300K' END AS tier
  FROM s
  WHERE stressed = 0
    AND activity_status NOT LIKE '1 Dormant%'
    AND avg_utilization >= 0.01
    AND avg_utilization < 0.10
    AND LIMIT_BAL >= 150000
)
SELECT
  tier,
  COUNT(*) AS accounts,
  ROUND(AVG(default_flag) * 100, 2) AS default_rate_pct,
  ROUND(AVG(LIMIT_BAL - avg_bill_ntd), 0) AS avg_unused_headroom_ntd,
  ROUND(STDDEV_SAMP(spend_90d), 0) AS sd_90d_raw_ntd,
  ROUND(STDDEV_SAMP(spend_180d), 0) AS sd_180d_raw_ntd
FROM a
GROUP BY 1
ORDER BY 1;

-- @query: 03_guardrail_baseline
WITH s AS (
  SELECT
    *,
    CASE WHEN GREATEST(PAY_0, PAY_2, PAY_3, PAY_4, PAY_5, PAY_6) > 0 THEN 1 ELSE 0 END AS stressed
  FROM v_credit_base
),
a AS (
  SELECT
    *,
    CASE
      WHEN avg_utilization < 0.03 THEN '1 1-3%'
      WHEN avg_utilization < 0.05 THEN '2 3-5%'
      ELSE '3 5-10%'
    END AS util_sub_band
  FROM s
  WHERE stressed = 0
    AND activity_status NOT LIKE '1 Dormant%'
    AND avg_utilization >= 0.01
    AND avg_utilization < 0.10
    AND LIMIT_BAL >= 300000
)
SELECT
  util_sub_band,
  COUNT(*) AS accounts,
  SUM(default_flag) AS default_events,
  ROUND(AVG(default_flag) * 100, 2) AS baseline_next_month_default_pct
FROM a
GROUP BY 1
ORDER BY 1;
