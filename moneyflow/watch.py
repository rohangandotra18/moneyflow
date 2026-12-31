"""Companies the user follows. While the app is open it looks for new filings, large trades by insiders and changed estimates, and tells the user once about each."""
import json, os, subprocess, sys, threading, time
import xml.etree.ElementTree as ET
from . import analysis, config, db, net, periods, results, sec

EVERY = 30 * 60             # seconds between checks
MOVE = .03                  # smallest change of an estimate worth an alert
FORMS = {"10-K": "Annual report", "10-Q": "Quarterly report", "20-F": "Annual report", "40-F": "Annual report", "6-K": "News or results from abroad (6-K)", "8-K": "Company news (8-K)",
         "NT 10-K": "Says its annual report will be late", "NT 10-Q": "Says its quarterly report will be late", "SCHEDULE 13D": "Someone reported a stake above 5%"}
ITEMS = {"1.01": "a major agreement", "1.02": "a major agreement ended", "1.03": "bankruptcy", "1.05": "a cybersecurity incident", "2.01": "an acquisition or sale completed", "2.02": "results", "2.03": "new debt", "2.05": "layoffs or closures",
         "2.06": "a write-down", "3.01": "a stock listing notice", "4.01": "a change of auditor", "4.02": "past results that cannot be relied on", "5.01": "a change of control", "5.02": "a change of directors or officers", "5.07": "shareholder votes",
         "7.01": "information for investors", "8.01": "other events"}
_busy = threading.Lock()


def _filings(cik, ttl):
    r = net.fetch("SEC company data", f"https://data.sec.gov/submissions/CIK{cik:010d}.json", ttl=ttl).get("filings", {}).get("recent", {})
    return [dict(zip(("form", "date", "accn", "doc", "items"), x)) for x in zip(*(r.get(k, []) for k in ("form", "filingDate", "accessionNumber", "primaryDocument", "items")))]


def describe(f):
    """What a filing is, in plain words, or None for kinds that are not worth an alert."""
    base = f["form"].removesuffix("/A")
    if base not in FORMS:
        return None
    what = FORMS[base]
    if base == "8-K" and (about := [ITEMS[i] for i in (f["items"] or "").replace(" ", "").split(",") if i in ITEMS]):
        what = "Company news: " + ", ".join(about)
    return what + (" (corrected)" if f["form"].endswith("/A") else "")


def trades(xml, cik):
    """(person, bought, sold) in dollars on the open market, from one Form 4. Pay, gifts and option exercises do not count."""
    root = ET.fromstring(xml)
    get = lambda e, p: (e.findtext(p) or "").strip()
    if int(get(root, "issuer/issuerCik") or 0) != cik:      # the company itself reporting a stake in another one
        return None
    who = root.find("reportingOwner")
    name, rel = get(who, "reportingOwnerId/rptOwnerName").title(), who.find("reportingOwnerRelationship")
    title = get(rel, "officerTitle") or ("director" if get(rel, "isDirector") in ("1", "true") else "major shareholder") if rel is not None else ""
    out = {"P": 0.0, "S": 0.0}
    for t in root.iter("nonDerivativeTransaction"):
        code = get(t, "transactionCoding/transactionCode")
        try:
            v = float(get(t, "transactionAmounts/transactionShares/value")) * float(get(t, "transactionAmounts/transactionPricePerShare/value"))
        except ValueError:
            continue
        if code in out:
            out[code] += v
    return f"{name} ({title})" if title else name, out["P"], out["S"]


def _estimates(cik, sector):
    """Estimated sales by period in the company's own currency, so exchange rates cannot trigger an alert."""
    try:
        rate, _ = sec.usd_rate(sec.currency_of(cik))
    except net.SourceError:
        return {}
    f = analysis.forecasts(cik, sector, ["revenue"], keep=False).get("revenue")
    return {p["end"]: p["base"] / rate for p in f["quarters"]} if f else {}


def moved(old, new):
    """Change in the estimate for the periods both versions cover, or None."""
    both = [e for e in new if e in old]
    a, b = sum(old[e] for e in both), sum(new[e] for e in both)
    return b / a - 1 if both and a > 0 else None


