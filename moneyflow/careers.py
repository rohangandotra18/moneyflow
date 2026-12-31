"""Reads a resume and says how the job market looks for it. The resume never leaves this computer:
the only things requested from the internet are public tables and job boards, by occupation code or company name."""
import array, base64, csv, datetime as dt, functools, gzip, io, json, math, re, statistics as st, time
from concurrent.futures import ThreadPoolExecutor
from . import hires, config, db, llm, net, sources

INDEED = "https://raw.githubusercontent.com/hiring-lab/job_postings_tracker/master/US/job_postings_by_sector_US.csv"
NYFED = "https://www.newyorkfed.org/medialibrary/research/interactives/data/college-labor-market/college-labor-outcomes-by-major-data.csv"
LEVELS = ["hs", "as", "ba", "ma", "phd"]
LEVEL_NAME = {"hs": "High school", "as": "Associate degree", "ba": "Bachelor's degree", "ma": "Master's degree", "phd": "Doctorate or professional degree"}


@functools.lru_cache(1)
def pack():
    return json.loads(gzip.decompress(config.resource("moneyflow", "data", "careers.json.gz").read_bytes()))


# ---------- matching words ----------
DROP = set("senior sr junior jr lead principal staff intern internship interns co-op coop trainee entry level i ii iii iv part time full summer spring fall winter remote contract freelance head chief of the and for a an in at".split())


def _stem(w):
    for a, b in (("engineering", "engineer"), ("developing", "developer"), ("development", "developer"), ("accounting", "accountant"), ("consulting", "consultant"), ("nursing", "nurse"), ("teaching", "teacher"), ("analytics", "analyst"), ("analysis", "analyst"), ("recruiting", "recruiter"), ("designing", "designer")):
        if w == a:
            return b
    return w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w


def _title(t):
    ws = [w for w in re.findall(r"[a-z+#]+", t.lower().replace("co-op", "coop")) if w not in DROP]
    return " ".join(_stem(w) for w in ws)


@functools.lru_cache(1)
def titles():
    """{title: {occupation: weight}}. A title used by many occupations says little about any one of them."""
    out = {}
    for c, o in pack()["occ"].items():
        for t, w in [(o["t"], 3), *o["a"].items()]:
            k = _title(t)
            if k:
                d = out.setdefault(k, {})
                d[c] = max(w, d.get(c, 0))
    # Common titles the federal list files under other names
    for k, c in {"software engineer": "15-1252", "data engineer": "15-1243", "machine learning engineer": "15-2051", "ml engineer": "15-2051", "ai engineer": "15-2051", "human resources generalist": "13-1071", "human resources coordinator": "13-1071", "human resources assistant": "43-4161", "recruiter": "13-1071", "case manager": "21-1093", "investment banking": "13-2051", "private equity": "13-2051", "equity research": "13-2051", "associate consultant": "13-1111", "strategy": "13-1111", "finance": "13-2051", "accounting": "13-2011", "software": "15-1252", "legal": "23-2011", "human resources": "13-1071", "nursing": "29-1141", "journalism": "27-3023", "sales": "41-3091", "marketing": "13-1161", "digital marketing": "13-1161", "social media": "27-3031", "account manager": "41-4012", "sales development representative": "41-3091", "business development": "41-4012", "customer success manager": "41-3091", "brand ambassador": "41-9011", "camp counselor": "39-9032", "barista": "35-3023", "product design": "15-1255", "supply chain analyst": "13-1081", "logistics analyst": "13-1081", "research and development engineer": "17-2199", "clinical research coordinator": "11-9121", "special education teacher": "25-2058", "kindergarten teacher": "25-2012", "preschool teacher": "25-2011", "product manager": "11-2021", "registered nurse": "29-1141", "investment bank analyst": "13-2051",
                 "financial analyst": "13-2051", "business analyst": "13-1111", "data analyst": "15-2051", "data scientist": "15-2051", "ux designer": "15-1255", "staff accountant": "13-2011", "accountant": "13-2011", "mechanical engineer": "17-2141",
                 "electrical engineer": "17-2071", "graphic designer": "27-1024", "project manager": "13-1082", "teacher": "25-2031", "research": "", "analyst": "", "engineer": "", "manager": "", "designer": "", "developer": "", "consultant": "13-1111", "tutor": "25-3041", "editor": "27-3041", "writer": "27-3043", "reporter": "27-3023", "economist": "19-3011"}.items():
        if not c or c in pack()["occ"]:
            out[_title(k)] = {c: 3} if c else {}
    return {k: v for k, v in out.items() if v}


def match_title(line):
    """Jobs named in a line. The title usually stands apart from the employer, so try each part of the line in turn."""
    if g := re.search(r"(?i)\b(?:(1st|first|2nd|second|3rd|third|4th|fourth|5th|fifth|elementary)|(6th|sixth|7th|seventh|8th|eighth|middle school)|(9th|ninth|1[012]th|tenth|eleventh|twelfth|high school))[ -](?:grade |school )?(?:\w+ )?teacher\b", line):
        return {"25-2021" if g[1] else "25-2022" if g[2] else "25-2031": 1.0}
    parts = [x for x in re.split(r"\s[-–—|@•]\s|[,|\t(]|\s+at\s+", line) if x.strip()]
    for x in parts[:4] + [re.sub(r"(?i)\b(?:assistant|associate|specialist)\b", " ", x) for x in parts[:3]]:
        if m := _known(x):
            return m
    return {}


def _known(line, most=6):
    """{occupation: strength 0-1} for the longest known job title in some words."""
    ws = _title(line).split()
    for n in range(min(most, len(ws)), 0, -1):
        hits = {}
        for i in range(len(ws) - n + 1):
            k = " ".join(ws[i:i + n])
            d = titles().get(k)
            if d and (n > 1 or len(ws) <= 3):
                top, few = max(d.values()), sum(v == max(d.values()) for v in d.values())
                for c, w in d.items():
                    hits[c] = max(hits.get(c, 0), w / top / math.sqrt(few))
        if hits:
            return hits
    return {}


