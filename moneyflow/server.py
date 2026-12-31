"""The dashboard's local server. Listens on this computer only and needs a one-time token."""
import socketserver, hmac, json, secrets, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse
from . import __version__, analysis, autostart, careers, compare, config, db, documents, employers, engine, export, llm, net, own, passages, predict, sources, starter, watch

TOKEN = secrets.token_urlsafe(24)
SEEN = set()        # pages the window has asked for; used by the self-test


def _report(key):
    r = db.one("SELECT body FROM report WHERE key=? AND key NOT LIKE '\\_%' ESCAPE '\\'", key)
    return json.loads(r["body"]) if r else None


def tape():
    """The largest changes in the last market report, for the strip along the top."""
    r = db.one("SELECT at, json_extract(body,'$.quarter') q, json_extract(body,'$.movers') m, json_extract(body,'$.companies') n FROM report WHERE key='market'")
    if not r:
        return None
    seen, out = set(), []
    for m in json.loads(r["m"]):
        if m["metric"] in ("capex", "rnd", "acquisitions", "buybacks") and m["ticker"] not in seen and m["before"]:
            seen.add(m["ticker"])
            out.append({k: m[k] for k in ("ticker", "label", "now", "before")})
    return {"at": r["at"], "quarter": r["q"], "companies": r["n"], "items": out[:24]}


def overview(_):
    recent = [{"key": r["key"], "at": r["at"], "name": r["name"], "kind": r["kind"]} for r in db.q(
        "SELECT key, at, json_extract(body,'$.name') name, json_extract(body,'$.kind') kind FROM report WHERE key NOT LIKE '\\_%' ESCAPE '\\' AND key<>'market' ORDER BY at DESC LIMIT 20")]
    return {"status": engine.status(), "has_market": bool(db.one("SELECT 1 FROM report WHERE key='market'")), "recent": recent, "ai": llm.available(), "sectors": list(sources.SECTOR_INFO), "version": __version__, "alerts": watch.unseen(), "theme": config.load()["theme"], "tape": tape()}


def improvement(_):
    log = [dict(r) | {"evidence": json.loads(r["evidence"] or "{}")} for r in db.q("SELECT * FROM change_log ORDER BY id DESC LIMIT 100")]
    act = {r["kind"]: r["version"] for r in db.q("SELECT kind,version FROM state WHERE active=1")}
    for c in log:
        c["can_undo"] = c["status"] == "adopted" and c["to_version"] is not None and act.get(c["kind"]) == c["to_version"]
    s = db.one("SELECT (SELECT count(*) FROM forecast) made, count(*) scored, avg(min(rel_error,2)) err, avg(in_range) cover FROM score")
    return {"log": log, "ledger": dict(s)}


def health(_):
    return {"sources": [dict(r) for r in db.q("SELECT * FROM health ORDER BY source")], "found": [dict(r) for r in db.q("SELECT * FROM found_source WHERE status<>'none' ORDER BY added DESC LIMIT 50")]}


def settings(b):
    if b and "open_at_login" in b and bool(b["open_at_login"]) != autostart.enabled():
        autostart.set_enabled(bool(b["open_at_login"]))
    return {**(config.save(b) if b else config.load()), "open_at_login": autostart.enabled()}


def revalue(b):
    """Valuation at a share price the user typed."""
    p, rep = float(b["price"]), _report(b.get("key", ""))
    if not rep or rep["kind"] != "company" or not 0 < p < 1e7:
        raise ValueError("Type a share price above zero.")
    v = analysis.valuation(rep["cik"], rep["ticker"], rep["sector"], analysis.company_flows(rep["cik"]), rep["forecasts"], p)
    if not v:
        raise ValueError("There is not enough data for a valuation.")
    return v


def ask(b):
    rep = _report(b.get("key", "market"))
    if not rep:
        raise ValueError("Run the analyzer first.")
    if not llm.available():
        raise ValueError("The built-in AI is turned off or missing.")
    q = str(b.get("question", "")).strip()
    if not q:
        raise ValueError("Type a question.")
    found, missed = [], False
    if rep["kind"] == "company":
        try:
            passages.build(rep["cik"])
            found = passages.search(rep["cik"], q, 20)
        except (net.SourceError, RuntimeError) as e:      # the report itself can still answer
            net._note("filing text", e)
            missed = True
    mine = documents.search(rep.get("topic", ""), q, 3)
    found = mine + found
    if rep["kind"] == "company" and (r := db.one("SELECT line,filed FROM staff WHERE cik=?", rep["cik"])) and r["line"]:
        rep = {**rep, "staff": f"{r['line']} (annual report filed {r['filed']})"}
    a, dropped, used = llm.ask(q, rep, found)
    if missed and a == llm.NONE:
        a += " Its filings could not be read just now, so try again in a minute."
    return {"answer": a, "dropped": dropped, "used": used}


