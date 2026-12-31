"""Finds new sources by itself: official statistics series and company news feeds. Everything starts on trial."""
import datetime as dt, ipaddress, re, socket, time
import xml.etree.ElementTree as ET
from urllib import robotparser
from urllib.parse import quote, urljoin, urlparse
from . import db, llm, net, sources

KEEP_AFTER, DROP_AFTER = 3, 3


def note(kind, token, ok):
    """Count a reading. A source is kept after three good days and dropped after three failures in a row."""
    r = db.one("SELECT * FROM found_source WHERE kind=? AND token=?", kind, token)
    if not r or r["status"] in ("dropped", "none"):
        return
    today = dt.date.today().isoformat()
    if ok:
        good = r["ok"] + (r["seen"] != today)
        st = "kept" if good >= KEEP_AFTER else "trial"
        db.run("UPDATE found_source SET ok=?,fail=0,seen=?,status=? WHERE kind=? AND token=?", good, today, st, kind, token)
        if st == "kept" and r["status"] == "trial":
            db.log_change("new source", f"Kept “{r['name']}” after it worked on {good} days", {"kind": kind, "source": token}, status="done")
    else:
        bad = r["fail"] + 1
        st = "dropped" if bad >= DROP_AFTER else r["status"]
        db.run("UPDATE found_source SET fail=?,status=? WHERE kind=? AND token=?", bad, st, kind, token)
        if st == "dropped":
            db.log_change("new source", f"Dropped “{r['name']}” because it stopped working", {"kind": kind, "source": token}, status="done")


def _add(kind, token, name, topic, evidence, status="trial"):
    db.run("INSERT OR IGNORE INTO found_source(kind,token,name,status,added,topic) VALUES(?,?,?,?,?,?)", kind, token, name, status, db.now(), topic)
    if status == "trial":
        db.log_change("new source", f"Found “{name}” and put it on trial", evidence, status="trial")


def _looked(kind, topic, days=30):
    """Search again for the same topic only once a month."""
    r = db.one("SELECT at FROM done_file WHERE name=?", f"look:{kind}:{topic}")
    if r and time.time() - r["at"] < days * 86400:
        return True
    db.run("INSERT OR REPLACE INTO done_file VALUES(?,?)", f"look:{kind}:{topic}", time.time())
    return False


# ---------- official statistics ----------
def _phrases(t):
    return [sources.SECTOR_INFO[t.name][1]] if t.kind == "sector" else t.terms[:2]


def find_series(t):
    """Use DBnomics as a catalogue of US statistics, then read the series live from the agency itself."""
    if t.kind == "company" or _looked("series", t.topic):
        return
    cand = {}
    for ph in _phrases(t):
        for ds, what in (("pc", "Producer prices"), ("ce", "Jobs")):
            try:
                j = net.fetch("DBnomics", f"https://api.db.nomics.world/v22/series/BLS/{ds}?q={quote(ph)}&limit=20", ttl=30 * 86400)
            except net.SourceError:
                continue
            for d in j["series"]["docs"]:
                n = d.get("series_name", "")
                word = ph.lower().split()[0][:7]
                if word not in n.lower() or "Seasonally" in n and "Not" not in n and ds == "pc":
                    continue
                if ds == "ce" and not re.match(r"ALL EMPLOYEES", n) or not re.fullmatch(r"[A-Z0-9]{8,24}", d["series_code"]):
                    continue
                parts = [p.strip() for p in re.split(r"\s+–\s+", n) if not re.search(r"easonally|EMPLOYEES", p)]
                cand[d["series_code"]] = f"{what}: {parts[-1] if parts else n}"[:90]
    known = {sources.SECTOR_INFO[t.name][2]} if t.kind == "sector" else set()
    cand = {k: v for k, v in cand.items() if k not in known}
    if not cand:
        return
    names = list(dict.fromkeys(cand.values()))[:12]
    pick = llm.relevant(_phrases(t)[0], names) if llm.available() else names[:3]
    codes = [next(c for c, n in cand.items() if n == x) for x in pick][:4]
    live = read_series(codes) if codes else {}
    for c in codes:
        ok, why = usable(live.get(c, []))
        if ok:
            _add("series", c, cand[c], t.topic, {"series": c, "newest": live[c][-1][0], "months": len(live[c]), "agency": "US Bureau of Labor Statistics"})
        else:
            _add("series", c, cand[c], t.topic, {}, "none")


