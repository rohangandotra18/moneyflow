"""Every outside source behind one shape: a function returning a list of readings.

reading = label, channel, kind ('dollars' or 'signal'), value, unit, period, prev (same-length earlier period), url, items, note
"""
import datetime as dt, hashlib, html, json, re, time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import quote
from . import config, db, net, sec

TODAY = lambda: dt.date.today()
ago = lambda days: (TODAY() - dt.timedelta(days=days)).isoformat()

SECTOR_INFO = {  # sector: (industry codes for contracts, search phrase, BLS employment series, futures name)
    "Pharma & biotech": (["3254", "541714"], "biotechnology", "CES3232540001", None),
    "Semiconductors": (["3344"], "semiconductor", "CES3133440001", None),
    "Software & internet": (["5415", "5132"], "software", "CES6054150001", "NASDAQ-100 Consolidated"),
    "Hardware & electronics": (["3341", "3342"], "electronics", "CES3133400001", None),
    "Health care": (["621", "3391"], "medical device", "CES6562000101", None),
    "Autos": (["3361", "3363"], "electric vehicle", "CES3133600101", None),
    "Aerospace & defense": (["3364"], "aerospace", "CES3133640001", None),
    "Energy": (["211", "324"], "oil and gas", "CES1021100001", None),
    "Utilities": (["2211"], "electric grid", "CES4422000001", None),
    "Media & telecom": (["517"], "telecommunications", "CES5051700001", None),
    "Real estate": (["531"], "real estate", "CES5553100001", None),
    "Banks & lenders": (["522"], "banking", "CES5552200001", None),
    "Insurance": (["524"], "insurance", "CES5552400001", None),
    "Investment firms": (["523"], "asset management", "CES5552300001", None),
    "Mining & metals": (["212", "331"], "critical minerals", "CES1021200001", None),
    "Materials": (["3251", "3252", "3253", "3255", "3256", "3259", "322"], "chemicals", "CES3232500001", None),
    "Construction & homebuilding": (["236", "237"], "construction", "CES2000000001", None),
    "Food, drink & tobacco": (["311", "312"], "food processing", "CES3231100001", None),
    "Travel, dining & leisure": (["721", "722"], "tourism", "CES7072000001", None),
    "Transport": (["481", "484", "488"], "freight", "CES4300000001", None),
    "Consumer & retail": (["445", "455"], "retail", "CES4200000001", None),
    "Industrials": (["333"], "industrial machinery", "CES3133300001", None),
    "Business services": (["561"], "business services", "CES6056000001", None),
}


class Target:
    """What the user asked about."""
    def __init__(self, kind, name, terms=None, cik=None, ticker="", sector=None):
        self.kind, self.name, self.cik, self.ticker, self.sector = kind, name, cik, ticker, sector
        self.terms = terms or [name]

    @property
    def topic(self):
        return f"{self.kind}:{self.cik or self.name.lower()}"

    @property
    def short(self):     # company name without legal endings
        n = re.sub(r"[,.]", " ", self.name)
        n = re.sub(r"\b(inc|corp|corporation|co|company|ltd|plc|llc|holdings?|group|platforms|the|sa|ag|nv|/[a-z]+/?)\b", " ", n, flags=re.I)
        return " ".join(n.split()) or self.name


def rd(label, channel, kind, value, unit, period, prev=None, url="", items=(), note="", most=12):
    return dict(label=label, channel=channel, kind=kind, value=value, unit=unit, period=period, prev=prev, url=url, items=list(items)[:most], note=note)


# ---------- dollars ----------
def usaspending(t):
    end = TODAY() - dt.timedelta(days=90)     # defence contracts are published 90 days late
    start = end - dt.timedelta(days=730)
    if t.kind == "company":
        f = {"recipient_search_text": [t.short]}
    elif t.kind == "sector":
        # the site takes industry codes of 2, 4 or 6 digits, so a 3-digit group is asked for by all its 4-digit members
        f = {"naics_codes": {"require": [c + d for c in SECTOR_INFO[t.name][0] for d in ("123456789" if len(c) == 3 else ("",))]}}
    else:
        f = {"keywords": t.terms[:3]}
    # Contracts and grants only: loans and insurance are not money spent
    f["award_type_codes"] = ["A", "B", "C", "D", "02", "03", "04", "05"]
    span = lambda a, b: {**f, "time_period": [{"start_date": a.isoformat(), "end_date": b.isoformat()}]}
    U = "https://api.usaspending.gov/api/v2/search/"
    mid = end - dt.timedelta(days=365)
    def total(a, b):
        j = net.fetch("USAspending", U + "spending_over_time/", body={"group": "fiscal_year", "filters": span(a, b)}, timeout=60)
        return sum(r["aggregated_amount"] or 0 for r in j["results"])
    cat = "awarding_agency" if t.kind == "company" else "recipient"
    with ThreadPoolExecutor(3) as ex:           # three slow questions, asked together
        now, old = ex.submit(total, mid + dt.timedelta(days=1), end), ex.submit(total, start, mid)
        top = ex.submit(lambda: net.fetch("USAspending", U + f"spending_by_category/{cat}/", body={"filters": span(mid + dt.timedelta(days=1), end), "category": cat, "limit": 8}, timeout=60))
    tot, j = [now.result(), old.result()], top.result()
    if not any(tot):
        return []
    items = [{"name": r["name"], "amount": r["amount"]} for r in j["results"] if (r["amount"] or 0) > 0]
    return [rd("US government contracts and grants", "Government spending", "dollars", tot[0], "USD", f"{mid + dt.timedelta(days=1)} to {end}", tot[1] if tot[1] > 0 else None,
               "https://www.usaspending.gov/search", items,
               "New commitments, not cash paid. " + ("Matched by recipient name." if t.kind == "company" else "Matched by industry code." if t.kind == "sector" else "Matched by keyword, so some awards may be only loosely related."))]


def _phrase(t):
    return SECTOR_INFO[t.name][1] if t.kind == "sector" else t.terms[0]


