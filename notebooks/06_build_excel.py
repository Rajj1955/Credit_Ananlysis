"""Step 4b: build the Excel one-pager workbook (dashboard + supporting tabs)."""
from pathlib import Path

import numpy as np
import pandas as pd
from PIL import Image as PILImage
from openpyxl import Workbook
from openpyxl.drawing.image import Image as XLImage
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs"
CHARTS = ROOT / "charts"
XLSX = OUT / "step4_excel_one_pager.xlsx"

NAVY = "14213D"
TEAL = "2A9D8F"
TEAL_LIGHT = "E6F4F1"
CORAL = "E76F51"
GOLD = "E9C46A"
SLATE = "6C757D"
LIGHT = "F4F6F8"
WHITE = "FFFFFF"
BORDER_GREY = "D0D5DD"
RED_LIGHT = "FDECEA"

TITLE_FONT = Font(name="Segoe UI", size=18, bold=True, color=NAVY)
SUBTITLE_FONT = Font(name="Segoe UI", size=10, color=SLATE)
SECTION_FONT = Font(name="Segoe UI", size=11, bold=True, color=NAVY)
TABLE_TITLE_FONT = Font(name="Segoe UI", size=11, bold=True, color=NAVY)
HEADER_FONT = Font(name="Segoe UI", size=9, bold=True, color=WHITE)
BODY_FONT = Font(name="Segoe UI", size=9, color=NAVY)
BODY_SMALL_FONT = Font(name="Segoe UI", size=8.5, color=NAVY)
NOTE_FONT = Font(name="Segoe UI", size=8, italic=True, color=SLATE)

THIN = Side(style="thin", color=BORDER_GREY)
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)


def fill_range(ws, cell_range, color=None, border=None):
    cells = ws[cell_range]
    if not isinstance(cells, tuple):
        cells = ((cells,),)
    elif cells and not isinstance(cells[0], tuple):
        cells = (cells,)
    for row in cells:
        for cell in row:
            if color:
                cell.fill = PatternFill("solid", fgColor=color)
            if border:
                cell.border = border


def style_cell(cell, value=None, font=BODY_FONT, fill=None, alignment=None, border=None, number_format=None):
    if value is not None:
        cell.value = value
    cell.font = font
    if fill:
        cell.fill = PatternFill("solid", fgColor=fill)
    if alignment:
        cell.alignment = alignment
    if border:
        cell.border = border
    if number_format:
        cell.number_format = number_format


def merged_block(ws, cell_range, value, font=BODY_FONT, fill=None, alignment=None, border=None):
    if fill or border:
        fill_range(ws, cell_range, color=fill, border=border)
    ws.merge_cells(cell_range)
    first = cell_range.split(":")[0]
    style_cell(ws[first], value=value, font=font, fill=fill, alignment=alignment, border=border)


