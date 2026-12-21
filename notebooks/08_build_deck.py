"""Step 5b: build the 8-slide decision deck (with speaker notes).

Outputs: outputs/interview_presentation.pptx and outputs/step5_decision_deck.pptx (same deck)
Requires: charts 01, 07, 08, 09 built by notebooks/05_build_charts.py.

Design notes
------------
- 16:9, 13.333 x 7.5 in.
- Navy / teal / coral palette matching the charts and Excel one-pager.
- Every slide states what is proxy, descriptive or assumed; no internal or insider claims.
"""
from pathlib import Path

from PIL import Image as PILImage
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs"
CHARTS = ROOT / "charts"
DECK = OUT / "interview_presentation.pptx"
DECK_COMPAT = OUT / "step5_decision_deck.pptx"

# Palette
NAVY = RGBColor(0x14, 0x21, 0x3D)
NAVY_2 = RGBColor(0x1F, 0x31, 0x58)
TEAL = RGBColor(0x2A, 0x9D, 0x8F)
TEAL_DARK = RGBColor(0x1F, 0x7A, 0x70)
TEAL_LIGHT = RGBColor(0xE6, 0xF4, 0xF1)
GOLD = RGBColor(0xE9, 0xC4, 0x6A)
GOLD_LIGHT = RGBColor(0xFC, 0xEF, 0xC7)
CORAL = RGBColor(0xE7, 0x6F, 0x51)
CORAL_LIGHT = RGBColor(0xFA, 0xDD, 0xD4)
SLATE = RGBColor(0x6C, 0x75, 0x7D)
LIGHT = RGBColor(0xF4, 0xF6, 0xF8)
MID_GREY = RGBColor(0xD0, 0xD5, 0xDD)
GRID_GREY = RGBColor(0xE5, 0xE7, 0xEB)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
OFF_WHITE = RGBColor(0xFA, 0xFB, 0xFC)
PALE_BLUE = RGBColor(0xEA, 0xEF, 0xF5)
MUTED_WHITE = RGBColor(0xC9, 0xD4, 0xE3)

FONT = "Segoe UI"
SW, SH = 13.333, 7.5

prs = Presentation()
prs.slide_width = Inches(SW)
prs.slide_height = Inches(SH)
BLANK = prs.slide_layouts[6]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def add_rect(slide, x, y, w, h, fill=None, line=None, rounded=False, radius=0.08, line_w=0.75):
    shape_type = MSO_SHAPE.ROUNDED_RECTANGLE if rounded else MSO_SHAPE.RECTANGLE
    shp = slide.shapes.add_shape(shape_type, Inches(x), Inches(y), Inches(w), Inches(h))
    if rounded:
        try:
            shp.adjustments[0] = radius
        except Exception:
            pass
    if fill is None:
        shp.fill.background()
    else:
        shp.fill.solid()
        shp.fill.fore_color.rgb = fill
    if line is None:
        shp.line.fill.background()
    else:
        shp.line.color.rgb = line
        shp.line.width = Pt(line_w)
    try:
        shp.shadow.inherit = False
    except Exception:
        pass
    return shp


def add_line(slide, x1, y1, x2, y2, color=MID_GREY, width=1.0):
    ln = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x1), Inches(y1), Inches(x2), Inches(y2))
    ln.line.color.rgb = color
    ln.line.width = Pt(width)
    return ln


def add_rich(slide, x, y, w, h, paras, anchor=MSO_ANCHOR.TOP, margins=(0.0, 0.0, 0.0, 0.0)):
    """Add a text box.

    paras = list of dicts:
      {"runs": [(text, {size, bold, color, italic}) ...],
       "align": PP_ALIGN.LEFT, "space_before": 0, "space_after": 0, "line_spacing": 1.0}
    """
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.clear()
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    tf.margin_left = Inches(margins[0])
    tf.margin_right = Inches(margins[1])
    tf.margin_top = Inches(margins[2])
    tf.margin_bottom = Inches(margins[3])
    for i, para in enumerate(paras):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = para.get("align", PP_ALIGN.LEFT)
        p.space_before = Pt(para.get("space_before", 0))
        p.space_after = Pt(para.get("space_after", 0))
        p.line_spacing = para.get("line_spacing", 1.0)
        for seg in para["runs"]:
            if isinstance(seg, str):
                text, st = seg, {}
            else:
                text, st = seg
            r = p.add_run()
            r.text = text
            f = r.font
            f.name = st.get("font", FONT)
            f.size = Pt(st.get("size", 11))
            f.bold = st.get("bold", False)
            f.italic = st.get("italic", False)
            f.color.rgb = st.get("color", NAVY)
    return tb


def add_text(slide, x, y, w, h, text, size=11, color=NAVY, bold=False, italic=False,
             align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP, line_spacing=1.0, space_after=0):
    return add_rich(
        slide, x, y, w, h,
        [{"runs": [(text, dict(size=size, bold=bold, color=color, italic=italic))],
          "align": align, "line_spacing": line_spacing, "space_after": space_after}],
        anchor=anchor,
    )


def add_pic(slide, path: Path, x, y, w=None, h=None):
    with PILImage.open(path) as im:
        iw, ih = im.size
    aspect = ih / iw
    if w is not None and h is None:
        h = w * aspect
    elif h is not None and w is None:
        w = h / aspect
    elif w is not None and h is not None:
        # fit within box, preserve aspect
        if w * aspect <= h:
            h = w * aspect
        else:
            w = h / aspect
    pic = slide.shapes.add_picture(str(path), Inches(x), Inches(y), Inches(w), Inches(h))
    return pic, w, h


def add_header(slide, eyebrow, title, subtitle=None):
    add_rect(slide, 0.55, 0.35, 0.34, 0.055, fill=TEAL)
    add_text(slide, 0.99, 0.28, 11.8, 0.24, eyebrow, size=9, color=TEAL, bold=True)
    add_text(slide, 0.55, 0.56, 12.28, 0.6, title, size=23, color=NAVY, bold=True, line_spacing=0.95)
    if subtitle:
        add_text(slide, 0.55, 1.17, 12.28, 0.28, subtitle, size=10.8, color=SLATE, line_spacing=1.0)


def add_footer(slide, page, source):
    add_line(slide, 0.55, 7.07, 12.78, 7.07, color=MID_GREY, width=0.75)
    add_text(slide, 0.55, 7.12, 11.2, 0.2, source, size=7.4, color=SLATE)
    add_text(slide, 11.85, 7.12, 0.93, 0.2, f"{page} / 8", size=8, color=NAVY, bold=True, align=PP_ALIGN.RIGHT)