def eu_tenders(t):
    term = (t.short if t.kind == "company" else _phrase(t)).replace('"', "")
    a, b, c = (d.replace("-", "") for d in (ago(0), ago(365), ago(730)))
    def ask(x, y, n):
        return net.fetch("EU tenders (TED)", "https://api.ted.europa.eu/v3/notices/search",
                         body={"query": f'FT~"{term}" AND notice-type=can-standard AND publication-date>={x} AND publication-date<{y} SORT BY publication-date DESC',
                               "fields": ["publication-number", "notice-title", "total-value", "total-value-cur", "buyer-country", "publication-date"], "limit": n})
    cur, old = ask(b, a, 100), ask(c, b, 1)
    items, total = [], 0
    for n in cur.get("notices", []):
        v, cc = n.get("total-value"), n.get("total-value-cur")
        v = v[0] if isinstance(v, list) and v else v
        cc = cc[0] if isinstance(cc, list) and cc else cc
        ti = n.get("notice-title") or {}
        ti = ti.get("eng") or next(iter(ti.values()), "") if isinstance(ti, dict) else str(ti)
        try:
            v = float(v)
        except (TypeError, ValueError):
            v = None
        items.append({"name": (ti[0] if isinstance(ti, list) else ti)[:140], "amount": v, "unit": cc, "date": n["publication-date"][:10],
                      "url": f"https://ted.europa.eu/en/notice/{n['publication-number']}"})
    k = cur.get("totalNoticeCount", len(items))
    if not k:
        return []
    items.sort(key=lambda i: -(i["amount"] or 0))
    return [rd("EU contract award notices", "Government spending", "signal", k, "notices", "last 12 months", old.get("totalNoticeCount"),
               "https://ted.europa.eu", items, "A count of notices mentioning the term. Listed amounts are whole contracts, which may cover other things.")]


def uk_contracts(t):
    j = net.fetch("UK Contracts Finder", "https://www.contractsfinder.service.gov.uk/api/rest/2/search_notices/json",
                  body={"searchCriteria": {"keyword": '"%s"' % (t.short if t.kind == "company" else _phrase(t)).replace('"', ""), "types": ["Contract"], "statuses": ["Awarded"], "publishedFrom": ago(365)}, "size": 100})
    items = []
    for n in j.get("noticeList") or []:
        i = n["item"]
        items.append({"name": html.unescape(i.get("title", ""))[:140], "amount": i.get("awardedValue") or i.get("valueHigh"), "unit": "GBP",
                      "date": (i.get("publishedDate") or "")[:10], "url": f"https://www.contractsfinder.service.gov.uk/Notice/{i['id']}"})
    items.sort(key=lambda i: -(i["amount"] or 0))
    return [rd("UK awarded contract notices", "Government spending", "signal", j["hitCount"], "notices", "last 12 months", None,
               "https://www.contractsfinder.service.gov.uk", items, "Keyword matches; amounts are whole contracts.")] if j.get("hitCount") else []


def nih(t):
    if t.kind == "company":
        return []
    yr = TODAY().year - (0 if TODAY().month >= 10 else 1)     # last complete federal fiscal year
    out = []
    for y in (yr, yr - 1):
        tot, items, off, n = 0, [], 0, None
        while off < 2500 and (n is None or off < n):
            j = net.fetch("NIH grants", "https://api.reporter.nih.gov/v2/projects/search", ttl=3 * 86400,
                          body={"criteria": {"advanced_text_search": {"operator": "and", "search_field": "projecttitle", "search_text": f'"{_phrase(t)}"'}, "fiscal_years": [y], "exclude_subprojects": True},
                                "include_fields": ["AwardAmount", "Organization", "ProjectTitle", "ProjectDetailUrl"], "limit": 500, "offset": off})
            n = j["meta"]["total"]
            for r in j["results"]:
                tot += r.get("award_amount") or 0
                items.append({"name": f"{(r.get('organization') or {}).get('org_name', '')}: {r['project_title']}"[:160], "amount": r.get("award_amount"), "url": r.get("project_detail_url")})
            off += 500
        out.append((tot, items, n))
    items = sorted(out[0][1], key=lambda i: -(i["amount"] or 0))
    if not out[0][2]:
        return []
    full = max(o[2] for o in out) <= 2500
    return [rd("NIH research grants", "Public research money", "dollars", out[0][0], "USD", f"fiscal year {yr}", out[1][0] if full else None,
               "https://reporter.nih.gov", items, "Grants whose title names the topic." if full else "Total covers the first 2,500 matching grants only.")]


def nsf(t):
    if t.kind == "company":
        return []
    f = lambda d: dt.date.fromisoformat(d).strftime("%m/%d/%Y")
    res = []
    for a, b in ((ago(365), ago(0)), (ago(730), ago(366))):
        tot, items = 0, []
        for off in range(0, 500, 100):
            u = f"https://api.nsf.gov/services/v1/awards.json?keyword={quote(chr(34) + _phrase(t) + chr(34))}&rpp=100&offset={off}&dateStart={f(a)}&dateEnd={f(b)}&printFields=id,title,awardeeName,fundsObligatedAmt,date"
            aw = net.fetch("NSF grants", u, ttl=3 * 86400)["response"].get("award", [])
            for r in aw:
                v = float(r.get("fundsObligatedAmt") or 0)
                tot += v
                items.append({"name": f"{r.get('awardeeName', '')}: {r['title']}"[:160], "amount": v, "date": r.get("date"), "url": f"https://www.nsf.gov/awardsearch/showAward?AWD_ID={r['id']}"})
            if len(aw) < 100:
                break
        res.append((tot, items))
    if not res[0][1]:
        return []
    capped = max(len(r[1]) for r in res) >= 500
    return [rd("NSF research grants", "Public research money", "dollars", res[0][0], "USD", "last 12 months", None if capped else res[1][0], "https://www.nsf.gov/awardsearch/",
               sorted(res[0][1], key=lambda i: -i["amount"]), "Total covers the first 500 matching grants only." if capped else "")]


def _fts(q, forms, start, end):
    return net.fetch("SEC filing search", f"https://efts.sec.gov/LATEST/search-index?q={quote(q)}&forms={quote(forms)}&dateRange=custom&startdt={start}&enddt={end}")


def _entity(s):
    m = re.match(r"(.*?)\s+(?:\(([^()]*)\)\s+)?\(CIK (\d+)\)", s)
    return (m[1].strip(), (m[2] or "").split(",")[0], int(m[3])) if m else (s, "", 0)


def private_raises(t):
    """SEC Form D notices. Amounts need the filing itself, which the SEC serves only to identified clients."""
    if t.kind == "company":
        return []
    q = f'"{_phrase(t)}"'
    cur, old = _fts(q, "D", ago(365), ago(0)), _fts(q, "D", ago(730), ago(366))
    n = cur["hits"]["total"]["value"]
    if not n:
        return []
    items, known, seen = [], 0, set()
    for h in cur["hits"]["hits"][:40]:
        s = h["_source"]
        name, _, cik = _entity(s["display_names"][0])
        if cik in seen:
            continue
        seen.add(cik)
        it = {"name": name, "date": s["file_date"], "amount": None, "url": sec.filing_url(cik, s["adsh"])}
        if config.load()["contact_email"] and len(items) < 20:
            try:
                x = net.fetch("SEC filings archive", f"https://www.sec.gov/Archives/edgar/data/{cik}/{s['adsh'].replace('-', '')}/primary_doc.xml", as_json=False, ttl=90 * 86400)
                it["amount"] = form_d_amount(x)
                known += it["amount"] or 0
            except net.SourceError:
                pass
        items.append(it)
    out = [rd("Private raises (SEC Form D notices)", "Private fundraising", "signal", n, "notices", "last 12 months", old["hits"]["total"]["value"],
              "https://efts.sec.gov/LATEST/search-index", items, "Counts only notices whose text contains the phrase; most raises do not describe their technology."
              + ("" if known else " Add a contact email in Settings to load amounts."))]
    if known:
        out.append(rd("Amount sold in the notices listed", "Private fundraising", "dollars", known, "USD", "last 12 months", None, "", [], f"Sum of up to {len(items)} notices, not the whole market."))
    return out