AMBIG = {"r", "c", "go", "word", "access", "swift", "rust", "blender", "unity", "concur", "ease", "impact", "vision", "apex", "prism", "origin", "aspect", "insight", "fusion", "focus", "express", "numbers", "pages", "keynote", "sketch", "canvas", "blackboard", "stripe", "square", "mint", "monday", "looker", "tableau", "atlas", "ruby", "spark", "chef", "puppet", "julia", "scratch", "excel", "outlook", "teams", "oracle", "sage", "slack", "zoom", "maple", "stata", "flash", "facebook", "box", "salesforce", "notion", "ada", "basic", "cobol", "assembly", "make", "spring", "react", "lens", "ansible", "snowflake"}
EXTRA = {"excel": "Microsoft Excel", "powerpoint": "Microsoft PowerPoint", "power bi": "Microsoft Power BI", "aws": "Amazon Web Services AWS software", "sql": "Structured query language SQL", "matlab": "The MathWorks MATLAB", "photoshop": "Adobe Photoshop", "illustrator": "Adobe Illustrator",
         "indesign": "Adobe InDesign", "solidworks": "Dassault Systemes SolidWorks", "autocad": "Autodesk AutoCAD", "revit": "Autodesk Revit", "spss": "IBM SPSS Statistics", "quickbooks": "Intuit QuickBooks", "javascript": "JavaScript", "gcp": "Google Cloud software", "html": "Hypertext markup language HTML",
         "css": "Cascading style sheets CSS", "azure": "Microsoft Azure software", "epic": "Epic Systems", "canva": "Canva", "sas": "SAS", "docker": "Docker", "kubernetes": "Kubernetes", "git": "Git", "github": "GitHub", "tensorflow": "TensorFlow", "pytorch": "PyTorch", "node.js": "Node.js", "react": "React", "java": "Oracle Java", "google sheets": "Google Sheets", "google analytics": "Google Analytics", "r": "R"}


@functools.lru_cache(1)
def software():
    """{name as written on a resume: official name}, and how telling each one is."""
    count, names = {}, {}
    for o in pack()["occ"].values():
        for s in o["s"]:
            count[s] = count.get(s, 0) + 1
    for s in count:
        k = re.sub(r"\s+(software|platform)$", "", s.lower())
        if len(k) > 1 or k in "rc":
            names[k] = s
        m = re.search(r"\s([A-Z][A-Z0-9/+]{1,7})(?:\s+software)?$", s)
        if m and count[s] > 3:
            names.setdefault(m[1].lower(), s)
    names |= {k: v for k, v in EXTRA.items() if v in count}
    n = len(pack()["occ"])
    return names, {s: math.log(1 + n / c) for s, c in count.items()}


def tool(s):
    """A short everyday name for a listed tool."""
    s = re.sub(r"\s+software$|^(?:Microsoft(?= [EPAVOT]\w+$)|Adobe|The MathWorks|Autodesk|Oracle(?= Java)) ", "", s)
    return {"Structured query language SQL": "SQL", "Amazon Web Services AWS": "AWS"}.get(s, s)


def find_software(text):
    names, _ = software()
    toks = [(m[0], m.start(), m.end()) for m in re.finditer(r"[A-Za-z][\w+#]*(?:\.[A-Za-z]\w*)*|[\d][\w]*", text)]
    out = {}
    for i in range(len(toks)):
        for n in range(min(5, len(toks) - i), 0, -1):
            a, b = toks[i][1], toks[i + n - 1][2]
            raw = text[a:b]
            if "\n" in raw or len(raw) > 60:
                continue
            k = re.sub(r"\s+", " ", raw.lower())
            if k in names and k not in ("reporting", "scheduling", "email", "database"):
                # A word that is also ordinary English counts only with a capital and next to a list mark
                around = text[max(0, a - 2):a] + text[b:b + 2]
                if k in AMBIG and not (raw[0].isupper() and re.search(r"[,;:|/•()\n]", around + ("\n" if a == 0 or b == len(text) else ""))):
                    continue
                out[names[k]] = out.get(names[k], 0) + 1
                break
    return out


# ---------- reading the resume ----------
HEAD = {"education": r"education|academic", "work": r"experience|employment|work history|internships?|career history", "skills": r"skills|technologies|tools|competenc|certification|licen[cs]es?", "projects": r"projects|research|publications", "other": r"summary|objective|profile|awards|honors|activities|leadership|volunteer|interests|references|languages|coursework"}
MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
SPAN = re.compile(rf"(?:({MONTH}|\d{{1,2}}/|spring|summer|fall|autumn|winter)?\s*,?\s*((?:19|20)\d\d))\s*(?:-|–|—|to|until)\s*(?:({MONTH}|\d{{1,2}}/|spring|summer|fall|autumn|winter)?\s*,?\s*((?:19|20)\d\d)|(present|current|now|today|ongoing))", re.I)
DEG = [("phd", r"\bph\.?\s?d\b|\bdoctor(?:ate| of)\b|\bj\.?d\.?(?=[\s,)]|$)|\bm\.d\.|\bmd\b(?=,|\s+(?:candidate|program|from))|\bpharm\.?\s?d\b|\bd\.?d\.?s\b|\bd\.?v\.?m\b|\bd\.?p\.?t\b|\bd\.o\.|\bjuris\b"), ("ma", r"\bmaster(?:'?s|’s)?\b(?!\s*card)|\bm\.?b\.?a\b|\bm\.s\.?|\bm\.a\.?(?=[\s,])|\bms\b(?=\s+(?:in|,)|,)|\bma\b(?=\s+in)|\bm\.?eng\b|\bm\.?ed\b|\bmsw\b|\bmph\b|\bmfa\b|\bmsn\b|\bmpa\b"),
       ("ba", r"\bbachelor(?:'?s|’s)?\b|\bb\.?\s?s\.?(?:c|n|e|w|ba)?\.?(?=[\s,:]|$)|\bb\.?a\.?(?=[\s,:]|$)|\bbba\b|\bb\.?eng\b|\bbfa\b|\bb\.?arch\b|\bundergraduate\b"), ("as", r"\bassociate(?:'?s|’s)?\s+(?:degree|of)\b|\ba\.a\.?s?\.?(?=[\s,])|\ba\.s\.(?=[\s,])|\baas\b|\bassociate(?:'s|’s)\b"), ("hs", r"high school|\bged\b|secondary school")]
