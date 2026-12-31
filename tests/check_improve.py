import os, tempfile
os.environ.setdefault("MONEYFLOW_HOME", tempfile.mkdtemp(prefix="moneyflow-check-"))       # never the real data folder
import sys, pathlib, time, json
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from moneyflow import db, improve as im
db.init(); t = time.time()
print("weights version", im.tune_weights(), round(time.time() - t, 1)); t = time.time()
print("second run (should be None)", im.tune_weights(), round(time.time() - t, 1)); t = time.time()
print(json.dumps(im.test_signals(), indent=0), round(time.time() - t, 1)); t = time.time()
print("repaired", im.repair_all(), round(time.time() - t, 1))
for r in db.q("SELECT kind,summary,substr(evidence,1,1500) e,status FROM change_log ORDER BY id DESC LIMIT 6"): print(tuple(r))
