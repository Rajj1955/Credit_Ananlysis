import json
import os
import pathlib
import sys
import tempfile

from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parents[1]
HTML = ROOT / "docs" / "index.html"
URL = HTML.as_uri()
SHOTS = pathlib.Path(os.environ.get("DASHBOARD_SHOTS_DIR", str(pathlib.Path(tempfile.gettempdir()) / "credit_dashboard_shots")))
SHOTS.mkdir(parents=True, exist_ok=True)
CHROME = os.environ.get("CHROME_PATH", r"C:\Program Files\Google\Chrome\Application\chrome.exe")
FOOTER = "Public proxy dataset (UCI Taiwan, 2005). Nominal NT$. Not company data. Not causal. Not a forecast."
NA_TEXT = "not available in the phase-1 design"

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

checks = []


def check(name, ok, detail=""):
    checks.append((name, bool(ok), detail))
    line = ("PASS " if ok else "FAIL ") + name
    if detail:
        line += " :: " + str(detail)[:420]
    print(line)


def hover_text(page, chart_id, timeout=2500):
    try:
        page.wait_for_function(
            """(id) => {
                const el = document.getElementById(id);
                if (!el) return false;
                const hs = el.querySelectorAll('.hoverlayer .hovertext');
                return Array.from(hs).some(h => (h.textContent || '').trim().length > 0);
            }""",
            arg=chart_id,
            timeout=timeout,
        )
    except Exception as exc:
        return None
    return page.evaluate(
        """(id) => Array.from(document.querySelectorAll('#' + id + ' .hoverlayer .hovertext')).map(h => h.textContent || '').filter(t => t.trim().length > 0).join(' || ')""",
        chart_id,
    )


def center_of_first_bar(page, chart_id):
    rect = page.evaluate(
        """(id) => {
            const el = document.getElementById(id);
            const paths = el.querySelectorAll('.trace.bars .points .point path, .trace.bars .point path, .trace .points .point path');
            if (!paths.length) return null;
            const r = paths[0].getBoundingClientRect();
            return {x: r.x + r.width / 2, y: r.y + r.height / 2, w: r.width, h: r.height, n: paths.length};
        }""",
        chart_id,
    )
    return rect


def move_and_read(page, chart_id, x, y):
    page.mouse.move(3, 3)
    page.wait_for_timeout(150)
    page.mouse.move(x - 4, y - 4)
    page.mouse.move(x, y, steps=4)
    return hover_text(page, chart_id)


