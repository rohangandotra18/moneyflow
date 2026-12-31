"""Share prices, valuation and fund managers' holdings, all from files the SEC publishes."""
import array, csv, datetime as dt, html, io, json, math, re, statistics as st, tempfile, time, zipfile
import xml.etree.ElementTree as ET
from . import config, db, net, sec

FTD_PAGE = "https://www.sec.gov/data-research/sec-markets-data/fails-deliver-data"
F13_PAGE = "https://www.sec.gov/data-research/sec-markets-data/form-13f-data-sets"


def ready():
    return bool(config.load()["contact_email"])       # sec.gov refuses these files to unidentified tools


def _links(page, pattern):
    x = net.fetch("SEC market files", page, as_json=False, ttl=86400)
    return ["https://www.sec.gov" + u for u in dict.fromkeys(re.findall(pattern, x))]


# ---------- prices ----------
def load_prices(files=4):
    """The SEC's settlement files list a closing price for almost every US-listed share. They appear about two weeks late."""
    if not ready():
        return 0
    n = 0
    for u in _links(FTD_PAGE, r"/files/[^\"]*cnsfails[^\"]*\.zip")[:files]:
        key = u.rsplit("/", 1)[-1]
        if db.one("SELECT 1 FROM done_file WHERE name=?", key):
            continue
        z = zipfile.ZipFile(io.BytesIO(net.fetch("SEC market files", u, as_json=None, ttl=365 * 86400, timeout=60)))
        rows = []
        for l in z.read(z.namelist()[0]).decode("latin-1").splitlines()[1:]:
            c = l.split("|")
            if len(c) == 6 and re.fullmatch(r"\d{8}", c[0]):
                try:
                    rows.append((c[2], f"{c[0][:4]}-{c[0][4:6]}-{c[0][6:]}", c[1], float(c[5])))
                except ValueError:
                    continue
        db.many("INSERT OR REPLACE INTO price VALUES(?,?,?,?)", rows)
        db.run("INSERT OR REPLACE INTO done_file VALUES(?,?)", key, time.time())
        n += len(rows)
    db.run("DELETE FROM price WHERE date<?", (dt.date.today() - dt.timedelta(days=400)).isoformat())
    return n


def symbol(ticker):
    return re.sub(r"[-. /]", "", ticker or "").upper()


def price(ticker):
    """The newest price: the SEC's, or one from a price history the user added if that is newer."""
    r = db.one("SELECT date,price,cusip,'SEC price file' source FROM price WHERE symbol=? ORDER BY date DESC LIMIT 1", symbol(ticker))
    o = db.one("SELECT date,price,NULL cusip,'your file' source FROM own_price WHERE symbol=? ORDER BY date DESC LIMIT 1", symbol(ticker))
    r = o if o and (not r or o["date"] > r["date"]) else r
    f = db.one("SELECT date,price,'insider report' source,url FROM filed_price WHERE symbol=? ORDER BY date DESC LIMIT 1", symbol(ticker))
    if f and r and f["date"] > r["date"]:
        return {**dict(f), "cusip": r["cusip"]}
    return dict(r) if r else None


def paid(xml, cik):
    """{date: [prices]} from one insider report (Form 4): shares bought or sold on the market, or withheld for tax at the market price.
    Reports in which any price comes with a footnote about a range of trades still give their average for the day."""
    root, out = ET.fromstring(xml), {}
    if int(root.findtext("issuer/issuerCik") or 0) != cik:
        return {}
    for t in root.iter("nonDerivativeTransaction"):
        get = lambda p: (t.findtext(p) or "").strip()
        if get("transactionCoding/transactionCode") not in ("P", "S", "F"):
            continue
        try:
            v, day = float(get("transactionAmounts/transactionPricePerShare/value")), dt.date.fromisoformat(get("transactionDate/value")[:10]).isoformat()
        except ValueError:
            continue
        if v > 0 and day <= dt.date.today().isoformat():
            out.setdefault(day, []).append(v)
    return out