def chances(b):
    starter.load()
    rep = _report(b.get("key", ""))
    if rep and rep["kind"] == "company":
        cik, name, ticker = rep["cik"], rep["name"], rep["ticker"]
    else:
        text = str(b.get("text", ""))[:80]
        t = analysis.resolve(text, "company")
        cik, name, ticker = analysis.load_company(t.cik, t.name) or t.cik, t.name, t.ticker
    return {"name": name, "ticker": ticker, **predict.ask(cik, str(b.get("metric", "revenue")), b.get("percent", 0))}


def what_if(b):
    rep = _report(b.get("key", ""))
    if not rep or rep["kind"] != "company":
        raise ValueError("Open a company report first.")
    return predict.what_if(rep, float(b["growth"]), float(b["margin"]))


def correct(b):
    topic, subject = str(b["topic"]).lower()[:80], str(int(b["subject"]))
    db.run("INSERT OR REPLACE INTO correction(at,topic,subject,verdict) VALUES(?,?,?,'no')", db.now(), topic, subject)
    db.log_change("your correction", f"“{str(b.get('name', subject))[:80]}” will no longer be listed under “{topic}”", {}, status="done")
    return {"ok": True}


def start(b):
    kind = "market" if b.get("kind") == "market" else "target"
    text = str(b.get("text", ""))[:80]
    if kind == "target" and not text.strip():
        raise ValueError("Type a company, sector or technology.")
    if not engine.start(kind, text, b.get("how") if b.get("how") in ("auto", "company", "sector", "technology") else "auto"):
        raise ValueError("The analyzer is already running.")
    return {"ok": True}


def save_file(b):
    rep = CAREER.get("report") if b.get("key") == "career" else _report(b.get("key", ""))
    if not rep or b.get("kind") not in ("pdf", "csv"):
        raise ValueError("Nothing to save.")
    return {"saved": str(export.save(rep, b["kind"]))}


CAREER = {}      # the last career report, held in memory only: gone when the app closes


def career(b):
    text, major = str(b.get("text", ""))[:60000], str(b.get("major", ""))
    if major and major not in careers.pack()["maj"]:
        raise ValueError("Pick a major from the list.")
    CAREER["report"] = careers.report(text, major)
    return CAREER["report"]


def openings(b):
    return careers.openings([c for c in b["codes"] if c in careers.pack()["occ"]][:6], float(b.get("years") or 0), bool(b.get("student")))


def likely(b):
    if b.get("major") not in careers.pack()["maj"]:
        raise ValueError("Pick a major from the list.")
    starter.load()
    return {"name": careers.pack()["maj"][b["major"]]["t"], "result": employers.for_major(b["major"])}


def forget(_):
    CAREER.clear()
    return {"ok": True}


def upload(kind, name, data, q):
    if kind == "resume":
        pages, rows = documents.read(name, data)
        CAREER["report"] = careers.report("\n".join(pages) if pages else "\n".join(" ".join(r) for r in rows), q.get("major", ""))
        return CAREER["report"]
    if kind == "own":
        return own.add_file(name, data)
    return documents.add(name, data, q.get("about", ""), posts=q.get("posts") == "1")


def remove(b):
    documents.remove(int(b["id"]))
    return {"ok": True}


def watch_edit(b):
    starter.load()
    if b.get("remove"):
        watch.remove(int(b["remove"]))
    elif b.get("holdings"):
        bad = []
        for r in db.q("SELECT ticker FROM own WHERE cik>0 AND cik NOT IN (SELECT cik FROM watch)"):
            try:
                watch.add(r["ticker"])
            except (ValueError, net.SourceError):
                bad.append(r["ticker"])
        return {"failed": bad}
    else:
        return watch.add(str(b.get("text", "")))
    return {"ok": True}


def side_by_side(b):
    starter.load()
    return compare.report(b.get("names") or [])


def watch_check(_):
    if engine.status()["running"]:
        raise ValueError("The analyzer is busy. Alerts are checked when it finishes.")
    return {"new": watch.check()}


def holdings(b):
    if b.get("clear"):
        own.clear()
        return {"ok": True}
    return own.save(own.read_text(str(b.get("text", ""))[:60000]))


