-- Base view: shared definitions for activity and utilization (v1)
-- Time mapping: BILL_AMT1 / PAY_AMT1 / PAY_0 = Sep 2005; BILL_AMT6 / PAY_AMT6 = Apr 2005
-- avg_utilization: mean over Apr-Sep of max(bill,0)/limit (negative bills floored at 0)
-- positive_bill_months: months with a positive bill statement (usage proxy)
-- active_recent: any positive bill in Jul/Aug/Sep (BILL_AMT1..3)
-- active_early: any positive bill in Apr/May/Jun (BILL_AMT4..6)
CREATE OR REPLACE VIEW v_credit_base AS
WITH base AS (
  SELECT
    c.*,
    (GREATEST(BILL_AMT1, 0) / LIMIT_BAL
     + GREATEST(BILL_AMT2, 0) / LIMIT_BAL
     + GREATEST(BILL_AMT3, 0) / LIMIT_BAL
     + GREATEST(BILL_AMT4, 0) / LIMIT_BAL
     + GREATEST(BILL_AMT5, 0) / LIMIT_BAL
     + GREATEST(BILL_AMT6, 0) / LIMIT_BAL) / 6.0 AS avg_utilization,
    ((BILL_AMT1 > 0)::INT + (BILL_AMT2 > 0)::INT + (BILL_AMT3 > 0)::INT
     + (BILL_AMT4 > 0)::INT + (BILL_AMT5 > 0)::INT + (BILL_AMT6 > 0)::INT) AS positive_bill_months,
    (BILL_AMT1 > 0 OR BILL_AMT2 > 0 OR BILL_AMT3 > 0) AS active_recent,
    (BILL_AMT4 > 0 OR BILL_AMT5 > 0 OR BILL_AMT6 > 0) AS active_early
  FROM credit_clients c
)
SELECT
  base.*,
  CASE
    WHEN positive_bill_months = 0 THEN '1 Dormant (no positive bill in 6m)'
    WHEN active_recent AND NOT active_early THEN '2 Newly active (Jul-Sep only)'
    WHEN NOT active_recent AND active_early THEN '3 Lapsed (Apr-Jun only)'
    ELSE '4 Active (both windows)'
  END AS activity_status,
  CASE
    WHEN avg_utilization < 0.01 THEN '1 ~0%'
    WHEN avg_utilization < 0.10 THEN '2 1-10%'
    WHEN avg_utilization < 0.30 THEN '3 10-30%'
    WHEN avg_utilization < 0.60 THEN '4 30-60%'
    WHEN avg_utilization < 0.90 THEN '5 60-90%'
    ELSE '6 90%+'
  END AS utilization_band
FROM base;