def add_speaker_notes(slide, text: str):
    slide.notes_slide.notes_text_frame.text = text.strip()


def new_slide():
    return prs.slides.add_slide(BLANK)


# ===========================================================================
# SLIDE 1 - Title
# ===========================================================================
s = new_slide()
add_rect(s, 0, 0, 0.16, SH, fill=NAVY)
add_rect(s, 8.95, 0, SW - 8.95, SH, fill=NAVY)
add_rect(s, 8.95, 0, 0.055, SH, fill=TEAL)

add_text(s, 0.62, 0.62, 7.9, 0.28, "BA PORTFOLIO CASE  ·  CARD / CREDIT-LINE  ·  PUBLIC PROXY DATA",
         size=9.5, color=TEAL, bold=True)
add_text(s, 0.58, 1.3, 8.0, 1.9, "Why approved users aren't spending — and who is safe to activate?",
         size=34, color=NAVY, bold=True, line_spacing=0.98)
add_rect(s, 0.62, 3.38, 1.3, 0.055, fill=TEAL)
add_text(s, 0.6, 3.64, 7.75, 1.15,
         "A risk-guarded activation diagnostic, illustrative sizing, and a holdout test design — built on the UCI Taiwan credit-card dataset (2005) as a public proxy.",
         size=14.5, color=SLATE, line_spacing=1.12)

# Tags
tags = [
    ("Real proxy data", "not synthetic"),
    ("Descriptive findings", "assumptions labelled"),
    ("Measurement plan", "a separate design layer"),
]
for i, (a, b) in enumerate(tags):
    tx = 0.6 + i * 2.58
    add_rect(s, tx, 5.02, 2.43, 0.64, fill=LIGHT, line=MID_GREY, rounded=True, radius=0.12, line_w=0.6)
    add_rich(s, tx + 0.15, 5.1, 2.15, 0.5, [
        {"runs": [(a, dict(size=9.1, bold=True, color=NAVY))], "space_after": 1, "line_spacing": 0.95},
        {"runs": [(b, dict(size=8.2, color=SLATE))], "line_spacing": 0.95},
    ], anchor=MSO_ANCHOR.MIDDLE)

add_text(s, 0.62, 6.28, 7.8, 0.26, "Rishi Raj  ·  Business Analyst portfolio case", size=11, color=NAVY, bold=True)
add_text(s, 0.62, 6.6, 7.9, 0.46,
         "Public proxy dataset — not company-internal data. \nAll currency is nominal NT$ (2005 proxy); illustrative only, not a forecast.",
         size=9, color=SLATE, line_spacing=1.15)

# Right panel stats
add_text(s, 9.38, 0.62, 3.55, 0.24, "THE ANSWER IN THREE NUMBERS", size=9, color=GOLD, bold=True)

def title_stat(y, value, label, note, value_color=WHITE, value_size=33):
    add_text(s, 9.38, y, 3.6, 0.62, value, size=value_size, color=value_color, bold=True)
    add_text(s, 9.4, y + 0.64, 3.6, 0.26, label, size=10.8, color=WHITE, bold=True)
    add_text(s, 9.4, y + 0.94, 3.55, 0.55, note, size=8.9, color=MUTED_WHITE, line_spacing=1.12)

title_stat(1.02, "3,818", "Priority A accounts",
           "Clean · non-dormant · 1–10% utilization · limit ≥ NT$150K\n8.5% default  |  4.0% average utilization")
add_line(s, 9.38, 2.44, 12.75, 2.44, color=RGBColor(0x3B, 0x4E, 0x72), width=0.75)
title_stat(2.66, "1,538", "Phase-1 300K+ subset",
           "6.8% default  |  NT$383K average unused headroom\n40% of Priority A, lowest-risk observed pocket")
add_line(s, 9.38, 4.08, 12.75, 4.08, color=RGBColor(0x3B, 0x4E, 0x72), width=0.75)
title_stat(4.3, "+NT$75.8K", "Illustrative Base net / 6 months",
           "Downside -NT$73.2K  |  Upside +NT$470.4K\nNot a forecast", value_color=GOLD, value_size=30)

add_rect(s, 9.38, 6.08, 3.4, 0.86, fill=NAVY_2, line=RGBColor(0x3B, 0x4E, 0x72), line_w=0.75, rounded=True, radius=0.08)
add_text(s, 9.55, 6.18, 3.1, 0.24, "PHASE 1: 50/50 HOLDOUT PILOT", size=9.2, color=GOLD, bold=True)
add_text(s, 9.55, 6.46, 3.1, 0.26, "Directional learning test — not a rollout", size=9.5, color=WHITE)

add_speaker_notes(s, """
SLIDE 1 - TITLE (about 20 seconds)
- "This is a BA portfolio case on a public UCI Taiwan credit-card dataset from 2005. It is not company-internal data."
- "The question: why are approved cardholders not spending enough, and which users are safe to activate?"
- "Three anchor numbers: Priority A is 3,818 accounts at 8.5% default and 4.0% utilization; the phase-1 300K+ subset is 1,538 accounts at 6.8% default; and the illustrative Base net is +NT$75.8K over six months - thin, assumption-driven, not a forecast."
- "Disclosure up front: all amounts are nominal NT$ from the 2005 proxy. The measurement layer is a separate, labelled design."
""")


# ===========================================================================
# SLIDE 2 - Executive summary
# ===========================================================================
s = new_slide()
add_header(s, "EXECUTIVE SUMMARY",
           "Dormant is risky. The safer activation pocket is low utilization.",
           "Recommendation: a low-cost, randomized 50/50 holdout pilot on Priority A 300K+ — learn first, then scale.")

kpis = [
    ("PRIORITY A", "3,818", "12.7% of portfolio  ·  8.5% default"),
    ("DEFAULT VS PORTFOLIO", "8.5%", "portfolio default 22.1%  ·  clean + high limit"),
    ("PHASE-1 300K+", "1,538", "6.8% default  ·  NT$383K avg headroom"),
    ("BASE NET / 6 MONTHS", "+NT$75.8K", "300K+  ·  Downside -NT$73.2K  ·  not a forecast"),
]
for i, (label, value, note) in enumerate(kpis):
    x = 0.55 + i * 3.12
    add_rect(s, x, 1.58, 2.95, 1.12, fill=LIGHT, line=None, rounded=True, radius=0.07)
    add_rect(s, x, 1.58, 2.95, 0.055, fill=TEAL if i != 1 else NAVY)
    add_text(s, x + 0.15, 1.7, 2.65, 0.2, label, size=7.8, color=TEAL_DARK if i != 1 else NAVY, bold=True)
    add_text(s, x + 0.15, 1.92, 2.68, 0.4, value, size=22.5, color=NAVY, bold=True)
    add_text(s, x + 0.15, 2.36, 2.68, 0.22, note, size=8.2, color=SLATE)