def write_df(ws, df: pd.DataFrame, start_row: int, start_col: int = 2, title: str | None = None,
             max_width: int = 44, wrap_cols: set[str] | None = None, note: str | None = None):
    """Write a formatted pandas table starting at start_row/start_col; return next free row."""
    row = start_row
    if title:
        c = ws.cell(row=row, column=start_col, value=title)
        c.font = TABLE_TITLE_FONT
        row += 1
    header_row = row
    wrap_cols = wrap_cols or set()
    for j, col in enumerate(df.columns):
        col_idx = start_col + j
        cell = ws.cell(row=header_row, column=col_idx, value=str(col))
        cell.font = HEADER_FONT
        cell.fill = PatternFill("solid", fgColor=NAVY)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = BORDER
        width = max(len(str(col)), *(len(f"{v}") for v in df[col].head(50))) + 2
        ws.column_dimensions[get_column_letter(col_idx)].width = min(max(width, 11), max_width)
    ws.row_dimensions[header_row].height = 30

    for i, (_, record) in enumerate(df.iterrows()):
        row_idx = header_row + 1 + i
        for j, col in enumerate(df.columns):
            col_idx = start_col + j
            value = record[col]
            if pd.isna(value):
                value = ""
            elif isinstance(value, (np.integer,)):
                value = int(value)
            elif isinstance(value, (np.floating,)):
                value = float(value)
            cell = ws.cell(row=row_idx, column=col_idx, value=value)
            cell.font = BODY_FONT
            cell.border = BORDER
            cell.fill = PatternFill("solid", fgColor=LIGHT if i % 2 == 0 else WHITE)
            align_center = isinstance(value, (int, float)) or str(col) in ("rank", "df", "scenario", "target_group", "priority_group")
            cell.alignment = Alignment(
                horizontal="center" if align_center else "left",
                vertical="top",
                wrap_text=str(col) in wrap_cols,
            )
            cname = str(col).lower()
            if isinstance(value, float):
                if "p_value" in cname:
                    cell.number_format = "0.00E+00"
                elif any(k in cname for k in ["auc", "r2", "odds_ratio", "ci_low", "ci_high"]):
                    cell.number_format = "0.000"
                elif "pct" in cname or "share" in cname:
                    cell.number_format = "0.0"
                elif "lr_chi2" in cname:
                    cell.number_format = "#,##0.0"
                elif any(k in cname for k in ["ntd", "limit", "headroom", "bill", "accounts", "responders", "spend", "revenue", "loss", "cost", "net", "swing"]):
                    cell.number_format = "#,##0"
                else:
                    cell.number_format = "#,##0.0"
            elif isinstance(value, int):
                cell.number_format = "#,##0"
        row_idx_end = row_idx
    row_idx_end = header_row + len(df)
    if note:
        note_cell = ws.cell(row=row_idx_end + 1, column=start_col, value=note)
        note_cell.font = NOTE_FONT
        note_cell.alignment = Alignment(wrap_text=False)
        return row_idx_end + 3
    return row_idx_end + 2


def add_table_note(ws, row, text, start_col=2):
    c = ws.cell(row=row, column=start_col, value=text)
    c.font = NOTE_FONT
    return row + 2


def style_sheet_title(ws, title, subtitle=None):
    ws.sheet_view.showGridLines = False
    ws["B2"] = title
    ws["B2"].font = TITLE_FONT
    if subtitle:
        ws["B3"] = subtitle
        ws["B3"].font = SUBTITLE_FONT


def add_image(ws, path: Path, anchor: str, width_px: int = 500):
    img = XLImage(str(path))
    with PILImage.open(path) as pil:
        w, h = pil.size
    img.width = width_px
    img.height = int(round(width_px * h / w))
    ws.add_image(img, anchor)
    return img


# ---------------------------------------------------------------------------
# Load outputs
# ---------------------------------------------------------------------------
portfolio = pd.read_csv(OUT / "02_01_portfolio_overview.csv")
activity = pd.read_csv(OUT / "02_02_activity_status.csv")
util_bands = pd.read_csv(OUT / "02_03_utilization_bands.csv")
limit_bands = pd.read_csv(OUT / "02_04_limit_bands.csv")
clean_stressed = pd.read_csv(OUT / "03_02_clean_vs_stressed_by_utilization.csv")
all_matrix = pd.read_csv(OUT / "03_03_limit_utilization_matrix.csv")
priority_groups = pd.read_csv(OUT / "03_04_priority_groups.csv")
clean_matrix = pd.read_csv(OUT / "step4_clean_limit_util_matrix.csv")
sizing_inputs = pd.read_csv(OUT / "04_06_sizing_inputs.csv")
models_summary = pd.read_csv(OUT / "04_07_models_summary.csv")
p_a_coef = pd.read_csv(OUT / "04_08_priority_a_driver_coefficients.csv")
p_a_rank = pd.read_csv(OUT / "04_09_priority_a_driver_ranking.csv")
def_coef = pd.read_csv(OUT / "04_10_priority_a_default_coefficients.csv")
def_rank = pd.read_csv(OUT / "04_11_priority_a_default_ranking.csv")
scenarios = pd.read_csv(OUT / "04_12_opportunity_scenarios.csv")
grid = pd.read_csv(OUT / "04_13_sensitivity_grid_priority_a.csv")
one_way = pd.read_csv(OUT / "04_14_one_way_sensitivity.csv")
break_even = pd.read_csv(OUT / "04_15_break_even.csv")
risk_bins = pd.read_csv(OUT / "04_03_priority_a_risk_bins.csv")
risk_grid = pd.read_csv(OUT / "04_05_priority_a_limit_x_util_risk.csv")

