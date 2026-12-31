"""How many people a company employs, as its own annual report states it. The SEC's data feed has no such figure, so it is read from the text."""
import datetime as dt, html, re
from . import config, db, net, sec

NUM = r"(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)? (?:million|thousand)|\d{2,6})"
WHO = r"(?:employees|associates|team members|teammates|colleagues|crew members|partners \(employees\)|people|persons|individuals|staff|workers)"
SAYS = [re.compile(p, re.I) for p in (
    rf"\b(?:employ(?:ed|s)?|had|have|has|workforce of|team of|total of|consisted of|comprised(?: of)?|included|totaled|totalled|was|were|to)\s+(?:a (?:total|workforce|team|staff) of\s+)?(?:a |an |the equivalent of )?(?:approximately|about|over|more than|nearly|roughly|around|almost|some|just over|just under|in excess of)?\s*{NUM}\s+(?:[\w’'/-]+,?\s+){{0,7}}?{WHO}\b",
    rf"\b{NUM}\s+(?:[\w’'/-]+,?\s+){{0,5}}?{WHO}\b",
    rf"\b{NUM}(?= (?:and|,) [\d,]+ (?:full-time |total |regular )?(?:employees|associates|people),? respectively)",
    rf"\b{NUM}\s+(?:people|persons|individuals) (?:are|were) employed by\b",
    rf"\b(?:total |global |worldwide |our |employee |had |a )(?:employee )?(?:workforce|headcount|employees)(?: size)?(?: worldwide| globally)?(?: \([^)]*\))?,? (?:was|were|of|is|totaled|totalled|consisted of|included) (?:approximately |about |over |more than |nearly )?{NUM}\b(?! (?:hours|countries|shares|years))",
    rf"\b(?:number of|total) (?:[\w-]+ ){{0,3}}employees (?:[\w-]+ ){{0,4}}(?:was|were|of|is|:)?\s*(?:approximately|about)?\s*{NUM}\b")]
PART = re.compile(r"years old|employees category|full-time associates and|salaried employees|peak season|\byears\b|advancing|\bshares\b|common stock|warrants|corporate employees|table of contents|\bages?\b|net of|— —|[<%] ?\d|market sector|headquarters|per employee|strike|walkout|certified|graduat|enrolled|more than 7|promot|mentor|survey|respond|donat|nominat|recogni|attend|manufacturing employees|\bRSU|award|union|collective bargaining|represented by|former|participa|eligible|in (?:the )?(?:research|sales|engineering)|engaged in|hired|laid|reduc|terminat|severance|contractors? (?:who|that)|occupied|plaintiff|class action|veteran|retire|volunteer|trained|fewer than|less than|exceeding|minimum|covered|resource group|stock option|benefit plan|customers|patients|lives|population|purchase plan", re.I)
WHOLE = re.compile(r"as of|at (?:year[- ]end|the end|december|june|september|march|january|february)|worldwide|globally|full[- ]time|human capital|in total|total|around the world|we (?:had|employ)|company (?:had|employ)|our (?:global )?(?:workforce|team)", re.I)


def value(s):
    return int(float(s.split()[0]) * 1e6) if "million" in s else int(float(s.split()[0]) * 1e3) if "thousand" in s else int(s.replace(",", ""))


def read(text):
    """The company-wide headcount in an annual report's text: (people, sentence), or None if none is clear."""
    best = None
    for rank, pat in enumerate(SAYS):
        for m in pat.finditer(text):
            n = value(m[1])
            if not 20 <= n <= 3_000_000 or re.fullmatch(r"(?:19|20)\d\d", m[1]) or re.search(r"[$€£#]\s*$|\b(?:Rule|Section|No\.|age)\s*$", text[max(0, m.start(1) - 9):m.start(1)]):
                continue
            a = max(text.rfind(". ", 0, m.start()) + 2, m.start() - 260)
            end = text.find(". ", m.end())
            s = text[a:min(end + 1 if end > 0 else m.end() + 80, m.end() + 160)]
            if re.search(r"(?:including|includes|of which|of whom|consisting of|compared (?:to|with)|and approximately)(?: (?:approximately|about|over|nearly|more than|roughly))?\s*$", text[max(0, m.start(1) - 40):m.start(1)], re.I) or re.search(r"(?:organization|department|division|segment|team|joint venture) (?:had|has|have|consisted|employ\w*)|employees at (?!(?:the end|year|fiscal|december|june|september|march|january|february|april|may|july|august|october|november))[A-Z(]|\d (?:work|worked|were engaged) in |\d of (?:our|the|these|its) ", text[max(a, m.start() - 40):m.end() + 25]):
                continue                                         # part of the company
            near = text[max(a, m.start() - 70):m.end() + 60]
            score = (3 if "respectively" in text[m.end():m.end() + 60] and pat is SAYS[2] or "employed by" in m[0] else 3 - min(rank, 2)) + 2 * bool("respectively" in text[m.end():m.end() + 60] and pat is SAYS[2]) + 2 * bool(re.search(r"employ", m[0], re.I)) + 2 * bool(WHOLE.search(s)) + bool(re.search(r"(?:as of|at|on) (?:the end|year|(?:january|february|march|april|may|june|july|august|september|october|november|december) \d)", s, re.I)) - 4 * bool(PART.search(near)) + bool(re.search(r"human capital|employees", text[max(0, m.start() - 500):m.start()], re.I)) - .5 * bool(re.search(r"\b(?:people|persons|individuals|workers|staff)\b", m[0], re.I))
            if score >= 3 and (best is None or (score, n) > best[0]):
                best = ((score, n), n, s.strip()[:300])
    return best and best[1:]


