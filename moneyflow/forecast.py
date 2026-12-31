"""Competing forecast methods, scored by replaying the past with only what had been filed at the time."""
import datetime as dt, functools, json, math, zlib
from . import db, sec

H = 8                       # quarters ahead
METHODS = ["same_as_last_year", "two_year_average", "yearly_growth", "latest_growth", "fading_trend", "average_growth"]
METRICS = ["revenue", "operating_income", "operating_cash", "capex"]
PLAIN = METHODS[0]
MARGIN = ["last_year_margin", "yearly_margin", "typical_margin"]      # profit and spending as a share of estimated revenue
YEARLY = ["same_as_last_year", "latest_growth", "fading_trend", "average_growth"]


def _g(a, b, lo=-.6, hi=1.5):
    return max(lo, min(hi, a / b - 1)) if b > 0 and a > 0 else 0.0


def predict(y):
    """{method: [H values]} from a quarterly history (needs 8+ quarters)."""
    n = len(y)
    base = [y[n - 4 + (h % 4)] for h in range(H)]
    ttm, prev = sum(y[-4:]), sum(y[-8:-4])
    pos = min(y[-8:]) > 0
    out = {PLAIN: base, "two_year_average": [(y[n - 4 + h % 4] + y[n - 8 + h % 4]) / 2 for h in range(H)]}

    def grown(g, fade):      # growth over the same quarter last year, fading each quarter
        vals = list(y)
        for h in range(H):
            vals.append(vals[len(vals) - 4] * (1 + g * fade ** h))
        return vals[n:]
    gy = _g(ttm, prev) if pos else 0.0
    gq = _g(y[-1], y[-5]) if pos else 0.0
    out["yearly_growth"] = grown(gy, .93)
    out["latest_growth"] = grown(gq, .9)
    # Seasonal shares applied to a level whose quarterly trend fades
    share = [(y[n - 4 + k] + y[n - 8 + k]) for k in range(4)]
    tot = sum(share)
    if pos and tot > 0:
        share = [4 * s / tot for s in share]
        adj = [y[n - 8 + k] / share[k % 4] for k in range(8)]
        lv, step = (adj[-1] + adj[-2]) / 2, _g(sum(adj[-4:]), sum(adj[:4])) / 4
        t, v = [], lv * (1 + step * .5)
        for h in range(H):
            v *= 1 + step * .88 ** h
            t.append(v * share[h % 4])
        out["fading_trend"] = t
    else:                    # items that can be negative drift toward their two-year average
        m = sum(y[-8:]) / 8
        out["fading_trend"] = [b + (m - b) * min(1, .1 * (h + 1)) for h, b in enumerate(base)]
    k = min(5, n // 4)
    hist = [_g(sum(y[n - 4 * i - 4:n - 4 * i]), sum(y[n - 4 * i - 8:n - 4 * i - 4])) for i in range(k - 1)] if pos else [0]
    out["average_growth"] = grown(sorted(hist)[len(hist) // 2], .95)
    return out


def average(p):
    """Plain average of the methods used for revenue."""
    v = [p[m] for m in METHODS if m in p and m != "two_year_average"]
    return sum(v) / len(v)


def with_margins(preds, y, rev):
    """Add methods that tie an item to revenue. `rev` is the revenue history for the same quarters."""
    n = len(y)
    if not rev or len(rev) != n or min(rev[-8:]) <= 0:
        return preds
    r = predict(rev)
    ahead = [average({m: r[m][h] for m in r}) for h in range(H)]
    ms = sorted(a / b for a, b in zip(y[-8:], rev[-8:]))
    typical, yearly = (ms[3] + ms[4]) / 2, sum(y[-4:]) / sum(rev[-4:])
    return {**preds, MARGIN[0]: [ahead[h] * y[n - 4 + h % 4] / rev[n - 4 + h % 4] for h in range(H)],
            MARGIN[1]: [a * yearly for a in ahead], MARGIN[2]: [a * typical for a in ahead]}


def predict_years(y):
    """The same idea for companies that only report once a year: two years ahead."""
    g = lambda a, b: _g(a, b) if min(y[-3:]) > 0 else 0.0
    last, avg = g(y[-1], y[-2]), sum(g(y[i], y[i - 1]) for i in range(-3, 0)) / 3 if len(y) > 3 else g(y[-1], y[-2])
    def grown(x, fade):
        a = y[-1] * (1 + x)
        return [a, a * (1 + x * fade)]
    return {YEARLY[0]: [y[-1]] * 2, YEARLY[1]: grown(last, .7), YEARLY[2]: grown(last * .5, .5), YEARLY[3]: grown(avg, .85)}


def mix(p, w, h):
    """Weighted forecast. Weights are rescaled if a method is unavailable for this case."""
    ks = [m for m in w if w[m] and m in p]
    t = sum(w[m] for m in ks)
    return sum(w[m] * p[m][h] if isinstance(p[m], list) else w[m] * p[m] for m in ks) / t if t else p[PLAIN][h] if isinstance(p[PLAIN], list) else p[PLAIN]


def blend(preds, w):
    return [mix(preds, w, h) for h in range(len(preds[PLAIN]))]


def _next_ends(last, n=H):
    d, out = dt.date.fromisoformat(last), []
    for i in range(1, n + 1):
        out.append((d + dt.timedelta(days=round(91.31 * i))).isoformat())
    return out


def _aligned(series, ends):
    d = {e: v for e, v, _ in series}
    out = [d.get(e) for e in ends]
    return out if all(v is not None for v in out) else None


VERSION = 5            # raise when methods or sampling change, so stored replays are made again


def replay(cik, metric, max_origins=32, yearly=False):
    """The replay below, kept on disk until the company files something new."""
    key, st = metric + ("_year" if yearly else ""), f"{VERSION}|{max_origins}|{dt.date.today():%Y}|{sec.stamp(cik)}"
    r = db.one("SELECT stamp, body FROM replay WHERE cik=? AND metric=?", cik, key)
    if r and r["stamp"] == st:
        return [tuple(x) for x in json.loads(zlib.decompress(r["body"]))]
    out = _replay(cik, metric, max_origins, yearly)
    db.run("INSERT OR REPLACE INTO replay VALUES(?,?,?,?)", cik, key, st, zlib.compress(json.dumps(out).encode(), 3))
    return out


def _window(rows, asof, years=8):
    """Rows on file at a date, leaving out history older than a forecast looks at."""
    old = f"{int(asof[:4]) - years}{asof[4:]}"
    out = sec.Rows(r for r in rows if r[4] <= asof and r[2] >= old)
    out.first = getattr(rows, "first", None)
    return out


@functools.lru_cache(6000)
def _revenue(cik, asof, _stamp):
    return sec.reshaped(_window(sec.fact_rows(cik, "revenue"), asof), "revenue")[0]


def _replay(cik, metric, max_origins=32, yearly=False):
    """[(filing date, h, scale, {method: forecast}, actual)] - each origin sees only filings made by then."""
    series = (lambda r, m, a=None: sec.contiguous_tail(sec.annuals(r, m, a), 350, 380)) if yearly else (lambda r, m, a=None: sec.contiguous_tail(sec.reshaped(r, m, a)[0]))
    need, ahead, year = (4, 2, 1) if yearly else (8, H, 4)
    rows = sec.fact_rows(cik, metric)
    st = sec.stamp(cik)
    full = sec.contiguous_tail(sec.annuals(rows, metric), 350, 380) if yearly else sec.contiguous_tail(sec.quarters(rows, metric))
    if len(full) < need + (2 if yearly else 6):
        return []
    ends = [e for e, _, _ in full]
    actual = {e: v for e, v, _ in full}
    first = {}
    for r in rows:
        first[r[2]] = min(first.get(r[2], r[4]), r[4])
    out = []
    for i in range(max(need - 1 if yearly else need, len(ends) - 1 - max_origins), len(ends) - 1):
        asof = first.get(ends[i])
        if not asof:
            continue
        seen = series(_window(rows, asof), metric)
        if len(seen) < need or seen[-1][0] != ends[i]:
            continue
        seen = seen[-24:]
        y = [v for _, v, _ in seen]
        scale = sum(abs(v) for v in y[-year:]) / year
        if scale <= 0:
            continue
        p = predict_years(y) if yearly else predict(y)
        if metric != "revenue" and not yearly:
            p = with_margins(p, y, _aligned(_revenue(cik, asof, st), [e for e, _, _ in seen]))
        if metric == "revenue":
            p.pop("two_year_average", None)          # helps with uneven cash flows, but drags on steady growth
        for h in range(min(ahead, len(ends) - 1 - i)):
            out.append((asof, h, scale, {m: p[m][h] for m in p}, actual[ends[i + 1 + h]]))
    return out


POWER = 2


def _methods(samples):
    return sorted({m for s in samples for m in s[3]}) or METHODS


def learn_weights(samples):
    """Better past methods get more weight; shrunk toward equal weights when evidence is thin."""
    ms = _methods(samples)
    if not samples:
        return {m: 1 / len(ms) for m in ms}
    miss = lambda m: [min(2, abs(p[m] - a) / s) for _, _, s, p, a in samples if m in p]
    err = {m: sum(e) / len(e) for m in ms if (e := miss(m))}
    inv = {m: 1 / max(err[m], .005) ** POWER for m in err}
    tot, k = sum(inv.values()), len(samples) / (len(samples) + 40)
    return {m: k * inv[m] / tot + (1 - k) / len(err) for m in err}


def error(samples, w):
    if not samples:
        return None
    return sum(min(2, abs(mix(p, w, 0) - a) / s) for _, _, s, p, a in samples) / len(samples)


ONLY_PLAIN = {PLAIN: 1.0}
# Ranges drawn from a company's own past misses were too narrow for these. Measured on half the companies, confirmed on the rest.
WIDER = {"capex": 1.3}
WIDER_YEARLY = 2.0


def split_date(samples, share=.7):
    d = sorted({s[0] for s in samples})
    return d[int(len(d) * share)] if len(d) >= 6 else None


def bands(samples, w, lo=.1, hi=.9, wide=1.0):
    """Error quantiles by horizon: the honest width of the low/high range."""
    out = []
    for h in range(H):
        e = sorted((a - mix(p, w, 0)) / s for _, k, s, p, a in samples if abs(k - h) <= 1)
        if len(e) < 5:
            out.append((-.15 - .04 * h, .15 + .04 * h))
        else:
            out.append((min(0, e[int(lo * (len(e) - 1))]), max(0, e[math.ceil(hi * (len(e) - 1))])))
    return [(a * wide, b * wide) for a, b in out]


def year_error(samples, w):
    """Typical miss on a full year (four quarters added up), which is steadier than single quarters."""
    by = {}
    for a, h, s, p, y in samples:
        if h < 4:
            by.setdefault(a, {})[h] = (s, mix(p, w, 0), y)
    e = [min(2, abs(sum(x[1] - x[2] for x in g.values())) / (4 * g[0][0])) for g in by.values() if len(g) == 4]
    return sum(e) / len(e) if len(e) >= 4 else None


def stretch(b, misses, goal=.8, cap=4.0):
    """How much wider ranges must be, for a company whose later results mostly fell outside them. 1 for all others."""
    if len(misses) < 8 or sum(b[h][0] <= e <= b[h][1] for h, e in misses) >= .6 * len(misses):
        return 1.0
    need = sorted(abs(e) / max(abs(b[h][e > 0]), 1e-9) for h, e in misses)
    return min(cap, max(1.0, need[min(len(need) - 1, math.ceil(goal * (len(need) + 1)) - 1)]))


def year_misses(samples, w):
    """Full years only: (the miss, each quarter's scale)."""
    by = {}
    for a, h, s, p, y in samples:
        if h < 4:
            by.setdefault(a, {})[h] = (s, y - mix(p, w, 0))
    return [(sum(x[1] for x in g.values()), g[0][0]) for _, g in sorted(by.items()) if len(g) == 4]


def year_half(b, scale, side):
    """A year's total is less uncertain than four quarters stacked at their extremes."""
    return math.sqrt(sum((x[side] * scale) ** 2 for x in b[:4]) * 2.5)


def evaluate(samples, prior=None, days=91, wide=1.0):
    """Learn on older data, judge on newer data, and use the blend only if it beats the plain method there.

    Forecasts made shortly before the split are dropped from training: their outcomes were not yet known.
    """
    cut = split_date(samples)
    if not cut:
        return {"weights": ONLY_PLAIN, "use": PLAIN, "error": None, "plain_error": None, "coverage": None, "bands": bands(samples, ONLY_PLAIN, wide=wide), "tests": 0, "year_error": None, "plain_year_error": None}
    horizon_days = lambda k: days * (k + 1) + 45
    known = lambda s: (dt.date.fromisoformat(s[0]) + dt.timedelta(days=horizon_days(s[1]))).isoformat() <= cut
    train = [s for s in samples if s[0] < cut and known(s)]
    test = [s for s in samples if s[0] >= cut]
    w = learn_weights(train)
    if prior:
        k = len(train) / (len(train) + 80)
        w = {m: k * w.get(m, 0) + (1 - k) * prior.get(m, 0) for m in set(w) | set(prior)}
    e, pe = error(test, w), error(test, ONLY_PLAIN)
    use_blend = e < pe
    ww = w if use_blend else ONLY_PLAIN
    b = bands(train, ww, wide=wide)
    inside = [b[h][0] <= (a - mix(p, ww, 0)) / s <= b[h][1] for _, h, s, p, a in test]
    k = stretch(b, [(h, (a - mix(p, ww, 0)) / s) for _, h, s, p, a in test])
    yr = [(0, e / s) for e, s in year_misses(test, ww)]
    yb = [(-year_half(b, 1, 0), year_half(b, 1, 1))]
    yk = stretch(yb, yr)
    return {"year_widened": yk, "year_coverage": sum(yb[0][0] <= e <= yb[0][1] for _, e in yr) / len(yr) if len(yr) >= 8 else None,
            "weights": ww, "use": "blend" if use_blend else PLAIN, "error": min(e, pe), "plain_error": pe,
            "coverage": sum(inside) / len(inside), "bands": bands(samples, ww, wide=wide * k), "widened": k, "tests": len(test),
            "year_error": year_error(test, ww), "plain_year_error": year_error(test, ONLY_PLAIN)}


def company_forecast(cik, metric, prior=None):
    rows = sec.fact_rows(cik, metric)
    qs, ratio = sec.reshaped(rows, metric)
    qs = sec.contiguous_tail(qs)
    ys = sec.annuals(rows, metric)
    if len(qs) < 8 or ys and (dt.date.fromisoformat(ys[-1][0]) - dt.date.fromisoformat(qs[-1][0])).days > 45:
        return yearly_forecast(cik, metric, rows)       # reports half-yearly or yearly
    ev = evaluate(replay(cik, metric), prior, wide=WIDER.get(metric, 1.0))
    y = [v for _, v, _ in qs][-24:]
    p = predict(y)
    if metric == "revenue":
        p.pop("two_year_average")
    else:
        p = with_margins(p, y, _aligned(sec.reshaped(sec.fact_rows(cik, "revenue"), "revenue")[0], [e for e, _, _ in qs[-24:]]))
    base = blend(p, ev["weights"])
    scale = sum(abs(v) for v in y[-4:]) / 4
    ends = _next_ends(qs[-1][0])
    pts = [{"end": ends[h], "low": base[h] + ev["bands"][h][0] * scale, "base": base[h],
            "high": base[h] + ev["bands"][h][1] * scale} for h in range(H)]
    if metric in ("revenue", "capex"):
        for p in pts:
            p["low"] = max(0, p["low"])
    years = []
    for k in (0, 4):         # a year's total is less uncertain than four quarters stacked at their extremes
        b = sum(p["base"] for p in pts[k:k + 4])
        narrow = [(x / ev.get("widened", 1), y / ev.get("widened", 1)) for x, y in ev["bands"][k:k + 4]]       # quarters and years are widened separately
        half = lambda side: year_half(narrow, scale, side == "high") * ev.get("year_widened", 1)
        years.append({"end": pts[k + 3]["end"], "low": b - half("low"), "base": b, "high": b + half("high")})
        if metric in ("revenue", "capex"):
            years[-1]["low"] = max(0, years[-1]["low"])
    return {"metric": metric, "reshaped": ratio, "history": [{"end": e, "val": v, "accn": a} for e, v, a in qs[-20:]], "quarters": pts, "years": years,
            **{k: ev[k] for k in ("use", "weights", "error", "plain_error", "coverage", "tests", "year_error", "plain_year_error")}, **{k: ev.get(k, d) for k, d in (("widened", 1), ("year_widened", 1), ("year_coverage", None))}}


def yearly_forecast(cik, metric, rows):
    ys = sec.contiguous_tail(sec.annuals(rows, metric), 350, 380)
    if len(ys) < 3:
        return None
    sm = replay(cik, metric, yearly=True)
    ev = evaluate(sm, days=365, wide=WIDER_YEARLY)
    y = [v for _, v, _ in ys]
    if ev["error"] is None:      # too little history to test: an even blend with a wide range
        ev["weights"], ev["use"] = {m: 1 / len(YEARLY) for m in YEARLY}, "untested blend"
        ev["bands"] = [(-.25, .25), (-.4, .4)]
    ev["bands"] = [(min(a, -.05), max(b, .05)) for a, b in ev["bands"]]       # few yearly results: never claim a one-sided certainty
    ev["year_error"], ev["plain_year_error"] = ev["error"], ev["plain_error"]
    base, scale = blend(predict_years(y), ev["weights"]), abs(y[-1])
    pts = [{"end": (dt.date.fromisoformat(ys[-1][0]) + dt.timedelta(days=round(365.25 * (h + 1)))).isoformat(), "low": base[h] + ev["bands"][h][0] * scale, "base": base[h], "high": base[h] + ev["bands"][h][1] * scale} for h in (0, 1)]
    if metric in ("revenue", "capex"):
        for p in pts:
            p["low"] = max(0, p["low"])
    return {"metric": metric, "yearly": True, "history": [{"end": e, "val": v, "accn": a} for e, v, a in ys[-12:]], "quarters": pts, "years": [dict(p) for p in pts],
            **{k: ev[k] for k in ("use", "weights", "error", "plain_error", "coverage", "tests", "year_error", "plain_year_error")}, **{k: ev.get(k, d) for k, d in (("widened", 1), ("year_widened", 1), ("year_coverage", None))}}


def record(cik, fc, model_version):
    """Write the forecast to the permanent ledger, once per new quarter of data."""
    import json
    last, metric = fc["history"][-1], fc["metric"] + ("_year" if fc.get("yearly") else "")
    if db.one("SELECT 1 FROM forecast WHERE cik=? AND metric=? AND model_version=? AND json_extract(inputs,'$.last_end')=? AND json_extract(inputs,'$.accn')=?",
              cik, metric, model_version, last["end"], last["accn"]):
        return 0
    inp = json.dumps({"last_end": last["end"], "accn": last["accn"], "weights": fc["weights"]})
    rows = [(db.now(), cik, metric, p["end"], h + 1, fc["use"], p["low"], p["base"], p["high"], model_version, inp)
            for h, p in enumerate(fc["quarters"])]
    db.many("INSERT INTO forecast(made,cik,metric,period_end,h,method,low,base,high,model_version,inputs) VALUES(?,?,?,?,?,?,?,?,?,?,?)", rows)
    return len(rows)


def score_due():
    """Grade past forecasts whose real result has since been filed."""
    todo = db.q("SELECT f.* FROM forecast f LEFT JOIN score s ON s.forecast_id=f.id WHERE s.forecast_id IS NULL AND f.period_end<=date('now','+10 day')")
    cache, rows = {}, []
    for f in todo:
        k = (f["cik"], f["metric"])
        if k not in cache:
            m = k[1].removesuffix("_year")
            cache[k] = {e: v for e, v, _ in (sec.quarters if m == k[1] else sec.annuals)(sec.fact_rows(k[0], m), m)}
        t = dt.date.fromisoformat(f["period_end"])
        hit = next((v for e, v in cache[k].items() if abs((dt.date.fromisoformat(e) - t).days) <= 20), None)
        if hit is not None:
            rows.append((f["id"], hit, abs(f["base"] - hit) / max(abs(hit), 1), int(f["low"] <= hit <= f["high"]), db.now()))
    db.many("INSERT OR IGNORE INTO score VALUES(?,?,?,?,?)", rows)
    return len(rows)