ALIAS = {"computer science": "1107", "cs": "1107", "computer and information science": "1101", "information technology": "1101", "software engineering": "1409", "data science": "3070", "data analytics": "3071", "business administration": "5202", "business": "5201", "management": "5202", "finance": "5208", "accounting": "5203", "accountancy": "5203", "marketing": "5214",
         "economics": "4506", "econ": "4506", "psychology": "4201", "biology": "2601", "biological science": "2601", "chemistry": "4005", "physics": "4008", "mathematics": "2701", "math": "2701", "statistics": "2705", "english": "2301", "history": "5401", "political science": "4510", "government": "4510", "sociology": "4511", "nursing": "5138", "communication": "0901", "communications": "0901",
         "journalism": "0904", "graphic design": "5004", "mechanical engineering": "1419", "electrical engineering": "1410", "electrical and computer engineering": "1447", "civil engineering": "1408", "chemical engineering": "1407", "aerospace engineering": "1402", "biomedical engineering": "1405", "industrial engineering": "1435", "computer engineering": "1409", "environmental science": "0301", "philosophy": "3801",
         "music": "5009", "art": "5007", "fine art": "5007", "theatre": "5005", "theater": "5005", "elementary education": "1312", "secondary education": "1312", "education": "1301", "special education": "1310", "kinesiology": "3105", "exercise science": "3105", "public health": "5122", "social work": "4407", "criminal justice": "4301", "architecture": "0402", "supply chain management": "5202", "human resources": "5210", "human resource management": "5210",
         "international relations": "4509", "international business": "5211", "neuroscience": "2615", "biochemistry": "2602", "public policy": "4405", "hospitality management": "5209", "information systems": "5212", "management information systems": "5212", "cognitive science": "3025", "film": "5006", "anthropology": "4502", "geography": "4507", "geology": "4006", "linguistics": "1601", "liberal arts": "2401", "general studies": "2401", "construction management": "5220", "real estate": "5215", "entrepreneurship": "5207",
         "actuarial science": "5213", "sports management": "3105", "sport management": "3105", "food science": "0110", "animal science": "0109", "agriculture": "0100", "pre med": "2601", "spanish": "1609", "french": "1609", "japanese": "1603", "chinese": "1603", "german": "1605", "women and gender studies": "0502", "urban planning": "0403", "materials science and engineering": "1418", "materials science": "1418", "advertising": "0909", "public relations": "0909", "interior design": "5004", "fashion design": "5004", "dietetics": "5131", "nutrition": "3019", "biotechnology": "2612", "cybersecurity": "1110", "game design": "1108", "applied mathematics": "2703", "aviation": "4901"}


@functools.lru_cache(1)
def major_names():
    norm = lambda s: re.sub(r"\b(general|other|and related (?:services|sciences|fields))\b", "", re.sub(r"[^a-z ]", " ", s.lower()))
    out = {}
    for n, c in pack()["names"].items():
        bits = n.split("/")
        for part in [n, *(bits if len(bits) == 2 else [])]:
            k = " ".join(_plural(w) for w in norm(part).split() if w != "and")
            if len(k) > 5 and k not in ("science", "health", "technology", "technician", "service", "teaching", "administration", "research") and c in pack()["maj"]:
                out.setdefault(k, c)
    for c, m in pack()["maj"].items():
        out[" ".join(_plural(w) for w in norm(m["t"]).split() if w != "and")] = c
    return out | {" ".join(_plural(w) for w in k.split() if w != "and"): c for k, c in ALIAS.items()}


def _plural(w):
    return w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith(("ss", "ics", "us")) else w


def find_majors(text):
    """Programme codes named in some text, longest names first, minors left out."""
    found, names = {}, major_names()
    for line in re.split(r"\n|;|\|", text):
        cut = re.split(r"\bminors?\b", line, flags=re.I)[0] if not re.match(r"\s*(?:major|b)", line, re.I) else re.sub(r"\bminors?\b.*", "", line, flags=re.I)
        cut = re.sub(r"(?i)\b(?:college|school|department|institute|faculty) of [\w ,&]+?(?=,|$|\s{2}|\bb\.?[as]\b|bachelor|master)", " ", cut)
        cut = re.sub(r"(?i)\brelevant coursework.*|\bcourse ?work.*", " ", cut)
        ws = [_plural(w) for w in re.findall(r"[a-z]+", cut.lower().replace("&", " ")) if w != "and"]
        i = 0
        while i < len(ws):
            for n in range(min(8, len(ws) - i), 0, -1):
                k = " ".join(ws[i:i + n])
                c = names.get(k)
                if c and (n > 1 or len(k) > 2 and k not in ("art", "music", "film", "management", "business", "education") or re.search(rf"(?i)\b(?:in|of|major:?)\s+{k[:5]}", cut) or len(ws) == 1):
                    found.setdefault(c, len(found))
                    i += n - 1
                    break
            i += 1
    return list(found)


def _month(m, end):
    if not m:
        return 12 if end else 1
    m = m.lower().strip("/. ")
    if m.isdigit():
        return min(12, max(1, int(m)))
    if m[:3] in ("spr", "sum", "fal", "aut", "win"):
        return {"spr": (1, 5), "sum": (6, 8), "fal": (9, 12), "aut": (9, 12), "win": (12, 12)}[m[:3]][end]
    return ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"].index(m[:3]) + 1


