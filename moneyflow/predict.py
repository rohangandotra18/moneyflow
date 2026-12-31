"""Chances, not just amounts: how likely is a rise in sales, profit, cash or spending over the next year?

A small statistical model learns from what really followed similar situations at every company on file. It is graded the way it is used:
each past year is predicted by a model that had only seen results filed before that year. A chance is shown only for questions where that
beat simply quoting how often it usually happens."""
import bisect, datetime as dt, functools, gzip, json, math, pathlib, threading, time
from . import db, forecast as fc, periods, sec

EVENTS = {"revenue_up": ("revenue", 0.0, "Sales rise"), "revenue_up10": ("revenue", .10, "Sales rise by more than 10%"),
          "operating_income_up": ("operating_income", 0.0, "Operating income rises"), "operating_cash_up": ("operating_cash", 0.0, "Cash from operations rises"),
          "capex_up": ("capex", 0.0, "Spending on equipment and buildings rises")}
KNOWN = 420         # days until a full year's results are certain to be filed
MIN_GAIN = .02      # how much better than the usual rate a question must score before its chances are shown

clip = lambda x, a=1.0: max(-a, min(a, x))


def cases(samples):
    """One case for each past filing date: (date, inputs, change over the next four quarters as a share of the last four or None)."""
    by = {}
    for a, h, s, p, y in samples:
        if h < 4:
            by.setdefault(a, {})[h] = (s, p, y)
    out, misses = [], []
    for a in sorted(by):
        g = by[a]
        if len(g) < 4:
            continue
        x, avg = inputs([g[h][1] for h in range(4)], g[0][0], [m for t, m in misses if t < a])
        last = sum(g[h][1][fc.PLAIN] for h in range(4))
        ch = (sum(g[h][2] for h in range(4)) - last) / (4 * g[0][0])
        out.append((a, x, ch))
        misses.append(((dt.date.fromisoformat(a) + dt.timedelta(days=KNOWN)).isoformat(), abs(ch - avg)))
    return out


def inputs(preds, scale, misses):
    """What the model looks at: the change each kind of method expects, and that change measured against the company's usual surprises."""
    tot = {m: sum(p[m] for p in preds) for m in preds[0]}
    d = {m: clip((v - tot[fc.PLAIN]) / (4 * scale)) for m, v in tot.items()}
    avg = sum(fc.average(p) for p in preds)
    avg = clip((avg - tot[fc.PLAIN]) / (4 * scale))
    usual = (sum(min(m, 1) for m in misses[-12:]) + .3) / (len(misses[-12:]) + 3)
    margin = [d[m] for m in fc.MARGIN if m in d]
    z, small = clip(avg / usual, 3), lambda v: clip(v, .4) * 2.5
    x = [1.0, z / 3, max(0, z - .5), max(0, -z - .5), max(0, z - 1.5), small(d["yearly_growth"]), small(d["latest_growth"]), max(0, -small(d["latest_growth"])),
         small(d["average_growth"]), small(sum(margin) / len(margin)) if margin else 0.0, small(d.get("two_year_average", 0.0)), max(0, small(d.get("two_year_average", 0.0))),
         min(usual, .6), max(0, usual - .2), small(d["fading_trend"])]
    return x, avg


def fit(rows, ridge=4.0, steps=12):
    """Logistic regression by Newton's method. rows: [(inputs, 0 or 1)]."""
    n = len(rows[0][0])
    w = [0.0] * n
    for _ in range(steps):
        g, H = [-ridge * v if i else 0.0 for i, v in enumerate(w)], [[ridge if i == j and i else 0.0 for j in range(n)] for i in range(n)]
        for x, y in rows:
            p = chance(w, x)
            e, k = y - p, max(p * (1 - p), 1e-6)
            for i in range(n):
                g[i] += e * x[i]
                t = k * x[i]
                Hi = H[i]
                for j in range(i, n):
                    Hi[j] += t * x[j]
        for i in range(n):
            for j in range(i):
                H[i][j] = H[j][i]
        s = _solve(H, g)
        w = [a + b for a, b in zip(w, s)]
        if max(abs(v) for v in s) < 1e-4:
            break
    return w