US = re.compile(rf"(?:approximately|about|over|nearly|roughly|more than)?\s*{NUM}(?: (?:of (?:these|whom|which|our)|full-time|part-time|employees|associates|people|persons|were|are|was|is|located|based|employed|working|work|team|members|colleagues))*,? (?:located |based |employed |working )?(?:in|within|inside|across) (?:the )?(?:United States|U\.S\.|US\b)", re.I)


def at_home(line, people, text=""):
    """The US part of the headcount, when the report states one beside the total."""
    i = text.find(line[:80])
    around = line + " " + (text[i:i + 700] if i >= 0 else "")
    for m in US.finditer(around):
        n = value(m[1])
        if .02 * people < n <= people and not re.match(r",? (?:and )?[A-Z][a-z]+", around[m.end():]) and not re.search(r"union|bargaining|women", around[max(0, m.start() - 60):m.end() + 60]) and not re.search(r"outside|[$]\s*$", m[0] + (line[max(0, m.start() - 3):m.start()])):
            return n
    if m := re.search(r"(\d{1,2}(?:\.\d)?)% (?:were|are|was) (?:U\.S\.|US)[- ]based", around):
        return round(people * float(m[1]) / 100)
    if m := re.search(rf"{NUM} (?:employees |people |associates )?(?:located |based )?in North America", around):
        if .01 * people < value(m[1]) <= people:
            return value(m[1])                                   # a little high: it includes Canada
    for pat, flip in ((r"(\d{1,2}(?:\.\d)?)% (?:of (?:our|these|whom|the|its) ?)?(?:[\w-]+ ){0,5}?(?:in|within) the (?:United States|U\.S\.)", False), (r"(\d{1,2}(?:\.\d)?)% (?:of (?:our|these|whom|the|its) ?)?(?:[\w-]+ ){0,5}?outside (?:of )?the (?:United States|U\.S\.)", True)):
        if m := re.search(pat, around):
            if not re.search(r"union|bargaining|women|female|divers|minorit|turnover|voluntary", m[0]):
                return round(people * (100 - float(m[1]) if flip else float(m[1])) / 100)
    return None


def refresh(most=60):
    """Read the newest annual report of companies whose headcount is missing or over a year old, a few at a time."""
    if not config.load()["contact_email"]:
        return 0
    done = 0
    for r in db.q("SELECT c.cik FROM company c LEFT JOIN staff s ON s.cik=c.cik WHERE c.ticker<>'' AND c.loaded IS NOT NULL AND EXISTS(SELECT 1 FROM fact f WHERE f.cik=c.cik AND f.form='10-K') "
                  "AND (s.cik IS NULL OR s.filed<date('now','-370 days') AND EXISTS(SELECT 1 FROM fact f WHERE f.cik=c.cik AND f.form='10-K' AND f.filed>s.filed)) LIMIT ?", most):
        try:
            fetch(r["cik"])
            done += 1
        except (net.SourceError, KeyError, TypeError, ValueError):
            continue
    return done


def fetch(cik):
    """Read the newest annual report once and keep its headcount. Returns the number of people or None."""
    rep = next((x for x in sec.recent_reports(cik, sec.profile(cik)["filings"]) if x["form"] == "10-K"), None)
    if not rep:
        return None
    old = db.one("SELECT people,accn FROM staff WHERE cik=?", cik)
    if old and old["accn"] == rep["accn"]:
        return old["people"]
    b = net.fetch("SEC filings", sec.archive(cik, rep["accn"], rep["doc"]), as_json=False, ttl=60, timeout=60, keep=False)
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", b or "")))
    got = read(text)
    db.run("INSERT OR REPLACE INTO staff VALUES(?,?,?,?,?,?)", cik, got and got[0], got and at_home(got[1], got[0], text), got and got[1], rep["accn"], rep["date"])
    return got and got[0]
