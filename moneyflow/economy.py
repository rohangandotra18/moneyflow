"""The whole US economy: who borrows, who lends, and what each group buys. Companies' filings cannot show this; the Federal Reserve's
Financial Accounts can, because every dollar one group borrows is a dollar another group lends."""
import csv, io, time, zipfile
from . import db, net

URL = "https://www.federalreserve.gov/releases/z1/current/z1_csv_files.zip"
PAGE = "https://www.federalreserve.gov/releases/z1/"
GROUP = {"15": "Households", "10": "Businesses", "11": "Businesses", "12": "Businesses", "21": "State and local governments", "31": "US government", "71": "Federal Reserve",
         "76": "Banks and credit unions", "75": "Banks and credit unions", "74": "Banks and credit unions", "47": "Banks and credit unions", "73": "Banks and credit unions", "51": "Insurers", "54": "Insurers",
         "57": "Pension funds", "34": "Pension funds", "22": "Pension funds", "63": "Money market funds", "65": "Mutual funds", "56": "Exchange-traded funds", "26": "Foreign investors"}
REST = "Other funds and dealers"
MARKETS = (("F3_2_t_tu", "treasuries", "US government bonds and bills"), ("F3_5_t_tu", "bonds", "Corporate and foreign bonds"), ("F51_1_t_tu", "shares", "Shares and exchange-traded funds"))
BORROW = (("FA154104005.Q", "Households"), ("FA104104005.Q", "Corporations, except financial"), ("FA144104005.Q", "Unincorporated businesses"),
          ("FA794104005.Q", "Banks and other financial firms"), ("FA264104005.Q", "Foreign borrowers in US markets"), ("FA214104005.Q", "State and local governments"))
SAVED = (("Bank deposits and cash", ("FU153020005.Q", "FU153030005.Q", "FU153030505.Q")), ("Money market funds", ("FU153034005.Q",)), ("Shares and exchange-traded funds", ("FU153064105.Q",)),
         ("Mutual funds", ("FU153064205.Q",)), ("Bonds and bills", ("FU154022005.Q",)), ("Pensions and life insurance", ("FU153050005.Q", "FU153040005.Q")))


class Table:
    """One table: a header of series codes, then a row per quarter, in millions of dollars."""
    def __init__(self, z, name):
        rows = list(csv.reader(io.StringIO(z.read(f"csv/{name}.csv").decode("utf-8-sig"))))
        self.col = {c: i for i, c in enumerate(rows[0])}
        self.rows = rows[1:]
        self.names = [l.split("\t")[:2] for l in z.read(f"data_dictionary/{name}.txt").decode("utf-8", "replace").splitlines() if "\t" in l]
        q = [r[0] for r in self.rows[-8:]]
        if len(q) < 8 or any(int(b[:4]) * 4 + int(b[-1]) - int(a[:4]) * 4 - int(a[-1]) != 1 for a, b in zip(q, q[1:])):
            raise net.SourceError("quarters are missing")
        self.last = q[-1]

    def year(self, *codes):
        """[last four quarters, the four before], in dollars."""
        return [sum(float(r[self.col[c]]) for c in codes for r in self.rows[a:b]) * 1e6 for a, b in ((-4, None), (-8, -4))]


def end(q):
    return f"{q[:4]}-{ {'1': '03-31', '2': '06-30', '3': '09-30', '4': '12-31'}[q[-1]] }"


def buyers(t):
    """Who added to their holdings in one market. The first line for each holder is its total; later ones are parts of it."""
    lines = [(c, n) for c, n in t.names if c in t.col]
    start = max(i for i, (c, n) in enumerate(lines) if c[2:4] == "89" and n.rstrip().endswith("asset"))
    total, seen, out = t.year(lines[start][0]), set(), {}
    for c, n in lines[start + 1:]:
        k = c[2:4]
        if "liability" in n or k in seen or k == "89":
            continue
        seen.add(k)
        g = out.setdefault(GROUP.get(k, REST), [0, 0])
        for i, v in enumerate(t.year(c)):
            g[i] += v
    gross = sum(abs(v[0]) for v in out.values()) or 1
    if any(abs(sum(v[i] for v in out.values()) - total[i]) > .02 * gross for i in (0, 1)):
        raise net.SourceError("the buyers do not add up to the total")
    rows = [{"name": k, "now": v[0], "before": v[1]} for k, v in out.items()]
    return total, sorted(rows, key=lambda r: (r["name"] == REST, -r["now"]))