with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=CHROME, headless=True, args=["--hide-scrollbars"])
    context = browser.new_context(viewport={"width": 1440, "height": 1000}, device_scale_factor=1)
    page = context.new_page()

    console_msgs = []
    page_errors = []
    requests = []
    failed_requests = []
    page.on("console", lambda m: console_msgs.append((m.type, m.text)))
    page.on("pageerror", lambda e: page_errors.append(str(e)))
    page.on("request", lambda r: requests.append(r.url))
    page.on("requestfailed", lambda r: failed_requests.append(r.url + " :: " + str(r.failure)))

    page.goto(URL, wait_until="load", timeout=60000)
    page.wait_for_function("window.__dashboardReady === true", timeout=45000)
    page.evaluate("document.documentElement.style.scrollBehavior = 'auto'")
    page.wait_for_timeout(1500)

    # ---------- basic runtime ----------
    has_plotly = page.evaluate("typeof window.Plotly !== 'undefined' && !!window.Plotly.version")
    plotly_version = page.evaluate("window.Plotly ? window.Plotly.version : null")
    check("Plotly library loaded", bool(has_plotly), "version=" + str(plotly_version))
    check("Plotly pinned version 2.35.2", str(plotly_version) == "2.35.2", str(plotly_version))
    ext_requests = [u for u in requests if not u.startswith("file:")]
    check("Only external request is pinned Plotly CDN", ext_requests == ["https://cdn.plot.ly/plotly-2.35.2.min.js"], ext_requests)
    check("No failed network requests", len(failed_requests) == 0, failed_requests)
    js_errors = [m for m in console_msgs if m[0] == "error"]
    check("No JS console errors", len(js_errors) == 0, js_errors[:5])
    check("No page errors", len(page_errors) == 0, page_errors[:5])
    console_warnings = [m for m in console_msgs if m[0] == "warning"]
    print("INFO console warnings:", len(console_warnings), console_warnings[:3])

    # ---------- structure / required text ----------
    structure = page.evaluate(
        """() => {
            const pages = Array.from(document.querySelectorAll('section.page'));
            return {
                n: pages.length,
                ids: pages.map(p => p.id),
                dataPages: pages.map(p => p.getAttribute('data-page')),
                footers: pages.map(p => { const f = p.querySelector('.footer-text'); return f ? f.textContent.trim() : null; }),
                fallbacks: document.querySelectorAll('.chart-fallback').length,
                h2: pages.map(p => (p.querySelector('h2') || {}).textContent || '')
            };
        }"""
    )
    check("7 sections present", structure["n"] == 7 and structure["ids"] == [f"page-{i}" for i in range(1, 8)], structure["ids"])
    check("Every section carries exact footer", structure["footers"] == [FOOTER] * 7, structure["footers"])
    check("No chart fallbacks rendered", structure["fallbacks"] == 0, structure["fallbacks"])

    body_text = page.evaluate("document.body.innerText")
    check("Page 4 exact warning present", "Within-A CV AUC 0.559: descriptive only, not a score." in body_text)
    check("Page 6 exact directional text present", "Directional learning pilot, not confirmatory." in body_text)
    check("Page 7 exact reconciliation quote present", "Reconciliation: 24/24 gate checks and 3/3 readback checks passed" in body_text)
    check("CC BY 4.0 source text present", "CC BY 4.0" in body_text and "UCI" in body_text and "nominal NT$" in body_text)

    # ---------- charts rendered ----------
    chart_ids = [
        "p1-scenario-chart", "p2-activity-chart", "p2-clean-chart", "p3-heatmap",
        "p4-separation-chart", "p4-within-chart", "p5-scenario-chart", "p5-scatter", "p5-oneway-chart",
    ]
    chart_info = page.evaluate(
        """(ids) => ids.map(id => {
            const el = document.getElementById(id);
            if (!el) return {id, ok: false, why: 'missing'};
            const svg = el.querySelectorAll('.main-svg').length;
            const drag = !!el.querySelector('.nsewdrag');
            const fallback = !!el.querySelector('.chart-fallback');
            const traces = el.data ? el.data.length : 0;
            const barPts = el.querySelectorAll('.trace.bars .points .point path, .trace.bars .point path').length;
            const scatterPts = el.querySelectorAll('.trace.scatter .points .point').length;
            const hmImgs = el.querySelectorAll('.heatmaplayer image').length;
            const hmCells = (el.data && el.data[0] && el.data[0].z) ? el.data[0].z.length * el.data[0].z[0].length : 0;
            const fl = el._fullLayout ? {w: el._fullLayout.width, h: el._fullLayout.height} : null;
            return {id, ok: svg > 0 && drag && !fallback && traces > 0 && !!fl && fl.w > 200 && fl.h > 100, svg, drag, fallback, traces, barPts, scatterPts, hmImgs, hmCells, fl};
        })""",
        chart_ids,
    )
    for info in chart_info:
        check("Chart rendered: " + info["id"], info["ok"], info)
    info_by_id = {c["id"]: c for c in chart_info}
    check("Heatmap 24 cells drawn (4 x 6)", info_by_id["p3-heatmap"].get("hmCells") == 24 and info_by_id["p3-heatmap"].get("hmImgs", 0) >= 1, info_by_id["p3-heatmap"])
    check("Scatter 405 points drawn", info_by_id["p5-scatter"].get("scatterPts") == 405, info_by_id["p5-scatter"])
    check("Activity chart 4 bars drawn", info_by_id["p2-activity-chart"].get("barPts") == 4, info_by_id["p2-activity-chart"])

    # ---------- static KPI text checks ----------
    kpis = page.evaluate(
        """() => {
            const out = {};
            document.querySelectorAll('[data-testid]').forEach(el => { out[el.getAttribute('data-testid')] = el.textContent.trim(); });
            return out;
        }"""
    )
    expected_kpis = {
        "p1-kpi-accounts": "30,000", "p1-kpi-default": "22.1%", "p1-kpi-limit": "NT$167,484", "p1-kpi-util": "37.3%",
        "p1-priority-accounts": "3,818", "p1-priority-default": "8.5%", "p1-priority-util": "4.0%", "p1-priority-headroom": "NT$274,539",
        "p2-dormant-accounts": "966", "p2-dormant-default": "35.9%", "p2-dormant-share": "3.2%",
        "p2-clean-accounts": "7,433", "p2-clean-default": "12.2%", "p2-clean-share": "25.6%",
        "p3-clean-accounts": "7,433", "p3-priority-accounts": "3,818", "p3-priority-default": "8.5%", "p3-priority-util": "4.0%",
        "p3-priority-headroom": "NT$274,539", "p3-phase1-accounts": "1,538", "p3-phase1-default": "6.8%",
        "p3-phase1-headroom": "NT$383,019", "p3-priority-bill": "NT$11,634",
        "p4-sep-auc": "0.769", "p4-within-cv-auc": "0.559", "p4-within-insample-auc": "0.593", "p4-within-r2": "0.0135",
        "grid-count": "405", "grid-positive": "64.9%", "grid-median": "NT$52,199", "grid-p5": "-NT$163,833",
        "grid-p95": "NT$453,972", "grid-worst": "-NT$190,779", "grid-best": "NT$809,122",
    }
    for key, exp in expected_kpis.items():
        got = kpis.get(key)
        check(f"KPI {key} = {exp}", got == exp, f"got={got!r}")

    # ---------- hover tests ----------
    # 1) Activity bar
    page.evaluate("document.getElementById('p2-activity-chart').scrollIntoView({block:'center', behavior:'instant'})")
    page.wait_for_timeout(400)
    bar = center_of_first_bar(page, "p2-activity-chart")
    print("INFO activity bar rect:", bar)
    txt = move_and_read(page, "p2-activity-chart", bar["x"], bar["y"]) if bar else None
    print("HOVER activity:", (txt or "")[:400])
    ok = bool(txt) and all(s in txt for s in ["Dormant", "Accounts: 966", "Share of portfolio: 3.2%", "Default rate: 35.9%", "Avg limit: NT$211,418"])
    check("Hover activity bar shows count/share/default/limit", ok, txt)

    # 2) Heatmap cell (300K+ x 1-10%)
    page.evaluate("document.getElementById('p3-heatmap').scrollIntoView({block:'center', behavior:'instant'})")
    page.wait_for_timeout(400)
    hm_cell = page.evaluate(
        """() => {
            const rows = window.__creditDashboard.DATA.heatmapClean;
            const clean = s => String(s).replace(/^\\d+\\s+/, '');
            const r = rows.find(x => clean(x.limit_band) === '300K+' && clean(x.utilization_band) === '1-10%');
            const box = document.querySelector('#p3-heatmap .nsewdrag').getBoundingClientRect();
            return {cell: r, x: box.x + (1 + 0.5) / 6 * box.width, y: box.y + (3 + 0.5) / 4 * box.height, box: {x: box.x, y: box.y, w: box.width, h: box.height}};
        }"""
    )
    print("INFO heatmap cell:", hm_cell["cell"])
    txt = move_and_read(page, "p3-heatmap", hm_cell["x"], hm_cell["y"])
    print("HOVER heatmap:", (txt or "")[:400])
    exp_acc = format(int(hm_cell["cell"]["accounts"]), ",")
    exp_dr = f"{float(hm_cell['cell']['default_rate_pct']):.1f}%"
    ok = bool(txt) and all(s in txt for s in ["300K+ / 1-10%", "Accounts: " + exp_acc, "Default rate: " + exp_dr])
    check("Hover heatmap cell shows accounts and default rate", ok, f"expected {exp_acc} / {exp_dr} :: {txt}")

    # 3) Scatter point (best net point, full Priority A)
    page.evaluate("document.getElementById('p5-scatter').scrollIntoView({block:'center', behavior:'instant'})")
    page.wait_for_timeout(400)
    sc = page.evaluate(
        """() => {
            const el = document.getElementById('p5-scatter');
            const tracesDom = el.querySelectorAll('.trace.scatter');
            let best = null;
            el.data.forEach((tr, ci) => { (tr.x || []).forEach((xv, pi) => { const yv = tr.y[pi]; if (!best || yv > best.y) best = {ci, pi, x: xv, y: yv}; }); });
            const grp = tracesDom[best.ci].querySelectorAll('.points .point')[best.pi];
            const r = grp.getBoundingClientRect();
            return {x: r.x + r.width / 2, y: r.y + r.height / 2, w: r.width, h: r.height, best, domTraces: tracesDom.length};
        }"""
    )
    print("INFO scatter best point:", sc)
    txt = move_and_read(page, "p5-scatter", sc["x"], sc["y"])
    print("HOVER scatter:", (txt or "")[:600])
    ok = bool(txt) and all(s in txt for s in [
        "Full Priority A sensitivity grid", "Activation rate: 20%", "Monthly headroom conversion: 2.5%",
        "Revenue yield: 3%", "LGD: 30%", "Cost per targeted account: NT$0", "Horizon: 6 months (fixed)",
        "Net contribution (6m): NT$809,122",
    ])
    check("Hover scatter point shows all six assumptions and net", ok, txt)

    # 4) Driver bar (separation, revolving_months)
    page.evaluate("document.getElementById('p4-separation-chart').scrollIntoView({block:'center', behavior:'instant'})")
    page.wait_for_timeout(400)
    bar = center_of_first_bar(page, "p4-separation-chart")
    print("INFO separation bar rect:", bar)
    txt = move_and_read(page, "p4-separation-chart", bar["x"], bar["y"]) if bar else None
    print("HOVER driver:", (txt or "")[:500])
    ok = bool(txt) and all(s in txt for s in [
        "revolving_months", "Revolving months (PAY=0, 0-6)", "LR chi-square: 2038.1", "Odds ratio: 0.64",
        "0.63–0.65", "LR p-value: 0.0 (as stored)", "Lower odds · OR 0.64",
    ])
    check("Hover driver bar shows OR, CI, p-value", ok, txt)

    # 5) Within-A bar (limit_300kplus)
    page.evaluate("document.getElementById('p4-within-chart').scrollIntoView({block:'center', behavior:'instant'})")
    page.wait_for_timeout(400)
    bar = center_of_first_bar(page, "p4-within-chart")
    txt = move_and_read(page, "p4-within-chart", bar["x"], bar["y"]) if bar else None
    print("HOVER within-A driver:", (txt or "")[:500])
    ok = bool(txt) and all(s in txt for s in ["limit_300kplus", "LR chi-square: 10.3", "df: 1", "p-value: 0.0013", "OR 0.67"])
    check("Hover within-A bar shows chi-square, df, p-value", ok, txt)

    # ---------- tables ----------
    tables = page.evaluate(
        """() => {
            const rows = id => Array.from(document.querySelectorAll('#' + id + ' tbody tr')).map(tr => Array.from(tr.cells).map(td => td.textContent.trim()));
            return {
                activity: rows('p2-activity-table'),
                coeff: rows('p4-coeff-table'),
                breakeven: rows('p5-breakeven-table'),
                power: rows('p6-power-table'),
                strata: rows('p6-strata-table'),
                sample: rows('p6-sample-table'),
                cuped: rows('p6-cuped-table'),
            };
        }"""
    )
    print("INFO coeff first row:", tables["coeff"][0] if tables["coeff"] else None)
    print("INFO coeff last row:", tables["coeff"][-1] if tables["coeff"] else None)
    check("Activity table 4 rows", len(tables["activity"]) == 4, len(tables["activity"]))
    check("Within-A coefficients table 9 rows", len(tables["coeff"]) == 9, len(tables["coeff"]))
    exp_coeff = [
        ["Utilization 1-3% (vs 5-10%)", "1.46", "1.10", "1.93", "0.0080", "Higher odds"],
        ["Utilization 3-5% (vs 5-10%)", "1.30", "0.94", "1.80", "0.1177", "Higher odds"],
        ["Married (vs single/other)", "1.22", "0.94", "1.58", "0.1368", "Higher odds"],
        ["University+ (vs below/unknown)", "1.12", "0.78", "1.62", "0.5418", "Higher odds"],
        ["Age (per 10 years)", "1.10", "0.93", "1.29", "0.2653", "Higher odds"],
        ["Male (vs female)", "0.99", "0.77", "1.26", "0.9168", "Lower odds"],
        ["No-consumption months (PAY=-2, 0-6)", "0.95", "0.90", "1.00", "0.0498", "Lower odds"],
        ["Positive-bill months (0-6)", "0.91", "0.82", "1.01", "0.0642", "Lower odds"],
        ["Limit >= NT$300K (vs 150K-300K)", "0.67", "0.52", "0.86", "0.0016", "Lower odds"],
    ]
    check("Within-A coefficients table matches expected rows", tables["coeff"] == exp_coeff, tables["coeff"])
    check("Break-even table 7 rows", len(tables["breakeven"]) == 7, len(tables["breakeven"]))
    check("Power table 4 rows at 50/50", len(tables["power"]) == 4, len(tables["power"]))
    print("INFO power table:", tables["power"])
    check("Strata table 6 rows", len(tables["strata"]) == 6, len(tables["strata"]))
    check("Strata table totals 1,538 accounts / 104 events", sum(int(r[2].replace(",", "")) for r in tables["strata"]) == 1538 and sum(int(r[3].replace(",", "")) for r in tables["strata"]) == 104, tables["strata"])
    check("Sample-size table 4 rows", len(tables["sample"]) == 4, len(tables["sample"]))
    print("INFO sample table:", tables["sample"])
    check("CUPED table 2 rows", len(tables["cuped"]) == 2, len(tables["cuped"]))
    print("INFO cuped table:", tables["cuped"])

    # ---------- risk grid / heatmap embedded values ----------
    grid_info = page.evaluate(
        """() => {
            const cells = Array.from(document.querySelectorAll('#p3-risk-grid .risk-cell')).map(c => c.textContent.replace(/\\s+/g, ' ').trim());
            const hm = document.getElementById('p3-heatmap').data[0];
            const zsum = hm.z.flat().reduce((a, b) => a + b, 0);
            const d = window.__creditDashboard.DATA;
            return {
                nCells: cells.length, cells,
                hmSum: zsum, hmRows: hm.y, hmCols: hm.x, hmZ: hm.z,
                riskSum: d.riskGrid.reduce((a, r) => a + r.accounts, 0),
                gridRows: d.sensitivityGrid.length,
                gridPos: d.sensitivityGrid.filter(r => r[8] === 1).length,
            };
        }"""
    )
    check("Risk grid 6 cells", grid_info["nCells"] == 6, grid_info["nCells"])
    check("Risk grid accounts sum 3,818", grid_info["riskSum"] == 3818, grid_info["riskSum"])
    check("Heatmap z sums 19,570 by design", grid_info["hmSum"] == 19570, grid_info["hmSum"])
    check("Heatmap rows/cols order", grid_info["hmRows"] == ["<50K", "50K-150K", "150K-300K", "300K+"] and grid_info["hmCols"] == ["~0%", "1-10%", "10-30%", "30-60%", "60-90%", "90%+"], (grid_info["hmRows"], grid_info["hmCols"]))
    print("INFO risk grid cells:", grid_info["cells"])
    check("Scatter grid 405 rows / 263 positive", grid_info["gridRows"] == 405 and grid_info["gridPos"] == 263, (grid_info["gridRows"], grid_info["gridPos"]))

    # ---------- what-if reproduction ----------
    whatif_raw = page.evaluate(
        """() => {
            const d = window.__creditDashboard;
            const out = {};
            ['Priority A - full', 'Priority A - 300K+ phase 1', 'Priority A - 150K-300K'].forEach(t => {
                const r = d.computeWhatIf(t, d.DATA.whatIfDefaults);
                out[t] = {net: r.net, netPer: r.netPerTargeted, responders: r.responders, monthly: r.monthlyIncremental, revenue: r.revenue, loss: r.loss, cost: r.cost};
            });
            return out;
        }"""
    )
    print("WHATIF raw:", json.dumps(whatif_raw, indent=1))
    exp_whatif = {
        "Priority A - full": {"net": 86874.2213, "netPer": 23, "responders": 572.7, "monthly": 2358429, "revenue": 283011, "loss": 100687, "cost": 95450},
        "Priority A - 300K+ phase 1": {"net": 75789.3334, "netPer": 49, "responders": 230.7, "monthly": 1325438, "revenue": 159053, "loss": 44813, "cost": 38450},
        "Priority A - 150K-300K": {"net": 16668.5441, "netPer": 7, "responders": 342.0, "monthly": 1032991, "revenue": 123959, "loss": 50290, "cost": 57000},
    }
    for t, exp in exp_whatif.items():
        got = whatif_raw[t]
        ok = (
            abs(got["net"] - exp["net"]) < 0.02
            and abs(got["netPer"] - exp["netPer"]) < 0.51
            and abs(got["responders"] - exp["responders"]) < 0.051
            and abs(got["monthly"] - exp["monthly"]) < 1.0
            and abs(got["revenue"] - exp["revenue"]) < 1.0
            and abs(got["loss"] - exp["loss"]) < 1.0
            and abs(got["cost"] - exp["cost"]) < 0.01
        )
        check("What-if formula Base matches for " + t, ok, got)

    # DOM default (300K+) cards
    def read_cards():
        return page.evaluate(
            """() => {
                const ids = ['wi-net', 'wi-net-per', 'wi-responders', 'wi-monthly', 'wi-revenue', 'wi-loss', 'wi-cost'];
                const out = {};
                ids.forEach(id => { out[id] = document.getElementById(id).textContent.trim(); });
                return out;
            }"""
        )

    cards = read_cards()
    print("WHATIF cards 300K+:", cards)
    check("Page 5 default cards 300K+", cards == {
        "wi-net": "NT$75,789", "wi-net-per": "NT$49", "wi-responders": "230.7", "wi-monthly": "NT$1,325,438",
        "wi-revenue": "NT$159,053", "wi-loss": "NT$44,813", "wi-cost": "NT$38,450",
    }, cards)

    page.select_option("#p5-target", "Priority A - full")
    page.wait_for_timeout(200)
    cards_full = read_cards()
    print("WHATIF cards full A:", cards_full)
    check("Page 5 cards full A", cards_full == {
        "wi-net": "NT$86,874", "wi-net-per": "NT$23", "wi-responders": "572.7", "wi-monthly": "NT$2,358,429",
        "wi-revenue": "NT$283,011", "wi-loss": "NT$100,687", "wi-cost": "NT$95,450",
    }, cards_full)
    chart5_full = page.evaluate("document.getElementById('p5-scenario-chart').data[0].y")
    check("Page 5 frozen scenario chart follows target (full A)", chart5_full == [-190779, 86874, 809122], chart5_full)

    page.select_option("#p5-target", "Priority A - 150K-300K")
    page.wait_for_timeout(200)
    cards_150 = read_cards()
    print("WHATIF cards 150K-300K:", cards_150)
    check("Page 5 cards 150K-300K", cards_150 == {
        "wi-net": "NT$16,669", "wi-net-per": "NT$7", "wi-responders": "342.0", "wi-monthly": "NT$1,032,991",
        "wi-revenue": "NT$123,959", "wi-loss": "NT$50,290", "wi-cost": "NT$57,000",
    }, cards_150)
    chart5_150 = page.evaluate("document.getElementById('p5-scenario-chart').data[0].y")
    check("Page 5 frozen scenario chart follows target (150K-300K)", chart5_150 == [-115873, 16669, 346142], chart5_150)

    # slider test
    page.evaluate(
        """() => {
            const s = document.getElementById('sl-act');
            s.value = '0.20';
            s.dispatchEvent(new Event('input', {bubbles: true}));
        }"""
    )
    page.wait_for_timeout(200)
    cards_sl = read_cards()
    label_act = page.evaluate("document.getElementById('sl-act-val').textContent.trim()")
    check("Slider updates label to 20.0%", label_act == "20.0%", label_act)
    check("Slider changes what-if net (150K-300K, act 20%)", cards_sl["wi-net"] != "NT$16,669", cards_sl)
    chart5_after_slider = page.evaluate("document.getElementById('p5-scenario-chart').data[0].y")
    check("Frozen scenario chart does not move with sliders", chart5_after_slider == [-115873, 16669, 346142], chart5_after_slider)
    print("WHATIF after activation slider=0.20 (150K-300K):", cards_sl)

    page.click("#p5-reset")
    page.wait_for_timeout(200)
    cards_reset = read_cards()
    reset_target = page.evaluate("document.getElementById('p5-target').value")
    reset_act = page.evaluate("document.getElementById('sl-act').value")
    check("Reset restores target 300K+ and Base cards", reset_target == "Priority A - 300K+ phase 1" and reset_act == "0.15" and cards_reset == {
        "wi-net": "NT$75,789", "wi-net-per": "NT$49", "wi-responders": "230.7", "wi-monthly": "NT$1,325,438",
        "wi-revenue": "NT$159,053", "wi-loss": "NT$44,813", "wi-cost": "NT$38,450",
    }, (reset_target, reset_act, cards_reset))

    # ---------- page 1 target dropdown ----------
    def read_p1():
        return page.evaluate(
            """() => ({
                down: document.getElementById('p1-sc-down').textContent.trim(),
                base: document.getElementById('p1-sc-base').textContent.trim(),
                up: document.getElementById('p1-sc-up').textContent.trim(),
                chart: document.getElementById('p1-scenario-chart').data[0].y,
            })"""
        )

    p1_default = read_p1()
    check("Page 1 default 300K+ cards/chart", p1_default == {"down": "-NT$73,169", "base": "NT$75,789", "up": "NT$470,424", "chart": [-73169, 75789, 470424]}, p1_default)
    page.select_option("#p1-target", "Priority A - full")
    page.wait_for_timeout(250)
    p1_full = read_p1()
    check("Page 1 full A cards/chart", p1_full == {"down": "-NT$190,779", "base": "NT$86,874", "up": "NT$809,122", "chart": [-190779, 86874, 809122]}, p1_full)
    page.select_option("#p1-target", "Priority A - 150K-300K")
    page.wait_for_timeout(250)
    p1_150 = read_p1()
    check("Page 1 150K-300K cards/chart", p1_150 == {"down": "-NT$115,873", "base": "NT$16,669", "up": "NT$346,142", "chart": [-115873, 16669, 346142]}, p1_150)
    page.select_option("#p1-target", "Priority A - 300K+ phase 1")
    page.wait_for_timeout(250)

    # ---------- page 6 target dropdown ----------
    p6_ids = [
        "p6-180-mde", "p6-180-base", "p6-180-power", "p6-180-req", "p6-180-short", "p6-180-shortpct",
        "p6-90-mde", "p6-90-base", "p6-90-power", "p6-90-req", "p6-90-short", "p6-90-shortpct",
        "p6-be-spend", "p6-be-act", "p6-cuped-var", "p6-cuped-mde",
    ]

    def read_p6():
        return page.evaluate(
            """(ids) => {
                const out = {};
                ids.forEach(id => { const el = document.getElementById(id); out[id] = el ? el.textContent.trim() : null; });
                out.callout = document.getElementById('p6-callout-text').textContent.trim();
                return out;
            }""",
            p6_ids,
        )

    p6_default = read_p6()
    print("PAGE6 300K+:", {k: v for k, v in p6_default.items() if k != "callout"})
    exp_p6_300 = {
        "p6-180-mde": "NT$9,273", "p6-180-base": "NT$5,171", "p6-180-power": "34.6%", "p6-180-req": "4,947", "p6-180-short": "3,409", "p6-180-shortpct": "222%",
        "p6-90-mde": "NT$5,923", "p6-90-base": "NT$2,585", "p6-90-power": "23.1%", "p6-90-req": "8,073", "p6-90-short": "6,535", "p6-90-shortpct": "425%",
        "p6-be-spend": "NT$1,740", "p6-be-act": "5.0%", "p6-cuped-var": "4.0%", "p6-cuped-mde": "NT$5,803",
    }
    check("Page 6 default 300K+ cards", all(p6_default[k] == v for k, v in exp_p6_300.items()), {k: p6_default[k] for k in exp_p6_300})

    page.select_option("#p6-target", "Priority A - full")
    page.wait_for_timeout(250)
    p6_full = read_p6()
    print("PAGE6 full A:", {k: v for k, v in p6_full.items() if k != "callout"})
    exp_p6_full = {
        "p6-180-mde": "NT$4,835", "p6-180-base": "NT$3,706", "p6-180-power": "57.4%", "p6-180-req": "6,499", "p6-180-short": "2,681", "p6-180-shortpct": "70%",
        "p6-90-mde": "NT$2,972", "p6-90-base": "NT$1,853", "p6-90-power": "41.6%", "p6-90-req": "9,823", "p6-90-short": "6,005", "p6-90-shortpct": "157%",
        "p6-be-spend": "NT$1,940", "p6-be-act": "7.9%", "p6-cuped-var": "8.0%", "p6-cuped-mde": "NT$2,850",
    }
    check("Page 6 full A cards", all(p6_full[k] == v for k, v in exp_p6_full.items()), {k: p6_full[k] for k in exp_p6_full})

    page.select_option("#p6-target", "Priority A - 150K-300K")
    page.wait_for_timeout(250)
    p6_150 = read_p6()
    print("PAGE6 150K-300K:", {k: v for k, v in p6_150.items() if k != "callout"})
    check("Page 6 150K-300K shows N/A text in all 16 cards", all(p6_150[k] == NA_TEXT for k in p6_ids), {k: p6_150[k] for k in p6_ids})
    check("Page 6 150K-300K callout shows N/A text", NA_TEXT in p6_150["callout"], p6_150["callout"])
    p6_tables_static = page.evaluate(
        """() => ({
            power: document.querySelectorAll('#p6-power-table tbody tr').length,
            strata: document.querySelectorAll('#p6-strata-table tbody tr').length,
            sample: document.querySelectorAll('#p6-sample-table tbody tr').length,
            cuped: document.querySelectorAll('#p6-cuped-table tbody tr').length,
        })"""
    )
    check("Page 6 reference tables stay static under target change", p6_tables_static == {"power": 4, "strata": 6, "sample": 4, "cuped": 2}, p6_tables_static)

    page.select_option("#p6-target", "Priority A - 300K+ phase 1")
    page.wait_for_timeout(250)
    p6_back = read_p6()
    check("Page 6 restores 300K+ cards after N/A", all(p6_back[k] == v for k, v in exp_p6_300.items()), {k: p6_back[k] for k in exp_p6_300})

    # ---------- screenshots ----------
    page.evaluate("window.scrollTo(0, 0)")
    page.evaluate("document.querySelector('.site-header').style.visibility = 'hidden'")
    page.wait_for_timeout(300)
    for i in range(1, 8):
        loc = page.locator(f"#page-{i}")
        loc.scroll_into_view_if_needed()
        page.wait_for_timeout(250)
        loc.screenshot(path=str(SHOTS / f"page-{i}.png"))
    page.evaluate("document.querySelector('.site-header').style.visibility = ''")
    page.evaluate("window.scrollTo(0, 0)")
    page.wait_for_timeout(300)
    page.screenshot(path=str(SHOTS / "full.png"), full_page=True)

    browser.close()

# ---------- final summary ----------
passed = sum(1 for _, ok, _ in checks if ok)
failed = [c for c in checks if not c[1]]
print("=" * 60)
print(f"CHECKS: {passed}/{len(checks)} passed; failures: {len(failed)}")
for name, _, detail in failed:
    print("FAILED:", name, "::", detail)
print("console errors:", len([m for m in console_msgs if m[0] == "error"]))
print("page errors:", len(page_errors))
print("requests:", sorted(set(requests)))
print("failed requests:", failed_requests)
sys.exit(1 if failed else 0)