# Left: what the data says
add_text(s, 0.57, 2.98, 5.9, 0.24, "WHAT THE DATA SAYS", size=9.2, color=TEAL, bold=True)
bullets = [
    ("Dormant is small and risky.",
     "966 accounts (3.2%), 35.9% default. The PAY_0 = -2 subgroup is an unresolved anomaly — risk / data-quality review, not growth."),
    ("The bigger, safer pool is low utilization.",
     "Priority A = 3,818 clean, non-dormant accounts at 1–10% utilization and limit ≥ NT$150K. 8.5% default; 4.0% utilization."),
    ("Behaviour and limit separate A — not demographics.",
     "Revolving months (OR 0.64/mo) and positive-bill months (OR 1.45) dominate. Default model inside A: CV AUC 0.559 — no risk score."),
    ("The economics are thin and assumption-driven.",
     "Base net +NT$86.9K full A / +NT$75.8K 300K+ over 6 months. Yield, headroom conversion and campaign cost drive the range."),
]
by = 3.28
for i, (head, body) in enumerate(bullets):
    add_rect(s, 0.57, by + 0.08, 0.07, 0.52, fill=[TEAL, TEAL, NAVY, GOLD][i])
    add_rich(s, 0.78, by, 5.72, 0.66, [
        {"runs": [(head, dict(size=10.8, bold=True, color=NAVY))], "space_after": 1, "line_spacing": 0.95},
        {"runs": [(body, dict(size=9.5, color=SLATE))], "line_spacing": 1.02},
    ])
    by += 0.77

# Right: recommendation card
add_rect(s, 6.9, 2.98, 5.88, 3.32, fill=TEAL_LIGHT, line=None, rounded=True, radius=0.04)
add_text(s, 7.14, 3.12, 5.35, 0.22, "RECOMMENDATION", size=9.2, color=TEAL_DARK, bold=True)
recs = [
    ("1  Start with 300K+.",
     "1,538 accounts at 6.8% default. Not dormant; not 150K–300K until later or at lower cost."),
    ("2  Test cheaply, with a clean counterfactual.",
     "One bundled owned-channel nudge; 50/50 randomized holdout; exclude stressed, dormant and ~0%-utilization review accounts."),
    ("3  Pre-register the read — and stay honest about power.",
     "180-day incremental billed spend + credit guardrails. 180-day MDE ~NT$9.3K vs Base ~NT$5.2K: Phase 1 is directional; fund a powered Phase 2 only on signal."),
]
ry = 3.4
for head, body in recs:
    add_rich(s, 7.14, ry, 5.4, 0.78, [
        {"runs": [(head, dict(size=10.6, bold=True, color=NAVY))], "space_after": 1, "line_spacing": 0.95},
        {"runs": [(body, dict(size=9.3, color=NAVY))], "line_spacing": 1.02},
    ])
    ry += 0.82

add_rect(s, 7.14, 5.76, 5.38, 0.48, fill=WHITE, line=None, rounded=True, radius=0.12)
add_text(s, 7.26, 5.83, 5.15, 0.36,
         "Decision requested: approve the Phase-1 design and owners for channel, guardrails and data.",
         size=8.2, color=NAVY, bold=True, anchor=MSO_ANCHOR.MIDDLE)

add_footer(s, 2, "Source: UCI Default of Credit Card Clients (Taiwan, 2005); outputs 02–04, 05_measurement_plan.md. Illustrative NT$; not a forecast.")
add_speaker_notes(s, """
SLIDE 2 - EXECUTIVE SUMMARY (about 45 seconds)
- Lead with the answer: dormant is small and risky (966 accounts, 3.2%, 35.9% default); the safer activation pocket is clean, active, low-utilization users.
- Priority A: 3,818 accounts, 8.5% default, 4.0% average utilization. The 300K+ subset: 1,538 accounts, 6.8% default, NT$383K average unused headroom.
- The illustrative Base net is +NT$75.8K over six months for 300K+ / +NT$86.9K for full A - but Downside is negative, and yield, conversion and cost are assumptions not in the data.
- Recommendation: one low-cost owned-channel test, 50/50 holdout, 180-day primary read, guardrails. Phase 1 is directional; MDE ~NT$9.3K vs Base ~NT$5.2K. Ask: approve design and owners, not a rollout.
- If asked about "80/20": early draft used 80/20; the power check raised the MDE to ~NT$11.6K, so I moved to 50/50 because the channel is low-cost and power is scarce.
""")


# ===========================================================================
# SLIDE 3 - Context and issue tree
# ===========================================================================
s = new_slide()
add_header(s, "CONTEXT & METHOD",
           "Not spending is three different problems — and only some are observable",
           "The proxy can diagnose and prioritise; product levers and causality need a test.")

# Left card: why it matters
add_rect(s, 0.55, 1.55, 3.48, 4.9, fill=LIGHT, line=None, rounded=True, radius=0.045)
add_text(s, 0.78, 1.74, 3.02, 0.24, "WHY IT MATTERS", size=9.2, color=TEAL, bold=True)
context_paras = [
    {"runs": [("Approved-but-idle capacity is a silent cost: ", dict(size=10.4, bold=True, color=NAVY)),
              ("acquisition spend, allocated credit line, servicing, and lost usage.", dict(size=10.2, color=SLATE))],
     "space_after": 7, "line_spacing": 1.03},
    {"runs": [("Product/growth wants activation; credit wants loss control. ", dict(size=10.4, bold=True, color=NAVY)),
              ("The BA decision sits between them.", dict(size=10.2, color=SLATE))],
     "space_after": 7, "line_spacing": 1.03},
    {"runs": [("Scope: ", dict(size=10.4, bold=True, color=NAVY)),
              ("card / credit-line product. Paylater is legacy context only — closed to new users; existing book continues.", dict(size=10.2, color=SLATE))],
     "space_after": 7, "line_spacing": 1.03},
    {"runs": [("My lens: ", dict(size=10.4, bold=True, color=NAVY)),
              ("Independent case using public data and a public job description; no internal data or insider claims.", dict(size=10.2, color=SLATE))],
     "line_spacing": 1.03},
]
add_rich(s, 0.78, 2.08, 3.02, 2.55, context_paras)