GET = {"/api/watch": lambda _: watch.page(), "/api/own": lambda _: (db.one("SELECT 1 FROM own") and starter.load(), own.page())[1], "/api/predict": lambda _: predict.page(), "/api/documents": lambda _: {"documents": documents.listing()}, "/api/career": lambda _: CAREER.get("report") or {}, "/api/majors": lambda _: careers.all_majors(), "/api/overview": overview, "/api/status": lambda _: engine.status(), "/api/improvement": improvement, "/api/health": health, "/api/settings": lambda _: settings(None)}
POST = {"/api/watch": watch_edit, "/api/watch/check": watch_check, "/api/watch/test": lambda _: {"ok": watch.notify("MoneyFlow", "Alerts for your watchlist will look like this.")}, "/api/own": holdings, "/api/compare": side_by_side, "/api/career": career, "/api/openings": openings, "/api/employers": likely, "/api/forget": forget, "/api/remove": remove, "/api/start": start, "/api/stop": lambda _: engine.stop() or {"ok": True}, "/api/ask": ask, "/api/settings": settings, "/api/correct": correct,
        "/api/undo": lambda b: {"ok": db.undo(int(b["id"]))}, "/api/save": save_file, "/api/value": revalue, "/api/predict": chances, "/api/whatif": what_if}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _send(self, code, body, kind="application/json", extra=()):
        self.send_response(code)
        for k, v in (("Content-Type", kind), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer"),
                     ("Content-Security-Policy", "default-src 'none'; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"), *extra):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj).encode())

    def _allowed(self):
        host = self.headers.get("Host", "")
        port = self.server.server_address[1]
        if host not in (f"127.0.0.1:{port}", f"localhost:{port}"):
            return False
        cookie = dict(c.strip().split("=", 1) for c in self.headers.get("Cookie", "").split(";") if "=" in c)
        return hmac.compare_digest(cookie.get(f"mf{port}", ""), TOKEN)

    def do_GET(self):
        u = urlparse(self.path)
        qs = parse_qs(u.query)
        port = self.server.server_address[1]
        if u.path == "/" and hmac.compare_digest(qs.get("t", [""])[0], TOKEN):
            return self._send(302, b"", extra=[("Location", "/"), ("Set-Cookie", f"mf{port}={TOKEN}; HttpOnly; SameSite=Strict; Path=/")])
        if not self._allowed():
            return self._send(403, b"Open this page from the app.", "text/plain")
        SEEN.add(u.path)
        files = {"/": ("index.html", "text/html; charset=utf-8"), "/app.js": ("app.js", "text/javascript; charset=utf-8"), "/style.css": ("style.css", "text/css; charset=utf-8")}
        if u.path in files:
            n, k = files[u.path]
            return self._send(200, config.resource("moneyflow", "ui", n).read_bytes(), k)
        if u.path == "/api/report":
            r = _report(qs.get("key", ["market"])[0])
            return self._json(r) if r else self._json({"error": "No report yet."}, 404)
        f = GET.get(u.path)
        return self._call(f, None) if f else self._send(404, b"{}")

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        port = self.server.server_address[1]
        u = urlparse(self.path)
        if u.path == "/api/upload":
            # The custom header cannot be sent by another website without this server's consent, which it never gives
            if not self._allowed() or self.headers.get("Origin") not in (None, f"http://127.0.0.1:{port}", f"http://localhost:{port}") or not self.headers.get("X-File-Name"):
                self.close_connection = True
                return self._send(403, b"{}")
            if n > documents.MAX:
                self.close_connection = True
                return self._json({"error": "The file is larger than 60 MB."}, 400)
            data = self.rfile.read(n)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            return self._call(lambda _: upload(q.get("kind"), unquote(self.headers["X-File-Name"]), data, {**q, "about": unquote(self.headers.get("X-About", ""))}), None)
        raw = self.rfile.read(min(n, 300_000))
        if not self._allowed() or self.headers.get("Origin") not in (None, f"http://127.0.0.1:{port}", f"http://localhost:{port}") or "json" not in self.headers.get("Content-Type", ""):
            return self._send(403, b"{}")
        f = POST.get(urlparse(self.path).path)
        if not f:
            return self._send(404, b"{}")
        try:
            b = json.loads(raw or b"{}")
        except ValueError:
            return self._json({"error": "Bad request."}, 400)
        self._call(f, b if isinstance(b, dict) else {})

    def _call(self, f, b):
        try:
            self._json(f(b))
        except (ValueError, KeyError, net.SourceError) as e:
            self._json({"error": str(e)}, 400)
        except Exception as e:
            self._json({"error": f"Something went wrong ({type(e).__name__})."}, 500)


class LocalServer(ThreadingHTTPServer):
    """Skips the standard server's lookup of this computer's network name, which can hang for 35 seconds."""
    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def serve(port=0):
    s = LocalServer(("127.0.0.1", port), Handler)
    s.daemon_threads = True
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s, f"http://127.0.0.1:{s.server_address[1]}/?t={TOKEN}"
