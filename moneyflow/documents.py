"""Files the user downloaded themselves. Read on this computer only: nothing in them is ever uploaded."""
import array, csv, datetime as dt, hashlib, html, io, json, re, statistics as st, zipfile
import xml.etree.ElementTree as ET
from . import db, llm, passages

MAX = 60_000_000
KINDS = (".pdf", ".docx", ".xlsx", ".csv", ".tsv", ".txt", ".md", ".html", ".htm")


class Unreadable(ValueError):
    pass


# ---------- reading ----------
def _zip(b):
    try:
        z = zipfile.ZipFile(io.BytesIO(b))
    except zipfile.BadZipFile:
        raise Unreadable("This file is damaged or is not the type its name says.")
    if sum(i.file_size for i in z.infolist()) > 600_000_000:
        raise Unreadable("This file unpacks to more than 600 MB.")
    return z


def _xml(z, name):
    raw = z.read(name)
    if b"<!DOCTYPE" in raw[:2000]:
        raise Unreadable("This file contains unexpected content.")
    return ET.fromstring(raw)


def read_xlsx(b, sheet=None):
    """Rows of text from one sheet, by default the one with the most rows."""
    z, n = _zip(b), "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    rid = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
    try:
        shared = ["".join(t.text or "" for t in s.iter(n + "t")) for s in _xml(z, "xl/sharedStrings.xml")] if "xl/sharedStrings.xml" in z.namelist() else []
        rel = {r.get("Id"): r.get("Target") for r in _xml(z, "xl/_rels/workbook.xml.rels")}
        sheets = {s.get("name"): "xl/" + rel[s.get(rid)].lstrip("/").removeprefix("xl/") for s in _xml(z, "xl/workbook.xml").iter(n + "sheet")}
        styles = _date_styles(z, n)
    except (KeyError, ET.ParseError):
        raise Unreadable("This spreadsheet could not be read.")
    best = []
    for name, path in sheets.items():
        if sheet and name != sheet or path not in z.namelist():
            continue
        rows = []
        for r in _xml(z, path).iter(n + "row"):
            row = []
            for c in r.iter(n + "c"):
                m = re.match(r"[A-Z]+", c.get("r") or "")
                if m:
                    i = 0
                    for ch in m[0]:
                        i = i * 26 + ord(ch) - 64
                    row += [""] * (i - 1 - len(row))
                v = c.findtext(n + "v") or ""
                if c.get("t") == "s" and v:
                    v = shared[int(v)]
                elif c.get("t") == "inlineStr":
                    v = "".join(t.text or "" for t in c.iter(n + "t"))
                elif v and int(c.get("s") or 0) in styles:
                    try:
                        v = (dt.date(1899, 12, 30) + dt.timedelta(days=int(float(v)))).isoformat()
                    except (ValueError, OverflowError):
                        pass
                row.append(v.strip())
            rows.append(row)
        if len(rows) > len(best):
            best = rows
    return best


def _date_styles(z, n):
    if "xl/styles.xml" not in z.namelist():
        return set()
    s = _xml(z, "xl/styles.xml")
    own = {int(f.get("numFmtId")) for f in s.iter(n + "numFmt") if re.search(r"[dy]", re.sub(r'"[^"]*"|\[[^\]]*\]', "", f.get("formatCode", "")), re.I)}
    xf = s.find(n + "cellXfs")
    return {i for i, x in enumerate(xf if xf is not None else []) if (k := int(x.get("numFmtId") or 0)) in own or 14 <= k <= 17 or k == 22}


def read_docx(b):
    z, w = _zip(b), "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    try:
        body = _xml(z, "word/document.xml")
    except (KeyError, ET.ParseError):
        raise Unreadable("This Word file could not be read.")
    out = []
    for p in body.iter(w + "p"):
        out.append("".join("\t" if x.tag == w + "tab" else "\n" if x.tag == w + "br" else x.text or "" for x in p.iter() if x.tag in (w + "t", w + "tab", w + "br")))
    return "\n".join(out)