def spans(text):
    """[(first month, last month)] as month counts."""
    now, out = dt.date.today(), []
    for m in SPAN.finditer(text):
        a = int(m[2]) * 12 + _month(m[1], 0)
        b = now.year * 12 + now.month if m[5] else int(m[4]) * 12 + _month(m[3], 1)
        if a <= b <= now.year * 12 + now.month + 1:
            out.append((a, b))
    return out


def parse(text):
    """What the resume says, by plain rules. Contact details are read past and never stored."""
    text = re.sub(r"[ \t]+", " ", text.replace("\r", "\n").replace("\u00a0", " "))
    sec, cur, part = {}, "top", {}
    for line in text.split("\n"):
        s = line.strip()
        if not s:
            continue
        if len(s) < 48 and len(s.split()) <= 5 and not SPAN.search(s):
            k = next((k for k, p in HEAD.items() if re.search(rf"(?i)\b(?:{p})\b", s) and (s.isupper() or s.istitle() or s.endswith(":") or len(s.split()) <= 3)), None)
            if k and not re.search(r"(?i)\b(?:engineer|teacher|manager|analyst|assistant|nurse|director|university|college)\b", s):
                cur = k
                continue
        sec.setdefault(cur, []).append(s)
    get = lambda k: "\n".join(sec.get(k, []))
    if not sec.get("work") and not sec.get("education"):
        sec = {"work": text.split("\n"), "education": [l for l in text.split("\n") if any(re.search(p, l, re.I) for _, p in DEG)], "skills": sec.get("skills", [])}
    edu = get("education") or "\n".join(l for l in text.split("\n") if any(re.search(p, l, re.I) for _, p in DEG))
    level = next((k for k, p in DEG if re.search(p, edu, re.I)), None)
    majors = find_majors(edu)
    today = dt.date.today()
    grad = [int(y) for y in re.findall(r"\b(20\d\d|19\d\d)\b", edu)]
    student = bool(re.search(r"(?i)expected|anticipated|candidate|in progress", edu)) and (not grad or max(grad) >= today.year) or bool(grad) and max(grad) > today.year
    jobs, last = [], None
    for l in sec.get("work", []):
        bullet = bool(re.match(r"\s*[•▪●\-–*◦‣·]", l))
        sp = spans(l)
        if not bullet and len(l) < 130:
            t = match_title(re.sub(SPAN, " ", re.sub(r"\(.*?\)", " ", l)))
            if t:
                last = {"title": re.sub(SPAN, "", l).strip(" ,|–—-\t")[:80], "occ": t, "span": sp[0] if sp else None, "intern": bool(re.search(r"(?i)\bintern|co-?op\b|trainee|assistant", l))}
                jobs.append(last)
                continue
        if sp and last and not last["span"]:
            last["span"] = sp[0]
    months = set()
    for j in jobs:
        if j["span"]:
            months |= set(range(j["span"][0], j["span"][1] + 1))
    if not jobs or not months:
        for a, b in spans(get("work")):
            months |= set(range(a, b + 1))
    return {"level": level, "majors": majors, "student": student, "jobs": jobs, "years": round(len(months) / 12, 1), "software": find_software(text), "sections": [k for k in sec if k != "top"], "text": text,
            "work": sec.get("work", []), "bullets": [l for v in sec.values() for l in v if re.match(r"\s*[•▪●\-–*◦‣·]", l)]}


# ---------- fit ----------
@functools.lru_cache(1)
def _vectors():
    out = {}
    for c, o in pack()["occ"].items():
        v = array.array("b", base64.b64decode(o["v"]))
        n = math.sqrt(sum(x * x for x in v))
        out[c] = [x / n for x in v]
    return out


def meaning(p):
    """{occupation: 0-1} by comparing what the resume describes with what each job involves."""
    if not llm.can_embed():
        return {}
    keep = [l for l in p["text"].split("\n") if len(l) > 25 and not re.search(r"@|https?:|linkedin|\(\d{3}\)|\d{3}-\d{4}", l, re.I)]
    chunks, cur = [], ""
    for l in keep:
        if len(cur) + len(l) > 500 and cur:
            chunks.append(cur); cur = ""
        cur += l + " "
    if cur:
        chunks.append(cur)
    if not chunks:
        return {}
    vs, occ = llm.embed(chunks[:24]), _vectors()
    raw = {}
    for c, o in occ.items():
        s = sorted((sum(a * b for a, b in zip(v, o)) for v in vs), reverse=True)
        raw[c] = sum(s[:4]) / len(s[:4])
    m, sd = st.mean(raw.values()), st.pstdev(raw.values()) or 1
    return {c: max(0, min(1, (v - m) / sd / 4)) for c, v in raw.items()}


@functools.lru_cache(500)
def _order(m):
    v = llm.embed([f"A job that uses a degree in {pack()['maj'][m]['t']}"])[0]
    return {c: sum(a * b for a, b in zip(v, o)) for c, o in _vectors().items()}


def _closest(m, codes):
    """The occupations a major leads to, nearest first. The government list they come from is in code order."""
    if not llm.can_embed():
        return codes
    s = _order(m)
    return sorted(codes, key=lambda c: -s.get(c, 0))


SPECIAL = re.compile(r"1[579]-|23-1|29-|25-[23]")       # work that normally needs a degree in the field


