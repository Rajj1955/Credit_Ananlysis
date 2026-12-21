"""Step 6: build the dashboard mart data layer and enforce the reconciliation gate.

Inputs (read only; never modified here):
  - credit_activation.duckdb (credit_clients, v_credit_base)
  - outputs/*.csv (existing analysis outputs = expected values)
Adds:
  - DuckDB view v_dashboard_accounts (sql/06_dashboard_mart.sql)
Writes (only if every gate check passes):
  - data_mart/*.csv                    17 files (2 generated extracts + 15 byte-identical copies)
  - local_docs/reconciliation_report.md  always written (PASS or FAIL, with every check listed)

Hard gate: every expected value comes from an existing output CSV; every actual value is
recomputed from v_dashboard_accounts with the same definition or read back from the staged
export. If ANY check fails the script writes the report, prints the mismatches, exits
non-zero and publishes NO CSV files.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs"
MART = ROOT / "data_mart"
DATA = MART
STAGE = ROOT / "data_mart_staging"
REPORT = ROOT / "local_docs" / "reconciliation_report.md"
DB = ROOT / "credit_activation.duckdb"
GENERATED_AT = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

EXPECTED_MART_COLS = [
    "customer_id", "LIMIT_BAL", "SEX", "EDUCATION", "MARRIAGE", "AGE",
    "PAY_0", "PAY_2", "PAY_3", "PAY_4", "PAY_5", "PAY_6",
    "BILL_AMT1", "BILL_AMT2", "BILL_AMT3", "BILL_AMT4", "BILL_AMT5", "BILL_AMT6",
    "PAY_AMT1", "PAY_AMT2", "PAY_AMT3", "PAY_AMT4", "PAY_AMT5", "PAY_AMT6",
    "default_flag", "positive_bill_months", "positive_pay_months",
    "active_recent", "active_early", "avg_utilization", "avg_monthly_bill_ntd",
    "unused_headroom_ntd", "stressed", "activity_status", "activity_short",
    "utilization_band", "utilization_band_label", "util_group", "util_group_label",
    "repayment_profile", "limit_band", "limit_band_label", "priority_group_code",
    "priority_group", "is_priority_a", "is_phase1_300k", "priority_a_limit_band",
    "priority_a_util_band", "default_outcome",
]

# export file name -> existing output file copied byte-for-byte
COPIES = [
    ("model_summary.csv", "04_07_models_summary.csv"),
    ("within_a_driver_ranking.csv", "04_11_priority_a_default_ranking.csv"),
    ("within_a_coefficients.csv", "04_10_priority_a_default_coefficients.csv"),
    ("risk_grid_2x3.csv", "04_05_priority_a_limit_x_util_risk.csv"),
    ("heatmap_clean_limit_x_util.csv", "step4_clean_limit_util_matrix.csv"),
    ("heatmap_portfolio_limit_x_util.csv", "03_03_limit_utilization_matrix.csv"),
    ("scenarios.csv", "04_12_opportunity_scenarios.csv"),
    ("sensitivity_grid.csv", "04_13_sensitivity_grid_priority_a.csv"),
    ("one_way_sensitivity.csv", "04_14_one_way_sensitivity.csv"),
    ("break_even_assumptions.csv", "04_15_break_even.csv"),
    ("break_even_incremental_spend.csv", "05_break_even_incremental_spend.csv"),
    ("power_mde.csv", "05_power_mde.csv"),
    ("sample_size_gap.csv", "05_sample_size_gap.csv"),
    ("cuped_proxy.csv", "05_cuped_proxy.csv"),
    ("strata_sizes.csv", "05_phase1_strata.csv"),
]

CHECKLIST = [
    ("C1", "30,000 accounts & 22.1% default", "30,000 accounts; default rate 22.12% (`02_01_portfolio_overview.csv`).", ["G01", "G02"]),
    ("C2", "Dormant 966 / 35.9%", "966 accounts; 3.2% of portfolio; 35.9% default (`02_02_activity_status.csv`); split X1 361 (32.7%) / X2 605 (37.9%) (`03_01_dormant_split.csv`).", ["G03", "G04"]),
    ("C3", "Clean low-utilization 7,433 / 12.2%", "7,433 clean non-dormant accounts with avg utilization < 10%; 25.6% of non-dormant; 12.2% default (`03_02_clean_vs_stressed_by_utilization.csv`).", ["G05"]),
    ("C4", "Priority A 3,818 / 8.5% / 4.0% util / NT$286K avg limit", "3,818 accounts; 8.5% default; 4.0% avg utilization (4.02% unrounded); NT$286,173 avg limit (`03_04`, `03_05`, `04_06`).", ["G06", "G07"]),
    ("C5", "300K+ 1,538 / 6.8% / NT$383K", "1,538 accounts; 6.76% default; avg limit NT$399,662; avg unused headroom NT$383,019 (`03_06`, `04_06`). See wording note 1.", ["G08", "G09"]),
    ("C6", "150K-300K 2,280 / 9.7%", "2,280 accounts; 9.74% default; avg limit NT$209,618; avg unused headroom NT$201,363 (`03_06`, `04_06`).", ["G08", "G09"]),
    ("C7", "Heatmap cell totals sum 30,000", "Full-portfolio limit x utilization matrix (`03_03`): 24 cells sum to 30,000. Clean-only matrix (`step4_clean_limit_util_matrix.csv`): 24 cells sum to 19,570 by design. See wording note 3.", ["G12", "G13"]),
    ("C8", "Base +NT$86.9K full A, +NT$75.8K 300K+, -NT$73.2K Downside", "full A Base +86,874; 300K+ Base +75,789; 300K+ Downside -73,169; full A Downside -190,779 (`04_12_opportunity_scenarios.csv`). See wording note 4.", ["G15"]),
    ("C9", "'4.0% high-util default'", "No such figure exists in the outputs. Priority A average utilization is 4.0%; Priority A default rate is 8.5%. See wording note 2.", ["G06", "G07"]),
    ("C10", "Power numbers match existing Phase-1 outputs", "300K+ 180d 50/50: MDE 9,273 vs Base 5,171 -> 34.6% power; 90d: 5,923 vs 2,585 -> 23.1%; 70/30 180d MDE 10,118; 80/20 180d 11,591 -> 23.9%; full A 180d 50/50: 4,835 vs 3,706 -> 57.4%; required n 4,947; strata 1,538 accounts / 104 events (`05_power_mde`, `05_sample_size_gap`, `05_phase1_strata`).", ["G19", "G20", "G21", "G22", "G23"]),
]

WORDING_NOTES = [
    "**300K+ \"NT$383K avg limit\" (C5).** The existing outputs contain no NT$383K average limit for 300K+. `03_06_clean_low_util_by_limit.csv` and `04_06_sizing_inputs.csv` show **avg limit NT$399,662**; **NT$383,019** is the **average unused headroom** (`04_06`, `04_12`). The dashboard shows both, each labelled (avg limit NT$399.7K; avg unused headroom NT$383.0K). Checks G08 and G09 verify both. Nothing was changed to fit the checklist wording.",
    "**Priority A \"4.0% high-util default\" (C9).** No 4.0% default rate exists in the outputs. For Priority A, **4.0% is average utilization** (4.02% unrounded in `04_06`) and **8.5% is the default rate** (8.54% unrounded in `04_06`). Checks G06 and G07 verify both.",
    "**Heatmap totals 30,000 (C7).** The full-portfolio limit x utilization matrix (`03_03_limit_utilization_matrix.csv`, 24 cells) sums to **30,000**. The clean-only matrix (`step4_clean_limit_util_matrix.csv`, 24 cells) is defined on clean non-dormant accounts and sums to **19,570** by design. Both are exported (`heatmap_portfolio_limit_x_util.csv`, `heatmap_clean_limit_x_util.csv`) and reconciled cell by cell (G12, G13). The canvas heatmap on \"Where the safe pocket is\" is the clean matrix, matching the deck and Excel one-pager; its live measures are built on the same mart cells that G13 reconciles.",
    "**Downside \"-NT$73.2K\" (C8).** -NT$73,169 is the **300K+ subset** Downside net. Full Priority A Downside is **-NT$190,779** and 150K-300K Downside is **-NT$115,873** (`04_12`). All nine scenario rows and the net arithmetic are verified in G15.",
    "**Target label wording differs across outputs.** `04_12_opportunity_scenarios.csv` uses `Priority A - 300K+ phase 1`; `05_power_mde.csv`, `05_sample_size_gap.csv`, `05_cuped_proxy.csv` and `05_break_even_incremental_spend.csv` use `Priority A - 300K+ (phase 1)`. Both forms are preserved verbatim in their exports; the dashboard target selector uses the `04_12` form.",
    "**No metric is re-derived differently.** Every mart column copies `v_credit_base` or repeats a CASE/expression from `sql/03_segments.sql` or `sql/04_driver_profiles.sql`. Supporting pages read reference tables derived from existing outputs (15 byte-identical copies plus the joined `driver_ranking` table). The dashboard what-if cards read the mart; at Base defaults the what-if calculation is built to reproduce the `04_12` Base net.",
]

CHECKS: list[dict] = []
EXPORT_CHECKS: list[dict] = []
DETAIL_SECTIONS: list[tuple[str, str]] = []


# --------------------------------------------------------------------------- helpers
def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fmt_cell(v) -> str:
    if v is None:
        return "NA"
    if isinstance(v, (bool, np.bool_)):
        return "TRUE" if bool(v) else "FALSE"
    if isinstance(v, (int, np.integer)):
        return f"{int(v):,}"
    if isinstance(v, (float, np.floating)):
        if pd.isna(v):
            return "NA"
        f = float(v)
        if f.is_integer() and abs(f) < 1e15:
            return f"{int(f):,}"
        if abs(f) >= 100:
            return f"{f:,.2f}"
        return f"{f:.4g}"
    return str(v)


def _cell_differs(ev, av, tol: float = 1e-6) -> bool:
    if pd.isna(ev) and pd.isna(av):
        return False
    if pd.isna(ev) or pd.isna(av):
        return True
    if isinstance(ev, (bool, np.bool_)) or isinstance(av, (bool, np.bool_)):
        return bool(ev) != bool(av)
    if isinstance(ev, (int, float, np.integer, np.floating)) and isinstance(av, (int, float, np.integer, np.floating)):
        return abs(float(ev) - float(av)) > tol
    return str(ev) != str(av)


def compare_tables(expected: pd.DataFrame, actual: pd.DataFrame, keys: list[str], tol: float = 1e-6) -> list[str]:
    cols = list(expected.columns)
    if set(actual.columns) != set(cols):
        return [f"columns differ: expected {cols}, got {list(actual.columns)}"]
    exp = expected.reset_index(drop=True)
    act = actual[cols].reset_index(drop=True)
    diffs: list[str] = []
    if keys:
        exp = exp.sort_values(keys).reset_index(drop=True)
        act = act.sort_values(keys).reset_index(drop=True)
        e_keys = [tuple(str(x) for x in r) for r in exp[keys].itertuples(index=False, name=None)]
        a_keys = [tuple(str(x) for x in r) for r in act[keys].itertuples(index=False, name=None)]
        if e_keys != a_keys:
            only_e = [k for k in e_keys if k not in set(a_keys)]
            only_a = [k for k in a_keys if k not in set(e_keys)]
            if only_e:
                diffs.append(f"keys missing in actual: {only_e}")
            if only_a:
                diffs.append(f"unexpected keys in actual: {only_a}")
        for i in range(min(len(exp), len(act))):
            if e_keys[i] != a_keys[i]:
                continue
            for col in cols:
                if col in keys:
                    continue
                if _cell_differs(exp.at[i, col], act.at[i, col], tol):
                    diffs.append(f"{'/'.join(e_keys[i])} | {col}: expected {fmt_cell(exp.at[i, col])}, actual {fmt_cell(act.at[i, col])}")
    else:
        if len(exp) != len(act):
            diffs.append(f"row count differs: expected {len(exp)}, actual {len(act)}")
        for i in range(min(len(exp), len(act))):
            for col in cols:
                if _cell_differs(exp.at[i, col], act.at[i, col], tol):
                    diffs.append(f"row {i + 1} | {col}: expected {fmt_cell(exp.at[i, col])}, actual {fmt_cell(act.at[i, col])}")
    return diffs


def sig_rows(df: pd.DataFrame, keys: list[str], cols: list[str]) -> str:
    if keys:
        df = df.sort_values(keys)
    parts = []
    for _, r in df.iterrows():
        prefix = " / ".join(str(r[k]) for k in keys)
        vals = ", ".join(fmt_cell(r[c]) for c in cols)
        parts.append(f"{prefix}: {vals}" if prefix else vals)
    return "; ".join(parts)


def add_check(cid, title, expected, actual, ok, source, detail="", requirement=""):
    CHECKS.append({"id": cid, "title": title, "expected": str(expected), "actual": str(actual), "ok": bool(ok), "source": source, "detail": detail, "requirement": requirement})


def frame_check(cid, title, expected, actual, keys, source, display_cols=None, note="", requirement="", scope=None):
    diffs = compare_tables(expected, actual, keys)
    dcols = display_cols if display_cols is not None else [c for c in expected.columns if c not in keys]
    if set(actual.columns) == set(expected.columns):
        act_sig = sig_rows(actual[list(expected.columns)], keys, dcols)
    else:
        act_sig = str(list(actual.columns))
    ok = not diffs
    detail = ""
    if diffs:
        detail = "Mismatched cells:\n" + "\n".join(f"- {d}" for d in diffs[:60])
    if note:
        detail = (detail + "\n" if detail else "") + note
    target = scope if scope is not None else CHECKS
    target.append({"id": cid, "title": title, "expected": sig_rows(expected, keys, dcols), "actual": act_sig, "ok": ok, "source": source, "detail": detail, "requirement": requirement})
    return ok


def md_table(df: pd.DataFrame, cols: list[str], headers: list[str]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join(["---"] * len(headers)) + "|"]
    for _, r in df.iterrows():
        lines.append("| " + " | ".join(fmt_cell(r[c]) for c in cols) + " |")
    return "\n".join(lines)


def md_pair_table(expected: pd.DataFrame, actual: pd.DataFrame, keys: list[str], cols: list[str], headers: list[str]) -> str:
    exp = expected.sort_values(keys).reset_index(drop=True) if keys else expected.reset_index(drop=True)
    act = actual[list(expected.columns)].sort_values(keys).reset_index(drop=True) if keys else actual[list(expected.columns)].reset_index(drop=True)
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join(["---"] * len(headers)) + "|"]
    for i in range(min(len(exp), len(act))):
        cells = [" / ".join(str(exp.at[i, k]) for k in keys)] if keys else []
        for c in cols:
            cells.append(f"{fmt_cell(exp.at[i, c])} / {fmt_cell(act.at[i, c])}")
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def _md_escape(s: str) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ")


def render_report(status: str, all_checks: list[dict], export_checks: list[dict], manifest: list[tuple], generated_at: str) -> str:
    passed = sum(1 for c in all_checks if c["ok"])
    failed = [c for c in all_checks if not c["ok"]]
    failed_export = [c for c in export_checks if not c["ok"]]
    lines: list[str] = []
    lines.append("# Dashboard Reconciliation Report")
    lines.append("")
    lines.append(f"**Generated:** {generated_at}  ")
    lines.append("**Script:** `notebooks/09_build_dashboard_mart.py` (Step 6 - dashboard mart data layer)  ")
    if status == "PASS":
        n_files = len(manifest)
        lines.append(f"**Gate status: PASS** - {passed}/{len(all_checks)} gate checks and {len(export_checks)}/{len(export_checks)} export readback checks passed; {n_files} CSVs published to `data_mart/`.")
    else:
        lines.append(f"**Gate status: FAIL** - {len(failed)} gate check(s) and {len(failed_export)} export check(s) failed. **Build stopped; no CSV files were written to `data_mart/`.**")
    lines.append("")
    lines.append("## 1. How the gate works")
    lines.append("")
    lines.append("- **Source of truth:** `credit_activation.duckdb` (view `v_credit_base` -> view `v_dashboard_accounts`) and the existing analysis CSVs in `outputs/`. No existing output, view or table is modified or recalculated.")
    lines.append("- **Expected** = value read from the existing output file named in the Source column. **Actual** = value recomputed from `v_dashboard_accounts` with the same definition, or read back from the staged export file.")
    lines.append("- **Hard gate:** every check runs before anything is published. If any check shows FAIL the script prints the mismatches, writes this report and exits non-zero without writing any CSV.")
    lines.append("- **Cell format:** in the summary and detail tables `expected` is listed first; `actual` follows. For generated extracts the actual is the mart recomputation; for copied reference files both come from the same file (copy fidelity is checked separately by SHA-256 in the export readback checks).")
    lines.append("")
    lines.append(f"## 2. Gate summary ({len(all_checks)} checks: {passed} PASS, {len(failed)} FAIL)")
    lines.append("")
    lines.append("| ID | Check | Expected (existing outputs) | Actual (dashboard layer) | Result |")
    lines.append("|---|---|---|---|---|")
    for c in all_checks:
        lines.append(f"| {c['id']} | {_md_escape(c['title'])} | {_md_escape(c['expected'])} | {_md_escape(c['actual'])} | {'PASS' if c['ok'] else '**FAIL**'} |")
    lines.append("")
    if failed or failed_export:
        lines.append("## 3. Failures")
        lines.append("")
        for c in failed + failed_export:
            lines.append(f"### {c['id']} - {c['title']}  ")
            lines.append(f"- **Source:** {c['source']}  ")
            lines.append(f"- **Expected:** {c['expected']}  ")
            lines.append(f"- **Actual:** {c['actual']}  ")
            if c.get("detail"):
                lines.append("- **Detail:**")
                for d in str(c["detail"]).splitlines():
                    lines.append(f"  - {d}")
            lines.append("")
        lines.append("")
    lines.append("## 4. Checklist items resolved")
    lines.append("")
    lines.append("| # | Checklist item (as requested) | Resolved value from existing outputs | Checks | Result |")
    lines.append("|---|---|---|---|---|")
    by_id = {c["id"]: c for c in all_checks}
    for cid, item, resolved, ids in CHECKLIST:
        ok = all(by_id.get(i, {}).get("ok", False) for i in ids)
        lines.append(f"| {cid} | {_md_escape(item)} | {_md_escape(resolved)} | {', '.join(ids)} | {'PASS' if ok else '**FAIL**'} |")
    lines.append("")
    lines.append("## 5. Wording discrepancies and assumptions")
    lines.append("")
    for i, note in enumerate(WORDING_NOTES, start=1):
        lines.append(f"{i}. {note}")
    lines.append("")
    if DETAIL_SECTIONS:
        lines.append("## 6. Cell-level verification (expected / actual)")
        lines.append("")
        for title, md in DETAIL_SECTIONS:
            lines.append(f"### {title}")
            lines.append("")
            lines.append(md)
            lines.append("")
    lines.append("## 7. Export manifest" + (" (published to `data_mart/`)" if status == "PASS" else " (NOT written - gate failed)"))
    lines.append("")
    if manifest:
        lines.append("| File | Rows | Source | SHA-256 (first 12) |")
        lines.append("|---|---|---|---|")
        for name, rows, src, sh in manifest:
            lines.append(f"| `{name}` | {rows:,} | {_md_escape(src)} | `{sh}` |")
    else:
        lines.append("No files were published because the gate failed.")
    lines.append("")
    if export_checks:
        lines.append(f"## 8. Export readback checks ({sum(1 for c in export_checks if c['ok'])}/{len(export_checks)} PASS)")
        lines.append("")
        lines.append("| ID | Check | Expected | Actual | Result |")
        lines.append("|---|---|---|---|---|")
        for c in export_checks:
            lines.append(f"| {c['id']} | {_md_escape(c['title'])} | {_md_escape(c['expected'])} | {_md_escape(c['actual'])} | {'PASS' if c['ok'] else '**FAIL**'} |")
        lines.append("")
    lines.append("---")
    lines.append("")
    lines.append("Re-run from the project root: `python notebooks\\09_build_dashboard_mart.py`")
    lines.append("")
    return "\n".join(lines)


# == MAIN ==
def main() -> int:
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    if STAGE.exists():
        shutil.rmtree(STAGE)

    con = duckdb.connect(str(DB))
    con.execute((ROOT / "sql" / "01_base_view.sql").read_text(encoding="utf-8"))
    con.execute((ROOT / "sql" / "06_dashboard_mart.sql").read_text(encoding="utf-8"))

    def q(sql: str) -> pd.DataFrame:
        return con.execute(sql).fetchdf()

    def read(name: str) -> pd.DataFrame:
        return pd.read_csv(OUT / name)

    mart = q("SELECT * FROM v_dashboard_accounts ORDER BY customer_id")
    p1 = "Priority A - 300K+ (phase 1)"
    fa = "Priority A - full"

    # ---------------------------------------------------------------- G01 structure
    src_ids = q("SELECT customer_id FROM credit_clients ORDER BY customer_id")["customer_id"].tolist()
    mart_ids = mart["customer_id"].tolist()
    key_cols = ["customer_id", "LIMIT_BAL", "default_flag", "avg_utilization", "priority_group_code"]
    key_nulls = int(mart[key_cols].isna().sum().sum())
    struct_ok = (
        len(mart) == 30000
        and mart["customer_id"].nunique() == 30000
        and mart_ids == src_ids
        and list(mart.columns) == EXPECTED_MART_COLS
        and key_nulls == 0
    )
    add_check(
        "G01",
        "Dashboard mart structure and grain (v_dashboard_accounts)",
        "30,000 rows; 30,000 unique customer_id equal to credit_clients; 49 expected columns; 0 nulls in key fields",
        f"{len(mart):,} rows; {mart['customer_id'].nunique():,} unique; ids {'equal' if mart_ids == src_ids else 'DIFFER'} from credit_clients; {len(mart.columns)} columns; {key_nulls} nulls in key fields",
        struct_ok,
        "credit_clients / v_credit_base",
        requirement="30,000 accounts",
    )

    # ---------------------------------------------------------------- G02 portfolio totals
    exp = read("02_01_portfolio_overview.csv")
    act = q("""
        SELECT COUNT(*) AS accounts,
               ROUND(AVG(default_flag) * 100, 2) AS default_rate_pct,
               ROUND(AVG(LIMIT_BAL), 0) AS avg_limit,
               ROUND(MEDIAN(LIMIT_BAL), 0) AS median_limit,
               ROUND(AVG(AGE), 1) AS avg_age,
               ROUND(AVG(avg_utilization) * 100, 1) AS avg_utilization_pct
        FROM v_dashboard_accounts
    """)
    frame_check("G02", "Portfolio totals (accounts, default rate, avg/median limit, avg age, avg utilization)", exp, act, [], "02_01_portfolio_overview.csv", requirement="30,000 accounts & 22.1% default")

    # ---------------------------------------------------------------- G03 activity status
    exp = read("02_02_activity_status.csv")
    act = q("""
        SELECT activity_status, COUNT(*) AS accounts,
               ROUND(COUNT(*) * 100.0 / SUM(COUNT(*)) OVER (), 1) AS share_pct,
               ROUND(AVG(default_flag) * 100, 1) AS default_rate_pct,
               ROUND(AVG(LIMIT_BAL), 0) AS avg_limit,
               ROUND(AVG(BILL_AMT1), 0) AS avg_sep_bill
        FROM v_dashboard_accounts
        GROUP BY activity_status ORDER BY activity_status
    """)
    frame_check("G03", "Activity status split (dormant / newly active / lapsed / active)", exp, act, ["activity_status"], "02_02_activity_status.csv", display_cols=["accounts", "share_pct", "default_rate_pct", "avg_limit"], requirement="Dormant 966 / 35.9%")

    # ---------------------------------------------------------------- G04 dormant split
    exp = read("03_01_dormant_split.csv")
    act = q("""
        SELECT CASE WHEN PAY_0 = -2 THEN '1 Dormant - no consumption (PAY_0=-2)'
                    WHEN PAY_0 > 0 THEN '2 Dormant - delinquent (PAY_0>0)'
                    ELSE '3 Dormant - other' END AS dormant_type,
               COUNT(*) AS accounts, ROUND(AVG(default_flag) * 100, 1) AS default_rate_pct,
               ROUND(AVG(LIMIT_BAL), 0) AS avg_limit, ROUND(AVG(AGE), 1) AS avg_age
        FROM v_dashboard_accounts
        WHERE activity_status = '1 Dormant (no positive bill in 6m)'
        GROUP BY 1 ORDER BY 1
    """)
    frame_check("G04", "Dormant split (no-consumption anomaly vs delinquent)", exp, act, ["dormant_type"], "03_01_dormant_split.csv", display_cols=["accounts", "default_rate_pct", "avg_limit", "avg_age"], requirement="Dormant split X1 361 / X2 605")

    # ---------------------------------------------------------------- G05 clean vs stressed
    exp = read("03_02_clean_vs_stressed_by_utilization.csv")
    act = q("""
        WITH s AS (
          SELECT *,
                 CASE WHEN avg_utilization < 0.10 THEN '1 low (<10%)'
                      WHEN avg_utilization < 0.30 THEN '2 mid (10-30%)'
                      ELSE '3 high (30%+)' END AS util_group_chk,
                 CASE WHEN stressed = 1 THEN '2 stressed (any delay)'
                      ELSE '1 clean (no delay)' END AS pay_group
          FROM v_dashboard_accounts
          WHERE positive_bill_months > 0
        )
        SELECT util_group_chk AS util_group, pay_group, COUNT(*) AS accounts,
               ROUND(COUNT(*) * 100.0 / SUM(COUNT(*)) OVER (), 1) AS share_of_nondormant_pct,
               ROUND(AVG(default_flag) * 100, 1) AS default_rate_pct,
               ROUND(AVG(avg_utilization) * 100, 1) AS avg_utilization_pct,
               ROUND(AVG(LIMIT_BAL), 0) AS avg_limit
        FROM s GROUP BY 1, 2 ORDER BY 1, 2
    """)
    frame_check("G05", "Clean vs stressed by utilization group (non-dormant accounts)", exp, act, ["util_group", "pay_group"], "03_02_clean_vs_stressed_by_utilization.csv", display_cols=["accounts", "share_of_nondormant_pct", "default_rate_pct", "avg_utilization_pct"], requirement="Clean low-utilization 7,433 / 12.2%")

    # ---------------------------------------------------------------- G06 priority groups
    exp = read("03_04_priority_groups.csv")
    act = q("""
        SELECT priority_group, COUNT(*) AS accounts,
               ROUND(COUNT(*) * 100.0 / SUM(COUNT(*)) OVER (), 1) AS share_pct,
               ROUND(AVG(default_flag) * 100, 1) AS default_rate_pct,
               ROUND(AVG(avg_utilization) * 100, 1) AS avg_utilization_pct,
               ROUND(AVG(LIMIT_BAL), 0) AS avg_limit,
               ROUND(SUM(LIMIT_BAL * (1 - avg_utilization)), 0) AS unused_headroom_ntd
        FROM v_dashboard_accounts GROUP BY 1 ORDER BY 1
    """)
    frame_check("G06", "Priority groups partition (8 mutually exclusive groups)", exp, act, ["priority_group"], "03_04_priority_groups.csv", display_cols=["accounts", "share_pct", "default_rate_pct", "avg_utilization_pct", "avg_limit", "unused_headroom_ntd"], requirement="Priority A 3,818 / 8.5% / 4.0% util / NT$286K avg limit")
    if compare_tables(exp, act, ["priority_group"]) == []:
        DETAIL_SECTIONS.append((
            "Priority groups vs 03_04_priority_groups.csv (each cell: expected / actual)",
            md_pair_table(exp, act, ["priority_group"], ["accounts", "share_pct", "default_rate_pct", "avg_utilization_pct", "avg_limit", "unused_headroom_ntd"],
                          ["Priority group", "Accounts", "Share %", "Default %", "Avg utilization %", "Avg limit (NT$)", "Unused headroom (NT$)"]),
        ))

    # ---------------------------------------------------------------- G07 Priority A profile
    exp = read("03_05_priority_a_profile.csv")
    act = q("""
        SELECT COUNT(*) AS accounts, ROUND(AVG(AGE), 1) AS avg_age, ROUND(AVG(LIMIT_BAL), 0) AS avg_limit,
               ROUND(AVG(avg_utilization) * 100, 1) AS avg_utilization_pct,
               ROUND(AVG(CASE WHEN SEX = 1 THEN 1 ELSE 0 END) * 100, 1) AS male_pct,
               ROUND(AVG(CASE WHEN EDUCATION IN (1, 2) THEN 1 ELSE 0 END) * 100, 1) AS university_plus_pct,
               ROUND(AVG(CASE WHEN MARRIAGE = 2 THEN 1 ELSE 0 END) * 100, 1) AS single_pct,
               ROUND(AVG(default_flag) * 100, 1) AS default_rate_pct
        FROM v_dashboard_accounts WHERE priority_group_code = 'A'
    """)
    frame_check("G07", "Priority A profile (accounts, age, limit, utilization, demographics, default rate)", exp, act, [], "03_05_priority_a_profile.csv", requirement="Priority A 3,818 / 8.5% / 4.0% util / NT$286K avg limit")

    # ---------------------------------------------------------------- G08 clean low-util by limit
    exp = read("03_06_clean_low_util_by_limit.csv")
    act = q("""
        SELECT CASE WHEN LIMIT_BAL < 150000 THEN '1 <150K'
                    WHEN LIMIT_BAL < 300000 THEN '2 150K-300K'
                    ELSE '3 300K+' END AS limit_band,
               COUNT(*) AS accounts, ROUND(AVG(default_flag) * 100, 1) AS default_rate_pct,
               ROUND(AVG(avg_utilization) * 100, 1) AS avg_utilization_pct,
               ROUND(AVG(LIMIT_BAL), 0) AS avg_limit
        FROM v_dashboard_accounts
        WHERE activity_status NOT LIKE '1 Dormant%' AND stressed = 0
          AND avg_utilization >= 0.01 AND avg_utilization < 0.10
        GROUP BY 1 ORDER BY 1
    """)
    frame_check("G08", "Clean low-utilization accounts by limit band (<150K / 150K-300K / 300K+)", exp, act, ["limit_band"], "03_06_clean_low_util_by_limit.csv", display_cols=["accounts", "default_rate_pct", "avg_utilization_pct", "avg_limit"], requirement="300K+ 1,538 / 6.8% / NT$383K; 150K-300K 2,280 / 9.7%")

    # ---------------------------------------------------------------- G09 sizing inputs
    exp = read("04_06_sizing_inputs.csv")
    act = q("""
        WITH s AS (
          SELECT *,
                 (GREATEST(BILL_AMT1, 0) + GREATEST(BILL_AMT2, 0) + GREATEST(BILL_AMT3, 0)
                  + GREATEST(BILL_AMT4, 0) + GREATEST(BILL_AMT5, 0) + GREATEST(BILL_AMT6, 0)) / 6.0 AS avg_bill_chk
          FROM v_dashboard_accounts
          WHERE activity_status NOT LIKE '1 Dormant%'
            AND GREATEST(PAY_0, PAY_2, PAY_3, PAY_4, PAY_5, PAY_6) <= 0
            AND avg_utilization >= 0.01 AND avg_utilization < 0.10
            AND LIMIT_BAL >= 150000
        )
        SELECT '0 Priority A - full' AS target_group, COUNT(*) AS accounts, SUM(default_flag) AS default_events,
               ROUND(AVG(default_flag) * 100, 2) AS default_rate_pct, ROUND(AVG(LIMIT_BAL), 0) AS avg_limit_ntd,
               ROUND(AVG(avg_utilization) * 100, 2) AS avg_utilization_pct,
               ROUND(AVG(avg_bill_chk), 0) AS avg_monthly_bill_ntd,
               ROUND(AVG(LIMIT_BAL * (1 - avg_utilization)), 0) AS avg_unused_headroom_ntd,
               ROUND(SUM(LIMIT_BAL * (1 - avg_utilization)), 0) AS total_unused_headroom_ntd
        FROM s
        UNION ALL
        SELECT CASE WHEN LIMIT_BAL >= 300000 THEN '1 Priority A - 300K+ phase 1' ELSE '2 Priority A - 150K-300K' END AS target_group,
               COUNT(*), SUM(default_flag), ROUND(AVG(default_flag) * 100, 2), ROUND(AVG(LIMIT_BAL), 0),
               ROUND(AVG(avg_utilization) * 100, 2), ROUND(AVG(avg_bill_chk), 0),
               ROUND(AVG(LIMIT_BAL * (1 - avg_utilization)), 0), ROUND(SUM(LIMIT_BAL * (1 - avg_utilization)), 0)
        FROM s GROUP BY 1
        ORDER BY target_group
    """)
    frame_check("G09", "Sizing inputs by target (full A / 300K+ phase 1 / 150K-300K)", exp, act, ["target_group"], "04_06_sizing_inputs.csv", display_cols=["accounts", "default_events", "default_rate_pct", "avg_limit_ntd", "avg_utilization_pct", "avg_unused_headroom_ntd", "total_unused_headroom_ntd"], requirement="300K+ 1,538 / 104 events / 6.76% / NT$399,662 avg limit / NT$383,019 avg unused headroom; 150K-300K 2,280 / 9.74%")
    if compare_tables(exp, act, ["target_group"]) == []:
        DETAIL_SECTIONS.append((
            "Sizing inputs vs 04_06_sizing_inputs.csv (each cell: expected / actual)",
            md_pair_table(exp, act, ["target_group"], ["accounts", "default_events", "default_rate_pct", "avg_limit_ntd", "avg_utilization_pct", "avg_unused_headroom_ntd", "total_unused_headroom_ntd"],
                          ["Target group", "Accounts", "Default events", "Default %", "Avg limit (NT$)", "Avg util %", "Avg unused headroom (NT$)", "Total unused headroom (NT$)"]),
        ))

    # ---------------------------------------------------------------- G10 risk grid 2x3
    exp = read("04_05_priority_a_limit_x_util_risk.csv")
    act = q("""
        SELECT CASE WHEN LIMIT_BAL < 300000 THEN '1 150K-300K' ELSE '2 300K+' END AS limit_band,
               CASE WHEN avg_utilization < 0.03 THEN '1 1-3%'
                    WHEN avg_utilization < 0.05 THEN '2 3-5%'
                    ELSE '3 5-10%' END AS util_sub_band,
               COUNT(*) AS accounts, ROUND(AVG(default_flag) * 100, 1) AS default_rate_pct,
               ROUND(AVG(avg_utilization) * 100, 1) AS avg_utilization_pct,
               ROUND(AVG(LIMIT_BAL * (1 - avg_utilization)), 0) AS avg_unused_headroom_ntd
        FROM v_dashboard_accounts WHERE priority_group_code = 'A'
        GROUP BY 1, 2 ORDER BY 1, 2
    """)
    frame_check("G10", "Priority A 2x3 observed risk grid (limit band x utilization sub-band)", exp, act, ["limit_band", "util_sub_band"], "04_05_priority_a_limit_x_util_risk.csv", display_cols=["accounts", "default_rate_pct", "avg_utilization_pct", "avg_unused_headroom_ntd"])
    if compare_tables(exp, act, ["limit_band", "util_sub_band"]) == []:
        DETAIL_SECTIONS.append((
            "Priority A 2x3 risk grid vs 04_05_priority_a_limit_x_util_risk.csv (each cell: expected / actual)",
            md_pair_table(exp, act, ["limit_band", "util_sub_band"], ["accounts", "default_rate_pct", "avg_utilization_pct", "avg_unused_headroom_ntd"],
                          ["Limit band", "Utilization sub-band", "Accounts", "Default %", "Avg util %", "Avg unused headroom (NT$)"]),
        ))

    # ---------------------------------------------------------------- G11 display bands = grid cells
    grid = read("04_05_priority_a_limit_x_util_risk.csv")
    exp = grid.assign(priority_a_limit_band=grid["limit_band"].str.split(" ", n=1).str[1], priority_a_util_band=grid["util_sub_band"].str.split(" ", n=1).str[1])[["priority_a_limit_band", "priority_a_util_band", "accounts"]]
    act = q("SELECT priority_a_limit_band, priority_a_util_band, COUNT(*) AS accounts FROM v_dashboard_accounts WHERE is_priority_a = 1 GROUP BY 1, 2 ORDER BY 1, 2")
    frame_check("G11", "Priority A display bands (priority_a_limit_band x priority_a_util_band) reproduce the 6 risk-grid cell account counts", exp, act, ["priority_a_limit_band", "priority_a_util_band"], "04_05_priority_a_limit_x_util_risk.csv", display_cols=["accounts"])

    # ---------------------------------------------------------------- G12 full-portfolio matrix
    exp_raw = read("03_03_limit_utilization_matrix.csv")
    exp = exp_raw.assign(limit_band_label=exp_raw["limit_band"].str.split(" ", n=1).str[1], utilization_band_label=exp_raw["utilization_band"].str.split(" ", n=1).str[1])[["limit_band_label", "utilization_band_label", "accounts", "default_rate_pct", "avg_utilization_pct"]]
    act = q("""
        SELECT limit_band_label, utilization_band_label, COUNT(*) AS accounts,
               ROUND(AVG(default_flag) * 100, 1) AS default_rate_pct,
               ROUND(AVG(avg_utilization) * 100, 1) AS avg_utilization_pct
        FROM v_dashboard_accounts GROUP BY 1, 2 ORDER BY 1, 2
    """)
    frame_check("G12", "Full-portfolio limit x utilization matrix, 24 cells, display labels used on canvas (cell totals must sum to 30,000)", exp, act, ["limit_band_label", "utilization_band_label"], "03_03_limit_utilization_matrix.csv", display_cols=["accounts", "default_rate_pct", "avg_utilization_pct"], requirement="Heatmap cell totals sum 30,000")

    # ---------------------------------------------------------------- G13 clean matrix
    exp_raw = read("step4_clean_limit_util_matrix.csv")
    exp = exp_raw.assign(limit_band_label=exp_raw["limit_band"].str.split(" ", n=1).str[1], utilization_band_label=exp_raw["utilization_band"].str.split(" ", n=1).str[1])[["limit_band_label", "utilization_band_label", "accounts", "default_rate_pct"]]
    act = q("""
        SELECT limit_band_label, utilization_band_label, COUNT(*) AS accounts,
               ROUND(AVG(default_flag) * 100, 1) AS default_rate_pct
        FROM v_dashboard_accounts WHERE priority_group_code IN ('A', 'B', 'C', 'D', 'R')
        GROUP BY 1, 2 ORDER BY 1, 2
    """)
    frame_check("G13", "Clean non-dormant limit x utilization matrix, 24 cells, display labels (cell totals sum to 19,570 by design)", exp, act, ["limit_band_label", "utilization_band_label"], "step4_clean_limit_util_matrix.csv", display_cols=["accounts", "default_rate_pct"], requirement="Heatmap cell totals (clean matrix note)")

    # ---------------------------------------------------------------- G14 model frame counts
    ms = read("04_07_models_summary.csv")
    exp = ms[["model", "n", "events"]].copy()
    sep_n = int(q("SELECT COUNT(*) AS n FROM v_dashboard_accounts WHERE activity_status NOT LIKE '1 Dormant%' AND stressed = 0 AND LIMIT_BAL >= 150000")["n"].iloc[0])
    sep_a = int(q("SELECT COUNT(*) AS n FROM v_dashboard_accounts WHERE activity_status NOT LIKE '1 Dormant%' AND stressed = 0 AND LIMIT_BAL >= 150000 AND priority_group_code = 'A'")["n"].iloc[0])
    in_row = q("SELECT COUNT(*) AS n, SUM(default_flag) AS events FROM v_dashboard_accounts WHERE priority_group_code = 'A'").iloc[0]
    act = pd.DataFrame({"model": exp["model"], "n": [sep_n, int(in_row["n"])], "events": [sep_a, int(in_row["events"])]})
    frame_check("G14", "Model frame counts: separation model n / events and within-Priority-A n / events", exp, act, ["model"], "04_07_models_summary.csv", display_cols=["n", "events"])

    # ---------------------------------------------------------------- G15 scenarios
    scen = read("04_12_opportunity_scenarios.csv")
    full_a_accounts = int(scen.loc[(scen["target_group"] == "Priority A - full") & (scen["scenario"] == "Base"), "accounts"].iloc[0])
    net = dict(zip(zip(scen["target_group"], scen["scenario"]), scen["net_contribution_ntd"]))
    expected_net = {
        ("Priority A - full", "Downside"): -190779.0, ("Priority A - full", "Base"): 86874.0, ("Priority A - full", "Upside"): 809122.0,
        ("Priority A - 300K+ phase 1", "Downside"): -73169.0, ("Priority A - 300K+ phase 1", "Base"): 75789.0, ("Priority A - 300K+ phase 1", "Upside"): 470424.0,
        ("Priority A - 150K-300K", "Downside"): -115873.0, ("Priority A - 150K-300K", "Base"): 16669.0, ("Priority A - 150K-300K", "Upside"): 346142.0,
    }
    scen_diffs = []
    for (tgt, sc), ev in expected_net.items():
        av = net.get((tgt, sc))
        if av is None or abs(float(av) - ev) > 0.5:
            scen_diffs.append(f"{tgt} / {sc}: net expected {fmt_cell(ev)}, actual {fmt_cell(av)}")
    for _, r in scen.iterrows():
        calc = r["revenue_before_credit_loss_ntd"] - r["incremental_loss_proxy_ntd"] - r["campaign_cost_ntd"]
        if abs(calc - r["net_contribution_ntd"]) > 1.0:
            scen_diffs.append(f"{r['target_group']} / {r['scenario']}: net {fmt_cell(r['net_contribution_ntd'])} != revenue - loss - cost {fmt_cell(calc)}")
        calc_pt = r["net_contribution_ntd"] / r["accounts"]
        if abs(calc_pt - r["net_per_targeted_account_ntd"]) > 0.5:
            scen_diffs.append(f"{r['target_group']} / {r['scenario']}: net per account {fmt_cell(r['net_per_targeted_account_ntd'])} != {fmt_cell(calc_pt)}")
    scen_ok = len(scen) == 9 and len(set(zip(scen["target_group"], scen["scenario"]))) == 9 and not scen_diffs
    exp_s = "9 rows; full A Downside/Base/Upside: -190,779 / 86,874 / 809,122; 300K+ phase 1: -73,169 / 75,789 / 470,424; 150K-300K: -115,873 / 16,669 / 346,142"
    act_s = "; ".join(f"{t.replace('Priority A - ', '')} {s}: {fmt_cell(net[(t, s)])}" for (t, s) in expected_net)
    add_check("G15", "Opportunity scenarios: 9 rows (3 targets x 3 scenarios), net arithmetic, checklist anchors", exp_s, act_s, scen_ok, "04_12_opportunity_scenarios.csv", "\n".join(scen_diffs), requirement="Base +NT$86.9K full A, +NT$75.8K 300K+, -NT$73.2K Downside")

    # ---------------------------------------------------------------- G16 sensitivity grid 405
    grid = read("04_13_sensitivity_grid_priority_a.csv")
    summ = read("step4_sensitivity_summary.csv").set_index("Metric")["Value"].astype(str)

    def two_nums(s: str) -> list[float]:
        return [float(x.replace(",", "")) for x in re.findall(r"-?\d[\d,]*", s)]

    share_exp = float(summ["Share of scenarios net-positive"].replace("%", ""))
    median_exp = two_nums(summ["Median net contribution"])[0]
    p5_exp, p95_exp = two_nums(summ["5th-95th percentile"])
    rng_exp = two_nums(summ["Full grid range"])
    n_exp = int(float(summ["Grid scenarios (Priority A full)"]))
    share_act = round(float(grid["profitable"].mean()) * 100, 1)
    median_act = float(grid["net_contribution_ntd"].median())
    p5_act, p95_act = [float(x) for x in np.percentile(grid["net_contribution_ntd"], [5, 95])]
    rng_act = [float(grid["net_contribution_ntd"].min()), float(grid["net_contribution_ntd"].max())]
    grid_diffs = []
    if len(grid) != n_exp or n_exp != 405:
        grid_diffs.append(f"row count {len(grid)} vs summary {n_exp} (expected 405)")
    if abs(share_act - share_exp) > 0.05:
        grid_diffs.append(f"share net-positive {share_act}% vs {share_exp}%")
    for lbl, ev, av in (("median net", median_exp, median_act), ("5th percentile", p5_exp, p5_act), ("95th percentile", p95_exp, p95_act), ("min net", rng_exp[0], rng_act[0]), ("max net", rng_exp[1], rng_act[1])):
        if abs(ev - av) > 1.0:
            grid_diffs.append(f"{lbl}: expected {fmt_cell(ev)}, actual {fmt_cell(av)}")
    if not bool((grid["profitable"].astype(int) == (grid["net_contribution_ntd"] > 0).astype(int)).all()):
        grid_diffs.append("profitable flag does not equal (net_contribution_ntd > 0)")
    if not bool((np.abs(grid["net_per_targeted_account_ntd"] - (grid["net_contribution_ntd"] / full_a_accounts).round(0)) <= 0.5).all()):
        grid_diffs.append("net_per_targeted_account_ntd does not equal net_contribution_ntd / full A accounts (rounded)")
    grid_ok = len(grid) == 405 and not grid_diffs
    add_check(
        "G16", "Sensitivity grid (Priority A full, 405 assumption combinations) vs step4_sensitivity_summary.csv",
        f"{n_exp} rows; net-positive {share_exp}%; median {fmt_cell(median_exp)}; 5th-95th {fmt_cell(p5_exp)} to {fmt_cell(p95_exp)}; range {fmt_cell(rng_exp[0])} to {fmt_cell(rng_exp[1])}",
        f"{len(grid)} rows; net-positive {fmt_cell(share_act)}%; median {fmt_cell(median_act)}; 5th-95th {fmt_cell(p5_act)} to {fmt_cell(p95_act)}; range {fmt_cell(rng_act[0])} to {fmt_cell(rng_act[1])}",
        grid_ok, "04_13_sensitivity_grid_priority_a.csv / step4_sensitivity_summary.csv", "\n".join(grid_diffs), requirement="Sensitivity grid",
    )

    # ---------------------------------------------------------------- G17 one-way sensitivity
    ow = read("04_14_one_way_sensitivity.csv")
    ow_diffs = []
    for _, r in ow.iterrows():
        calc = r["net_at_high_value_ntd"] - r["net_at_low_value_ntd"]
        if abs(abs(calc) - r["swing_ntd"]) > 1.0:
            ow_diffs.append(f"{r['assumption']}: swing {fmt_cell(r['swing_ntd'])} vs |high - low| {fmt_cell(abs(calc))}")
        if abs(r["net_at_base_value_ntd"] - 86874.0) > 0.5:
            ow_diffs.append(f"{r['assumption']}: net at base {fmt_cell(r['net_at_base_value_ntd'])} vs 86,874")
    top = ow.sort_values("rank").iloc[0]
    if abs(float(top["swing_ntd"]) - 283011.0) > 0.5 or not str(top["assumption"]).startswith("Revenue yield"):
        ow_diffs.append(f"rank 1 anchor: {top['assumption']} swing {fmt_cell(top['swing_ntd'])} vs Revenue yield 283,011")
    ow_ok = len(ow) == 5 and not ow_diffs
    act_s = "; ".join(f"{r['assumption'].split(' (')[0]}: swing {fmt_cell(r['swing_ntd'])}" for _, r in ow.sort_values("rank").iterrows())
    add_check("G17", "One-way sensitivity: 5 assumptions, swing magnitude arithmetic, base net and top-swing anchors", "5 rows; base net 86,874 on every row; swing = |net at high - net at low|; rank 1 Revenue yield swing 283,011", act_s, ow_ok, "04_14_one_way_sensitivity.csv", "\n".join(ow_diffs), requirement="Sensitivity")

    # ---------------------------------------------------------------- G18 break-even assumptions
    be = read("04_15_break_even.csv")
    be_exp = {
        "Activation rate": (0.0785, "above"),
        "Headroom conversion (monthly)": (0.0079, "above"),
        "Revenue yield on incremental spend": (0.0139, "above"),
        "Horizon": (4.1582, "above"),
        "Loss given default (LGD)": (0.9314, "below"),
        "Default rate (next-month flag used as horizon proxy)": (0.1591, "below"),
        "Campaign cost per targeted account": (47.7539, "below"),
    }
    be_map = {r["assumption"]: r for _, r in be.iterrows()}
    be_diffs = []
    for k, (val, must) in be_exp.items():
        r = be_map.get(k)
        if r is None:
            be_diffs.append(f"missing row: {k}")
            continue
        if abs(float(r["break_even_value"]) - val) > 5e-4:
            be_diffs.append(f"{k}: break-even {fmt_cell(r['break_even_value'])} vs {fmt_cell(val)}")
        if str(r["must_be"]) != must:
            be_diffs.append(f"{k}: must_be {r['must_be']!r} vs {must!r}")
        if not bool(r["base_is_safe"]):
            be_diffs.append(f"{k}: base_is_safe is FALSE")
    be_ok = len(be) == 7 and set(be_map) == set(be_exp) and not be_diffs
    act_s = "; ".join(f"{r['assumption'].split(' (')[0]}: {r['break_even_display']}" for _, r in be.iterrows())
    add_check("G18", "Break-even assumptions table (full Priority A, Base inputs): 7 rows, values, must-be direction, base safe", "7 rows; activation 7.85%, monthly conversion 0.79%, yield 1.39%, horizon 4.16 months, LGD 93.14%, default rate 15.91%, cost NT$47.75; base value safe on all rows", act_s, be_ok, "04_15_break_even.csv", "\n".join(be_diffs), requirement="Break-even")

    # ---------------------------------------------------------------- G19 power / MDE
    pw = read("05_power_mde.csv")

    def pw_row(tgt: str, h: int, a: float):
        r = pw[(pw["target_group"] == tgt) & (pw["horizon_days"] == h) & (pw["allocation_to_treatment"] == a)]
        return r.iloc[0] if len(r) == 1 else None

    pw_expected = [
        ("300K+ 90d 50/50", p1, 90, 0.5, 5923.0, 2585.0, 23.1),
        ("300K+ 90d 70/30", p1, 90, 0.7, 6463.0, 2585.0, 20.2),
        ("300K+ 90d 80/20", p1, 90, 0.8, 7404.0, 2585.0, 16.5),
        ("300K+ 180d 50/50", p1, 180, 0.5, 9273.0, 5171.0, 34.6),
        ("300K+ 180d 70/30", p1, 180, 0.7, 10118.0, 5171.0, 29.9),
        ("300K+ 180d 80/20", p1, 180, 0.8, 11591.0, 5171.0, 23.9),
        ("full A 90d 50/50", fa, 90, 0.5, 2972.0, 1853.0, 41.6),
        ("full A 90d 70/30", fa, 90, 0.7, 3243.0, 1853.0, 36.0),
        ("full A 90d 80/20", fa, 90, 0.8, 3715.0, 1853.0, 28.7),
        ("full A 180d 50/50", fa, 180, 0.5, 4835.0, 3706.0, 57.4),
        ("full A 180d 70/30", fa, 180, 0.7, 5276.0, 3706.0, 50.3),
        ("full A 180d 80/20", fa, 180, 0.8, 6044.0, 3706.0, 40.5),
    ]
    pw_diffs = []
    for label, tgt, h, a, emde, ebase, epow in pw_expected:
        r = pw_row(tgt, h, a)
        if r is None:
            pw_diffs.append(f"{label}: row missing")
            continue
        for colname, ev in (("mde_ntd", emde), ("base_incremental_ntd", ebase), ("power_at_base_pct", epow)):
            if abs(float(r[colname]) - ev) > 0.05:
                pw_diffs.append(f"{label} {colname}: expected {fmt_cell(ev)}, actual {fmt_cell(r[colname])}")
    pw_ratio_ok = bool((np.abs(pw["mde_over_base"] - (pw["mde_ntd"] / pw["base_incremental_ntd"]).round(2)) <= 0.005).all())
    if not pw_ratio_ok:
        pw_diffs.append("mde_over_base != round(mde_ntd / base_incremental_ntd, 2) on at least one row")
    pw_ok = len(pw) == 12 and not pw_diffs

    def pw_sig_50(row_src) -> str:
        return "; ".join(
            f"{lbl}: {fmt_cell(r['mde_ntd'])} / {fmt_cell(r['base_incremental_ntd'])} / {fmt_cell(r['power_at_base_pct'])}"
            for lbl, tgt, h, a, *_ in pw_expected if a == 0.5
            for r in [row_src(tgt, h, a)] if r is not None
        )

    exp_sig = "; ".join(f"{lbl}: {fmt_cell(m)} / {fmt_cell(b)} / {fmt_cell(p)}" for lbl, _, _, a, m, b, p in pw_expected if a == 0.5)
    act_sig = "; ".join(
        f"{lbl}: " + (" / ".join(fmt_cell(r[c]) for c in ("mde_ntd", "base_incremental_ntd", "power_at_base_pct")) if (r := pw_row(tgt, h, a)) is not None else "MISSING")
        for lbl, tgt, h, a, *_ in pw_expected if a == 0.5
    )
    add_check("G19", "Phase-1 power / MDE table: 12 rows (2 targets x 2 horizons x 3 allocations) verified against anchors; MDE-to-base ratios; 50/50 rows shown (MDE / base spend / power %)", exp_sig + " | all 12 rows anchored (see detail)", act_sig, pw_ok, "05_power_mde.csv", "\n".join(pw_diffs), requirement="Power numbers match Phase-1 outputs")
    pw_5050 = pw[pw["allocation_to_treatment"] == 0.5][["target_group", "horizon_days", "accounts", "allocation_to_treatment", "mde_ntd", "base_incremental_ntd", "mde_over_base", "power_at_base_pct"]]
    DETAIL_SECTIONS.append((
        "Phase-1 power rows at 50/50 holdout vs 05_power_mde.csv (all 12 allocations anchored in G19; file copied byte-identical)",
        md_table(pw_5050, ["target_group", "horizon_days", "accounts", "mde_ntd", "base_incremental_ntd", "mde_over_base", "power_at_base_pct"], ["Target group", "Horizon days", "Accounts", "MDE (NT$)", "Base incremental (NT$)", "MDE / Base", "Power at Base %"]),
    ))

    # ---------------------------------------------------------------- G20 strata sizes
    st = read("05_phase1_strata.csv")
    m_p1 = int(q("SELECT COUNT(*) AS n FROM v_dashboard_accounts WHERE is_phase1_300k = 1")["n"].iloc[0])
    m_p1_ev = int(q("SELECT SUM(default_flag) AS ev FROM v_dashboard_accounts WHERE is_phase1_300k = 1")["ev"].iloc[0])
    st_ok = len(st) == 6 and int(st["accounts"].sum()) == m_p1 == 1538 and int(st["default_events"].sum()) == m_p1_ev == 104
    add_check("G20", "Phase-1 strata sizes: 6 strata; account and event totals tie back to the mart's Phase-1 frame (is_phase1_300k = 1)",
              "6 strata; 1,538 accounts; 104 default events",
              f"{len(st)} strata; {int(st['accounts'].sum()):,} accounts (mart {m_p1:,}); {int(st['default_events'].sum()):,} events (mart {m_p1_ev:,})",
              st_ok, "05_phase1_strata.csv", requirement="Power numbers match Phase-1 outputs")
    DETAIL_SECTIONS.append((
        "Phase-1 strata sizes vs 05_phase1_strata.csv (file copied byte-identical; totals tied to mart is_phase1_300k in G20)",
        md_table(st, ["util_sub", "pre_spend_half", "accounts", "default_events", "default_rate_pct", "avg_limit_ntd", "avg_headroom_ntd"], ["Utilization sub-band", "Pre-spend half", "Accounts", "Default events", "Default %", "Avg limit (NT$)", "Avg headroom (NT$)"]),
    ))

    # ---------------------------------------------------------------- G21 sample-size gap
    sg = read("05_sample_size_gap.csv")

    def sg_row(tgt: str, h: int):
        r = sg[(sg["target_group"] == tgt) & (sg["horizon_days"] == h)]
        return r.iloc[0] if len(r) == 1 else None

    sg_expected = [
        ("300K+ 90d", p1, 90, 8073, 1538, 6535, 425.0, 23.1),
        ("300K+ 180d", p1, 180, 4947, 1538, 3409, 222.0, 34.6),
        ("full A 90d", fa, 90, 9823, 3818, 6005, 157.0, 41.6),
        ("full A 180d", fa, 180, 6499, 3818, 2681, 70.0, 57.4),
    ]
    sg_diffs = []
    for label, tgt, h, req, avail, short, short_pct, power in sg_expected:
        r = sg_row(tgt, h)
        if r is None:
            sg_diffs.append(f"{label}: row missing")
            continue
        for colname, ev in (("required_total_n_50_50", req), ("available_n", avail), ("shortfall_n", short), ("shortfall_pct", short_pct), ("power_at_base_50_50_pct", power)):
            if abs(float(r[colname]) - ev) > 0.05:
                sg_diffs.append(f"{label} {colname}: expected {fmt_cell(ev)}, actual {fmt_cell(r[colname])}")
        if int(r["shortfall_n"]) != int(r["required_total_n_50_50"]) - int(r["available_n"]):
            sg_diffs.append(f"{label}: shortfall_n != required - available")
        if abs(float(r["shortfall_pct"]) - round(int(r["shortfall_n"]) / int(r["available_n"]) * 100, 0)) > 0.01:
            sg_diffs.append(f"{label}: shortfall_pct != shortfall / available")
        pwr = pw_row(tgt, h, 0.5)
        if pwr is None or abs(float(r["power_at_base_50_50_pct"]) - float(pwr["power_at_base_pct"])) > 0.05:
            sg_diffs.append(f"{label}: power differs from 05_power_mde 50/50 row")
        mart_n = m_p1 if tgt == p1 else full_a_accounts
        if int(r["available_n"]) != mart_n:
            sg_diffs.append(f"{label}: available_n {int(r['available_n'])} != mart count {mart_n}")
    sg_ok = len(sg) == 4 and not sg_diffs
    exp_s = "4 rows; " + "; ".join(f"{lbl}: required n {req:,}, available {avail:,}, shortfall {short:,} ({sp:.0f}%), power {pwv}%" for lbl, _, _, req, avail, short, sp, pwv in sg_expected)
    act_s = "; ".join(f"{lbl}: required n {int(sg_row(t, h)['required_total_n_50_50']):,}, available {int(sg_row(t, h)['available_n']):,}, shortfall {int(sg_row(t, h)['shortfall_n']):,} ({fmt_cell(sg_row(t, h)['shortfall_pct'])}%), power {fmt_cell(sg_row(t, h)['power_at_base_50_50_pct'])}%" for lbl, t, h, *_ in sg_expected)
    add_check("G21", "Sample-size gap table: required n, available n, shortfall and power at 50/50; ties to mart counts and power table", exp_s, act_s, sg_ok, "05_sample_size_gap.csv", "\n".join(sg_diffs), requirement="Power numbers match Phase-1 outputs")

    # ---------------------------------------------------------------- G22 CUPED proxy
    cp = read("05_cuped_proxy.csv")
    cp_expected = [("300K+", p1, 1538, 0.04, 4.0, 5923.0, 5803.0, 7254.0), ("full A", fa, 3818, 0.08, 8.0, 2972.0, 2850.0, 3563.0)]
    cp_diffs = []
    for label, tgt, acc, r2, vr, umde, cmde50, cmde8020 in cp_expected:
        r = cp[cp["target_group"] == tgt]
        if len(r) != 1:
            cp_diffs.append(f"{label}: expected 1 row, found {len(r)}")
            continue
        r = r.iloc[0]
        for colname, ev in (("accounts", acc), ("r_squared", r2), ("variance_reduction_pct", vr), ("unadjusted_mde_50_50_ntd", umde), ("cuped_mde_50_50_ntd", cmde50), ("cuped_mde_80_20_ntd", cmde8020)):
            if abs(float(r[colname]) - ev) > 0.05:
                cp_diffs.append(f"{label} {colname}: expected {fmt_cell(ev)}, actual {fmt_cell(r[colname])}")
        pwr = pw_row(tgt, 90, 0.5)
        if pwr is not None and abs(float(r["unadjusted_mde_50_50_ntd"]) - float(pwr["mde_ntd"])) > 0.05:
            cp_diffs.append(f"{label}: unadjusted MDE differs from 05_power_mde 90d 50/50 MDE")
    cp_ok = len(cp) == 2 and not cp_diffs
    exp_s = "300K+: accounts 1,538; variance reduction 4.0%; MDE 5,923 -> 5,803 (50/50) / 7,254 (80/20); full A: 3,818; 8.0%; 2,972 -> 2,850 / 3,563"
    act_s = "; ".join(f"{r['target_group'].replace('Priority A - ', '')}: {fmt_cell(r['variance_reduction_pct'])}%; MDE {fmt_cell(r['unadjusted_mde_50_50_ntd'])} -> {fmt_cell(r['cuped_mde_50_50_ntd'])} / {fmt_cell(r['cuped_mde_80_20_ntd'])}" for _, r in cp.iterrows())
    add_check("G22", "CUPED proxy table: 2 rows, variance reduction and adjusted MDE anchors", exp_s, act_s, cp_ok, "05_cuped_proxy.csv", "\n".join(cp_diffs), requirement="Power numbers match Phase-1 outputs")

    # ---------------------------------------------------------------- G23 break-even spend
    bei = read("05_break_even_incremental_spend.csv")
    m_p1_hr = float(q("SELECT ROUND(AVG(unused_headroom_ntd), 0) AS v FROM v_dashboard_accounts WHERE is_phase1_300k = 1")["v"].iloc[0])
    m_fa_hr = float(q("SELECT ROUND(AVG(unused_headroom_ntd), 0) AS v FROM v_dashboard_accounts WHERE is_priority_a = 1")["v"].iloc[0])
    bei_expected = [
        ("300K+", p1, 383019.0, 6.76, 862.0, 2585.0, 5171.0, 290.0, 1740.0, 5.0, m_p1_hr),
        ("full A", fa, 274539.0, 8.54, 618.0, 1853.0, 3706.0, 323.0, 1940.0, 7.9, m_fa_hr),
    ]
    bei_diffs = []
    for label, tgt, hr, dr, m90, d90, d180, be_m, be_180, be_act, mart_hr in bei_expected:
        r = bei[bei["target_group"] == tgt]
        if len(r) != 1:
            bei_diffs.append(f"{label}: expected 1 row, found {len(r)}")
            continue
        r = r.iloc[0]
        for colname, ev in (("avg_headroom_ntd", hr), ("default_rate_pct", dr), ("base_monthly_incremental_per_targeted_ntd", m90), ("base_90d_incremental_per_targeted_ntd", d90), ("base_180d_incremental_per_targeted_ntd", d180), ("break_even_monthly_incremental_per_targeted_ntd", be_m), ("break_even_180d_incremental_per_targeted_ntd", be_180), ("break_even_activation_pct_at_base_conversion", be_act)):
            if abs(float(r[colname]) - ev) > 0.05:
                bei_diffs.append(f"{label} {colname}: expected {fmt_cell(ev)}, actual {fmt_cell(r[colname])}")
        if abs(float(r["avg_headroom_ntd"]) - mart_hr) > 0.5:
            bei_diffs.append(f"{label}: avg headroom {fmt_cell(r['avg_headroom_ntd'])} != mart {fmt_cell(mart_hr)}")
        for h, colname in ((90, "base_90d_incremental_per_targeted_ntd"), (180, "base_180d_incremental_per_targeted_ntd")):
            pwr = pw_row(tgt, h, 0.5)
            if pwr is None or abs(float(r[colname]) - float(pwr["base_incremental_ntd"])) > 0.05:
                bei_diffs.append(f"{label}: {colname} differs from 05_power_mde 50/50 base spend")
    bei_ok = len(bei) == 2 and not bei_diffs
    exp_s = "300K+: avg headroom 383,019 (mart), base 90d 2,585 / 180d 5,171, break-even 290/month and 1,740 over 180d (5.0% activation); full A: 274,539, 1,853 / 3,706, 323/month, 1,940, 7.9%"
    act_s = "; ".join(f"{r['target_group'].replace('Priority A - ', '')}: avg headroom {fmt_cell(r['avg_headroom_ntd'])}, base 90d {fmt_cell(r['base_90d_incremental_per_targeted_ntd'])} / 180d {fmt_cell(r['base_180d_incremental_per_targeted_ntd'])}, break-even {fmt_cell(r['break_even_monthly_incremental_per_targeted_ntd'])}/month and {fmt_cell(r['break_even_180d_incremental_per_targeted_ntd'])} over 180d ({fmt_cell(r['break_even_activation_pct_at_base_conversion'])}% activation)" for _, r in bei.iterrows())
    add_check("G23", "Break-even incremental spend table: 2 rows; headroom tied to mart, base spend tied to power table", exp_s, act_s, bei_ok, "05_break_even_incremental_spend.csv", "\n".join(bei_diffs), requirement="Power numbers match Phase-1 outputs")

    # ---------------------------------------------------------------- G24 driver ranking join
    rk = read("04_09_priority_a_driver_ranking.csv").rename(columns={"p_value": "lr_p_value"})
    co = read("04_08_priority_a_driver_coefficients.csv").rename(columns={"p_value": "wald_p_value"})
    drv = rk.merge(co[["variable", "term", "odds_ratio", "ci_low", "ci_high", "wald_p_value", "direction"]], on="variable", how="left", validate="one_to_one")
    drv = drv[["rank", "driver", "variable", "lr_chi2", "df", "lr_p_value", "effect_summary", "term", "odds_ratio", "ci_low", "ci_high", "wald_p_value", "direction"]].sort_values("rank").reset_index(drop=True)
    drv_diffs: list[str] = []
    if len(drv) != 8 or len(rk) != 8 or len(co) != 8:
        drv_diffs.append(f"row counts: drv {len(drv)}, ranking {len(rk)}, coefficients {len(co)} (expected 8 each)")
    if int(drv["odds_ratio"].isna().sum()) > 0:
        drv_diffs.append("unmatched variables after join: " + ", ".join(drv.loc[drv["odds_ratio"].isna(), "variable"].tolist()))
    drv_diffs += compare_tables(rk[["rank", "driver", "variable", "lr_chi2", "df", "lr_p_value", "effect_summary"]], drv[["rank", "driver", "variable", "lr_chi2", "df", "lr_p_value", "effect_summary"]], ["variable"])
    drv_diffs += compare_tables(co[["term", "variable", "odds_ratio", "ci_low", "ci_high", "wald_p_value", "direction"]], drv[["term", "variable", "odds_ratio", "ci_low", "ci_high", "wald_p_value", "direction"]], ["variable"])
    for _, r in drv.iterrows():
        exp_txt = f"OR {float(r['odds_ratio']):.2f}"
        if str(r["effect_summary"]).strip() != exp_txt:
            drv_diffs.append(f"{r['variable']}: effect_summary {r['effect_summary']!r} vs odds ratio {exp_txt!r}")
    drv_ok = not drv_diffs
    exp_s = "8 rows; 8 variables; " + "; ".join(f"{r['variable'].split(' (')[0]}: OR {r['odds_ratio']:.2f}, chi2 {r['lr_chi2']:,.1f}" for _, r in drv.sort_values("rank").iterrows())
    act_s = "8 rows; 8 variables; " + "; ".join(f"{r['variable'].split(' (')[0]}: OR {fmt_cell(r['odds_ratio'])}, chi2 {fmt_cell(r['lr_chi2'])}" for _, r in drv.iterrows())
    add_check("G24", "Driver ranking extract: 04_09 ranking joined to 04_08 coefficients on variable (8 rows, all fields equal, OR label consistent)", exp_s, act_s, drv_ok, "04_09_priority_a_driver_ranking.csv + 04_08_priority_a_driver_coefficients.csv", "\n".join(drv_diffs), requirement="Drivers")
    if not drv_diffs:
        DETAIL_SECTIONS.append((
            "Separation-model drivers vs 04_09 / 04_08 (each cell: expected / actual)",
            md_pair_table(drv, drv, ["variable"], ["rank", "odds_ratio", "ci_low", "ci_high", "lr_chi2", "lr_p_value", "wald_p_value", "effect_summary"],
                          ["Variable (ranking label)", "Rank", "Odds ratio", "CI low", "CI high", "LR chi-square", "LR p-value", "Wald p-value", "Effect summary"]),
        ))

    # ================================================================ HARD GATE
    failed = [c for c in CHECKS if not c["ok"]]
    if failed:
        report = render_report("FAIL", CHECKS, [], [], GENERATED_AT)
        REPORT.write_text(report, encoding="utf-8")
        print(f"RECONCILIATION FAILED - {len(failed)} of {len(CHECKS)} gate checks failed. Build stopped; no CSV files were written.")
        for c in failed:
            print(f"  FAIL {c['id']} - {c['title']}")
            print(f"       expected: {c['expected']}")
            print(f"       actual:   {c['actual']}")
            for line in str(c["detail"]).splitlines():
                print(f"       {line}")
        print(f"Report: {REPORT}")
        con.close()
        return 1

    # ================================================================ STAGE, READ BACK, PUBLISH
    STAGE.mkdir(parents=True)
    for dst, src in COPIES:
        shutil.copyfile(OUT / src, STAGE / dst)
    mart.to_csv(STAGE / "accounts_mart.csv", index=False)
    drv.to_csv(STAGE / "driver_ranking.csv", index=False)

    all_exports = ["accounts_mart.csv", "driver_ranking.csv"] + [d for d, _ in COPIES]
    manifest: list[tuple] = [
        ("accounts_mart.csv", len(mart), "v_dashboard_accounts (DuckDB view on v_credit_base)", sha256_file(STAGE / "accounts_mart.csv")[:12]),
        ("driver_ranking.csv", len(drv), "04_09_priority_a_driver_ranking.csv + 04_08_priority_a_driver_coefficients.csv (joined on variable)", sha256_file(STAGE / "driver_ranking.csv")[:12]),
    ]
    copy_diffs = []
    for dst, src in COPIES:
        sh_src = sha256_file(OUT / src)
        sh_dst = sha256_file(STAGE / dst)
        if sh_src != sh_dst:
            copy_diffs.append(f"{dst}: sha256 {sh_dst[:12]} != {src} {sh_src[:12]}")
        manifest.append((dst, len(pd.read_csv(STAGE / dst)), src, sh_dst[:12]))
    EXPORT_CHECKS.append({
        "id": "E01",
        "title": "15 pure-copy exports are byte-identical to their source outputs (SHA-256)",
        "expected": "15/15 files identical (SHA-256) to outputs/*.csv",
        "actual": (f"{len(COPIES) - len(copy_diffs)}/{len(COPIES)} identical" + ("" if not copy_diffs else ": " + "; ".join(copy_diffs))),
        "ok": not copy_diffs,
        "source": "outputs/*.csv -> data_mart/*.csv",
        "detail": "\n".join(copy_diffs),
    })

    back = pd.read_csv(STAGE / "accounts_mart.csv")
    pg = read("03_04_priority_groups.csv").set_index("priority_group")
    a_row = pg.loc["A Clean low-util 1-10%, limit 150K+"]
    ov = read("02_01_portfolio_overview.csv").iloc[0]
    p1_row = read("04_06_sizing_inputs.csv").set_index("target_group").loc["1 Priority A - 300K+ phase 1"]
    e02_diffs = []
    if list(back.columns) != EXPECTED_MART_COLS:
        e02_diffs.append(f"column list differs from the expected {len(EXPECTED_MART_COLS)} columns")
    if len(back) != 30000 or back["customer_id"].nunique() != 30000:
        e02_diffs.append(f"rows {len(back)}, unique customer_id {back['customer_id'].nunique()} (expected 30,000 / 30,000)")
    b_dr = round(float(back["default_flag"].mean()) * 100, 2)
    if abs(b_dr - float(ov["default_rate_pct"])) > 1e-9:
        e02_diffs.append(f"default rate {fmt_cell(b_dr)} vs {ov['default_rate_pct']}")
    b_a = back[back["priority_group_code"] == "A"]
    if len(b_a) != int(a_row["accounts"]):
        e02_diffs.append(f"Priority A accounts {len(b_a)} vs {int(a_row['accounts'])}")
    b_a_dr = round(float(b_a["default_flag"].mean()) * 100, 1)
    if abs(b_a_dr - float(a_row["default_rate_pct"])) > 1e-9:
        e02_diffs.append(f"Priority A default rate {fmt_cell(b_a_dr)} vs {a_row['default_rate_pct']}")
    b_a_hr = float(b_a["unused_headroom_ntd"].sum())
    if abs(b_a_hr - float(a_row["unused_headroom_ntd"])) > 1.0:
        e02_diffs.append(f"Priority A unused headroom {fmt_cell(b_a_hr)} vs {fmt_cell(a_row['unused_headroom_ntd'])}")
    if int(back["is_phase1_300k"].sum()) != int(p1_row["accounts"]):
        e02_diffs.append(f"is_phase1_300k sum {int(back['is_phase1_300k'].sum())} vs {int(p1_row['accounts'])}")
    EXPORT_CHECKS.append({
        "id": "E02",
        "title": "accounts_mart.csv readback: row count, column list and aggregates against outputs",
        "expected": f"30,000 rows; {len(EXPECTED_MART_COLS)} columns; default rate {ov['default_rate_pct']}%; Priority A {int(a_row['accounts']):,} / {a_row['default_rate_pct']}% / headroom {fmt_cell(a_row['unused_headroom_ntd'])}; is_phase1_300k {int(p1_row['accounts']):,}",
        "actual": f"{len(back):,} rows; {len(back.columns)} columns; default rate {fmt_cell(b_dr)}%; Priority A {len(b_a):,} / {fmt_cell(b_a_dr)}% / headroom {fmt_cell(b_a_hr)}; is_phase1_300k {int(back['is_phase1_300k'].sum()):,}",
        "ok": not e02_diffs,
        "source": "data_mart_staging/accounts_mart.csv",
        "detail": "\n".join(e02_diffs),
    })

    dback = pd.read_csv(STAGE / "driver_ranking.csv")
    e03_diffs = compare_tables(
        drv[["rank", "driver", "variable", "odds_ratio", "lr_chi2", "lr_p_value", "wald_p_value", "direction"]],
        dback[["rank", "driver", "variable", "odds_ratio", "lr_chi2", "lr_p_value", "wald_p_value", "direction"]],
        ["variable"],
    )
    if len(dback) != 8:
        e03_diffs.append(f"row count {len(dback)} vs 8")
    EXPORT_CHECKS.append({
        "id": "E03",
        "title": "driver_ranking.csv readback: 8 rows, same values as the verified staged frame",
        "expected": "8 rows; all values equal to the verified join of 04_09 and 04_08",
        "actual": f"{len(dback)} rows; " + ("all values equal" if not e03_diffs else f"{len(e03_diffs)} difference(s)"),
        "ok": not e03_diffs,
        "source": "data_mart_staging/driver_ranking.csv",
        "detail": "\n".join(e03_diffs),
    })

    failed_export = [c for c in EXPORT_CHECKS if not c["ok"]]
    if failed_export:
        shutil.rmtree(STAGE)
        report = render_report("FAIL", CHECKS, EXPORT_CHECKS, [], GENERATED_AT)
        REPORT.write_text(report, encoding="utf-8")
        print(f"EXPORT VERIFICATION FAILED - {len(failed_export)} export check(s) failed. Staged files removed; data_mart was not modified.")
        for c in failed_export:
            print(f"  FAIL {c['id']} - {c['title']}\n       expected: {c['expected']}\n       actual:   {c['actual']}")
            for line in str(c["detail"]).splitlines():
                print(f"       {line}")
        print(f"Report: {REPORT}")
        con.close()
        return 1

    DATA.mkdir(parents=True, exist_ok=True)
    for name in all_exports:
        os.replace(STAGE / name, DATA / name)
    for stale in DATA.glob("*.csv"):
        if stale.name not in set(all_exports):
            stale.unlink()
    try:
        STAGE.rmdir()
    except OSError:
        pass

    report = render_report("PASS", CHECKS, EXPORT_CHECKS, manifest, GENERATED_AT)
    REPORT.write_text(report, encoding="utf-8")
    print(f"RECONCILIATION PASSED - {len(CHECKS)}/{len(CHECKS)} gate checks and {len(EXPORT_CHECKS)}/{len(EXPORT_CHECKS)} export readback checks passed.")
    print(f"Published {len(all_exports)} CSVs to {DATA}:")
    for name, rows, src, sh in manifest:
        print(f"  {name:<36} {rows:>7,} rows  sha256 {sh}  <- {src}")
    print(f"Report: {REPORT}")
    con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
