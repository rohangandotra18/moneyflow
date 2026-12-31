"""Turns stored data into the whole-market view and target reports."""
import datetime as dt, json, math, re
from concurrent.futures import ThreadPoolExecutor
from . import economy, config, db, forecast, insiders, market, net, periods, predict, results, sec, sources, statement, story
from .sources import Target

D = dt.date.fromisoformat
LABEL = {"capex": "Equipment and buildings", "rnd": "Research and development", "acquisitions": "Acquisitions and strategic stakes", "buybacks": "Share buybacks",
         "dividends": "Dividends", "debt_issued": "New long-term borrowing", "debt_repaid": "Long-term debt repaid", "revenue": "Revenue",
         "operating_income": "Operating income", "operating_cash": "Operating cash flow", "free_cash_flow": "Free cash flow", "net_income": "Net income"}
INVEST = ["capex", "rnd", "acquisitions"]


def ttm(rows, metric, end):
    """Twelve months ending near `end`: the filed year, or this year so far plus the rest of last year.
    If last year was restated since (a business was sold, say), the rest of last year is scaled to the company's new shape."""
    e0 = D(end)
    spans = {}
    for t, s, e, v, f, _ in rows:
        spans.setdefault(t, {}).setdefault((s, e), []).append((f, v))
    near = lambda a, b, tol=9: abs((a - b).days) <= tol
    own = getattr(rows, "first", None)                # looked up in the filing itself, so no other label may stand in for it
    for t in [own] if own else sec.tag_map()[metric]:
        if t not in spans:
            continue
        sp = {(D(s), D(e)): v for (s, e), v in spans[t].items() if abs(int(e[:4]) - e0.year) <= 2}
        here = [(s, e) for s, e in sp if near(e, e0) and (e - s).days <= 380]
        if not here:
            continue
        s, e = max(here, key=lambda x: (x[1] - x[0]).days)
        ytd = sp[s, e][-1][1]
        if (e - s).days >= 350:
            return ytd
        fy = next((v[-1] for (a, b), v in sp.items() if near(b, s) and 350 <= (b - a).days <= 380), None)
        py = next((v for (a, b), v in sp.items() if near(b, e - dt.timedelta(days=364)) and near(a, s - dt.timedelta(days=364))), None)
        if fy is not None and py is not None:
            then, now = sec._known(py, fy[0]), py[-1][1]        # last year's first part when that year was filed, and as it stands now
            rest = fy[1] - then
            if then and .2 < now / then < 5:
                rest *= now / then
            return ytd + rest
    if own:
        q = [(e, v) for e, v, _ in sec.quarters(rows, metric) if D(e) <= e0 + dt.timedelta(days=9)][-4:]
        if len(q) == 4 and near(D(q[-1][0]), e0) and 260 <= (D(q[-1][0]) - D(q[0][0])).days <= 290:
            return sum(v for _, v in q)
    return None


def last_end(cik):
    year = " AND julianday(end)-julianday(start)>=350" if last_form(cik) in ("20-F", "40-F") else ""       # half-year reports are often incomplete
    r = db.one("SELECT max(end) e FROM fact WHERE cik=? AND metric IN('operating_cash','revenue')" + year, cik)
    d = db.one("SELECT max(end) e FROM doc_fact WHERE cik=?", cik)
    return max(filter(None, (r["e"], d["e"])), default=None)


def end_in(cik, q):
    """The end of the company's reporting period that belongs to a calendar quarter, or None if it has not filed one."""
    year = " AND julianday(end)-julianday(start)>=350" if last_form(cik) in ("20-F", "40-F") else ""
    a, b = ((D(q) + dt.timedelta(days=x)).isoformat() for x in (-periods.NEAR, periods.NEAR))
    es = [r["end"] for r in db.q("SELECT DISTINCT end FROM fact WHERE cik=? AND metric IN('operating_cash','revenue') AND end BETWEEN ? AND ?" + year + " UNION SELECT DISTINCT end FROM doc_fact WHERE cik=? AND end BETWEEN ? AND ?", cik, a, b, cik, a, b) if periods.quarter_of(r["end"]) == q]
    return max(es, default=None)


# Listed companies whose figures are also counted in full inside a listed parent's, as the parents' own reports say.
# Each is left out of totals while its parent is in them, so the same dollar is not counted twice.
INSIDE = {"MPLX": ("MPC",), "PAA": ("PAGP",), "SUN": ("ET",), "SUNC": ("ET",), "USAC": ("ET",), "DKL": ("DK",), "HESM": ("CVX",), "MBLY": ("INTC",),
          "IMVT": ("ROIV",), "QSP": ("QSR",), "BEPC": ("BEP", "BEPF-PA"), "BLCO": ("BHC",), "BSBR": ("SAN",), "KOF": ("FMX",),
          "CQP": ("LNG",), "CNA": ("L",), "ATH-PA": ("APO",), "CVI": ("IEP",), "VNOM": ("FANG",), "FG": ("FNF",), "PPC": ("JBS",)}


def inside(cos, q):
    """Which of these companies are already counted inside a parent that reported for the same quarter: [{name, ticker, parent}]."""
    out = []
    for c in cos:
        for p in INSIDE.get(c["ticker"], ()):
            r = db.one("SELECT cik,name FROM company WHERE ticker=? AND loaded IS NOT NULL", p)
            if r and end_in(r["cik"], q):
                out.append({"name": c["name"], "ticker": c["ticker"], "parent": r["name"]})
                break
    return out


def older(cos, q):
    """Companies whose newest figures are for an earlier quarter than the rest."""
    out = [{"name": c["name"], "ticker": c["ticker"], "end": e, "quarters": n} for c in cos if (e := last_end(c["cik"])) and (n := periods.behind(e, q))]
    return sorted(out, key=lambda x: x["end"])


