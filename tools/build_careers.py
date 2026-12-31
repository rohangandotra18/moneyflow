"""Builds moneyflow/data/careers.json.gz from public data, so resumes can be read without sending anything anywhere.

Usage: python tools/build_careers.py <folder>, which holds:
  onet/        text files of the O*NET database (onetcenter.org, CC BY 4.0)
  cipsoc.xlsx  major-to-occupation crosswalk (NCES)
  fos.csv      College Scorecard "Most Recent Cohorts, Field of Study" (US Department of Education)
  ny.csv       "Outcomes by major" (Federal Reserve Bank of New York)
"""
import base64, collections, csv, gzip, json, re, struct, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from moneyflow import documents, llm

# New York Fed major -> four-digit programme codes (a two-digit code covers what is not listed elsewhere)
NY = {"Agriculture": "0100 0101 0102 0103 0104 0107 0108 01", "Animal and Plant Sciences": "0105 0106 0109 0110 0111 0112 0113 0181 0183", "Environmental Studies": "03 3033 3035 3038", "Architecture": "04",
 "Ethnic Studies": "05", "Communications": "0901 0999 09", "Journalism": "0904", "Mass Media": "0907 1001 1002", "Advertising and Public Relations": "0909", "Information Systems & Management": "1104 1110 5212 1105 1109",
 "Computer Science": "11 3008 3070 3030 3031", "General Education": "1301", "Early Childhood Education": "", "Elementary Education": "1312", "Secondary Education": "", "Special Education": "1310", "Miscellaneous Education": "13",
 "General Engineering": "1401", "Aerospace Engineering": "1402", "Chemical Engineering": "1407 1443", "Civil Engineering": "1408 1433", "Computer Engineering": "1409", "Electrical Engineering": "1410 1447", "Industrial Engineering": "1435 1436",
 "Mechanical Engineering": "1419", "Miscellaneous Engineering": "14", "Foreign Language": "16", "Family and Consumer Sciences": "19", "English Language": "23", "Liberal Arts": "24", "Biology": "2601", "Biochemistry": "2602",
 "Miscellaneous Biological Science": "26", "Mathematics": "27 3049", "Interdisciplinary Studies": "30", "Nutrition Sciences": "1905 3019 5131", "Leisure and Hospitality": "31 5209", "Philosophy": "38", "Theology and Religion": "39",
 "Chemistry": "4005", "Earth Sciences": "4006", "Physics": "4008 4002", "Miscellaneous Physical Sciences": "40", "Psychology": "42 3017 3025 3010", "Criminal Justice": "43 4504", "Public Policy and Law": "22 4404 4405", "Social Services": "44",
 "Anthropology": "4502 4503", "Economics": "4506 5206", "Geography": "4507", "Political Science": "4510", "Sociology": "4511", "General Social Sciences": "45", "Construction Services": "5220 46 1510", "Art History": "", "Fine Arts": "5007 5001",
 "Performing Arts": "5003 5005 5009", "Commercial Art & Graphic Design": "5004 1003", "Health Services": "51", "Medical Technicians": "5110", "Nursing": "5138", "Pharmacy": "5120", "Treatment Therapy": "5123 5109 3105",
 "General Business": "5201", "Accounting": "5203", "Business Management": "5202 5207 5210", "Business Analytics": "5213 3071", "Marketing": "5214", "Finance": "5208", "International Affairs": "4509 3020", "History": "54",
 "Engineering Technologies": "15", "Miscellaneous Technologies": "41"}

