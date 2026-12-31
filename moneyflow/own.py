"""The user's own holdings: which sectors they are in and which companies' figures are out of date. Kept on this computer; amounts are never sent anywhere."""
import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote
from . import analysis, db, documents, market, net, periods

SYMBOL = r"[A-Z]{1,5}(?:[.\-/ ][A-Z]{1,2})?"
HEAD = {"ticker": r"symbol|ticker|ticker symbol|symbol/cusip|instrument", "shares": r"quantity|shares|qty|units|share quantity|qty \(quantity\)|quantity/shares|number of shares",
        "value": r"(?:current |market |total )?(?:market )?value|mkt val(?:ue)?(?: \(market value\))?|market value \(\$\)|equity|value \(usd\)"}
CASH = {"CASH", "USD", "SPAXX", "FDRXX", "FCASH", "SWVXX", "VMFXX", "CORE"}


def read_table(rows):
    """{ticker: [shares, value]} from a broker's export, and the rows that could not be used."""
    for i, r in enumerate(rows[:40]):
        low = [re.sub(r"\s+", " ", str(c).lower().strip()) for c in r]
        col = {k: next((j for j, c in enumerate(low) if re.fullmatch(p, c)), None) for k, p in HEAD.items()}
        if col["ticker"] is not None and (col["shares"] is not None or col["value"] is not None):
            break
    else:
        return None
    out, skipped = {}, []
    for r in rows[i + 1:]:
        cell = lambda k: str(r[col[k]]).strip() if col[k] is not None and len(r) > col[k] else ""
        t = cell("ticker").rstrip("*").strip().upper()
        n, v = documents.number(cell("shares")), documents.number(cell("value"))
        if not t or n is None and v is None:
            continue
        _put(out, skipped, t, n, v)
    return out, skipped


def read_text(text):
    """One holding on each line, such as "AAPL 10" or "MSFT $4,000"."""
    out, skipped = {}, []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        m = re.match(r"([A-Za-z]{1,5}(?:[.\-/][A-Za-z]{1,2})?)(?=[\s,;:]|$)", line)
        nums = [(s, documents.number(x)) for s, x in re.findall(r"(\$?)\s*(\d[\d,]*(?:\.\d+)?)", line[m.end():] if m else "")]
        n, v = next((x for s, x in nums if not s), None), next((x for s, x in nums if s), None)
        if not m or n is None and v is None:
            skipped.append(line[:40])
            continue
        _put(out, skipped, m[1].strip().upper(), n, v)
    return out, skipped


def _put(out, skipped, t, n, v):
    if t in CASH or t == "TOTAL" or t.startswith("PENDING"):
        return
    if not re.fullmatch(SYMBOL, t) or (n or 0) < 0 or (v or 0) < 0:       # options, bonds and short positions
        skipped.append(t[:40])
        return
    o = out.setdefault(t, [None, None])
    for k, x in enumerate((n, v)):
        if x is not None:
            o[k] = (o[k] or 0) + x


def save(got):
    if got is None or not got[0]:
        raise ValueError("No holdings were found. The list needs a ticker and a number of shares or an amount for each one.")
    if len(got[0]) > 300:
        raise ValueError("The list holds up to 300 holdings.")
    db.run("DELETE FROM own")
    db.many("INSERT INTO own(ticker,shares,value,cik,name,added) VALUES(?,?,?,NULL,NULL,?)", [(t, n, v, db.now()) for t, (n, v) in got[0].items()])
    return {"saved": len(got[0]), "skipped": got[1][:20]}


def add_file(name, data):
    pages, rows = documents.read(name, data)
    return save(read_table(rows) if rows else read_text("\n".join(pages)))


def clear():
    db.run("DELETE FROM own")


def _find(ticker):
    """The SEC's ID for an exact ticker: 0 when it is not a company that files results. Only the ticker is sent."""
    s = market.symbol(ticker)
    for r in db.q("SELECT cik,ticker FROM company WHERE ticker<>''"):
        if market.symbol(r["ticker"]) == s:
            return r["cik"]
    j = net.fetch("SEC search", f"https://efts.sec.gov/LATEST/search-index?keysTyped={quote(re.sub(r'[./ ]', '-', ticker))}", ttl=7 * 86400)
    for h in j.get("hits", {}).get("hits", []):
        if s in [market.symbol(t.strip()) for t in (h["_source"].get("tickers") or "").split(",")]:
            return int(h["_id"])
    return 0


def _identify(r):
    try:
        cik = _find(r["ticker"])
        if cik and not analysis.last_end(cik):
            cik = analysis.load_company(cik) or 0
    except (net.SourceError, KeyError, ValueError) as e:
        if not str(e).endswith("not found"):
            return                           # asked again next time
        cik = 0                              # a fund: it has an SEC ID but files no results
    c = db.one("SELECT name FROM company WHERE cik=?", cik) if cik else None
    db.run("UPDATE own SET cik=?, name=? WHERE ticker=?", cik, c and c["name"], r["ticker"])


def page():
    todo = db.q("SELECT * FROM own WHERE cik IS NULL")
    if todo:
        with ThreadPoolExecutor(4) as ex:
            list(ex.map(_identify, todo))
    q, rows = periods.shared(), []
    with ThreadPoolExecutor(6) as ex:
        list(ex.map(lambda r: market.freshen(r["cik"], r["ticker"]), db.q("SELECT * FROM own WHERE cik>0 AND value IS NULL")))
    for r in db.q("SELECT * FROM own"):
        c = db.one("SELECT * FROM company WHERE cik=?", r["cik"]) if r["cik"] else None
        p = market.price(r["ticker"])
        value, basis = r["value"], "your list" if r["value"] is not None else None
        if value is None and p and r["shares"]:
            value, basis = r["shares"] * p["price"], p["date"]
        fl = analysis.company_flows(r["cik"]) if c else None
        n = periods.behind(fl["end"], q) if fl else 0
        rows.append({"ticker": r["ticker"], "name": c["name"] if c else None, "sector": c["sector"] if c else "Not known" if r["cik"] is None else "Funds and others", "cik": r["cik"], "shares": r["shares"], "value": value, "basis": basis,
                     "end": fl and fl["end"], "behind": n, "revenue": fl and fl["flows"].get("revenue"), "watched": bool(c and db.one("SELECT 1 FROM watch WHERE cik=?", r["cik"]))})
    total = sum(r["value"] or 0 for r in rows)
    sect = {}
    for r in rows:
        s = sect.setdefault(r["sector"], {"sector": r["sector"], "value": 0, "holdings": 0})
        s["value"] += r["value"] or 0
        s["holdings"] += 1
        r["share"] = 100 * r["value"] / total if total and r["value"] is not None else None
    for s in sect.values():
        s["share"] = 100 * s["value"] / total if total else None
    return {"rows": sorted(rows, key=lambda r: -(r["value"] or 0)), "sectors": sorted(sect.values(), key=lambda s: -s["value"]), "total": total, "quarter": q, "unpriced": [r["ticker"] for r in rows if r["value"] is None],
            "old": [{"ticker": r["ticker"], "name": r["name"], "end": r["end"], "quarters": r["behind"]} for r in rows if r["behind"]], "none": [r["ticker"] for r in rows if not r["end"]]}