add_rect(s, 0.78, 4.86, 3.02, 1.35, fill=WHITE, line=MID_GREY, line_w=0.6, rounded=True, radius=0.07)
add_text(s, 0.94, 4.98, 2.75, 0.2, "DECISION THIS SUPPORTS", size=8, color=TEAL_DARK, bold=True)
add_text(s, 0.94, 5.23, 2.75, 0.9,
         "For the next quarter: which 2–3 segments should product/growth target, with what lever hypotheses and credit guardrails — and how will success be measured?",
         size=9.2, color=NAVY, line_spacing=1.02)

# Right: issue tree
add_text(s, 4.32, 1.58, 8.4, 0.22, "ISSUE TREE: 'NOT SPENDING' IS NOT ONE BUCKET", size=9.2, color=TEAL, bold=True)
add_rect(s, 4.32, 1.88, 8.45, 0.43, fill=NAVY, rounded=True, radius=0.12)
add_text(s, 4.5, 1.95, 8.1, 0.28,
         "Approved but not spending enough — why, and who is safe to activate?",
         size=11, color=WHITE, bold=True, align=PP_ALIGN.CENTER)

cx = [4.32, 7.19, 10.06]
cw = 2.71
root_cx = 4.32 + 8.45 / 2
add_line(s, root_cx, 2.31, root_cx, 2.5, color=SLATE, width=1.0)
add_line(s, cx[0] + cw / 2, 2.5, cx[2] + cw / 2, 2.5, color=SLATE, width=1.0)
for c in [c + cw / 2 for c in cx]:
    add_line(s, c, 2.5, c, 2.66, color=SLATE, width=1.0)

branches = [
    ("NEVER ACTIVE", "No positive bill in 6 months", CORAL,
     "Test: onboarding friction, first-use, awareness, limit-vs-basket fit.",
     "Proxy: weak — no issuance date"),
    ("LAPSED", "Used earlier, not recently", GOLD,
     "Test: experience, rewards/category fit, competing instruments, limit changes.",
     "Proxy: Apr–Jun only (466 accounts)"),
    ("LOW UTILIZATION", "Active, using little of the limit", TEAL,
     "Test: everyday relevance, headroom clarity, payment habits, perceived need.",
     "Proxy: <10% utilization (7,433 clean)"),
]
for i, (title, subtitle, color, test, badge) in enumerate(branches):
    x = cx[i]
    add_rect(s, x, 2.66, cw, 1.72, fill=LIGHT, line=None, rounded=True, radius=0.05)
    add_rect(s, x, 2.66, cw, 0.055, fill=color)
    add_text(s, x + 0.14, 2.79, cw - 0.28, 0.2, title, size=9.6, color=NAVY, bold=True)
    add_text(s, x + 0.14, 3.02, cw - 0.28, 0.22, subtitle, size=8.9, color=SLATE)
    add_text(s, x + 0.14, 3.3, cw - 0.28, 0.62, test, size=8.7, color=NAVY, line_spacing=1.0)
    add_text(s, x + 0.14, 4.05, cw - 0.28, 0.24, badge, size=7.8, color=TEAL_DARK if i == 2 else SLATE, bold=True)

# Bottom: can / method / boundary boxes
boxes = [
    ("PROXY DATA", "UCI Taiwan, 2005 · 30,000 approved accounts · 6 monthly bills, payments, repayment status and next-month default.\nPublic proxy — not company, current, or India data."),
    ("METHOD", "SQL profiles → clean / stressed guardrail → limit × utilization matrix → descriptive logit drivers → explicit sizing algebra → labelled measurement plan."),
    ("BOUNDARY", "No treatment/control, revenue, LGD, campaign cost, channel, merchant or app-event data. Observational only; product levers are hypotheses."),
]
for i, (head, body) in enumerate(boxes):
    x = 4.32 + i * 2.87
    add_rect(s, x, 4.56, cw, 1.89, fill=WHITE, line=MID_GREY, line_w=0.7, rounded=True, radius=0.05)
    add_text(s, x + 0.14, 4.7, cw - 0.28, 0.2, head, size=8.6, color=TEAL if i != 2 else CORAL, bold=True)
    add_text(s, x + 0.14, 4.98, cw - 0.28, 1.35, body, size=8.9, color=NAVY, line_spacing=1.04)

add_footer(s, 3, "Source: project brief; UCI Default of Credit Card Clients (Taiwan, 2005). No company-internal data used.")
add_speaker_notes(s, """
SLIDE 3 - CONTEXT, ISSUE TREE, METHOD (about 40 seconds)
- Context: approved-but-not-spending is costly (acquisition, allocated line, servicing, lost usage), but activating blindly turns growth into credit risk. The BA sits between product/growth and credit.
- Scope is the card / credit-line product. Paylater is legacy context only. This is an independent portfolio case; no insider knowledge of the company.
- Issue tree: never active, lapsed, low utilization. Each has observable proxies and unobservable product levers.
- Method: SQL profiles, clean/stressed guardrail, limit x utilization matrix, descriptive logit drivers, explicit sizing, separate measurement layer. No causal claim.
- Boundary: no treatment/control, revenue, LGD, campaign cost, channel, merchant or app data. That is why the measurement plan is a design layer, not a finding.
""")


# ===========================================================================
# SLIDE 4 - Dormant vs low utilization (chart 01)
# ===========================================================================
s = new_slide()
add_header(s, "WHO IS NOT SPENDING?",
           "Dormant is a risk bucket — the bigger pool is low utilization",
           "Clean, active accounts using <10% of a high limit are the safer activation question.")