def fit(p):
    """[{code, fit 0-100, why}] for every occupation, best first."""
    occ, (_, rare) = pack()["occ"], software()
    T, now = {}, dt.date.today().year * 12 + dt.date.today().month
    for j in p["jobs"]:
        ago = (now - j["span"][1]) / 12 if j["span"] else 2
        dur = (j["span"][1] - j["span"][0] + 1) / 12 if j["span"] else .5
        w = (.5 + .5 * .85 ** ago) * min(1, .55 + .25 * dur) * (.75 if j["intern"] else 1)
        for c, s in j["occ"].items():
            T[c] = 1 - (1 - T.get(c, 0)) * (1 - min(.95, w * s))
    for c, s in list(T.items()):            # a neighbouring job is a partial match
        for r in occ[c]["r"][:6]:
            T[r] = max(T.get(r, 0), .35 * s) if r in occ else 0
    mine, S = {s: rare[s] for s in p["software"]}, {}
    if mine:
        norm = math.sqrt(sum(v * v for v in mine.values()))
        for c, o in occ.items():
            both = sum(mine[s] ** 2 * (1 + .5 * (o["s"][s] >= 3)) for s in mine if s in o["s"])
            if both:
                S[c] = both / norm / math.sqrt(sum(rare[s] ** 2 for s in o["s"]) + 60)
        top = max(S.values(), default=1)
        S = {c: v / top for c, v in S.items()}
    J = {}
    for k, m in enumerate(p["majors"][:2]):
        os_ = _closest(m, [c for c in pack()["maj"][m]["o"] if not c.startswith("25-1") or p["level"] == "phd"])
        for i, c in enumerate(os_):
            J[c] = max(J.get(c, 0), (1 - .3 * k) * (1 - .3 * i / len(os_)))
    M = meaning(p)
    told = sum(mine.values())             # Excel and Word alone say almost nothing about which job suits someone
    wt = {"T": .38 if p["jobs"] else 0, "S": .18 * min(1, told / 9), "J": (.30 if p["years"] < 3 or not p["jobs"] else .14) if J else 0, "M": .30 if M else 0}
    tot = sum(wt.values()) or 1
    out = []
    for c, o in occ.items():
        parts = {"T": T.get(c, 0), "S": S.get(c, 0), "J": J.get(c, 0), "M": M.get(c, 0)}
        v = sum(wt[k] * parts[k] for k in wt) / tot
        if (p["majors"] or p["jobs"]) and parts["J"] == 0 and parts["T"] < .3:        # nothing but similar wording
            v *= .5 if SPECIAL.match(c) and p["majors"] else .8
        if o["e"] and p["level"] in ("ba", "ma") and parts["T"] < .5:
            v *= .85 + .15 * o["e"][p["level"]]
        if o["t"].endswith("All Other"):
            continue                      # a leftover category, not a job anyone can aim for
        out.append({"code": c, "fit": round(100 * v, 1), "parts": {k: round(x, 2) for k, x in parts.items()}, "gate": ("study" if re.match("25-(?:1|9044)", c) and p["level"] != "phd" and T.get(c, 0) < .3 else gate(o, p)) or ("later" if c[:2] == "11" and p["years"] < 5 and T.get(c, 0) < .3 else "")})
    return sorted(out, key=lambda x: -x["fit"])


def gate(o, p):
    """'' if the usual education is met, 'study' if more is normally needed, 'below' if the job rarely asks for this much."""
    e, lv = o["e"], p["level"] or "hs"
    if lv == "phd":
        return "below" if o["z"] and o["z"] <= 3 else ""
    if e:
        if e[lv] < .3:
            return "study"
        if lv in ("ba", "ma") and e["as"] > .8:
            return "below"
    elif o["z"]:
        need = {1: "hs", 2: "hs", 3: "as", 4: "ba", 5: "ma"}[o["z"]]
        if LEVELS.index(need) > LEVELS.index(lv):
            return "study"
        if lv in ("ba", "ma") and o["z"] <= 2:
            return "below"
    return ""


# ---------- the market ----------
def hiring():
    """{job sector: openings now, a year ago and three months ago} from Indeed's published index (February 2020 = 100)."""
    t = net.fetch("Indeed Hiring Lab", INDEED, as_json=False, ttl=3 * 86400, validate=lambda t: t.startswith("date,jobcountry,indeed_job_postings_index"))
    d = {}
    for r in csv.DictReader(io.StringIO(t)):
        if r["variable"] == "total postings":
            d.setdefault(r["display_name"], {})[r["date"]] = float(r["indeed_job_postings_index"])
    out = {}
    for s, v in d.items():
        last = max(v)
        back = lambda n: v.get((dt.date.fromisoformat(last) - dt.timedelta(days=n)).isoformat())
        out[s] = {"date": last, "now": v[last], "quarter": back(91), "year": back(364), "line": [[k, v[k]] for k in sorted(v)[::14]]}
    return out


def majors_live():
    try:
        t = net.fetch("New York Fed majors", NYFED, as_json=False, ttl=30 * 86400, validate=lambda t: t.startswith("Major,Unemployment Rate"))
        return {r["Major"]: [float(r["Unemployment Rate"]), float(r["Underemployment Rate"]), int(r["Median Wage Early Career"]), int(r["Median Wage Mid-Career"])] for r in csv.DictReader(io.StringIO(t))}
    except (net.SourceError, ValueError, KeyError):
        return pack()["ny"]


WAGE = {"13": "pay", "11": "low", "15": "high", "01": "jobs"}


