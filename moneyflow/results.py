"""Reads quarterly and half-year results that foreign companies send the SEC as plain documents (Form 6-K).

Nothing read this way is trusted on its own. A line is used only when the document's figures, joined with figures the company has filed
in machine-readable form, add up: last year's part plus the rest of last year must equal last year's filed total."""
import datetime as dt, re
from html.parser import HTMLParser

MONTH = {m: i for i, m in enumerate("january february march april may june july august september october november december".split(), 1)}
MONTH |= {k[:3]: v for k, v in list(MONTH.items())} | {"sept": 9}
_M = r"(january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sept|sep|oct|nov|dec)\.?"
NUMBER = {"three": 3, "six": 6, "nine": 9, "twelve": 12, "3": 3, "6": 6, "9": 9, "12": 12}

LINES = {
    "revenue": [r"total (?:net )?(?:revenues?|sales)(?: and other (?:operating )?income)?", r"(?:consolidated |group )?net (?:revenues?|sales)", r"(?:consolidated |group |net operating )?revenues?(?: from contracts with customers)?", r"net sales to external customers", r"(?:sales|turnover)", r"sales and revenues?", r"operating revenues?", r"revenues? from operations", r"total revenues and other income", r"net operating income|total (?:operating )?income"],
    "operating_income": [r"(?:total )?(?:operating (?:profit|income)|income from operations|profit from operations|operating (?:profit|income) ?\(ebit\)|operating (?:income|profit) ?/? ?\(loss\)|operating earnings|earnings from operations|consolidated operating profit)", r"(?:income|profit)(?: \(loss\)|/\(loss\))? from operations"],
    "net_income": [r"(?:consolidated )?(?:net (?:income|profit|earnings)|profit for the (?:period|quarter|year)|profit(?: \(loss\)|/\(loss\))? for the (?:period|quarter|year)|profit after tax(?:ation)?|net income ?\(loss\)|net profit for the period)"],
    "operating_cash": [r"(?:total )?(?:net )?cash (?:flows? |inflows? )?(?:provided by|generated (?:by|from)|from|from \(used in\)|provided by \(used in\)|flows? from|inflow from)(?: \(used in\))? (?:the )?operat(?:ing activities|ions)", r"(?:net )?cash flows? from operating activities", r"operating cash flows?", r"cash flow provided by operating activities",
                       r"(?:total )?(?:net )?cash (?:inflows?|outflows?|flows?|from|provided by|generated (?:by|from)) ?/? ?\((?:outflows?|used in|used for|utili[sz]ed in)\)(?: (?:from|in))? (?:the )?operat(?:ing activities|ions)"],
    "capex": [r"(?:purchases?|acquisitions?|additions?|payments? for (?:the )?(?:purchase|acquisition|addition)s?|expenditures?|investments?)(?: of| to| on| in| for)? (?:the )?(?:property,? plants? and equipment|property, plant,? (?:and|&) equipment|tangible (?:fixed )?assets|fixed assets)(?:,? (?:and|excluding|including|net of).*)?", r"capital expenditures?", r"payments? (?:for|to acquire) property,? plant and equipment(?:.*)?"],
    "rnd": [r"research (?:and|&) development(?: (?:costs?|expenses?|expenditures?))?(?:, net)?"],
    "buybacks": [r"(?:purchases?|repurchases?|acquisitions?|buy-?backs?) of (?:treasury shares|own shares|ordinary shares|common (?:shares|stock)|treasury stock|shares)", r"share (?:buy-?backs?|repurchases?)"],
    "dividends": [r"(?:cash )?dividends? paid(?: to .*)?", r"payments? of (?:cash )?dividends?", r"dividends? paid on ordinary shares.*"],
}
LINES = {m: [re.compile(r"(?:%s)" % p) for p in ps] for m, ps in LINES.items()}
OUTFLOW = {"capex", "buybacks", "dividends", "rnd"}


