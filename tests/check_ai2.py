import os, tempfile
os.environ.setdefault("MONEYFLOW_HOME", tempfile.mkdtemp(prefix="moneyflow-check-"))       # never the real data folder
import sys, pathlib, time, json
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from moneyflow import db, llm, improve
db.init()
# Hand-labelled headlines
L = [("Robotics startup Figure raises $1 billion in Series C", "funding"), ("Nio's battery supplier WeLion completes nearly $300 million pre-IPO financing", "funding"), ("Biotech Metsera prices upsized IPO at $18 a share", "funding"),
 ("86-Year-Old Father of China's Lithium Battery Industry Secures New 2 Billion Yuan Funding Round", "funding"), ("Qualitas Energy acquires 1.34 GWh solar-plus-storage project in Chile", "acquisition"), ("Synopsys completes $35 billion purchase of Ansys", "acquisition"),
 ("Xiaomi boosts stake in EV battery maker CALB", "acquisition"), ("Lockheed Martin awarded $2.1 billion Navy missile contract", "contract"), ("Dongbu Corporation's Semiconductor Orders Top 1 Trillion Won With New SK hynix Deal", "contract"),
 ("Palantir wins Army software deal worth up to $10 billion", "contract"), ("Micron to spend $200 billion on US chip plants", "investment"), ("Toyota to build $14 billion battery factory in North Carolina", "investment"), ("Amazon plans $10 billion data center campus in Georgia", "investment"),
 ("Commerce Department awards $6.6 billion CHIPS Act grant to TSMC Arizona", "public money"), ("DOE announces $3 billion in battery manufacturing grants", "public money"), ("Intel to cut 15% of workforce", "cuts"), ("Northvolt closes plant and lays off 1,600 workers", "cuts"),
 ("Most Companies Are Struggling: Executive Shares An Uncomfortable Truth About Solid-State EV Batteries", "none"), ("QuantumScape shares fall 73 percent", "none"), ("Donut Lab Remains Defiant About Its Solid-State Battery, Saying Proof Is Coming Soon", "none"), ]
t = time.time(); k = llm.classify([h for h, _ in L]); n = sum(k[i] == l for i, (_, l) in enumerate(L))
print(f"classify {n}/{len(L)} in {time.time()-t:.0f}s", [(L[i][0][:50], k[i], L[i][1]) for i in k if k[i] != L[i][1]])
m = json.loads(db.one("SELECT body FROM report WHERE key='market'")["body"]); b = json.loads(db.one("SELECT body FROM report WHERE key='technology:solid state battery'")["body"])
d = llm.facts_text(b)
for s, want in [("Revenue for some companies like Dragonfly Energy and Energy Vault increased.", 0), ("Dragonfly Energy revenue increased to $48.1 million.", 0), ("Dragonfly Energy revenue fell to $48.1 million.", 1), ("Solid Power has revenue of $900 billion.", 0), ("Contracts reached $6.1 billion.", 0), ("Investment doubled.", 0)]:
    got = bool(llm.guard(s, d)[0]); print("PASS" if got == bool(want) else "FAIL", s)
for r in (m, b): print("\n", llm.explain(r))
print("\n", llm.ask("Which company increased its capital spending the most, and to how much?", m))
for t in ("solid state battery", "large language model", "small modular reactor"): print(t, "->", llm.more_terms(t))
llm.stop()
