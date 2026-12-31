"""Builds moneyflow/data/fields.json.gz: where people with each college degree field work, by detailed industry.
Only work that usually needs a degree counts (O*NET job zones 4 and 5), so a history graduate at a shop till does not.
Source: US Census Bureau, American Community Survey 2024, one-year public sample. About 575 MB is streamed, not saved.
  curl -s https://www2.census.gov/programs-surveys/acs/data/pums/2024/1-Year/csv_pus.zip | tar -xOf - '*.csv' | python tools/build_fields.py INDP.json FOD1P.json
The two label files come from https://api.census.gov/data/2024/acs/acs1/pums/variables/<name>.json"""
import collections, functools, gzip, json, re, sys

OCC = json.load(gzip.open("moneyflow/data/careers.json.gz"))["occ"]


@functools.lru_cache(None)
def degree_job(soc):
    """Does this census occupation usually need a degree? Merged codes such as 1110XX take the average of what they cover."""
    pat = re.compile(re.sub(r"[XY]", ".", soc) if re.search("[XY]", soc) else re.sub("0+$", "", soc) + ".*")
    z = [o["z"] for c, o in OCC.items() if o.get("z") and pat.match(c.replace("-", "")[:6])]
    return bool(z) and sum(z) / len(z) >= 3.5


def main(ind, fod, stream):
    n, w = collections.Counter(), collections.Counter()            # people asked, people they stand for: (field, industry) at private companies
    allw, kind = collections.Counter(), collections.Counter()
    half = [collections.Counter(), collections.Counter()]           # the survey split by household, to test the ranges
    hash_of = lambda h: sum(map(ord, h)) % 2
    cols, rows = None, 0
    for line in stream:
        x = line.rstrip("\r\n").split(",")
        if x[0] in ("RT", '"RT"'):                               # each part of the file has its own header
            cols = [x.index(k) for k in ("PWGTP", "FOD1P", "INDP", "ESR", "COW", "SOCP", "SERIALNO")]
            continue
        p, f, i, esr, cow, soc, home = (x[c] for c in cols)
        rows += 1
        if esr not in ("1", "2") or not i:                       # at work, or with a job but not at work that week
            continue
        p, i = int(p), i.zfill(4)
        if cow == "1":
            allw[i] += p
        if f and degree_job(soc):
            f = f.zfill(4)
            kind[f, "company" if cow == "1" else "nonprofit" if cow == "2" else "government" if cow in "345" else "self"] += p
            if cow == "1":
                n[f, i] += 1; w[f, i] += p
                half[hash_of(home)][f, i] += p
    lab = lambda path: json.load(open(path, encoding="utf-8"))["values"]["item"]
    F, I = lab(fod), lab(ind)
    fs = sorted({f for f, _ in kind})
    out = {"made": "2026-12-31", "of": "American Community Survey 2024", "ind": {i: [I.get(i, i), v] for i, v in sorted(allw.items())},
           "fod": {f: {"t": F.get(f, f), "k": {k: kind[f, k] for k in ("company", "nonprofit", "government", "self")}, "i": {i: [n[g, i], w[g, i]] for g, i in sorted(w) if g == f}} for f in fs}}
    with gzip.open("moneyflow/data/fields.json.gz", "wt", encoding="utf-8") as g:
        json.dump(out, g, separators=(",", ":"))
    if len(sys.argv) > 3:
        json.dump([[[f, i, v] for (f, i), v in h.items()] for h in half], open(sys.argv[3], "w"))
    print(rows, "people read;", len(fs), "fields;", len(allw), "industries; workers at companies", sum(allw.values()))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.stdin)
