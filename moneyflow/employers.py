"""Companies likely to employ graduates of each major.

The Census asks people their degree field and the industry they work in (American Community Survey). A company's likely number of
such graduates = its US staff x the share of its industry's workers who hold that degree. Resampling the survey answers and the
companies gives the ranges. These are estimates from size and industry, not counts of hires, and list only companies the app follows."""
import functools, gzip, json, random, re, statistics as st
from . import analysis, config, db

# Census degree fields for each major (CIP). Four digits win over two.
FIELD = {k: v.split() for k, v in {
    "01": "1100", "0101": "1101 1102", "0102": "1101 1100", "0103": "1101", "0104": "1104", "0106": "1105", "0109": "1103", "0105": "1103", "0110": "1104", "0111": "1105", "0112": "1106 1105", "0113": "1103 1107", "018": "1107 1103", "0199": "1199 1100",
    "03": "1303 1301", "0301": "1303 1301", "0305": "1302", "04": "1401", "0402": "1401", "0403": "5504 5402", "0410": "6207 6200", "05": "1501", "09": "1901", "0904": "1902", "0907": "1903", "0909": "1904", "0910": "1902 1903", "10": "2001",
    "11": "2100", "1102": "2101", "1103": "2101", "1104": "2105", "1107": "2102", "1108": "2100 2105", "1109": "2107", "1110": "2106", "12": "2201", "13": "2300", "1304": "2301 2300", "1310": "2310", "1311": "2303 2300", "1312": "2304 2307 2309 2312", "1313": "2305 2306 2308 2311 2313 2314", "1399": "2399",
    "14": "2400", "1402": "2401", "1403": "2402", "1404": "2403", "1405": "2404", "1406": "2413 5008", "1407": "2405", "1408": "2406", "1409": "2407", "1410": "2408", "1411": "2409", "1412": "2409", "1413": "2409", "1414": "2410", "1418": "2413 5008", "1419": "2414", "1420": "2415 2413", "1421": "2416", "1422": "2417", "1423": "2418", "1424": "2417", "1425": "2419", "1427": "2412 2407", "1428": "2499", "1432": "2413 2405", "1433": "2406 5601", "1435": "2412", "1436": "2412", "1437": "2412 3702", "1438": "2406", "1439": "2411 5004", "1440": "2405 2499", "1441": "2414 2408", "1442": "2414 2408", "1443": "2405 2402", "1444": "2405", "1445": "2402", "1447": "2408 2407", "1448": "2499 2414", "1499": "2499",
    "15": "2500 2599", "1501": "2599 2403", "1502": "2599 2406", "1503": "2502", "1504": "2502 2504", "1506": "2503", "1508": "2504", "1510": "5601", "1512": "2502 2107", "1514": "5102 2599", "1515": "2501", "16": "2601 2603", "1601": "2601", "1605": "2602", "1609": "2602", "1612": "2602 2601", "19": "2901", "1905": "4002 2901", "22": "3202", "23": "3301", "2313": "3302", "24": "3401 3402", "25": "3501 3301",
    "26": "3600", "2602": "3601 3603", "2603": "3602 3600", "2604": "3603 3600", "2605": "3606", "2607": "3609", "2608": "3605 3600", "2609": "3608", "2610": "3607 3601", "2611": "3699 3702", "2612": "3601 3603", "2613": "3604 3600", "2615": "3611", "2699": "3699", "27": "3700", "2703": "3701", "2705": "3702", "2706": "3702", "28": "3801 5301", "29": "3801 5301", "30": "4000", "3001": "5098 3600", "3005": "1501 5505", "3008": "4005 2102", "3010": "4006", "3011": "4007 5403", "3013": "3402", "3014": "6006", "3015": "4007 5402", "3016": "6201 2102", "3017": "4007 5200", "3018": "5098", "3019": "4002", "3020": "4001", "3021": "1501 3402", "3022": "3402", "3023": "4001 1501", "3025": "4006", "3026": "1501 3402", "3027": "3600", "3028": "4007", "3029": "5006 5901", "3030": "4005 2102", "3031": "2105 2102", "3032": "5006", "3033": "1301", "3035": "5002 1301", "3036": "3402 2601", "3037": "6004", "3038": "5005 5004", "3039": "5501 2102", "3041": "5005 1301", "3042": "5004 5502", "3044": "5504 1301", "3046": "6402 5506", "3047": "2601 5502", "3048": "2601 2102", "3049": "5501 3700", "3051": "5506 5501 4801", "3052": "3301 2105", "3070": "4009 3702 2102", "3071": "4009 3702 6212",
    "31": "4101", "32": "3401", "33": "3401", "34": "6100 4101", "36": "4101", "37": "3401", "38": "4801", "39": "4901", "40": "5000 5098", "4002": "5001 5007", "4004": "5002", "4005": "5003", "4006": "5004", "4008": "5007", "4010": "5008 2413", "4011": "5007", "41": "5102 3699", "42": "5200", "4227": "5200", "4228": "5202 5203 5200", "4299": "5299", "43": "5301", "44": "5403", "4404": "5401", "4405": "5402", "4407": "5404",
    "45": "5500", "4502": "5502", "4503": "5502", "4504": "5503", "4505": "5507 5599", "4506": "5501", "4507": "5504", "4509": "5505", "4510": "5506", "4511": "5507", "4512": "5504 5500", "4513": "5507 5502", "4515": "5504 5502", "4599": "5599 5500", "46": "5601", "47": "5701 2504", "48": "5701 2503", "49": "5901", "50": "6000", "5001": "6003", "5002": "6007 6099", "5003": "6001 6003", "5004": "6004", "5005": "6001", "5006": "6005", "5007": "6000 6007 6006", "5009": "6002", "5010": "6099 6200", "5099": "6099",
    "51": "6199 6100", "5100": "6100", "5102": "6102", "5104": "6106", "5105": "6106", "5106": "6104 6105", "5107": "6103", "5108": "6104", "5109": "6105 6109", "5110": "6105", "5111": "6106", "5112": "6106", "5115": "5203 5404", "5118": "6104 6105", "5120": "6108", "5122": "6110", "5123": "6109", "5127": "6212 6103", "5131": "4002", "5138": "6107", "5139": "6107", "52": "6200", "5202": "6203", "5203": "6201", "5204": "6203", "5205": "6200 1901", "5206": "6205", "5207": "6203 6200", "5208": "6207", "5209": "6211", "5210": "6209", "5211": "6210", "5212": "6212", "5213": "6202 3702 6204", "5214": "6206", "5215": "6207 6200", "5216": "6201", "5217": "6202 6207", "5218": "6206", "5219": "6206", "5220": "5601", "5221": "6212 2107", "5299": "6299", "53": "3401", "54": "6402"}.items()}