def _stamp(cik):
    return f"{sec.stamp(cik)}|{db.get_state('forecast_weights')[0]}"


def add(text):
    t = analysis.resolve(str(text)[:80], "company")
    cik = analysis.load_company(t.cik, t.name) or t.cik
    c = db.one("SELECT * FROM company WHERE cik=?", cik)
    if db.one("SELECT 1 FROM watch WHERE cik=?", cik):
        raise ValueError(f"{c['name']} is already on your watchlist.")
    if db.one("SELECT count(*) n FROM watch")["n"] >= 100:
        raise ValueError("The watchlist holds up to 100 companies.")
    db.run("INSERT INTO watch(cik,added,known,estimate,stamp) VALUES(?,?,?,?,?)", cik, db.now(), json.dumps([f["accn"] for f in _filings(cik, 600)]), json.dumps(_estimates(cik, c["sector"])), _stamp(cik))
    return {"name": c["name"]}


def remove(cik):
    db.run("DELETE FROM watch WHERE cik=?", cik)
    db.run("DELETE FROM alert WHERE cik=?", cik)


def _check(w):
    """New alerts for one company: [(key, kind, title, url)]."""
    cik, known, out, people = w["cik"], set(json.loads(w["known"])), [], {}
    filings = _filings(cik, 600)
    new = [f for f in filings if f["accn"] not in known and f["date"] >= periods.before(w["added"][:10])]
    skipped = set()
    for f in new:
        if what := describe(f):
            out.append((f["accn"], "filing", f"{what}, filed {analysis.story.day(f['date'])}", sec.filing_url(cik, f["accn"])))
        elif f["form"] == "4" and config.load()["contact_email"]:
            try:
                t = trades(net.fetch("SEC filings", sec.archive(cik, f["accn"], f["doc"].split("/")[-1]), as_json=None, ttl=30 * 86400), cik)
            except (net.SourceError, ET.ParseError, AttributeError, ValueError):
                skipped.add(f["accn"])          # try again next time
                continue
            if t:
                p = people.setdefault(t[0], [0, 0, f["accn"], f["date"]])
                p[0] += t[1]
                p[1] += t[2]
    for who, (bought, sold, accn, date) in people.items():
        for v, verb in ((bought, "bought"), (sold, "sold")):
            if v >= config.load()["watch_trade"]:
                out.append((accn + verb, "insider", f"{who} {verb} {analysis.money(v)} of shares, reported {analysis.story.day(date)}", sec.filing_url(cik, accn)))
    if any(f["form"].removesuffix("/A") in sec.PERIODIC + ("6-K",) for f in new):
        analysis.load_company(cik)
        if config.load()["contact_email"] and analysis.last_form(cik) in ("20-F", "40-F"):
            q = periods.shared()
            if results.due(cik, q):
                try:
                    results.update(cik, q)
                except (net.SourceError, KeyError, ValueError, TypeError) as e:
                    net._note("foreign results", e)
    stamp, est = _stamp(cik), json.loads(w["estimate"])
    if stamp != w["stamp"]:
        now = _estimates(cik, db.one("SELECT sector FROM company WHERE cik=?", cik)["sector"])
        m = moved(est, now)
        if m is not None and abs(m) >= MOVE:
            out.append((f"{cik}{stamp}", "estimate", f"This app's sales estimate {'rose' if m > 0 else 'fell'} {abs(m) * 100:.0f}% for the same quarters", ""))
        if m is None or abs(m) >= MOVE or not set(est) & set(now):      # small moves add up until they are worth saying
            est = now
        else:
            est = {**now, **{e: v for e, v in est.items() if e in now}}
    db.run("UPDATE watch SET known=?, estimate=?, stamp=? WHERE cik=?", json.dumps([a for a in {f["accn"] for f in filings} | known if a not in skipped][:3000]), json.dumps(est), stamp, cik)
    return out