def read_pdf(b):
    """[text of each page]."""
    import logging
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError
    logging.getLogger("pypdf").setLevel(logging.CRITICAL)
    try:
        r = PdfReader(io.BytesIO(b))
        if r.is_encrypted and not r.decrypt(""):
            raise Unreadable("This PDF needs a password. Save a copy without one and add that.")
        return [re.sub(r"[ \t]+", " ", p.extract_text() or "") for p in r.pages[:600]]
    except (PyPdfError, KeyError, TypeError, IndexError, RecursionError, AttributeError) as e:
        raise Unreadable("This PDF could not be read.") from e


def _decode(b):
    for enc in ("utf-8-sig", "utf-16" if b[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig", "cp1252"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            continue
    return b.decode("utf-8", "replace")


def read(name, b):
    """(pages of text, table rows or None)."""
    ext = "." + name.lower().rsplit(".", 1)[-1]
    if ext not in KINDS:
        raise Unreadable(f"{ext} files are not supported. Use PDF, Word (.docx), Excel (.xlsx), CSV, text or a saved web page.")
    if not b or len(b) > MAX:
        raise Unreadable("The file is empty or larger than 60 MB.")
    if ext == ".pdf":
        pages = read_pdf(b)
        if sum(map(len, pages)) < 40:
            raise Unreadable("This PDF is a scan with no readable text. Export it with text recognition first.")
        return pages, None
    if ext == ".docx":
        return [read_docx(b)], None
    if ext == ".xlsx":
        return None, read_xlsx(b)
    t = _decode(b)
    if ext in (".csv", ".tsv"):
        try:
            d = csv.Sniffer().sniff(t[:5000], ",;\t|")
        except csv.Error:
            d = csv.excel
        return None, [[c.strip() for c in r] for r in csv.reader(io.StringIO(t), d) if r]
    return [passages.clean(t) if ext in (".html", ".htm") else t], None


# ---------- understanding tables ----------
def number(x):
    x = re.sub(r"[$€£¥,%\s]", "", str(x))
    if re.fullmatch(r"\(.*\)", x):
        x = "-" + x[1:-1]
    try:
        return float(x)
    except ValueError:
        return None


FORMATS = ("%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y", "%b %d, %Y", "%B %d, %Y", "%d %b %Y", "%d-%b-%Y", "%m/%d/%y", "%d.%m.%Y", "%Y/%m/%d", "%Y%m%d")


def dates(xs):
    """Read a whole column with one format, so 03/04 is never read two ways. None if it is unclear."""
    xs = [re.sub(r"[T ]\d\d:\d\d.*$", "", x.strip()) for x in xs]
    ok = []
    for f in FORMATS:
        try:
            ds = [dt.datetime.strptime(x, f).date() for x in xs]
        except ValueError:
            continue
        if all(1950 < d.year and d <= dt.date.today() for d in ds):
            ok.append(ds)
    if not ok:
        return None
    if len(ok) > 1:              # day/month and month/day both fit: prices fall on weekdays
        week = [sum(d.weekday() < 5 for d in ds) / len(ds) for ds in ok]
        best = max(week)
        ok = [o for o, w in zip(ok, week) if w == best]
        if len({tuple(o) for o in ok}) > 1:
            return None
    return ok[0]


def _header(rows, want):
    """(row number, {wanted name: column}) for the first row holding every wanted heading."""
    for i, r in enumerate(rows[:25]):
        low, got = [re.sub(r"\s+", " ", c.lower().strip()) for c in r], {}
        for k, pat in want.items():
            j = next((j for j, c in enumerate(low) if re.fullmatch(pat, c)), None)
            if j is None:
                break
            got[k] = j
        else:
            return i, got
    return None, None


def prices(rows):
    """[(date, close)] when the table is a price history, else None."""
    i, h = _header(rows, {"date": r"date|time|timestamp|trade date", "close": r"close|close/last|closing price|price|last|last price|close price"})
    if h is None:
        return None
    got = [(r[h["date"]], number(r[h["close"]])) for r in rows[i + 1:] if len(r) > max(h.values())]
    got = [(d, v) for d, v in got if d and v and v > 0]
    if not got:
        return None
    ds = dates([d for d, _ in got])
    if not ds:
        raise Unreadable("The dates in this price file could be read as day/month or month/day. Save it with dates like 2026-12-30.")
    return sorted({d.isoformat(): v for d, (_, v) in zip(ds, got)}.items())


def wages(rows):
    """{occupation code: (jobs, median pay)} from the BLS national pay file."""
    i, h = _header(rows, {"code": r"occ_code", "jobs": r"tot_emp", "pay": r"a_median"})
    if h is None:
        return None
    out = {}
    for r in rows[i + 1:]:
        if len(r) > max(h.values()) and re.fullmatch(r"\d\d-\d{4}", r[h["code"]]) and number(r[h["pay"]]):
            out.setdefault(r[h["code"]], (number(r[h["jobs"]]), number(r[h["pay"]])))
    return out or None


def outlook(rows):
    """{occupation code: expected job growth in %} from the BLS ten-year projections file."""
    for i, r in enumerate(rows[:25]):
        low = [re.sub(r"\s+", " ", c.lower()) for c in r]
        code = next((j for j, c in enumerate(low) if "code" in c and ("matrix" in c or "occupation" in c)), None)
        pct = next((j for j, c in enumerate(low) if "employment change, percent" in c or "percent employment change" in c), None)
        if code is not None and pct is not None:
            out = {x[code]: number(x[pct]) for x in rows[i + 1:] if len(x) > max(code, pct) and re.fullmatch(r"\d\d-\d{4}", x[code]) and number(x[pct]) is not None}
            return out or None
    return None


def _table_text(rows):
    """Each row with its headings, so a passage makes sense by itself."""
    k = max(range(min(10, len(rows))), key=lambda i: sum(bool(c) and number(c) is None for c in rows[i]))
    head = rows[k]
    return "\n".join("; ".join(f"{head[j]}: {c}" if j < len(head) and head[j] else c for j, c in enumerate(r) if c) for r in rows[k + 1:20000])


# ---------- adding ----------
POST_COLUMN = re.compile(r"post|posts|text|full_text|tweet|content|commentary|sharecommentary|share commentary|message|body|caption|post (?:text|content|title)", re.I)


def split_posts(pages, rows):
    """Each saved post on its own: one table row, or text separated by blank lines."""
    if rows is not None:
        for i, r in enumerate(rows[:10]):
            j = next((j for j, c in enumerate(r) if POST_COLUMN.fullmatch(c.strip())), None)
            if j is not None:
                out = [x[j] for x in rows[i + 1:] if len(x) > j]
                break
        else:
            raise Unreadable("No column of posts was found. Name the column with the posts “Text”.")
    else:
        out = re.split(r"\n\s*(?:-{3,}|\*{3,}|_{3,})?\s*\n", "\n".join(pages).replace("\r", ""))
    out = [" ".join(x.split())[:1500] for x in out]
    return list(dict.fromkeys(x for x in out if len(x.split()) >= 4))[:500]


def add(name, b, about="", ticker="", posts=False):
    """Read a file and store it. `about` is what it concerns: a ticker, company, sector or technology, or blank for everything."""
    from . import analysis, market
    name = re.sub(r"[\x00-\x1f/\\]", " ", name)[-120:]
    sha = hashlib.sha256(b).hexdigest()
    old = db.one("SELECT name FROM doc WHERE sha=?", sha)
    if old:
        raise Unreadable(f"You already added this file as “{old['name']}”.")
    pages, rows = read(name, b)
    topic, label, notes = "", "everything", []
    if about.strip():
        t = analysis.resolve(about.strip()[:80])
        topic, label = t.topic, t.short if t.kind == "company" else t.name
        ticker = t.ticker if t.kind == "company" else ""
    kind = "text"
    if posts:
        kind, said = "posts", split_posts(pages, rows)
        if not said:
            raise Unreadable("No posts were found. Separate posts with a blank line.")
        notes = [f"{len(said)} post{'s' if len(said) > 1 else ''}, counted the next time a report on {label if topic else 'the market'} is made"]
        label = label if topic else "the market"
    elif rows is not None:
        if w := wages(rows):
            kind, notes = "pay", [f"National pay for {sum(not c.startswith('00') for c in w)} occupations"]
        elif o := outlook(rows):
            kind, notes = "outlook", [f"Ten-year job outlook for {len(o)} occupations"]
        elif p := prices(rows):
            if not ticker:
                raise Unreadable("This is a share price history. Say which company it is for, then add it again.")
            check_prices(ticker, p)
            kind, notes = "prices", [f"{len(p)} daily prices for {ticker}, {p[0][0]} to {p[-1][0]}"]
        else:
            pages = [_table_text(rows)] if len(rows) > 1 else []
            notes = [f"{len(rows)} rows"]
    db.run("INSERT INTO doc(sha,name,kind,topic,label,added,pages) VALUES(?,?,?,?,?,?,?)", sha, name, kind, topic, label, db.now(), len(pages or []))
    i = db.one("SELECT id FROM doc WHERE sha=?", sha)["id"]
    try:
        if kind == "prices":
            db.many("INSERT OR REPLACE INTO own_price VALUES(?,?,?,?)", [(market.symbol(ticker), d, v, i) for d, v in p])
        elif kind == "pay":
            db.many("INSERT OR REPLACE INTO occ_stat VALUES(?,?,?,?,?)", [(c, "jobs", j, "your BLS file", i) for c, (j, _) in w.items() if j] + [(c, "pay", v, "your BLS file", i) for c, (_, v) in w.items()])
        elif kind == "outlook":
            db.many("INSERT OR REPLACE INTO occ_stat VALUES(?,?,?,?,?)", [(c, "growth", v, "your BLS file", i) for c, v in o.items()])
        else:
            ps = [(1, x) for x in said] if posts else [(n, x) for n, pg in enumerate(pages, 1) for x in passages.split(pg)][:3000]
            if not ps:
                raise Unreadable("No readable text was found in this file.")
            vs = llm.embed([x for _, x in ps]) if llm.can_embed() else [None] * len(ps)
            db.many("INSERT INTO doc_passage VALUES(?,?,?,?,?)", [(i, k, n, x, v and array.array("f", v).tobytes()) for k, ((n, x), v) in enumerate(zip(ps, vs))])
            notes += [] if posts else [f"{len(ps)} passage{'s' if len(ps) > 1 else ''} ready for questions"]
    except Exception:
        remove(i)
        raise
    db.run("UPDATE doc SET note=? WHERE id=?", "; ".join(notes), i)
    return next(d for d in listing() if d["id"] == i)


def check_prices(ticker, p):
    """Refuse a file that plainly belongs to another company. Splits explain only whole multiples."""
    from . import market
    sec = dict((r["date"], r["price"]) for r in db.q("SELECT date,price FROM price WHERE symbol=?", market.symbol(ticker)))
    both = [v / sec[d] for d, v in p if sec.get(d)]
    if len(both) >= 3 and abs(st.median(both) - 1) > .03:
        raise Unreadable(f"These prices do not match the SEC's prices for {ticker} on the same days (they differ by {abs(st.median(both) - 1) * 100:.0f}%). Check the company, or whether the file is adjusted for dividends.")
    last = max(sec) if sec else None
    after = [v for d, v in p if last and d > last][:1]
    if not both and after and not .4 < after[0] / sec[last] < 2.5:
        raise Unreadable(f"These prices are far from the SEC's last price for {ticker} (${sec[last]:,.2f} on {last}). Check the company.")


def remove(i):
    for t, c in (("doc_passage", "doc"), ("own_price", "doc"), ("occ_stat", "doc"), ("doc", "id")):
        db.run(f"DELETE FROM {t} WHERE {c}=?", i)


def listing(topic=None):
    return [dict(r) for r in db.q("SELECT id,name,kind,topic,label,added,pages,note FROM doc" + ("" if topic is None else " WHERE topic IN('',?)") + " ORDER BY id DESC", *([] if topic is None else [topic]))]


def search(topic, question, k=4):
    """Passages from the user's files about this topic, or about everything."""
    late = db.q("SELECT rowid,body FROM doc_passage WHERE vec IS NULL LIMIT 3000")       # added while the AI was off
    if late and llm.can_embed():
        vs = llm.embed([r["body"] for r in late])
        db.many("UPDATE doc_passage SET vec=? WHERE rowid=?", [(array.array("f", v).tobytes(), r["rowid"]) for r, v in zip(late, vs)])
    rows = db.q("SELECT d.name,d.added,p.page,p.body,p.vec,p.doc,d.pages FROM doc_passage p JOIN doc d ON d.id=p.doc WHERE d.topic IN('',?) AND d.kind<>'posts'", topic)
    return [{"form": f"your file {r['name']}" + (f", page {r['page']}" if r["pages"] > 1 else ""), "date": r["added"][:10], "url": "", "body": r["body"]} for r in passages.rank(rows, question, k)]
