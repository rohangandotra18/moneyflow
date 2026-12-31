"""Self-repair and self-improvement. The app may change settings, mappings and weights, never its own code.

Every change is tested on data it was not learned from, logged with the evidence, and can be undone.
"""
import datetime as dt, re, statistics as st
from . import db, forecast as fc, llm, net, predict, sec, sources
from .analysis import known_companies


def _err_with(samples_by_co, prior):
    e = [x["error"] for s in samples_by_co if (x := _judge(s, prior)) is not None]
    return st.mean(e) if e else None


def _judge(samples, prior):
    """Error on newer data of the weights that `prior` leads to, always using the blend."""
    cut = fc.split_date(samples)
    if not cut:
        return None
    train = [s for s in samples if s[0] < cut and _known(s, cut)]
    test = [s for s in samples if s[0] >= cut]
    if not test:
        return None
    w = fc.learn_weights(train)
    if prior:
        k = len(train) / (len(train) + 80)
        w = {m: k * w.get(m, 0) + (1 - k) * prior.get(m, 0) for m in set(w) | set(prior)}
    return {"error": fc.error(test, w)}


def _known(s, cut):
    return (dt.date.fromisoformat(s[0]) + dt.timedelta(days=91 * (s[1] + 1) + 45)).isoformat() <= cut


def tune_weights(margin=.002):
    """Learn which methods work in each sector; adopt only what lowers error on newer results."""
    ver, active = db.get_state("forecast_weights", {})
    active = active or {}
    cos = known_companies()
    new, notes = {m: dict(v) for m, v in active.items()}, []
    for metric in fc.METRICS:
        by = {}
        for c in cos:
            s = fc.replay(c["cik"], metric)
            if s:
                by.setdefault(c["sector"], []).append(s)
        by["all"] = [s for k in list(by) for s in by[k]]
        for sector, groups in by.items():
            if len(groups) < 4:
                continue
            old_train = []
            for s in groups:
                cut = fc.split_date(s)
                old_train += [x for x in s if cut and x[0] < cut and _known(x, cut)]
            cand = {k: round(v, 4) for k, v in fc.learn_weights(old_train).items()}
            cur = (active.get(metric) or {}).get(sector) or (active.get(metric) or {}).get("all")
            a, b = _err_with(groups, cur), _err_with(groups, cand)
            if a is None or b is None or b > a - margin:
                continue
            new.setdefault(metric, {})[sector] = cand
            notes.append({"metric": metric, "sector": sector, "error_before": round(a, 4), "error_after": round(b, 4), "companies": len(groups)})
    if notes:
        return db.set_state("forecast_weights", new, f"Updated forecast weights in {len(notes)} place(s) after they lowered error on results not used for learning", notes)
    return None


def check_live(min_scored=40, worse=1.05):
    """Compare the current weights with the previous ones on real results; go back if they do worse."""
    ver, _ = db.get_state("forecast_weights")
    if not ver:
        return None
    r = db.one("""SELECT count(*) n, avg(min(s1.rel_error,2)) cur, avg(min(s0.rel_error,2)) old FROM forecast a JOIN score s1 ON s1.forecast_id=a.id
                  JOIN forecast b ON b.cik=a.cik AND b.metric=a.metric AND b.period_end=a.period_end AND b.h=a.h AND b.model_version<a.model_version
                    AND json_extract(b.inputs,'$.accn')=json_extract(a.inputs,'$.accn') JOIN score s0 ON s0.forecast_id=b.id WHERE a.model_version=?""", ver)
    if r["n"] < min_scored or r["cur"] <= r["old"] * worse:
        return None
    c = db.one("SELECT id FROM change_log WHERE kind='forecast_weights' AND to_version=? AND status='adopted'", ver)
    if c and db.undo(c["id"]):
        db.log_change("rollback", "Went back to the previous forecast weights because real results got worse", {"error_now": round(r["cur"], 4), "error_before": round(r["old"], 4), "results_compared": r["n"]}, status="done")
        return ver
    return None


def test_signals():
    """Does a change in one kind of spending tell us anything about later revenue that the forecast missed?

    Rank correlation on older and newer data separately. A signal counts only if both agree and are clearly non-zero.
    """
    pairs = {s: [] for s in ("capex", "rnd", "acquisitions", "buybacks")}
    for c in known_companies():
        errs = {}
        for asof, h, scale, p, a in fc.replay(c["cik"], "revenue"):
            if h == 3:
                errs[asof] = (a - fc.average(p)) / scale
        for s in pairs:
            rows = sec.fact_rows(c["cik"], s)
            if not rows:
                continue
            for asof, e in errs.items():
                q = [v for _, v, _ in sec.quarters(fc._window(rows, asof, 4), s)][-8:]
                if len(q) == 8 and sum(q[:4]) > 0:
                    pairs[s].append((asof, sum(q[4:]) / sum(q[:4]) - 1, e))
    out = {}
    for s, xs in pairs.items():
        if len(xs) < 200:
            continue
        xs.sort()
        cut = xs[int(len(xs) * .6)][0]
        gap = (dt.date.fromisoformat(cut) - dt.timedelta(days=410)).isoformat()
        a, b = [x for x in xs if x[0] < gap], [x for x in xs if x[0] >= cut]
        if len(a) < 80 or len(b) < 80:
            continue
        ra, rb = _rank_corr(a), _rank_corr(b)
        # Quarters of one company overlap, so the effective sample is about a quarter of the count
        need = 2 / (min(len(a), len(b)) / 4) ** .5
        out[s] = {"older": round(ra, 3), "newer": round(rb, 3), "cases": len(a) + len(b), "useful": ra * rb > 0 and min(abs(ra), abs(rb)) > need}
    _, old = db.get_state("signals", {})
    verdict = {s: v["useful"] for s, v in out.items()}
    if out and verdict != {s: v["useful"] for s, v in (old or {}).items()}:
        good = [s for s, u in verdict.items() if u]
        db.set_state("signals", out, "Tested which spending signals predict later revenue: " + (", ".join(good) if good else "none passed"), out)
    return out


