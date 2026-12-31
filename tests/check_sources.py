import os, tempfile
os.environ.setdefault("MONEYFLOW_HOME", tempfile.mkdtemp(prefix="moneyflow-check-"))       # never the real data folder
import sys, pathlib, time
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from moneyflow import db, sec, sources as s
db.init()
T = {"tech": s.Target("technology", "solid state battery"), "nvda": s.Target("company", "NVIDIA CORP", cik=1045810, ticker="NVDA", sector="Semiconductors"),
     "pfe": s.Target("company", "PFIZER INC", cik=78003, ticker="PFE", sector="Pharma & biotech"), "sector": s.Target("sector", "Semiconductors", sector="Semiconductors")}
which = sys.argv[1]; t0 = time.time()
if which == "macro":
    rows, bad = s.macro(), [dict(r) for r in db.q("SELECT source,last_error FROM health WHERE streak>0")]
else:
    rows, bad = s.gather(T[which])
for r in rows:
    ch = f"{(r['value']/r['prev']-1):+.0%}" if r["prev"] else "n/a"
    print(f"{r['kind'][:3]} {r['label'][:52]:52} {r['value']:>20,.1f} {r['unit']:9} {ch:>6} {r['period'][:36]} | {r['items'][0] if r['items'] else ''}"[:260])
print("FAILED", bad)
if which == "tech":
    c, n = s.exposed_companies(["solid state battery"]); print(n, [(x["ticker"], round(x["score"], 1)) for x in c])
print(f"{which} {time.time()-t0:.0f}s")