def usable(rows):
    """Enough history, still being published, and actually moving."""
    if len(rows) < 24:
        return False, "too short"
    y, m = map(int, rows[-1][0].split("-"))
    if (dt.date.today() - dt.date(y, m, 1)).days > 150:
        return False, "out of date"
    if len({v for _, v in rows[-24:]}) < 4:
        return False, "never changes"
    return True, ""


def read_series(codes):
    y = dt.date.today().year
    j = net.fetch("BLS statistics", "https://api.bls.gov/publicAPI/v1/timeseries/data/", body={"seriesid": sorted(codes)[:25], "startyear": str(y - 3), "endyear": str(y)}, ttl=5 * 86400,
                  validate=sources.bls_ok)
    out = {}
    for s in j["Results"]["series"]:
        rows = []
        for r in s["data"]:
            if re.fullmatch(r"M(0\d|1[0-2])", r["period"]):
                try:
                    rows.append((f"{r['year']}-{r['period'][1:]}", float(r["value"].replace(",", ""))))
                except ValueError:
                    continue
        out[s["seriesID"]] = sorted(rows)
    return out


def found_series(t):
    """Readings from the statistics this app found for the topic."""
    find_series(t)
    rs = db.q("SELECT token,name FROM found_source WHERE kind='series' AND topic=? AND status IN('trial','kept')", t.topic)
    if not rs:
        return []
    live, out = read_series([r["token"] for r in rs]), []
    for r in rs:
        v = live.get(r["token"], [])
        ok, _ = usable(v)
        note("series", r["token"], ok)
        if ok:
            d = dict(v)
            last, now = v[-1]
            prev = d.get(f"{int(last[:4]) - 1}{last[4:]}")
            jobs = r["name"].startswith("Jobs")
            out.append(sources.rd(r["name"], "Official statistics", "signal", now * (1000 if jobs else 1), "people" if jobs else "index points", f"{last} vs a year earlier", prev and prev * (1000 if jobs else 1),
                                  f"https://data.bls.gov/timeseries/{r['token']}", [], "Found by the app and on trial or kept after testing."))
    return out


# ---------- company news feeds ----------
def _public(url):
    """Only ordinary public web addresses: never this computer or a private network."""
    u = urlparse(url)
    if u.scheme != "https" or not u.hostname or u.port not in (None, 443) or u.username:
        return False
    try:
        ips = {a[4][0] for a in socket.getaddrinfo(u.hostname, 443, proto=socket.IPPROTO_TCP)}
    except OSError:
        return False
    return bool(ips) and all(ipaddress.ip_address(i.split("%")[0]).is_global for i in ips)


def _site(host):
    p = host.lower().split(".")
    return ".".join(p[-3:] if len(p) > 2 and len(p[-2]) <= 3 and len(p[-1]) == 2 else p[-2:])


_robots = {}


def _page(url, home):
    """Read one page of a company's own site if the site's rules allow it. Redirects may not leave the site."""
    for _ in range(4):
        if not _public(url) or _site(urlparse(url).hostname) != home:
            return None, url
        host = urlparse(url).hostname
        if host not in _robots:
            rp = robotparser.RobotFileParser()
            net._pace(host)
            r = net.requests.get(f"https://{host}/robots.txt", headers={"User-Agent": net._agent(host)}, timeout=10, allow_redirects=False)
            rp.parse(r.text.splitlines() if r.status_code == 200 else [] if r.status_code in (301, 302, 404, 410) else ["User-agent: *", "Disallow: /"])
            _robots[host] = rp
        if not _robots[host].can_fetch(net._agent(host), url):
            return None, url
        net._pace(host)
        with net.requests.get(url, headers={"User-Agent": net._agent(host)}, timeout=12, allow_redirects=False, stream=True) as r:
            if r.status_code in (301, 302, 303, 307, 308):
                url = urljoin(url, r.headers.get("Location", ""))
                continue
            if r.status_code != 200:
                return None, url
            b = bytearray()
            for c in r.iter_content(65536):
                b += c
                if len(b) > 3_000_000:
                    break
            return b.decode("utf-8", "replace"), url
    return None, url


