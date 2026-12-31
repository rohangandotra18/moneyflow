"""Finds the passages of a company's own reports that bear on a question. Runs on this computer."""
import array, html, math, re
from . import config, db, llm, net, sec


RULES = 27
CAPTION = re.compile(r"\b(?:\$|dollars?|amounts?|figures?|shares?|euros?|€|U\.S\. ?\$)?[ ,]*in (thousand|million|billion)s\b|\b(thousand|million|billion)s of (?:U\.S\. )?(?:dollars|euros)|\((thousand|million|billion)s\b", re.I)
UNSCALED = re.compile(r"\b(?:per \w+|percent\w*|ratios?|rates?|margins?|number of|employees|headcount|stores|warehouses|days|multiple|average (?:price|ticket|daily rate)|revpar|in units)\b", re.I)
FIGURE = re.compile(r"^[$€£(]*\s*[(-]?\d[\d,]*(?:\.\d+)?\s*\)?\s*(?:%|pts|bps|x)?\)?$")
PERIOD = re.compile(r"\b(?:months?|weeks?|years?|quarters?|periods?)\b.*\bended\b|^(?:as (?:of|at) )?(?:january|february|march|april|may|june|july|august|september|october|november|december) \d\d?,?(?: (?:19|20)\d\d)?$", re.I)
WHEN = re.compile(r"^(?:fiscal |fy ?|q[1-4] )?(?:19|20)\d\d(?: ?\(?\w{1,2}\)?)?$", re.I)


UNSEEN = re.compile("[\u200b\u200c\u200d\u2060\ufeff\u00ad]")                   # characters that show nothing: a cell with only these is empty
SPACE = r"(?:<[^>]+>|\s|&#160;|&nbsp;|&#xa0;|\xa0)*"
TAGGED = re.compile(r"(?is)(\$" + SPACE + r")(<ix:nonfraction\b[^>]*>)([\d.,]+)(</ix:nonfraction>)(?=" + SPACE + r"([a-z]*))")


def _strip(x):
    return re.sub(r"\s+", " ", UNSEEN.sub("", html.unescape(re.sub(r"<[^>]+>", " ", x))).replace("\xa0", " ")).strip()


def _scaled(m):
    """The filing's own mark-up says "$ 1,180" is in millions."""
    size = re.search(r"\bscale=[\"'](\d+)", m[2])
    unit = {"3": "thousand", "6": "million", "9": "billion"}.get(size[1]) if size else None
    return m[0] if not unit or re.match(r"thousand|million|billion|trillion", m[5], re.I) else f"{m[1]}{m[2]}{m[3]} {unit}{m[4]}"


def _cells(tr, held):
    """A row's cells as [text, first column, last column], with lone $, % and brackets put back beside their number. held: columns still covered by a cell from a row above."""
    out, col = [], 0
    tr = re.sub(r"(?i)<(t[dh])\b([^>]*)/>", r"<\1\2></\1>", tr)            # an empty cell written in short still takes its place
    for m in re.finditer(r"(?is)<t[dh]\b([^>]*)>(.*?)</t[dh]>", tr):
        while held.get(col, 0) > 0:
            col += 1
        n = lambda k: min(60, int((re.search(k + r"\s*=\s*[\"']?(\d+)", m[1], re.I) or [0, 1])[1]) or 1)
        a, z, c = col, col + n("colspan") - 1, _strip(m[2])
        if (down := n("rowspan")) > 1:
            held.update({k: down for k in range(a, z + 1)})
        col = z + 1
        if not c:
            continue
        if out and out[-1][0] in ("$", "€", "£", "(", "$ (", "€ ("):
            out[-1] = [out[-1][0].replace(" ", "") + c, out[-1][1], z]
        elif out and re.fullmatch(r"\)?\s*(?:%|pts|bps)\s*\)?|\)", c) and re.search(r"\d", out[-1][0]):
            out[-1] = [out[-1][0] + c.replace(" ", ""), out[-1][1], z]
        else:
            out.append([c, a, z])
    for k in held:
        held[k] -= 1
    return [[re.sub(r"%\s*%+", "%", re.sub(r"(?<=[$€£(]) (?=[\d(])|(?<=\d) (?=[)%])", "", c)), a, z] for c, a, z in out]


