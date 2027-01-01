"""Every sentence of a report's summary. The app writes them from checked figures, so each one names whose figure it is, over what
period and out of what total. The built-in AI only chooses which to lead with: it cannot reword them, join them or add a cause."""
import datetime as dt, re
from . import economy

SMALL = {"of", "and", "the", "for", "de", "in"}
END = re.compile(r"[\s,]+(?:inc|corp|corporation|co|company|ltd|plc|llc|l\.? ?p|n\.? ?v|s\.? ?a|a[./ ]?s|ag|aktiengesellschaft|s\.a\.b\. de c\.v|public limited|holdings?|/[a-z]+/?)\.?$", re.I)


def nice(name, ticker=""):
    """'AMAZON COM INC' reads as Amazon."""
    n = name.strip()
    while (m := END.sub("", n).strip(" ,")) != n and m:
        n = m
    n = re.sub(r"(?:\s+|\.)com$", "", n, flags=re.I)
    n = re.sub(r"\s*&$", "", n) or name
    if n.isupper():
        tick = ticker.upper()
        n = " ".join(w if "&" in w and len(w) > 1 or len(w) <= 4 and tick.startswith(w) and len(w) > 1 or len(w) <= 4 and not re.search(r"[AEIOUY]", w) else w.lower() if w.lower() in SMALL and i else w.capitalize() for i, w in enumerate(n.split()))
    return re.sub(r"\b(?:Jpmorgan|Pepsico|Iamgold|Blackrock|Paypal|Fedex|Conocophillips|Unitedhealth|Mcdonalds|Astrazeneca)\b", lambda m: OWN[m[0]], n)


OWN = {x.capitalize(): x for x in ("JPMorgan", "PepsiCo", "IAMGOLD", "BlackRock", "PayPal", "FedEx", "ConocoPhillips", "UnitedHealth", "McDonalds", "AstraZeneca")}


def day(s):
    """'2026-09-30' reads as September 30, 2026."""
    try:
        d = dt.date.fromisoformat(s)
        return f"{d:%B} {d.day}, {d.year}"
    except (TypeError, ValueError):
        return s


def days(text):
    return re.sub(r"\b\d{4}-\d\d-\d\d\b", lambda m: day(m[0]), text)


def quarter(s):
    """'2026 Q3' reads as the third quarter of 2026."""
    m = re.fullmatch(r"(\d{4}) ?Q([1-4])", s or "")
    return f"the {('first', 'second', 'third', 'fourth')[int(m[2]) - 1]} quarter of {m[1]}" if m else s


def by(now, old):
    """How a figure compares with the one before it, with both ends shown when a percentage would mislead."""
    from .analysis import money, pct
    p = pct(now, old)
    if p is None or old == 0:
        return "" if not old or old == now else f", against {money(old)} the year before"
    if p > 300:
        return f", up from {money(old)} the year before"
    return ", about the same as the year before" if abs(p) < .5 else f", {'up' if p > 0 else 'down'} {abs(p):.0f}% on the year before"


def _way(now, old):
    return 0 if not old or abs(now - old) < .005 * abs(old) else 1 if now > old else -1


def _funds(f, what):
    from .analysis import money
    span = f"Between {day(f['before'])} and {day(f['period'])}"
    return f"{span}, fund managers together {'bought' if f['net'] > 0 else 'sold'} {money(abs(f['net']))} more of {what} shares than they {'sold' if f['net'] > 0 else 'bought'}."


def _insiders(i, whose, wide=False):
    from .analysis import money
    if not i or not (i["bought"] or i["sold"]):
        return []
    does = [f"{w} {money(i[w])}" if i[w] else f"{w} none" for w in ("sold", "bought")]
    if not i["sold"]:
        does.reverse()
    n = f"In {quarter(i['period'])}, {whose} directors and officers {does[0]} of their own shares on the market and {does[1]}."
    if i["planned"] > .2 * i["sold"]:
        n += f" Of the sales, {money(i['planned'])} followed plans set in advance."
    return [(n + (" Insiders are often paid in shares, so they usually sell more than they buy." if wide else ""), _way(i["bought"], i["sold"]) if i["bought"] > i["sold"] else 0)]


def _long(d):
    d = dt.date.fromisoformat(d)
    return f"{d:%B} {d.day}, {d.year}"