def _rank_corr(xs):
    def ranks(v):
        o = sorted(range(len(v)), key=v.__getitem__)
        r = [0] * len(v)
        for i, k in enumerate(o):
            r[k] = i
        return r
    return st.correlation(ranks([x[1] for x in xs]), ranks([x[2] for x in xs]))


def _words(tag):
    return {w.lower() for w in re.findall(r"[A-Z][a-z]+", tag)} - {"net", "and", "of", "the", "to", "in", "from", "for", "by"}


def repair_tags(cik, raw=None):
    """If a company stops using a label we know, find the new one by matching the figures already on file."""
    gaap = (raw or sec.raw_facts(cik))["facts"].get("us-gaap", {})
    tags, fixed = sec.tag_map(), []
    newest = max((r["end"] for m in ("NetIncomeLoss", "ProfitLoss", "NetCashProvidedByUsedInOperatingActivities") for r in gaap.get(m, {}).get("units", {}).get("USD", [])), default=None)
    if not newest:
        return fixed
    recent = (dt.date.fromisoformat(newest) - dt.timedelta(days=100)).isoformat()
    for metric in ("revenue", "operating_income", "operating_cash", "capex", "rnd"):
        known = {}
        for t in tags[metric]:
            for r in gaap.get(t, {}).get("units", {}).get("USD", []):
                if "start" in r:
                    known.setdefault((r["start"], r["end"]), set()).add(r["val"])
        if not known or max(e for _, e in known) >= recent:
            continue
        want = set().union(*(_words(t) for t in tags[metric]))
        best = None
        for t, d in gaap.items():
            if t in tags[metric]:
                continue
            rows = [r for r in d.get("units", {}).get("USD", []) if "start" in r]
            if not rows or max(r["end"] for r in rows) < recent:
                continue
            both = [(r["val"] in known[(r["start"], r["end"])]) for r in rows if (r["start"], r["end"]) in known and r["val"]]
            if len(both) >= 3 and sum(both) / len(both) >= .95 and _words(t) & want:
                if best is None or len(both) > best[1]:
                    best = (t, len(both), sum(both))
        if best:
            _, cur = db.get_state("tag_map", {})
            cur = {k: list(v) for k, v in (cur or {}).items()}
            cur.setdefault(metric, []).append(best[0])
            db.set_state("tag_map", cur, f"A company's {metric.replace('_', ' ')} label changed; now also reading “{best[0]}”", {"company": cik, "figures_compared": best[1], "figures_matching": best[2]})
            fixed.append((metric, best[0]))
    return fixed


def widen_terms(tech):
    """Ask the built-in AI for other names, and keep only those that lead to overlapping companies."""
    key = "terms:" + tech.lower()
    ver, cur = db.get_state(key)
    if ver or not llm.available():
        return cur or []
    main, _ = sources.exposed_companies([tech], 100)
    ids, keep, tested = {c["cik"] for c in main}, [], []
    if len(ids) < 3:
        return []
    for t in llm.more_terms(tech):
        cs, n = sources.exposed_companies([t], 100)
        both = len({c["cik"] for c in cs} & ids)
        good = n > 0 and both >= 2 and both / max(1, len(cs)) >= .5 and len(cs) > both      # must add new companies
        tested.append({"term": t, "filings": n, "companies_in_common": both, "kept": good})
        if good:
            keep.append(t)
    db.set_state(key, keep, f"Tested other names for “{tech}”: " + (", ".join(keep) if keep else "none kept"), tested)
    return keep


def cycle(step=lambda n, f: f(), progress=lambda *_: None):
    jobs = [("Scoring past forecasts", fc.score_due), ("Checking the last change against real results", check_live), ("Learning forecast weights", tune_weights), ("Testing signals", test_signals), ("Grading past predictions", predict.score_due), ("Working out chances", predict.build), ("Trimming old downloads", net.trim_cache), ("Backing up", db.backup)]
    for i, (name, f) in enumerate(jobs):
        progress(i, len(jobs), name)
        step("improve:" + name, f)
