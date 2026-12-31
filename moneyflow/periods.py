"""Which period a figure belongs to. Companies are only added together or compared when their twelve months end around the same calendar
quarter; anything that ends earlier is flagged as older data and left out of totals."""
import calendar, datetime as dt, re
from collections import Counter
from . import db

D = dt.date.fromisoformat
NEAR = 46           # days: half a quarter, so every fiscal year end belongs to exactly one calendar quarter


def quarter_of(day):
    """The calendar quarter end nearest to a date: a year ending August 31 or October 31 counts with September 30."""
    d = D(day)
    ends = [dt.date(y, m, 31 if m in (3, 12) else 30) for y in (d.year - 1, d.year, d.year + 1) for m in (3, 6, 9, 12)]
    return min(ends, key=lambda e: abs((e - d).days)).isoformat()


def before(q, n=1):
    for _ in range(n):
        q = quarter_of((D(q) - dt.timedelta(days=92)).isoformat())
    return q


def behind(end, q):
    """How many quarters a period ends before the shared one."""
    n, x = 0, quarter_of(end)
    while x < q and n < 40:
        x, n = quarter_of((D(x) + dt.timedelta(days=92)).isoformat()), n + 1
    return n


def shared(today=None):
    """The newest quarter that at least two thirds of the companies reporting quarterly have filed for."""
    today = today or dt.date.today()
    rows = db.q("SELECT DISTINCT cik,end FROM fact WHERE metric IN('operating_cash','revenue') AND form IN('10-Q','10-K') AND end>=?", (today - dt.timedelta(days=500)).isoformat())
    n = len({r["cik"] for r in rows})
    if n >= 20:
        have = Counter(q for _, q in {(r["cik"], quarter_of(r["end"])) for r in rows})
        full = [q for q, k in have.items() if k >= 2 / 3 * n]
        if full:
            return max(full)
    q = quarter_of(today.isoformat())           # too few companies on file: the last quarter whose reports are due
    while (today - D(q)).days < 60:
        q = before(q)
    return q


def ends_by(period, today=None):
    """The last day a measure's period covers, or None when it is current or cannot be read."""
    today = today or dt.date.today()
    t = re.split(r"\bvs\b|\bagainst\b|, share\b", period or "")[0]
    if re.search(r"\b(?:so far|now|last \d+|latest)\b", t):
        return None
    if ds := re.findall(r"\d{4}-\d\d-\d\d", t):
        return max(ds)
    if m := re.findall(r"(\d{4})[- ]?Q([1-4])", t):
        y, q = max(m)
        return dt.date(int(y), 3 * int(q), 31 if q in "14" else 30).isoformat()
    if m := re.findall(r"\b(\d{4})-(\d\d)\b", t):
        y, k = map(int, max(m))
        return dt.date(y, k, calendar.monthrange(y, k)[1]).isoformat() if 1 <= k <= 12 else None
    if m := re.search(r"\b(20\d\d), (\d) quarters?", t):
        return dt.date(int(m[1]), 3 * int(m[2]), 30).isoformat() if m[2] in "1234" else None
    if m := re.search(r"fiscal (?:year )?(20\d\d)", t):
        return f"{m[1]}-09-30"
    if m := re.findall(r"\b(20\d\d)\b", t):
        return f"{max(m)}-12-31"
    return None


def flag(readings, q):
    """Mark every measure that ends before the shared quarter began."""
    start = before(q)
    for r in readings:
        e = ends_by(r["period"])
        if e and e <= start:
            r["old"] = e
    return readings