def tone_lines(s):
    """What two measured indexes say about the mood on the US economy."""
    f, n, c = [], (s or {}).get("news"), (s or {}).get("consumers")
    move = lambda a, b, gap: "little changed from" if abs(a - b) < gap else "up from" if a > b else "down from"
    if c:
        year = f", and {move(c['now'], c['year'], 1)} {c['year']:.1f} a year earlier" if c.get("year") else ""
        f.append((f"US consumer sentiment, surveyed by the University of Michigan, was {c['now']:.1f} in {dt.date.fromisoformat(c['date']):%B %Y}, {move(c['now'], c['month'], 1)} {c['month']:.1f} the month before{year}.", 1 if c["now"] - c["month"] >= 1 else -1 if c["month"] - c["now"] >= 1 else 0))
    if n:
        f.append((f"US newspapers' economic coverage on {_long(n['date'])} was more positive than on {n['above']:.0f}% of days since {n['since']}, by the San Francisco Fed's index.", 1 if n["above"] >= 60 else -1 if n["above"] <= 40 else 0))
    return f


def mood_line(m, name):
    if not m or not m["about"]:
        return []
    where = " and ".join(filter(None, [", ".join(s["source"] for s in m["sources"][:-1]), m["sources"][-1]["source"]]))
    n = m["positive"] + m["negative"]
    if "share" not in m:
        return []
    return [(f"In a sample of {m['read']} public posts, {n} gave an opinion of {name}: {m['positive']} favorable and {m['negative']} unfavorable. They came from {where}, whose users are not a cross-section of the public or of investors. The built-in AI misjudges some posts and misses more praise than complaints, so treat the counts as a rough guide.", 0)]


def _readings(rs, limit=5):
    """Dollar measures and counts from outside sources, each with its own period and any warning that belongs to it."""
    from .analysis import money, pct
    out = []
    for r in rs:
        if r.get("old") or r["unit"] not in ("USD", "EUR") or r["value"] <= 0:       # below zero: contracts cancelled outweighed new ones
            continue
        if r["label"].startswith("Amount sold in the notices"):
            continue            # only the few notices listed, so not a total
        cur = "€" if r["unit"] == "EUR" else "$"
        p = pct(r["value"], r["prev"])
        ch = "" if p is None else f", {'up' if p > 0 else 'down'} from {money(r['prev'], cur)}" if abs(p) >= .5 else ", about the same as before"
        out.append((f"{r['label']}: {money(r['value'], cur)}{ch} ({days(r['period'])}).", 0 if p is None or abs(p) < .5 else 1 if p > 0 else -1))
    return out[:limit]


