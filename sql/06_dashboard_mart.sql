-- Step 6: dashboard mart view (HTML dashboard data layer)
-- One row per approved account. Extends v_credit_base (sql/01_base_view.sql)
-- without changing any existing view, table or metric definition.
--
-- Definitions mirrored exactly from:
--   sql/03_segments.sql        -> priority_group CASE, activity labels, unused headroom
--   sql/04_driver_profiles.sql -> avg monthly bill, 2x3 risk-grid bands inside Priority A
--
-- Display helper columns (suffix _label / _short / priority_a_*) only strip numeric
-- sort prefixes or translate codes; they do not change any value or definition.

CREATE OR REPLACE VIEW v_dashboard_accounts AS
WITH base AS (
  SELECT
    customer_id,
    LIMIT_BAL,
    SEX,
    EDUCATION,
    MARRIAGE,
    AGE,
    PAY_0,
    PAY_2,
    PAY_3,
    PAY_4,
    PAY_5,
    PAY_6,
    BILL_AMT1,
    BILL_AMT2,
    BILL_AMT3,
    BILL_AMT4,
    BILL_AMT5,
    BILL_AMT6,
    PAY_AMT1,
    PAY_AMT2,
    PAY_AMT3,
    PAY_AMT4,
    PAY_AMT5,
    PAY_AMT6,
    default_flag,
    positive_bill_months,
    positive_pay_months,
    avg_utilization,
    active_recent,
    active_early,
    activity_status,
    utilization_band,
    CASE
      WHEN GREATEST(PAY_0, PAY_2, PAY_3, PAY_4, PAY_5, PAY_6) > 0 THEN 1
      ELSE 0
    END AS stressed,
    (GREATEST(BILL_AMT1, 0) + GREATEST(BILL_AMT2, 0) + GREATEST(BILL_AMT3, 0)
     + GREATEST(BILL_AMT4, 0) + GREATEST(BILL_AMT5, 0) + GREATEST(BILL_AMT6, 0)) / 6.0 AS avg_monthly_bill_ntd
  FROM v_credit_base
),
grp AS (
  SELECT
    *,
    -- Priority group CASE copied from sql/03_segments.sql (04_priority_groups)
    CASE
      WHEN activity_status LIKE '1 Dormant%' AND PAY_0 = -2 THEN 'X1'
      WHEN activity_status LIKE '1 Dormant%' THEN 'X2'
      WHEN stressed = 1 THEN 'X3'
      WHEN avg_utilization < 0.01 THEN 'R'
      WHEN avg_utilization < 0.10 AND LIMIT_BAL >= 150000 THEN 'A'
      WHEN avg_utilization < 0.10 THEN 'B'
      WHEN avg_utilization < 0.30 THEN 'C'
      ELSE 'D'
    END AS priority_group_code
  FROM base
)
SELECT
  customer_id,
  LIMIT_BAL,
  SEX,
  EDUCATION,
  MARRIAGE,
  AGE,
  PAY_0,
  PAY_2,
  PAY_3,
  PAY_4,
  PAY_5,
  PAY_6,
  BILL_AMT1,
  BILL_AMT2,
  BILL_AMT3,
  BILL_AMT4,
  BILL_AMT5,
  BILL_AMT6,
  PAY_AMT1,
  PAY_AMT2,
  PAY_AMT3,
  PAY_AMT4,
  PAY_AMT5,
  PAY_AMT6,
  default_flag,
  positive_bill_months,
  positive_pay_months,
  active_recent,
  active_early,
  avg_utilization,
  avg_monthly_bill_ntd,
  LIMIT_BAL * (1 - avg_utilization) AS unused_headroom_ntd,
  stressed,
  activity_status,
  CASE activity_status
    WHEN '1 Dormant (no positive bill in 6m)' THEN 'Dormant'
    WHEN '2 Newly active (Jul-Sep only)' THEN 'Newly active'
    WHEN '3 Lapsed (Apr-Jun only)' THEN 'Lapsed'
    ELSE 'Active'
  END AS activity_short,
  utilization_band,
  CASE utilization_band
    WHEN '1 ~0%' THEN '~0%'
    WHEN '2 1-10%' THEN '1-10%'
    WHEN '3 10-30%' THEN '10-30%'
    WHEN '4 30-60%' THEN '30-60%'
    WHEN '5 60-90%' THEN '60-90%'
    ELSE '90%+'
  END AS utilization_band_label,
  CASE
    WHEN avg_utilization < 0.10 THEN '1 low (<10%)'
    WHEN avg_utilization < 0.30 THEN '2 mid (10-30%)'
    ELSE '3 high (30%+)'
  END AS util_group,
  CASE
    WHEN avg_utilization < 0.10 THEN 'Low (<10%)'
    WHEN avg_utilization < 0.30 THEN 'Mid (10-30%)'
    ELSE 'High (30%+)'
  END AS util_group_label,
  CASE
    WHEN stressed = 0 THEN 'Clean (no delay)'
    ELSE 'Stressed (any delay)'
  END AS repayment_profile,
  CASE
    WHEN LIMIT_BAL < 50000 THEN '1 <50K'
    WHEN LIMIT_BAL < 150000 THEN '2 50K-150K'
    WHEN LIMIT_BAL < 300000 THEN '3 150K-300K'
    ELSE '4 300K+'
  END AS limit_band,
  CASE
    WHEN LIMIT_BAL < 50000 THEN '<50K'
    WHEN LIMIT_BAL < 150000 THEN '50K-150K'
    WHEN LIMIT_BAL < 300000 THEN '150K-300K'
    ELSE '300K+'
  END AS limit_band_label,
  priority_group_code,
  CASE priority_group_code
    WHEN 'A' THEN 'A Clean low-util 1-10%, limit 150K+'
    WHEN 'B' THEN 'B Clean low-util 1-10%, limit <150K'
    WHEN 'C' THEN 'C Clean mid-util 10-30% (already using)'
    WHEN 'D' THEN 'D Clean high-util 30%+ (already using)'
    WHEN 'R' THEN 'R Review clean ~0% utilization'
    WHEN 'X1' THEN 'X1 Dormant no-consumption (anomaly)'
    WHEN 'X2' THEN 'X2 Dormant delinquent'
    ELSE 'X3 Stressed (any delay)'
  END AS priority_group,
  CASE WHEN priority_group_code = 'A' THEN 1 ELSE 0 END AS is_priority_a,
  CASE WHEN priority_group_code = 'A' AND LIMIT_BAL >= 300000 THEN 1 ELSE 0 END AS is_phase1_300k,
  CASE
    WHEN priority_group_code = 'A' THEN
      CASE WHEN LIMIT_BAL < 300000 THEN '150K-300K' ELSE '300K+' END
  END AS priority_a_limit_band,
  CASE
    WHEN priority_group_code = 'A' THEN
      CASE
        WHEN avg_utilization < 0.03 THEN '1-3%'
        WHEN avg_utilization < 0.05 THEN '3-5%'
        ELSE '5-10%'
      END
  END AS priority_a_util_band,
  CASE WHEN default_flag = 1 THEN 'Default' ELSE 'No default' END AS default_outcome
FROM grp;