# Occupation code prefix -> Indeed's job sectors. The longest prefix wins.
JOBS = {"11": "Management", "11-2": "Marketing", "11-2022": "Sales", "11-3021": "IT Infrastructure, Operations & Support", "11-3031": "Banking & Finance", "11-3051": "Production & Manufacturing", "11-3071": "Logistic Support", "11-3121": "Human Resources", "11-3111": "Human Resources", "11-3131": "Human Resources",
 "11-9021": "Construction", "11-9032": "Education & Instruction", "11-9033": "Education & Instruction", "11-9031": "Childcare", "11-9041": "Project Management", "11-9051": "Food Preparation & Service", "11-9081": "Hospitality & Tourism", "11-9111": "Medical Information", "11-9121": "Scientific Research & Development", "11-9151": "Community & Social Service",
 "13-1": "Project Management", "13-1071": "Human Resources", "13-1141": "Human Resources", "13-1151": "Human Resources", "13-1081": "Logistic Support", "13-1031": "Insurance", "13-1041": "Legal", "13-1111": "Management", "13-1161": "Marketing", "13-1121": "Hospitality & Tourism", "13-1023": "Logistic Support", "13-1051": "Construction",
 "13-2": "Banking & Finance", "13-2011": "Accounting", "13-2082": "Accounting", "13-2081": "Accounting", "13-2053": "Insurance", "15-1": "IT Systems & Solutions", "15-125": "Software Development", "15-1232": "IT Infrastructure, Operations & Support", "15-1231": "IT Infrastructure, Operations & Support", "15-1241": "IT Infrastructure, Operations & Support", "15-1244": "IT Infrastructure, Operations & Support", "15-1242": "Data & Analytics", "15-1243": "Data & Analytics", "15-1221": "Software Development",
 "15-2": "Data & Analytics", "15-2011": "Insurance", "17-1": "Architecture", "17-2": "Mechanical Engineering", "17-2051": "Civil Engineering", "17-2081": "Civil Engineering", "17-2071": "Electrical Engineering", "17-2072": "Electrical Engineering", "17-2061": "Electrical Engineering", "17-2112": "Industrial Engineering", "17-2111": "Industrial Engineering", "17-3": "Mechanical Engineering", "17-3023": "Electrical Engineering", "17-3022": "Civil Engineering", "17-3026": "Industrial Engineering", "17-3011": "Architecture",
 "19": "Scientific Research & Development", "19-3": "Social Science", "21": "Community & Social Service", "23": "Legal", "25": "Education & Instruction", "25-2011": "Childcare", "27": "Arts & Entertainment", "27-3": "Media & Communications", "27-4": "Media & Communications", "27-3031": "Marketing",
 "29-1": "Therapy", "29-102": "Dental", "29-1051": "Pharmacy", "29-1141": "Nursing", "29-115": "Nursing", "29-1161": "Nursing", "29-1171": "Nursing", "29-121": "Physicians & Surgeons", "29-122": "Physicians & Surgeons", "29-124": "Physicians & Surgeons", "29-1041": "Physicians & Surgeons", "29-1071": "Physicians & Surgeons", "29-1081": "Physicians & Surgeons", "29-1031": "Therapy", "29-2": "Medical Technician", "29-2052": "Pharmacy", "29-2061": "Nursing", "29-2072": "Medical Information", "29-9021": "Medical Information", "29-1292": "Dental", "29-1131": "",
 "31": "Medical Technician", "31-1": "Personal Care & Home Health", "31-2": "Therapy", "31-9091": "Dental", "33": "Security & Public Safety", "35": "Food Preparation & Service", "37": "Cleaning & Sanitation", "39": "Personal Care & Home Health", "39-9011": "Childcare", "39-6": "Hospitality & Tourism", "39-7": "Hospitality & Tourism",
 "41": "Sales", "41-2": "Retail", "41-1011": "Retail", "41-3021": "Insurance", "43": "Administrative Assistance", "43-3": "Banking & Finance", "43-3031": "Accounting", "43-4051": "Customer Service", "43-5": "Logistic Support", "47": "Construction", "49": "Installation & Maintenance", "51": "Production & Manufacturing", "53": "Driving", "53-2": "Aviation", "53-7": "Loading & Stocking", "53-1": "Logistic Support"}


def longest(table, code):
    return next((table[code[:n]] for n in range(len(code), 1, -1) if code[:n] in table), "")