def form_d_amount(xml):
    r = ET.fromstring(re.sub(r"<!DOCTYPE[^>]*>", "", xml))
    v = r.findtext(".//totalAmountSold")
    return float(v) if v and v.replace(".", "").isdigit() else None


def holdings_13f(t):
    """Large fund managers that report owning the company."""
    from . import market
    if t.kind != "company" or market.holdings(t.ticker):       # the share-by-share comparison replaces this count
        return []
    q = f'"{t.short}"'
    cur, old = _fts(q, "13F-HR", ago(100), ago(0)), _fts(q, "13F-HR", ago(191), ago(100))
    n = cur["hits"]["total"]
    if not n["value"]:
        return []
    capped = n["relation"] != "eq" or n["value"] >= 10000 or old["hits"]["total"]["relation"] != "eq"
    return [rd("Fund managers' 13F reports naming the company", "Institutional holdings", "signal", n["value"], "reports", "last 100 days",
               None if capped else old["hits"]["total"]["value"], "https://www.sec.gov/edgar/search/", [], "Counts reports, not share amounts.")]


def deals(t):
    if t.kind == "company":
        p = sec.profile(t.cik)
        names = {"1.01": "Signed a major agreement", "2.01": "Completed a purchase or sale", "2.03": "Took on major debt", "3.02": "Sold unregistered shares", "2.05": "Restructuring costs"}
        items = [{"name": "; ".join(names[i] for i in (f["items"] or "").split(",") if i in names), "date": f["date"], "amount": None, "url": sec.filing_url(t.cik, f["accn"])}
                 for f in p["filings"] if f["form"] == "8-K" and f["date"] >= ago(365) and any(i in names for i in (f["items"] or "").split(","))]
        return [rd("Major deal and financing announcements", "Deals", "signal", len(items), "filings", "last 12 months", None, "", items)] if items else []
    q = f'"{_phrase(t)}" "definitive agreement"'
    cur, old = _fts(q, "8-K", ago(180), ago(0)), _fts(q, "8-K", ago(361), ago(181))
    n = cur["hits"]["total"]["value"]
    items = [{"name": _entity(h["_source"]["display_names"][0])[0], "date": h["_source"]["file_date"], "amount": None,
              "url": sec.filing_url(int(h["_source"]["ciks"][0]), h["_source"]["adsh"])} for h in cur["hits"]["hits"]]
    return [rd("Company filings naming the topic and a definitive agreement", "Deals", "signal", n, "filings", "last 6 months", old["hits"]["total"]["value"], "", items)] if n else []


# ---------- signals ----------
BOARDS = {
    "greenhouse": ("https://boards-api.greenhouse.io/v1/boards/{}/jobs", lambda j: [(x["title"], (x.get("departments") or [{}])[0].get("name", ""), x["absolute_url"], (x.get("first_published") or x.get("updated_at") or "")[:10], (x.get("location") or {}).get("name") or "") for x in j["jobs"]]),
    "lever": ("https://api.lever.co/v0/postings/{}?mode=json", lambda j: [(x["text"], (x.get("categories") or {}).get("team", ""), x["hostedUrl"], dt.date.fromtimestamp(x["createdAt"] / 1000).isoformat(), (x.get("categories") or {}).get("location") or "") for x in j]),
    "ashby": ("https://api.ashbyhq.com/posting-api/job-board/{}", lambda j: [(x["title"], x.get("department", ""), x["jobUrl"], x["publishedAt"][:10], x.get("location") or "") for x in j["jobs"]]),
    "smartrecruiters": ("https://api.smartrecruiters.com/v1/companies/{}/postings?limit=100", lambda j: [(x["name"], (x.get("department") or {}).get("label", ""), f"https://jobs.smartrecruiters.com/{x['company']['identifier']}/{x['id']}", x["releasedDate"][:10], ", ".join(v for v in ((x.get("location") or {}).get(k) for k in ("city", "region", "country")) if v)) for x in j["content"]]),
}


def read_board(kind, token, **k):
    u, parse = BOARDS[kind]
    j = net.fetch(f"Job boards ({kind})", u.format(quote(token)), ttl=86400, **k)
    jobs = parse(j)
    return jobs, (j.get("totalFound") if kind == "smartrecruiters" else len(jobs))


def find_board(name):
    """Look for the company's own job board. Kept in found_source, on trial until it has worked three times."""
    r = db.one("SELECT kind, token FROM found_source WHERE name=? AND kind NOT IN('series','feed') AND status IN('trial','kept') ORDER BY ok DESC", name)
    if r:
        return r["kind"], r["token"]
    if db.one("SELECT 1 FROM found_source WHERE name=? AND status='none' AND added>date('now','-30 day')", name):
        return None
    words = re.sub(r"[^a-z0-9 ]", "", name.lower()).split()
    if not words or len("".join(words)) < 3:
        return None
    for tok in dict.fromkeys(["".join(words), "-".join(words)]):     # full name only: a first word alone often hits a different company
        def look(kind):
            try:
                return kind, *read_board(kind, tok, tries=1, timeout=8)
            except (net.SourceError, KeyError, TypeError):
                return kind, None, 0
        with ThreadPoolExecutor(4) as ex:
            got = list(ex.map(look, BOARDS))
        for kind, jobs, n in got:
            if n:
                db.run("INSERT OR REPLACE INTO found_source(kind,token,name,status,ok,fail,added) VALUES(?,?,?,'trial',1,0,?)", kind, tok, name, db.now())
                db.log_change("source found", f"Found {name}'s job board on {kind}", {"open_jobs": n, "address": tok}, status="trial")
                return kind, tok
    db.run("INSERT OR REPLACE INTO found_source(kind,token,name,status,ok,fail,added) VALUES('board',?,?,'none',0,0,?)", "none:" + name, name, db.now())
    return None