_, pic_w, pic_h = add_pic(s, CHARTS / "01_activity_and_repayment.png", 1.16, 1.48, w=11.0)
add_rect(s, 0.55, 6.16, 12.23, 0.72, fill=TEAL_LIGHT, rounded=True, radius=0.08)
add_rich(s, 0.78, 6.26, 11.78, 0.54, [{"runs": [
    ("So what:  ", dict(size=10.5, bold=True, color=TEAL_DARK)),
    ("do not chase zero-bill dormancy. The larger, lower-risk question is why clean, active users with high limits use only 1–10%. ", dict(size=10.3, color=NAVY)),
    ("Priority A: 3,818 accounts  |  8.5% default.", dict(size=10.3, bold=True, color=NAVY)),
], "line_spacing": 1.0}], anchor=MSO_ANCHOR.MIDDLE)
add_footer(s, 4, "Source: 02_02_activity_status.csv; 03_02_clean_vs_stressed_by_utilization.csv. Clean = no positive PAY_x over 6m; default = next-month flag.")
add_speaker_notes(s, """
SLIDE 4 - DORMANT VS LOW UTILIZATION (about 35 seconds)
- Left chart: strict dormant accounts are only 966 (3.2%) and default at 35.9%, versus 22.1% portfolio. Dormancy in this data is a risk bucket, not a growth pool.
- Right chart: stress dominates risk. Every stressed bar is much higher than clean at the same utilization. Clean low-utilization accounts are 7,433, 25.6% of non-dormant, with 12.2% default.
- So "why aren't approved users spending" is too narrow if it means dormancy. The bigger, safer activation question is low utilization among clean, active users.
- Important nuance: Priority A's low default versus portfolio is mostly clean + high-limit selection; low utilization alone does not lower risk. That is why the clean guardrail is non-negotiable.
""")


# ===========================================================================
# SLIDE 5 - Heatmap + Priority A panel
# ===========================================================================
s = new_slide()
add_header(s, "WHERE IS THE SAFE POCKET?",
           "High limit × 1–10% utilization — after a clean repayment filter",
           "The 300K+ subset has lower default and more headroom, so it becomes the phase-1 target.")
_, hm_w, hm_h = add_pic(s, CHARTS / "09_deck_heatmap.png", 0.42, 1.5, w=8.18)
panel_x, panel_w = 8.78, 4.05
add_rect(s, panel_x, 1.5, panel_w, 2.16, fill=LIGHT, rounded=True, radius=0.05)
add_text(s, panel_x + 0.18, 1.63, panel_w - 0.36, 0.2, "PRIORITY A", size=8.6, color=TEAL_DARK, bold=True)
add_text(s, panel_x + 0.18, 1.82, 1.8, 0.5, "3,818", size=26, color=NAVY, bold=True)
add_text(s, panel_x + 1.85, 1.95, panel_w - 2.0, 0.28, "accounts", size=9.4, color=SLATE, bold=True)
add_text(s, panel_x + 1.85, 2.18, panel_w - 2.0, 0.22, "12.7% of portfolio", size=8.2, color=SLATE)
mini = [
    ("8.5%", "default"),
    ("4.0%", "avg utilization"),
    ("NT$286K", "avg limit"),
    ("NT$1.05B", "unused headroom*"),
]
for i, (val, lab) in enumerate(mini):
    col = i % 2
    row = i // 2
    mx = panel_x + 0.18 + col * 1.94
    my = 2.45 + row * 0.54
    add_text(s, mx, my, 1.82, 0.25, val, size=12.5, color=NAVY, bold=True)
    add_text(s, mx, my + 0.24, 1.82, 0.2, lab, size=8, color=SLATE)
add_text(s, panel_x + 0.18, 3.42, panel_w - 0.36, 0.18, "*credit capacity, not revenue or spend", size=7.2, color=SLATE, italic=True)

# Phase-1 split cards
add_rect(s, panel_x, 3.82, panel_w, 1.02, fill=TEAL_LIGHT, line=None, rounded=True, radius=0.07)
add_text(s, panel_x + 0.18, 3.93, panel_w - 0.36, 0.2, "PHASE 1  ·  300K+", size=8.4, color=TEAL_DARK, bold=True)
add_rich(s, panel_x + 0.18, 4.17, panel_w - 0.36, 0.58, [{"runs": [
    ("1,538", dict(size=13.5, bold=True, color=NAVY)),
    (" accounts  ·  ", dict(size=9, color=NAVY)),
    ("6.8%", dict(size=11.5, bold=True, color=NAVY)),
    (" default\n", dict(size=8.7, color=SLATE)),
    ("NT$383K", dict(size=10.2, bold=True, color=NAVY)),
    (" avg unused headroom", dict(size=8.7, color=SLATE)),
], "line_spacing": 1.02}])

add_rect(s, panel_x, 4.96, panel_w, 0.72, fill=WHITE, line=MID_GREY, line_w=0.6, rounded=True, radius=0.08)
add_rich(s, panel_x + 0.18, 5.04, panel_w - 0.36, 0.58, [{"runs": [
    ("150K–300K: ", dict(size=8.5, bold=True, color=NAVY)),
    ("2,280 accounts  ·  9.7% default  ·  NT$201K headroom\n", dict(size=8.5, color=SLATE)),
    ("Later / low-cost only — avoid 1–5% utilization cells (~10.5–11.0% default).", dict(size=7.9, color=SLATE)),
], "line_spacing": 1.0}])

# Bottom takeaway
add_rect(s, 0.55, 5.9, 12.25, 0.92, fill=LIGHT, line=None, rounded=True, radius=0.07)
add_rich(s, 0.78, 5.99, 11.82, 0.74, [
    {"runs": [
        ("Why the filter matters:  ", dict(size=10.1, bold=True, color=TEAL_DARK)),
        ("clean + high limit drives most of the default gap — not low utilization alone. ", dict(size=10.0, color=NAVY)),
        ("300K+ at 3–10% utilization is lowest risk (6.0–6.1%); 150K–300K at 1–5% is ~10.5–11.0%.", dict(size=10.0, bold=True, color=NAVY)),
    ], "space_after": 2, "line_spacing": 1.0},
    {"runs": [
        ("Read the matrix left to right: ~0% utilization is not safe; mid/high utilization is already using the product. Priority A is the low-utilization pocket with a high limit and clean history.", dict(size=8.9, color=SLATE)),
    ], "line_spacing": 1.0},
], anchor=MSO_ANCHOR.MIDDLE)
add_footer(s, 5, "Source: step4_clean_limit_util_matrix.csv (clean, non-dormant; n=19,570); 03_04, 04_05, 04_06. Observed next-month default.")
add_speaker_notes(s, """
SLIDE 5 - WHERE THE SAFE POCKET IS (about 35 seconds)
- The heatmap is clean, non-dormant accounts only: rows are limit bands, columns utilization bands. Read it left to right: ~0% utilization is not safe; mid/high utilization is already using the product.
- The navy outline is Priority A: 1-10% utilization and limit >= NT$150K. It has 3,818 accounts, 8.5% default, 4.0% utilization, NT$286K average limit.
- Split by limit: 300K+ is 1,538 accounts, 6.8% default, NT$383K average unused headroom. 150K-300K is 2,280 accounts, 9.7% default, NT$201K headroom.
- Note 300K+ at 10-30% utilization has even lower default (2.9%), but those users are already using the product - growth or limit management, not activation.
- Be explicit: NT$1.05B unused headroom is credit capacity, not revenue.
""")