def read(blob):
    z = zipfile.ZipFile(io.BytesIO(blob))
    T = lambda n: Table(z, n)
    row = lambda n, v: {"name": n, "now": v[0], "before": v[1]}
    d, hh, corp, small, fed, world = T("D3_t"), T("S1M_t_tu"), T("S11_1_t_tu"), T("S11_2_t_tu"), T("S1311_t_tu"), T("S2_t_tu")
    tabs = [T(n) for n, _, _ in MARKETS]
    credit = T("F4_4_t_tu")
    if len({t.last for t in (d, hh, corp, small, fed, world, credit, *tabs)}) != 1:
        raise net.SourceError("the tables cover different quarters")
    owe = {n: [v / 4 for v in d.year(c)] for c, n in BORROW}                       # this table is at yearly rates, so four quarters are averaged
    owe["US government"] = tabs[0].year("FU313161105.Q")                          # debt sold to investors, without what it owes its own staff's pension funds
    k = "Unincorporated businesses"
    owe[k] = [a - b for a, b in zip(owe[k], owe["Corporations, except financial"])]
    out = {"end": end(d.last), "url": PAGE, "borrowers": sorted((row(n, v) for n, v in owe.items()), key=lambda r: -r["now"]), "markets": []}
    for (_, key, name), t in zip(MARKETS, tabs):
        total, who = buyers(t)
        out["markets"].append({"key": key, "name": name, "now": total[0], "before": total[1], "buyers": who})
    H = lambda n, *c: row(n, hh.year(*c))
    out["households"] = {"income": H("Income", "FU156010001.Q"), "taxes": H("Income tax", "FU156210005.Q"), "spending": H("Spending", "FU156900005.Q"), "saving": H("Left over", "FU156007015.Q"),
                         "put": sorted((H(n, *c) for n, c in SAVED), key=lambda r: -r["now"])}
    out["government"] = {"in": row("Money in", fed.year("FU316010105.Q")), "out": row("Money out", fed.year("FU316900005.Q")), "interest": row("Interest paid", fed.year("FU316130001.Q"))}
    out["business"] = {"corporations": row("Corporations, except financial", corp.year("FU105019005.Q")), "small": row("Unincorporated businesses", small.year("FU115019005.Q"))}
    out["foreign"] = sorted((row(n, world.year(c)) for n, c in (("US shares", "FU263064105.Q"), ("US corporate bonds", "FU263063005.Q"), ("US government bonds and bills", "FU263061105.Q"), ("Stakes in US businesses (direct investment)", "FU263092101.Q"))), key=lambda r: -r["now"])
    out["private_credit"] = row("Private credit loans", credit.year("FU893167205.Q"))
    return out


def load():
    """The latest accounts. They come out about ten weeks after each quarter, so a saved copy is used for three days, or longer if the source is down."""
    at, x = db.get_state("economy", (0, None))[1]
    if x and time.time() - at < 3 * 86400:
        return x
    try:
        x = read(net.fetch("Federal Reserve", URL, as_json=None, keep=False, timeout=60))
        db.keep_state("economy", (time.time(), x))
    except (net.SourceError, zipfile.BadZipFile, KeyError, IndexError, ValueError) as e:
        net._note("Federal Reserve", e)
    return x


