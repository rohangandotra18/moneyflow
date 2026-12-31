"""Job openings for each person hired, estimated for each major.

Nobody publishes hires by major. This joins two public counts: the industries a major's graduates work in a year after
graduating (Census PSEO, bundled) and each industry's monthly openings and hires (BLS JOLTS, live). It describes those
industries as a whole, not new graduates alone."""
import datetime as dt, functools, json, threading, time
from . import config, db, net, sources

# Census industry: (name, JOLTS industries that make it up). Farming has no JOLTS figures.
IND = {"21": ("Mining, oil and gas", ["110099"]), "22": ("Utilities", ["480099"]), "23": ("Construction", ["230000"]), "31-33": ("Manufacturing", ["300000"]), "42": ("Wholesale", ["420000"]),
       "44-45": ("Retail", ["440000"]), "48-49": ("Transport and warehousing", ["480099"]), "51": ("Information and media", ["510000"]), "52": ("Finance and insurance", ["520000"]), "53": ("Real estate", ["530000"]),
       "54": ("Professional and technical services", ["540099"]), "55": ("Company head offices", ["540099"]), "56": ("Administrative services", ["540099"]), "61": ("Education", ["610000", "923000"]), "62": ("Health care and social assistance", ["620000"]),
       "71": ("Arts and recreation", ["710000"]), "72": ("Hotels and restaurants", ["720000"]), "81": ("Other services", ["810000"]), "92": ("Government", ["910000", "929000"])}
CODES = sorted({c for _, cs in IND.values() for c in cs} | {"000000"})
SERIES = [f"JTS{c}000000000{k}L" for c in CODES for k in ("HI", "JO")]


@functools.lru_cache(1)
def grads():
    return json.loads(config.resource("moneyflow", "data", "grads.json").read_text(encoding="utf-8"))


def _from_bls():
    y, got = dt.date.today().year, {}
    for i in range(0, len(SERIES), 25):
        j = net.fetch("BLS openings and hires", "https://api.bls.gov/publicAPI/v2/timeseries/data/", ttl=0, keep=False, tries=2, timeout=20, validate=sources.bls_ok,
                      body={"seriesid": SERIES[i:i + 25], "startyear": str(y - 2), "endyear": str(y), **sources.bls_key()})
        for s in j["Results"]["series"]:
            got[s["seriesID"]] = {f"{x['year']}-{x['period'][1:]}": float(x["value"].replace(",", "")) for x in s["data"] if x["period"] != "M13" and x["value"].replace(",", "").replace(".", "").isdigit()}
    return got


def _from_copy():
    """DBnomics keeps a copy of the same survey, which can be well behind. Its date is always shown."""
    q = '{"dataelement":["HI","JO"],"ratelevel":["L"],"seasonal":["S"],"sizeclass":["00"],"state":["00"]}'
    j = net.fetch("DBnomics", "https://api.db.nomics.world/v22/series/BLS/jt?limit=200&observations=1&dimensions=" + sources.quote(q), ttl=7 * 86400)
    return {d["series_code"]: {p: v for p, v in zip(d["period"], d["value"]) if isinstance(v, (int, float))} for d in j["series"]["docs"]}


def _tidy(got):
    """The latest month every series has, with three-month averages for then and a year earlier."""
    if set(SERIES) - set(got) or not all(got[s] for s in SERIES):
        raise net.SourceError("some industries are missing")
    month = min(max(got[s]) for s in SERIES)
    def avg(s, back):
        y, m, v = int(month[:4]), int(month[5:7]), []
        for k in range(back, back + 3):
            n = y * 12 + m - 1 - k
            v.append(got[s].get(f"{n // 12}-{n % 12 + 1:02d}"))
        v = [x for x in v if x is not None]
        if len(v) < 2:                   # a month can be missing after a government shutdown
            raise net.SourceError("too few months")
        return sum(v) / len(v)
    return {"month": month, "ind": {c: [avg(f"JTS{c}000000000{k}L", b) for b in (0, 12) for k in ("JO", "HI")] for c in CODES}}


_busy = threading.Lock()


def first():
    """The BLS allows 25 requests a day without a key. This survey needs two of them, so it goes before anything else that asks the BLS."""
    have = db.get_state("jolts", None)[1]
    if (not have or have["source"] != "BLS" or time.time() - have["at"] > _keep(have)) and time.time() > (db.get_state("bls_wait", 0)[1] or 0):
        with _busy:
            load()


def survey(wait=6):
    """The survey figures, loading in the background so a slow source never holds up a page for long."""
    have = db.get_state("jolts", None)[1]
    if have and time.time() - have["at"] < _keep(have) and (have["source"] == "BLS" or time.time() < (db.get_state("bls_wait", 0)[1] or 0)):
        return have
    def work():
        if _busy.acquire(blocking=False):
            try:
                load()
            finally:
                _busy.release()
    t = threading.Thread(target=work, daemon=True)
    t.start()
    t.join(wait)
    return db.get_state("jolts", None)[1]


def _keep(have):
    return (7 if have["source"] == "BLS" else 1) * 86400


def load():
    """{month, source, ind: {industry: [openings, hires, openings a year before, hires a year before]}} in thousands, or None."""
    have = db.get_state("jolts", None)[1]
    waiting = time.time() < (db.get_state("bls_wait", 0)[1] or 0)
    if have and time.time() - have["at"] < _keep(have) and (have["source"] == "BLS" or waiting):
        return have
    for name, f in (("BLS", _from_bls), ("copy", _from_copy)):
        if name == "BLS" and waiting:
            continue
        try:
            new = {**_tidy(f()), "source": name, "at": time.time()}
        except (net.SourceError, KeyError, TypeError, ValueError, AttributeError):
            continue
        if not have or new["month"] >= have["month"]:
            db.keep_state("jolts", new)
            return new
        break
    return have


def for_major(code, s):
    """Openings for each hire in the industries this major's graduates go to, or None."""
    if not s:
        return None
    g = grads()["maj"]
    key = code[:2] if code[:2] in g else None          # the Census only publishes broad fields
    if not key:
        return None
    w = {i: n for i, n in g[key].items() if i in IND}
    tot = sum(w.values())
    def ratio(i, k):
        cs = IND[i][1]
        return sum(s["ind"][c][k] for c in cs) / sum(s["ind"][c][k + 1] for c in cs)
    now, old = (sum(n * ratio(i, k) for i, n in w.items()) / tot for k in (0, 2))
    a = s["ind"]["000000"]
    y, m = map(int, s["month"].split("-"))
    late = (dt.date.today().year - y) * 12 + dt.date.today().month - m
    return {"ratio": now, "before": old, "all": a[0] / a[1], "month": s["month"], "stale": late > 5, "field": grads()["names"][key], "graduates": sum(g[key].values()),
            "industries": [{"name": IND[i][0], "share": 100 * n / tot, "ratio": ratio(i, 0)} for i, n in sorted(w.items(), key=lambda x: -x[1])[:6]]}