# Sensitivity summary
sens_summary = pd.DataFrame([{
    "Metric": "Grid scenarios (Priority A full)",
    "Value": len(grid),
    "Read": "3 activation x 5 conversion x 3 yield x 3 LGD x 3 cost levels",
}, {
    "Metric": "Share of scenarios net-positive",
    "Value": f"{grid['profitable'].mean()*100:.1f}%",
    "Read": "Assumption grid, not a probability distribution",
}, {
    "Metric": "Median net contribution",
    "Value": f"NT${grid['net_contribution_ntd'].median():,.0f}",
    "Read": "6-month illustrative net",
}, {
    "Metric": "5th-95th percentile",
    "Value": f"NT${grid['net_contribution_ntd'].quantile(0.05):,.0f} to NT${grid['net_contribution_ntd'].quantile(0.95):,.0f}",
    "Read": "Spread across grid",
}, {
    "Metric": "Full grid range",
    "Value": f"NT${grid['net_contribution_ntd'].min():,.0f} to NT${grid['net_contribution_ntd'].max():,.0f}",
    "Read": "Downside to Upside",
}])
sens_summary.to_csv(OUT / "step4_sensitivity_summary.csv", index=False)

# ---------------------------------------------------------------------------
# Workbook
# ---------------------------------------------------------------------------
wb = Workbook()
ws = wb.active
ws.title = "Dashboard"
ws.sheet_properties.tabColor = NAVY

# Page/layout for dashboard
ws.sheet_view.showGridLines = False
ws.page_setup.orientation = "landscape"
ws.page_setup.paperSize = ws.PAPERSIZE_LETTER
ws.page_setup.fitToWidth = 1
ws.page_setup.fitToHeight = 1
ws.sheet_properties.pageSetUpPr.fitToPage = True
ws.page_margins.left = 0.25
ws.page_margins.right = 0.25
ws.page_margins.top = 0.3
ws.page_margins.bottom = 0.3
ws.print_area = "B1:K49"

ws.column_dimensions["A"].width = 2
for col in "BCDEFGHIJK":
    ws.column_dimensions[col].width = 13
ws.column_dimensions["L"].width = 2
ws.row_dimensions[1].height = 5
ws.row_dimensions[2].height = 24
ws.row_dimensions[3].height = 14

merged_block(
    ws, "B2:K2",
    "Why approved users aren't spending — and who is safe to activate?",
    font=TITLE_FONT, alignment=Alignment(vertical="center"),
)
merged_block(
    ws, "B3:K3",
    "Illustrative analysis on the UCI Taiwan credit-card proxy | NT$ 2005 | public proxy, not company data",
    font=SUBTITLE_FONT, alignment=Alignment(vertical="center"),
)

# KPI cards (5 cards across 10 columns)
kpis = [
    ("PRIORITY A ACCOUNTS", "3,818", "12.7% of portfolio", "B", "C"),
    ("DEFAULT RATE", "8.5%", "vs 22.1% portfolio", "D", "E"),
    ("AVG UTILIZATION", "4.0%", "avg limit NT$286K", "F", "G"),
    ("300K+ PHASE 1", "1,538", "6.8% default | 40% of A", "H", "I"),
    ("BASE NET / 6M", "+NT$86.9K", "range -190.8K to +809.1K", "J", "K"),
]
for i, (label, value, note, c1, c2) in enumerate(kpis):
    rng_label = f"{c1}5:{c2}5"
    rng_value = f"{c1}6:{c2}7"
    rng_note = f"{c1}8:{c2}8"
    merged_block(ws, rng_label, label, font=Font(name="Segoe UI", size=8, bold=True, color=WHITE),
                 fill=NAVY, alignment=Alignment(horizontal="center", vertical="center"))
    merged_block(ws, rng_value, value, font=Font(name="Segoe UI", size=18, bold=True, color=NAVY),
                 fill=LIGHT, alignment=Alignment(horizontal="center", vertical="center"))
    merged_block(ws, rng_note, note, font=Font(name="Segoe UI", size=7.5, color=SLATE),
                 fill=LIGHT, alignment=Alignment(horizontal="center", vertical="center"))