def older_groups(cos, q):
    """What the companies left out of the totals spent, grouped by the quarter their newest figures end in, so each group still compares like with like."""
    out = {}
    late = {x["ticker"]: x for x in older(cos, q)}
    for c in cos:
        x = late.get(c["ticker"])
        if not x:
            continue
        g = out.setdefault(periods.quarter_of(x["end"]), [])
        g.append(c)
    rows = []
    for k, cs in sorted(out.items(), reverse=True):
        skip, r = {x["ticker"] for x in inside(cs, k)}, {"end": k, "companies": 0, "invest": [0, 0], "sales": [0, 0], "top": []}
        for c in cs:
            f = None if c["ticker"] in skip else company_flows(c["cik"], k)
            if not f:
                continue
            both = lambda ms: [sum(f["flows"][m][w] for m in ms if m in f["flows"] and f["flows"][m]["before"] is not None) for w in ("now", "before")]
            inv, sales = both(INVEST), both(["revenue"])
            r["companies"] += 1
            for i in (0, 1):
                r["invest"][i] += inv[i]; r["sales"][i] += sales[i]
            r["top"].append({"name": c["name"], "ticker": c["ticker"], "invest": inv[0]})
        r["top"] = sorted(r["top"], key=lambda t: -t["invest"])[:3]
        rows += [r] if r["companies"] >= 3 else []          # one or two companies are not a group
    return rows


def smaller(cos):
    """The listed companies too small to be followed one by one, added up from the SEC's market-wide feed for the last full calendar year."""
    if not config.load()["contact_email"]:
        return None
    try:
        listed = {v["cik_str"]: (v["title"], v["ticker"]) for v in net.fetch("SEC ticker list", "https://www.sec.gov/files/company_tickers.json", ttl=7 * 86400).values()}
    except net.SourceError:
        return None
    y, skip = full_year(), {c["cik"] for c in cos} | {c for c, (_, t) in listed.items() if t in INSIDE}
    want = [(m, t, k) for m in ("revenue",) + tuple(INVEST) + ("buybacks",) for t in sec.TAGS[m][:4] for k in (y, y - 1)]
    with ThreadPoolExecutor(6) as ex:
        got = list(ex.map(lambda a: sec.frame(a[1], f"CY{a[2]}"), want))
    val = {}
    for (m, _, k), rows in zip(want, got):
        for r in rows:
            if r["cik"] in listed and r["cik"] not in skip:
                val.setdefault((m, k), {}).setdefault(r["cik"], max(0, r["val"]))
    real = {c for (m, _), v in val.items() if m != "buybacks" for c in v}         # crypto and commodity funds only redeem their own shares
    rows, counted = {}, set()
    for m in ("revenue",) + tuple(INVEST) + ("buybacks",):
        a, b = val.get((m, y), {}), val.get((m, y - 1), {})
        both = [c for c in a if c in b and c in real]
        counted |= set(both)
        rows[m] = [sum(v[c] for c in both) for v in (a, b)] + [len(both)]
    if len(counted) < 100:
        return None
    top = sorted(val["revenue", y].items(), key=lambda x: -x[1])[:3] if ("revenue", y) in val else []
    inv = [sum(rows[m][i] for m in INVEST) for i in (0, 1)]
    return {"year": y, "companies": len(counted), "sales": rows["revenue"][:2], "invest": inv, "buybacks": rows["buybacks"][:2], "parts": {m: rows[m] for m in INVEST}, "top": [{"name": listed[c][0], "ticker": listed[c][1], "sales": v} for c, v in top]}


def last_form(cik):
    r = db.one("SELECT form FROM fact WHERE cik=? AND form IN('10-Q','10-K','20-F','40-F') ORDER BY filed DESC LIMIT 1", cik)
    return r["form"] if r else "40-F" if db.one("SELECT 1 FROM fact WHERE cik=? AND form='6-K' LIMIT 1", cik) else "10-Q"


def max_age(cik):
    """Companies that report to the SEC once a year are current for longer."""
    return 500 if last_form(cik) in ("20-F", "40-F") else 300


def is_late(cik):
    e = last_end(cik)
    return bool(e) and max_age(cik) == 300 and (dt.date.today() - D(e)).days > 200


def company_flows(cik, q=None):
    """Twelve-month money flows in US dollars: the newest, or those ending in a given calendar quarter."""
    end = end_in(cik, q) if q else last_end(cik)
    if not end:
        return None
    try:
        rate, day = sec.usd_rate(sec.currency_of(cik))
    except net.SourceError:
        return None
    back = (D(end) - dt.timedelta(days=364)).isoformat()
    out = {}
    for m in sec.FLOW + ["revenue", "operating_income", "operating_cash", "net_income"]:
        rows = sec.fact_rows(cik, m, docs=True)
        a = ttm(rows, m, end) if rows else None
        if a is not None:
            b = ttm(rows, m, back)
            out[m] = {"now": a * rate, "before": None if b is None else b * rate}
    docs = [r["doc"] for r in db.q("SELECT DISTINCT doc FROM doc_fact WHERE cik=? AND end=?", cik, end)]
    return {"end": end, "flows": out, "docs": docs, "currency": sec.currency_of(cik), "rate": rate, "rate_date": day}


def in_dollars(fc, rate):
    if rate != 1:
        for f in fc.values():
            f["history"] = [{**h, "val": h["val"] * rate} for h in f["history"]]
            for k in ("quarters", "years"):
                f[k] = [{**p, **{x: p[x] * rate for x in ("low", "base", "high")}} for p in f[k]]
    return fc