def _solve(A, b):
    n, M = len(b), [r[:] + [v] for r, v in zip(A, b)]
    for i in range(n):
        k = max(range(i, n), key=lambda r: abs(M[r][i]))
        M[i], M[k] = M[k], M[i]
        for r in range(i + 1, n):
            f = M[r][i] / M[i][i]
            for c in range(i, n + 1):
                M[r][c] -= f * M[i][c]
    x = [0.0] * n
    for i in reversed(range(n)):
        x[i] = (M[i][n] - sum(M[i][j] * x[j] for j in range(i + 1, n))) / M[i][i]
    return x


def chance(w, x):
    return 1 / (1 + math.exp(-clip(sum(a * b for a, b in zip(w, x)), 30)))


def grade(all_cases, limit, years=range(2018, 2030)):
    """Walk forward: each year is predicted using only outcomes already filed before it began."""
    got = []
    for y in years:
        start = f"{y}-01-01"
        cut = (dt.date(y, 1, 1) - dt.timedelta(days=KNOWN)).isoformat()
        train = [(x, int(ch > limit)) for a, x, ch in all_cases if a < cut]
        test = [(x, int(ch > limit)) for a, x, ch in all_cases if a[:4] == str(y)]
        if len(train) < 500 or len(test) < 100:
            continue
        w, usual = fit(train), sum(t for _, t in train) / len(train)
        got += [(y, chance(w, x), usual, t) for x, t in test]
    if not got:
        return None
    n = len(got)
    miss, plain = sum((p - t) ** 2 for _, p, _, t in got) / n, sum((u - t) ** 2 for _, _, u, t in got) / n
    bins = []
    for lo in (0, .2, .4, .6, .8):
        b = [(p, t) for _, p, _, t in got if lo <= p < lo + .2 or lo == .8 and p == 1]
        if len(b) >= 50:
            bins.append({"from": lo, "said": sum(p for p, _ in b) / len(b), "happened": sum(t for _, t in b) / len(b), "n": len(b)})
    by_year = {y: 1 - sum((p - t) ** 2 for z, p, _, t in got if z == y) / max(1e-9, sum((u - t) ** 2 for z, _, u, t in got if z == y)) for y in sorted({g[0] for g in got})}
    return {"tests": n, "years": [min(by_year), max(by_year)], "gain": 1 - miss / plain, "right": sum((p > .5) == bool(t) for _, p, _, t in got) / n,
            "usual_right": sum((u > .5) == bool(t) for _, _, u, t in got) / n, "bins": bins, "years_better": sum(v > 0 for v in by_year.values()), "years_tested": len(by_year), "by_year": by_year}


# ---------- a company's other figures ----------
SIDE = ("operating_income", "operating_cash", "revenue", "capex")
USE_SIDE = {"operating_income", "capex"}       # tested on 2021-2025: they help here, and not for sales or cash
NO_X = [0.0] * 15


def levels(samples):
    """{filing date: the last four quarters added up}."""
    out = {}
    for a, h, s, p, _ in samples:
        if h < 4:
            v = out.setdefault(a, [0.0, 0])
            v[0] += p[fc.PLAIN]; v[1] += 1
    return {a: v for a, (v, n) in out.items() if n == 4}


def side(metric, level, x):
    """What the company's other figures say on the same day. level and x map a measure to its last four quarters and its inputs."""
    oi, oc = level.get("operating_income"), level.get("operating_cash")
    get = lambda m, i: (x.get(m) or NO_X)[i]
    return [clip((oc - oi) / (abs(oi) + abs(oc) + 1)) if oi is not None and oc is not None else 0.0, 1.0 if level[metric] < 0 else 0.0,
            get("revenue", 6), get("revenue", 5), get("operating_income", 6), get("operating_income", 5), get("operating_cash", 6), get("capex", 5)]


def company_cases(cik):
    """Every past case of one company: {metric: [(date, inputs, change)]}."""
    runs = {m: fc.replay(cik, m) for m in SIDE}
    cs, lv = {m: cases(s) for m, s in runs.items()}, {m: levels(s) for m, s in runs.items()}
    xs = {m: {a: x for a, x, _ in c} for m, c in cs.items()}
    days = {m: sorted(v) for m, v in lv.items()}
    def at(m, a):
        i = bisect.bisect_right(days[m], a) - 1
        return lv[m][days[m][i]] if i >= 0 and (dt.date.fromisoformat(a) - dt.date.fromisoformat(days[m][i])).days < 60 else None
    return {m: [(a, x + side(m, {k: v for k in SIDE if (v := at(k, a)) is not None}, {k: xs[k].get(a) for k in SIDE}), ch) if m in USE_SIDE else (a, x, ch) for a, x, ch in c]
            for m, c in cs.items()}


