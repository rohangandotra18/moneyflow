"""Builds moneyflow/data/past.json.gz: what happened to companies that were big in past years, including those that later shrank, were
bought or failed. Predictions tested only on today's big companies look better than they are.

Run with MONEYFLOW_HOME set to an empty folder:  python tools/build_past.py lists|load|write"""
import datetime as dt, gzip, json, pathlib, sys, time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from moneyflow import config, db, forecast as fc, net, predict, sec

SIZE, YEARS = 1000, range(2016, dt.date.today().year)
OUT = pathlib.Path(__file__).resolve().parent.parent / "moneyflow/data/past.json.gz"


def biggest(y):
    """The same choice the app makes today, made for an earlier year."""
    tot = {}
    for m in ("capex", "rnd", "acquisitions", "buybacks"):
        seen = {}
        for tag in sec.TAGS[m][:3]:
            for r in sec.frame(tag, f"CY{y}"):
                seen.setdefault(r["cik"], (r["val"], r["entityName"]))
        for c, (v, n) in seen.items():
            a = tot.setdefault(c, [0, n]); a[0] += max(0, v)
    return [(c, n) for c, (v, n) in sorted(tot.items(), key=lambda x: -x[1][0])[:SIZE]]


def lists():
    f = config.data_dir() / "lists.json"
    if not f.exists():
        with ThreadPoolExecutor(3) as ex:
            f.write_text(json.dumps(dict(zip(YEARS, ex.map(biggest, YEARS)))))
    return {int(y): v for y, v in json.loads(f.read_text()).items()}


def load():
    names = {c: n for v in lists().values() for c, n in v}
    have = {r["cik"] for r in db.q("SELECT cik FROM company WHERE loaded IS NOT NULL")}
    todo, t, bad = [c for c in names if c not in have], time.time(), []
    print(len(names), "companies,", len(todo), "to read", flush=True)
    def one(c):
        try:
            sec.prepare(c)
        except (net.SourceError, KeyError, ValueError) as e:
            bad.append((c, str(e)[:80]))
    with ThreadPoolExecutor(12) as ex:
        for i, _ in enumerate(ex.map(one, todo), 1):
            if i % 200 == 0:
                print(i, round(time.time() - t), "s", flush=True)
    print("done", round(time.time() - t), "s; could not read", len(bad), bad[:5])


def _one(c):
    try:
        return c, predict.company_cases(c)
    except (KeyError, ValueError, ZeroDivisionError):
        return c, {}


def write():
    """Keep a case only if the company was among the biggest two years before it, which anyone could have known on the day."""
    L = {y: {c for c, _ in v} for y, v in lists().items()}
    newest, until = L[max(L)], (dt.date.today() - dt.timedelta(days=predict.KNOWN)).isoformat()
    out, used, gone = {m: [] for m in predict.SIDE}, set(), set()
    with ProcessPoolExecutor(6) as ex:
        for c, got in ex.map(_one, sorted(set().union(*L.values())), chunksize=16):
            for m, cs in got.items():
                for a, x, ch in cs:
                    if a <= until and c in L.get(int(a[:4]) - 2, ()):
                        out[m].append((a, [round(v * 1000) for v in x], round(max(-30, min(30, ch)) * 10000)))
                        used.add(c)
                        if c not in newest:
                            gone.add(c)
    for m in out:
        out[m].sort(key=lambda r: r[0])
    raw = gzip.compress(json.dumps({"until": until, "companies": len(used), "gone": len(gone), "cases": out}, separators=(",", ":")).encode(), 9, mtime=0)
    OUT.write_bytes(raw)
    print({m: len(v) for m, v in out.items()}, "companies", len(used), "of which since dropped out", len(gone), "until", until, round(len(raw) / 1e6, 1), "MB")


if __name__ == "__main__":
    db.init()
    if sys.argv[1] == "lists":
        L = lists(); now = {c for c, _ in L[max(L)]}
        for y, v in L.items():
            print(y, len(v), "no longer in the newest list:", sum(c not in now for c, _ in v))
        print("all", len({c for v in L.values() for c, _ in v}))
    elif sys.argv[1] == "load":
        load()
    elif sys.argv[1] == "write":
        write()