def lines(x):
    """Plain sentences, each with its direction: 1 up, -1 down, 0 neither."""
    from .analysis import money
    from .story import by, day
    if not x:
        return []
    way = lambda r: 1 if r["now"] > r["before"] else -1
    span, f = f"over the 12 months to {day(x['end'])}", []
    b, h = x["borrowers"][0], x["households"]
    f.append((f"Across the whole US economy, {_the(b['name'])} borrowed the most {span}: {money(b['now'])} more than was paid back, against {money(b['before'])} the year before.", 0))
    t = x["markets"][0]
    a = [r for r in t["buyers"] if r["now"] > 0 and r["name"] != REST][:3]
    if len(a) == 3 and t["now"] > 0:
        f.append((f"The biggest net buyers of US government bonds and bills {span} were " + ", ".join(f"{_the(r['name'])} ({money(r['now'])})" for r in a[:2]) + f" and {_the(a[2]['name'])} ({money(a[2]['now'])}).", 0))
    p = h["put"][0]
    f.append((f"US households took in {money(h['income']['now'])} {span}{by(h['income']['now'], h['income']['before'])}. Of their new savings, the largest amount went into {p['name'].lower()}: {money(p['now'])}.", way(h["income"])))
    s = next(r for r in x["foreign"] if r["name"] == "US shares")
    f.append((f"Foreign investors {'bought' if s['now'] > 0 else 'sold'} {money(abs(s['now']))} more US shares than they {'sold' if s['now'] > 0 else 'bought'} {span}" + (f", against {money(s['before'])} the year before." if s["now"] > 0 < s["before"] else "."), way(s)))
    return f


def _the(n):
    n = n if n.startswith("US") else n[0].lower() + n[1:]
    return {"US government": "the US government", "federal Reserve": "the Federal Reserve"}.get(n, n)


def facts(x):
    """Every figure, one per line, for the built-in AI's questions."""
    from .analysis import money
    if not x:
        return []
    v = lambda r: f"{money(r['now'])} (year before: {money(r['before'])})"
    L = [f"Whole US economy, 12 months to {x['end']}, from the Federal Reserve:", "Who borrowed the most, net of repayments: " + "; ".join(f"{r['name']} {v(r)}" for r in x["borrowers"])]
    for m in x["markets"]:
        up, dn = [r for r in m["buyers"] if r["now"] > 0], [r for r in m["buyers"] if r["now"] < 0]
        L.append(f"Net buyers of {m['name']}, most first: " + "; ".join(f"{r['name']} {money(r['now'])}" for r in sorted(up, key=lambda r: -r["now"])))
        if dn:
            w = min(dn, key=lambda r: r["now"])
            L.append(f"Who sold the most, {m['name'][0].lower() + m['name'][1:]}: {w['name']}, {money(-w['now'])} more sold than bought")
            L.append(f"Net sellers of {m['name']}, most first: " + "; ".join(f"{r['name']} {money(-r['now'])}" for r in sorted(dn, key=lambda r: r["now"])))
    h, g = x["households"], x["government"]
    L += [f"US households' income {v(h['income'])}; income tax {v(h['taxes'])}; spending {v(h['spending'])}", "Where US households put new savings: " + "; ".join(f"{r['name']} {v(r)}" for r in h["put"] if r["now"] > 0),
          *[f"US households sold more {r['name'].lower()} than they bought: net sales of {money(-r['now'])}" for r in h["put"] if r["now"] < 0],
          f"US government money in {v(g['in'])}; money out {v(g['out'])}", f"Interest paid by the US government: {v(g['interest'])}", "Foreign investors' net buying: " + "; ".join(f"{r['name']} {v(r)}" for r in x["foreign"]),
          "All US businesses' investment in buildings, equipment, software and research: " + "; ".join(f"{r['name']} {v(r)}" for r in x["business"].values()), f"Private credit lending {'grew faster' if x['private_credit']['now'] > x['private_credit']['before'] else 'is still growing, but more slowly' if x['private_credit']['now'] > 0 else 'shrank'}: net new private credit loans were {v(x['private_credit'])}"]
    return L