# ---------- using it ----------
PAST = pathlib.Path(__file__).parent / "data/past.json.gz"
NOUN = {"revenue": "sales", "operating_income": "operating income", "operating_cash": "cash from operations", "capex": "spending on equipment and buildings"}
_lock = threading.Lock()


def _companies():
    from .analysis import known_companies
    return known_companies()


@functools.lru_cache(1)
def past():
    """Cases that came with the app: companies picked by their size at the time, so those that later shrank, were bought or failed are in."""
    try:
        d = json.loads(gzip.decompress(PAST.read_bytes()))
    except (OSError, ValueError):
        return None
    return {"until": d["until"], "companies": d["companies"], "gone": d["gone"], "cases": {m: [(a, [v / 1000 for v in x], ch / 10000) for a, x, ch in c] for m, c in d["cases"].items()}}


@functools.lru_cache(2)
def _own(stamp):
    p, out = past(), {m: [] for m in SIDE}
    for r in _companies():
        for m, c in company_cases(r["cik"]).items():
            out[m] += [x for x in c if not p or x[0] > p["until"]]
    return out


def _cases(metric, stamp):
    """The cases that came with the app, then the app's own for everything filed since."""
    p = past()
    return (p["cases"][metric] if p else []) + _own(stamp)[metric]


@functools.lru_cache(64)
def _model(metric, limit, stamp):
    al = _cases(metric, stamp)
    if len(al) < 1500:
        return None
    g = grade(al, limit)
    if not g:
        return None
    cut = (dt.date.today() - dt.timedelta(days=KNOWN)).isoformat()
    rows = [(x, int(ch > limit)) for a, x, ch in al if a < cut]
    g.update(weights=fit(rows), usual=sum(t for _, t in rows) / len(rows), cases=len(rows), good=g["gain"] >= MIN_GAIN and g["years_better"] >= max(3, .8 * g["years_tested"]))
    return g


@functools.lru_cache(2)
def _stamp(_):
    """Changes when companies are read again. Looked up at most every two minutes."""
    r = db.one("SELECT count(*) n, max(updated) u FROM company")
    return f"{r['n']}|{r['u']}|{dt.date.today()}"


def _run():
    """Changes when the market is read again. One company read on its own adds too few cases to matter."""
    n = db.one("SELECT count(*) n FROM company")["n"]
    return f"2|{db.get_state('last_check', None)[1]}|{n // 200}|{dt.date.today():%Y-%m}"


