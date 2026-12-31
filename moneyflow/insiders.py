"""Share trades by company directors and officers, from the SEC's quarterly files of Forms 3, 4 and 5.

Only open-market buying and selling counts. Shares received as pay, gifts and option exercises move no market money."""
import csv, datetime as dt, io, json, re, tempfile, time, zipfile
from . import config, db, market, net

PAGE = "https://www.sec.gov/data-research/sec-markets-data/insider-transactions-data-sets"


def _rows(z, name):
    with z.open(name) as f:
        yield from csv.DictReader(io.TextIOWrapper(f, "utf-8", "replace"), delimiter="\t", quoting=csv.QUOTE_NONE)


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def read(path, prices):
    """{symbol: totals} for one quarter. `prices` maps a symbol to a price, to leave out amounts in another currency or typed in the wrong unit."""
    z = zipfile.ZipFile(path)
    subs = {r["ACCESSION_NUMBER"]: (market.symbol(r["ISSUERTRADINGSYMBOL"]), r.get("AFF10B5ONE") in ("1", "true")) for r in _rows(z, "SUBMISSION.tsv") if r["DOCUMENT_TYPE"] == "4"}
    who = {}
    for r in _rows(z, "REPORTINGOWNER.tsv"):
        if r["ACCESSION_NUMBER"] in subs and re.search(r"Director|Officer", r["RPTOWNER_RELATIONSHIP"] or ""):
            who.setdefault(r["ACCESSION_NUMBER"], (r["RPTOWNERNAME"], r["RPTOWNER_TITLE"] or "Director"))
    out, seen = {}, set()
    for r in _rows(z, "NONDERIV_TRANS.tsv"):
        a, code = r["ACCESSION_NUMBER"], r["TRANS_CODE"]
        if code not in ("P", "S") or a not in who:
            continue
        sym, planned = subs[a]
        n, p, now = _num(r["TRANS_SHARES"]), _num(r["TRANS_PRICEPERSHARE"]), prices.get(sym)
        if not n or not p or not now or not .4 < p / now < 2.5:
            continue
        name, title = who[a]
        key = (sym, r["TRANS_DATE"], code, n, p, r["SHRS_OWND_FOLWNG_TRANS"])
        if key in seen:                 # the same trade reported by two related people
            continue
        seen.add(key)
        d = out.setdefault(sym, {"bought": 0, "sold": 0, "planned": 0, "buyers": {}, "sellers": {}})
        v = n * p
        side = "bought" if code == "P" else "sold"
        d[side] += v
        if side == "sold" and planned:
            d["planned"] += v
        box = d["buyers" if code == "P" else "sellers"]
        box[name] = [title, box.get(name, [title, 0])[1] + v]
    return out


def load():
    """Read the newest quarter and the one before it. Done once per new quarter."""
    if not market.ready():
        return None
    urls = market._links(PAGE, r"/files/[^\"]*form345\.zip")[:2]
    if len(urls) < 2:
        raise net.SourceError("insider trade files not found")
    name = urls[0].rsplit("/", 1)[-1]
    if db.one("SELECT 1 FROM done_file WHERE name=?", name):
        return None
    prices = {r["symbol"]: r["price"] for r in db.q("SELECT symbol,price FROM price p WHERE date=(SELECT max(date) FROM price WHERE symbol=p.symbol)")}
    if not prices:
        return None
    tmp = config.data_dir() / "tmp"
    tmp.mkdir(exist_ok=True)
    rows = []
    for u in urls:
        q = re.search(r"(\d{4})q(\d)", u)
        with tempfile.TemporaryFile(dir=tmp) as f:
            market._download(u, f)
            for s, d in read(f, prices).items():
                top = lambda b: sorted(([n, t, v] for n, (t, v) in b.items()), key=lambda x: -x[2])[:6]
                rows.append((s, f"{q[1]} Q{q[2]}", d["bought"], d["sold"], d["planned"], len(d["buyers"]), len(d["sellers"]), json.dumps({"buyers": top(d["buyers"]), "sellers": top(d["sellers"])})))
    db.run("DELETE FROM insider")
    db.many("INSERT OR REPLACE INTO insider VALUES(?,?,?,?,?,?,?,?)", rows)
    db.run("INSERT OR REPLACE INTO done_file VALUES(?,?)", name, time.time())
    return len(rows)


def trades(ticker):
    """The newest quarter's trades for one company, with the quarter before."""
    ps = [r["period"] for r in db.q("SELECT DISTINCT period FROM insider ORDER BY period DESC LIMIT 2")]
    if not ps:
        return None
    r = {x["period"]: dict(x) for x in db.q("SELECT * FROM insider WHERE symbol=?", market.symbol(ticker))}
    none = {"bought": 0, "sold": 0, "planned": 0, "buyers": 0, "sellers": 0, "detail": '{"buyers":[],"sellers":[]}'}
    a, b = r.get(ps[0], none), r.get(ps[1], none) if len(ps) > 1 else none
    return {"period": ps[0], "before": ps[1] if len(ps) > 1 else None, "bought": a["bought"], "sold": a["sold"], "planned": a["planned"], "buyers": a["buyers"], "sellers": a["sellers"],
            "bought_before": b["bought"], "sold_before": b["sold"], "detail": json.loads(a["detail"])}


def overall(cos):
    """Totals by sector, and the companies whose insiders bought most."""
    rows = [{**{k: t[k] for k in ("bought", "sold", "planned", "buyers", "sellers", "bought_before", "sold_before", "period", "before")}, "ticker": c["ticker"], "name": c["name"], "sector": c["sector"]}
            for c in cos if (t := trades(c["ticker"])) and (t["bought"] or t["sold"] or t["bought_before"] or t["sold_before"])]
    if not rows:
        return None
    tot = {k: sum(r[k] for r in rows) for k in ("bought", "sold", "planned", "bought_before", "sold_before")}
    sect = {}
    for r in rows:
        s = sect.setdefault(r["sector"], {"sector": r["sector"], "bought": 0, "sold": 0})
        s["bought"] += r["bought"]; s["sold"] += r["sold"]
    return {**tot, "period": rows[0]["period"], "before": rows[0]["before"], "companies": len(rows), "sectors": sorted(sect.values(), key=lambda s: -s["bought"]),
            "top": sorted((r for r in rows if r["bought"]), key=lambda r: -r["bought"])[:12]}