def market(r):
    from .analysis import INVEST, money
    f, ss = [], [s for s in r["sectors"] if s["companies"] >= 3]
    n = r["companies"]
    span = f"over the 12 months ending around {day(r['quarter'])}" if r.get("quarter") else "over the last 12 months"
    if ss:
        a, b, top = ss[0], ss[-1], max(ss, key=lambda s: s["invest"])
        f.append((f"Of all the investment by the {n:,} companies in this report, the share made by {a['sector'].lower()} companies grew the most: up {a['share_change']:.1f} points to {a['share']:.0f}%. They invested {money(a['invest'])} {span}{by(a['invest'], a['invest_before'])}.", 1))
        fell = "They invested less than the year before" if b["invest"] < b["invest_before"] else "They still invested more than the year before, but others grew faster"
        f.append((f"The share of this report's investment made by {b['sector'].lower()} companies fell the most, down {abs(b['share_change']):.1f} points to {b['share']:.0f}%. {fell}: {money(b['invest'])}, against {money(b['invest_before'])}.", -1))
        if top is not a:
            f.append((f"{top['sector']} companies invested the most in dollars: {money(top['invest'])}, or {top['share']:.0f}% of the investment in this report.", _way(top["invest"], top["invest_before"])))
        now, old = sum(s["invest"] for s in r["sectors"]), sum(s["invest_before"] for s in r["sectors"])
        f.insert(0, (f"The {n:,} companies in this report invested {money(now)} in equipment, research and acquisitions {span}{by(now, old)}.", _way(now, old)))
    up = next((m for m in r["movers"] if m["metric"] in INVEST and m["change"] > 0), None)
    dn = next((m for m in r["movers"] if m["metric"] in INVEST and m["change"] < 0 and m["now"] > 0), None)
    for m, w in ((up, "increase"), (dn, "drop")):
        if m:
            f.append((f"The biggest single {w} in investment was at {nice(m['name'], m['ticker'])}: {m['label'].lower()} went from {money(m['before'])} to {money(m['now'])}.", 1 if m is up else -1))
    ch = {c["metric"]: c for c in r["channels"]}
    if "buybacks" in ch and "dividends" in ch:
        a, o = (ch["buybacks"][k] + ch["dividends"][k] for k in ("now", "before"))
        f.append((f"The {n:,} companies in this report paid {money(a)} to shareholders through buybacks and dividends{by(a, o)}.", _way(a, o)))
    if "debt_issued" in ch and "debt_repaid" in ch:
        a, o = (ch["debt_issued"][k] - ch["debt_repaid"][k] for k in ("now", "before"))
        f.append((f"Across the companies in this report, leaving out banks, insurers and investment firms, new long-term borrowing {'exceeded' if a > 0 else 'fell short of'} repayments by {money(abs(a))}, against {money(o)} the year before.", _way(a, o)))
    fu = r.get("funds")
    if fu and len(fu["sectors"]) > 1:
        a, b = fu["sectors"][0], fu["sectors"][-1]
        for x, w in ((a, 1), (b, -1)):
            if x["net"] * w > 0:
                f.append((_funds({**x, "before": fu["before"], "period": fu["period"]}, x["sector"].lower()), w))
    f += economy.lines(r.get("economy")) + _insiders(r.get("insiders"), "the companies'", True) + tone_lines(r.get("sentiment")) + mood_line(r.get("mood"), "the stock market or the economy")
    return f


def _range_note(est):
    if est.get("year_widened", 1) > 1.05:
        return " The range is extra wide because this company's past results often fell outside narrower ones."
    if est.get("year_coverage") is not None:
        return f" In past tests, ranges like this one held the real result {est['year_coverage'] * 100:.0f}% of the time."
    return ""


def older_line(o):
    """Said first when a company's own figures are behind the rest."""
    x = (o.get("older") or [None])[0]
    if not x or o["kind"] != "company":
        return ""
    return f"Older data: the newest figures on file for {nice(o['name'], o.get('ticker') or '')} end on {day(x['end'])}, {x['quarters']} quarter{'s' if x['quarters'] > 1 else ''} before most companies' (around {day(o['quarter'])})."