ws.row_dimensions[5].height = 16
ws.row_dimensions[6].height = 22
ws.row_dimensions[7].height = 20
ws.row_dimensions[8].height = 12

# Recommendation box
rec_text = (
    "RECOMMENDATION  |  Start with the 300K+ subset (1,538 accounts, 6.8% default, avg headroom NT$383K). "
    "Run a low-cost, randomized 50/50 holdout pilot; exclude stressed, dormant and ~0%-utilization review groups. "
    "Phase 1 is a directional learning pilot (see Step 5 power check); scale only if incremental spend clears the "
    "pre-registered threshold and credit guardrails stay stable. Dormant accounts are small and risky; the activation "
    "pool is low-utilization, clean, active users."
)
merged_block(
    ws, "B10:K12", rec_text,
    font=Font(name="Segoe UI", size=8.8, bold=False, color=NAVY),
    fill=TEAL_LIGHT,
    alignment=Alignment(wrap_text=True, vertical="center", horizontal="left"),
    border=BORDER,
)
ws.row_dimensions[10].height = 18
ws.row_dimensions[11].height = 18
ws.row_dimensions[12].height = 18

# Section labels
for rng, text in [("B14:F14", "WHERE THE SAFE POCKET IS"), ("G14:K14", "WHAT THE OPPORTUNITY COULD BE"),
                  ("B30:F30", "WHY PRIORITY A? BEHAVIOUR + LIMIT"), ("G30:K30", "WHAT MOVES THE BASE CASE?")]:
    merged_block(ws, rng, text, font=Font(name="Segoe UI", size=8.5, bold=True, color=TEAL),
                 alignment=Alignment(vertical="center"))
for r in list(range(15, 30)) + list(range(31, 46)):
    ws.row_dimensions[r].height = 11
for r in [14, 30]:
    ws.row_dimensions[r].height = 14
for r in [9, 13, 46]:
    ws.row_dimensions[r].height = 6

# Charts: 2 x 2
add_image(ws, CHARTS / "02_clean_limit_util_heatmap.png", "B15", width_px=470)
add_image(ws, CHARTS / "05_scenario_sizing.png", "G15", width_px=470)
add_image(ws, CHARTS / "03_driver_ranking.png", "B31", width_px=470)
add_image(ws, CHARTS / "06_one_way_sensitivity.png", "G31", width_px=470)

footnote = (
    "Read me: all amounts are nominal NT$ (2005 proxy), 6-month horizon, illustrative and not a forecast. "
    "Clean = no positive repayment status across PAY_0..PAY_6. Priority A = clean, non-dormant, 1–10% utilization, limit ≥ NT$150K. "
    "Unused headroom = limit minus average bill; it is not revenue. Source: UCI Default of Credit Card Clients (Taiwan, 2005), CC BY 4.0, DOI 10.24432/C55S3H; analysis outputs in this workbook."
)
merged_block(ws, "B47:K49", footnote, font=NOTE_FONT, fill=LIGHT,
             alignment=Alignment(wrap_text=True, vertical="top"), border=BORDER)
for r in [47, 48, 49]:
    ws.row_dimensions[r].height = 11

# ---------------------------------------------------------------------------
# Read Me
# ---------------------------------------------------------------------------
ws = wb.create_sheet("Read Me")
ws.sheet_properties.tabColor = SLATE
style_sheet_title(ws, "Read Me — how to use this workbook",
                  "One-page dashboard + supporting tabs | BA portfolio case | public proxy data")
ws.column_dimensions["A"].width = 2
ws.column_dimensions["B"].width = 26
ws.column_dimensions["C"].width = 110

