"""What people are posting: the tone of public posts about a company, sector or technology.

Reads only networks that allow automated reading: Bluesky, Mastodon and Hacker News. X is read through its paid official API if
the user adds a key. LinkedIn forbids automated reading, so its posts count only when the user saves them and adds the file.
Names of the people posting are never stored."""
import datetime as dt, html, math, re, time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote
from . import config, db, net

LIMIT = 48          # posts judged for one report
ENOUGH = 20         # fewer opinions than this and nothing but the number is shown
DAYS = 7
SPAM = re.compile(r"\b(?:back in stock|in stock at|usually gone|sold out at|\d+% off|promo code|use code|coupon|giveaway|sign up now|link in bio|nowplaying|we.re hiring|apply now|price target|buy now|affiliate|#ad|#?now ?streaming|watch ?list|ending explained|new on netflix|invite link|(?:is|are) hiring|this week on|out now on|listen now|we may earn|shariah screening|gift card offer|offer is live|claim (?:yours|your)|(?:while|as long as) (?:supplies|stocks?) lasts?|don.t miss out|limited[- ]time|lookbook|share your result|try it here|perfect for gifting)\b", re.I)


def plain(x):
    x = re.sub(r"(?i)<br\s*/?>|</p>", " ", x or "")
    x = html.unescape(re.sub(r"<[^>]+>", "", x))
    return " ".join(x.split())


# Company names that are also ordinary words. BRANDS are known well enough that a capital letter settles it.
BRANDS = set("adobe amazon apple chevron dell ford google honda intel meta oracle shell starbucks target visa".split())
SHARED = set("""affirm alarm assurant ball baxter bill booking brunswick burlington cabot carlisle carnival caterpillar celanese chase coherent cooper corning
costar crown cummins dana delta discover dover equitable flex fluor fortis fox grab intuit kraft lear lineage lithia lucid lumen mosaic newmarket noble organon polaris
progressive prudential radian reliance rocket roper ross royal snap snowflake southern southwest spire tapestry teads tenable toast travelers unity viking wise woodward workday zebra""".split())
HOPELESS = set("""aes american arm ati best block compass constellation diamond first gap general global icon key live match monday national news nice nu on people post public
republic restaurant rum sea sherwin service square trip united us waste""".split())      # posts naming these are read only by stock tag, such as $GAP
SENSE = {"visa": re.compile(r"\bvisas\b|\bvisa[- ](?:waiver|free|applica\w*|holder|requirement|refus\w*|sponsor\w*|rules?|process\w*|status|interview|fees?|run|on arrival|overstay|level|settlement)|\b(?:work|worker|tourist|student|entry|travel|entrepreneur|spouse|transit|schengen|h-?1b|h-?2a|\w+ese|\w+ish|japan|uk|us|a|the|my|your|his|her|their|without|get|need|no) visa\b", re.I),
         "ford": re.compile(r"\b(?:doug|john|henry|harrison|tom|betty|gerald|rob|glenn|and) ford\b|\bford (?:field|madox|foundation)\b", re.I),
         "uber": re.compile(r"\buber-\w|\buber (?:cool|rich|cute|cynical|smart|wealthy|nerd\w*|fan)\b", re.I),
         "chipotle": re.compile(r"\ba chipotle\b|(?i:\bchipotle[- ](?:pepper|powder|bacon|salsa|mayo|aioli|cheddar|sauce|chicken|peach|bbq|lime|honey|crema|ranch|onion|chickpea|chili|chile|adobo|paste|cream|butter|black|sweet|spice|seasoning|in adobo)|\b(?:bbq|smoky|smoked|honey|lime|with|paprika|sweet potatoes,) chipotle\b)"),
         "marriott": re.compile(r"\b(?:steve|stevie) marriott\b", re.I),
         "mattel": re.compile(r"\btrixie\b", re.I),
         "lowe's": re.compile(r"\b(?:derek|rob|nick|zane|chris) lowe\b", re.I),
         "stock market": re.compile(r"\b(?:shariah|halal|course|webinar)\b|shares? (?:crash|slide|jump|surge|plunge)", re.I),
         "the economy": re.compile(r"\b(?:space|attention|creator|gig|token) economy\b", re.I),
         "nuclear power": re.compile(r"\b(?:a|an|another|other|global|rival|major|any|only|every|as|actual|armed|declared) nuclear power\b(?! (?:plant|station|reactor|unit|facilit|project|program|compan|industr|generat|sector|expan|boom|advocate|fan|is))|\bnuclear powers\b", re.I)}