# ===========================================================================
# SLIDE 6 - Drivers and risk inside Priority A
# ===========================================================================
s = new_slide()
add_header(s, "DRIVERS & RISK INSIDE PRIORITY A",
           "Payment behaviour and limit separate A — risk ranking inside A is weak",
           "Descriptive associations, not causes. Do not turn a 0.559 AUC into a risk score.")
_, drv_w, drv_h = add_pic(s, CHARTS / "07_deck_driver_ranking.png", 0.32, 1.46, w=7.78)

# Right: observed risk table
rx, rw = 8.32, 4.52
add_text(s, rx, 1.52, rw, 0.22, "OBSERVED DEFAULT INSIDE PRIORITY A", size=8.7, color=TEAL_DARK, bold=True)
add_text(s, rx + 1.42, 1.78, 0.95, 0.22, "1–3%", size=9.2, color=NAVY, bold=True, align=PP_ALIGN.CENTER)
add_text(s, rx + 2.42, 1.78, 0.95, 0.22, "3–5%", size=9.2, color=NAVY, bold=True, align=PP_ALIGN.CENTER)
add_text(s, rx + 3.42, 1.78, 1.0, 0.22, "5–10%", size=9.2, color=NAVY, bold=True, align=PP_ALIGN.CENTER)
add_text(s, rx, 1.78, 1.35, 0.22, "Limit band", size=8.4, color=SLATE, bold=True)

risk_rows = [
    ("300K+", [("7.7%", "n=661", GOLD_LIGHT), ("6.0%", "n=383", TEAL_LIGHT), ("6.1%", "n=494", TEAL_LIGHT)]),
    ("150K–300K", [("11.0%", "n=1,061", CORAL_LIGHT), ("10.5%", "n=507", CORAL_LIGHT), ("7.3%", "n=712", GOLD_LIGHT)]),
]
for r, (label, cells) in enumerate(risk_rows):
    y = 2.06 + r * 0.82
    add_text(s, rx, y + 0.2, 1.36, 0.3, label, size=9.4, color=NAVY, bold=True)
    for c, (rate, n, fill) in enumerate(cells):
        cx0 = rx + 1.38 + c * 1.0
        add_rect(s, cx0, y, 0.94, 0.72, fill=fill, line=WHITE, line_w=1.0, rounded=True, radius=0.08)
        add_text(s, cx0, y + 0.08, 0.94, 0.32, rate, size=14, color=NAVY, bold=True, align=PP_ALIGN.CENTER)
        add_text(s, cx0, y + 0.43, 0.94, 0.2, n, size=7.8, color=SLATE, align=PP_ALIGN.CENTER)

add_rect(s, rx, 3.86, rw, 0.68, fill=LIGHT, rounded=True, radius=0.08)
add_rich(s, rx + 0.12, 3.93, rw - 0.24, 0.56, [{"runs": [
    ("Risk model inside A: ", dict(size=8.4, bold=True, color=NAVY)),
    ("pseudo-R² 0.0135  ·  5-fold CV AUC 0.559 — too weak to rank individuals. Ask for bureau, income, tenure, app-engagement and transaction-category fields before building a score.", dict(size=8.3, color=SLATE)),
], "line_spacing": 1.0}], anchor=MSO_ANCHOR.MIDDLE)

add_rect(s, rx, 4.66, rw, 0.7, fill=TEAL_LIGHT, rounded=True, radius=0.08)
add_rich(s, rx + 0.12, 4.73, rw - 0.24, 0.58, [{"runs": [
    ("Use blunt guardrails: ", dict(size=8.4, bold=True, color=TEAL_DARK)),
    ("300K+ tier, clean history, exclusions for stressed / dormant / ~0% review. Never target on sex, age, education or marriage.", dict(size=8.3, color=NAVY)),
], "line_spacing": 1.0}], anchor=MSO_ANCHOR.MIDDLE)

# Bottom takeaway
add_rect(s, 0.55, 5.78, 12.25, 0.94, fill=LIGHT, rounded=True, radius=0.07)
add_rich(s, 0.78, 5.87, 11.8, 0.76, [
    {"runs": [
        ("What separates A: ", dict(size=10.2, bold=True, color=TEAL_DARK)),
        ("fewer revolving months (OR 0.64 per month) and more positive-bill months (OR 1.45). Age and sex are modest; education and marriage weak. ", dict(size=10.0, color=NAVY)),
        ("These are concurrent characteristics — they suggest lever hypotheses, not \"make users revolve more\".", dict(size=10.0, italic=True, color=NAVY)),
    ], "line_spacing": 1.03},
], anchor=MSO_ANCHOR.MIDDLE)
add_footer(s, 6, "Sources: 04_09 (Model 1: n=10,924; pseudo-R² 0.167; CV AUC 0.769); 04_05 (observed default, n=3,818; 326 events); 04_11 (Model 2).")
add_speaker_notes(s, """
SLIDE 6 - DRIVERS AND RISK INSIDE PRIORITY A (about 45 seconds)
- Left: descriptive logit separating Priority A from other clean, non-dormant accounts with limit >= NT$150K. n=10,924; pseudo-R2 0.167; CV AUC 0.769.
- Revolving months dominate (drop-one LR chi-square 2,038; OR 0.64 per month). Positive-bill months are second (360; OR 1.45). Limit >= 300K is modest (OR 1.25). Age and sex are modest; education and marriage are weak or null.
- These are concurrent characteristics, not causes. The right lever hypothesis is everyday usage / top-of-wallet, not "borrow more".
- Right: the observed risk grid inside Priority A. 300K+ at 3-10% utilization defaults at 6.0-6.1%; 150K-300K at 1-5% is 10.5-11.0%.
- The default logit inside A has CV AUC 0.559 - I explicitly do not use it as a risk score. Use the observed tiers and guardrails; ask for richer features if we need a real score.
- I also fixed a perfect-separation error in Model 1 by restricting the comparison pool to limit >= 150K, and dropped collinear paid-duly months. Both are in the appendix.
""")