def planned(xml, filed):
    """{date: [price]} from one notice of a planned sale (Form 144), which gives the shares' market value when it was filed."""
    root = ET.fromstring(xml)
    val = lambda e, k: next((x.text for x in e.iter() if x.tag.rsplit("}", 1)[-1] == k and x.text), "")
    out = []
    for e in (e for e in root.iter() if e.tag.rsplit("}", 1)[-1] == "securitiesInformation"):
        try:
            out.append(float(val(e, "aggregateMarketValue").replace(",", "")) / float(val(e, "noOfUnitsSold").replace(",", "")))
        except (ValueError, ZeroDivisionError):
            continue
    return {filed: [p for p in out if p > 0]}


def freshen(cik, ticker, most=5):
    """Look for a newer price than the SEC's price files have, in the newest insider reports. Returns True if one was found."""
    old = price(ticker)
    if not ready() or not old or old["source"] == "your file" or (dt.date.today() - dt.date.fromisoformat(old["date"])).days < 2:
        return False
    try:
        r = net.fetch("SEC company data", f"https://data.sec.gov/submissions/CIK{cik:010d}.json", ttl=6 * 3600)["filings"]["recent"]
    except (net.SourceError, KeyError):
        return False
    got = {}
    new = [i for i, f in enumerate(r["form"]) if f in ("4", "144") and r["filingDate"][i] > old["date"]][:most]
    for i in new:
        url = sec.archive(cik, r["accessionNumber"][i], r["primaryDocument"][i].split("/")[-1])
        try:
            x = net.fetch("SEC filings", url, as_json=None, ttl=90 * 86400)
            for day, ps in (planned(x, r["filingDate"][i]) if r["form"][i] == "144" else paid(x, cik)).items():
                got.setdefault(day, []).extend((p, url) for p in ps)
        except (net.SourceError, ET.ParseError):
            continue
    for day in sorted(got, reverse=True):
        # another share class, a typing slip or a split would be far from the last known price
        ok = [(p, u) for p, u in got[day] if .6 < p / old["price"] < 1.67]
        if day > old["date"] and ok:
            ok.sort()
            p, u = ok[len(ok) // 2]
            if not .85 < p / old["price"] < 1.15 and not any(v != u and abs(q / p - 1) < .1 for x in got.values() for q, v in x):
                continue                         # a big move needs a second report that agrees
            db.run("INSERT OR REPLACE INTO filed_price VALUES(?,?,?,?)", symbol(ticker), day, p, u)
            return True
    return False


def _split_near(ticker, since):
    """A sudden halving or doubling after the share count was filed means the two cannot be combined safely."""
    p = [r["price"] for r in db.q("SELECT date,price FROM price WHERE symbol=?1 AND date>=?2 UNION SELECT date,price FROM own_price WHERE symbol=?1 AND date>=?2 AND date>(SELECT coalesce(max(date),'') FROM price WHERE symbol=?1) ORDER BY date", symbol(ticker), since)]
    return any(b > 0 and a > 0 and not .56 < b / a < 1.8 for a, b in zip(p, p[1:]))


# ---------- valuation ----------
def _point(cik, item, near=None):
    """Newest value of a balance-sheet item: (value, date)."""
    r = db.q("SELECT tag,end,val,start FROM point WHERE cik=? AND item=? ORDER BY end DESC, start DESC", cik, item)
    if not r or near and (sec.D(near) - sec.D(r[0]["end"])).days > 200:
        return None, None
    order = {t: i for i, t in enumerate(sec.POINTS[item])}
    best = min((x for x in r if x["end"] == r[0]["end"]), key=lambda x: order.get(x["tag"], 99))
    return best["val"], best["end"]


def shares_per_receipt(cik, form):
    """Foreign shares often trade in the US as receipts worth several shares. The annual report's cover states how many."""
    if form not in ("20-F", "40-F"):
        return 1.0
    p = sec.profile(cik)
    f = next((f for f in p["filings"] if f["form"] in ("20-F", "40-F")), None)
    if not f or not ready():
        return None
    try:
        x = net.fetch("SEC filings", sec.archive(cik, f["accn"], f["doc"]), as_json=False, ttl=365 * 86400, timeout=60)
    except net.SourceError:
        return None
    return read_ratio(re.sub(r"\s+", " ", re.sub(r"<[^>]+>|&#160;|&nbsp;", " ", html.unescape(x))))


NUMS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten".split())} | {"fifteen": 15, "twenty": 20, "twenty-five": 25, "fifty": 50, "one-half": .5, "one-fourth": .25, "one-tenth": .1}


RATIO = re.compile(r"\b(?:each|one|an|every)\b[^.;]{0,90}?\brepresent(?:s|ing|ed by)?\s+(?:the right to receive\s+|an? interest in\s+|ownership of\s+)?\(?([\w-]+)\)?(?:\s*\([\d.]+\))?\s+(?:[\w’']+\s+){0,5}?(?:shares?|stock)\b", re.I)


def read_ratio(text):
    """Most common answer to "each American Depositary Share represents N shares". None if receipts exist but the number is unclear."""
    votes, receipts = {}, False
    for m in re.finditer(r"Depositary (?:Shares?|Receipts?)|\bAD[SR]s?\b", text, re.I):
        receipts = True
        r = RATIO.search(text, max(0, m.start() - 25), min(len(text), m.end() + 170))
        if r:
            w = r[1].lower()
            n = NUMS.get(w) or (float(w) if re.fullmatch(r"\d{1,3}", w) and int(w) else None)
            if n:
                votes[float(n)] = votes.get(float(n), 0) + 1
    if not receipts:
        return 1.0
    if not votes:
        return None
    best = max(votes, key=votes.get)
    return best if votes[best] > .6 * sum(votes.values()) else None


def _flows_usd(flows):
    return {m: v["now"] for m, v in (flows or {}).items() if v and v.get("now") is not None}


def value(cik, ticker, flows, fc, form="10-Q", own_price=None):
    """Valuation measures at the latest official price, or at a price the user typed. `flows` and `fc` are in dollars."""
    p = {"price": float(own_price), "date": "your price", "cusip": None} if own_price else price(ticker)
    if not p:
        return None
    sh, at = _point(cik, "shares")
    cover, cat = _point(cik, "shares_cover")
    if not sh and cover:
        sh, at = cover, cat
    if not sh:
        return None
    if cover and cat and cat >= (at or "") and .7 < cover / sh < 1.3:
        sh, at = cover, cat                  # the cover count is newer; a very different one usually covers a single share class
    ratio = shares_per_receipt(cik, form)
    if not ratio:
        return {"problem": "The number of shares behind each US-traded receipt could not be read, so no valuation is shown."}
    if not own_price and _split_near(ticker, at):
        return {"problem": "The share price jumped in a way that suggests a stock split since the last report, so no valuation is shown until the next one."}
    try:
        rate, _ = sec.usd_rate(sec.currency_of(cik))
    except net.SourceError:
        return None
    cap = p["price"] * sh / ratio
    h = holdings(ticker)
    if h and h["shares"] * p["price"] > 1.6 * cap:
        return {"problem": "Reported share counts do not agree with fund managers' holdings, so no valuation is shown."}
    end = at
    get = lambda i: (_point(cik, i, end)[0] or 0) * rate
    debt = get("debt_total") or get("debt_long") + get("debt_now")
    net_debt = debt + get("debt_short") - get("cash") - get("investments")
    f = _flows_usd(flows)
    ev = cap + net_debt
    div = lambda a, b: a / b if a is not None and b and b > 0 else None
    fcf = f["operating_cash"] - f["capex"] if "operating_cash" in f and "capex" in f else None
    y = lambda m: fc[m]["years"][0]["base"] if m in (fc or {}) else None
    out = {"price": p["price"], "price_date": p["date"], "price_source": p.get("source"), "shares": sh / ratio, "shares_date": at, "ratio": ratio, "market_cap": cap, "net_debt": net_debt, "company_value": ev,
           "measures": {"price_earnings": div(cap, f.get("net_income")), "value_sales": div(ev, f.get("revenue")), "value_profit": div(ev, f.get("operating_income")),
                        "cash_yield": 100 * fcf / cap if fcf is not None and cap else None, "value_sales_next": div(ev, y("revenue")), "value_profit_next": div(ev, y("operating_income"))}}
    s = db.one("SELECT sector FROM company WHERE cik=?", cik)
    if s and s["sector"] in sec.FINANCE:         # banks borrow to lend, so measures that count debt or free cash mean little
        for k in ("value_sales", "value_profit", "cash_yield", "value_sales_next", "value_profit_next"):
            out["measures"][k] = None
        fcf = out["net_debt"] = out["company_value"] = None
    out["implied"] = implied_growth(cap, fcf)
    rev = (flows or {}).get("revenue")
    out["past_growth"] = 100 * (rev["now"] / rev["before"] - 1) if rev and rev.get("before") and rev["before"] > 0 else None
    return out


def implied_growth(cap, fcf, rate=.09, late=.03, years=10):
    """Yearly growth in free cash flow for ten years that would make the price fair at a 9% return, then 3% forever."""
    if not fcf or fcf <= 0 or cap <= 0:
        return None
    def worth(g):
        c = t = 0.0
        c = fcf
        for i in range(1, years + 1):
            c *= 1 + g
            t += c / (1 + rate) ** i
        return t + c * (1 + late) / (rate - late) / (1 + rate) ** years
    lo, hi = -.5, 1.0
    if not worth(lo) < cap < worth(hi):
        return None
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if worth(mid) < cap else (lo, mid)
    return 100 * lo


def peers(rows):
    """Middle value of each measure across a group, needing at least four companies."""
    out = {}
    for k in ("price_earnings", "value_sales", "value_profit", "cash_yield", "value_sales_next", "value_profit_next"):
        v = [r["measures"][k] for r in rows if r and r.get("measures") and r["measures"][k] is not None]
        if len(v) >= 4:
            out[k] = st.median(v)
    return out


# ---------- fund managers' holdings ----------
def _day(s):
    return dt.datetime.strptime(s, "%d-%b-%Y").date().isoformat()


def _read_13f(path, known, period=None, also=None):
    """(period, manager names, cusip list, columns, managers whose whole report is here) for one quarter, by default the main one
    in an SEC data set. Shares only: options and bonds are left out. With `also`, reads a second quarter in the same pass and returns both."""
    z = zipfile.ZipFile(path)
    member = lambda n: next(x for x in z.namelist() if x.upper().endswith(n))
    tsv = lambda n: csv.DictReader(io.TextIOWrapper(z.open(member(n)), "utf-8", "replace"), delimiter="\t", quoting=csv.QUOTE_NONE)
    subs, count = {}, {}
    for r in tsv("SUBMISSION.TSV"):
        if r["SUBMISSIONTYPE"].startswith("13F-HR"):
            per = _day(r["PERIODOFREPORT"])
            subs[r["ACCESSION_NUMBER"]] = (per, int(r["CIK"]), _day(r["FILING_DATE"]))
            count[per] = count.get(per, 0) + 1
    period = period or max(count, key=count.get)
    box = {p: ({}, {}, []) for p in (period, also) if p}
    for r in tsv("COVERPAGE.TSV"):
        a = r["ACCESSION_NUMBER"]
        if a not in subs or subs[a][0] not in box:
            continue
        per, m, filed = subs[a]
        names, chosen, extra = box[per]
        names[m] = r["FILINGMANAGER_NAME"]
        if r.get("AMENDMENTTYPE", "").upper().startswith("NEW"):
            extra.append((a, m))                                  # adds to the original report
        elif m not in chosen or (filed, a) > chosen[m]:
            chosen[m] = (filed, a)                                 # a restatement replaces it
    out, use = {}, {}
    for per, (names, chosen, extra) in box.items():
        cols = (array.array("i"), array.array("q"), array.array("d"))
        cid, cus = {}, []
        out[per] = (per, names, cus, cols, set(chosen))
        use |= {a: (m, cid, cus, cols) for a, m in ({a: m for m, (_, a) in chosen.items()} | dict(extra)).items()}
    with z.open(member("INFOTABLE.TSV")) as f:
        head = f.readline().decode().rstrip("\r\n").split("\t")
        ia, ic, iv, it, ip = (head.index(k) for k in ("ACCESSION_NUMBER", "CUSIP", "SSHPRNAMT", "SSHPRNAMTTYPE", "PUTCALL"))
        for line in io.TextIOWrapper(f, "utf-8", "replace"):
            r = line.rstrip("\r\n").split("\t")
            u = use.get(r[ia])
            if u is None or len(r) <= ip or r[it] != "SH" or r[ip]:
                continue
            c = r[ic].upper().zfill(9)
            if c not in known:
                continue
            m, cid, cus, (C, M, N) = u
            i = cid.get(c)
            if i is None:
                i = cid[c] = len(cus); cus.append(c)
            try:
                n = float(r[iv])
            except ValueError:
                continue
            C.append(i); M.append(m); N.append(n)
    return (out[period], out[also]) if also else out[period]


def _by_cusip(cus, cols):
    out = {}
    for i, m, n in zip(*cols):
        d = out.setdefault(cus[i], {})
        d[m] = d.get(m, 0) + n
    return out


def _download(url, f):
    for tries in range(3):
        try:
            net._pace("www.sec.gov")
            with net.requests.get(url, headers={"User-Agent": net._agent("www.sec.gov")}, stream=True, timeout=60) as r:
                r.raise_for_status()
                f.seek(0); f.truncate()
                for b in r.iter_content(1 << 20):
                    f.write(b)
            f.flush()
            if not zipfile.is_zipfile(f):
                raise zipfile.BadZipFile("incomplete download")
            return
        except (net.requests.RequestException, zipfile.BadZipFile) as e:
            err = e
    raise net.SourceError(f"holdings file: {err}")


def load_holdings():
    """Compare the two newest quarters of fund managers' reports, share by share. Done once per new quarter."""
    if not ready():
        return None
    urls = _links(F13_PAGE, r"/files/[^\"]*form13f\.zip")[:2]
    if len(urls) < 2:
        raise net.SourceError("holdings files not found")
    name = urls[0].rsplit("/", 1)[-1]
    if db.one("SELECT 1 FROM done_file WHERE name=?", name):
        return None
    known = {r["cusip"]: r["symbol"] for r in db.q("SELECT cusip,symbol FROM price GROUP BY cusip")}
    if not known:
        return None
    cache = config.data_dir() / "tmp"
    cache.mkdir(exist_ok=True)
    with tempfile.TemporaryFile(dir=cache) as f:
        _download(urls[1], f)
        old = _read_13f(f, known)
    with tempfile.TemporaryFile(dir=cache) as f:
        _download(urls[0], f)
        new, late = _read_13f(f, known, also=old[0])
    n = store_holdings(new, old, known, late)
    db.run("INSERT OR REPLACE INTO done_file VALUES(?,?)", name, time.time())
    return n


def store_holdings(new, old, known, late=None):
    """`late` holds corrections to the older quarter that were filed after it, which the SEC puts in the newer data set."""
    (p1, n1, c1, d1, _), (p0, n0, c0, d0, _) = new, old
    a, b = _by_cusip(c1, d1), _by_cusip(c0, d0)
    was_in = set(d0[1])
    if late:
        _, n2, c2, d2, whole = late
        # A correction that rewrites a manager's whole report on a different basis cannot be set against its newest report
        size = lambda ms: {m: ms.count(m) for m in whole}
        first, again = size(d0[1]), size(d2[1])
        odd = {m for m in whole if first[m] and not .7 < again[m] / first[m] < 1.4}
        for h in b.values():
            for m in whole & h.keys():
                del h[m]
        for c, h in _by_cusip(c2, d2).items():
            for m, v in h.items():
                b.setdefault(c, {})[m] = b.get(c, {}).get(m, 0) + v
        n0 = {**n2, **n0}
        was_in = (was_in | set(d2[1])) - odd
    ids = {}
    for c, t in known.items():
        ids.setdefault(t, []).append(c)
    # A manager who filed for only one of the two quarters would look like a huge purchase or sale, so changes use those in both
    both = set(d1[1]) & was_in
    rows = []
    for c, now in a.items():
        was = b.get(c, {})
        if not was:                   # the share ID changed: use the earlier ID of the same ticker if there is one
            was = next((b[o] for o in ids[known[c]] if o != c and o in b), {})
        s1, s0 = sum(now.values()), sum(was.values())
        x1, x0 = sum(v for m, v in now.items() if m in both), sum(v for m, v in was.items() if m in both)
        k = _split_factor(now, was, both)
        ch = {m: now.get(m, 0) - was.get(m, 0) * k for m in (set(now) | set(was)) & both}
        top = sorted(now.items(), key=lambda x: -x[1])[:12]
        up = sorted((x for x in ch.items() if x[1] > 0), key=lambda x: -x[1])[:8]
        dn = sorted((x for x in ch.items() if x[1] < 0), key=lambda x: x[1])[:8]
        nm = lambda m: n1.get(m) or n0.get(m) or str(m)
        rows.append((known[c], c, p1, p0, s1, s0 * k, len(now), len(was), x1 - x0 * k if len(was) and .6 < len(now) / len(was) < 1.7 else None,
                     json.dumps({"top": [[nm(m), v, ch.get(m)] for m, v in top], "bought": [[nm(m), v] for m, v in up], "sold": [[nm(m), v] for m, v in dn]})))
    db.run("DELETE FROM holding")
    db.many("INSERT OR REPLACE INTO holding VALUES(?,?,?,?,?,?,?,?,?,?)", rows)
    return len(rows)


def _split_factor(now, was, both):
    """If most managers' share counts changed by the same whole multiple, the stock split rather than everyone buying."""
    r = sorted(now[m] / was[m] for m in both if was.get(m, 0) > 0 and now.get(m, 0) > 0)
    if len(r) < 12:
        return 1.0
    mid = r[len(r) // 2]
    for k in (2, 3, 4, 5, 6, 7, 8, 10, 12, 15, 20, 25, 30, 50, 100, 1.5):
        for f in (k, 1 / k):
            if abs(mid / f - 1) < .03:
                return f
    return 1.0


def holdings(ticker):
    r = db.one("SELECT * FROM holding WHERE symbol=? ORDER BY shares DESC LIMIT 1", symbol(ticker))
    return {**dict(r), "detail": json.loads(r["detail"])} if r else None


def fund_flow(ticker):
    """Net shares bought or sold by reporting fund managers over a quarter, in dollars at the latest price."""
    h, p = holdings(ticker), price(ticker)
    if not h or not p or h["change"] is None:      # no fair comparison, for example after a merger or a new share ID
        return None
    return {"net": h["change"] * p["price"], "held": h["shares"] * p["price"], "period": h["period"], "before": h["before_period"], "managers": h["managers"], "managers_before": h["managers_before"], "price": p["price"], "detail": h["detail"]}