def pay(codes):
    """{occupation: {pay, low, high, jobs, year}}: the user's own BLS file first, then figures already fetched, then one BLS request.

    The BLS allows 25 requests a day without a key, so each answer is kept and one request covers a whole report."""
    out, own = {}, set()
    if not db.one("SELECT 1 FROM occ_stat WHERE what='asked'"):        # figures shipped with the app, so the first reports need no requests
        db.many("INSERT OR IGNORE INTO occ_stat VALUES(?,?,?,'BLS',NULL)", [tuple(x) for x in json.loads(config.resource("moneyflow", "data", "pay.json").read_text(encoding="utf-8"))])
    for r in db.q("SELECT code,what,value,source,doc FROM occ_stat ORDER BY doc IS NOT NULL"):       # the user's file is read last, so it wins
        if r["code"] in codes:
            out.setdefault(r["code"], {})[r["what"]] = str(int(r["value"])) if r["what"] == "year" else r["value"]
            if r["doc"] and r["what"] == "pay":
                own.add(r["code"])
    for c in own:
        out[c].pop("year", None)
    fresh = {r["code"] for r in db.q("SELECT code FROM occ_stat WHERE what='asked' AND value>?", time.time() - 120 * 86400)}
    key = config.load()["bls_key"]
    todo = [c for c in codes if "pay" not in out.get(c, {}) and c not in fresh]
    ids = {}
    for k, some in (("13", todo), ("11", codes[:3]), ("15", codes[:3]), ("01", codes[:3])):
        for c in some:
            if len(ids) < (50 if key else 25) and WAGE[k] not in out.get(c, {}) and (k == "13" or c not in own):
                ids[f"OEUN0000000000000{c.replace('-', '')}{k}"] = (c, WAGE[k])
    if ids and time.time() > (db.get_state("bls_wait", 0)[1] or 0):
        y = dt.date.today().year
        body = {"seriesid": sorted(ids), "startyear": str(y - 2), "endyear": str(y), **sources.bls_key()}
        try:
            j = net.fetch("BLS pay data", "https://api.bls.gov/publicAPI/v2/timeseries/data/", body=body, ttl=0, validate=sources.bls_ok, tries=2, keep=False)
        except net.SourceError:
            return out
        got = []
        for s in j["Results"]["series"]:
            if s["data"] and s["data"][0]["value"].replace(".", "").isdigit():
                c, n = ids[s["seriesID"]]
                got += [(c, n, float(s["data"][0]["value"])), (c, "year", float(s["data"][0]["year"]))]
        got += [(c, "asked", time.time()) for c, _ in ids.values()]
        db.many("INSERT OR REPLACE INTO occ_stat VALUES(?,?,?,'BLS',NULL)", got)
        for c, n, v in got:
            if n != "asked" and not (c in own and n == "year"):
                out.setdefault(c, {})[n] = str(int(v)) if n == "year" else v
    return out


def fill(most=12):
    """Collect everyone's pay figures a little at a time, so later reports need no requests. The BLS allows 25 requests a day without a key;
    this uses about half. Median pay comes first. Each figure is kept for a year, which is how often the BLS updates them."""
    if time.time() < (db.get_state("bls_wait", 0)[1] or 0):
        return 0
    today = dt.date.today().isoformat()
    used = db.get_state("bls_fill", None)[1] or {}
    n = used["n"] if used.get("day") == today else 0
    old, got, y = time.time() - 365 * 86400, 0, dt.date.today().year
    for k, what in WAGE.items():
        have = {r["code"] for r in db.q("SELECT code FROM occ_stat WHERE (what=? AND source='BLS') OR (what=? AND value>?)", what, "tried" + k, old)}
        if what == "pay":
            have -= {r["code"] for r in db.q("SELECT code FROM occ_stat WHERE what='year' AND source='BLS' AND value<?", y - 2)}
        todo = [c for c in sorted(pack()["occ"]) if c not in have]
        for i in range(0, len(todo), 25):
            if n >= most:
                return got
            ids = {f"OEUN0000000000000{c.replace('-', '')}{k}": c for c in todo[i:i + 25]}
            n += 1
            db.keep_state("bls_fill", {"day": today, "n": n})
            try:
                j = net.fetch("BLS pay data", "https://api.bls.gov/publicAPI/v2/timeseries/data/", body={"seriesid": sorted(ids), "startyear": str(y - 2), "endyear": str(y), **sources.bls_key()}, ttl=0, validate=sources.bls_ok, tries=1, keep=False)
            except net.SourceError:
                return got
            rows = [(c, "tried" + k, time.time()) for c in ids.values()]
            for s in j["Results"]["series"]:
                if s["data"] and s["data"][0]["value"].replace(".", "").isdigit():
                    c = ids[s["seriesID"]]
                    rows += [(c, what, float(s["data"][0]["value"])), (c, "year", float(s["data"][0]["year"]))]
                    got += 1
            db.many("INSERT OR REPLACE INTO occ_stat VALUES(?,?,?,'BLS',NULL)", rows)
    return got


def _change(a, b):
    return None if not a or not b else 100 * (a / b - 1)


def outlook(code, hire, wage, mid):
    """Market score 0-100: are openings growing, how plentiful are they against 2020, and does it pay."""
    h = hire.get(pack()["occ"][code]["j"])
    parts = []
    if h:
        y, q = _change(h["now"], h["year"]), _change(h["now"], h["quarter"])
        parts += [(.40, .5 + (y or 0) / 40), (.15, .5 + (q or 0) / 20), (.15, h["now"] / 200)]
    if wage.get("pay"):
        parts.append((.30, .5 + .5 * math.log2(wage["pay"] / mid)))
    if wage.get("growth") is not None:
        parts.append((.25, .5 + wage["growth"] / 30))
    if not parts:
        return None
    clip = lambda x: max(0, min(1, x))
    return round(100 * sum(w * clip(v) for w, v in parts) / sum(w for w, _ in parts))


US = re.compile(r"\b(?:United States|USA?|Remote|A[KLRZ]|C[AOT]|D[CE]|FL|GA|HI|I[ADLN]|K[SY]|LA|M[ADEINOST]|N[CDEHJMVY]|O[HKR]|PA|RI|S[CD]|T[NX]|UT|V[AT]|W[AIVY]|New York|San Francisco|Chicago|Boston|Seattle|Austin|Los Angeles)\b")