def wrong_sense(text, w):
    """True when the name plainly means something else here."""
    k = w.lower()
    if k in SENSE and SENSE[k].search(text):
        return True
    if k not in SHARED:
        return False
    for m in re.finditer(r"(?<!\w)" + re.escape(w) + r"(?!\w)", text):
        before = (text[:m.start()].split() or [""])[-1] if text[:m.start()][-1:].isspace() else ""
        after = (re.match(r",?\s*([\w'&.-]+)", text[m.end():]) or [""] * 2)[1]
        start = not before or before[-1] in ".!?:"
        name = lambda x: x[:1].isupper() and x.lower() not in NOT_NAMES
        own = after.lower().strip(".,") in FIRM
        if own or not (name(after) or (name(before) and not start)):
            return False                  # at least one plain use of the name
    return True


NOT_NAMES = set("i the a an and or but is was will has why how what when who as if in on at to for from with of by my our your this that today yesterday new just not".split())
FIRM = set("air airline airlines inc corp company co stock shares ceo cfo employees staff passenger passengers customer customers flight flights store stores app says said motors group united".split())


def around(text, words, size=420):
    """The part of a long post near where it names the subject, or None if it never does."""
    at = []
    for w in words:
        strict = w[:1].isupper() and w.lower() in BRANDS | SHARED         # "target" the verb is not Target the shop
        if m := re.search(r"(?<![A-Za-z0-9$])" + re.escape(w) + r"(?![A-Za-z0-9])", text, 0 if strict else re.I):
            at.append(m.start())
    if not at:
        return None
    a = max(0, min(at) - size // 2) if len(text) > size else 0
    return text[a:a + size]


def english(t):
    w = re.findall(r"[a-z']+", t.lower())
    hits = [x for x in w if x in ENGLISH]
    if len(w) >= 9 and not any(x in ENGLISH and x not in SHARED_WORDS for x in w):
        return False                              # "a", "in" and "no" are Italian and Spanish words too
    return len(set(hits)) >= (1 if len(w) < 9 else 2) and len(hits) >= .1 * len(w)


SHARED_WORDS = set("a i in no me on as do is he we so or be at by has had".split())
ENGLISH = set("the and is are was were to of in for it this that on with not you i my we they he she have has had be been do does did but or as at from by so just can will would if what how who when there their your out up about more no get got like good love bad".split())


def clean(posts, words):
    """Drop repeats, adverts, tag lists, other languages and posts that never name the subject; at most two per person."""
    out, seen, per = [], set(), {}
    for p in posts:
        t = plain(p["text"])
        bare = " ".join(re.sub(r"https?://\s*\S+|\S+\.(?:com|org|net|co)/\S*|[#@]\s?\S+", " ", t).split())
        body = t if p.get("own") else around(t, words)
        key = re.sub(r"[^a-z]", "", bare.lower())[:80]
        if not body or not p.get("own") and not any(re.search(r"(?<!\w)" + re.escape(w) + r"(?!\w)", body, re.I) and not wrong_sense(body, w) for w in words) or len(bare.split()) < 5 or len(re.findall(r"#", t)) > 6 or SPAM.search(t) or key in seen:
            continue
        if sum(c.isascii() for c in bare) < .85 * len(bare) or not english(bare):
            continue
        who = (p["source"], p.get("who") or key)
        if per.get(who, 0) >= 2:
            continue
        seen.add(key)
        per[who] = per.get(who, 0) + 1
        out.append({"source": p["source"], "text": body, "date": p["date"], "url": p.get("url", "")})
    return out


# ---------- where posts come from ----------
def bluesky(q, days=DAYS):
    """The same number of posts from each day, so one busy hour does not stand for the week."""
    def one(n):
        a, b = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=x) for x in (n + 1, n))
        f = "%Y-%m-%dT%H:%M:%SZ"
        return net.fetch("Bluesky", f"https://api.bsky.app/xrpc/app.bsky.feed.searchPosts?q={quote(chr(34) + q + chr(34))}&limit=40&sort=top&lang=en&since={a.strftime(f)}&until={b.strftime(f)}", keep=False)["posts"]
    with ThreadPoolExecutor(3) as ex:
        days = list(ex.map(one, range(days)))
    return [{"source": "Bluesky", "text": p["record"].get("text", ""), "who": p["author"]["did"], "date": p["record"].get("createdAt", "")[:10],
             "url": f"https://bsky.app/profile/{p['author']['did']}/post/{p['uri'].rsplit('/', 1)[-1]}"} for d in days for p in d]