def cap_by_margin(fc, rev):
    """Profit and cash cannot outgrow sales without limit: hold them to the best recent margin plus a little."""
    r = {h["end"]: h["val"] for h in rev["history"]}
    ms = [h["val"] / r[h["end"]] for h in fc["history"] if r.get(h["end"], 0) > 0]
    if not ms:
        return
    top = max(ms) + .05
    for a, b in list(zip(fc["quarters"], rev["quarters"])) + list(zip(fc["years"], rev["years"])):
        for k in ("base", "high"):
            a[k] = min(a[k], max(top * b[k], 0))
        a["low"] = min(a["low"], a["base"])


def forecasts(cik, sector, metrics=forecast.METRICS, keep=True):
    try:
        rate, _ = sec.usd_rate(sec.currency_of(cik))
    except net.SourceError:
        return {}
    ver, prior = db.get_state("forecast_weights", {})
    pick = lambda p, m: ((p or {}).get(m) or {}).get(sector) or ((p or {}).get(m) or {}).get("all")
    out = {}
    def make(m, p):
        fc = forecast.company_forecast(cik, m, pick(p, m))
        if fc and m in ("operating_income", "operating_cash") and "revenue" in out:
            cap_by_margin(fc, out["revenue"])
        return fc
    for m in metrics:
        if m == "operating_cash" and sector in sec.FINANCE:
            continue                     # deposits and loans swing a bank's cash flow: past estimates missed by half or more
        fc = make(m, prior)
        if not fc:
            continue
        out[m] = fc
        if keep:
            forecast.record(cik, fc, ver)
            old = db.one("SELECT version, body FROM state WHERE kind='forecast_weights' AND version<? ORDER BY version DESC LIMIT 1", ver)
            if old:      # keep forecasting with the previous version too, so the two can be compared on the same results
                sh = make(m, json.loads(old["body"]))
                if sh:
                    forecast.record(cik, sh, old["version"])
    a, b = out.get("operating_cash"), out.get("capex")
    if a and b and bool(a.get("yearly")) == bool(b.get("yearly")) and a["quarters"][0]["end"][:7] == b["quarters"][0]["end"][:7]:
        def minus(x, y):
            base = x["base"] - y["base"]
            return {"end": x["end"], "base": base, "low": base - math.hypot(x["base"] - x["low"], y["high"] - y["base"]), "high": base + math.hypot(x["high"] - x["base"], y["base"] - y["low"])}
        bh = {h["end"]: h["val"] for h in b["history"]}
        out["free_cash_flow"] = {"metric": "free_cash_flow", "use": "operating cash minus investment", "tests": min(a["tests"], b["tests"]), "yearly": a.get("yearly"), "error": None, "plain_error": None, "coverage": None,
                                 "history": [{"end": h["end"], "val": h["val"] - bh[h["end"]], "accn": h["accn"]} for h in a["history"] if h["end"] in bh],
                                 "quarters": [minus(x, y) for x, y in zip(a["quarters"], b["quarters"])], "years": [minus(x, y) for x, y in zip(a["years"], b["years"])]}
    return in_dollars(out, rate)


# ---------- universe ----------
def full_year():
    """The newest calendar year that nearly every company has filed for. Annual reports arrive until the end of March."""
    d = dt.date.today()
    return d.year - (1 if d.month >= 4 else 2)


