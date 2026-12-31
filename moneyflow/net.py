"""One polite HTTP client: per-host pacing, retries, pausing of failing sources, raw cache."""
import json, threading, time, zlib
from urllib.parse import urlparse
import requests
from . import __version__, config, db

SEC_GAP = .12               # all sec.gov hosts together: the SEC allows 10 requests a second
GAP = {"boards-api.greenhouse.io": .12, "api.lever.co": .2, "api.ashbyhq.com": .2, "api.smartrecruiters.com": .2, "sec.gov": SEC_GAP, "api.gdeltproject.org": 6, "export.arxiv.org": 3.1,
       "api.github.com": 7, "news.google.com": 1.5, "api.reporter.nih.gov": 1.1, "api.usaspending.gov": .5, "www.wikidata.org": 2, "doaj.org": .6}
MAX_BYTES = 80_000_000
_locks, _last, _guard = {}, {}, threading.Lock()
_session = threading.local()


class SourceError(Exception):
    pass


def _pace(host):
    host = "sec.gov" if host.endswith("sec.gov") else host
    with _guard:
        lock = _locks.setdefault(host, threading.Lock())
    with lock:
        wait = _last.get(host, 0) + GAP.get(host, .34) - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last[host] = time.monotonic()


def _agent(host):
    ua = f"MoneyFlowAnalyzer/{__version__}"
    if host == "sec.gov" or host.endswith(".sec.gov"):
        mail = config.load()["contact_email"]
        if mail:
            ua += f" ({mail})"
    return ua


def _note(source, error=None):
    t = time.time()
    if error is None:
        db.run("INSERT INTO health(source,ok,last_ok) VALUES(?,1,?) ON CONFLICT(source) DO UPDATE SET "
               "ok=ok+1,streak=0,last_ok=excluded.last_ok,last_error=NULL,paused_until=0", source, t)
    else:
        db.run("INSERT INTO health(source,fail,streak,last_error) VALUES(?,1,1,?) ON CONFLICT(source) DO UPDATE SET "
               "fail=fail+1,streak=streak+1,last_error=excluded.last_error", source, str(error)[:300])
        s = db.one("SELECT streak FROM health WHERE source=?", source)["streak"]
        if s >= 4:   # pause: 5 min, 10 min, ... up to 6 h
            db.run("UPDATE health SET paused_until=? WHERE source=?", t + min(21600, 300 * 2 ** (s - 4)), source)


def fetch(source, url, *, body=None, ttl=43200, as_json=True, tries=3, timeout=25, validate=None, keep=True, bearer=""):
    """Return parsed data. Uses a fresh cached copy if there is one; falls back to a stale copy if the source is down.
    `keep=False` skips the cache, for large files whose useful part is stored elsewhere."""
    key = url if body is None else url + "\n" + json.dumps(body, sort_keys=True)
    row = db.one("SELECT fetched, body FROM raw WHERE key=?", key)
    parse = lambda b: b if as_json is None else json.loads(b) if as_json else b.decode("utf-8", "replace")      # None: raw bytes
    if row and time.time() - row["fetched"] < ttl:
        return parse(zlib.decompress(row["body"]))
    try:
        data = _live(source, url, body, tries, timeout, bearer)
        out = parse(data)
        if validate and not validate(out):
            raise SourceError("unexpected format")
    except (SourceError, ValueError, requests.RequestException) as e:
        if not getattr(e, "quiet", False):
            _note(source, e)
        if row:
            return parse(zlib.decompress(row["body"]))
        raise SourceError(f"{source}: {e}") from e
    _note(source)
    if keep:
        db.run("INSERT OR REPLACE INTO raw VALUES(?,?,?,?,?)", key, urlparse(url).netloc, url, time.time(), zlib.compress(data, 6))
    return out


def _quiet(msg):
    e = SourceError(msg)
    e.quiet = True
    return e


def _live(source, url, body, tries, timeout, bearer=""):
    h = db.one("SELECT paused_until FROM health WHERE source=?", source)
    if h and h["paused_until"] > time.time():
        raise _quiet("paused after repeated failures")
    host = urlparse(url).netloc
    s = getattr(_session, "s", None)
    if s is None:
        s = _session.s = requests.Session()
    err = None
    for i in range(tries):
        _pace(host)
        try:
            r = s.request("POST" if body is not None else "GET", url, json=body, timeout=timeout,
                          headers={"User-Agent": _agent(host), **({"Authorization": f"Bearer {bearer}"} if bearer else {})}, stream=True, allow_redirects=not bearer)
            with r:
                if r.status_code == 404:
                    raise _quiet("not found")
                if r.status_code == 403 and r.headers.get("x-ratelimit-remaining") == "0":
                    raise _quiet("request allowance used up; will retry later")
                if r.status_code in (400, 401, 403, 422):
                    raise SourceError(f"refused ({r.status_code})")
                if r.status_code == 429 or r.status_code >= 500:
                    err = SourceError(f"busy ({r.status_code})")
                    ra = r.headers.get("Retry-After", "")
                    time.sleep(min(30, int(ra) if ra.isdigit() else 2 ** i))
                    continue
                buf = bytearray()
                for chunk in r.iter_content(65536):
                    buf += chunk
                    if len(buf) > MAX_BYTES:
                        raise SourceError("response too large")
                return bytes(buf)
        except requests.RequestException as e:
            err = e
            if i + 1 < tries:
                time.sleep(2 ** i)
    raise SourceError(str(err) if isinstance(err, SourceError) else "could not connect" if isinstance(err, requests.ConnectionError) else "timed out" if isinstance(err, requests.Timeout) else type(err).__name__)


def trim_cache():
    """Keep raw responses within the user's disk limit, dropping the oldest."""
    limit = config.load()["raw_cache_mb"] * 1_000_000
    total = db.one("SELECT coalesce(sum(length(body)),0) n FROM raw")["n"]
    dropped = 0
    for r in db.q("SELECT key, length(body) n FROM raw ORDER BY fetched"):
        if total <= limit:
            break
        db.run("DELETE FROM raw WHERE key=?", r["key"])
        total -= r["n"]
        dropped += 1
    return dropped
