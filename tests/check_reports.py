import os, tempfile
os.environ.setdefault("MONEYFLOW_HOME", tempfile.mkdtemp(prefix="moneyflow-check-"))       # never the real data folder
import sys, pathlib, time, json
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from moneyflow import db, analysis as a, config
db.init(); t0 = time.time(); w = sys.argv[1]
if w == "market":
    print(a.load_universe(lambda n, f: f()), "loaded", round(time.time() - t0)); r = a.market_report()
    for s in r["sectors"]: print(f"{s['sector']:24}{s['companies']:4} invest {a.money(s['invest']):>14} was {a.money(s['invest_before']):>14} share {s['share']:.1f} ({s['share_change']:+.1f})")
    for m in r["movers"][:12]: print(m["ticker"], m["metric"], a.money(m["now"]), a.money(m["before"]), m["end"])
    print([(c["metric"], a.money(c["now"]), a.money(c["before"])) for c in r["channels"]])
else:
    r = a.target_report(a.resolve(w))
    print(r["kind"], r["name"], len(r["readings"]), "failed", r["failed"])
    for m, f in r.get("forecasts", {}).items(): print(m, f["use"], f["error"] and round(f["error"], 3), f["plain_error"] and round(f["plain_error"], 3), f["coverage"], [tuple(a.money(y[k]) for k in ("low", "base", "high")) for y in f["years"]])
    for c in r.get("companies", [])[:8]: print(c["ticker"], c["name"], c.get("revenue"), c.get("next_revenue") and a.money(c["next_revenue"]["base"]))
    print({m: (a.money(e["last"]), [a.money(y["base"]) for y in e["years"]], e["companies"]) for m, e in (r.get("estimates") or {}).items()})
print("\n".join("* " + f for f in r["findings"])); print(w, round(time.time() - t0), "s")