def universe(progress=lambda *_: None):
    """The biggest US-listed spenders, found from filings rather than a fixed list."""
    y = full_year()
    tot = {}
    want = [(t, f"CY{y}") for m in ("capex", "rnd", "acquisitions", "buybacks") for t in sec.TAGS[m][:3]]
    with ThreadPoolExecutor(6) as ex:
        got = dict(zip(want, ex.map(lambda a: sec.frame(*a), want)))
    for m in ["capex", "rnd", "acquisitions", "buybacks"]:
        seen = {}
        for tag in sec.TAGS[m][:3]:
            for r in got[tag, f"CY{y}"]:
                seen.setdefault(r["cik"], (r["val"], r["entityName"]))
        for c, (v, n) in seen.items():
            a = tot.setdefault(c, [0, n])
            a[0] += max(0, v)
    size = config.load()["universe_size"]
    top = sorted(tot.items(), key=lambda x: -x[1][0])[:size]
    top += big(size // 2, {c for c, _ in top}, tot)
    if everything := sum(v for v, _ in tot.values()):
        db.keep_state("covered", {"share": 100 * sum(v for _, (v, _) in top) / everything, "of": len(tot), "size": len(top), "year": y})
    return [(c, n) for c, (v, n) in top]


def big(n, have, tot):
    """The biggest listed companies by sales and cash that the spending lists miss, because they file spending under a rarer label or spend little."""
    y = full_year()
    try:
        listed = {v["cik_str"] for v in net.fetch("SEC ticker list", "https://www.sec.gov/files/company_tickers.json", ttl=7 * 86400).values()} if config.load()["contact_email"] else None
    except net.SourceError:
        listed = None
    size, names = {}, {}
    want = [(t, 1) for t in sec.TAGS["revenue"][:3] + ["RevenuesNetOfInterestExpense"]] + [("NetCashProvidedByUsedInOperatingActivities", 6)]     # cash is a smaller number than sales
    with ThreadPoolExecutor(5) as ex:
        for (_, k), rows in zip(want, ex.map(lambda a: sec.frame(a[0], f"CY{y}"), want)):
            for r in rows:
                if r["cik"] not in have and (listed is None or r["cik"] in listed):
                    size[r["cik"]] = max(size.get(r["cik"], 0), k * r["val"])
                    names[r["cik"]] = r["entityName"]
    return [(c, tot.get(c, [0, names[c]])) for c in sorted(size, key=lambda c: -size[c])[:n]]


def abroad(n=None):
    """Large foreign companies. The SEC's market-wide feed leaves out international-format accounts, so take the biggest
    listed companies missing from it: by what fund managers hold, and by place in the SEC's ticker list, which is roughly by size."""
    if not config.load()["contact_email"]:
        return []
    n = n or min(300, max(60, config.load()["universe_size"] // 5))
    y, here = full_year() + 1, set()
    lists = (("Assets", f"CY{y - 1}Q4I"), ("Assets", f"CY{y}Q2I"), ("StockholdersEquity", f"CY{y - 1}Q4I"), ("NetIncomeLoss", f"CY{y - 1}"), ("Assets", f"CY{y}Q1I"))
    with ThreadPoolExecutor(5) as ex:
        for rows in ex.map(lambda a: sec.frame(*a), lists):
            here |= {r["cik"] for r in rows}
    try:
        j = list(net.fetch("SEC ticker list", "https://www.sec.gov/files/company_tickers.json", ttl=7 * 86400).values())
    except net.SourceError:
        return []
    if not here:
        return []
    who = {r["ticker"].replace("-", ""): r for r in j}
    held = [who[r["symbol"]] for r in db.q("SELECT h.symbol, max(h.shares*p.price) v FROM holding h JOIN price p ON p.symbol=h.symbol AND p.date=(SELECT max(date) FROM price WHERE symbol=h.symbol) GROUP BY h.symbol ORDER BY v DESC LIMIT 3000") if r["symbol"] in who]
    def pick(rows, k):
        out = {}
        for r in rows:
            if len(out) < k and r["cik_str"] not in here and not re.search(r"\b(ETF|ETFS|TRUST|FUNDS?|SERIES)\b", r["title"], re.I):
                out.setdefault(r["cik_str"], r["title"])
        return out
    return list({**pick(held, n), **pick(j, n)}.items())[:int(n * 1.3)]


def _successor(cik, name):
    """A company that stopped filing may continue under a new SEC ID."""
    word = re.sub(r"[^A-Za-z0-9 ]", "", name).split()[0]
    sq = lambda s: "".join(ch for ch in s.lower() if ch.isalnum())
    for c in sec.lookup(word, 10):
        if c["ticker"] and c["cik"] != cik and sq(c["name"])[:max(5, len(sq(word)))] == sq(name)[:max(5, len(sq(word)))]:
            sec.profile(c["cik"])
            sec.load_facts(c["cik"])
            if sec.link_predecessor(c["cik"], c["name"], c["ticker"]) == cik:
                return c["cik"]
    return None


def load_company(cik, name="", quiet=None):
    p = sec.prepare(cik, quiet=quiet)
    if market.ready():
        statement.settle(cik)
    e = last_end(cik)
    if e and (dt.date.today() - D(e)).days > (200 if max_age(cik) == 300 else 500):
        n = _successor(cik, p["name"])
        if n:
            return n
        if not p["ticker"]:
            return None
    return cik if e else None


def load_universe(step, progress=lambda *_: None, ready=lambda: None):
    """`step(name, fn)` runs fn once per job, so an interrupted run picks up where it stopped.
    `ready` waits for fund managers' holdings, which help find the big foreign companies."""
    cos = universe()
    done, more = 0, 60 if config.load()["contact_email"] else 0
    last, moved = db.get_state("last_check", None)[1], None
    if last:
        moved = sec.changed(last)
    begun = dt.date.today().isoformat()
    def one(c):
        nonlocal done
        try:
            step(f"company:{c[0]}", lambda: load_company(*c, quiet=moved is not None and c[0] not in moved))
        except net.SourceError:
            pass
        done += 1
        progress(done, len(cos) + more, c[1])
    with ThreadPoolExecutor(12) as ex:
        list(ex.map(one, cos))
        progress(done, len(cos) + more, "Waiting for fund managers' holdings")
        ready()
        far, more = abroad(), 0
        cos += [c for c in far if c[0] not in {x[0] for x in cos}]
        list(ex.map(one, cos[done:]))
    db.keep_state("last_check", begun)
    return len(cos)


def known_companies(sector=None):
    q = "SELECT DISTINCT c.* FROM company c JOIN fact f ON f.cik=c.cik WHERE c.ticker<>''"
    rows = db.q(q + " AND c.sector=?", sector) if sector else db.q(q)
    today = dt.date.today()
    return [dict(r) for r in rows if (e := last_end(r["cik"])) and (today - D(e)).days < max_age(r["cik"])]


# ---------- share prices and funds ----------
def valuation(cik, ticker, sector, fl, fc, own_price=None):
    """The company's valuation beside the middle value for its sector."""
    if not fl or not (market.ready() or own_price):
        return None
    if not own_price:
        market.freshen(cik, ticker)
    v = market.value(cik, ticker, fl["flows"], fc, last_form(cik), own_price)
    if v and "measures" in v:
        rows = []
        for c in known_companies(sector):
            if c["cik"] != cik and (f := company_flows(c["cik"], periods.quarter_of(fl["end"]))):        # same quarter as this company
                rows.append(market.value(c["cik"], c["ticker"], f["flows"], {}, last_form(c["cik"])))
        v["peers"], v["peer_count"] = market.peers(rows), sum(bool(r and r.get("measures")) for r in rows)
    return v


def fund_flows(cos):
    """Which sectors and companies fund managers were buying or selling over the last reported quarter."""
    rows = []
    for c in cos:
        f = market.fund_flow(c["ticker"])
        if f:
            rows.append({"cik": c["cik"], "ticker": c["ticker"], "name": c["name"], "sector": c["sector"], "net": f["net"], "held": f["held"], "period": f["period"], "before": f["before"]})
    if not rows:
        return None
    top = max(r["period"] for r in rows)
    rows = [r for r in rows if r["period"] == top]        # one quarter only
    sect = {}
    for r in rows:
        s = sect.setdefault(r["sector"], {"sector": r["sector"], "net": 0, "held": 0, "companies": 0})
        s["net"] += r["net"]; s["held"] += r["held"]; s["companies"] += 1
    rows.sort(key=lambda r: -r["net"])
    return {"period": rows[0]["period"], "before": rows[0]["before"], "sectors": sorted(sect.values(), key=lambda s: -s["net"]),
            "bought": [r for r in rows if r["net"] > 0][:10], "sold": [r for r in rows[::-1] if r["net"] < 0][:10], "companies": len(rows)}


# ---------- whole market ----------
def market_report():
    cos, q, counted, from_docs = known_companies(), periods.shared(), 0, 0
    sect, chan = {}, {}
    movers, tiles = [], []
    twice = inside(cos, q)
    skip = {x["ticker"] for x in twice}
    for c in cos:
        if c["ticker"] in skip:
            continue
        fl = company_flows(c["cik"], q)
        if not fl:
            continue
        counted += 1
        from_docs += bool(fl["docs"])
        s = sect.setdefault(c["sector"], {"sector": c["sector"], "companies": 0, "flows": {}})
        s["companies"] += 1
        inv_now = inv_old = 0
        for m, v in fl["flows"].items():
            if m not in sec.FLOW or v["before"] is None:
                continue
            if c["sector"] in sec.FINANCE and m.startswith("debt_"):
                continue                         # lenders borrow and repay as a trade, which would drown out everyone else
            for box in (s["flows"].setdefault(m, [0, 0]), chan.setdefault(m, [0, 0])):
                box[0] += v["now"]; box[1] += v["before"]
            if m in INVEST:
                inv_now += v["now"]; inv_old += v["before"]
            movers.append({"cik": c["cik"], "ticker": c["ticker"], "name": c["name"], "sector": c["sector"], "metric": m, "label": LABEL[m], "now": v["now"], "before": v["before"], "change": v["now"] - v["before"], "end": fl["end"]})
        both = lambda *ms: [sum(fl["flows"][m][k] for m in ms if m in fl["flows"] and fl["flows"][m]["before"] is not None) for k in ("now", "before")]
        tiles.append({"t": c["ticker"], "n": c["name"], "s": c["sector"], "e": fl["end"], "invest": both(*INVEST), "sales": both("revenue"), "paid": both("buybacks", "dividends"), "profit": both("operating_income")})
    tn = sum(s["flows"].get(m, [0, 0])[0] for s in sect.values() for m in INVEST) or 1
    to = sum(s["flows"].get(m, [0, 0])[1] for s in sect.values() for m in INVEST) or 1
    for s in sect.values():
        n, o = (sum(s["flows"].get(m, [0, 0])[k] for m in INVEST) for k in (0, 1))
        s.update(invest=n, invest_before=o, share=100 * n / tn, share_change=100 * (n / tn - o / to))
    top = {LABEL[m]: [[x["name"], x["now"]] for x in sorted((x for x in movers if x["metric"] == m), key=lambda x: -x["now"])[:5]] for m in sec.FLOW}
    movers.sort(key=lambda m: -abs(m["change"]))
    out = {"kind": "market", "top": {k: v for k, v in top.items() if v}, "at": db.now(), "companies": counted, "from_documents": from_docs, "quarter": q, "older": older(cos, q), "inside": twice, "sectors": sorted(sect.values(), key=lambda s: -s["share_change"]),
           "channels": [{"metric": m, "label": LABEL[m], "now": chan[m][0], "before": chan[m][1]} for m in sec.FLOW if m in chan], "movers": movers[:60], "map": tiles, "macro": periods.flag(sources.macro(), q), "sentiment": sources.sentiment(), "economy": economy.load()}
    out["late"] = [c["name"] for c in cos if is_late(c["cik"])]
    out["covered"] = db.get_state("covered")[1]
    out["older_groups"] = older_groups(cos, q)
    out["smaller"] = smaller(cos)
    out["funds"] = fund_flows(cos)
    out["insiders"] = insiders.overall(cos)
    out["findings"] = market_findings(out)
    db.run("INSERT OR REPLACE INTO report VALUES('market',?,?)", out["at"], json.dumps(out))
    return out


def money(v, cur="$"):
    a = abs(v)
    for d, u in ((1e12, "trillion"), (1e9, "billion"), (1e6, "million"), (1e3, "thousand")):
        if a >= d:
            x = a / d
            return f"{'-' if v < 0 else ''}{cur}{x:,.0f} {u}" if x >= 100 else f"{'-' if v < 0 else ''}{cur}{x:,.1f} {u}"
    return f"{'-' if v < 0 else ''}{cur}{a:,.0f}"


def pct(now, old):
    return None if not old or old < 0 or now is None else 100 * (now / old - 1)


def reading_change(r):
    """Change of a reading as text. Rates and shares change in points, everything else in percent."""
    if r["prev"] is None:
        return ""
    if r["unit"] == "%":
        return f"{r['value'] - r['prev']:+.1f} points"
    p = pct(r["value"], r["prev"])
    return "" if p is None else "more than 4 times as much" if p > 300 else f"{p:+.0f}%"


def market_findings(r):
    return [t for t, _ in story.market(r)]


# ---------- targets ----------
ALIAS = {"biotech": "Pharma & biotech", "pharma": "Pharma & biotech", "chips": "Semiconductors", "semiconductor": "Semiconductors", "software": "Software & internet", "internet": "Software & internet",
         "banks": "Banks & lenders", "banking": "Banks & lenders", "finance": "Banks & lenders", "financials": "Banks & lenders", "asset managers": "Investment firms", "insurers": "Insurance", "food": "Food, drink & tobacco", "beverages": "Food, drink & tobacco", "travel": "Travel, dining & leisure", "restaurants": "Travel, dining & leisure", "hotels": "Travel, dining & leisure", "construction": "Construction & homebuilding", "homebuilders": "Construction & homebuilding", "metals": "Mining & metals", "chemicals": "Materials", "defense": "Aerospace & defense", "defence": "Aerospace & defense", "aerospace": "Aerospace & defense", "healthcare": "Health care",
         "retail": "Consumer & retail", "oil": "Energy", "telecom": "Media & telecom", "media": "Media & telecom", "transportation": "Transport", "automotive": "Autos", "hardware": "Hardware & electronics", "mining": "Mining & metals"}


# Subjects that small companies have taken as names. Typed without choosing "Company", the subject is meant.
SUBJECTS = set("""quantum computing|artificial intelligence|ai|generative ai|machine learning|uranium|lithium|drones|drone|space|blockchain|crypto|cryptocurrency|bitcoin|hydrogen|solar|solar power|solar energy|wind power|wind energy|nuclear|nuclear power
nuclear energy|nuclear fusion|fusion|fusion energy|robotics|robots|humanoid robots|gene therapy|gene editing|batteries|battery|electric vehicles|cybersecurity|cloud computing|data centers|5g|6g|3d printing|virtual reality|augmented reality|biometrics|rare earths|copper
gold|silver|cannabis|autonomous vehicles|self-driving cars|fintech|satellites|geothermal|carbon capture|obesity drugs|vaccines|graphene|photonics|silicon photonics|internet of things|digital health|telehealth""".replace("\n", "|").split("|"))

# What people call a company, where its filed name starts differently
NICK = {"jp morgan": "JPM", "j p morgan": "JPM", "jpmorgan": "JPM", "chase": "JPM", "citi": "C", "citibank": "C", "google": "GOOGL", "facebook": "META", "instagram": "META", "amex": "AXP", "tsmc": "TSM", "snapchat": "SNAP",
        "hp": "HPQ", "hewlett packard": "HPQ", "p g": "PG", "pg": "PG", "warner bros": "WBD", "ge": "GE", "youtube": "GOOGL", "waymo": "GOOGL", "aws": "AMZN", "linkedin": "MSFT", "github": "MSFT", "j j": "JNJ", "jnj": "JNJ", "coke": "KO",
        "hpe": "HPE", "geico": "BRK-B", "budweiser": "BUD", "ab inbev": "BUD", "bofa": "BAC", "gm": "GM", "square": "XYZ", "taco bell": "YUM", "kfc": "YUM", "burger king": "QSR", "gap": "GAP", "raytheon": "RTX", "marlboro": "PM"}


SUFFIX = set("inc corp corporation co company companies ltd limited plc llc lp l p sa s a nv n v ag se holdings holding group incorporated trust the de new md com".split())


def listed(text):
    """A company by the start of its name, from the companies on file and the SEC's ticker list, biggest first.
    The SEC's search box can return a page of subsidiaries and leave out the company itself."""
    sq = lambda x: re.sub(r"[^a-z0-9 ]", "", re.sub(r"\s*[&+]\s*|[-/]", " ", x.lower().replace("'", "").replace("’", ""))).split()
    want = sq(text)
    if not want:
        return None
    rows = [{"cik": r["cik"], "name": r["name"], "ticker": r["ticker"]} for r in db.q("SELECT cik,name,ticker FROM company c WHERE ticker<>'' ORDER BY (SELECT max(val) FROM fact f WHERE f.cik=c.cik AND f.metric='revenue') DESC")]
    if config.load()["contact_email"]:
        try:
            more = net.fetch("SEC ticker list", "https://www.sec.gov/files/company_tickers.json", ttl=7 * 86400).values()
            place = {}
            for i, v in enumerate(more):
                place.setdefault(v["cik_str"], i)
            have = {r["cik"] for r in rows}
            rows += [{"cik": v["cik_str"], "name": v["title"], "ticker": v["ticker"]} for v in more if v["cik_str"] not in have]
            rows.sort(key=lambda r: place.get(r["cik"], 1e9))
        except net.SourceError:
            pass
    want = [w for w in want if w != "and"]
    if tick := NICK.get(" ".join(want)):
        if r := next((r for r in rows if r["ticker"] == tick), None):
            return r
    names = [([w for w in sq(r["name"]) if w != "and"], r) for r in rows]
    bare = lambda n: [w for w in n if w not in SUFFIX]
    whole = next((r for n, r in names if bare(n) == want), None)          # "Southern" is Southern Co before Southern Copper
    if whole or len("".join(want)) < 3:
        return whole
    return next((r for n, r in names if n[:len(want)] == want), None) or next((r for n, r in names if " " not in text and len(want[0]) >= 5 and "".join(n).startswith(want[0])), None)


def resolve(text, kind="auto"):
    text = " ".join(text.split())[:80]
    if not text:
        raise ValueError("Type a company, sector or technology.")
    low = text.lower()
    sector = next((s for s in sources.SECTOR_INFO if s.lower() == low), None) or ALIAS.get(low)
    if kind == "sector" or kind == "auto" and sector:
        if not sector:
            raise ValueError("Unknown sector. Choose one of: " + ", ".join(sources.SECTOR_INFO))
        return Target("sector", sector, sector=sector)
    if kind == "company" or kind == "auto" and low not in SUBJECTS:
        hits = [c for c in sec.lookup(text, 10) if c["ticker"]]
        words = lambda s: re.sub(r"[^a-z0-9 ]", "", s.lower()).split()
        exact = next((c for c in hits if c["ticker"] == text.upper()), None) if kind == "company" or text.isupper() or len(text) <= 5 and " " not in text else None
        named = next((c for c in hits if words(c["name"])[:len(words(text))] == words(text)), None)
        joined = lambda x: "".join(words(x))
        if not named and " " not in text and len(text) >= 5:       # "Exxon" -> ExxonMobil Holdings
            named = next((c for c in hits if joined(c["name"]).startswith(joined(text))), None)
        big = listed(text)                       # the biggest company of that name, not a fund or bottler that shares it
        nick = big if big and " ".join(words(re.sub(r"[&.-]", " ", text))) in NICK else None
        c = nick or exact or big or named or (hits[0] if kind == "company" and hits else None)
        if c:
            p = sec.profile(c["cik"])
            if not any(f["form"] in sec.PERIODIC for f in p.get("filings", [{"form": "10-K"}])) and (old := sec.before(c["cik"])):
                return Target("company", p["name"], cik=old, ticker=p["ticker"] or c["ticker"], sector=p["sector"])
            return Target("company", p["name"], cik=c["cik"], ticker=p["ticker"] or c["ticker"], sector=p["sector"])
        if kind == "company":
            raise ValueError(f"No US-listed company found for “{text}”.")
    _, learned = db.get_state("terms:" + low, [])
    return Target("technology", text, terms=[text] + [x for x in learned or [] if x.lower() != low])


def _momentum(rs):
    ch = [(r["label"], pct(r["value"], r["prev"])) for r in rs if r["prev"] and r["unit"] != "%" and r["channel"] not in ("Market activity",)]
    ch = [(l, p) for l, p in ch if p is not None]
    up, dn = [l for l, p in ch if p > 5], [l for l, p in ch if p < -5]
    return {"up": up, "down": dn, "flat": len(ch) - len(up) - len(dn), "total": len(ch)}


def target_report(t, progress=lambda *_: None):
    out = {"kind": t.kind, "name": t.name, "ticker": t.ticker, "sector": t.sector, "topic": t.topic, "at": db.now(), "terms": t.terms}
    q = out["quarter"] = periods.shared()
    if t.kind == "company":
        progress(0, 3, "Reading company filings")
        cik = load_company(t.cik, t.name)
        if cik and cik != t.cik:
            t.cik = cik
        p = sec.profile(t.cik)
        if config.load()["contact_email"] and last_form(t.cik) in ("20-F", "40-F") and results.due(t.cik, q):
            progress(0, 3, "Reading its latest results documents")
            try:
                results.update(t.cik, q)
            except (net.SourceError, KeyError, ValueError, TypeError) as e:
                net._note("foreign results", e)
        fl = company_flows(t.cik)
        out.update(cik=t.cik, industry=p["sic_name"], end=fl and fl["end"], flows=[{"metric": m, "label": LABEL[m], **v} for m, v in (fl["flows"] if fl else {}).items()])
        out["proxy"] = next((r["tag"] for r in db.q("SELECT tag FROM fact WHERE cik=? AND metric='operating_income' ORDER BY end DESC LIMIT 1", t.cik)), "")
        progress(1, 3, "Building estimates")
        out["forecasts"] = forecasts(t.cik, t.sector)
        out["chances"] = predict.company(t.cik)
        out["set_aside"] = [{"label": LABEL.get(r["metric"], r["metric"]), "end": r["end"], "val": r["val"], "why": r["why"]} for r in db.q("SELECT * FROM doubt WHERE cik=? ORDER BY end DESC LIMIT 12", t.cik)]
        if fl:
            out.update(currency=fl["currency"], rate=fl["rate"], rate_date=fl["rate_date"])
        if fl and fl["docs"]:
            seen = [r["metric"] for r in db.q("SELECT metric FROM doc_fact WHERE cik=? AND end=?", t.cik, fl["end"])]
            year = {r["metric"] for r in db.q("SELECT DISTINCT metric FROM fact WHERE cik=? AND end>=date(?,'-15 months') AND val<>0", t.cik, fl["end"])}
            out["documents"] = {"urls": fl["docs"][:4], "missing": [LABEL[m] for m in results.WANT if m in year and m not in seen]}
        if fl and (n := periods.behind(fl["end"], q)):
            out["older"] = [{"name": p["name"], "ticker": t.ticker, "end": fl["end"], "quarters": n}]
        if is_late(t.cik):
            out["late"] = [p["name"]]
        out["funds"] = market.fund_flow(t.ticker)
        out["insiders"] = insiders.trades(t.ticker)
        out["valuation"] = valuation(t.cik, t.ticker, t.sector, fl, out["forecasts"])
        out["filings"] = [{"form": f["form"], "date": f["date"], "url": sec.filing_url(t.cik, f["accn"])} for f in p["filings"] if f["form"] in ("10-K", "10-Q", "8-K", "20-F", "40-F", "6-K")][:10]
    elif t.kind == "sector":
        cs = known_companies(t.name)
        twice = inside(cs, q)
        cs = [c for c in cs if c["ticker"] not in {x["ticker"] for x in twice}]
        t.companies, rows = [], []
        for i, c in enumerate(cs):
            progress(i, len(cs), c["name"])
            fl = company_flows(c["cik"], q)
            if not fl:
                continue
            fc = {m: f for m, x in forecasts(c["cik"], t.name).items() if (f := from_quarter(x, q))}
            if fl:
                rows.append({"cik": c["cik"], "ticker": c["ticker"], "name": c["name"], "flows": fl["flows"], "end": fl["end"], "fc": fc, "value": market.value(c["cik"], c["ticker"], fl["flows"], fc, last_form(c["cik"])) if market.ready() else None})
        rows.sort(key=lambda r: -(r["flows"].get("revenue", {}).get("now") or 0))
        t.companies = [{"short": Target("company", r["name"]).short} for r in rows[:12]]
        out["older"], out["inside"] = older(cs, q), twice
        out["companies"] = [{"cik": r["cik"], "ticker": r["ticker"], "name": r["name"], "end": r["end"], "revenue": r["flows"].get("revenue"), "invest": {k: sum((r["flows"].get(m) or {}).get(k) or 0 for m in INVEST) for k in ("now", "before")},
                             "next_revenue": r["fc"].get("revenue", {}).get("years", [None])[0], "value": r["value"]} for r in rows]
        out["typical"] = market.peers([r["value"] for r in rows])
        out["funds"] = fund_flows(cs)
        out["insiders"] = insiders.overall(cs)
        out["flows"] = []
        for m in sec.FLOW + ["revenue", "operating_income", "operating_cash"]:
            v = [r["flows"][m] for r in rows if m in r["flows"] and r["flows"][m]["before"] is not None]
            if v:
                out["flows"].append({"metric": m, "label": LABEL[m], "now": sum(x["now"] for x in v), "before": sum(x["before"] for x in v), "companies": len(v)})
        out["estimates"] = {m: e for m in forecast.METRICS if (e := add_up([r["fc"][m] for r in rows if m in r["fc"]]))}
        out["coverage"] = f"{len(rows)} of the largest US-listed companies, each over the 12 months ending closest to {story.day(q)}. Private and most foreign companies are not included."
    else:
        progress(0, 3, "Finding companies that mention it")
        down = None
        try:
            cos, total = sources.exposed_companies(t.terms)
        except net.SourceError as e:            # the other sources can still answer
            cos, total, down = [], 0, str(e)
        cur = 0 if down else sum(sources._fts(f'"{x}"', "10-K", sources.ago(365), sources.ago(0))["hits"]["total"]["value"] for x in t.terms[:1])
        cos = [c for c in cos if "6770" not in (c["sics"] or [])]       # skip shell companies
        def enrich(c):
            c = dict(c)
            try:
                if load_company(c["cik"]):
                    fl = company_flows(c["cik"]) or {"flows": {}}
                    c.update(end=fl.get("end"), old=bool(fl.get("end") and periods.behind(fl["end"], q)), revenue=fl["flows"].get("revenue"), rnd=fl["flows"].get("rnd"), capex=fl["flows"].get("capex"))
                    s = db.one("SELECT sector FROM company WHERE cik=?", c["cik"])
                    c["sector"] = s and s["sector"]
                    c["next_revenue"] = (forecasts(c["cik"], c["sector"], ["revenue"]).get("revenue") or {}).get("years", [None])[0]
            except net.SourceError:
                pass
            return c
        with ThreadPoolExecutor(4) as ex:
            out["companies"] = list(ex.map(enrich, cos[:15]))
        t.companies = [{"short": Target("company", c["name"]).short} for c in cos[:12]]
        if not down:
            out["mentions"] = {"now": cur, "total": total}
        out["coverage"] = "The SEC's filing search did not answer, so companies are missing from this report. Try again in a few minutes." if down else "Companies are listed because their annual reports mention the technology. A mention is not revenue from it, and no market size is estimated."
        out["mention_reports"] = cur
    progress(2, 3, "Searching other sources")
    rs, failed = sources.gather(t, progress)
    periods.flag(rs, q)
    out["readings"], out["failed"], out["momentum"] = rs, failed, _momentum([r for r in rs if not r.get("old")])
    out["findings"] = target_findings(out)
    db.run("INSERT OR REPLACE INTO report VALUES(?,?,?)", t.topic, out["at"], json.dumps(out))
    return out


def from_quarter(fc, q):
    """An estimate restated to start from a shared quarter. A company that has already filed the next one keeps that result as part of the year."""
    last = fc["history"][-1]["end"]
    if periods.quarter_of(last) == q:
        return fc
    n = len([h for h in fc["history"] if periods.quarter_of(h["end"]) > q])
    if fc.get("yearly") or n not in (1, 2) or len(fc["history"]) < 4 + n or periods.quarter_of(fc["history"][-1 - n]["end"]) != q:
        return None
    known, est, years = sum(h["val"] for h in fc["history"][-n:]), fc["quarters"], []
    for k, y in enumerate(fc["years"]):
        part = est[:4 - n] if not k else est[4 - n:8 - n]
        base = sum(p["base"] for p in part) + (known if not k else 0)
        share = math.sqrt(len(part) / 4)
        years.append({"end": part[-1]["end"], "low": base - (y["base"] - y["low"]) * share, "base": base, "high": base + (y["high"] - y["base"]) * share})
    return {**fc, "history": fc["history"][:-n], "years": years}


def add_up(fcs, rho=.3):
    """Sum company estimates. Ranges are combined assuming companies' errors are partly related."""
    if len(fcs) < 2:
        return None
    ys = []
    for k in (0, 1):
        b = sum(f["years"][k]["base"] for f in fcs)
        def half(side):
            h = [abs(f["years"][k][side] - f["years"][k]["base"]) for f in fcs]
            return math.sqrt((1 - rho) * sum(x * x for x in h) + rho * sum(h) ** 2)
        ys.append({"low": b - half("low"), "base": b, "high": b + half("high")})
    last = sum(sum(h["val"] for h in f["history"][-1 if f.get("yearly") else -4:]) for f in fcs)
    return {"years": ys, "last": last, "companies": len(fcs)}


def target_findings(o):
    return [t for t, _ in story.target(o)]