readme_rows = [
    ("Purpose", "Answer two questions for a consumer card/credit-line business: why approved users are not spending, and which dormant/low-utilization users are safe to activate — with explicit guardrails and measurement."),
    ("Data", "UCI Default of Credit Card Clients (Taiwan, 2005; 30,000 approved cardholders; 6 months of bills, payments, repayment status and next-month default). Public proxy; not company or Indian data."),
    ("Source / licence", "UCI Machine Learning Repository, DOI 10.24432/C55S3H, CC BY 4.0. Exact downloaded file SHA256: 56c885f84457f6680f8438f02bfcdac9579323d8a94465ee5f26e32baa727602."),
    ("Units", "Nominal 2005 Taiwanese dollars (NT$). No INR conversion or internal benchmark implied. Statement bill amount is not transaction spend."),
    ("Dashboard", "One-page summary: KPI cards, recommendation, limit × utilization heatmap, scenario sizing, driver ranking, one-way sensitivity."),
    ("Summary", "Decision-first summary, recommendation shape, target segments, guardrails and measurement principles."),
    ("Baseline", "Portfolio overview, activity status, utilization bands, limit bands, clean vs stressed utilization groups and priority groups."),
    ("Segments", "Clean, non-dormant limit × utilization default matrix (used in the heatmap) and all-account matrix."),
    ("Drivers", "Model 1 (Priority A separation vs other clean high-limit accounts): model summary, driver ranking, odds ratios. Model 2 (default inside Priority A): ranking and odds ratios."),
    ("Risk", "Observed risk grid and risk bins inside Priority A."),
    ("Sizing", "Sizing inputs, scenario assumptions, scenario outputs and break-even thresholds."),
    ("Sensitivity", "One-way sensitivity around Base, sensitivity grid summary and the full 405-row grid."),
    ("Key caveats", "Observational, not causal. 2005 Taiwan proxy. No revenue, margin, channel, merchant, issuance, LGD or campaign-cost fields. Yield, conversion, activation, LGD and cost are illustrative assumptions. Dormant PAY_0=-2 anomaly unresolved and excluded from activation candidates."),
    ("Reproduce", "From the project root: python notebooks/04_drivers_and_sizing.py; python notebooks/05_build_charts.py; python notebooks/06_build_excel.py"),
]
row = 5
for k, v in readme_rows:
    ws.cell(row=row, column=2, value=k).font = Font(name="Segoe UI", size=9, bold=True, color=NAVY)
    c = ws.cell(row=row, column=3, value=v)
    c.font = BODY_FONT
    c.alignment = Alignment(wrap_text=True, vertical="top")
    ws.row_dimensions[row].height = 30 if len(v) < 180 else 42
    row += 1
ws.freeze_panes = "B5"

# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------
ws = wb.create_sheet("Summary")
ws.sheet_properties.tabColor = TEAL
style_sheet_title(ws, "Decision-first summary", "What the analysis says, what to do, and how it will be measured")
ws.column_dimensions["A"].width = 2
for col in "BCDEFGH":
    ws.column_dimensions[col].width = 16

summary_blocks = [
    ("BUSINESS QUESTION", "Why are approved credit-card/credit-line users not spending — and which dormant/low-utilization users are safe to activate?"),
    ("DECISION SUPPORTED", "For the next quarter, which 2-3 segments should product/growth target, with what lever hypotheses and credit guardrails — and how will success be measured?"),
    ("HEADLINE", "The real opportunity is low utilization among clean, active users — not true zero-bill dormant accounts (966 accounts, 3.2%, 35.9% default). Priority A (clean, 1–10% utilization, limit ≥ NT$150K): 3,818 accounts, 8.5% default, 4.0% avg utilization, NT$286K avg limit."),
    ("DRIVER INSIGHT", "Priority A is a limit + concurrent payment-behaviour pocket, not a demographic story. Revolving months dominate separation (OR 0.64/month), then positive-bill months (OR 1.45); age/sex are modest, education/marriage weak. Descriptive, not causal."),
    ("RISK INSIGHT", "Risk ranking inside Priority A is weak (default model CV AUC 0.559). Observed risk cells range 6.0%–11.0%; 300K+, 3–10% utilization is lowest risk. Use simple tiers and guardrails, not a score."),
    ("SIZING INSIGHT", "Illustrative 6-month net contribution, Priority A full: Downside -NT$190.8K, Base +NT$86.9K, Upside +NT$809.1K. 300K+ phase 1 Base +NT$75.8K (NT$49 per targeted account). 64.9% of 405 assumption combinations positive. Unused headroom NT$1.05B is not revenue."),
    ("RECOMMENDATION", "Start with the 300K+ subset (1,538 accounts, 6.8% default, avg unused headroom NT$383K); keep 150K–300K for later/low-cost expansion. Exclude stressed, dormant and ~0%-utilization review groups. Test with a low-cost owned channel and a randomized 50/50 holdout; phase 1 is a directional learning pilot (Step 5 power check: 180-day MDE ~NT$9.3K vs Base ~NT$5.2K per targeted account). Scale only on pre-registered spend uplift and stable credit guardrails."),
    ("BIGGEST CAVEAT", "All sizing inputs (activation, headroom conversion, revenue yield, LGD, campaign cost) are assumptions, not observed data. The proxy is 2005 Taiwan. The data supports a measured experiment, not a rollout or causal claim."),
]
row = 5
for label, text in summary_blocks:
    merged_block(ws, f"B{row}:B{row+1}", label, font=Font(name="Segoe UI", size=8.5, bold=True, color=WHITE),
                 fill=NAVY, alignment=Alignment(horizontal="center", vertical="center", wrap_text=True), border=BORDER)
    merged_block(ws, f"C{row}:H{row+1}", text, font=BODY_FONT, fill=LIGHT,
                 alignment=Alignment(wrap_text=True, vertical="center"), border=BORDER)
    ws.row_dimensions[row].height = 22
    ws.row_dimensions[row + 1].height = 22
    row += 3