USD = re.compile(r'(?i)<ix:nonfraction\b(?=[^>]*unitref="[^"]*(?:usd|eur|gbp|cad|jpy|chf|cny|dkk)[^"]*")[^>]*\bscale="(-?\d+)"')
SIZES = {"3": "thousand", "6": "million", "9": "billion"}


def _tagged_unit(x, least):
    """The unit the filing itself tags its money figures with, if nearly all agree."""
    got = [s for s in USD.findall(x) if s in SIZES]
    top = max(set(got), key=got.count) if got else None
    return SIZES[top] if top and len(got) >= least and got.count(top) >= .8 * len(got) else ""


def _table(t, before, usual, told=False):
    """A table as lines that each make sense alone: the row's name, then every figure with its column and unit. A figure's column is found by its place in the grid."""
    held = {}
    rows = [r for r in (_cells(x, held) for x in re.findall(r"(?is)<tr\b.*?</tr>", t)) if r]
    if sum(bool(FIGURE.match(c)) and not WHEN.match(c) for r in rows for c, _, _ in r) < 2:
        return "\n".join(" ".join(c for c, _, _ in r) for r in rows)                 # only used for layout
    holds = lambda r: any(FIGURE.match(c) and not WHEN.match(c) for c, _, _ in r)
    top = " ".join(c for r in rows[:5] for i, (c, _, _) in enumerate(r) if i or not holds(r))              # "Gold ounces (in thousands)" speaks for its own row only
    exact = {}
    for a, v in re.findall(r"(?is)<ix:nonfraction\b([^>]*)>\s*([\d,.]+)\s*</ix:nonfraction>", t):                 # the filing's own word on the size of each figure
        if s := re.search(r'(?i)\bscale="(-?\d+)"', a):
            exact.setdefault(v, set()).add({"0": "", **SIZES}.get(s[1], "?"))
    exact = {v: next(iter(u)) for v, u in exact.items() if len(u) == 1 and "?" not in u and len(v) > 2}
    m = CAPTION.search(top)
    tagged = "" if m else _tagged_unit(t, 3)                                           # the filing's own tags beat words that stand near the table
    m = m or (None if tagged else CAPTION.search(before[-160:]))
    bare = next((b for r in rows[:4] for c, _, _ in r if (b := re.fullmatch(r"\(?(?:in )?(thousand|million|billion)s(?:,? except .*)?\)?", c, re.I) or re.search(r"[a-z] (Thousand|Million|Billion)s$", c))), None)          # a cell that says only "Millions", or "Freight revenues Millions"
    unit = (m[1] or m[2] or m[3]).lower() if m else tagged or bare[1].lower() if tagged or bare else usual if re.search(r"[$€]", " ".join(c for r in rows for c, _, _ in r)) else ""
    if not m and not tagged and not bare and any(re.search(r"\bper (?!cent)\w+", r[0][0], re.I) and r[0][1] == 0 and not holds(r) for r in rows[:4]):          # "Average revenue per car" over the names: plain dollars
        unit = ""
    awards = bool(not m and re.search(r"\b(?:RSUs?|PSUs?|stock (?:options?|units?|awards?)|exercise price|grant.date|vested)\b", top + " " + " ".join(r[0][0] for r in rows), re.I))
    part = bool(m and re.search(r"except", top + before[-160:], re.I))
    out, heads, about, fresh, span = [], [], [], True, ""
    whole, below = unit, ""
    shares = []                                                                                                  # columns that hold percentages: the sign is often only on the first row
    for r in rows:
        if not out and not heads and r[0][1] > 0 and not any(re.search(r"[$€£%,.]", c) for c, _, _ in r) and any(re.search(r"[A-Za-z]{3}", c) for c, _, _ in r):       # columns named by number, such as aircraft models: "737, 767, Total"
            heads, fresh = [r], True
            continue
        if not any(FIGURE.match(c) and not WHEN.match(c) for c, _, _ in r):               # a heading: years, dates or names of columns
            if len(r) > 1:
                r = [x for x in r if not (CAPTION.search(x[0]) and re.fullmatch(r"\(.*\)", x[0]))]
            if not r:
                continue
            if PERIOD.search(r[0][0]) and len(r[0][0]) < 70 and (len(r) == 1 or r[0][1] == 0 and all(WHEN.match(c) for c, _, _ in r[1:])):       # "Three Months Ended September 30," over or beside the years
                span = r[0][0].rstrip(",: ")
                if len(r) == 1:
                    continue
                r = r[1:]
            if len(r) == 1 and WHEN.match(r[0][0]):                  # one year over everything below it
                span = r[0][0]
                continue
            if len(r) == 1:
                if new := re.search(r"\bin (thousand|million|billion)s\b", r[0][0], re.I):                     # "Revenue (in millions):" holds until the next heading
                    unit = new[1].lower()
                    if re.fullmatch(r"\(.*\)", r[0][0]) and not any(" | " in y for y in out):
                        whole = unit
                elif r[0][0].endswith(":") or any(CAPTION.search(c) for h in heads for c, _, _ in h) or "unless otherwise" in top:
                    unit = whole
                below = r[0][0] if UNSCALED.search(r[0][0]) and r[0][0].endswith(":") else ""
                (about if not out else out).append(r[0][0] if not out else "| " + r[0][0].rstrip(":") + ":")
                continue
            if r[0][1] == 0 and not WHEN.match(r[0][0]) and not PERIOD.search(r[0][0]):          # the title of the table, or of this part of it, stands over the names: "Sam's Club net sales by category"
                part_of = re.sub(r"\([^()]*\bin (?:thousand|million|billion)s[^()]*\)", "", r[0][0]).strip()
                if len(part_of) > 3 and out:
                    out.append("| " + part_of.rstrip(":") + ":")
                elif len(part_of) > 3:
                    about.append(part_of)
            heads = (heads if fresh else []) + [r]
            fresh = True
            continue
        fresh = False
        name = r[0][0] if not FIGURE.match(r[0][0]) or WHEN.match(r[0][0]) else ""
        own = re.search(r"\bin (thousand|million|billion)s\b", name, re.I)
        short = re.search(r"\([$€]\s?([BMK])\)|\((?:in )?(000)['’]?s\)", name)                                    # "Revenue ($B)"
        index = any(re.fullmatch(r"\$?100(?:\.0+)?", c) for c, _, _ in r) and re.search(r"index|s&p|dow|nasdaq|peer|inc\b|corp|company", name, re.I)          # growth of $100, not millions
        cells = []
        for v, a, z in r[1:] if name else r:
            h = []
            for row in heads[-3:]:
                over = [(min(z, y) - max(a, x), c) for c, x, y in row if x <= z and y >= a]
                if over and (c := max(over)[1].rstrip(",: ")) not in h and len(c) < 80:
                    h.append(c)
            h = ", ".join(h)
            if span and (WHEN.match(h) or not re.search(r"\b(?:19|20)\d\d\b", h)) and not (WHEN.match(h) and re.search(r"\b(?:19|20)\d\d\b", span)):
                h = f"{span}, {h}".rstrip(", ")
            if "%" in v:
                shares.append((a, z))
            elif re.match(r"[$€]", v):
                shares = [s for s in shares if s[0] > z or s[1] < a]
            elif re.fullmatch(r"\(?-?\d{1,3}(?:\.\d+)?\)?", v) and re.search(r"change|percent|variance|growth|currency|better", h, re.I) and any(s[0] <= z and s[1] >= a for s in shares):
                v = v[:-1] + "%)" if v.endswith(")") else v + "%"
            use = own[1].lower() if own else {"B": "billion", "M": "million", "K": "thousand", "000": "thousand"}[short[1] or short[2]] if short else unit or (usual if told and re.search(r"\b(?:expenses?|sales|revenues?|income|costs?|profit|earnings)\b", name, re.I) else "")
            if use and awards and not own and not short and not re.match(r"[$€]", v) or use and not m and re.search(r"\bprices?\b|\bweighted.average\b|\bfair value per\b|\(thous|\bnumber\b", name + " " + h, re.I):          # numbers of shares, and what one costs
                use = own[1].lower() if own else ""
            digits = v.strip("$€£() ")
            sure = digits in exact
            if sure:
                use = exact[digits]
            elif below and not own:
                use = ""
            if use and not index and not WHEN.match(v) and re.search(r"\d", v) and ("%" not in v or re.match(r"[$€]\d[\d,.]* [A-Z]", v)) and "%" not in h and (sure or not UNSCALED.search(re.sub(r"\(in (?!units)\w+\)", "", name) + " " + h)):
                if re.match(r"[$€]\d[\d,]*(?:\.\d+)? [A-Z]", v):                         # "$7,961 Up 7%"
                    v = re.sub(r"^(\S+)", rf"\1 {use}", v)
                elif FIGURE.match(v) and not re.search(r"(?:pts|bps|x)$", v) and not (part and "." in v and not own and not short):
                    v += " " + use
            cells.append((h + ": " if h else "") + v)
        out.append("| " + " | ".join([name or "Total"] + cells))
    before = before.replace("\x1e", " ").removeprefix("TABLE ")                      # the line above may be the heading of another table
    return "TABLE " + re.sub(r"\s+", " ", before[-220:]).strip() + "\x1e" + re.sub(r"\s+", " ", " ".join(about))[:260] + "\n" + "\n".join(x for x in out if x) + "\nEND"


