import os, tempfile
os.environ.setdefault("MONEYFLOW_HOME", tempfile.mkdtemp(prefix="moneyflow-check-"))       # never the real data folder
import sys, pathlib, statistics as st
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from moneyflow import db, forecast as f
db.init()
co = db.q("SELECT cik,ticker FROM company WHERE ticker<>'' ORDER BY ticker")
for m in f.METRICS:
    pooled, S = [], {}
    for c in co:
        S[c["cik"]] = f.replay(c["cik"], m); pooled += S[c["cik"]]
    cut = f.split_date(pooled)
    pe = f.evaluate(pooled)
    wins = used = 0; e = []; pl = []; cov = []
    for c in co:
        r = f.evaluate(S[c["cik"]])
        if r["error"] is None: continue
        used += 1; wins += r["error"] < r["plain_error"]; e.append(r["error"]); pl.append(r["plain_error"]); cov.append(r["coverage"])
    print(f"{m:17} companies {used:2} blend wins {wins:2} | typical error blend {st.mean(e):.3f} plain {st.mean(pl):.3f} | in 80% range {st.mean(cov):.0%} | pooled weights", {k: round(v, 2) for k, v in pe["weights"].items()})