def fields(major):
    return FIELD.get(major) or FIELD.get(major[:3]) or FIELD.get(major[:2]) or ["3401"]


# Census industries for each SEC industry code (SIC), as (first, last, Census industries). The first match wins.
SIC = [(100, 199, "0170"), (200, 299, "0180"), (700, 799, "0290"), (800, 899, "0190"), (1000, 1099, "0390"), (1200, 1299, "0380"), (1311, 1311, "0370"), (1380, 1389, "0490"), (1400, 1499, "0470"), (1500, 1799, "0770"),
       (2000, 2000, "1290 1070 1090"), (2010, 2015, "1180"), (2020, 2029, "1170"), (2030, 2039, "1090"), (2040, 2049, "1070"), (2050, 2059, "1270"), (2060, 2069, "1080"), (2070, 2079, "1070"), (2080, 2089, "1370"), (2090, 2099, "1280"), (2100, 2199, "1390"), (2270, 2279, "1570"), (2200, 2299, "1480"), (2300, 2399, "1691"), (2400, 2449, "3770 3780"), (2450, 2459, "3790"), (2460, 2499, "3875"), (2500, 2599, "3895"),
       (2600, 2649, "1870"), (2650, 2659, "1880"), (2660, 2699, "1890"), (2711, 2711, "6471"), (2712, 2749, "6481"), (2750, 2799, "1990"), (2820, 2829, "2170"), (2830, 2836, "2190"), (2840, 2849, "2280"), (2850, 2859, "2270"), (2870, 2879, "2180"), (2800, 2899, "2290"), (2911, 2911, "2070"), (2900, 2999, "2090"), (3011, 3011, "2380"), (3021, 3021, "1770"), (3080, 3089, "2370"), (3000, 3099, "2390"), (3140, 3149, "1770"), (3100, 3199, "1790"),
       (3200, 3231, "2490"), (3240, 3249, "2570"), (3270, 3275, "2570"), (3250, 3269, "2480"), (3280, 3299, "2590"), (3330, 3334, "2680"), (3357, 3357, "3490"), (3350, 3359, "2690"), (3340, 3349, "2690"), (3360, 3369, "2770"), (3300, 3399, "2670"), (3420, 3429, "2790"), (3430, 3430, "2470"), (3440, 3449, "2870"), (3410, 3419, "2870"), (3450, 3459, "2880"), (3460, 3469, "2780"), (3470, 3479, "2890"), (3480, 3489, "2970"), (3490, 3499, "2980"),
       (3510, 3519, "3180"), (3520, 3529, "3070"), (3530, 3537, "3080"), (3540, 3549, "3170"), (3570, 3579, "3365"), (3580, 3589, "3095"), (3500, 3599, "3291"), (3630, 3639, "3470"), (3650, 3669, "3370"), (3670, 3679, "3390"), (3600, 3699, "3490"), (3710, 3716, "3570"), (3720, 3728, "3580"), (3730, 3739, "3680"), (3743, 3743, "3670"), (3760, 3769, "3590"), (3700, 3799, "3690"), (3840, 3859, "3960"), (3800, 3839, "3380"), (3940, 3949, "3970"), (3900, 3999, "3980"),
       (4000, 4099, "6080"), (4100, 4199, "6180"), (4220, 4229, "6390"), (4200, 4219, "6170"), (4400, 4499, "6090"), (4513, 4513, "6380"), (4500, 4529, "6070"), (4580, 4589, "6290"), (4600, 4699, "6270"), (4700, 4729, "7670"), (4730, 4799, "6290"), (4812, 4812, "6690"), (4813, 4822, "6680"), (4830, 4849, "6671"), (4890, 4899, "6690"), (4911, 4911, "0570"), (4991, 4991, "0570"), (4922, 4923, "6270"), (4924, 4925, "0580"), (4930, 4939, "0590"), (4940, 4949, "0670"), (4950, 4959, "7790"), (4900, 4999, "0590"),
       (5010, 5015, "4070"), (5020, 5023, "4080"), (5030, 5039, "4090"), (5045, 5047, "4170"), (5050, 5059, "4180"), (5060, 5069, "4195"), (5070, 5079, "4265"), (5080, 5085, "4270"), (5000, 5099, "4290"), (5110, 5119, "4370"), (5120, 5122, "4380"), (5130, 5139, "4390"), (5140, 5149, "4470"), (5150, 5159, "4480"), (5170, 5179, "4490"), (5180, 5189, "4560"), (5190, 5191, "4570"), (5100, 5199, "4580"),
       (5200, 5299, "4871"), (5300, 5311, "5382"), (5312, 5399, "5392"), (5400, 5499, "4971"), (5500, 5529, "4670"), (5530, 5539, "4691"), (5540, 5549, "5090"), (5550, 5599, "4681"), (5600, 5699, "5171"), (5731, 5734, "4796"), (5700, 5799, "4771"), (5800, 5899, "8680"), (5910, 5919, "5071"), (5940, 5949, "5276"), (5960, 5969, "5581 6390"), (5980, 5989, "5680"), (5900, 5999, "5581"),
       (6000, 6029, "6871"), (6030, 6069, "6881"), (6080, 6089, "6871"), (6090, 6199, "6890"), (6200, 6299, "6970"), (6410, 6419, "6992"), (6300, 6399, "6991"), (6530, 6539, "7071 7072"), (6500, 6599, "7071"), (6794, 6794, "7190"), (6798, 6798, "7071"), (6700, 6799, "6970"),
       (7000, 7099, "8660"), (7200, 7299, "9090"), (7310, 7319, "7470"), (7320, 7329, "7590"), (7340, 7349, "7690"), (7350, 7359, "7190"), (7360, 7369, "7580"), (7372, 7372, "6490"), (7374, 7374, "6695"), (7370, 7370, "6781 7380"), (7371, 7379, "7380"), (7380, 7382, "7680"), (7389, 7389, "7780 7390"), (7300, 7399, "7780"), (7510, 7519, "7080"), (7500, 7599, "8770"), (7810, 7829, "6570"), (7841, 7841, "6671"), (7800, 7899, "6570"), (7900, 7999, "8590"),
       (8000, 8019, "7970"), (8050, 8059, "8270"), (8060, 8069, "8191"), (8070, 8079, "8180"), (8080, 8089, "8170"), (8090, 8099, "8090"), (8100, 8199, "7270"), (8200, 8299, "7870 7880"), (8300, 8399, "8370"), (8710, 8713, "7290"), (8720, 8729, "7280"), (8730, 8739, "7460"), (8740, 8749, "7390"), (8700, 8799, "7280")]