def openings(codes, years=0, student=False):
    """Open jobs whose titles match, from public company job boards. Only whole boards are requested, never a search for the person."""
    rows = [tuple(x) for x in json.loads(config.resource("moneyflow", "data", "boards.json").read_text(encoding="utf-8"))]
    rows += [(r["kind"], r["token"], r["name"]) for r in db.q("SELECT kind,token,name FROM found_source WHERE status IN('trial','kept') AND kind IN('greenhouse','lever','ashby','smartrecruiters')") if (r["kind"], r["token"]) not in {x[:2] for x in rows}]
    def one(r):
        try:
            return r[2], sources.read_board(r[0], r[1])[0]
        except (net.SourceError, KeyError, TypeError, AttributeError):
            return r[2], []
    out, read = [], 0
    with ThreadPoolExecutor(16) as ex:
        for name, jobs in ex.map(one, rows):
            read += bool(jobs)
            for t, _, url, date, place in jobs:
                low = t.lower()
                young = bool(re.search(r"\bintern(?:ship)?s?\b|co-?op\b|new grad|early career|campus", low))
                if young and not student and years >= 2 or re.search(r"\bintern(?:ship)?s?\b|co-?op\b", low) and not student:
                    continue
                if years < 4 and re.search(r"\b(?:senior|sr|staff|principal|lead|director|head|vp|manager|president|ii|iii|iv)\b", low) or years < 8 and re.search(r"\b(?:director|vp|president|head of)\b", low):
                    continue
                m = match_title(t)
                best = max(((v - .06 * codes.index(c), v, c) for c, v in m.items() if c in codes), default=None)
                if best and best[1] >= .5:
                    out.append({"title": t, "company": name, "url": url, "date": date, "place": place, "job": pack()["occ"][best[2]]["t"], "s": best[0] + .15 * (place.endswith(", us") or not re.search(r", [a-z]{2}$", place) and bool(US.search(place))) + .1 * young})
    out.sort(key=lambda o: o["date"], reverse=True)
    out.sort(key=lambda o: -round(o["s"], 1))
    seen, keep = {}, []
    for o in out:
        if seen.get(o["company"], 0) < 4:
            seen[o["company"]] = seen.get(o["company"], 0) + 1
            keep.append(o)
    return {"openings": keep[:30], "total": len(out), "boards": read}


# ---------- advice ----------
def review(p, targets):
    """Plain checks on the document itself."""
    out, b = [], p["bullets"]
    if len(b) >= 4:
        k = sum(bool(re.search(r"\d", x)) for x in b)
        if k / len(b) < .4:
            out.append(f"Only {k} of your {len(b)} bullet points include a number. Add results such as amounts, percentages or team size.")
    weak = [x for x in b if re.match(r"\W*(?:responsible for|helped|assisted|worked on|duties)", x, re.I)]
    if weak:
        out.append(f"{len(weak)} bullet point{'s start' if len(weak) > 1 else ' starts'} with a passive phrase such as “{re.sub(r'^\W+', '', weak[0])[:40].strip()}…”. Start with what you did.")
    if p["jobs"] and not any(j["span"] for j in p["jobs"]):
        out.append("No job dates could be read. Use a format like “Jun 2024 – Present”.")
    if "skills" not in p["sections"]:
        out.append("There is no clear Skills section, which screening software often looks for.")
    n = len(p["text"].split())
    if n > 1100 and p["years"] < 10:
        out.append(f"It is about {n:,} words. One page, roughly 400 to 600 words, is usual at your experience.")
    if n < 150:
        out.append("There is very little text, so these results are rough. Add what you did and which tools you used.")
    if not p["level"]:
        out.append("No degree or school level could be read, so education was not used.")
    return out


def gaps(codes, p):
    """Tools employers often ask for in the target jobs that the resume does not mention."""
    n = {}
    for i, c in enumerate(codes):
        for s, v in pack()["occ"][c]["s"].items():
            if v >= 3 and s not in p["software"] and not re.search(r"\b[a-z]{4,}(?: software| applications| [A-Z]{2,})?$", re.sub(r"\s+software$", "", s)) and s not in ("Reporting", "Microsoft Office", "Microsoft Outlook", "Microsoft Word", "Microsoft Windows", "Google Workspace"):
                n[s] = n.get(s, 0) + (len(codes) - i) * (v - 2)
    return [tool(s) for s, _ in sorted(n.items(), key=lambda x: -x[1])[:8]]


def major_row(c, ny, hire, jobs=None):
    m = pack()["maj"][c]
    f = ny.get(m["f"]) if m["f"] else None
    secs = {}
    for o in m["o"][:15]:
        if (s := pack()["occ"][o]["j"]) and not o.startswith("25-1"):
            secs[s] = secs.get(s, 0) + 1
    ch = [(_change(hire[s]["now"], hire[s]["year"]), n) for s, n in secs.items() if s in hire and hire[s]["year"]]
    return {"code": c, "name": m["t"], "grads": m["n"], "pay1": m.get("y1"), "pay4": m["y4"], "low": m["lo"], "high": m["hi"], "group": m["f"], "unemployed": f and f[0], "underemployed": f and f[1], "mid": f and f[3],
            "per_hire": hires.for_major(c, jobs), "trend": sum(a * n for a, n in ch) / sum(n for _, n in ch) if ch else None, "jobs": [pack()["occ"][o]["t"] for o in m["o"] if not o.startswith("25-1")][:8]}


def all_majors():
    try:
        hire = hiring()
    except net.SourceError:
        hire = {}
    ny = majors_live()
    jobs = hires.survey()
    rows = [major_row(c, ny, hire, jobs) for c in pack()["maj"]]
    return {"majors": sorted([r for r in rows if r["grads"] >= 20 or r["pay4"]], key=lambda r: -r["grads"]), "all": ny.get("Overall"), "trend_date": next(iter(hire.values()))["date"] if hire else None}


