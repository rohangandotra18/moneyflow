"""Which of two figures is the company's own total? Some companies file several revenue or spending figures under different labels,
such as sales before internal ones, or only the part that comes from contracts. The one printed in the filing's own statement is the total."""
import re
from concurrent.futures import ThreadPoolExecutor
from . import db, net, sec

KINDS = {"revenue": "income", "capex": "cash"}
TITLES = {"income": re.compile(r"(?i)\b(?:income|operations|earnings|loss|profit)\b"), "cash": re.compile(r"(?i)\bcash flows?\b")}
NOT = re.compile(r"(?i)parenthetical|segment|\bdetails?\b|\btables?\b|polic|financial position|balance sheet|equity|\bcover\b|\baudit")
EARN = ("Revenues", "Revenue", "RevenuesNetOfInterestExpense")
TAXED = ("RevenueFromContractWithCustomerExcludingAssessedTax", "RevenueFromContractWithCustomerIncludingAssessedTax")


def pages(cik, accn):
    """[(title, labels in the order printed)] for the first pages of a filing, where the main statements are."""
    base = f"https://www.sec.gov/Archives/edgar/data/{cik}/{accn.replace('-', '')}/"
    for n in (4, 2, 3, 5, 6, 7, 8, 9):
        try:
            x = net.fetch("SEC filings", f"{base}R{n}.htm", as_json=None, ttl=90 * 86400, keep=False)
        except net.SourceError:
            continue
        x = x.decode("utf8", "replace") if isinstance(x, bytes) else x
        m = re.search(r'(?s)<th[^>]*class="tl".*?</th>', x)
        yield " ".join(re.sub(r"<[^>]+>", " ", m[0]).split()) if m else "", list(dict.fromkeys(re.findall(r"defref_[A-Za-z-]+_(\w+)", x)))


def printed(cik, accn, metric, known):
    """Labels from `known` that the filing prints in its own statement. A page headed only "comprehensive income" is the second choice."""
    spare = []
    for title, tags in pages(cik, accn):
        if NOT.search(title) or not TITLES[KINDS[metric]].search(title):
            continue
        on = [t for t in tags if t in known]
        if on and (metric != "revenue" or not re.search(r"(?i)comprehensive", title) or re.search(r"(?i)operations|statements? of (?:consolidated )?(?:income|earnings)", title)):
            return on
        spare = spare or on
    return spare


def total(on, vals, metric):
    """The label of the total, given the printed ones and their amounts for the same period."""
    if metric == "revenue":
        for t in EARN:
            if t in on:
                return t
        two = [t for t in TAXED if t in on]
        if len(two) == 2:                         # sales before and after excise tax: the smaller is what the company keeps
            return min(two, key=lambda t: vals[t])
    return on[0] if len(on) == 1 or metric == "revenue" else None


def disagree(cik, metric):
    """(label in use, {label: amount}, filing) when the newest filing gives amounts more than 2% apart, or None."""
    rows = sec.fact_rows(cik, metric)
    used = sec.main_tag(rows, metric)
    if not used:
        return None
    end = max(r[2] for r in rows)
    spans = {}
    for t, s, e, v, _, a in rows:
        if e == end:
            spans.setdefault(s, {})[t] = (v, a)
    for x in spans.values():
        v = {t: a[0] for t, a in x.items()}
        if len(v) > 1 and max(v.values()) > 0 and min(v.values()) < .98 * max(v.values()):
            return used, v, next(iter(x.values()))[1]
    return None


def settle(cik):
    """Look once per filing. Returns the measures whose label changed."""
    out = []
    for m in KINDS:
        d = disagree(cik, m)
        if not d:
            continue
        used, vals, accn = d
        if (old := db.one("SELECT accn FROM pick WHERE cik=? AND metric=?", cik, m)) and old["accn"] in (accn, "sum"):
            continue
        on = printed(cik, accn, m, vals)
        t = total(on, vals, m) if on else None
        if t is None and old:
            continue                              # keep what an earlier filing showed
        db.run("INSERT OR REPLACE INTO pick VALUES(?,?,?,?)", cik, m, t or "", accn)
        if t and t != used:
            out.append(m)
    return out


def settle_all(ciks, workers=6):
    with ThreadPoolExecutor(workers) as ex:
        return {c: r for c, r in zip(ciks, ex.map(settle, ciks)) if r}