# When a company has no usable code
SECTOR = {"Software & internet": "6490 7380", "Industrials": "3291", "Energy": "0370 2070", "Pharma & biotech": "2190", "Banks & lenders": "6871", "Business services": "7390", "Consumer & retail": "5581", "Utilities": "0590", "Mining & metals": "0390", "Health care": "8191", "Materials": "2290",
          "Travel, dining & leisure": "8660", "Semiconductors": "3390", "Insurance": "6991", "Food, drink & tobacco": "1290", "Transport": "6290", "Hardware & electronics": "3365", "Media & telecom": "6671", "Investment firms": "6970", "Autos": "3570", "Real estate": "7071", "Aerospace & defense": "3580", "Construction & homebuilding": "0770"}
OWN = {"SCI": "9080", "VSTS": "9070", "UNF": "9070", "HRB": "7280", "YELP": "6781", "AMZN": "5581 6390 6695", "V": "6890", "MA": "6890", "ACN": "7380 7390", "UBER": "6190 6781", "LYFT": "6190 6781", "DASH": "6380 6781", "ABNB": "6781 7670", "GE": "3580", "MMM": "3980", "HON": "3580 3380", "PYPL": "6890 6695", "SHOP": "6490", "BRK-B": "6991 6080", "DIS": "6671 8590", "CVS": "5071 6991"}