def target(o):
    from .analysis import INVEST, money, pct
    f, fl, co = [], {x["metric"]: x for x in o.get("flows", [])}, o["kind"] == "company"
    if w := older_line(o):
        f.append((w, 0))
    me = nice(o["name"], o.get("ticker") or "") if co else o["name"]
    who = me if co else f"{len(o['companies'])} {me.lower()} companies" if o["kind"] == "sector" else me
    v12 = f"over the 12 months to {day(o['end'])}" if o.get("end") else f"over the 12 months ending around {day(o['quarter'])}" if o.get("quarter") else "over their last 12 reported months"
    if x := fl.get("revenue"):
        f.append((f"{who} took in {money(x['now'])} of revenue {v12}{by(x['now'], x['before'])}." if co else f"Revenue at {x.get('companies', len(o['companies']))} {me.lower()} companies came to {money(x['now'])} {v12}{by(x['now'], x['before'])}.", _way(x["now"], x["before"])))
    if x := fl.get("operating_income"):
        w = f"{me}'s operating income (profit before interest and tax)" if co else f"Operating income added up across {me.lower()} companies"
        f.append((f"{w} was {money(x['now'])}{by(x['now'], x['before'])}.", _way(x["now"], x["before"])))
    inv = sorted((fl[m] for m in INVEST if m in fl and fl[m]["now"] > 0), key=lambda x: -x["now"])
    for i, x in enumerate(inv[:2]):
        f.append((f"{me + chr(39) + 's' if co else 'Among ' + me.lower() + ' companies, the'} {'largest' if not i else 'second-largest'} investment was {x['label'].lower()}: {money(x['now'])}{by(x['now'], x['before'])}.", _way(x["now"], x["before"])))
    back = [fl[m] for m in ("buybacks", "dividends") if m in fl and fl[m]["before"] is not None]
    if back and (a := sum(x["now"] for x in back)):
        b = sum(x["before"] for x in back)
        f.append((f"{me if co else me + ' companies'} paid {money(a)} to shareholders through {' and '.join(x['label'].lower().replace('share ', '') for x in back)}{by(a, b)}.", _way(a, b)))
    est = (o.get("forecasts") or {}).get("revenue") or (o.get("estimates") or {}).get("revenue")
    if est:
        y = est["years"][0]
        ahead = f"in the year to {day(y['end'])}" if est.get("yearly") and y.get("end") else f"over the four quarters after {day(est['history'][-1]['end'])}" if est.get("history") else f"over the 12 months after {day(o['quarter'])}" if o.get("quarter") else "over the next 12 months"
        f.append((f"This app estimates that {me if co else me.lower() + ' companies'} will take in {money(y['base'])} of revenue {ahead}, with a range of {money(y['low'])} to {money(y['high'])}." + _range_note(est), 0))
    c = next((x for x in o.get("chances") or [] if x["key"] == "revenue_up" and x["good"]), None)
    if c:
        t = c["track"]
        f.append((f"This app puts the chance that {me}'s sales rise over the four quarters after {day(c['end'])} at about {c['chance'] * 100:.0f}%." + (f" In past tests on many companies, chances between {t['from'] * 100:.0f}% and {t['to'] * 100:.0f}% came true {t['happened'] * 100:.0f}% of the time." if t else ""), 0))
    if o["kind"] == "technology" and o["companies"]:
        f.append((f"{o['mention_reports']:,} annual reports filed in the last 12 months mention “{o['name']}”. The closest matches are {', '.join(nice(c['name'], c.get('ticker') or '') for c in o['companies'][:3])}. A mention does not mean they earn money from it.", 0))
    fu = o.get("funds")
    if fu and co and fu.get("net"):
        f.append((_funds(fu, me) + f" They held {money(fu['held'])} at the end.", 1 if fu["net"] > 0 else -1))
    elif fu and fu.get("sectors"):
        x = fu["sectors"][0]
        if x["net"]:
            f.append((_funds({**x, "before": fu["before"], "period": fu["period"]}, me.lower()), 1 if x["net"] > 0 else -1))
    v = o.get("valuation")
    if v and v.get("market_cap"):
        pe, mid = v["measures"].get("price_earnings"), (v.get("peers") or {}).get("price_earnings")
        t = f"At a share price of ${v['price']:,.2f} {'that you typed in' if v['price_date'] == 'your price' else 'on ' + day(v['price_date'])}, {me} as a whole was worth {money(v['market_cap'])}."
        if pe:
            t += f" That is {pe:.0f} times its last 12 months' profit" + (f"; the middle company in its sector stands at {mid:.0f} times." if mid else ".")
        f.append((t, 0))
    f += _insiders(o.get("insiders"), f"{me}'s" if co else f"{me.lower()} companies'", not co)
    f += _readings(o["readings"])
    m = o["momentum"]
    if m["total"] >= 3:
        f.append((f"Of {m['total']} outside measures of {me if co else me.lower()} that can be compared with an earlier period, such as contracts, hiring and web searches, {len(m['up'])} rose and {len(m['down'])} fell.", 0))
    f += mood_line(o.get("mood"), me if co or o["kind"] == "technology" else me.lower())
    return f


def choose(lines, picks):
    """The AI's picks, made fair: the headline first, no repeats, and a fall as well as a rise when there is one."""
    first = [0, 1] if len(lines) > 1 and lines[0][0].startswith("Older data") else [0]
    order = first + [i for i in dict.fromkeys(picks) if first[-1] < i < len(lines)]
    order = order[:5]
    for want in (1, -1):
        if not any(lines[i][1] == want for i in order):
            extra = next((i for i in range(len(lines)) if lines[i][1] == want and i not in order), None)
            if extra is not None:
                order = order[:4] + [extra]
    # "second-largest" makes no sense before the largest has been named
    order = list(dict.fromkeys(i - 1 if "second-largest investment" in lines[i][0] and i - 1 not in order[:k] else i for k, i in enumerate(order)))
    return [lines[i][0] for i in order]