def report(text="", major="", progress=lambda *_: None):
    """The full answer for a resume, a major, or both."""
    p = parse(text) if text.strip() else {"level": "ba", "majors": [], "student": False, "jobs": [], "years": 0, "software": {}, "sections": [], "text": "", "work": [], "bullets": []}
    if major in pack()["maj"]:
        p["majors"] = [major] + [m for m in p["majors"] if m != major]
        p["level"] = p["level"] or "ba"
        if not text.strip():
            p["text"] = f"Studied {pack()['maj'][major]['t']}. Coursework and projects in {pack()['maj'][major]['t']}."
    if not p["majors"] and not p["jobs"] and not p["software"] and len(p["text"]) < 200:
        raise ValueError("There was not enough to go on. Add a resume with your jobs or studies, or pick a major.")
    progress("Comparing with 848 occupations")
    ranked = fit(p)
    ready = [r for r in ranked if not r["gate"]]
    top = ready[:14]
    study = [r for r in ranked if r["gate"] == "study" and not r["code"].startswith("25-1")][:3]
    progress("Reading hiring and pay figures")
    try:
        hire = hiring()
    except net.SourceError:
        hire = {}
    ny, jobs = majors_live(), hires.survey() if p["majors"] else None
    wage = pay([r["code"] for r in top + study])
    mid = 50_000 if not wage else max(40_000, st.median(w["pay"] for w in wage.values() if w.get("pay")) if any(w.get("pay") for w in wage.values()) else 50_000)
    def row(r):
        o, w = pack()["occ"][r["code"]], wage.get(r["code"], {})
        h = hire.get(o["j"])
        why = []
        if r["parts"]["T"] >= .4: why.append("you have done this kind of job")
        elif r["parts"]["T"] > .15: why.append("your past jobs are close to it")
        both = sorted((s for s in p["software"] if s in o["s"] and software()[1][s] > 1.2), key=lambda s: -o["s"][s] * software()[1][s])[:4]
        if both: why.append("you know " + ", ".join(map(tool, both)))
        if r["parts"]["J"] > 0: why.append("your major leads to it")
        if r["parts"]["M"] >= .5: why.append("what you describe is similar to the work")
        return {**{k: r[k] for k in ("code", "fit")}, "name": o["t"], "about": o["d"], "market": outlook(r["code"], hire, w, mid), "sector": o["j"], "openings_year": h and _change(h["now"], h["year"]), "openings_level": h and h["now"],
                **{k: w.get(k) for k in ("pay", "low", "high", "jobs", "growth", "year")}, "why": why}
    rows = [row(r) for r in top]
    best = max((r["fit"] for r in rows), default=1) or 1
    for r in rows:
        r["score"] = round(r["fit"] / best * (65 + .35 * (r["market"] if r["market"] is not None else 50)))      # a strong market cannot rescue a poor match
    rows.sort(key=lambda r: -r["score"])
    codes = [r["code"] for r in rows[:6]]
    lines = [{"sector": s, "points": hire[s]["line"], "now": hire[s]["now"], "year": _change(hire[s]["now"], hire[s]["year"]), "quarter": _change(hire[s]["now"], hire[s]["quarter"])} for s in dict.fromkeys(r["sector"] for r in rows[:6]) if s in hire]
    signals = sum([bool(p["jobs"]), len(p["software"]) >= 3, bool(p["majors"]), len(p["text"]) > 1200])
    out = {"kind": "career", "at": db.now(), "read": {"level": LEVEL_NAME.get(p["level"]), "student": p["student"], "majors": [pack()["maj"][m]["t"] for m in p["majors"][:3]], "years": p["years"], "jobs": [j["title"] for j in p["jobs"][:8]], "software": sorted(map(tool, p["software"]))[:30]} if text.strip() else None,
           "bets": rows, "study": [row(r) for r in study], "ahead": bool(study and top and study[0]["parts"]["J"] > 0 and study[0]["fit"] > 1.3 * top[0]["fit"]), "majors": [major_row(m, ny, hire, jobs) for m in p["majors"][:3]], "all": ny.get("Overall"), "gaps": gaps(codes[:3], p) if text.strip() else [], "review": review(p, codes) if text.strip() else [],
           "look_for": {"codes": codes, "years": p["years"], "student": p["student"]}, "trends": lines, "trend_date": next(iter(hire.values()))["date"] if hire else None, "pay_note": None if all(r.get("pay") for r in rows[:6]) else "limit" if time.time() < (db.get_state("bls_wait", 0)[1] or 0) else "missing", "confidence": ["low", "low", "medium", "high", "high"][signals]}
    out["findings"] = findings(out)
    return out


def findings(o):
    f, b = [], o["bets"]
    if b:
        a = b[0]
        s = f"Your best bet right now looks like {a['name']}" if o["confidence"] != "low" else f"A reasonable place to start is {a['name']}"
        f.append(s + (f": {'; '.join(a['why'][:2])}" if a["why"] else "") + ".")
        if a.get("pay"):
            f.append(f"Typical US pay there is ${a['pay']:,.0f} a year" + (f", from ${a['low']:,.0f} to ${a['high']:,.0f} for most people" if a.get("low") and a.get("high") else "") + f" ({a['year']}, all experience levels)." if a.get("year") else f"Typical US pay there is ${a['pay']:,.0f} a year.")
        rich = max((r for r in b[1:8] if r.get("pay") and r["fit"] >= .6 * a["fit"]), key=lambda r: r["pay"], default=None)
        if rich and a.get("pay") and rich["pay"] > 1.15 * a["pay"]:
            f.append(f"A better-paid option that still fits is {rich['name']}, at ${rich['pay']:,.0f}.")
    if o.get("ahead"):
        f.append(f"Your major points more strongly to {o['study'][0]['name']}, which usually needs further study.")
    for t in o["trends"][:3]:
        if t["year"] is not None:
            w = "about the same as" if abs(t["year"]) < 1.5 else f"{'up' if t['year'] > 0 else 'down'} {abs(t['year']):.0f}% on"
            f.append(f"US job ads in {t['sector']} are {w} a year ago, and {abs(t['now'] - 100):.0f}% {'above' if t['now'] >= 100 else 'below'} their level before the pandemic.")
    if o["majors"] and (h := o["majors"][0].get("per_hire")):
        w = "about the same as" if abs(h["ratio"] / h["all"] - 1) < .05 else "more than" if h["ratio"] > h["all"] else "fewer than"
        f.append(f"The industries that graduates in {h['field']} go into had about {h['ratio']:.1f} open jobs for each person hired in a month, {w} the {h['all']:.1f} across all US employers ({h['month']}{', the latest copy available' if h['stale'] else ''}).")
    for m in o["majors"][:1]:
        if m["unemployed"] is not None and o["all"]:
            f.append(f"Recent graduates in {m['group']} have {m['unemployed']:.1f}% unemployment, against {o['all'][0]:.1f}% for all recent graduates. {m['underemployed']:.0f}% work in jobs that do not usually need a degree.")
    return f