OFFSHORE = [.06, .09, .12, .12, .15, .25]        # big IT services firms: Cognizant reports 12% of its staff in North America; the rest is a cautious spread
GLOBAL_IT = {"ACN", "G", "DXC", "EPAM", "IBM", "KD", "EXLS", "GDYN", "TTEC", "CNXC", "TASK"}
AT_HOME = {"Utilities", "Health care", "Real estate", "Construction & homebuilding", "Banks & lenders", "Consumer & retail", "Transport"}
MOSTLY = [.8, .9, .95, 1, 1, 1]                 # these rarely split their staff by country, because nearly all of it is in the US
ABROAD = {"PM"}                                  # based in the US, but nearly all staff and sales are elsewhere
DATED = re.compile(r"(?:as of|at|on) (?:the end|year|(?:january|february|march|april|may|june|july|august|september|october|november|december) \d)", re.I)


def industries(ticker, sic, sector):
    if ticker in OWN:
        return OWN[ticker].split()
    sic = int(sic or 0)
    return next((c for a, b, c in SIC if a <= sic <= b), None if sic in range(1, 10000) and not sector else SECTOR.get(sector, "")).split() if sic or sector else []


@functools.lru_cache(1)
def pack():
    with gzip.open(config.resource("moneyflow", "data", "fields.json.gz"), "rt", encoding="utf-8") as f:
        return json.load(f)


UNEVEN = 2.2         # survey answers carry uneven weights; with this the 80% ranges from one half of the survey held for about 80% of the other half
FEW = 20             # survey answers' worth of weight given to related fields, so a small field is not ruled by a handful of people
DRAWS = 400


@functools.lru_cache(16)
def spread(codes):
    """{industry: (graduates in degree-level jobs, people asked behind that figure)} for one or more degree fields, plus the total."""
    F = pack()["fod"]
    n, w = {}, {}
    for f in codes:
        for i, (a, b) in F[f]["i"].items():
            n[i], w[i] = n.get(i, 0) + a, w.get(i, 0) + b
    near, everyone = {}, {}
    for f, v in F.items():
        for i, (a, _) in v["i"].items():
            everyone[i] = everyone.get(i, 0) + a
            if f[:2] in {c[:2] for c in codes}:
                near[i] = near.get(i, 0) + a
    N, W, G, E = sum(n.values()), sum(w.values()), sum(near.values()) or 1, sum(everyone.values())
    out = {}
    for i in pack()["ind"]:
        k = n.get(i, 0) + FEW * (.8 * near.get(i, 0) / G + .2 * everyone.get(i, 0) / E)
        if k:
            seen = w[i] / n[i] if n.get(i) else W / max(N, 1)         # people each answer stands for
            out[i] = (k * seen * N / (N + FEW), k)
    return out, N


