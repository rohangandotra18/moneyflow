"""Runs jobs in the background, resumes interrupted ones, and refreshes on schedule."""
import json, threading, time, traceback
from concurrent.futures import ThreadPoolExecutor
from . import hires, analysis, careers, config, db, improve, insiders, llm, market, net, periods, posts, quality, results, sources, staff, starter, watch

_lock = threading.Lock()
_state = {"running": False, "phase": "", "done": 0, "total": 0, "note": "", "error": "", "job": None}
_stop = threading.Event()


class Stopped(Exception):
    pass


def status():
    return dict(_state)


def _set(**k):
    _state.update(k)


def _save(job):
    db.run("INSERT OR REPLACE INTO report VALUES('_job',?,?)", db.now(), json.dumps(job))


def last_job():
    r = db.one("SELECT body FROM report WHERE key='_job'")
    return json.loads(r["body"]) if r else None


def _stepper(job_id):
    done = {r["step"] for r in db.q("SELECT step FROM checkpoint WHERE job=?", job_id)}
    def step(name, fn):
        if _stop.is_set():
            raise Stopped()
        if name in done:
            return None
        out = fn()
        db.run("INSERT OR REPLACE INTO checkpoint VALUES(?,?,?)", job_id, name, time.time())
        return out
    return step


def start(kind, text="", how="auto", job_id=None):
    with _lock:
        if _state["running"]:
            return False
        _stop.clear()
        job = {"id": job_id or f"{kind}-{time.time():.0f}", "kind": kind, "text": text, "how": how, "status": "running"}
        _save(job)
        _state.update(running=True, phase="Starting", done=0, total=0, note="", error="", job=job, result=None, ready=None)
    threading.Thread(target=_run, args=(job,), daemon=True).start()
    return True


def stop():
    _stop.set()


def _progress(phase):
    def f(n, total, note=""):
        if _stop.is_set():
            raise Stopped()
        _set(phase=phase, done=n, total=total, note=str(note)[:80])
    return f


def _read_posts(t):
    """Posts about one company are read by default. Those about an industry, a technology or the economy mention it in passing too often to judge well."""
    return t is not None and t.kind == "company" or config.load()["economy_posts"] or bool(posts.saved(t.topic if t else ""))


def _explain(key, rep, t=None, found=None):
    """AI extras are optional: a failure here never loses the report."""
    if not llm.available():
        return
    _set(ready=key)             # already saved, so it can be read while the AI adds to it
    try:
        try:
            m = None
            if _read_posts(t):
                _set(phase="Reading what people are posting", done=0, total=0, note="")
                m = posts.mood(*(posts.MARKET if t is None else (posts._names(t), posts.describe(t), t.topic)), _progress("Reading what people are posting"), found)
            if m:
                rep["mood"] = m
                rep["findings"] = analysis.market_findings(rep) if t is None else analysis.target_findings(rep)
        except Stopped:
            raise
        except Exception as e:
            net._note("public posts", e)
        _set(phase="Choosing what matters most", done=0, total=0, note="")
        rep["summary"] = llm.explain(rep)
        for r in rep.get("readings", []):
            if r["channel"] == "News":
                labels = llm.classify([i["name"] for i in r["items"]])
                for i, k in labels.items():
                    r["items"][i]["tag"] = k
        db.run("INSERT OR REPLACE INTO report VALUES(?,?,?)", key, rep["at"], json.dumps(rep))
    except Stopped:
        raise
    except Exception as e:
        rep["ai_error"] = str(e)[:200]


def _ahead(names, topic):
    """Fetch posts while the rest of the report is being made."""
    if not llm.available():
        return None
    ex = ThreadPoolExecutor(1)
    f = ex.submit(posts.collect, names, topic)
    ex.shutdown(wait=False)
    return f


