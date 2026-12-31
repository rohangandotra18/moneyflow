"""Checks every company's filed figures for slips before they are used. A doubtful figure is set aside with the reason, never changed."""
import datetime as dt, statistics as st
from . import db

PAYMENTS = ("capex", "rnd", "buybacks", "dividends", "debt_issued", "debt_repaid")
STEADY = ("revenue", "operating_income", "operating_cash", "net_income", "capex", "rnd", "dividends")


def _slip(small, big):
    """Filed in thousands or millions instead of whole dollars?"""
    r = abs(big / small) if small else 0
    return 930 < r < 1070 or 930_000 < r < 1_070_000


def _days(r):
    return (dt.date.fromisoformat(r["end"]) - dt.date.fromisoformat(r["start"])).days + 1


def mislabeled(rows):
    """[(row, reason)] for figures filed under the wrong period, or taken from a filing about a different group of companies."""
    out, by = [], {}
    for r in rows:
        by.setdefault((r["metric"], r["tag"]), []).append((r, _days(r)))
    close = lambda a, b, tol=.001: abs(a - b) <= tol * max(abs(a), abs(b))
    for g in by.values():
        years, quarters = {}, {}
        for r, d in g:
            if 350 <= d <= 380:
                years.setdefault((r["start"], r["end"]), []).append(r)
            elif 75 <= d <= 125:
                quarters.setdefault(r["end"], []).append(r)
        for (s, e), ys in years.items():
            rest = [r for r, d in g if r["start"] == s and 75 <= d < 300 and r["end"] < e]          # this year so far, at earlier dates
            for q in quarters.get(e, ()):
                y = next((y for y in ys if y["accn"] == q["accn"] and y["val"] and y["val"] == q["val"]), None)
                if y and any(abs(r["val"]) > .02 * abs(y["val"]) for r in rest):
                    out.append((q, "a full year's figure labeled as one quarter"))
            filed = [y for y in ys if y["form"].startswith(("10-K", "20-F", "40-F"))]
            if not filed:
                continue
            first = min(filed, key=lambda y: y["filed"])
            for y in ys:
                if y["filed"] <= first["filed"] or close(y["val"], first["val"], .1):
                    continue
                if abs(y["val"]) < abs(first["val"]) and any(r["val"] == y["val"] for r in rest):
                    out.append((y, "one quarter's figure labeled as a full year"))
                elif y["form"].startswith(("8-K", "S-")):
                    was = {r["end"]: r["val"] for r in rest if r["filed"] <= first["filed"]}
                    if any(r["filed"] > y["filed"] and r["end"] in was and close(r["val"], was[r["end"]], .005) for r in rest):
                        out.append((y, "a combined or adjusted figure that the company's later reports do not use"))
    return out


def doubts(rows):
    """[(row, reason)] for one company's rows of the fact table."""
    out, groups = [], {}
    # Foreign companies sometimes label one line of sales, or the parent company alone, as revenue. Keep the total.
    top = {}
    for r in rows:
        if r["metric"] == "revenue":
            k = (r["accn"], r["start"], r["end"])          # compared within one report, so later restatements are kept
            top[k] = max(r["val"], top.get(k, 0))
    part = [r for r in rows if r["metric"] == "revenue" and r["form"] in ("20-F", "40-F") and 0 < r["val"] < .5 * top[r["accn"], r["start"], r["end"]]]
    out += [(r, "only part of the company's revenue") for r in part]
    wrong = mislabeled(rows)
    seen = {id(r) for r in part}
    out += [(r, why) for r, why in wrong if id(r) not in seen and not seen.add(id(r))]
    skip = seen
    rows = [r for r in rows if id(r) not in skip]
    for r in rows:
        d = (dt.date.fromisoformat(r["end"]) - dt.date.fromisoformat(r["start"])).days + 1
        groups.setdefault((r["metric"], r["tag"]), []).append((r, r["val"] / (d / 91.3), r["end"]))
    for (m, _), g in groups.items():
        rate = sorted((e, abs(v)) for _, v, e in g if v)
        if len(rate) < 5:
            continue
        ends, vals = [e for e, _ in rate], [v for _, v in rate]
        spans = {}
        for r, v, e in g:
            spans.setdefault((r["start"], e), []).append(r["val"])
        import bisect
        positive = sum(v > 0 for _, v, _ in g) > .8 * sum(v != 0 for _, v, _ in g)
        for r, v, e in g:
            if m in PAYMENTS and v < 0 and positive:
                out.append((r, "a payment filed with the wrong sign"))
                continue
            if not v:
                continue
            a = bisect.bisect_left(ends, f"{int(e[:4]) - 2}{e[4:]}")
            b = bisect.bisect_right(ends, f"{int(e[:4]) + 2}{e[4:]}")
            near = vals[a:b] if b - a >= 5 else vals
            mid = st.median(near)
            again = [x for x in spans[r["start"], e] if x != r["val"]]
            if any(_slip(r["val"], x) for x in again) and abs(v) < mid / 50:
                out.append((r, "filed in the wrong unit and corrected in another report"))
            elif any(_slip(x, r["val"]) for x in again) and abs(v) > mid * 50:
                out.append((r, "filed in the wrong unit and corrected in another report"))
            elif m in STEADY and abs(v) < mid / 300 and any(mid / 3 < abs(v) * k < mid * 3 for k in (1e3, 1e6)) and m not in ("net_income", "operating_income"):
                out.append((r, "far too small beside the reports around it, as if filed in thousands"))
            elif m in ("revenue", "capex") and abs(v) > mid * 300 and not any(          # other periods in other filings agree: it really jumped
                    x["accn"] != r["accn"] and x["end"] != e and abs(int(x["end"][:4]) - int(e[:4])) <= 1 and .1 < abs(w / v) < 10 for x, w, _ in g):
                out.append((r, "far too large beside the reports around it"))
    return out


def check(cik):
    bad = doubts(db.q("SELECT * FROM fact WHERE cik=?", cik))
    if bad:
        key = lambda r: (r["cik"], r["metric"], r["tag"], r["start"], r["end"], r["accn"])
        db.many("INSERT OR REPLACE INTO doubt(cik,metric,tag,start,end,accn,val,why) VALUES(?,?,?,?,?,?,?,?)", [(*key(r), r["val"], why) for r, why in bad])
        db.many("DELETE FROM fact WHERE cik=? AND metric=? AND tag=? AND start=? AND end=? AND accn=?", [key(r) for r, _ in bad])
    return len(bad)