def _sales(cik):
    end = analysis.last_end(cik)
    if not end:
        return None, None, None
    rows = analysis.sec.fact_rows(cik, "revenue")
    now = analysis.ttm(rows, "revenue", end)
    old = analysis.ttm(rows, "revenue", (analysis.D(end) - analysis.dt.timedelta(days=364)).isoformat())
    return now, old, end


def companies():
    """Every followed company that files US annual reports, with its size and its share of its market. Kept until the figures change."""
    key = [db.one("SELECT count(*) n, max(filed) f FROM fact")[k] for k in ("n", "f")] + [6, db.one("SELECT count(people) n FROM staff")["n"]]
    old = db.get_state("employers", None)[1]
    if old and old["key"] == key:
        return old["rows"]
    out = []
    for c in analysis.known_companies():
        ind = industries(c["ticker"], c["sic"], c["sector"])
        s = db.one("SELECT * FROM staff WHERE cik=?", c["cik"])
        if not ind or not s:                      # foreign companies rarely say how many people they employ in the US
            continue
        now, before, end = _sales(c["cik"])
        out.append({"cik": c["cik"], "ticker": c["ticker"], "name": c["name"], "sector": c["sector"], "ind": ind, "sales": now if now and now > 0 else None, "end": end,
                    "grow": 100 * (now / before - 1) if now and before and before > 0 and now > 0 else None, "people": s["people"], "home": s["home"], "filed": s["filed"], "line": s["line"], "usd": c["currency"] in (None, "", "USD")})
    per = {}                                      # sales for each worker
    for r in out:
        if r["people"] and r["sales"] and r["usd"]:
            for k in (r["ind"][0], r["sector"]):
                per.setdefault(k, []).append(r["sales"] / r["people"])
    pace = lambda r: next((st.median(per[k]) for k in (r["ind"][0], r["sector"]) if len(per.get(k, ())) >= 5), None)
    for r in out:                                 # a headcount far out of line with sales was probably misread
        if r["people"] and r["sales"] and r["usd"] and (p := pace(r)) and r["sales"] > 2e8 and not 1 / 6 < r["sales"] / r["people"] / p < 6:
            if r["people"] >= 5000 and DATED.search(r["line"] or ""):
                continue                          # stated outright, so the company is simply unusual (Nvidia, McKesson)
            r["people"] = r["home"] = None
    out = [r for r in out if r["ticker"] not in ABROAD]
    share = {}                                    # the part of staff in the US, where reports say
    for r in out:
        if r["people"] and r["home"]:
            share.setdefault(r["sector"], []).append(r["home"] / r["people"])
    every = [x for v in share.values() for x in v]
    def peers(r):
        """US shares of staff at companies like this one, to stand in for a report that gives only a worldwide figure."""
        if r["ticker"] in GLOBAL_IT:
            return OFFSHORE
        if r["sector"] in AT_HOME and r["ticker"] != "AMZN" and not re.search(r"world|global|countries|international", r["line"] or "", re.I):
            return MOSTLY
        return share[r["sector"]] if len(share.get(r["sector"], ())) >= 5 else every or [1]
    market = {}
    for r in out:
        if r["sales"] and r["usd"]:
            for k in (r["ind"][0], r["sector"]):
                market.setdefault(k, []).append(r["sales"])
    keep = []
    for r in out:
        r["how"] = "report" if r["people"] else "sales"
        if not r["people"]:
            p = pace(r)                           # no clear headcount in the report: size it from sales
            if not p or not r["sales"] or not r["usd"]:
                continue
            r["people"] = round(r["sales"] / p)
        r["peers"] = None if r["home"] else sorted(round(x, 3) for x in peers(r))
        r["us"] = r["home"] or round(r["people"] * st.median(r["peers"]))
        del r["line"]
        r["us_known"] = bool(r["home"])
        k = r["ind"][0] if len(market.get(r["ind"][0], ())) >= 5 else r["sector"]           # a market of one or two followed companies says nothing
        r["market"] = 100 * r["sales"] / sum(market[k]) if r["sales"] and r["usd"] and len(market[k]) >= 5 else None
        r["market_of"] = pack()["ind"][k][0].split("-", 1)[1] if k != r["sector"] else k
        keep.append(r)
    here = {}
    for r in keep:
        for i in r["ind"]:
            here[i] = here.get(i, 0) + r["us"] / len(r["ind"])
    for r in keep:                                # followed companies cannot employ more people than the whole industry has
        r["parts"] = [(i, r["us"] / len(r["ind"]) / max(pack()["ind"][i][1], here[i])) for i in r["ind"] if pack()["ind"][i][1]]
    db.keep_state("employers", {"key": key, "rows": keep})
    return keep