def _market_files(step, wait=True):
    """Prices every two weeks and holdings every quarter. A failure here leaves the rest of the report intact.
    With wait=False the holdings are read in the background; call the returned function to wait for them."""
    def one(note, f):
        try:
            step("market:" + note, f)
        except (net.SourceError, OSError, KeyError, ValueError, StopIteration) as e:
            net._note("SEC market files", e)
        except Stopped:
            pass
    _set(phase="Reading share prices", done=0, total=0, note="")
    one("prices", market.load_prices)
    def big():
        one("insiders", insiders.load)
        one("holdings", market.load_holdings)
    t = threading.Thread(target=big, daemon=True)
    t.start()
    if wait:
        _set(phase="Reading fund managers' holdings (about 200 MB, once a quarter)")
        t.join()
    return t.join


def _run(job):
    step = _stepper(job["id"])
    try:
        starter.load(lambda: _set(phase="Unpacking the figures that came with the app"))
        if job["kind"] == "market":
            ready = _market_files(step, wait=False)
            _set(phase="Finding the biggest spenders")
            analysis.load_universe(step, _progress("Reading company filings"), ready)
            if config.load()["contact_email"]:
                step("documents", lambda: results.update_all([c for c in analysis.known_companies() if analysis.last_form(c["cik"]) in ("20-F", "40-F")], periods.shared(), _progress("Reading foreign companies' latest results")))
            if db.get_state("recheck", 0)[1]:                 # figures stored by an older version: look for slips it did not know about
                step("recheck", lambda: [quality.check(c["cik"]) for c in analysis.known_companies()])
                db.keep_state("recheck", 0)
            step("learn", lambda: improve.cycle(step, _progress("Checking and improving itself")))
            said = _ahead(posts.MARKET[0], "") if _read_posts(None) else None
            _set(phase="Working out where money moved", done=0, total=0, note="")
            rep = analysis.market_report()
            _explain("market", rep, found=said)
            job["result"] = "market"
        else:
            t = analysis.resolve(job["text"], job["how"])
            if t.kind != "technology":
                _market_files(step)
            if t.kind == "sector" and len(analysis.known_companies(t.name)) < 3:
                analysis.load_universe(step, _progress("Reading company filings"))
            if t.kind == "technology" and len(t.terms) == 1:
                _set(phase="Looking for other names it goes by")
                try:
                    t.terms = [t.name] + improve.widen_terms(t.name)
                except Exception:
                    pass
            said = _ahead(posts._names(t), t.topic) if _read_posts(t) else None
            rep = analysis.target_report(t, _progress(f"Researching {t.name}"))
            _explain(t.topic, rep, t, said)
            job["result"] = t.topic
        job["status"] = "done"
        db.run("DELETE FROM checkpoint WHERE job=?", job["id"])
    except Stopped:
        job["status"] = "stopped"
    except (ValueError, net.SourceError) as e:
        job["status"] = "failed"
        _set(error=str(e))
    except Exception as e:
        job["status"] = "failed"
        _set(error=f"Something went wrong: {type(e).__name__}. The details are saved in errors.log.")
        with open(config.data_dir() / "errors.log", "a", encoding="utf-8") as f:
            f.write(db.now() + "\n" + traceback.format_exc() + "\n")
    finally:
        try:
            _save(job)
        finally:
            _set(running=False, phase="", note="", job=job, result=job.get("result"))


def begin():
    """Called at launch: finish an interrupted job, then keep the market view fresh while the app is open."""
    j = last_job()
    if j and j["status"] == "running":
        start(j["kind"], j["text"], j["how"], j["id"])
    threading.Thread(target=_schedule, daemon=True).start()
    threading.Thread(target=_ready_career, daemon=True).start()


def _ready_career():
    """Have the Career page's figures on this computer before they are asked for."""
    while True:
        try:
            hires.first()
            careers.fill()
            staff.refresh()
        except Exception as e:
            net._note("BLS pay data", e)
        time.sleep(6 * 3600)


def _schedule():
    tried = 0.0
    while True:
        time.sleep(60)
        try:
            r = db.one("SELECT (julianday('now')-julianday(at))*24 h FROM report WHERE key='market'")
            if r and r["h"] > config.load()["refresh_hours"] and time.time() - tried > 3600 and not _state["running"]:
                tried = time.time()
                start("market")
            elif not _state["running"] and watch.due():
                watch.check(lambda: _state["running"])
        except Exception:
            continue