def clean(x):
    x = re.sub(r"(?is)<(script|style|ix:header)\b.*?</\1>", " ", x)
    said = [(m[1] or m[2] or m[3]).lower() for m in CAPTION.finditer(re.sub(r"<[^>]+>", " ", x))]
    usual = max(set(said), key=said.count) if said else ""
    usual = usual if said and said.count(usual) >= .8 * len(said) else ""       # the unit of tables that do not name one
    told = re.search(r"\ball (?:dollar )?amounts (?:in [\w ,.&-]{3,80} )?(?:are )?(?:presented |stated |expressed |reported |shown )?in (thousand|million|billion)s\b", re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", x)), re.I)
    real = _tagged_unit(x, 50)
    told = told if not real or told and told[1].lower() == real else None              # "all amounts are reported in thousands" may be a note under one table
    usual = real or (told[1].lower() if told else usual)
    out, at = [], 0
    for m in re.finditer(r"(?is)<table\b.*?</table>", x):
        out.append(_plain(x[at:m.start()]))
        last = next((l for l in reversed(" \n".join(out[-3:]).split("\n")) if len(l.strip()) > 12 and not re.match(r"\s*(?:\||END$|Table of Contents)", l)), "")
        out.append(_table(m[0], last, usual, bool(told)))
        at = m.end()
    out.append(_plain(x[at:]))
    return re.sub(r"\n\s*\n+", "\n", "\n".join(out)).strip()


def _plain(x):
    x = TAGGED.sub(_scaled, x)
    x = re.sub(r"(?i)</(p|div|tr|h\d|li|table)>|<br[^>]*>", "\n", x)
    x = UNSEEN.sub("", html.unescape(re.sub(r"<[^>]+>", " ", x))).replace("\xa0", " ")
    return re.sub(r"\n\s*\n+", "\n", re.sub(r"[ \t]+", " ", x)).strip()


def split(text, size=1100):
    """Pieces of roughly equal size that break between lines and keep a little overlap. A table that is cut keeps its heading on every piece."""
    out, cur, head = [], "", ""
    for line in text.split("\n"):
        line = line.strip()
        if line == "END" and head:
            head = ""
            continue
        if line.startswith("TABLE "):
            said, _, title = line[6:].partition("\x1e")
            head = f"{said} {title}".strip() or "Table"
            line = title.strip() if said and said[-80:] in cur[-400:] else head         # the line before the table is already there: add only the table's own title
        if len(line) < 3:
            continue
        for part in ([line] if len(line) <= size else re.findall(rf".{{1,{size}}}(?:\s|$)", line)):
            if len(cur) + len(part) > size and cur:
                out.append(cur)
                cur = head if head and part.startswith("|") else cur[-150:].split(" ", 1)[-1] if len(cur) > 150 and "\n|" not in cur[-150:] else ""
            cur = (cur + "\n" + part).strip()
    return out + ([cur] if len(cur) > (80 if out else 15) else [])


def build(cik, progress=lambda *_: None):
    """Index the newest yearly and quarterly report. Each report is read once."""
    if not config.load()["contact_email"]:
        return 0
    rep = sec.recent_reports(cik, sec.profile(cik)["filings"])
    if db.get_state("passage_rules", 0)[1] != RULES:         # read by an older version, which lost the headings of tables
        db.run("DELETE FROM passage")
        db.keep_state("passage_rules", RULES)
    want = [f for f in (next((f for f in rep if f["form"] in ("10-K", "20-F", "40-F")), None), next((f for f in rep if f["form"] == "10-Q"), None)) if f]
    keep = {f["accn"] for f in want}
    for r in db.q("SELECT DISTINCT accn FROM passage WHERE cik=?", cik):
        if r["accn"] not in keep:
            db.run("DELETE FROM passage WHERE cik=? AND accn=?", cik, r["accn"])
    n = 0
    for f in want:
        if db.one("SELECT 1 FROM passage WHERE cik=? AND accn=? LIMIT 1", cik, f["accn"]):
            continue
        url = sec.archive(cik, f["accn"], f["doc"])
        ps = split(clean(net.fetch("SEC filings", url, as_json=False, ttl=365 * 86400, timeout=60)))[:1500]
        ps = [p for p in ps if len(re.findall(r"incorporated (?:herein )?by reference to|\bfiled herewith\b", p, re.I)) < 2]          # lists of exhibits answer nothing
        vs = llm.embed(ps, progress) if llm.can_embed() else [None] * len(ps)
        db.many("INSERT OR REPLACE INTO passage VALUES(?,?,?,?,?,?,?,?)", [(cik, f["accn"], i, f["form"], f["date"], url, p, v and array.array("f", v).tobytes()) for i, (p, v) in enumerate(zip(ps, vs))])
        n += len(ps)
    return n


STOP = set("a an and are as at be by did do does for from has have how in is it its of on or that the their this to was were what when where which who why will with company companys much many any".split())


def _stem(w):
    for end, new, n in (("eries", "er", 8), ("ies", "y", 5), ("ied", "y", 5), ("ing", "", 7), ("ed", "", 6), ("s", "", 5), ("ery", "er", 7)):
        if w.endswith(end) and len(w) >= n:
            return w[:-len(end)] + new
    return w


def _words(t):
    return [_stem(w) for w in re.findall(r"[a-z0-9]+", re.sub(r"\bu\.\s?s\.?(?![a-z])", "us ", t.lower())) if w not in STOP and len(w) > 1]


# How people ask, and the words filings use for it
SAID = [(r"\boutside (?:of )?(?:the )?(?:us|u\.s\.?|usa|america|united states)(?!\w)|\babroad\b|\boverseas\b|\bforeign\b", "other countries international foreign non-u.s. geographic geographical region emea asia pacific"), (r"\bspen[dt]\b|\bcosts?\b|\bpa(?:y|id)\b", "expense expenses cost"),
        (r"\bowes?\b|\bdebts?\b|\bborrow", "liabilities debt obligations total"), (r"\bpeople\b|\bworkers?\b|\bstaff\b|\bemploy|\bworks? (?:at|for)\b", "employees employed full-time workforce associates members"), (r"\badvertis", "advertising expense demand creation promotion marketing"),
        (r"\bset aside\b|\breserved?\b", "accrual accrued reserve provision"), (r"\blos[et]\b|\blosing\b", "loss"), (r"\bsell\b|\bsold\b|\bmakes?\b|\bmade\b|\bearns?\b|\bget from\b", "revenue revenues sales"), (r"\bshops?\b", "stores"), (r"\bhotels?\b", "properties system"), (r"\brevenue per (?:available )?room\b", "revpar"), (r"\bcountr(?:y|ies)\b", "markets territories"), (r"\b(?:air)?planes?\b|\bjets?\b", "airplanes aircraft"),
        (r"\b(?:who|which|largest|biggest|main|top)\b.{0,30}\b(?:customers?|clients?|buyers?)\b", "customers accounted revenue largest"), (r"\bus(?:e|ed|es)\b", "consumed consumption"), (r"\bsalary\b", "salaried"), (r"\bowns?\b|\bstake\b", "interest ownership"), (r"\bunions?\b", "represented collective bargaining"), (r"\btax(?:es)?\b", "income taxes provision effective"), (r"\blawsuits?\b|\bsued\b", "litigation legal proceedings")]


def _asked(question):
    """The question's own words count in full, the filing's words for the same thing count half."""
    q = {w: 1.0 for w in _words(question)}
    for pat, more in SAID:
        if re.search(pat, question, re.I):
            for w in _words(more):
                q.setdefault(w, .5)
    return q


def focus(body, question, size=420):
    """The stretch of a passage that holds most of the question's words. From a table: its heading and the best rows."""
    if len(body) <= size:
        return body
    q = _asked(question)
    score = lambda t: sum(q[w] for w in set(_words(t)) & set(q)) + (.3 if re.search(r"\d", t) else 0)
    whole = re.search(r"\bhow (?:many|much)\b", question, re.I)
    each = score
    score = lambda t: each(t) + (.8 if whole and re.match(r"\| *(?:grand )?total\b", t, re.I) else 0)          # the total is the line that answers "how many are there"
    lines = body.split("\n")
    rows = [i for i, l in enumerate(lines) if l.startswith("|")]
    if rows and max(score(lines[i]) for i in rows) >= max([score(l) for l in lines if not l.startswith("|")] or [0]) - .5:
        top = max(rows, key=lambda i: score(lines[i]))
        head = next((lines[i] for i in range(top, -1, -1) if not lines[i].startswith("|")), "")[-200:]
        keep, left = {top}, size - len(lines[top])
        for i in sorted(rows, key=lambda i: (-score(lines[i]), abs(i - top))):
            if i not in keep and len(lines[i]) < left:
                keep.add(i)
                left -= len(lines[i])
        return "\n".join(([head] if head else []) + [lines[i][:size] for i in sorted(keep)])
    best = (-1, 0)
    for a in range(0, len(body) - size // 2, 70):
        w = _words(body[a:a + size])
        best = max(best, (sum(q[x] for x in set(w) & set(q)) + .05 * sum(x in q for x in w) + (.3 if re.search(r"\d", body[a:a + size]) else 0), -a))
    a = -best[1]
    starts = [m.end() for m in re.finditer(r"(?<!U\.S\.)(?<=[.;])\s+(?=[A-Z])|\n", body)]              # whole sentences where they fit, so no figure loses its beginning or end
    a = max([x for x in starts if a - 200 <= x <= a + 20] or ([0] if a <= 200 else [body.find(" ", a) + 1]))
    z = a + size
    z = min([x for x in starts + [len(body)] if a + size - 60 <= x <= a + size + 200] or [body.rfind(" ", a, z)])
    return body[a:z].strip()


def search(cik, question, k=5):
    rows = db.q("SELECT accn,n,form,date,url,body,vec FROM passage WHERE cik=?", cik)
    co = db.one("SELECT name FROM company WHERE cik=?", cik)
    best = rank(rows, question, k, co["name"] if co else "")
    if re.search(SAID[0][0], question, re.I):                    # sales by region: also the rest of a table that was cut in two
        at = {(r["accn"], r["n"]): r for r in rows}
        have = {(r["accn"], r["n"]) for r in best}
        for r in list(best):
            if re.search(r"(?m)^\| *(?:americas|north america|emea|europe)\b", r["body"], re.I):
                for n in (r["n"] - 1, r["n"] + 1):
                    near = at.get((r["accn"], n))
                    if near and (r["accn"], n) not in have and re.search(r"(?m)^\| *(?:americas|north america|emea|europe|asia|apac|apjc?|greater china|japan|latin america|rest of)\b", near["body"], re.I):
                        have.add((r["accn"], n))
                        best.append(near)
    if what := llm.asked_row(question):                          # rows named just for what was asked, wherever they are
        have = {(r["accn"], r["n"]) for r in best}
        more = [r for r in rows if (r["accn"], r["n"]) not in have and any(x.startswith("|") and llm.same_thing(x.strip("| ").split(" | ")[0], what) for x in r["body"].split("\n"))]
        best += sorted(more, key=lambda r: r["form"] == "10-Q")[:16]
    return [{x: r[x] for x in ("form", "date", "url", "body")} for r in best]


FLOW = re.compile(r"\bhow (?:much|many)\b.*\b(?:spen[dt]|makes?|made|earn(?:ed|s)?|pay|paid|sell|sold|get|deliver(?:ed|s)?|process(?:ed|es)?|produced?)\b", re.I)


def rank(rows, question, k, name=""):
    """Combine meaning (the small search model) and plain word matches, so either one can find the answer."""
    if not rows:
        return []
    q, N = _asked(question), len(rows)
    for w in set(_words(name)) & set(q):                      # a filing calls the company "we", so its name says little about where the answer is
        q[w] = .25
    bags = [_words(r["body"]) for r in rows]
    df = {w: sum(w in set(b) for b in bags) for w in q}
    avg = sum(map(len, bags)) / N or 1
    def bm(b):
        return sum(q[w] * math.log(1 + (N - df[w] + .5) / (df[w] + .5)) * (c := b.count(w)) * 2.2 / (c + 1.2 * (.25 + .75 * len(b) / avg)) for w in q if df[w])
    word = [bm(b) for b in bags]
    rank = {}
    def add(scores, weight=1):
        for pos, i in enumerate(sorted(range(N), key=lambda i: -scores[i])[:40]):
            if scores[i] > 0:
                rank[i] = rank.get(i, 0) + weight / (20 + pos)
    add(word)
    idf = {w: math.log(1 + (N - df[w] + .5) / (df[w] + .5)) for w in q if df[w]}
    all_of = sum(q[w] * idf[w] for w in idf if q[w] == 1) or 1
    share = re.search(r"\bwhat (?:share|percent|percentage|proportion|fraction)\b|\bhow much of\b[^?]*\b(?:sales|revenue|business|profit)", question, re.I)
    want = re.compile(r"\d ?%|percent" if share else r"[$€] ?\d|\d (?:thousand|million|billion)" if re.search(r"\bhow much\b", question, re.I) else r"\d")          # what an answer must hold
    m = re.search(r"\bhow many ([a-z][\w-]+)", question, re.I)
    count = None
    if m:                                                      # "9,805 properties" answers "how many hotels" better than any mention of hotels
        same = {m[1].lower()} | {w for pat, more in SAID if re.search(pat, m[1], re.I) for w in more.split()}
        count = re.compile(r"\d[\d,.]*(?: (?:million|billion))? (?:[\w-]+,? ){0,3}(?:" + "|".join(re.escape(re.sub(r"(?:ies|y|s)$", "", w)) for w in same if len(w) > 3) + r")\w*", re.I)
    def line(r):
        """How much of the question its best single row or sentence covers: a long passage may touch every word without answering."""
        best, title = 0, set()
        for x in re.split(r"(?<!U\.S\.)(?<=[.;])\s+(?=[A-Z])|\n", r["body"]):
            got = set(_words(x)) & set(idf)
            if not x.startswith("|"):
                title = got
            over = title - got if x.startswith("|") else set()                       # a row also says what its table's title says
            named = set(_words(re.sub(r"\([^()]*\)", "", x.strip("| ").split(" | ")[0]))) if x.startswith("|") else set()
            sure = .35 if named and named <= set(q) and got else 0                  # a row called just what was asked for: "Deliveries", "Customer transactions"
            if count and got and not x.startswith("|") and count.search(x):
                sure = .35
            if got:
                best = max(best, sure + (sum(q[w] * idf[w] for w in got) + .9 * sum(q[w] * idf[w] for w in over)) / all_of * (1 if want.search(x) else .6))
        return best
    add([line(r) for r in rows], 1.5)
    if rows[0]["vec"] and llm.can_embed():
        v = llm.embed(["Represent this sentence for searching relevant passages: " + question])[0]
        sc = []
        for r in rows:
            a = array.array("f"); a.frombytes(r["vec"] or b"")
            sc.append(sum(x * y for x, y in zip(a, v)) if len(a) == len(v) else 0)
        add(sc)
    asked = [int(y) for y in re.findall(r"\b20\d\d\b", question)]
    if asked and not re.search(r"\b(?:quarter|months?)\b", question, re.I):                 # a whole year that is over: the yearly report has it, a quarterly one only parts of it
        if any(dict(r).get("form", "10-Q") != "10-Q" and int((dict(r).get("date") or "0")[:4]) > max(asked) for r in rows):
            for i in rank:
                if dict(rows[i]).get("form") == "10-Q":
                    rank[i] *= .3
    if not asked and FLOW.search(question) and not re.search(r"\b(?:quarter|months?|latest|recent\w*|now|currently)\b", question, re.I):            # what it spent or made: the last full year, not part of one or an older one
        yearly = [int(d[:4]) - (d[5:7] < "07") for r in rows if dict(r).get("form", "10-Q") != "10-Q" and (d := dict(r).get("date") or "")]
        for i in rank if yearly else ():
            years = [int(y) for y in re.findall(r"\b20\d\d\b", rows[i]["body"])]
            if dict(rows[i]).get("form") == "10-Q":
                rank[i] *= .5
            elif years and max(years) < max(yearly):
                rank[i] *= .6
    best = sorted(rank, key=lambda i: -rank[i])[:k]
    return [rows[i] for i in best]