# ===========================================================================
# SLIDE 7 - Sizing and break-even
# ===========================================================================
s = new_slide()
add_header(s, "ILLUSTRATIVE SIZING",
           "The Base case is thin and assumption-driven — not a forecast",
           "Nominal NT$ (2005 proxy), 6-month horizon. Every input except the observed default rate is an assumption.")
_, sc_w, sc_h = add_pic(s, CHARTS / "08_deck_scenario_sizing.png", 0.32, 1.5, w=7.95)

# Right: break-even panel
bx, bw = 8.46, 4.38
add_rect(s, bx, 1.5, bw, 4.04, fill=LIGHT, rounded=True, radius=0.04)
add_text(s, bx + 0.18, 1.64, bw - 0.36, 0.22, "WHAT MUST BE TRUE  ·  FULL A, BASE", size=8.4, color=TEAL_DARK, bold=True)
be = [
    ("Activation rate", "> 7.85%", "Base 15.0%"),
    ("Monthly headroom conversion", "> 0.79%", "Base 1.50%"),
    ("Revenue yield", "> 1.39%", "Base 2.00%"),
    ("Horizon", "> 4.16 mo", "Base 6 mo"),
    ("Loss given default", "< 93.1%", "Base 50%"),
    ("Default rate (horizon proxy)", "< 15.9%", "Base 8.5%"),
    ("Campaign cost / targeted", "< NT$47.75", "Base NT$25"),
]
for i, (label, threshold, base) in enumerate(be):
    y = 1.97 + i * 0.36
    if i % 2 == 0:
        add_rect(s, bx + 0.12, y - 0.02, bw - 0.24, 0.34, fill=WHITE, rounded=False)
    add_text(s, bx + 0.2, y + 0.04, 2.12, 0.24, label, size=8.6, color=NAVY)
    add_text(s, bx + 2.25, y + 0.03, 1.0, 0.26, threshold, size=9.9, color=NAVY, bold=True)
    add_text(s, bx + 3.22, y + 0.05, 1.02, 0.22, base, size=7.8, color=SLATE, align=PP_ALIGN.RIGHT)

add_rect(s, bx + 0.14, 4.6, bw - 0.28, 0.8, fill=GOLD_LIGHT, rounded=True, radius=0.08)
add_rich(s, bx + 0.26, 4.67, bw - 0.52, 0.68, [{"runs": [
    ("Sensitivity: ", dict(size=8.5, bold=True, color=NAVY)),
    ("405 combinations, 64.9% positive; median +NT$52.2K. Biggest swings: yield NT$283K, conversion NT$243K, cost NT$191K — all unobserved in the data.", dict(size=8.3, color=NAVY)),
], "line_spacing": 1.0}], anchor=MSO_ANCHOR.MIDDLE)

# Bottom takeaway
add_rect(s, 0.55, 5.82, 12.25, 0.9, fill=TEAL_LIGHT, rounded=True, radius=0.07)
add_rich(s, 0.78, 5.91, 11.8, 0.72, [
    {"runs": [
        ("Unused headroom is capacity, not revenue: ", dict(size=10.1, bold=True, color=TEAL_DARK)),
        ("NT$1.05B across Priority A, but Base assumes 15% activation × 1.5% monthly headroom conversion. ", dict(size=10.0, color=NAVY)),
        ("300K+ earns ~87% of full-A Base net on 40% of the accounts; upside is not the plan.", dict(size=10.0, bold=True, color=NAVY)),
    ], "line_spacing": 1.03},
], anchor=MSO_ANCHOR.MIDDLE)
add_footer(s, 7, "Sources: 04_12_opportunity_scenarios.csv; 04_13_sensitivity_grid_priority_a.csv; 04_15_break_even.csv. Break-evens hold other Base inputs constant.")
add_speaker_notes(s, """
SLIDE 7 - SIZING AND BREAK-EVEN (about 45 seconds)
- This is an explicit formula, not a forecast. Responders = accounts x activation; monthly spend = responders x headroom x conversion; revenue = spend x 6 x yield; loss proxy = one month's spend x observed default rate x LGD; cost = accounts x cost per targeted.
- Chart: full Priority A Downside -NT$190.8K, Base +NT$86.9K, Upside +NT$809.1K. 300K+ phase 1: -NT$73.2K / +NT$75.8K / +NT$470.4K. 150K-300K Base is only +NT$16.7K.
- Right panel: break-evens around Base for full A, varying one lever at a time. Activation > 7.85%, monthly conversion > 0.79%, yield > 1.39%, horizon > 4.16 months, LGD < 93.1%, default < 15.9%, cost < NT$47.75.
- 405-grid: 64.9% positive, median +NT$52.2K, 5th-95th percentile -NT$163.8K to +NT$454.0K. Assumption grid, not a probability distribution.
- Top swings are revenue yield, headroom conversion and campaign cost - none in the data. That is the core reason for a low-cost test, not a rollout.
- Remind: default rate is observed next-month flag, used once as a conservative horizon proxy, not multiplied by six. Loss proxy is simple, not a credit loss model.
""")


# ===========================================================================
# SLIDE 8 - Recommendation and measurement
# ===========================================================================
s = new_slide()
add_header(s, "RECOMMENDATION & MEASUREMENT",
           "Test 300K+ with a 50/50 holdout — learn, then scale",
           "Phase 1 is a directional learning pilot, not a confirmatory test. Pre-register the rule before launch.")

# Left: phase 1 pilot card
lx, lw = 0.5, 5.95
add_rect(s, lx, 1.5, lw, 4.42, fill=LIGHT, rounded=True, radius=0.035)
add_rect(s, lx, 1.5, lw, 0.06, fill=TEAL)
add_text(s, lx + 0.22, 1.65, lw - 0.44, 0.22, "PHASE 1 PILOT", size=9, color=TEAL_DARK, bold=True)
pilot = [
    ("WHO", "Priority A 300K+ · 1,538 accounts · 6.8% default. Exclude stressed, dormant, ~0% review and live risk flags."),
    ("WHAT", "One bundled, low-cost owned-channel nudge on everyday usage and usable headroom — not \"borrow more\"."),
    ("HOW", "50/50 randomized holdout; 6 strata = utilization sub-band × pre-period spend half; ITT; no peeking."),
    ("GUARDRAILS", "Default / 30+ DPD roll rate, complaints, fraud, opt-outs. Pause if treatment is worse by > 2.0pp or policy is breached."),
]
py = 1.98
for label, body in pilot:
    add_rect(s, lx + 0.22, py + 0.02, 0.98, 0.27, fill=TEAL_LIGHT, rounded=True, radius=0.16)
    add_text(s, lx + 0.22, py + 0.065, 0.98, 0.2, label, size=7.9, color=TEAL_DARK, bold=True, align=PP_ALIGN.CENTER)
    add_text(s, lx + 1.32, py, lw - 1.52, 0.78, body, size=9.5, color=NAVY, line_spacing=1.03)
    py += 0.91