class _Tables(HTMLParser):
    """Tables as grids, each with the text that came just before it."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.stack, self.cell, self.text, self.skip = [], [], None, [], 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "style", "ix:header"):
            self.skip += 1
        elif tag == "table":
            self.stack.append({"rows": [], "before": " ".join(self.text)[-700:]})
        elif tag == "tr" and self.stack:
            self.stack[-1]["rows"].append([])
        elif tag in ("td", "th") and self.stack and self.stack[-1]["rows"]:
            try:
                n = max(1, min(60, int(a.get("colspan") or 1)))
            except ValueError:
                n = 1
            self.cell = [[], n]
        elif tag in ("br", "p", "div") and self.cell:
            self.cell[0].append(" ")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "ix:header"):
            self.skip = max(0, self.skip - 1)
        elif tag in ("td", "th") and self.cell and self.stack and self.stack[-1]["rows"]:
            self.stack[-1]["rows"][-1].append((re.sub(r"\s+", " ", "".join(self.cell[0]).replace("\u200b", "")).strip(), self.cell[1]))
            self.cell = None
        elif tag == "table" and self.stack:
            t = self.stack.pop()
            if t["rows"]:
                self.out.append(t)
            self.cell = None

    def handle_data(self, d):
        if self.skip:
            return
        if self.cell is not None:
            self.cell[0].append(d)
        elif d.strip():
            self.text.append(d.strip())
            if len(self.text) > 400:
                del self.text[:200]


NUM = re.compile(r"^[^\w(+\-–—−]*([(\-–—−+]?)\s*[$€£¥]?\s*([(\-–−]?)\s*(\d{1,3}(?:[ ,.’']\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?)\s*(\)?)\s*[*†a-z]?$", re.I)


def number(s):
    m = NUM.match(s.replace("\xa0", " ").strip())
    if not m or s.strip().endswith("%"):
        return None
    d = re.sub(r"[ ’']", "", m[3])
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?", d) and (d.count(".") > 1 or "," in d):       # 1.234.567,8
        d = d.replace(".", "").replace(",", ".")
    elif re.search(r",\d{3}(?:\D|$)", d) or d.count(",") > 1:
        d = d.replace(",", "")
    else:
        d = d.replace(",", ".")
    try:
        v = float(d)
    except ValueError:
        return None
    return -v if (m[1] and m[1] in "(-–—−") or (m[2] and m[2] in "(-–−") else v


def _month_end(y, m):
    return dt.date(y + (m == 12), m % 12 + 1, 1) - dt.timedelta(days=1)


def period(text, fy_end=12):
    """(months, end date) named by a column heading, or None. fy_end is the month the company's year ends in."""
    t = re.sub(r"\s+", " ", text.lower().replace("‑", "-").replace("–", "-").replace("—", "-"))
    if re.search(r"\bvs\b|change|growth|variation|%|constant|adjust|non-ifrs|non-gaap|pro ?forma|outlook|guidance|us\$ ?conven|translat", t):
        return None
    ys = re.findall(r"\b(20[12]\d)\b", t)
    y = int(ys[-1]) if ys and len(set(ys)) == 1 else None
    n = None
    if m := re.search(r"\bq1\s?(?:-|to)\s?q([234])\b", t):
        return (3 * int(m[1]), _month_end(y + (3 * int(m[1]) + fy_end - 1) // 12 - 1 if fy_end != 12 else y, (3 * int(m[1]) + fy_end - 1) % 12 + 1)) if y else None
    if m := re.search(r"\b(three|six|nine|twelve|3|6|9|12)[ -]?months?\b", t):
        n = NUMBER[m[1]]
    elif re.search(r"\b(?:first|1st) half\b|\bhalf[- ]?year|\bh1(?:\b|(?=\d\d\b))|\b1h(?:\b|(?=\d\d\b))|\bfirst six months\b", t):
        n = 6
    elif re.search(r"\bfirst nine months\b|\b9m(?:\b|(?=\d\d\b))", t):
        n = 9
    elif re.search(r"\byears? ended\b|\bfull[- ]year\b|\bfy(?:\b|(?=\d\d\b))|\btwelve months\b|\byear to\b", t):
        n = 12
    elif re.search(r"\bquarter\b|\bq[1-4]\b|\b[1-4]q", t):
        n = 3
    if m := re.search(_M + r"\s*(?:\d{1,2},?)?\s*(?:20\d\d)?\s*(?:-|to|through|until)\s*(?:\d{1,2}\s+)?" + _M, t):      # January - September
        a, b = MONTH[m[1]], MONTH[m[2]]
        k = (b - a) % 12 + 1
        n = k if k in (3, 6, 9, 12) else n
        if y and n:
            return n, _month_end(y, b)
    d = re.findall(r"\b" + _M + r"\s+(\d{1,2})\b(?!\d)|\b(\d{1,2})(?:st|nd|rd|th)?\s+" + _M, t)
    if d and y and n:
        mo, day = (MONTH[d[-1][0]], int(d[-1][1])) if d[-1][0] else (MONTH[d[-1][3]], int(d[-1][2]))
        try:
            return n, dt.date(y, mo, day)
        except ValueError:
            return None
    q = re.search(r"\bq([1-4])(?:[' ]?(\d\d)\b)?|\b([1-4])q(?:'? ?(\d\d)\b)?", t)
    if q:
        k, yy = int(q[1] or q[3]), q[2] or q[4]
        y = y or (2000 + int(yy) if yy else None)
    else:
        w = re.search(r"\b(first|second|third|fourth|1st|2nd|3rd|4th) quarter\b", t)
        k = {"f": 1, "s": 2, "t": 3, "1": 1, "2": 2, "3": 3, "4": 4}[w[1][0]] if w else None
        if w and w[1].startswith("fourth"):
            k = 4
    if y is None and (m := re.search(r"\b(?:h1|1h|9m|fy|6m)[' ]?(\d\d)\b", t)):
        y = 2000 + int(m[1])
    if not y:
        return None
    if k and n in (3, None):
        off = 3 * k + fy_end
        return 3, _month_end(y + (off - 1) // 12 - 1 if fy_end != 12 else y, (off - 1) % 12 + 1)
    if n in (6, 9, 12):
        off = n + fy_end
        return n, _month_end(y + (off - 1) // 12 - 1 if fy_end != 12 else y, (off - 1) % 12 + 1)
    return None


def unit(text):
    """The scale a table is in, from the words nearest to it."""
    m = [x for x in re.finditer(r"\b(billions?|bn|millions?|mln|mio|thousands?|000s?)\b|[€$£](?:m|’m|'m)\b|\bmillion|(?<=[€$£¥])\s?(?:m|bn)\b", text.lower())]
    if not m:
        return None
    w = m[-1][0]
    return 1e9 if "b" in w else 1e3 if "thous" in w or "000" in w else 1e6


def tables(html):
    p = _Tables()
    p.feed(html)
    return p.out


def _grid(row):
    out, c = [], 0
    for s, n in row:
        out.append((c, c + n, s))
        c += n
    return out


def read(html, fy_end=12, scale=None, lost=None):
    """Every line with dated figures: [(metric or None, rank, months, end, value, label, row number)] in whole units."""
    found, doc_unit, line, before = [], None, 0, {}
    words = re.sub(r"\s+", " ", re.sub(r"<[^>]{0,2000}>", " ", html)).lower()
    yearly = bool(re.search(r"years? ended", words)) and not re.search(r"(?:three|six|nine)[ -]months? (?:period )?ended", words)       # a column headed only "2025" is then a full year
    for t in tables(html):
        rows = [_grid(r) for r in t["rows"]]
        body = next((i for i, r in enumerate(rows) if sum(number(s) is not None and not re.fullmatch(r"\(?20[12]\d\)?", s) for _, _, s in r) >= 2 and any(re.search(r"[a-z]{3}", s, re.I) for _, _, s in r)), None)
        if body is None:
            continue
        head = rows[max(0, body - 9):body]
        top = " ".join(s for r in head for _, _, s in r)
        u = unit(top) or unit(t["before"][-300:]) or unit(t["before"])
        doc_unit = u or doc_unit
        cols = {}
        def named(a, b):
            """The heading above a column: everything printed over it, then the table's title for what is missing."""
            if (a, b) not in cols:
                mid, over = (a + b) / 2, []
                for r in head:
                    cells = [c for c in r if c[2] and c[1] - c[0] < 40]
                    c = next((c for c in cells if c[0] <= mid < c[1]), None) or next((c for c in cells if c[0] < b + 1 and c[1] > a - 1), None)
                    over += [c[2]] if c else []
                own = " ".join(over)
                bare = re.fullmatch(r"\W*(20[12]\d)\b(?!\D*\d)(?:.{0,14})", own.strip()) if yearly else None
                cols[a, b] = (12, _month_end(int(bare[1]), fy_end)) if bare else period(own, fy_end) or period((re.sub(r"\b20[12]\d\b", " ", top_title) if re.search(r"20[12]\d", own) else top_title) + " " + own, fy_end) if re.search(r"20[12]\d|\b\dq\d\d|q\d ?\d\d|\d[mh]\d\d|h1", own.lower()) else None
            return cols[a, b]
        top_title = " ".join(s for r in head for x, y, s in r if y - x >= 4 or len(r) <= 2 or x == 0 and re.search(r"month|quarter|half|year", s.lower()))
        if not re.search(r"month|quarter|half|year ended|20\d\d *[-–] ", top_title.lower()):
            top_title = t["before"][-160:] + " " + top_title
        split = not re.search(r"\b20[12]\d\b|\b[1-4]q|q[1-4]\b", top.lower())      # a statement carried over from the page before has no headings
        mine = {}
        for r in rows[body:]:
            line += 1
            label = next((s for _, _, s in r if re.search(r"[A-Za-z]{3}", s)), "")
            lab = label.lower().replace("’", "'")
            lab = re.sub(r"\s*\((?:€|\$|£|in|notes?|unaudited|ifrs|i|ii|a|b|loss)\b[^)]*\)", "", lab).strip()
            lab = re.sub(r"\s*(?:\(\d\)|\[\d+\]|\d\)|\*+|notes? \d+.*)$", "", lab).strip(" :.*")
            lab = re.sub(r"(?<=[a-z)])\s?\d{1,2}(?:\s?,\s?\d{1,2})*$", "", lab).strip()          # footnote numbers
            if not lab or len(lab) > 110:
                continue
            hit = next(((m, k) for m, ps in LINES.items() for k, p in enumerate(ps) if p.fullmatch(lab)), None)
            hit = hit or (None, 9)
            nums, i = [], 0
            while i < len(r):                                    # a bracket or sign often sits in its own cell
                a, b, s = r[i]
                if s in ("(", "-", "$", "€", "£", "¥", "($", "RMB", "US$") and i + 1 < len(r):
                    s, b, i = s + r[i + 1][2], r[i + 1][1], i + 1
                v = number(s)
                if v is not None:
                    nums.append((a, b, v))
                i += 1
            ps = [named(a, b) for a, b, _ in nums]
            if split and not any(ps):
                ps = before.get(len(nums)) or ps
            elif sum(map(bool, ps)) > 1:
                mine.setdefault(len(nums), ps)
            for (a, b, v), p in zip(nums, ps):
                if p and lost is not None and not (u or doc_unit or scale):
                    lost.append(lab)
                if p and p[0] in (3, 6, 9, 12) and (u or doc_unit or scale):
                    found.append((hit[0], hit[1], p[0], p[1].isoformat(), v * (u or doc_unit or scale), lab, line))
        if mine:
            before = mine
    return found


def _day(x):
    return dt.date.fromisoformat(x)


def _near(a, b, tol=12):
    return abs((_day(a) - _day(b)).days) <= tol


def _back(end, months):
    y, m = _day(end).year, _day(end).month
    k = y * 12 + m - 1 - months
    return _month_end(k // 12, k % 12 + 1).isoformat()


def settle(year_end, filed, spans, months, end, known=(), tol=.003, signed=False):
    """Join document figures to the last filed year. `spans` are (rank, months, end, value, doc, row, label).

    Returns (this year so far, the same part of last year, doc, how it was checked) or None. A figure counts only if one of these holds:
    - last year's part plus the rest of last year adds up to the filed total;
    - last year's part was itself filed in machine-readable form;
    - the same label gives the filed total for the full year, and last year's part is a believable share of it.
    `signed` is for profit and cash, which can be positive in one part of a year and negative in the whole: their sign is never changed.
    """
    if not filed:
        return None
    size, ago = abs(filed), _back(end, 12)
    at = lambda xs, n, e: [x for x in xs if x[1] == n and _near(x[2], e)]
    lines, labels = {}, {}
    for x in spans:
        lines.setdefault((x[4], x[5]), []).append(x)
        labels.setdefault(x[6], []).append(x)
    def pairs(n, e):
        """This year's and last year's figure on one line. A second value for one period is usually a dollar translation, so the first is used
        only when it is the one close to last year's."""
        out = []
        for (doc, _), xs in lines.items():
            now, was = at(xs, n, e), at(xs, n, _back(e, 12))
            if len({x[3] for x in was}) != 1 or not now:
                continue
            b = was[0][3]
            vals = list(dict.fromkeys(x[3] for x in now))
            if len(vals) > 1:
                fit = [v for v in vals if b and .5 < v / b < 2]
                if len(fit) != 1:
                    continue
                vals = fit
            out.append((now[0][0], vals[0], b, doc, now[0][6]))
        return sorted(out, key=lambda x: x[0])
    values = lambda n, e: sorted({x[3] for x in at(spans, n, e)})
    ytd = pairs(months, end)
    if months > 3:                                          # quarters added up, one label at a time
        steps = [pairs(3, _back(end, 3 * k)) for k in range(months // 3)]
        for lab in {x[4] for x in steps[0]}:
            one = [next((x for x in s if x[4] == lab), None) for s in steps]
            if all(one):
                ytd.append((one[0][0], sum(x[1] for x in one), sum(x[2] for x in one), one[0][3], lab))
    left, rests = 12 - months, []
    if left in (3, 6, 9):
        rests += values(left, year_end)
    if left == 6:
        rests += [a + b for a in values(3, year_end) for b in values(3, _back(year_end, 3))]
    elif left == 9:
        rests += [a + b + c for a in values(3, year_end) for b in values(3, _back(year_end, 3)) for c in values(3, _back(year_end, 6))][:200]
    best = None
    flip = lambda a, b: 1 if signed or a * b > 0 else -1              # some documents print payments as negative
    sure = lambda cur, pri: min(abs(cur), abs(pri)) >= .01 * size      # a part near zero would "add up" with anything
    for rank, cur, pri, doc, lab in ytd:
        if not sure(cur, pri):
            continue
        k = next((k for k in known if k and (not signed or k * pri > 0) and abs(abs(pri) - abs(k)) <= tol * abs(k)), None)
        if k:
            g = flip(pri, k)
            return cur * g, pri * g, doc, "last year's part matches the filed figure"
        for rest in rests:
            for g in (1,) if signed else (1, -1):
                gap = abs(g * (pri + rest) - filed) / size
                if gap <= tol and (best is None or (gap, rank) < best[0]):
                    best = ((gap, rank), (cur * g, pri * g, doc, "adds up to the filed year"))
    if best:
        return best[1]
    whole = {lab: next((x for x in at(xs, 12, year_end) if abs(abs(x[3]) - size) <= .0005 * size), None) for lab, xs in labels.items()}
    for rank, cur, pri, doc, lab in ytd:
        if whole.get(lab) and sure(cur, pri) and abs(pri) < size:
            g = flip(pri, filed)
            if .6 < pri * g / filed / (months / 12) < 1.4 and .4 < cur / pri < 2.5:
                return cur * g, pri * g, doc, "the same label gives the filed year"
    for rank, cur, pri, doc, lab in ytd:                    # a big jump is believed when two filings show the same figure for last year's part
        twice = {x[4] for x in at(labels.get(lab, ()), months, ago) if abs(abs(x[3]) - abs(pri)) <= .0005 * abs(pri)}
        if whole.get(lab) and rank < 5 and not (signed and pri * filed < 0) and len(twice) > 1 and sure(cur, pri) and .3 < abs(pri) / size / (months / 12) < 1.7 and (not signed or cur * pri > 0) and .15 < cur / pri < 7:
            g = flip(pri, filed)
            return cur * g, pri * g, doc, "two filings and the filed year agree"
    if months > 3:                                          # quarters shown without last year's beside them
        for lab, w in whole.items():
            if not w:
                continue
            xs = labels[lab]
            qs = [{x[3] for x in at(xs, 3, _back(end, 3 * k))} for k in range(months // 3)]
            tail = {x[3] for x in lines[w[4], w[5]] if x[1] == left and _near(x[2], year_end)}
            if all(len(q) == 1 for q in qs) and len(tail) == 1:
                cur, pri, g = sum(q.copy().pop() for q in qs), w[3] - tail.copy().pop(), flip(w[3], filed)
                doc = next(x[4] for x in at(xs, 3, end))
                if sure(cur, pri) and .6 < pri / w[3] / (months / 12) < 1.4 and .4 < cur / pri < 2.5:
                    return cur * g, pri * g, doc, "the same label gives the filed year"
    return None


# ---------- finding and reading a company's documents ----------
FLOWS = ("capex", "rnd", "acquisitions", "buybacks", "dividends")
SIGNED = ("operating_income", "net_income", "operating_cash")
WANT = ("revenue", "operating_income", "net_income", "operating_cash") + FLOWS


def lines_for(metric, filed, year_end, lines):
    """Lines that measure one thing: those with a usual name for it, and any whose full-year figure is exactly the filed total."""
    size = abs(filed)
    exact = {x[5] for x in lines if x[2] == 12 and _near(x[3], year_end) and size and abs(abs(x[4]) - size) <= max(.00005 * size, 1)}
    return [(x[1] if x[0] == metric else 5, x[2], x[3], x[4], x[7], x[6], x[5]) for x in lines if x[0] == metric or x[5] in exact]


def _agreed(m, spans, filed, months, end):
    """This year's and last year's part, when the document filed a year ago shows the same figure for last year's part. Used when the
    full-year results cannot be read. Only lines with a usual name count."""
    ago, got = _back(end, 12), {}
    by = {}
    for x in spans:
        if x[0] < 5:
            by.setdefault((x[4], x[5]), []).append(x)
    seen = {}
    for (doc, _), xs in by.items():
        for x in xs:
            if x[1] == months and _near(x[2], ago):
                seen.setdefault(abs(x[3]), set()).add(doc)
    for (doc, _), xs in by.items():
        now, was = {x[3] for x in xs if x[1] == months and _near(x[2], end)}, {x[3] for x in xs if x[1] == months and _near(x[2], ago)}
        if len(now) == len(was) == 1:
            a, b = now.pop(), was.pop()
            if len(seen.get(abs(b), ())) > 1 and b and .8 < abs(b) / abs(filed) / (months / 12) < 1.2 and .4 < a / b < 2.5:
                got[abs(b)] = (a, b, doc)
    if not got or len(got) > 1 and m != "revenue":
        return None
    if m in SIGNED and got[max(got)][1] * filed < 0:       # a loss may be printed as a plain number, so without the full year the sign is unsure
        return None
    a, b, doc = got[max(got)]                               # total sales are larger than any part of them
    g = 1 if b * filed > 0 else -1
    return a * g, b * g, doc, "two filings a year apart show the same figure"


def figures(cik, end, docs, tol=.003):
    """The figures, trying other scales when the documents never say whether they are in thousands or millions. Only the right scale can
    add up to the filed year."""
    docs = list(docs)
    lost = []
    best = _figures(cik, end, docs, tol, None, lost)
    for scale in (1e3, 1e6, 1.0) if lost else ():
        if not best[1]:
            break
        got = _figures(cik, end, docs, tol, scale)
        best = got if not got[1] or len(got[0]) > len(best[0]) else best
    return best


def _figures(cik, end, docs, tol, scale=None, lost=None):
    """{metric: ...} for the part of the company's year that ends on `end`. docs: [(name, filed, html)].

    Each measure needs this year's part and last year's, tied to the filed year, and also the part from the year before that, so that both
    twelve-month totals can be worked out."""
    from . import db, sec
    yr = db.one("SELECT max(end) e FROM fact WHERE cik=? AND metric IN('revenue','operating_cash') AND julianday(end)-julianday(start) BETWEEN 350 AND 380", cik)["e"]
    if not yr:
        return {}, "no filed year"
    months = round((_day(end) - _day(yr)).days / 30.4)
    if months not in (3, 6, 9):
        return {}, "the newest filed year does not lead up to this quarter"
    month, lines = _day(_back(yr, 0)).month, []
    if _day(yr).day < 8:                                    # a year ending January 3 is really December's
        month = (_day(yr) - dt.timedelta(days=10)).month
    for name, _, html in docs:
        lines += [(*x, name) for x in read(html, month, scale, lost)]
    out, year = {}, {}
    ago, ago2 = _back(end, 12), _back(end, 24)
    for m in WANT:
        rows = db.q("SELECT val,tag,start,end FROM fact WHERE cik=? AND metric=? AND end=? AND julianday(end)-julianday(start) BETWEEN 350 AND 380 ORDER BY filed DESC", cik, m, yr)
        if not rows:
            continue
        order = sec._order(sec.fact_rows(cik, m), m)                            # the measure the app itself uses comes first
        rows.sort(key=lambda r: order.index(r["tag"]) if r["tag"] in order else 99)
        rows = [r for r in rows if r["tag"] == rows[0]["tag"]]
        year[m] = abs(rows[0]["val"])
        known = [r["val"] for r in db.q("SELECT val FROM fact WHERE cik=? AND metric=? AND julianday(end)-julianday(start) BETWEEN ? AND ? AND abs(julianday(end)-julianday(?))<12", cik, m, months * 30.4 - 12, months * 30.4 + 12, ago)]
        done = set()
        for r in rows:
            if (r["tag"], r["val"]) in done:
                continue
            done.add((r["tag"], r["val"]))
            sp = lines_for(m, r["val"], yr, lines)
            x = settle(yr, r["val"], sp, months, end, known, tol, m in SIGNED) or _agreed(m, sp, r["val"], months, end)
            if x and known and not any(abs(abs(x[1]) - abs(k)) <= tol * abs(k) for k in known):      # the filed figure for that part of the year says otherwise
                x = None
            if not x:
                continue
            cur, pri, doc, how = x
            older = _older(sp, pri, months, ago, ago2, tol)
            if older is not None and (m not in FLOWS + ("revenue",) or min(cur, pri, older) > 0):        # money spent or earned cannot change sign
                out[m] = {"tag": r["tag"], "year": r["val"], "now": cur, "ago": pri, "ago2": older, "doc": doc, "how": how, "months": months, "year_end": yr}
                break
    inv = FLOWS[:3]
    spent = sum(year.get(m, 0) for m in inv)
    lack = [m for m in inv if m not in out and year.get(m, 0) > .1 * spent]
    if not ({"revenue", "operating_cash"} & set(out)):
        return out, "sales and cash could not be checked"
    return out, ("could not check " + ", ".join(lack)) if lack else ""


def _older(spans, pri, months, ago, ago2, tol):
    """The same part of the year before last, from a line that also shows last year's figure already checked."""
    by = {}
    for x in spans:
        by.setdefault((x[4], x[5]), []).append(x)
    got = []
    for xs in by.values():
        was = {x[3] for x in xs if x[1] == months and _near(x[2], ago)}
        old = {x[3] for x in xs if x[1] == months and _near(x[2], ago2)}
        rival = any(tol < abs(abs(v) / abs(pri) - 1) and .5 < abs(v) / abs(pri) < 2 for v in was) if pri else True      # an adjusted figure beside the official one; a dollar translation is much further off
        if len(old) == 1 and not rival and any(abs(abs(v) - abs(pri)) <= tol * abs(pri) for v in was):
            v = next(v for v in was if abs(abs(v) - abs(pri)) <= tol * abs(pri))
            o = old.pop()
            got.append(o if v * pri > 0 else -o)
    if got and max(got) - min(got) <= tol * max(map(abs, got)):
        return got[0]
    if months > 3 and not got:                              # last year's quarters, each beside the year before's
        a = b = 0
        for k in range(months // 3):
            e1, e2 = _back(ago, 3 * k), _back(ago2, 3 * k)
            one = {(x3, y3) for xs in by.values() for x3 in {x[3] for x in xs if x[1] == 3 and _near(x[2], e1)} for y3 in {x[3] for x in xs if x[1] == 3 and _near(x[2], e2)}}
            if len(one) != 1:
                return None
            x3, y3 = one.pop()
            a, b = a + x3, b + y3
        if abs(abs(a) - abs(pri)) <= tol * abs(pri):
            return b if a * pri > 0 else -b
    return None


RESULTS = re.compile(r"result|earning|financ|interim|quarter|half|press|report|q[1-4]|[1-4]q|h1|fy|annual", re.I)
NOTICE = re.compile(r"form-?60\d|60[345](?:notif|cess|init)|agenda|proxy|consent|ex(?:hibit)?-?_?[14]-?\d+\.htm|_ex[145]-\d", re.I)       # shareholding notices, bond terms, meeting papers


def looks_like_results(html):
    """Enough talk of periods and cash, and enough figures, to be a set of accounts."""
    low = html.lower()
    return len(re.findall(r"(?:three|six|nine|twelve|\b[369]|\b12)[\s\u00a0-]+months?|half[- ]year|quarter|years? ended", low)) >= 5 and bool(re.search(r"operating\s+activities|cash\s+flow", low)) and len(re.findall(r">\s*\(?\d[\d,. ]*\)?\s*<", html)) >= 150


def _papers(cik, windows, per=8, most=8):
    """Results documents filed in each window. The largest filings are tried first, but share notices and bond papers can be larger still,
    so it keeps looking until three documents, from at least two filings, read like accounts."""
    from . import net
    j = net.fetch("SEC company data", f"https://data.sec.gov/submissions/CIK{cik:010d}.json", ttl=86400)
    f = j["filings"]["recent"]
    ks = [(f["filingDate"][i], f["accessionNumber"][i], f["size"][i]) for i in range(len(f["form"])) if f["form"][i] == "6-K"]
    if len(windows) > 1 and (not ks or min(d for d, _, _ in ks) > windows[-1][0]):      # frequent filers: older filings are in a second list
        for x in j["filings"].get("files", [])[:3]:
            if x["filingTo"] >= windows[-1][0]:
                g = net.fetch("SEC company data", "https://data.sec.gov/submissions/" + x["name"], ttl=30 * 86400)
                ks += [(g["filingDate"][i], g["accessionNumber"][i], g["size"][i]) for i in range(len(g["form"])) if g["form"][i] == "6-K"]
    for a, b in windows:
        pages = []
        for day, accn, _ in sorted((k for k in ks if a <= k[0] <= b), key=lambda k: -k[2])[:per]:
            base = f"https://www.sec.gov/Archives/edgar/data/{cik}/{accn.replace('-', '')}"
            try:
                items = net.fetch("SEC filings", base + "/index.json", ttl=365 * 86400)["directory"]["item"]
            except net.SourceError:
                continue
            for i in items:
                n, size = i["name"], int(i["size"] or 0)
                if re.search(r"\.html?$", n) and "index" not in n and not re.match(r"R\d+\.htm", n) and 30_000 < size < 16_000_000 and not NOTICE.search(n):
                    pages.append((bool(RESULTS.search(n)), size, base + "/" + n, day))
        good = []
        for _, _, url, day in sorted(pages, key=lambda x: (-x[0], -x[1]))[:most]:
            try:
                html = net.fetch("SEC filings", url, as_json=False, keep=False, timeout=60)
            except net.SourceError:
                continue
            if looks_like_results(html):
                yield url, day, html
                good.append(url.rsplit("/", 1)[0])
                if len(good) > 2 and len(set(good)) > 1 or len(good) == 4:
                    break


def windows(yr, end):
    """When to look: just after this quarter, after the last full year, and after the same quarter last year."""
    span = lambda e, a, b: ((_day(e) + dt.timedelta(days=a)).isoformat(), (_day(e) + dt.timedelta(days=b)).isoformat())
    return [span(end, 5, 100), span(yr, 10, 90), span(_back(end, 12), 5, 80)]


# ---------- keeping them up to date ----------
def due(cik, q):
    """The day this company's part-year ends if it belongs to quarter q and has not been read yet, or None."""
    from . import db, periods
    r = db.one("SELECT max(end) e FROM fact WHERE cik=? AND metric IN('revenue','operating_cash') AND julianday(end)-julianday(start) BETWEEN 350 AND 380", cik)
    end = r and r["e"] and next((e for k in (9, 6, 3) if periods.quarter_of(e := _back(r["e"], -k)) == q), None)
    if not end or db.one("SELECT 1 FROM doc_fact WHERE cik=? AND end=?", cik, end):
        return None
    seen = db.one("SELECT julianday('now')-julianday(at) d FROM doc_seen WHERE cik=? AND end=?", cik, end)
    return end if not seen or seen["d"] > 14 else None


def update(cik, q):
    """Read one company's newest results from its documents. Returns True if they passed every check."""
    from . import db
    end = due(cik, q)
    if not end:
        return False
    yr = db.one("SELECT max(end) e FROM fact WHERE cik=? AND metric IN('revenue','operating_cash') AND julianday(end)-julianday(start) BETWEEN 350 AND 380", cik)["e"]
    got, why = figures(cik, end, _papers(cik, windows(yr, end)))
    if got and not why:
        keep(cik, end, got)
    elif (half := _back(end, 3)) > yr and not db.one("SELECT 1 FROM doc_fact WHERE cik=? AND end=?", cik, half):
        # many report cash and spending only twice a year. This does not reach the shared quarter, so the company stays flagged as older, but its own report is fresher
        had, lack = figures(cik, half, _papers(cik, windows(yr, half)))
        if had and not lack:
            keep(cik, half, had)
    db.run("INSERT OR REPLACE INTO doc_seen VALUES(?,?,?,?)", cik, end, db.now(), why)
    return bool(got) and not why


def keep(cik, end, got):
    from . import db
    rows = []
    for m, x in got.items():
        for back, v in ((0, x["now"]), (12, x["ago"]), (24, x["ago2"])):
            e = _back(end, back)
            start = (_day(_back(e, x["months"])) + dt.timedelta(days=1)).isoformat()
            rows.append((cik, m, x["tag"], start, e, v, db.now()[:10], x["doc"], x["how"]))
    db.many("INSERT OR REPLACE INTO doc_fact VALUES(?,?,?,?,?,?,?,?,?)", rows)


def update_all(cos, q, progress=lambda *_: None, seconds=150):
    """The foreign companies still missing from the shared quarter, for as long as the time allows; the rest wait for the next run."""
    import time
    from concurrent.futures import ThreadPoolExecutor
    from . import net
    todo, stop, done = [c for c in cos if due(c["cik"], q)], time.time() + seconds, [0, 0]
    def one(c):
        if time.time() > stop:
            return
        try:
            done[1] += update(c["cik"], q)
        except (net.SourceError, KeyError, ValueError, TypeError) as e:
            net._note("foreign results", e)
        done[0] += 1
        progress(done[0], len(todo), c["name"])
    with ThreadPoolExecutor(6) as ex:
        list(ex.map(one, todo))
    return {"to_read": len(todo), "read": done[0], "passed": done[1]}