def mastodon(q):
    tag = re.sub(r"[^A-Za-z0-9]", "", q)
    j = net.fetch("Mastodon", f"https://mastodon.social/api/v1/timelines/tag/{quote(tag)}?limit=40", keep=False)
    old = (dt.date.today() - dt.timedelta(days=30)).isoformat()
    return [{"source": "Mastodon", "text": re.sub(r"#\s?" + re.escape(tag) + r"\b", q, plain(p["content"]), flags=re.I), "who": p["account"]["id"], "date": p["created_at"][:10], "url": p["url"] or ""}
            for p in j if p.get("language") in ("en", None) and p["created_at"][:10] >= old]


def hacker_news(q):
    since = int(time.time() // 86400 * 86400) - 30 * 86400
    j = net.fetch("Hacker News", f"https://hn.algolia.com/api/v1/search_by_date?query={quote(chr(34) + q + chr(34))}&tags=comment&hitsPerPage=60&advancedSyntax=true&numericFilters=created_at_i>{since}", keep=False)
    return [{"source": "Hacker News", "text": h.get("comment_text") or "", "who": h["author"], "date": h["created_at"][:10], "url": f"https://news.ycombinator.com/item?id={h['objectID']}"} for h in j["hits"]]


def x_posts(q):
    """Optional extra, off unless the user enters their own key: X's official API. X charges the user for each post, so results are reused for a day."""
    c = config.load()
    if not c["x_key"]:
        return []
    n = max(10, min(100, c["x_posts"]))
    j = net.fetch("X", f"https://api.x.com/2/tweets/search/recent?query={quote(chr(34) + q + chr(34) + ' lang:en -is:retweet -is:reply')}&max_results={n}&tweet.fields=created_at", ttl=86400, tries=1, bearer=c["x_key"])
    db.run("DELETE FROM raw WHERE host='api.x.com' AND fetched<?", time.time() - 2 * 86400)
    return [{"source": "X", "text": p["text"], "who": p["id"], "date": p.get("created_at", "")[:10], "url": f"https://x.com/i/status/{p['id']}"} for p in j.get("data", [])]


def saved(topic):
    """Posts the user saved from LinkedIn, X or elsewhere and added under Your files."""
    return [{"source": "Your saved posts", "text": r["body"], "date": r["added"][:10], "own": True} for r in db.q("SELECT p.body,d.added FROM doc_passage p JOIN doc d ON d.id=p.doc WHERE d.kind='posts' AND d.topic=? ORDER BY p.doc DESC,p.n LIMIT 200", topic)]


# What people call a company when its registered name is not what they write.
CALLED = {k: v.split("|") for k, v in (x.split("=") for x in """AMZN=Amazon;GOOGL=Google;GOOG=Google;COST=Costco;DIS=Disney;F=Ford;AMD=AMD;SPOT=Spotify;IBM=IBM;TM=Toyota;HMC=Honda;XOM=Exxon;VZ=Verizon;MCD=McDonald's|McDonalds
LOW=Lowe's|Lowes;TJX=TJ Maxx;C=Citibank|Citigroup;JPM=JPMorgan|Chase Bank;BAC=Bank of America;COF=Capital One;GE=GE Aerospace;UPS=UPS;DAL=Delta Airlines|Delta Air Lines;SMCI=Supermicro;MU=Micron;TSM=TSMC
TMUS=T-Mobile;T=AT&T;PG=Procter & Gamble;KO=Coca-Cola|Coca Cola;BMY=Bristol Myers;MRNA=Moderna;HPQ=HP laptop|HP printer;MMM=3M;WBD=Warner Bros;RCL=Royal Caribbean;CMG=Chipotle;KSS=Kohl's|Kohls;SCHW=Charles Schwab
XYZ=Cash App|Square Inc;BBY=Best Buy;HSY=Hershey's|Hershey;GAP=Old Navy|Gap Inc;GIS=General Mills;ROST=Ross Stores;STLA=Stellantis;BA=Boeing;MAR=Marriott;HLT=Hilton;KHC=Kraft Heinz;NVO=Novo Nordisk;BUD=Anheuser-Busch|Budweiser
WM=Waste Management;LVS=Las Vegas Sands;RIVN=Rivian;LCID=Lucid Motors;PCG=PG&E;LUV=Southwest Airlines;ALK=Alaska Airlines;PHG=Philips;SHW=Sherwin-Williams|Sherwin Williams;DPZ=Domino's|Dominos Pizza;WEN=Wendy's|Wendys
BIRK=Birkenstock;LULU=Lululemon;SONY=Sony;TAK=Takeda;MELI=Mercado Libre;LYV=Ticketmaster|Live Nation;EL=Estee Lauder|Estée Lauder;MO=Altria;PM=Philip Morris;GT=Goodyear;TSCO=Tractor Supply;CHTR=Spectrum internet;CMCSA=Comcast|Xfinity
CRM=Salesforce;NOW=ServiceNow;BRK-B=Berkshire Hathaway;UNH=UnitedHealthcare|UnitedHealth;YUM=Taco Bell|KFC;QSR=Burger King|Tim Hortons;MDLZ=Oreo|Mondelez;ACI=Albertsons|Safeway;NWL=Newell Brands;SNAP=Snapchat;MTCH=Tinder;PINS=Pinterest
CZR=Caesars;MGM=MGM Resorts;UAL=United Airlines;AAL=American Airlines;JBLU=JetBlue;HD=Home Depot;TGT=Target;SBUX=Starbucks;RDDT=Reddit;EA=Electronic Arts|EA Sports;TTWO=Rockstar Games|Take-Two;RBLX=Roblox""".replace("\n", ";").split(";"))}


PARTLY = set("HPQ CHTR XYZ GAP LYV YUM QSR TTWO ROST".split())      # searched by a product or brand, which is not the company's own name


def _names(t):
    """What to search for: the name people use, or the stock tag when the name is too ordinary a word."""
    if t.kind != "company":
        from .sources import _phrase
        return [_phrase(t)] if t.kind == "sector" else t.terms[:2]
    if t.ticker in CALLED:
        return CALLED[t.ticker]
    if m := re.fullmatch(r"(\w+) com", t.short):          # JD.com, Trip.com
        return [m[1] + ".com"]
    n = re.sub(r"\s*\.com\b.*$", "", t.short, flags=re.I).strip(" &,.")
    n = re.sub(r"(?:\s+(?:[SN] [AV](?: [A-Z]+)*|A S|L ?P|SE|ASA|SPA|SAB DE CV|p l c|(?i:public|limited|aktiengesellschaft|lm telephone)))+$", "", n).strip(" &,.") or n
    cut = re.sub(r"\s+(?:stores|technology|technologies|motor|wholesale|communications|laboratories|pharmaceuticals?|international|brands|companies|incorporated|com|de|new|platforms|entertainment|systems|interactive|worldwide)$", "", n, flags=re.I).strip(" &,.")
    n = cut if cut.lower() not in HOPELESS and len(cut) > 2 else n
    if " " not in n and (n.lower() in HOPELESS or len(n) < 3):
        return ["$" + t.ticker]
    return [" ".join(w.capitalize() if w.isupper() and len(w) > 3 else w for w in n.split())]


def collect(names, topic=""):
    """(posts, sources that failed). One source failing never stops the rest."""
    jobs = [(f, n) for n in names for f in (bluesky, mastodon, hacker_news)] + [(x_posts, names[0])]
    got, bad = [], []
    def one(j):
        try:
            return j[0](j[1])
        except (net.SourceError, KeyError, TypeError, ValueError, AttributeError) as e:
            bad.append(j[0].__name__)
            if not isinstance(e, net.SourceError):
                net._note(j[0].__name__, f"unexpected format: {e}")
            return []
    with ThreadPoolExecutor(4) as ex:
        for r in ex.map(one, jobs):
            got += r
    return clean(saved(topic) + got, names), sorted(set(bad))


def pick(posts, limit=LIMIT):
    """Take turns between sources, and spread each source's share over its whole period."""
    by = {}
    for p in posts:
        by.setdefault(p["source"], []).append(p)
    for ps in by.values():
        ps.sort(key=lambda p: p["date"])
    out, left = [], limit
    for i, ps in enumerate(sorted(by.values(), key=len)):
        n = min(len(ps), left // (len(by) - i))
        out += [ps[int(k * len(ps) / n)] for k in range(n)]
        left -= n
    return out


# ---------- the overall picture ----------
def margin(pos, neg):
    """95% range for the share of opinions that are positive, in percent. It covers chance only, not who uses these sites."""
    n = pos + neg
    p, z = pos / n, 1.96
    mid, w = (p + z * z / (2 * n)) / (1 + z * z / n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return 100 * (mid - w), 100 * (mid + w)


def picture(posts, labels, bad=()):
    rows = [{**p, "tone": k} for p, k in zip(posts, labels)]
    on = [r for r in rows if r["tone"] in ("positive", "negative", "neutral")]
    pos, neg = (sum(r["tone"] == k for r in on) for k in ("positive", "negative"))
    out = {"need": ENOUGH, "read": len(rows), "about": len(on), "opinions": pos + neg, "positive": pos, "negative": neg, "neutral": len(on) - pos - neg, "failed": list(bad), "from": min((r["date"] for r in on), default=""), "to": max((r["date"] for r in on), default="")}
    src = {}
    for r in on:
        s = src.setdefault(r["source"], {"source": r["source"], "positive": 0, "negative": 0, "neutral": 0})
        s[r["tone"]] += 1
    out["sources"] = sorted(src.values(), key=lambda s: -sum(s[k] for k in ("positive", "negative", "neutral")))
    if pos + neg >= ENOUGH:
        lo, hi = margin(pos, neg)
        out.update(share=100 * pos / (pos + neg), low=lo, high=hi, tone="mostly positive" if lo > 50 else "mostly negative" if hi < 50 else "mixed")
    else:
        out["tone"] = "too few opinions to say"
    fit = lambda r: not CRUDE.search(r["text"])       # still counted, just not shown
    ex = lambda k: [{"text": r["text"][:220], "url": r["url"], "source": r["source"], "date": r["date"]} for r in sorted((r for r in on if r["tone"] == k and fit(r)), key=lambda r: r["date"], reverse=True)[:4]]
    out["examples"] = {"positive": ex("positive"), "negative": ex("negative")}
    return out


CRUDE = re.compile(r"\b(?:\w*fuck\w*|\w*shit\w*|bitch\w*|cunt\w*|dick|cock|porn\w*|sex\w*|nude\w*|naked|horny|slut\w*|whore\w*|rape\w*|nigg\w*|fag\w*|retard\w*|kill (?:your|him|her|them)\w*|affair with|['’]s affair|love affair|mistress|love child)\b|[🤤🍆🍑🔞💦]", re.I)

MARKET = (["US economy", "stock market"], "the US economy or stock market (good means the writer is hopeful about it, bad means worried)", "")


def mood(names, subject, topic, progress=lambda *_: None, found=None):
    """Collect, judge and sum up. Returns None when nothing was found or the AI is off."""
    from . import llm
    if not llm.available():
        return None
    posts, bad = found.result() if found else collect(names, topic)
    found_all, posts = posts, pick(posts)
    if not posts:
        return None
    labels = llm.tones(posts, subject, progress, subject == MARKET[1])
    n = sum(k in ("positive", "negative") for k in labels)
    if ENOUGH / 3 <= n < ENOUGH:             # within reach of enough opinions, so read a second batch
        used = {id(p) for p in posts}
        more = pick([p for p in found_all if id(p) not in used])
        labels, posts = labels + llm.tones(more, subject, progress, subject == MARKET[1]), posts + more
    out = picture(posts, labels, bad)
    before = db.one("SELECT date,amount FROM event WHERE topic=? AND source='mood' AND date<=? ORDER BY date DESC LIMIT 1", topic or "market", (dt.date.today() - dt.timedelta(days=6)).isoformat())
    if "share" in out:
        rest = [r["amount"] for r in db.q("SELECT amount,max(date) FROM event WHERE source='mood' AND topic<>? GROUP BY topic", topic or "market")]
        if len(rest) >= 5:
            out["others"] = {"count": len(rest), "share": sorted(rest)[len(rest) // 2]}
        if before:
            out["earlier"] = {"date": before["date"], "share": before["amount"]}
        day = dt.date.today().isoformat()
        db.run("INSERT OR REPLACE INTO event(id,source,channel,kind,date,period,subject,amount,unit,title,topic,fetched) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", f"mood|{topic or 'market'}|{day}", "mood", "Public mood", "signal", day, f"{out['from']} to {out['to']}", subject, out["share"], "% positive", "Tone of public posts", topic or "market", time.time())
    return out


def describe(t):
    if t.kind == "company":
        short = t.short.title() if t.short.isupper() else t.short
        short = CALLED[t.ticker][0] if t.ticker in CALLED and t.ticker not in PARTLY else short
        return f"{short}, the company ({t.name}, stock ticker {t.ticker}, {(t.sector or 'business').lower()})"
    return f"{_names(t)[0]}, as an industry" if t.kind == "sector" else f"{t.name}, the technology"
