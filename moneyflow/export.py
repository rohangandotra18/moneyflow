"""Save a report as PDF or CSV in the Downloads folder."""
import csv, io, re
from pathlib import Path
from .analysis import LABEL, money, pct, reading_change


VALUE = {"price_earnings": "price to profit", "value_sales": "company value to sales", "value_profit": "company value to operating income", "cash_yield": "free cash flow as a share of market value",
         "value_sales_next": "company value to estimated sales", "value_profit_next": "company value to estimated operating income"}


def _val(r):
    return money(r["value"], "EUR " if r["unit"] == "EUR" else "$") if r["unit"] in ("USD", "EUR") else f"{r['value']:,.1f}%" if r["unit"] == "%" else f"{r['value']:,.0f} {r['unit']}"


def career_rows(rep):
    out = [("section", "item", "detail", "value", "unit", "source")]
    for b in rep["bets"]:
        out.append(("best bets", b["name"], "; ".join(b["why"]), b["score"], "out of 100", "this app"))
        for k, n, u in (("pay", "typical yearly pay", "USD"), ("low", "lower-paid tenth", "USD"), ("high", "higher-paid tenth", "USD"), ("jobs", "people employed", "people")):
            if b.get(k):
                out.append(("pay", b["name"], n, b[k], u, "US Bureau of Labor Statistics" if b.get("year") else "BLS file you added"))
        if b["openings_year"] is not None:
            out.append(("hiring", b["name"], f"job ads in {b['sector']}, change on a year ago", round(b["openings_year"], 1), "%", "Indeed Hiring Lab"))
    for m in rep["majors"]:
        if h := m.get("per_hire"):
            src = "this app, from Census PSEO and BLS JOLTS, " + h["month"]
            out += [("openings per hire", m["name"], "industries its graduates go into", round(h["ratio"], 2), "openings per person hired", src), ("openings per hire", "all US employers", "", round(h["all"], 2), "openings per person hired", src)]
            out += [("openings per hire", m["name"], f"{x['name']}, {x['share']:.0f}% of graduates", round(x["ratio"], 2), "openings per person hired", src) for x in h["industries"]]
        for k, n, u in (("pay1", "pay one year after graduating", "USD"), ("pay4", "pay four years after graduating", "USD"), ("unemployed", "recent graduates unemployed", "%"), ("underemployed", "recent graduates in jobs that need no degree", "%")):
            if m.get(k) is not None:
                out.append(("major", m["name"], n, round(m[k], 1), u, "College Scorecard" if u == "USD" else "New York Fed"))
    out += [("worth adding", str(g.get("name", g)) if isinstance(g, dict) else str(g), "", "", "", "O*NET") for g in rep["gaps"]]
    return out