def hiring(t):
    names = [t.short] if t.kind == "company" else [c["short"] for c in getattr(t, "companies", [])[:12]]
    out, total, items = [], 0, []
    word = None if t.kind != "technology" else t.terms[0].lower()
    with ThreadPoolExecutor(8) as ex:        # each service is still paced separately
        boards = list(ex.map(find_board, names))
    for name, b in zip(names, boards):
        if not b:
            continue
        try:
            jobs, n = read_board(*b)
            db.run("UPDATE found_source SET ok=ok+1, status=CASE WHEN ok>=2 THEN 'kept' ELSE status END WHERE kind=? AND token=?", *b)
        except (net.SourceError, KeyError, TypeError):
            db.run("UPDATE found_source SET fail=fail+1, status=CASE WHEN fail>=3 AND ok<fail THEN 'dropped' ELSE status END WHERE kind=? AND token=?", *b)
            continue
        new = sum(d >= ago(30) for *_, d in jobs)
        if t.kind == "company":
            dep = {}
            for _, dd, _, _ in jobs:
                dep[dd or "Other"] = dep.get(dd or "Other", 0) + 1
            items = [{"name": k, "amount": v, "unit": "jobs"} for k, v in sorted(dep.items(), key=lambda x: -x[1])]
            total = n
        else:
            k = sum(word in j[0].lower() for j in jobs) if word else n
            total += k
            items.append({"name": f"{name}: {n} open, {new} posted in 30 days", "amount": k, "unit": "jobs"})
    if items:
        out.append(rd("Open jobs on company boards", "Hiring", "signal", total, "jobs", "today", None, "", items, "Only companies using Greenhouse, Lever, Ashby or SmartRecruiters."))
    return out


def bls_ok(j):
    """The BLS answers 'success' even when it refuses, so the reason has to be read from its message."""
    if any("threshold" in m for m in j.get("message") or []):
        db.keep_state("bls_wait", time.time() + 6 * 3600)
        raise net._quiet("the free daily allowance is used up; it resets within a day")
    return j.get("status") == "REQUEST_SUCCEEDED"


def bls_key():
    k = config.load()["bls_key"]
    return {"registrationkey": k} if k else {}


def bls(t):
    sec_name = t.name if t.kind == "sector" else t.sector
    if t.kind == "technology" or sec_name not in SECTOR_INFO:
        return []
    ids = sorted({v[2] for v in SECTOR_INFO.values()})
    y = TODAY().year
    j = net.fetch("BLS jobs data", "https://api.bls.gov/publicAPI/v2/timeseries/data/", ttl=3 * 86400,
                  body={"seriesid": ids, "startyear": str(y - 2), "endyear": str(y), **bls_key()}, validate=bls_ok)
    for s in j["Results"]["series"]:
        if s["seriesID"] == SECTOR_INFO[sec_name][2]:
            d = {(x["year"], x["period"]): x["value"].replace(",", "") for x in s["data"]}
            d = {k: float(v) for k, v in d.items() if re.fullmatch(r"[\d.]+", v)}
            if not d:
                return []
            k = max(d)
            pv = d.get((str(int(k[0]) - 1), k[1]))
            return [rd(f"US jobs in {sec_name}", "Hiring", "signal", d[k] * 1000, "people", f"{k[0]}-{k[1][1:]} vs a year earlier", pv and pv * 1000, f"https://data.bls.gov/timeseries/{s['seriesID']}")]
    return []


def research(t):
    if t.kind == "company":
        return []
    out, ph = [], _phrase(t)
    span = lambda a, b: f"{a.replace('-', '')}0000+TO+{b.replace('-', '')}2359"
    n, items = [], []
    for a, b in ((ago(365), ago(0)), (ago(730), ago(366))):
        x = net.fetch("arXiv", f"https://export.arxiv.org/api/query?search_query=all:%22{quote(ph)}%22+AND+submittedDate:[{span(a, b)}]&max_results=6&sortBy=submittedDate", as_json=False, validate=lambda s: "<feed" in s)
        r = ET.fromstring(x)
        n.append(int(r.findtext("{http://a9.com/-/spec/opensearch/1.1/}totalResults") or 0))
        if not items:
            A = "{http://www.w3.org/2005/Atom}"
            items = [{"name": " ".join(e.findtext(A + "title").split()), "date": e.findtext(A + "published")[:10], "url": e.findtext(A + "id")} for e in r.findall(A + "entry")]
    if n[0]:
        out.append(rd("Research papers (arXiv)", "Technology momentum", "signal", n[0], "papers", "last 12 months", n[1], "https://arxiv.org", items))
    return out


def github(t):
    if t.kind != "technology":
        return []
    n = []
    for a, b in ((ago(365), ago(0)), (ago(730), ago(366))):
        j = net.fetch("GitHub", f"https://api.github.com/search/repositories?q={quote(chr(34) + t.terms[0] + chr(34))}+created:{a}..{b}&sort=stars&per_page=8")
        n.append(j)
    items = [{"name": r["full_name"], "amount": r["stargazers_count"], "unit": "stars", "url": r["html_url"]} for r in n[0]["items"]]
    return [rd("New open-source projects", "Technology momentum", "signal", n[0]["total_count"], "projects", "last 12 months", n[1]["total_count"], "https://github.com", items)] if n[0]["total_count"] else []