# Recommendation shape table
rec_shape = pd.DataFrame([
    ("A 300K+ (phase 1)", "1,538", "6.8%", "Primary test pocket", "Low-cost pilot with holdout; scale only on evidence"),
    ("A 150K–300K", "2,280", "9.7%", "Later / low-cost expansion", "Avoid 1–5% utilization cells (10.5–11.0% default) for expensive outreach"),
    ("B <150K low-util", "1,174", "14.2%", "Not priority", "Higher risk; only with tighter guardrails or low cost"),
    ("R clean ~0% util", "2,441", "17.1%", "Review", "Investigate why near-zero; not safe to activate"),
    ("X1/X2 dormant", "966", "35.9%", "Exclude / risk review", "Small, risky; X1 PAY_0=-2 anomaly unresolved"),
    ("X3 stressed", "9,464", "43.0%", "Exclude", "Any positive repayment status; collections / risk review"),
    ("C/D already using", "12,137", "10.5%", "Growth / limit management", "Not activation; already active"),
], columns=["Segment", "Accounts", "Default rate", "Role", "Action"])
write_df(ws, rec_shape, row + 1, 2, title="Recommendation shape", max_width=44, wrap_cols={"Action", "Role"})
add_table_note(ws, row + 1 + len(rec_shape) + 3, "Counts are from Step 2 outputs; X1/X2 split: 361 + 605 = 966. Default rate for dormant combined is 35.9%; X1 32.7%, X2 37.9%.", 2)
ws.freeze_panes = "A5"

# ---------------------------------------------------------------------------
# Baseline
# ---------------------------------------------------------------------------
ws = wb.create_sheet("Baseline")
ws.sheet_properties.tabColor = TEAL
style_sheet_title(ws, "Baseline and segments", "Portfolio, activity, utilization and priority groups | NT$ 2005 proxy")
row = 5
row = write_df(ws, activity, row, 2, title="Activity status (6-month window)", max_width=34,
               note="Dormant = no positive bill in 6 months; default_flag is next-month default. Source: 02_02.")
row = write_df(ws, priority_groups, row, 2, title="Priority groups", max_width=38,
               note="Unused headroom = LIMIT_BAL × (1 − avg_utilization); illustrative capacity, not revenue. Source: 03_04.")
row = write_df(ws, sizing_inputs, row, 2, title="Priority A sizing inputs", max_width=28,
               note="Source: 04_06. All currency NT$.")
row = write_df(ws, clean_stressed, row, 2, title="Clean vs stressed by utilization group", max_width=30,
               note="Clean = no positive PAY_x across 6 months; stressed = any positive PAY_x. Source: 03_02.")
row = write_df(ws, util_bands, row, 2, title="Utilization bands (all accounts)", max_width=22)
row = write_df(ws, limit_bands, row, 2, title="Limit bands (all accounts)", max_width=22,
               note="Source: 02_03 and 02_04.")
ws.freeze_panes = "A5"