def rows(rep):
    if rep.get("kind") == "career":
        return career_rows(rep)
    out = [("section", "item", "company_or_sector", "period", "value", "earlier_value", "low", "high", "unit", "source")]
    for f in rep.get("flows", []):
        out.append(("flow", f["label"], rep["name"], f"12 months to {rep.get('end') or 'latest filing'}", f["now"], f["before"], "", "", "USD", "SEC filings"))
    for s in rep.get("sectors", []):
        for m, (a, b) in s["flows"].items():
            out.append(("sector flow", LABEL[m], s["sector"], f"12 months ending around {rep['quarter']}" if rep.get("quarter") else "last 12 months", a, b, "", "", "USD", "SEC filings"))
    for m in rep.get("movers", []):
        out.append(("company change", m["label"], m["name"], f"12 months to {m['end']}", m["now"], m["before"], "", "", "USD", "SEC filings"))
    for m, f in rep.get("forecasts", {}).items():
        for q in f["quarters"]:
            out.append(("estimate, quarter", LABEL[m], rep["name"], q["end"], q["base"], "", q["low"], q["high"], "USD", "this app"))
    for m, f in list(rep.get("forecasts", {}).items()) + list((rep.get("estimates") or {}).items()):
        for y, n in zip(f["years"], [f"12 months to {y['end']}" for y in f["years"]] if f["years"][0].get("end") else ("next 12 months", "12 months after")):
            out.append(("estimate, year", LABEL[m], rep["name"], n, y["base"], "", y["low"], y["high"], "USD", "this app"))
    for c in rep.get("chances") or []:
        if c["good"]:
            out.append(("chance", c["label"], rep["name"], f"four quarters after {c['end']}", round(100 * c["chance"]), "", "", "", "%", "this app"))
    out += [("older data", "newest figures end", x["name"], x["end"], x["quarters"], "", "", "", "quarters behind", "SEC filings") for x in rep.get("older") or []]
    v, fu = rep.get("valuation") or {}, rep.get("funds") or {}
    if v.get("market_cap"):
        out.append(("valuation", "market value", rep["name"], v["price_date"], v["market_cap"], "", "", "", "USD", "your price" if v["price_date"] == "your price" else {"your file": "your file", "insider report": "price in an insider's trade report (SEC)"}.get(v.get("price_source"), "SEC price files")))
        out += [("valuation", VALUE[k], rep["name"], v["price_date"], x, "", "", "", "%" if k == "cash_yield" else "times", "this app") for k, x in v["measures"].items() if x is not None]
    if "detail" in fu:
        out.append(("fund managers", "net shares bought, at the latest price", rep["name"], f"{fu['before']} to {fu['period']}", fu["net"], "", "", "", "USD", "SEC 13F reports"))
        out += [("fund managers", k, m, fu["period"], n * fu["price"], "", "", "", "USD", "SEC 13F reports") for k in ("bought", "sold") for m, n in fu["detail"][k]]
    for x in fu.get("sectors", []):
        out.append(("fund managers", "net shares bought, at the latest price", x["sector"], f"{fu['before']} to {fu['period']}", x["net"], "", "", "", "USD", "SEC 13F reports"))
    for k, n in (("news", "tone of US economic news (San Francisco Fed index)"), ("consumers", "US consumer sentiment (University of Michigan, 1966 = 100)")):
        if x := (rep.get("sentiment") or {}).get(k):
            out.append(("sentiment", n, "United States", x["date"], x["now"], x["year"], "", "", "index", x["url"]))
    out += [("older data, not in totals", w, f"{g['companies']} companies", f"12 months ending around {g['end']}", g[k][0], g[k][1], "", "", "USD", "SEC filings") for g in rep.get("older_groups") or [] for k, w in (("invest", "invested"), ("sales", "sales"))]
    if g := rep.get("smaller"):
        out += [("smaller companies, not in totals", w, f"{g['companies']} companies", f"calendar year {g['year']}", g[k][0], g[k][1], "", "", "USD", "SEC filings") for k, w in (("sales", "sales"), ("invest", "invested"), ("buybacks", "share buybacks"))]
    if x := rep.get("economy"):
        when, h, g = f"12 months to {x['end']}", x["households"], x["government"]
        groups = [("net borrowing", x["borrowers"])] + [(f"net buying: {m['name']}", m["buyers"]) for m in x["markets"]] + [("households", [h[k] for k in ("income", "taxes", "spending", "saving")]), ("where households put new savings", h["put"]),
                  ("US government", list(g.values())), ("foreign investors' net buying", x["foreign"]), ("investment by all US businesses", list(x["business"].values())), ("net new lending", [x["private_credit"]])]
        out += [("whole economy", n, r["name"], when, r["now"], r["before"], "", "", "USD", x["url"]) for n, rs in groups for r in rs]
    if (m := rep.get("mood")) and "share" in m:
        out += [("public posts", n, rep.get("name", "Whole market"), f"{m['from']} to {m['to']}", m[k], "", "", "", "posts", ", ".join(s["source"] for s in m["sources"])) for k, n in (("read", "posts checked"), ("positive", "favorable"), ("neutral", "no clear opinion"), ("negative", "unfavorable"))]
    if ins := rep.get("insiders"):
        out += [("company insiders", f"shares {k}", rep.get("name", "Whole market"), ins["period"], ins[k], ins[k + "_before"], "", "", "USD", "SEC Form 4 reports") for k in ("bought", "sold")]
    for r in rep.get("readings", []) + rep.get("macro", []):
        out.append(("dollars" if r["kind"] == "dollars" else "signal", r["label"], rep.get("name", ""), r["period"] + (" [older data]" if r.get("old") else ""), r["value"], r["prev"], "", "", r["unit"], r["url"]))
        for i in r["items"]:
            out.append(("detail", i["name"], r["label"], i.get("date", ""), i.get("amount"), "", "", "", i.get("unit", "USD" if i.get("amount") else ""), i.get("url", "")))
    return out