def model(metric, limit):
    """Fitted once for each question after each market run, then kept on disk, so later reports and comparisons need not wait for it."""
    limit = round(limit, 3)
    with _lock:
        key, run = f"model|{metric}|{limit}", _run()
        kept = db.get_state(key, None)[1]
        if kept and kept["run"] == run:
            return kept["model"]
        m = _model(metric, limit, _stamp(int(time.time() // 120)))
        if m:
            db.keep_state(key, {"run": run, "model": json.loads(json.dumps(m))})
        return m


def current(cik, metric):
    """The inputs for the newest figures on file."""
    now = _current(cik, metric)
    if now and metric in USE_SIDE:
        rest = {m: n for m in SIDE if (n := now if m == metric else _current(cik, m)) and abs((dt.date.fromisoformat(n["end"]) - dt.date.fromisoformat(now["end"])).days) < 20}
        now = {**now, "x": now["x"] + side(metric, {m: n["last"] for m, n in rest.items()}, {m: n["x"] for m, n in rest.items()})}
    return now


@functools.lru_cache(4)
def _kept(stamp):
    return {}


def _current(cik, metric):
    k = _kept(_stamp(int(time.time() // 120)))
    if (cik, metric) not in k:
        k[cik, metric] = _work_out(cik, metric)
    return k[cik, metric]


def _work_out(cik, metric):
    """The same inputs, from the newest figures on file: (inputs, quarter they end, last four quarters, past yearly changes)."""
    rows = sec.fact_rows(cik, metric)
    qs = sec.contiguous_tail(sec.reshaped(rows, metric)[0])[-24:]
    ys = sec.annuals(rows, metric)
    if len(qs) < 8 or ys and (dt.date.fromisoformat(ys[-1][0]) - dt.date.fromisoformat(qs[-1][0])).days > 45:
        return None                          # reports yearly or half-yearly
    y = [v for _, v, _ in qs]
    scale = sum(abs(v) for v in y[-4:]) / 4
    if scale <= 0:
        return None
    p = fc.predict(y)
    if metric == "revenue":
        p.pop("two_year_average", None)
    else:
        p = fc.with_margins(p, y, fc._aligned(sec.reshaped(sec.fact_rows(cik, "revenue"), "revenue")[0], [e for e, _, _ in qs]))
    old, today = cases(fc.replay(cik, metric)), dt.date.today()
    preds = [{m: p[m][h] for m in p} for h in range(4)]
    # Each past case carries its own average miss, so measure this company's misses the same way
    avgs = {a: v for a, v in _averages(fc.replay(cik, metric))}
    misses = [abs(ch - avgs[a]) for a, _, ch in old if (dt.date.fromisoformat(a) + dt.timedelta(days=KNOWN)) <= today]
    changes = [round(sum(y[i:i + 4]) / sum(y[i - 4:i]) - 1, 4) for i in range(4, len(y) - 3) if sum(y[i - 4:i]) > 0]
    return {"x": inputs(preds, scale, misses)[0], "end": qs[-1][0], "last": sum(y[-4:]), "changes": changes}


def _averages(samples):
    by = {}
    for a, h, s, p, _ in samples:
        if h < 4:
            by.setdefault(a, {})[h] = (s, p)
    for a, g in by.items():
        if len(g) == 4:
            yield a, clip(sum(fc.average(g[h][1]) - g[h][1][fc.PLAIN] for h in range(4)) / (4 * g[0][0]))


def _inside(p, m):
    h = [b["happened"] for b in m["bins"] if b["n"] >= 300] or [m["usual"]]
    return min(max(p, min(h)), max(h))


def shown(p, m):
    """Rounded to 5 points, and never more extreme than what really followed the lowest and highest chances in the tests."""
    return round(_inside(p, m) * 20) / 20


def _track(m, p):
    b = next((b for b in m["bins"] if b["from"] <= p < b["from"] + .2 or b["from"] == .8 and p >= .8), None)
    return b and {"from": b["from"], "to": round(b["from"] + .2, 1), "happened": b["happened"], "n": b["n"]}


def _test(m):
    return {k: m[k] for k in ("tests", "gain", "right", "usual_right", "years_better", "years_tested", "usual", "bins", "good")}


def answer(cik, metric, limit, now=None):
    """The chance that a measure grows by more than `limit` over the four quarters after the newest filing."""
    now, m = now or current(cik, metric), model(metric, limit)
    if not now or not m:
        return None
    p = chance(m["weights"], now["x"])
    own = now["changes"]
    out = {"metric": metric, "noun": NOUN[metric], "limit": limit, "end": now["end"], "last": now["last"], "good": m["good"], "usual": m["usual"], "test": _test(m),
           "own": {"times": sum(c > limit for c in own), "of": len(own)} if own else None}
    if m["good"]:
        out.update(chance=shown(p, m), exact=p, track=_track(m, _inside(p, m)))
    return out


def company(cik):
    """The standard questions for one company."""
    out, now = [], {m: current(cik, m) for m in fc.METRICS}
    for k, (metric, limit, label) in EVENTS.items():
        a = now[metric] and answer(cik, metric, limit, now[metric])
        if a:
            out.append({"key": k, "label": label, **a})
    return out


def ask(cik, metric, percent):
    if metric not in NOUN:
        raise ValueError("Pick a measure from the list.")
    percent = float(percent)
    if not -50 <= percent <= 100:
        raise ValueError("Pick a change between -50% and 100%.")
    if not current(cik, metric):
        raise ValueError("This company does not report that measure every quarter, so its chances cannot be worked out.")
    a = answer(cik, metric, percent / 100)
    if not a:
        raise ValueError("There is not enough past data to test this question. Run the market analysis first.")
    return a


def build():
    """Every company's chances, for the Predict page. Only companies whose newest figures belong to the shared quarter are ranked."""
    q, rows, tests = periods.shared(), [], {}
    for k, (metric, limit, label) in EVENTS.items():
        m = model(metric, limit)
        if m:
            tests[k] = {"label": label, **_test(m)}
    good = [k for k in tests if tests[k]["good"]]
    fitted = {k: model(*EVENTS[k][:2]) for k in good}
    left_out = 0
    for c in _companies():
        now, r = {}, {}
        for k in good:
            metric, limit, _ = EVENTS[k]
            if metric not in now:
                now[metric] = current(c["cik"], metric)
            if now[metric] and periods.quarter_of(now[metric]["end"]) == q:
                r[k] = shown(p := chance(fitted[k]["weights"], now[metric]["x"]), fitted[k])
                r["_" + k] = round(p, 4)          # the unrounded order
        if r:
            rows.append({"cik": c["cik"], "ticker": c["ticker"], "name": c["name"], "sector": c["sector"], "end": next(n["end"] for n in now.values() if n), **r})
        else:
            left_out += 1
    sectors = {}
    for r in rows:
        sectors.setdefault(r["sector"], []).append(r)
    out = {"at": db.now(), "quarter": q, "tests": tests, "questions": good, "companies": rows, "left_out": left_out,
           "sectors": [{"sector": s, "companies": len(v), **{k: sum(x[k] for x in v if k in x) / n for k in good if (n := sum(k in x for x in v)) >= 5}} for s, v in sorted(sectors.items()) if len(v) >= 5]}
    db.keep_state("predictions", out)
    remember(out)
    return out


def remember(out):
    """Write the chances down now, so they can be graded against real results later."""
    db.many("INSERT OR IGNORE INTO guess(cik,event,last_end,made,chance,usual) VALUES(?,?,?,?,?,?)",
            [(r["cik"], k, r["end"], out["at"], r[k], out["tests"][k]["usual"]) for r in out["companies"] for k in out["questions"] if k in r])


def score_due():
    """Grade earlier chances once all four quarters have been filed."""
    done = []
    for g in db.q("SELECT * FROM guess WHERE happened IS NULL AND last_end<=date('now','-365 day')"):
        metric, limit, _ = EVENTS.get(g["event"], (None, 0, ""))
        if not metric:
            continue
        qs = sec.contiguous_tail(sec.quarters(sec.fact_rows(g["cik"], metric), metric))
        i = next((i for i, (e, _, _) in enumerate(qs) if e == g["last_end"]), None)
        if i is None or i < 3 or i + 4 >= len(qs):
            continue
        was, now = sum(v for _, v, _ in qs[i - 3:i + 1]), sum(v for _, v, _ in qs[i + 1:i + 5])
        size = sum(abs(v) for _, v, _ in qs[i - 3:i + 1])
        if size > 0:
            done.append((int((now - was) / size > limit), g["cik"], g["event"], g["last_end"]))
    db.many("UPDATE guess SET happened=? WHERE cik=? AND event=? AND last_end=?", done)
    return len(done)


def live():
    r = db.one("SELECT count(*) made, sum(happened IS NOT NULL) graded, avg((chance-happened)*(chance-happened)) miss, avg((usual-happened)*(usual-happened)) plain FROM guess")
    return dict(r)


def page():
    _, p = db.get_state("predictions")
    return {**p, "live": live()} if p else {}


def what_if(rep, growth, margin):
    """Plain arithmetic on the company's own figures, set beside the app's estimate and what the company has done before."""
    f = {m: x for m in ("revenue", "operating_income") if (x := (rep.get("forecasts") or {}).get(m))}
    n = 1 if f.get("revenue", {}).get("yearly") else 4
    if "revenue" not in f or not -80 <= growth <= 300 or not -100 <= margin <= 100:
        raise ValueError("Type a sales change from -80% to 300% and a margin from -100% to 100%.")
    h = [x["val"] for x in f["revenue"]["history"]]
    last = sum(h[-n:])
    sales = last * (1 + growth / 100)
    out = {"last_sales": last, "sales": sales, "profit": sales * margin / 100, "estimate": f["revenue"]["years"][0], "end": f["revenue"]["history"][-1]["end"]}
    ch = [100 * (sum(h[i:i + n]) / b - 1) for i in range(n, len(h) - n + 1) if (b := sum(h[i - n:i])) > 0]
    if ch:
        out["past_growth"] = [min(ch), max(ch), len(ch)]
    if "operating_income" in f:
        o = {x["end"]: x["val"] for x in f["operating_income"]["history"]}
        both = [(o[x["end"]], x["val"]) for x in f["revenue"]["history"] if x["end"] in o]
        ms = [100 * sum(a for a, _ in both[i - n:i]) / b for i in range(n, len(both) + 1) if (b := sum(b for _, b in both[i - n:i])) > 0]
        if ms:
            out["past_margin"], out["margin"] = [min(ms), max(ms)], ms[-1]
        out["last_profit"], out["profit_estimate"] = sum(x["val"] for x in f["operating_income"]["history"][-n:]), f["operating_income"]["years"][0]
    return out