# ---------------------------------------------------------------------------
# Segments
# ---------------------------------------------------------------------------
ws = wb.create_sheet("Segments")
ws.sheet_properties.tabColor = "8AB17D"
style_sheet_title(ws, "Limit × utilization matrices", "Default rate and account counts; clean matrix drives the heatmap")
row = 5
row = write_df(ws, clean_matrix, row, 2, title="Clean, non-dormant accounts", max_width=26,
               note="Priority A = outlined cells in chart: limit ≥ NT$150K and utilization 1–10%. Source: step4_clean_limit_util_matrix.csv.")
row = write_df(ws, all_matrix, row, 2, title="All accounts (heatmap source in Step 2)", max_width=26,
               note="Includes stressed and dormant accounts. Source: 03_03.")
ws.freeze_panes = "A5"

# ---------------------------------------------------------------------------
# Drivers
# ---------------------------------------------------------------------------
ws = wb.create_sheet("Drivers")
ws.sheet_properties.tabColor = GOLD
style_sheet_title(ws, "Driver models", "Descriptive logistic regressions — not causal, not a production score")
row = 5
row = write_df(ws, models_summary, row, 2, title="Model summary", max_width=36,
               note="Model 1: Priority A vs other clean, non-dormant accounts with limit ≥ NT$150K. Model 2: default_flag within Priority A. Source: 04_07.")
row = write_df(ws, p_a_rank, row, 2, title="Model 1 — driver ranking (drop-one LR test)", max_width=30,
               note="Higher LR χ² = stronger separation. OR in effect summary. Source: 04_09.")
row = write_df(ws, p_a_coef, row, 2, title="Model 1 — odds ratios", max_width=36,
               note="Outcome = Priority A; comparison pool = clean, non-dormant, limit ≥ NT$150K. Descriptive only. Source: 04_08.")
row = write_df(ws, def_rank, row, 2, title="Model 2 — default within Priority A: driver ranking", max_width=30,
               note="Weak model (CV AUC 0.559). Do not use as a risk score; use observed risk grid. Source: 04_11.")
row = write_df(ws, def_coef, row, 2, title="Model 2 — odds ratios", max_width=36,
               note="Outcome = observed next-month default_flag. Source: 04_10.")
ws.freeze_panes = "A5"

# ---------------------------------------------------------------------------
# Risk
# ---------------------------------------------------------------------------
ws = wb.create_sheet("Risk")
ws.sheet_properties.tabColor = CORAL
style_sheet_title(ws, "Risk inside Priority A", "Observed default rates by limit and utilization; risk bins are descriptive")
row = 5
row = write_df(ws, risk_grid, row, 2, title="Priority A risk grid", max_width=26,
               note="Default rate is observed next-month default_flag. Cells with small n are noisy. Source: 04_05.")
row = write_df(ws, risk_bins, row, 2, title="Priority A risk bins", max_width=30,
               note="Small cells: education other/unknown (72), marriage other/unknown (24), age 50+ (262). Do not build rules on them. Source: 04_03.")
ws.freeze_panes = "A5"

# ---------------------------------------------------------------------------
# Sizing
# ---------------------------------------------------------------------------
ws = wb.create_sheet("Sizing")
ws.sheet_properties.tabColor = "457B9D"
style_sheet_title(ws, "Illustrative opportunity sizing", "NT$ 2005 proxy; six-month horizon; assumptions are not observed data")

assumptions = pd.DataFrame([
    ("Activation rate (% of targeted accounts)", "10%", "15%", "20%", "Share of targeted accounts with incremental spend; not a benchmark."),
    ("Headroom conversion (monthly % of unused headroom)", "0.5%", "1.5%", "2.5%", "Base = NT$4,118/month per responder for full A, ~+35% vs current NT$11,634 bill; assumes incremental spend, no cannibalization."),
    ("Revenue yield on incremental spend (before credit loss)", "1.0%", "2.0%", "3.0%", "Assumed net revenue yield after rewards/servicing/funding; no revenue or margin fields in data."),
    ("Loss given default (LGD)", "70%", "50%", "30%", "Illustrative; no LGD or EAD data in UCI file."),
    ("Campaign cost per targeted account", "NT$50", "NT$25", "NT$0", "Applied to all targeted accounts; illustrative low-cost owned-channel cost, not an internal benchmark."),
    ("Horizon (months)", "6", "6", "6", "Matches observation window and quarter-plus test."),
    ("Default rate (observed next-month flag, used as horizon proxy)", "8.54% / 6.76%", "8.54% / 6.76%", "8.54% / 6.76%", "Priority A full / 300K+ phase 1. Used once, not multiplied by 6; not a campaign-induced default estimate."),
], columns=["Assumption", "Downside", "Base", "Upside", "Note"])