def main(d):
    tsv = lambda n: csv.DictReader(open(d / "onet" / f"{n}.txt", encoding="utf-8"), delimiter="\t")
    occ = {}
    for r in tsv("Occupation Data"):
        c = r["O*NET-SOC Code"]
        if c.startswith("55"):
            continue
        o = occ.setdefault(c[:7], {"t": r["Title"], "d": r["Description"], "a": {}, "s": {}, "e": {}, "r": [], "k": {}, "tasks": [], "z": None})
        if not c.endswith(".00"):
            o["a"][r["Title"]] = 2
    by = lambda r: occ.get(r["O*NET-SOC Code"][:7])
    for r in tsv("Sample of Reported Titles"):
        if o := by(r): o["a"][re.sub(r"\s*\(.*?\)", "", r["Reported Job Title"])] = 2          # what people in the job call it
    for r in tsv("Job Titles"):
        if o := by(r): o["a"].setdefault(re.sub(r"\s*\(.*?\)", "", r["Job Title"]), 1)
    for r in tsv("Software Skills"):
        if o := by(r):
            v = 1 + (r["Hot Technology"] == "Y") + 2 * (r["In Demand"] == "Y")
            o["s"][r["Workplace Example"]] = max(v, o["s"].get(r["Workplace Example"], 0))
    for r in tsv("Education"):
        if r["Scale ID"] == "RL" and (o := by(r)):
            o["e"].setdefault(r["O*NET-SOC Code"], {})[int(r["Category"])] = float(r["Data Value"])
    for r in tsv("Job Zones"):
        if (o := by(r)) and (o["z"] is None or r["O*NET-SOC Code"].endswith(".00")): o["z"] = int(r["Job Zone"])
    for r in tsv("Related Occupations"):
        if o := by(r): o["r"].append((int(r["Index"]), r["Related O*NET-SOC Code"][:7]))
    for n in ("Knowledge", "Essential Skills", "Transferable Skills"):
        for r in tsv(n):
            if r["Scale ID"] == "IM" and (o := by(r)): o["k"][r["Element Name"]] = max(float(r["Data Value"]), o["k"].get(r["Element Name"], 0))
    for r in tsv("Task Statements"):
        if (o := by(r)) and r["Task Type"] == "Core": o["tasks"].append(r["Task"])
    codes = sorted(occ)
    text = [f"{occ[c]['t']}. {occ[c]['d']} " + " ".join(occ[c]["tasks"][:7]) for c in codes]
    vec = llm.embed([t[:1400] for t in text]); llm.stop()
    out = {}
    for c, v in zip(codes, vec):
        o, m = occ[c], max(map(abs, v))
        ed = next((e for k, e in sorted(o["e"].items())), {})
        cum = lambda n: round(sum(x for k, x in ed.items() if k <= n) / (sum(ed.values()) or 1), 2)
        out[c] = {"t": o["t"], "d": o["d"], "z": o["z"], "a": o["a"], "s": o["s"], "j": longest(JOBS, c),
                  "e": {"hs": cum(3), "as": cum(5), "ba": cum(7), "ma": cum(9)} if ed else None,         # share of workers needing no more than this
                  "r": [x for _, x in sorted(set(o["r"])) if x != c][:10], "k": [k for k, _ in sorted(o["k"].items(), key=lambda x: -x[1])[:8]],
                  "v": base64.b64encode(struct.pack(f"{len(v)}b", *(round(127 * x / m) for x in v))).decode()}
    # majors
    maj, one = {}, collections.defaultdict(list)
    num = lambda x: int(x) if x.isdigit() else None
    for r in csv.DictReader(open(d / "fos.csv", encoding="utf-8-sig")):
        if r["CREDLEV"] != "3":
            continue
        c = r["CIPCODE"].zfill(4)
        m = maj.setdefault(c, {"t": r["CIPDESC"].rstrip("."), "n": 0, "y4": None, "lo": None, "hi": None})
        m["n"] += num(r["IPEDSCOUNT2"]) or 0
        if num(r["EARN_MDN_4YR_NAT"]): m.update(y4=num(r["EARN_MDN_4YR_NAT"]), lo=num(r["EARN_P25_4YR_NAT"]), hi=num(r["EARN_P75_4YR_NAT"]))
        if num(r["EARN_MDN_1YR"]) and num(r["EARN_COUNT_WNE_1YR"]): one[c].append((num(r["EARN_MDN_1YR"]), num(r["EARN_COUNT_WNE_1YR"])))
    for c, xs in one.items():
        half, run = sum(n for _, n in xs) / 2, 0
        for v, n in sorted(xs):
            run += n
            if run >= half and sum(n for _, n in xs) >= 100:
                maj[c]["y1"] = v
                break
    ny = {r["Major"]: [float(r["Unemployment Rate"]), float(r["Underemployment Rate"]), int(r["Median Wage Early Career"]), int(r["Median Wage Mid-Career"])] for r in csv.DictReader(open(d / "ny.csv"))}
    assert set(NY) | {"Overall"} == set(ny), set(ny) ^ set(NY)
    fed = {code: k for k, v in NY.items() for code in v.split()}
    links, names = collections.defaultdict(collections.Counter), {}
    for r in documents.read_xlsx((d / "cipsoc.xlsx").read_bytes(), "CIP-SOC")[1:]:
        c, title, soc = r[0].replace(".", ""), r[1].rstrip("."), r[2]
        names[title] = c[:4]
        if soc in out: links[c[:4]][soc] += 1
    for c, m in maj.items():
        m["o"] = [s for s, _ in links[c].most_common(40)]
        m["f"] = longest(fed, c)
    pack = {"made": "2026-12-30", "occ": out, "maj": maj, "names": names, "ny": ny}
    raw = json.dumps(pack, ensure_ascii=False, separators=(",", ":")).encode()
    p = Path("moneyflow/data/careers.json.gz"); p.write_bytes(gzip.compress(raw, 9, mtime=0))
    print(len(out), "occupations", len(maj), "majors", sum(1 for m in maj.values() if m["y4"]), "with pay", sum(1 for m in maj.values() if m["o"]), "with jobs", sum(1 for m in maj.values() if m["f"]), "with Fed figures", p.stat().st_size // 1000, "KB",
          "no job sector:", [o["t"] for o in out.values() if not o["j"]])


if __name__ == "__main__":
    main(Path(sys.argv[1]))