def parse_feed(x):
    """[(date, title, link)] from RSS or Atom, newest first."""
    if "<!ENTITY" in x[:5000]:
        return []
    out = []
    try:
        root = ET.fromstring(x.strip().encode())
    except ET.ParseError:
        return []
    tag = lambda e: e.tag.rsplit("}", 1)[-1]
    for i in root.iter():
        if tag(i) not in ("item", "entry"):
            continue
        f = {}
        for k in i:
            f.setdefault(tag(k), k.get("href") if tag(k) == "link" and k.get("href") else (k.text or "").strip())
        raw, d = f.get("pubDate") or f.get("published") or f.get("updated") or f.get("date") or "", None
        for fmt, n in (("%a, %d %b %Y", 16), ("%Y-%m-%d", 10), ("%d %b %Y", 11)):
            try:
                d = dt.datetime.strptime(raw[:n].strip(), fmt).date().isoformat()
                break
            except ValueError:
                continue
        if d and f.get("title"):
            out.append((d, re.sub(r"\s+", " ", f["title"])[:200], f.get("link", "")))
    return sorted(out, reverse=True)


def website(name):
    api = "https://www.wikidata.org/w/api.php?format=json&"
    s = net.fetch("Wikidata", api + f"action=wbsearchentities&search={quote(name)}&language=en&limit=4", ttl=90 * 86400)["search"]
    s = [x for x in s if re.search(r"compan|corporation|business|enterprise|manufactur|bank|provider|developer|firm|conglomerate|retailer", x.get("description", ""), re.I)]
    if not s:
        return None
    c = net.fetch("Wikidata", api + f"action=wbgetclaims&entity={s[0]['id']}&property=P856", ttl=90 * 86400)["claims"].get("P856", [])
    best = next((x for x in c if x.get("rank") == "preferred"), c[0] if c else None)
    return best and best["mainsnak"]["datavalue"]["value"].replace("http://", "https://")


def find_feed(t):
    if _looked("feed", t.topic, 60):
        return
    site = website(t.short)
    if not site:
        return
    home = _site(urlparse(site).hostname)
    todo, seen = [site], set()
    while todo and len(seen) < 7:
        url = todo.pop(0)
        if url in seen:
            continue
        seen.add(url)
        try:
            x, at = _page(url, home)
        except net.requests.RequestException:
            continue
        if not x:
            continue
        items = parse_feed(x) if "<rss" in x[:3000] or "<feed" in x[:3000] or "<rdf" in x[:3000].lower() else []
        if len(items) >= 3 and (dt.date.today() - dt.date.fromisoformat(items[0][0])).days < 120:
            _add("feed", at, f"{t.short} news", t.topic, {"address": at, "items": len(items), "newest": items[0][0], "site_listed_in": "Wikidata"})
            return
        feeds = [urljoin(at, m) for tag in re.findall(r"<link[^>]+application/(?:rss|atom)\+xml[^>]*>", x) for m in re.findall(r'href="([^"]+)"', tag)]
        feeds += [urljoin(at, m) for m in re.findall(r'href="([^"]*(?:rss|/feed|\.xml)[^"]*)"', x) if "sitemap" not in m][:3]
        news = [urljoin(at, m) for m in re.findall(r'href="([^"#?]*(?:newsroom|/news/?|press-releases?|/press/?|investors?)/?)"', x)][:3]
        todo = feeds[:4] + todo + news


def company_news(t):
    """Headlines from the company's own feed, once the app has found it."""
    if t.kind != "company":
        return []
    find_feed(t)
    r = db.one("SELECT token FROM found_source WHERE kind='feed' AND topic=? AND status IN('trial','kept')", t.topic)
    if not r:
        return []
    try:
        x, _ = _page(r["token"], _site(urlparse(r["token"]).hostname))
        items = parse_feed(x or "")
    except net.requests.RequestException:
        items = []
    note("feed", r["token"], bool(items))
    new = [i for i in items if i[0] >= sources.ago(90)]
    return [sources.rd("Company's own announcements", "News", "signal", len(new), "items", "last 90 days in its feed", None, r["token"],
                       [{"name": n, "date": d, "url": u} for d, n, u in new], "A feed the app found on the company's site.")] if new else []
