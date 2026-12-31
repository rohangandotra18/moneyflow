"""Builds moneyflow/data/grads.json: the industries graduates of each field work in one year after a bachelor's degree.
Source: US Census Bureau, Post-Secondary Employment Outcomes, all colleges that share data. About 200 MB is streamed, not saved.
  curl -s https://lehd.ces.census.gov/data/pseo/latest_release/all/pseof_all.csv.gz | gunzip | python tools/build_grads.py label_cipcode.csv
The Census only gives industries for broad (two-digit) fields, so related majors share one figure."""
import collections, csv, json, sys
from pathlib import Path


def main(labels, stream):
    tot = collections.defaultdict(collections.Counter)
    r = csv.reader(stream)
    h = {k: i for i, k in enumerate(next(r))}
    lvl, deg, cl, cip, coh, geo, il, ind, y1, ok = (h[k] for k in ("inst_level", "degree_level", "cip_level", "cipcode", "grad_cohort", "geo_level", "ind_level", "industry", "y1_grads_emp", "status_y1_grads_emp"))
    for x in r:
        if x[deg] == "05" and x[coh] == "0000" and x[geo] == "N" and x[lvl] == "S" and x[cl] == "2" and x[il] == "S" and x[ok] == "1" and x[y1]:
            tot[x[cip]][x[ind]] += int(x[y1])
    write(tot, labels)


def write(tot, labels):
    names = {r["cipcode"]: r["label"].rstrip(".") for r in csv.DictReader(open(labels, encoding="utf-8-sig"))}
    out = {c: dict(v) for c, v in sorted(tot.items()) if sum(v.values()) >= 500}
    Path("moneyflow/data/grads.json").write_text(json.dumps({"made": "2026-12-30", "maj": out, "names": {c: names[c] for c in out}}, separators=(",", ":")))
    print(len(out), "fields kept;", "too few graduates:", {c: sum(v.values()) for c, v in tot.items() if c not in out})


if __name__ == "__main__":
    main(sys.argv[1], sys.stdin)
