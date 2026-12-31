"""Live check: 20 companies against published annual figures ($ millions), typed in independently of the SEC feed."""
import os, tempfile
os.environ.setdefault("MONEYFLOW_HOME", tempfile.mkdtemp(prefix="moneyflow-check-"))       # never the real data folder
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from concurrent.futures import ThreadPoolExecutor
from moneyflow import db, sec
# ticker, cik, fiscal year end, revenue, operating income, capex, operating cash
T = """AAPL 320193 2024-09-28 391035 123216 9447 118254
MSFT 789019 2024-06-30 245122 109433 44477 118548
NVDA 1045810 2025-01-26 130497 81453 3236 64089
AMZN 1018724 2024-12-31 637959 68593 82999 115877
GOOGL 1652044 2024-12-31 350018 112390 52535 125299
META 1326801 2024-12-31 164501 69380 37256 91328
WMT 104169 2025-01-31 680985 29348 23783 36443
XOM 2115436 2024-12-31 349585 - 24306 55022
JNJ 200406 2024-12-29 88821 - 4424 24266
PG 80424 2024-06-30 84039 18545 3322 19846
KO 21344 2024-12-31 47061 9992 2064 6805
HD 354950 2025-02-02 159514 21526 3485 19810
CAT 18230 2024-12-31 64809 13072 1988 12035
BA 12927 2024-12-31 66517 -10707 2230 -12080
INTC 50863 2024-12-28 53101 -11678 23944 8288
TSLA 1318605 2024-12-31 97690 7076 11342 14923
ORCL 1341439 2024-05-31 52961 15353 6866 18673
PFE 78003 2024-12-31 63627 - 2909 12744
DIS 1744489 2024-09-28 91361 - 5412 13971
COST 909832 2024-09-01 254453 9285 4710 11339"""
M = ["revenue", "operating_income", "capex", "operating_cash"]
db.init()
rows = [l.split() for l in T.splitlines()]
with ThreadPoolExecutor(4) as ex:
    list(ex.map(lambda r: sec.prepare(int(r[1])), rows))
bad = n = 0
for t, cik, end, *vals in rows:
    out = []
    for m, v in zip(M, vals):
        fr = sec.fact_rows(int(cik), m)
        qs = sec.quarters(fr, m)
        ann = sec.annual(fr, m, end)
        four = [x for x in qs if x[0] <= end][-4:]
        s4 = sum(x[1] for x in four) if len(four) == 4 else None
        out.append(f"{m[:4]}: {len(sec.contiguous_tail(qs))}q..{qs[-1][0] if qs else '-'}")
        if v != "-":
            n += 1
            if ann is None or abs(ann / 1e6 - float(v)) > 1:
                bad += 1; out.append(f"  ANNUAL {ann and ann/1e6} != {v}")
            elif s4 is None or abs(s4 - ann) > abs(ann) * .005:
                bad += 1; out.append(f"  QSUM {s4 and s4/1e6} != {v}")
    print(t, " ".join(out))
print(f"{n-bad}/{n} match")