row = 5
row = write_df(ws, assumptions, row, 2, title="Scenario assumptions", max_width=52,
               wrap_cols={"Note", "Assumption"},
               note="All values are planning assumptions unless marked observed. Source: Step 3 sizing model.")
row = write_df(ws, scenarios, row, 2, title="Scenario results", max_width=28,
               note="Formula: responders = accounts × activation; monthly spend = responders × headroom × conversion; revenue = monthly spend × 6 × yield; loss proxy = monthly spend × default rate × LGD; cost = accounts × cost/targeted; net = revenue − loss − cost. Source: 04_12.")

be = break_even[["assumption", "unit", "base_value_display", "break_even_display", "must_be", "base_is_safe"]].copy()
be.columns = ["Assumption", "Unit", "Base", "Break-even", "Must be", "Base is safe"]
row = write_df(ws, be, row, 2, title="Break-even around Base (one assumption varied at a time)", max_width=38,
               note="Base is individually safe on each lever, but the Downside scenario moves several levers at once. Source: 04_15.")
ws.freeze_panes = "A5"

# ---------------------------------------------------------------------------
# Sensitivity
# ---------------------------------------------------------------------------
ws = wb.create_sheet("Sensitivity")
ws.sheet_properties.tabColor = "8E7DBE"
style_sheet_title(ws, "Sensitivity", "One-way sensitivity around Base + full grid summary")
row = 5
row = write_df(ws, sens_summary, row, 2, title="Sensitivity grid summary (Priority A full)", max_width=42,
               note="405 combinations: activation 10/15/20%, conversion 0.5/1.0/1.5/2.0/2.5%, yield 1/2/3%, LGD 30/50/70%, cost 0/25/50. Source: 04_13.")
ow = one_way.copy()
ow["low_value"] = ow["low_value"].map(lambda x: f"{x:.3f}".rstrip("0").rstrip("."))
ow["base_value"] = ow["base_value"].map(lambda x: f"{x:.3f}".rstrip("0").rstrip("."))
ow["high_value"] = ow["high_value"].map(lambda x: f"{x:.3f}".rstrip("0").rstrip("."))
ow = ow[["rank", "assumption", "unit", "low_value", "base_value", "high_value", "net_at_low_value_ntd", "net_at_base_value_ntd", "net_at_high_value_ntd", "swing_ntd"]]
ow.columns = ["Rank", "Assumption", "Unit", "Low value", "Base value", "High value", "Net at low (NT$)", "Net at Base (NT$)", "Net at high (NT$)", "Swing (NT$)"]
row = write_df(ws, ow, row, 2, title="One-way sensitivity around Base (Priority A full)", max_width=44,
               wrap_cols={"Assumption"},
               note="Each row varies one assumption between low and high while holding the others at Base. Source: 04_14.")
ws.freeze_panes = "A5"

# Full grid sheet
ws = wb.create_sheet("Sensitivity Grid")
ws.sheet_properties.tabColor = "C9B8E8"
style_sheet_title(ws, "Full sensitivity grid — Priority A full", "405 combinations of assumptions; net contribution in NT$ for 6 months")
write_df(ws, grid, 5, 2, title=None, max_width=22,
         note="Assumption grid, not a probability distribution. Source: 04_13.")
ws.freeze_panes = "B5"

# Workbook metadata / active sheet
wb.properties.title = "Why approved users aren't spending — and who is safe to activate?"
wb.properties.subject = "BA portfolio case — UCI Taiwan credit-card proxy (2005)"
wb.properties.creator = "Rishi Raj"
wb.properties.description = "Step 4 Excel one-pager and supporting tabs. Public UCI proxy data; illustrative NT$ assumptions."
wb.active = 0
wb.save(XLSX)
print("Wrote:", XLSX)
print("Sheets:", wb.sheetnames)