def _safe(c):       # stop spreadsheet programs from running text that came from the internet as a formula
    return "'" + c if isinstance(c, str) and c[:1] in "=+-@\t\r" else c


def to_csv(rep):
    b = io.StringIO()
    csv.writer(b).writerows([[_safe(c) for c in r] for r in rows(rep)])
    return b.getvalue().encode("utf-8-sig")


def to_pdf(rep):
    from fpdf import FPDF
    clean = lambda s: str(s).replace("“", '"').replace("”", '"').replace("’", "'").replace("–", "-").replace("—", "-").replace("€", "EUR ").encode("latin-1", "replace").decode("latin-1")
    p = FPDF()
    p.set_auto_page_break(True, 15)
    p.add_page()
    def line(t, size=10, bold=False, gap=1):
        p.set_font("Helvetica", "B" if bold else "", size)
        p.multi_cell(0, size * .5, clean(t), new_x="LMARGIN", new_y="NEXT")
        p.ln(gap)
    def table(head, body, widths):
        p.set_font("Helvetica", "", 8.5)
        with p.table(col_widths=widths, text_align=["LEFT"] + ["RIGHT"] * (len(head) - 1), borders_layout="HORIZONTAL_LINES", line_height=5) as t:
            for r in [head] + body:
                row = t.row()
                for c in r:
                    row.cell(clean(c))
        p.ln(4)
    if rep.get("kind") == "career":
        usd = lambda v: f"${v:,.0f}" if v else "-"
        line("Career insights", 18, True)
        line(f"Made {rep['at'][:10]}", 9, gap=3)
        for f in rep["findings"]:
            line("- " + f)
        p.ln(3)
        line("Best bets", 12, True)
        table(["Job", "Score", "Typical pay", "Job ads, year"], [[b["name"], str(b["score"]), usd(b["pay"]), "-" if b["openings_year"] is None else f"{b['openings_year']:+.0f}%"] for b in rep["bets"][:10]], (46, 14, 20, 20))
        if rep["majors"]:
            line("Majors", 12, True)
            table(["Major", "Pay after 1 year", "Pay after 4 years"], [[m["name"], usd(m["pay1"]), usd(m["pay4"])] for m in rep["majors"]], (50, 25, 25))
        if rep["gaps"]:
            line("Skills these employers often ask for that the resume does not mention", 12, True)
            line(", ".join(rep["gaps"]), gap=3)
        for r in rep["review"]:
            line("- " + (r if isinstance(r, str) else r.get("text", "")))
        line("Guidance, not a hiring prediction. Sources: O*NET 31.1 by USDOL/ETA (CC BY 4.0, modified), Indeed Hiring Lab (CC BY 4.0), Census Bureau, Bureau of Labor Statistics, New York Fed, College Scorecard, NCES.", 8)
        return bytes(p.output())
    chg = lambda a, b: "" if pct(a, b) is None else f"{pct(a, b):+.0f}%"
    line(rep.get("name", "Whole market"), 18, True)
    line(f"Money-flow report, {rep['at'][:10]}", 9, gap=3)
    for f in rep["findings"]:
        line("- " + f)
    p.ln(3)
    if rep.get("flows"):
        line("Money in and out, last 12 months", 12, True)
        table(["Item", "Amount", "Year before", "Change"], [[f["label"], money(f["now"]), money(f["before"]) if f["before"] is not None else "", chg(f["now"], f["before"])] for f in rep["flows"]], (46, 20, 20, 14))
    if rep.get("sectors"):
        line("Company investment by sector, last 12 months", 12, True)
        table(["Sector", "Invested", "Year before", "Share", "Share change"], [[s["sector"], money(s["invest"]), money(s["invest_before"]), f"{s['share']:.1f}%", f"{s['share_change']:+.1f}"] for s in rep["sectors"]], (36, 18, 18, 12, 16))
    est = list(rep.get("forecasts", {}).items()) + list((rep.get("estimates") or {}).items())
    if est:
        line("Estimates, next 12 months", 12, True)
        table(["Item", "Low", "Base", "High"], [[LABEL[m], *(money(f["years"][0][k]) for k in ("low", "base", "high"))] for m, f in est], (40, 20, 20, 20))
        line("Made by this app from filed history. They are not analyst consensus.", 8, gap=3)
    good = [c for c in rep.get("chances") or [] if c["good"]]
    if good:
        line("Chances over the next four quarters", 12, True)
        table(["Question", "Chance", "Usual"], [[c["label"], f"{100 * c['chance']:.0f}%", f"{100 * c['usual']:.0f}%"] for c in good], (60, 20, 20))
    v, fu = rep.get("valuation") or {}, rep.get("funds") or {}
    if v.get("market_cap"):
        line(f"Valuation at ${v['price']:,.2f} a share ({v['price_date']})", 12, True)
        f1 = lambda x, k: "" if x is None else f"{x:.1f}" + ("%" if k == "cash_yield" else "x")
        table(["Measure", rep["ticker"], "Sector middle"], [["Market value", money(v["market_cap"]), ""]] + [[VALUE[k][0].upper() + VALUE[k][1:], f1(x, k), f1(v["peers"].get(k), k)] for k, x in v["measures"].items() if x is not None], (50, 25, 25))
    if fu.get("sectors") and len(fu["sectors"]) > 1:
        line(f"Fund managers' net buying, {fu['before']} to {fu['period']}", 12, True)
        table(["Sector", "Net", "Held"], [[x["sector"], money(x["net"]), money(x["held"])] for x in fu["sectors"]], (50, 25, 25))
    elif "detail" in fu:
        line(f"Fund managers' biggest changes, {fu['before']} to {fu['period']}", 12, True)
        table(["Manager", "Change"], [[m, money(n * fu["price"])] for k in ("bought", "sold") for m, n in fu["detail"][k][:5]], (70, 30))
    if x := rep.get("economy"):
        line(f"The whole US economy, 12 months to {x['end']}", 12, True)
        for n, rs in [("Who borrowed, after repayments", x["borrowers"])] + [(f"Who bought or sold: {m['name']}", m["buyers"]) for m in x["markets"]] + [("Where households put new savings", x["households"]["put"])]:
            table([n, "Net", "Year before"], [[r["name"], money(r["now"]), money(r["before"])] for r in rs], (50, 25, 25))
        line("From the Federal Reserve's Financial Accounts. Households also include nonprofits.", 8)
    rs = rep.get("readings", []) + rep.get("macro", [])
    if rs:
        line("Other money flows and signals", 12, True)
        table(["Measure", "Value", "Change", "Period"], [[r["label"], _val(r), reading_change(r), r["period"] + (" (older data)" if r.get("old") else "")] for r in rs], (40, 20, 10, 30))
    if rep.get("inside"):
        line("Left out of the totals because a parent company already includes them: " + ", ".join(f"{x['name']} (in {x['parent']})" for x in rep["inside"]) + ".")
    if rep.get("older") and rep.get("kind") != "company":
        line(f"Left out of the totals because their newest figures are older: {', '.join(x['name'] + ' (' + x['end'] + ')' for x in rep['older'][:40])}{' and ' + str(len(rep['older']) - 40) + ' more' if len(rep['older']) > 40 else ''}.", 8)
    if rep.get("coverage"):
        line(rep["coverage"], 8)
    line("Information only, not investment advice. Sources: SEC, USAspending and the services named above.", 8)
    return bytes(p.output())


def save(rep, kind):
    d = Path.home() / "Downloads"
    d.mkdir(exist_ok=True)
    stem = re.sub(r"[^A-Za-z0-9]+", "-", ("Career" if rep.get("kind") == "career" else rep.get("name", "Whole market"))).strip("-")[:50] + ("-insights-" if rep["kind"] == "career" else "-money-flow-") + f"{rep['at'][:10]}"
    f, n = d / f"{stem}.{kind}", 1
    while f.exists():
        n += 1
        f = d / f"{stem}-{n}.{kind}"
    f.write_bytes(to_pdf(rep) if kind == "pdf" else to_csv(rep))
    return f