# Right: measurement card
rx, rw = 6.68, 6.15
add_rect(s, rx, 1.5, rw, 4.42, fill=TEAL_LIGHT, rounded=True, radius=0.035)
add_text(s, rx + 0.22, 1.65, rw - 0.44, 0.22, "MEASUREMENT & PRE-REGISTERED DECISION RULE", size=9, color=TEAL_DARK, bold=True)
add_rich(s, rx + 0.22, 1.92, rw - 0.44, 0.42, [{"runs": [
    ("PRIMARY  ", dict(size=8.2, bold=True, color=TEAL_DARK)),
    ("180-day incremental billed spend per targeted account, adjusted for strata and pre-period spend; 90-day spend = leading indicator.", dict(size=9.1, color=NAVY)),
], "line_spacing": 1.0}])

add_rect(s, rx + 0.22, 2.38, rw - 0.44, 0.53, fill=WHITE, line=None, rounded=True, radius=0.08)
add_rich(s, rx + 0.34, 2.44, rw - 0.68, 0.42, [{"runs": [
    ("Power truth: ", dict(size=8.3, bold=True, color=CORAL)),
    ("180-day MDE ~NT$9.3K vs Base ~NT$5.2K → ~35% power. Confirmatory Phase 2 needs full Priority A (~6.5K accounts at 6 months) or 12 months / CUPED.", dict(size=8.2, color=NAVY)),
], "line_spacing": 0.98}], anchor=MSO_ANCHOR.MIDDLE)

rule = [
    ("Guardrail breach", "Pause / stop", CORAL_LIGHT, CORAL),
    ("Lift ≥ Base + stable guardrails", "Fund powered Phase 2", TEAL_LIGHT, TEAL),
    ("Between break-even (~NT$1.74K) and Base", "Extend at low cost", GOLD_LIGHT, NAVY),
    ("Below break-even or ≤ 0", "Do not scale on this evidence", LIGHT, SLATE),
]
add_text(s, rx + 0.22, 3.03, rw - 0.44, 0.2, "IF DAY-180 ITT READ SHOWS...", size=7.8, color=SLATE, bold=True)
for i, (cond, action, fill, accent) in enumerate(rule):
    y = 3.27 + i * 0.37
    add_rect(s, rx + 0.22, y, rw - 0.44, 0.32, fill=fill, rounded=True, radius=0.1)
    add_rect(s, rx + 0.22, y, 0.065, 0.32, fill=accent)
    add_text(s, rx + 0.36, y + 0.065, 2.92, 0.2, cond, size=8.4, color=NAVY)
    add_text(s, rx + 3.24, y + 0.065, rw - 3.58, 0.2, action, size=8.5, color=NAVY, bold=True, align=PP_ALIGN.RIGHT)

add_text(s, rx + 0.22, 4.84, rw - 0.44, 0.44,
         "Asks: product/growth = channel + cost · credit = exclusions + guardrails · data = freeze + randomize · finance/ops = actual cost per targeted account.",
         size=8.1, color=NAVY, line_spacing=1.0)

# Bottom ask strip
add_rect(s, 0.5, 6.04, 12.33, 0.78, fill=NAVY, rounded=True, radius=0.07)
add_rich(s, 0.74, 6.13, 11.85, 0.6, [{"runs": [
    ("DECISION REQUESTED   ", dict(size=8.8, bold=True, color=GOLD)),
    ("Approve the Phase-1 pilot design and owners.   ", dict(size=10.2, bold=True, color=WHITE)),
    ("Not asking for: a full rollout, a revenue forecast, a risk score, or demographic targeting.", dict(size=9.6, color=MUTED_WHITE)),
], "line_spacing": 1.0}], anchor=MSO_ANCHOR.MIDDLE)
add_footer(s, 8, "Design detail: 05_measurement_plan.md; power: 07_measurement_power.py. Proxy: UCI Taiwan 2005; not company data.")
add_speaker_notes(s, """
SLIDE 8 - RECOMMENDATION AND MEASUREMENT (about 45 seconds)
- Recommendation: start with 300K+ (1,538 accounts, 6.8% default), one bundled low-cost owned-channel nudge, randomized 50/50 holdout stratified by utilization sub-band and pre-period spend half. ITT; no peeking.
- Guardrails: default / 30+ DPD roll rate, complaints, fraud, opt-outs. Pause if treatment is worse by >2.0pp or any credit-policy limit is breached. Small-event caveat: guardrails are directional.
- Primary: 180-day incremental billed spend per targeted account, adjusted for strata and pre-period spend, 95% CI. 90-day spend is a leading indicator, not the decision endpoint.
- Power truth: 180-day MDE ~NT$9.3K vs Base ~NT$5.2K, ~35% power at 50/50. Even full Priority A needs ~6.5K accounts at 6 months; CUPED on the proxy only cuts variance 4-8%. So Phase 1 is a directional learning pilot; a confirmatory Phase 2 needs full A with 12 months and/or validated CUPED.
- Decision rule: guardrail breach -> pause/stop; lift >= Base with stable guardrails -> fund powered Phase 2; between break-even (~NT$1.74K) and Base -> extend at low cost; below break-even or <= 0 -> do not scale on this evidence (not proof of no effect).
- Close with the ask: approve the Phase-1 design and owners. Not asking for a rollout, revenue forecast, risk score or demographic targeting.
""")


# ---------------------------------------------------------------------------
# Metadata and save
# ---------------------------------------------------------------------------
prs.core_properties.title = "Why approved users aren't spending — and who is safe to activate?"
prs.core_properties.author = "Rishi Raj"
prs.core_properties.subject = "BA portfolio case — UCI Taiwan credit-card proxy (2005); public proxy data"
prs.core_properties.comments = "8-slide decision deck. Descriptive proxy analysis + labelled measurement plan. Illustrative NT$ assumptions."
prs.core_properties.keywords = "business analysis, credit card, activation, holdout, UCI, proxy data"
prs.save(DECK)
prs.save(DECK_COMPAT)
print("Wrote:", DECK)
print("Wrote:", DECK_COMPAT)
print("Slides:", len(prs.slides))