def hacker_news(t):
    now, y = int(time.time() // 86400 * 86400), 365 * 86400
    q = quote('"' + (t.short if t.kind == "company" else _phrase(t)) + '"')
    r = [net.fetch("Hacker News", f"https://hn.algolia.com/api/v1/search?query={q}&tags=story&hitsPerPage=8&advancedSyntax=true&numericFilters=created_at_i>{a},created_at_i<={b}") for a, b in ((now - y, now), (now - 2 * y, now - y))]
    items = [{"name": h["title"], "amount": h["points"], "unit": "points", "date": h["created_at"][:10], "url": f"https://news.ycombinator.com/item?id={h['objectID']}"} for h in r[0]["hits"]]
    return [rd("Hacker News stories", "Attention", "signal", r[0]["nbHits"], "stories", "last 12 months", r[1]["nbHits"], "https://news.ycombinator.com", items)] if r[0]["nbHits"] else []


def wikipedia(t):
    name = t.short if t.kind == "company" else _phrase(t)
    s = net.fetch("Wikipedia", f"https://en.wikipedia.org/w/api.php?action=query&list=search&srsearch={quote(name)}&srlimit=1&format=json", ttl=30 * 86400)["query"]["search"]
    if not s:
        return []
    title = s[0]["title"]
    a, b = ago(731).replace("-", ""), ago(1).replace("-", "")
    v = [x["views"] for x in net.fetch("Wikipedia", f"https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/en.wikipedia/all-access/user/{quote(title.replace(' ', '_'), safe='')}/daily/{a}/{b}")["items"]]
    if len(v) < 456:
        return []
    return [rd(f"Wikipedia views: {title}", "Attention", "signal", sum(v[-90:]), "views", "last 90 days vs same days last year", sum(v[-455:-365]), f"https://en.wikipedia.org/wiki/{quote(title.replace(' ', '_'))}")]


def trials(t):
    if t.kind == "technology" or t.sector not in ("Pharma & biotech", "Health care") and t.name not in ("Pharma & biotech",):
        return []
    who = f"query.spons={quote(t.short)}&" if t.kind == "company" else ""
    n = []
    for a, b in ((ago(365), ago(0)), (ago(730), ago(366))):
        n.append(net.fetch("ClinicalTrials.gov", f"https://clinicaltrials.gov/api/v2/studies?{who}filter.advanced=AREA%5BStudyFirstPostDate%5DRANGE%5B{a},{b}%5D&pageSize=10&countTotal=true&sort=StudyFirstPostDate:desc"))
    items = [{"name": s["protocolSection"]["identificationModule"]["briefTitle"], "url": "https://clinicaltrials.gov/study/" + s["protocolSection"]["identificationModule"]["nctId"]} for s in n[0]["studies"]]
    return [rd("New drug and device trials", "Drug pipelines", "signal", n[0]["totalCount"], "trials", "last 12 months", n[1]["totalCount"], "https://clinicaltrials.gov", items)] if n[0]["totalCount"] else []


def policy(t):
    if t.kind == "company":
        return []
    r = [net.fetch("Federal Register", f"https://www.federalregister.gov/api/v1/documents.json?conditions%5Bterm%5D={quote(chr(34) + _phrase(t) + chr(34))}&conditions%5Bpublication_date%5D%5Bgte%5D={a}&conditions%5Bpublication_date%5D%5Blte%5D={b}&per_page=8&order=newest") for a, b in ((ago(365), ago(0)), (ago(730), ago(366)))]
    items = [{"name": d["title"][:160], "date": d["publication_date"], "url": d["html_url"]} for d in r[0].get("results", [])]
    return [rd("US government rules and notices", "Policy and influence", "signal", r[0]["count"], "documents", "last 12 months", r[1]["count"], "https://www.federalregister.gov", items)] if r[0]["count"] else []


def lobbying(t):
    if t.kind != "company":
        return []
    def year(y):
        tot, url, q = 0, f"https://lda.gov/api/v1/filings/?client_name={quote(t.short)}&filing_year={y}&page_size=25", {}
        for _ in range(4):
            j = net.fetch("US lobbying disclosures", url)
            for r in j["results"]:
                if not r["filing_type"].startswith("Q"):
                    continue
                k = r["filing_period"]
                if r.get("expenses"):       # in-house total, which already includes outside firms
                    q.setdefault(k, {})["own"] = float(r["expenses"])
                elif r.get("income"):
                    d = q.setdefault(k, {})
                    d["firms"] = d.get("firms", 0) + float(r["income"])
            url = j.get("next")
            if not url:
                break
        return {k: v.get("own", v.get("firms", 0)) for k, v in q.items()}
    y = TODAY().year if TODAY().month > 4 else TODAY().year - 1
    cur, old = year(y), year(y - 1)
    both = set(cur) & set(old)
    if not cur:
        return []
    ks = both or set(cur)
    return [rd("Lobbying spending", "Policy and influence", "dollars", sum(cur[k] for k in ks), "USD", f"{y}, {len(ks)} quarter{'s' if len(ks) != 1 else ''}", sum(old[k] for k in ks) if both else None, "https://lda.gov", [], "Matched by client name.")]


def headlines(t):
    q = t.short if t.kind == "company" else _phrase(t)
    x = net.fetch("Google News", f"https://news.google.com/rss/search?q={quote(chr(34) + q + chr(34) + ' (funding OR investment OR deal OR acquires OR contract) when:30d')}&hl=en-US&gl=US&ceid=US:en", as_json=False, ttl=6 * 3600, validate=lambda s: "<rss" in s)
    items = []
    for i in ET.fromstring(x).iter("item"):
        try:
            d = dt.datetime.strptime(i.findtext("pubDate")[:16], "%a, %d %b %Y").date().isoformat()
        except (TypeError, ValueError):
            d = ""
        items.append({"name": i.findtext("title"), "date": d, "url": i.findtext("link")})
    items.sort(key=lambda i: i["date"], reverse=True)
    return [rd("Money headlines", "News", "signal", len(items), "headlines", "last 30 days (feed shows up to 100)", None, "https://news.google.com", items)] if items else []


def short_sales(t):
    if t.kind != "company" or not t.ticker:
        return []
    share, d, dates = [], TODAY(), []
    while len(share) < 10 and (TODAY() - d).days < 20:
        d -= dt.timedelta(days=1)
        if d.weekday() > 4:
            continue
        try:
            x = net.fetch("FINRA short sales", f"https://cdn.finra.org/equity/regsho/daily/CNMSshvol{d:%Y%m%d}.txt", as_json=False, ttl=90 * 86400)
        except net.SourceError:
            continue
        m = re.search(rf"^\d+\|{re.escape(t.ticker.replace('-', '/'))}\|([\d.]+)\|[\d.]+\|([\d.]+)\|", x, re.M)
        if m and float(m[2]):
            share.append(float(m[1]) / float(m[2])); dates.append(d)
    if len(share) < 6:
        return []
    k = len(share) // 2
    return [rd("Short-sale share of off-exchange volume", "Market activity", "signal", 100 * sum(share[:k]) / k, "%", f"{k} trading days to {dates[0]}", 100 * sum(share[k:]) / len(share[k:]), "https://www.finra.org", [],
               "Includes routine market-maker activity; it is not a count of open bets against the stock.")]


# ---------- whole economy ----------
def macro(_=None):
    jobs = [treasury_cash, treasury_borrowing, banks, house_prices, foreign_treasuries, stablecoins, futures, rates, investment_abroad, eu_investment, growth_outlook, world_credit]
    out = []
    for f in jobs:
        try:
            out += f()
        except (net.SourceError, KeyError, IndexError, TypeError, ValueError, ET.ParseError) as e:
            net._note(f.__name__.replace("_", " "), e)
    return out


def news_tone():
    """San Francisco Fed: how positive or negative US newspapers' economic coverage is, day by day since 1980."""
    x = net.fetch("San Francisco Fed", "https://www.frbsf.org/wp-content/uploads/news-sentiment-chart-1.csv", as_json=False, ttl=86400, validate=lambda s: s.lower().startswith("date,"))
    v = []
    for l in x.splitlines()[1:]:
        d, _, n = l.partition(",")
        if n.strip():
            v.append((dt.datetime.strptime(d.strip(), "%m/%d/%Y").date().isoformat(), float(n)))
    v.sort()
    day, now = v[-1]
    if len(v) < 5000 or day < ago(45):
        raise net.SourceError("the index is out of date")
    at = lambda n: next((x for d, x in reversed(v) if d <= (dt.date.fromisoformat(day) - dt.timedelta(days=n)).isoformat()), None)
    two = [p for p in v if p[0] >= (dt.date.fromisoformat(day) - dt.timedelta(days=730)).isoformat()]
    return {"date": day, "now": now, "month": at(30), "year": at(365), "above": 100 * sum(x < now for _, x in v) / len(v), "since": v[0][0][:4], "points": [list(p) for p in two[::-7]][::-1],
            "url": "https://www.frbsf.org/research-and-insights/data-and-indicators/daily-news-sentiment-index/"}


def consumer_tone():
    """University of Michigan Surveys of Consumers: what US households say about their finances and the economy (1966 = 100)."""
    x = net.fetch("University of Michigan", "https://www.sca.isr.umich.edu/files/tbcics.csv", as_json=False, ttl=86400, validate=lambda s: "SENTIMENT" in s.upper())
    v = []
    for l in x.splitlines():
        c = [y.strip() for y in l.split(",")]
        if len(c) > 4 and c[1].isdigit() and c[4]:
            v.append((dt.datetime.strptime(f"{c[0]} {c[1]}", "%B %Y").date().isoformat(), float(c[4])))
    v.sort()
    if len(v) < 6 or v[-1][0] < ago(100):
        raise net.SourceError("the survey is out of date")
    was = {d: n for d, n in v}
    day, now = v[-1]
    return {"date": day, "now": now, "month": v[-2][1], "year": was.get(f"{int(day[:4]) - 1}{day[4:]}"), "points": [list(p) for p in v], "url": "https://www.sca.isr.umich.edu/"}


def sentiment():
    """Measured mood about the US economy. One source failing never loses the other."""
    out = {}
    for k, f in (("news", news_tone), ("consumers", consumer_tone)):
        try:
            out[k] = f()
        except (net.SourceError, KeyError, IndexError, TypeError, ValueError) as e:
            net._note(f.__name__.replace("_", " "), e)
    return out


def treasury_cash():
    j = net.fetch("US Treasury", "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/dts/operating_cash_balance?filter=account_type:eq:Treasury%20General%20Account%20(TGA)%20Closing%20Balance&page%5Bsize%5D=70&sort=-record_date")["data"]
    v = [(r["record_date"], float(r["open_today_bal"]) * 1e6) for r in j if r["open_today_bal"] not in ("null", None)]
    return [rd("US government cash account", "Banking and government cash", "dollars", v[0][1], "USD", f"{v[0][0]} vs {v[-1][0]}", v[-1][1], "https://fiscaldata.treasury.gov", [], "A balance. When it rises, cash is moving out of the banking system.")]


def banks():
    j = net.fetch("FDIC", f"https://api.fdic.gov/banks/financials?filters=REPDTE:%5B{ago(560).replace('-', '')}%20TO%20{ago(0).replace('-', '')}%5D&agg_by=REPDTE&agg_sum_fields=ASSET,DEP,LNLSNET&agg_limit=8&limit=0", ttl=3 * 86400)["data"]
    d = {r["data"]["REPDTE"]: r["data"] for r in j}
    k = max(d)
    p = d.get(str(int(k[:4]) - 1) + k[4:])
    ds = f"{k[:4]}-{k[4:6]}-{k[6:]} vs a year earlier"
    return [rd(n, "Banking and government cash", "dollars", d[k][f] * 1000, "USD", ds, p and p[f] * 1000, "https://banks.data.fdic.gov", [], "A balance across all insured banks.") for n, f in (("Bank deposits", "sum_DEP"), ("Bank loans", "sum_LNLSNET"))]


def treasury_borrowing():
    """What the US government sold at auction. Most of it replaces older debt that came due."""
    j = net.fetch("US Treasury auctions", f"https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/od/auctions_query?fields=auction_date,security_type,total_accepted&filter=auction_date:gte:{ago(320)},auction_date:lte:{ago(0)}&page%5Bsize%5D=2000")["data"]
    j = [(r["auction_date"], r["security_type"], float(r["total_accepted"])) for r in j if r["total_accepted"] not in ("null", None, "")]
    last = max(r[0] for r in j)             # the list can run weeks behind, so count back from its newest auction
    if last < ago(130):
        raise net.SourceError("the auction list is out of date")
    back = lambda n: (dt.date.fromisoformat(last) - dt.timedelta(days=n)).isoformat()
    now, was, kinds = 0, 0, {}
    for d, k, v in j:
        if d > back(91):
            now += v
            kinds[k] = kinds.get(k, 0) + v
        elif d > back(182):
            was += v
    return [rd("US government debt sold at auction", "Banking and government cash", "dollars", now, "USD", f"13 weeks to {last} vs the 13 before", was or None, "https://fiscaldata.treasury.gov", [{"name": f"{k}s", "amount": v} for k, v in sorted(kinds.items(), key=lambda x: -x[1])], "Mostly replaces older debt that came due, so it is not all new borrowing.")]


def house_prices():
    x = net.fetch("FHFA house prices", "https://www.fhfa.gov/hpi/download/quarterly_datasets/hpi_po_us_and_census.txt", as_json=False, ttl=7 * 86400, validate=lambda s: s.startswith("division"))
    names = {"DV_ENC": "Midwest, east", "DV_ESC": "South, east central", "DV_MA": "Mid-Atlantic", "DV_MT": "Mountain states", "DV_NE": "New England", "DV_PAC": "Pacific coast", "DV_SA": "South Atlantic", "DV_WNC": "Midwest, west", "DV_WSC": "South, west central"}
    d = {}
    for l in x.splitlines()[1:]:
        p = l.split("\t")
        if len(p) > 4 and re.fullmatch(r"[\d.]+", p[4]):
            d.setdefault(p[0], {})[f"{p[1]} Q{p[2]}"] = float(p[4])
    k = max(d["USA"])
    b = f"{int(k[:4]) - 1}{k[4:]}"
    grow = lambda s: 100 * (s[k] / s[b] - 1)
    items = sorted(({"name": n, "amount": grow(d[c]), "unit": "% in a year"} for c, n in names.items() if c in d and k in d[c] and b in d[c]), key=lambda i: -i["amount"])
    kb = f"{int(b[:4]) - 1}{b[4:]}"
    return [rd("US house prices, yearly rise", "Household wealth", "signal", grow(d["USA"]), "%", f"{k} vs {b}", 100 * (d["USA"][b] / d["USA"][kb] - 1), "https://www.fhfa.gov/data/hpi", items)]


def usd(v):
    from .analysis import money
    return money(v)


def plain(c):
    c = c.strip()
    return {"China, Mainland": "Mainland China", "Hong Kong SAR, China": "Hong Kong", "Korea, South": "South Korea", "Korea, Rep.": "South Korea"}.get(c, c)


def foreign_treasuries():
    x = net.fetch("Treasury TIC", "https://ticdata.treasury.gov/resource-center/data-chart-center/tic/Documents/slt_table5.txt", as_json=False, ttl=3 * 86400, validate=lambda s: "Country\t" in s)
    rows = [l.strip("\r").split("\t") for l in x.splitlines()]
    i = next(i for i, r in enumerate(rows) if r[0] == "Country")
    head, items, tot = rows[i], [], None
    num = lambda s: float(s.replace(",", ""))
    for r in rows[i + 1:]:
        if len(r) < 14 or not re.match(r"[\d,.]+$", r[1].strip()):
            continue
        if r[0].strip() == "Grand Total":
            tot = (num(r[1]), num(r[13]))
            break
        a, b = num(r[1]) * 1e9, num(r[13]) * 1e9
        items.append({"name": r[0].strip(), "amount": a - b, "say": f"{plain(r[0])} held {usd(a)} of US Treasuries in {head[1]}, {'up' if a >= b else 'down'} from {usd(b)} in {head[13]}. The change includes price moves."})
    items.sort(key=lambda i: -abs(i["amount"]))
    return [rd("Foreign holdings of US Treasuries", "Cross-border holdings", "dollars", tot[0] * 1e9, "USD", f"{head[1]} vs {head[13]}", tot[1] * 1e9, "https://ticdata.treasury.gov", items, "Changes include price moves, not only buying and selling. Listed amounts are one-year changes.", 40)]


def stablecoins():
    j = net.fetch("DefiLlama", "https://stablecoins.llama.fi/stablecoincharts/all")
    f = lambda r: r["totalCirculatingUSD"]["peggedUSD"]
    return [rd("Dollar stablecoins in circulation", "Crypto", "dollars", f(j[-1]), "USD", "now vs 90 days ago", f(j[-91]), "https://defillama.com/stablecoins", [], "Growth means dollars moved into crypto.")]


FUT = {"E-MINI S&P 500 -": "S&P 500", "NASDAQ MINI -": "Nasdaq 100", "RUSSELL E-MINI -": "Small companies (Russell 2000)", "BITCOIN -": "Bitcoin", "UST 10Y NOTE -": "10-year Treasuries",
       "E-MINI S&P TECHNOLOGY INDEX -": "Technology", "E-MINI S&P ENERGY INDEX -": "Energy", "E-MINI S&P HEALTH CARE INDEX -": "Health care", "E-MINI S&P FINANCIAL INDEX -": "Financials", "E-MINI S&P INDUSTRIAL INDEX -": "Industrials", "E-MINI S&P UTILITIES INDEX -": "Utilities"}


def futures():
    j = net.fetch("CFTC futures", "https://publicreporting.cftc.gov/resource/gpe5-46if.json?$limit=20000&$select=market_and_exchange_names,report_date_as_yyyy_mm_dd,asset_mgr_positions_long,asset_mgr_positions_short,open_interest_all&$where=" + quote(f"report_date_as_yyyy_mm_dd>'{ago(110)}' AND futonly_or_combined='FutOnly'"))
    m = {}
    for r in j:
        for k, n in FUT.items():
            if r["market_and_exchange_names"].startswith(k):
                m.setdefault(n, {})[r["report_date_as_yyyy_mm_dd"][:10]] = 100 * (float(r["asset_mgr_positions_long"]) - float(r["asset_mgr_positions_short"])) / max(1, float(r["open_interest_all"]))
    items = []
    for n, d in m.items():
        ks = sorted(d)
        items.append({"name": f"{n}: net {d[ks[-1]]:.0f}% of open positions", "amount": d[ks[-1]] - d[ks[max(0, len(ks) - 13)]], "unit": "points in 12 weeks", "date": ks[-1]})
    if not items:
        raise net.SourceError("no matching futures markets")
    items.sort(key=lambda i: -i["amount"])
    return [rd("Asset managers' futures positions", "Market activity", "signal", len(items), "markets", f"week of {max(i['date'] for i in items)}", None, "https://publicreporting.cftc.gov", items)]


def rates():
    j = net.fetch("New York Fed", "https://markets.newyorkfed.org/api/rates/secured/sofr/last/90.json")["refRates"]
    return [rd("Overnight lending rate (SOFR)", "Banking and government cash", "signal", j[0]["percentRate"], "%", f"{j[0]['effectiveDate']} vs {j[-1]['effectiveDate']}", j[-1]["percentRate"], "https://www.newyorkfed.org/markets/reference-rates/sofr")]


GROUPS = set("1A 1W 4E 7E 8S B8 EU F1 OE S1 S2 S3 S4 T2 T3 T4 T5 T6 T7 V1 V2 V3 V4 XC XD XE XF XG XH XI XJ XL XM XN XO XP XQ XT XU XY Z4 Z7 ZF ZG ZH ZI ZJ ZQ ZT".split())      # World Bank regions and income groups


def investment_abroad():
    j = net.fetch("World Bank", "https://api.worldbank.org/v2/country/all/indicator/BX.KLT.DINV.CD.WD?format=json&per_page=700&mrnev=2", ttl=14 * 86400)[1]
    d = {}
    for r in j:
        if r["countryiso3code"] and r["country"]["id"] not in GROUPS and r["value"] is not None:
            d.setdefault(r["country"]["value"], []).append((r["date"], r["value"]))
    newest = max(max(v)[0] for v in d.values())
    items = [{"name": f"{c} ({max(v)[0]})", "amount": max(v)[1], "say": f"Foreign investors put {usd(max(v)[1])} into businesses in {plain(c)} in {max(v)[0]} (foreign direct investment)."} for c, v in d.items() if int(max(v)[0]) >= int(newest) - 1]
    items.sort(key=lambda i: -i["amount"])
    us = sorted(d["United States"])
    return [rd("Foreign direct investment into the US", "Cross-border holdings", "dollars", us[-1][1], "USD", f"{us[-1][0]} vs {us[0][0]}", us[0][1], "https://data.worldbank.org/indicator/BX.KLT.DINV.CD.WD", items, "The list shows what each country received.", 60)]


def eu_investment():
    j = net.fetch("Eurostat", "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/namq_10_gdp?geo=EU27_2020&unit=CP_MEUR&na_item=P51G&s_adj=SCA&lastTimePeriod=5", ttl=7 * 86400)
    k = j["dimension"]["time"]["category"]["index"]
    p = sorted(k, key=k.get)
    v = [j["value"].get(str(k[x])) for x in p]
    return [rd("EU investment in buildings and equipment", "World economy", "dollars", v[-1] * 1e6, "EUR", f"{p[-1]} vs {p[0]}", v[0] and v[0] * 1e6, "https://ec.europa.eu/eurostat")]


def growth_outlook():
    names = {"USA": "United States", "CHN": "China", "IND": "India", "DEU": "Germany", "JPN": "Japan", "GBR": "United Kingdom", "BRA": "Brazil", "CAN": "Canada"}
    ids = ",".join(f"IMF/WEO:latest/{c}.NGDP_RPCH.pcent_change" for c in names)
    docs = net.fetch("DBnomics", f"https://api.db.nomics.world/v22/series?series_ids={quote(ids)}&observations=1&limit=20", ttl=7 * 86400)["series"]["docs"]
    y, items = str(TODAY().year + 1), []
    for d in docs:
        v = dict(zip(d["period"], d["value"]))
        if isinstance(v.get(y), (int, float)):
            n, b = names[d["series_code"].split(".")[0]], v.get(str(int(y) - 1))
            items.append({"name": n, "say": f"The IMF expects the economy of {n} to grow {v[y]:.1f}% in {y}" + (f", against {b:.1f}% in {int(y) - 1}." if isinstance(b, (int, float)) else "."), "amount": v[y], "unit": f"% growth in {y}", "prev": v.get(str(int(y) - 1))})
    items.sort(key=lambda i: -i["amount"])
    us = next(i for i in items if i["name"] == "United States")
    return [rd(f"IMF growth forecast for the US, {y}", "World economy", "signal", us["amount"], "%", f"{y} vs {int(y) - 1}", us["prev"], "https://db.nomics.world/IMF/WEO:latest", items, "The IMF's forecast, not this app's.")]


TOPIC_SOURCES = [usaspending, eu_tenders, uk_contracts, nih, nsf, private_raises, holdings_13f, deals, hiring, bls, research, github, hacker_news, wikipedia, trials, policy, lobbying, headlines, short_sales]


def papers(t):
    """Yearly counts of open-access research from DOAJ, which covers all fields and needs no key."""
    if t.kind == "company":
        return []
    now = TODAY()
    y, ph = now.year - (now.month < 4), quote(f'"{_phrase(t)}"')         # a year that has barely begun cannot be compared with a full one
    n = [net.fetch("DOAJ", f"https://doaj.org/api/search/articles/bibjson.title%3A{ph}%20AND%20bibjson.year%3A{k}?pageSize=1", ttl=7 * 86400, validate=lambda j: "total" in j)["total"] for k in (y, y - 1)]
    return [rd("Open-access research papers, all fields", "Technology momentum", "signal", n[0], "papers", f"{y} so far vs all of {y - 1}" if y == now.year else f"{y} vs {y - 1}", n[1], "https://doaj.org", [], "Papers with the name in the title. Recent ones are still being added, so the current year is understated.")] if n[0] else []


def world_credit():
    """BIS credit figures, read through DBnomics because the BIS service was unavailable."""
    ids = ",".join(f"BIS/WS_TC/Q.{c}.P.A.M.770.A" for c in ("US", "CN", "XM", "JP", "GB"))
    docs = net.fetch("DBnomics", f"https://api.db.nomics.world/v22/series?series_ids={quote(ids)}&observations=1", ttl=14 * 86400)["series"]["docs"]
    names, items = {"US": "United States", "CN": "China", "XM": "Euro area", "JP": "Japan", "GB": "United Kingdom"}, []
    for d in docs:
        v = [(p, x) for p, x in zip(d["period"], d["value"]) if isinstance(x, (int, float))]
        if len(v) > 4:
            items.append({"name": names[d["series_code"].split(".")[1]], "amount": v[-1][1], "unit": "% of the economy", "date": v[-1][0], "prev": v[-5][1],
                          "say": f"Lending to companies and households in {names[d['series_code'].split('.')[1]]} stood at {v[-1][1]:.0f}% of the size of its economy in {v[-1][0]}, against {v[-5][1]:.0f}% a year earlier."})
    us = next((i for i in items if i["name"] == "United States"), None)
    if not us or int(us["date"][:4]) < TODAY().year - 1:         # a stale copy would mislead
        return []
    return [rd("Lending to US companies and households", "Banking and government cash", "signal", us["amount"], "%", f"{us['date']}, share of the economy vs a year earlier", us["prev"], "https://data.bis.org", items, "Bank for International Settlements figures.")]


def gather(t, progress=lambda *_: None):
    """Run every source for a target at once. One failing source never stops the rest."""
    from . import discover
    good, failed = [], []
    with ThreadPoolExecutor(12) as ex:
        fs = {ex.submit(f, t): f.__name__ for f in TOPIC_SOURCES + [papers, discover.found_series, discover.company_news]}
        for n, fu in enumerate(as_completed(fs), 1):
            try:
                good += fu.result()
            except net.SourceError as e:
                failed.append({"source": fs[fu], "why": str(e)})
            except (KeyError, IndexError, TypeError, ValueError, AttributeError, RuntimeError, OSError, ET.ParseError) as e:
                failed.append({"source": fs[fu], "why": f"unexpected format ({type(e).__name__}: {e})"[:200]})
                net._note(fs[fu], f"unexpected format: {e}")
            progress(n, len(fs), fs[fu])
    good.sort(key=lambda r: (r["kind"] != "dollars", -(r["value"] or 0) if r["kind"] == "dollars" else 0))
    now = time.time()
    db.many("INSERT OR REPLACE INTO event VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [(hashlib.sha1(f"{t.topic}|{r['label']}|{TODAY()}".encode()).hexdigest(), r["label"], r["channel"], r["kind"], TODAY().isoformat(), r["period"], t.name, r["value"], r["unit"], r["label"], r["url"], json.dumps(r), t.topic, now) for r in good])
    return good, failed


def exposed_companies(terms, limit=25):
    """Public companies whose latest annual reports mention the technology, most relevant first."""
    out = {}
    for term in terms[:4]:
        for form in ("10-K", "20-F"):
            j = _fts(f'"{term}"', form, ago(500), ago(0))
            total = j["hits"]["total"]["value"]
            for h in j["hits"]["hits"]:
                name, tick, cik = _entity(h["_source"]["display_names"][0])
                c = out.setdefault(cik, {"cik": cik, "name": name, "ticker": tick, "score": 0, "mentions": 0, "url": sec.filing_url(cik, h["_source"]["adsh"]), "sics": h["_source"].get("sics")})
                c["score"] = max(c["score"], h["_score"])
                c["mentions"] += 1
            out.setdefault("_total", 0)
            out["_total"] += total
    total = out.pop("_total", 0)
    no = {r["subject"] for r in db.q("SELECT subject FROM correction WHERE topic IN (%s) AND verdict='no'" % ",".join("?" * len(terms)), *[x.lower() for x in terms])}
    cs = [c for c in out.values() if str(c["cik"]) not in no]
    cs.sort(key=lambda c: (-c["score"], c["name"]))
    return cs[:limit], total