def _range(v, lo=.1, hi=.9):
    v = sorted(v)
    return [v[int(lo * (len(v) - 1))], v[int(hi * (len(v) - 1))]]


def for_major(major, most=150, seed=7):
    """The likely employers of one major, biggest first, with 80% ranges from resampling."""
    codes, cos = tuple(fields(major)), companies()
    if len(cos) < 100:
        return None
    sp, asked = spread(codes)
    ind = pack()["ind"]
    usual = sum(w for w, _ in sp.values()) / sum(v for _, v in ind.values())
    rows = []
    for c in cos:
        parts = [(i, k) for i, k in c["parts"] if i in sp]
        n = sum(sp[i][0] * k for i, k in parts)
        if n > 0:
            rows.append({**c, "n": n, "parts": parts, "fit": sum(sp[i][0] / ind[i][1] for i, _ in parts) / len(parts) / usual})
    rows.sort(key=lambda r: (r["fit"] < 1, -r["n"]))       # first the industries that employ this field more than most
    top = rows[:max(100, min(most, sum(r["fit"] >= 1 for r in rows)))]
    rnd = random.Random(seed)
    used = {i for r in top for i, _ in r["parts"]}
    draws, place = [[] for _ in top], [0] * len(top)
    for _ in range(DRAWS):
        # survey: redraw each industry's answers; headcount: allow for the US share and staff figures being rough
        pull = {i: rnd.gammavariate(sp[i][1] / UNEVEN, UNEVEN / sp[i][1]) for i in used}
        vals = []
        for r in top:
            rough = .05 if r["how"] == "report" else .5
            home = 1 if r["us_known"] else rnd.choice(r["peers"]) / st.median(r["peers"])
            vals.append(sum(sp[i][0] * pull[i] * k for i, k in r["parts"]) * home * rnd.lognormvariate(0, rough))
        for j, v in enumerate(vals):
            draws[j].append(v)
        for j in sorted(range(len(top)), key=lambda j: -vals[j])[:25]:
            place[j] += 1
    for j, r in enumerate(top):
        r["low"], r["high"] = _range(draws[j])
        r["top25"] = 100 * place[j] / DRAWS
    grown = [(r["grow"], r["n"]) for r in top if r["grow"] is not None and abs(r["grow"]) < 200]
    def mean(g):
        return sum(a * n for a, n in g) / sum(n for _, n in g)
    trend = None
    if len(grown) >= 20:
        boot = [mean(rnd.choices(grown, k=len(grown))) for _ in range(DRAWS)]
        trend = {"now": mean(grown), "range": _range(boot), "rising": 100 * sum(a > 0 for a, _ in grown) / len(grown), "of": len(grown)}
    tot = sum(r["n"] for r in top)
    by = {}
    for r in top:
        by[r["sector"]] = by.get(r["sector"], 0) + r["n"]
    F = pack()["fod"]
    where = {k: sum(F[f]["k"][k] for f in codes) for k in ("company", "nonprofit", "government", "self")}
    W = sum(where.values()) or 1
    return {"fields": [F[f]["t"] for f in codes], "asked": asked, "of": pack()["of"], "where": {k: 100 * v / W for k, v in where.items()}, "total": tot, "sales": trend, "top10": 100 * sum(sorted((r["n"] for r in top), reverse=True)[:10]) / tot,
            "sectors": [{"name": k, "share": 100 * v / tot} for k, v in sorted(by.items(), key=lambda x: -x[1])[:6]],
            "rows": [{**{k: r[k] for k in ("ticker", "name", "sector", "n", "low", "high", "fit", "top25", "people", "us", "us_known", "how", "market", "market_of", "grow", "end")}, "industry": ind[r["ind"][0]][0].split("-", 1)[1]} for r in top]}