def check(stop=lambda: False):
    """Look at every watched company once. Returns the number of new alerts."""
    if not _busy.acquire(blocking=False):
        return 0
    try:
        fresh, failed = [], 0
        for w in db.q("SELECT w.*, c.name FROM watch w JOIN company c ON c.cik=w.cik ORDER BY w.added"):
            if stop():
                break
            try:
                found = _check(w)
            except (net.SourceError, ValueError, KeyError) as e:
                failed += 1
                net._note("watchlist", e)
                continue
            for key, kind, title, url in found:
                if db.run("INSERT OR IGNORE INTO alert(key,at,cik,kind,title,url,seen) VALUES(?,?,?,?,?,?,0)", key, db.now(), w["cik"], kind, title, url).rowcount:
                    fresh.append((w["name"], title))
        else:
            db.keep_state("watch_checked", {"at": db.now(), "failed": failed})
        if fresh and config.load()["notify"]:
            names = list(dict.fromkeys(n for n, _ in fresh))
            for n in names if len(names) <= 3 else ():
                ts = [t for m, t in fresh if m == n]
                notify(n, ts[0] + (f", and {len(ts) - 1} more" if len(ts) > 1 else ""))
            if len(names) > 3:
                notify("MoneyFlow", f"{len(fresh)} alerts for {', '.join(names[:3])} and {len(names) - 3} more")
        return len(fresh)
    finally:
        _busy.release()


def due():
    at = (db.get_state("watch_checked", None)[1] or {}).get("at")
    r = db.one("SELECT (julianday('now')-julianday(?))*86400 s", at) if at else None
    return bool(db.one("SELECT 1 FROM watch")) and (not r or r["s"] >= EVERY)


def notify(title, body):
    """A system notification. The words are passed as data, never as part of a script."""
    title, body = title[:80], body[:200]
    try:
        if sys.platform == "darwin":
            r = subprocess.run(["/usr/bin/osascript", "-e", "on run a", "-e", "display notification (item 2 of a) with title (item 1 of a)", "-e", "end run", title, body], capture_output=True, timeout=15)
            return r.returncode == 0
        if sys.platform == "win32":
            script = ("Add-Type -AssemblyName System.Windows.Forms,System.Drawing;$n=New-Object System.Windows.Forms.NotifyIcon;$n.Icon=[System.Drawing.SystemIcons]::Information;"
                      "$n.Visible=$true;$n.ShowBalloonTip(8000,$env:MF_T,$env:MF_B,'Info');Start-Sleep 9;$n.Dispose()")
            subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", script], env={**os.environ, "MF_T": title, "MF_B": body}, creationflags=0x08000000)
            return True
    except (OSError, subprocess.SubprocessError):
        pass
    return False


def page():
    rows = []
    q = periods.shared()
    for w in db.q("SELECT w.cik, w.added, w.estimate, c.name, c.ticker, c.sector FROM watch w JOIN company c ON c.cik=w.cik ORDER BY c.name"):
        fl = analysis.company_flows(w["cik"])
        rev = ((fl or {}).get("flows") or {}).get("revenue")
        rows.append({k: w[k] for k in ("cik", "name", "ticker", "sector")} | {"end": fl and fl["end"], "older": bool(fl and periods.behind(fl["end"], q)), "revenue": rev,
                     "alerts": db.one("SELECT count(*) n FROM alert WHERE cik=? AND seen=0", w["cik"])["n"]})
    alerts = [dict(r) for r in db.q("SELECT a.id,a.at,a.kind,a.title,a.url,a.seen,c.name,c.ticker FROM alert a JOIN company c ON c.cik=a.cik ORDER BY a.id DESC LIMIT 100")]
    db.run("UPDATE alert SET seen=1 WHERE seen=0")
    s = config.load()
    return {"companies": rows, "alerts": alerts, "checked": db.get_state("watch_checked", None)[1], "notify": s["notify"], "watch_trade": s["watch_trade"], "email": bool(s["contact_email"]), "every": EVERY // 60}


def unseen():
    return db.one("SELECT count(*) n FROM alert WHERE seen=0")["n"]
