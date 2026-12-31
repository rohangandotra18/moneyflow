"""SEC company data: lookup, filed facts, and clean quarterly series as known on any past date."""
import datetime as dt, html, io, re, time
import xml.etree.ElementTree as ET
from . import config, db, net, quality

# Ordered label lists: companies use different XBRL tags for the same item.
TAGS = {
    "revenue": ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
                "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet", "SalesRevenueGoodsNet",
                "RevenuesNetOfInterestExpense"],
    "operating_income": ["OperatingIncomeLoss",
                         "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
                         "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments"],
    "net_income": ["NetIncomeLoss", "ProfitLoss"],
    "operating_cash": ["NetCashProvidedByUsedInOperatingActivities",
                       "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets",
              "PaymentsForCapitalImprovements", "PaymentsToAcquireOtherPropertyPlantAndEquipment"],
    "rnd": ["ResearchAndDevelopmentExpense", "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost"],
    "acquisitions": ["PaymentsToAcquireBusinessesNetOfCashAcquired", "PaymentsToAcquireBusinessesAndInterestInAffiliates",
                     "PaymentsToAcquireBusinessesGross"],
    "buybacks": ["PaymentsForRepurchaseOfCommonStock", "PaymentsForRepurchaseOfEquity"],
    "dividends": ["PaymentsOfDividendsCommonStock", "PaymentsOfDividends", "PaymentsOfOrdinaryDividends"],
    "debt_issued": ["ProceedsFromIssuanceOfLongTermDebt", "ProceedsFromIssuanceOfDebt",
                    "ProceedsFromDebtMaturingInMoreThanThreeMonths", "ProceedsFromIssuanceOfSeniorLongTermDebt"],
    "debt_repaid": ["RepaymentsOfLongTermDebt", "RepaymentsOfDebt", "RepaymentsOfDebtMaturingInMoreThanThreeMonths"],
}
# The same items under international accounting labels (IFRS), used by most European and Asian companies.
IFRS = {
    "revenue": ["Revenue", "RevenueFromContractsWithCustomers", "RevenueFromSaleOfGoods"],
    "operating_income": ["ProfitLossFromOperatingActivities", "ProfitLossBeforeTax"],
    "net_income": ["ProfitLossAttributableToOwnersOfParent", "ProfitLoss"],
    "operating_cash": ["CashFlowsFromUsedInOperatingActivities", "CashFlowsFromUsedInOperatingActivitiesContinuingOperations"],
    "capex": ["PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",
              "PurchaseOfPropertyPlantAndEquipmentIntangibleAssetsOtherThanGoodwillInvestmentPropertyAndOtherNoncurrentAssets"],
    "rnd": ["ResearchAndDevelopmentExpense"],
    "acquisitions": ["CashFlowsUsedInObtainingControlOfSubsidiariesOrOtherBusinessesClassifiedAsInvestingActivities"],
    "buybacks": ["PaymentsToAcquireOrRedeemEntitysShares"],
    "dividends": ["DividendsPaidClassifiedAsFinancingActivities", "DividendsPaidToEquityHoldersOfParentClassifiedAsFinancingActivities", "DividendsPaidOrdinaryShares"],
    "debt_issued": ["ProceedsFromBorrowingsClassifiedAsFinancingActivities"],
    "debt_repaid": ["RepaymentsOfBorrowingsClassifiedAsFinancingActivities"],
}
for _m, _t in IFRS.items():
    TAGS[_m] += [t for t in _t if t not in TAGS[_m]]
# Balance-sheet items and share counts, used for valuation.
POINTS = {
    "cash": ["CashAndCashEquivalentsAtCarryingValue", "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents", "CashAndCashEquivalents"],
    "investments": ["MarketableSecuritiesCurrent", "ShortTermInvestments", "AvailableForSaleSecuritiesDebtSecuritiesCurrent", "DebtSecuritiesCurrent"],
    "debt_total": ["LongTermDebt", "DebtLongtermAndShorttermCombinedAmount", "Borrowings"],
    "debt_long": ["LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations", "NoncurrentPortionOfNoncurrentBorrowings", "LongtermBorrowings"],
    "debt_now": ["LongTermDebtCurrent", "DebtCurrent", "LongTermDebtAndCapitalLeaseObligationsCurrent", "CurrentBorrowingsAndCurrentPortionOfNoncurrentBorrowings"],
    "debt_short": ["CommercialPaper", "ShortTermBorrowings"],
    "shares": ["WeightedAverageNumberOfDilutedSharesOutstanding", "AdjustedWeightedAverageShares", "WeightedAverageShares"],
    "shares_cover": ["EntityCommonStockSharesOutstanding"],
}
FLOW = ["capex", "rnd", "acquisitions", "buybacks", "dividends", "debt_issued", "debt_repaid"]
D = dt.date.fromisoformat


def tag_map():
    """Built-in labels plus any the app learned and verified itself."""
    _, learned = db.get_state("tag_map", {})
    return {m: ts + [t for t in (learned or {}).get(m, []) if t not in ts] for m, ts in TAGS.items()}


SECTORS = [  # (first SIC, last SIC, sector); first match wins
    (2833, 2836, "Pharma & biotech"), (8731, 8731, "Pharma & biotech"),
    (3674, 3674, "Semiconductors"), (3559, 3559, "Semiconductors"),
    (7370, 7374, "Software & internet"), (5961, 5961, "Consumer & retail"),
    (3570, 3579, "Hardware & electronics"), (3660, 3679, "Hardware & electronics"), (3630, 3652, "Hardware & electronics"),
    (3840, 3851, "Health care"), (8000, 8099, "Health care"), (6324, 6324, "Health care"), (5122, 5122, "Health care"),
    (3711, 3716, "Autos"), (3720, 3769, "Aerospace & defense"), (3812, 3812, "Aerospace & defense"),
    (1300, 1389, "Energy"), (2900, 2999, "Energy"), (1200, 1299, "Energy"), (4610, 4619, "Energy"), (4922, 4924, "Energy"),
    (4900, 4991, "Utilities"), (4800, 4899, "Media & telecom"), (2700, 2799, "Media & telecom"), (7800, 7899, "Media & telecom"),
    (4700, 4729, "Travel, dining & leisure"), (5810, 5819, "Travel, dining & leisure"), (7000, 7099, "Travel, dining & leisure"), (7900, 7999, "Travel, dining & leisure"),
    (6798, 6798, "Real estate"), (6500, 6599, "Real estate"), (6000, 6199, "Banks & lenders"), (6300, 6411, "Insurance"), (6200, 6799, "Investment firms"),
    (1000, 1499, "Mining & metals"), (3300, 3399, "Mining & metals"), (2800, 2899, "Materials"), (2600, 2699, "Materials"), (3200, 3299, "Materials"),
    (4000, 4799, "Transport"), (2000, 2199, "Food, drink & tobacco"), (100, 999, "Food, drink & tobacco"), (5200, 5999, "Consumer & retail"), (3020, 3021, "Consumer & retail"),
    (2300, 2399, "Consumer & retail"),
    (1500, 1799, "Construction & homebuilding"), (3000, 3999, "Industrials"), (5000, 5199, "Industrials"), (2400, 2599, "Industrials"), (7300, 8999, "Business services"),
]


FINANCE = ("Banks & lenders", "Insurance", "Investment firms")


def sector_of(sic):
    return next((s for a, b, s in SECTORS if a <= (sic or 0) <= b), "Other")


def lookup(text, limit=8):
    """Find companies by ticker or name using the SEC's own search box data."""
    from urllib.parse import quote
    j = net.fetch("SEC search", f"https://efts.sec.gov/LATEST/search-index?keysTyped={quote(text)}", ttl=7 * 86400)
    out = []
    for h in j.get("hits", {}).get("hits", []):
        s = h.get("_source", {})
        tick = (s.get("tickers") or "").split(",")[0].strip()
        name = s.get("entity", "").rsplit(" (", 1)[0].strip() if tick else s.get("entity", "")
        out.append({"cik": int(h["_id"]), "ticker": tick, "name": name})
    u = text.strip().upper()
    out.sort(key=lambda c: (c["ticker"] != u, not c["ticker"]))
    return out[:limit]


def profile(cik, ttl=7 * 86400):
    j = net.fetch("SEC company data", f"https://data.sec.gov/submissions/CIK{cik:010d}.json", ttl=ttl)
    sic = int(j.get("sic") or 0)
    p = {"cik": cik, "ticker": (j.get("tickers") or [""])[0], "name": re.sub(r"\s*/(?:[A-Z ]{2,6}/?)?$", "", j["name"]), "sic": sic,
         "sic_name": j.get("sicDescription", ""), "sector": sector_of(sic)}
    db.run("INSERT INTO company(cik,ticker,name,sic,sector,updated) VALUES(?,?,?,?,?,?) ON CONFLICT(cik) DO UPDATE SET ticker=excluded.ticker,name=excluded.name,sic=excluded.sic,sector=excluded.sector,updated=excluded.updated",
           cik, p["ticker"], p["name"], sic, p["sector"], time.time())
    r = j.get("filings", {}).get("recent", {})
    p["filings"] = [dict(zip(("form", "date", "accn", "doc", "items"), x)) for x in
                    zip(r.get("form", []), r.get("filingDate", []), r.get("accessionNumber", []),
                        r.get("primaryDocument", []), r.get("items", [])) if x[0] in ("10-K", "10-Q", "8-K", "20-F", "40-F", "6-K")]
    return p


def raw_facts(cik, ttl=86400):
    return net.fetch("SEC company data", f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json", ttl=ttl,
                     validate=lambda j: "facts" in j, keep=False)


def _wanted():
    metric = {}
    for m, ts in tag_map().items():
        for t in ts:
            metric.setdefault(t, []).append(m)
    return metric, {t: k for k, ts in POINTS.items() for t in ts}


def _store(cik, items, currency=None):
    """items = (tag, unit, start or None, end, value, filed, accession, form). Keeps one reporting currency per company."""
    metric, point = _wanted()
    every, whole = items, currency is None
    items = [i for i in items if (i[0] in metric or i[0] in point) and not re.search(r"14[AC]$", i[7] or "")]      # proxy statements use their own measures of profit
    if currency is None:
        seen = {}
        for t, u, st, e, *_ in items:
            if st and t in metric and re.fullmatch(r"[A-Z]{3}", u):
                x = seen.setdefault(u, ["", 0])
                x[0], x[1] = max(x[0], e), x[1] + 1
        if not seen:
            return 0
        newest = max(D(x[0]) for x in seen.values())
        # Some companies add a convenience translation in dollars, so take the currency used most among the current ones
        currency = max((u for u, x in seen.items() if (newest - D(x[0])).days < 200), key=lambda u: seen[u][1])
        old = db.one("SELECT currency FROM company WHERE cik=?", cik)
        if old and old["currency"] not in (None, currency):
            db.run("DELETE FROM fact WHERE cik=?", cik)
            db.run("DELETE FROM point WHERE cik=?", cik)
        db.run("UPDATE company SET currency=? WHERE cik=?", currency, cik)
    partial = set()
    if any(i[7] in ("20-F", "40-F") for i in items):
        # Foreign banks often tag one kind of income as well as the total. Keep the total.
        yr = {}
        for t, u, st, e, v, *_ in items:
            if st and u == currency and "revenue" in metric.get(t, ()) and 350 <= (D(e) - D(st)).days <= 380:
                yr.setdefault(e, {})[t] = max(v, yr.get(e, {}).get(t, v))
        if yr:
            last = yr[max(yr)]
            partial = {t for t, v in last.items() if v < .5 * max(last.values())}
        r = db.one("SELECT sector FROM company WHERE cik=?", cik)
        if r and r["sector"] in FINANCE:
            partial |= {t for t in metric if "Contract" in t and "Customer" in t}       # fee income only
            top = {e: max(v.values()) for e, v in yr.items()}
            odd = {i[0] for i in items if "operating_income" in metric.get(i[0], ()) and i[2] and i[1] == currency and top.get(i[3]) and i[4] > .9 * top[i[3]]}
            items = [i for i in items if i[0] not in odd]                                # total income labelled as profit
    rows, pts = [], []
    for t, u, st, e, v, filed, accn, form in items:
        if st and u == currency:
            rows += [(cik, m, st, e, v, filed, t, accn, form) for m in metric.get(t, ()) if not (m == "revenue" and t in partial)]
        if t in point and (u == currency if not point[t].startswith("shares") else u == "shares"):
            pts.append((cik, point[t], t, st or "", e, v, filed))
    rows += _own_total(cik, every, currency, whole)
    db.many("INSERT OR REPLACE INTO fact(cik,metric,start,end,val,filed,tag,accn,form) VALUES(?,?,?,?,?,?,?,?,?)", rows)
    db.many("INSERT OR REPLACE INTO point VALUES(?,?,?,?,?,?,?)", pts)
    return len(rows)


def load_facts(cik, ttl=86400, raw=None):
    raw = raw or raw_facts(cik, ttl)
    metric, point = _wanted()
    def items():
        for tax in ("us-gaap", "ifrs-full", "dei"):
            for t, d in raw["facts"].get(tax, {}).items():
                if t not in metric and t not in point and t not in EXTRA:
                    continue
                for u, rs in d["units"].items():
                    for r in rs:
                        yield t, u, r.get("start"), r["end"], r["val"], r["filed"], r["accn"], r["form"]
    db.run("DELETE FROM doubt WHERE cik=?", cik)            # checked again from scratch after this
    return _store(cik, list(items()))


def _own_total(cik, items, currency, whole):
    """Revenue and equipment spending for companies that file neither under a usual label: a bank's net interest income plus all
    other income, or a rarer label. A usual label, if one is current, always wins. `whole` = all filings, not just one late one."""
    by, out = {}, []
    for t, u, st, e, v, filed, accn, form in items:
        if st and u == currency:
            by.setdefault(t, {})[st, e, accn] = (v, filed, form)
    r = db.one("SELECT sector FROM company WHERE cik=?", cik)
    last = lambda ks: max((e for _, e, _ in ks), default="")
    for metric, spare in SPARE.items():
        usual = tag_map()[metric]
        old = db.one("SELECT tag,accn FROM pick WHERE cik=? AND metric=?", cik, metric)
        mine = old and old["accn"] == "sum"
        if metric == "revenue" and r and r["sector"] == "Banks & lenders":
            a, b = by.get("InterestIncomeExpenseNet", {}), by.get("NoninterestIncome", {})
            tag, got = SUM, {k: (v[0] + b[k][0], *v[1:]) for k, v in a.items() if k in b}
            usual = ("Revenues", "RevenuesNetOfInterestExpense")          # the others hold fees only
        elif not whole:
            tag, got = (old["tag"], by.get(old["tag"], {})) if mine else (None, {})
        else:
            new = max((last(by[t]) for t in spare if t in by), default="")
            now = [t for t in spare if t in by and (D(new) - D(last(by[t]))).days <= 45]
            tag = max(now, key=lambda t: max(abs(v[0]) for k, v in by[t].items() if k[1] == last(by[t])), default=None)      # the main one, if there are several
            got = by.get(tag, {})
        if not got or not whole and not mine:
            continue
        have = last([k for t in usual for k in by.get(t, ())])
        if have and (D(last(got)) - D(have)).days <= 45:
            if mine:
                db.run("DELETE FROM pick WHERE cik=? AND metric=?", cik, metric)
            continue
        db.run("INSERT OR REPLACE INTO pick VALUES(?,?,?,?)", cik, metric, tag, "sum")
        out += [(cik, metric, st, e, v, filed, tag, accn, form) for (st, e, accn), (v, filed, form) in got.items()]
    return out


SPARE = {"revenue": ("RegulatedOperatingRevenue", "GrossInvestmentIncomeOperating"),
         "capex": ("PaymentsToAcquireOtherPropertyPlantAndEquipment", "PaymentsToAcquireOtherProductiveAssets", "PaymentsForProceedsFromProductiveAssets", "PaymentsForConstructionInProcess",
                   "PaymentsToAcquireOilAndGasPropertyAndEquipment", "PaymentsToExploreAndDevelopOilAndGasProperties", "PaymentsToAcquireMachineryAndEquipment", "PaymentsToDevelopRealEstateAssets")}
EXTRA = {"InterestIncomeExpenseNet", "NoninterestIncome", *(t for ts in SPARE.values() for t in ts)}
SUM = "NetInterestIncomePlusNoninterestIncome"       # not an official label: the sum made above
PERIODIC = ("10-Q", "10-K", "20-F", "40-F")


def recent_reports(cik, filings):
    """Periodic reports, newest first. Very frequent filers push theirs off the SEC's recent list, so ask its search instead."""
    out = [f for f in filings if f["form"] in PERIODIC]
    if out:
        return out
    a, b = (dt.date.today() - dt.timedelta(days=500)).isoformat(), dt.date.today().isoformat()
    try:
        j = net.fetch("SEC search", f"https://efts.sec.gov/LATEST/search-index?forms=10-Q,10-K,20-F&ciks={cik:010d}&startdt={a}&enddt={b}")
    except net.SourceError:
        return []
    seen = {}
    for h in j["hits"]["hits"]:
        x, doc = h["_source"], h["_id"].split(":")[-1]
        if x.get("form") in PERIODIC and x.get("file_type") == x["form"]:
            seen[x["adsh"]] = {"form": x["form"], "date": x["file_date"], "accn": x["adsh"], "doc": doc, "items": ""}
    return sorted(seen.values(), key=lambda f: f["date"], reverse=True)


def archive(cik, accn, doc):
    return f"https://www.sec.gov/Archives/edgar/data/{cik}/{accn.replace('-', '')}/{doc}"


def parse_instance(xml, filed, accn, form):
    """Whole-company figures from one filing's own data file. Figures split by segment or subsidiary are skipped."""
    ctx, unit, raw = {}, {}, []
    name = lambda t: t.rsplit("}", 1)[-1]
    for _, e in ET.iterparse(io.BytesIO(xml)):
        n = name(e.tag)
        if n == "context":
            kids = {name(k.tag): (k.text or "").strip() for k in e.iter()}
            if "segment" not in kids and "scenario" not in kids:
                ctx[e.get("id")] = (kids.get("startDate"), kids.get("endDate") or kids.get("instant"))
        elif n == "unit":
            m = [(k.text or "").split(":")[-1] for k in e.iter() if name(k.tag) == "measure"]
            unit[e.get("id")] = m[0] if len(m) == 1 else "/".join(m)
        elif e.get("contextRef") and e.get("unitRef") and e.text:
            raw.append((n, e.get("unitRef"), e.get("contextRef"), e.text.strip()))
            e.clear()
    out = []
    for t, u, c, v in raw:
        if c in ctx and ctx[c][1]:
            try:
                out.append((t, unit.get(u, ""), ctx[c][0], ctx[c][1], float(v), filed, accn, form))
            except ValueError:
                continue
    return out


def fill_late(cik, filings):
    """Read results straight from the filing when the SEC's combined data feed has not caught up."""
    r = db.one("SELECT max(filed) f FROM fact WHERE cik=?", cik)
    cur = db.one("SELECT currency c FROM company WHERE cik=?", cik)
    if not r["f"] or not config.load()["contact_email"]:
        return 0
    n = 0
    for f in sorted((f for f in recent_reports(cik, filings) if f["date"] > r["f"]), key=lambda f: f["date"])[-4:]:
        if not f["doc"].endswith(".htm"):
            continue
        try:
            x = net.fetch("SEC filings", archive(cik, f["accn"], f["doc"][:-4] + "_htm.xml"), as_json=None, ttl=365 * 86400, timeout=60)
            n += _store(cik, parse_instance(x, f["date"], f["accn"], f["form"]), cur["c"])
        except (net.SourceError, ET.ParseError):
            continue
    return n


# Treasury's published exchange rates: name in its table for each currency code
CURRENCY = {"EUR": "Euro Zone-Euro", "GBP": "United Kingdom-Pound", "JPY": "Japan-Yen", "CNY": "China-Renminbi", "TWD": "Taiwan-Dollar", "DKK": "Denmark-Krone", "CHF": "Switzerland-Franc",
            "CAD": "Canada-Dollar", "KRW": "Korea-Won", "SEK": "Sweden-Krona", "NOK": "Norway-Krone", "INR": "India-Rupee", "BRL": "Brazil-Real", "MXN": "Mexico-Peso", "AUD": "Australia-Dollar",
            "HKD": "Hong Kong-Dollar", "SGD": "Singapore-Dollar", "ILS": "Israel-Shekel", "ZAR": "South Africa-Rand", "IDR": "Indonesia-Rupiah", "PHP": "Philippines-Peso", "COP": "Colombia-Peso", "CLP": "Chile-Peso"}


def usd_rate(currency):
    """(dollars per unit, date of the rate). One recent rate is used for every period, so currency swings do not look like growth."""
    if currency in (None, "USD"):
        return 1.0, None
    a = (dt.date.today() - dt.timedelta(days=300)).isoformat()
    j = net.fetch("Treasury exchange rates", f"https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/od/rates_of_exchange?fields=record_date,country_currency_desc,exchange_rate&filter=record_date:gte:{a}&sort=-record_date&page%5Bsize%5D=1000", ttl=7 * 86400)
    r = next((x for x in j["data"] if x["country_currency_desc"] == CURRENCY.get(currency)), None)
    if not r:
        raise net.SourceError(f"no exchange rate for {currency}")
    return 1 / float(r["exchange_rate"]), r["record_date"]


def currency_of(cik):
    r = db.one("SELECT currency FROM company WHERE cik=?", cik)
    return (r and r["currency"]) or "USD"


class Rows(list):
    """Filed figures, with the label the company's own statement uses for the total when that had to be looked up (see statement.py)."""
    first = None


def _asof(rows, asof):
    out = Rows(r for r in rows if r[4] <= asof) if asof else rows
    if asof:
        out.first = getattr(rows, "first", None)
    return out


def _order(rows, metric):
    first, o = getattr(rows, "first", None), tag_map()[metric]
    return [first] + [t for t in o if t != first] if first else o


def main_tag(rows, metric):
    """The label the series is built from."""
    if not rows:
        return None
    last = {}
    for r in rows:
        last[r[0]] = max(last.get(r[0], ""), r[2])
    new = D(max(last.values()))
    return next((t for t in _order(rows, metric) if t in last and (new - D(last[t])).days <= 45), None)


def fact_rows(cik, metric, docs=False):
    """Figures on file. With docs=True, also the part-year figures read from a foreign company's documents (see results.py)."""
    out = Rows(tuple(r) for r in db.q("SELECT tag,start,end,val,filed,accn FROM fact WHERE cik=? AND metric=? ORDER BY filed", cik, metric))
    p = db.one("SELECT tag FROM pick WHERE cik=? AND metric=?", cik, metric)
    out.first = p["tag"] or None if p else None
    if docs:
        out.extend(tuple(r) for r in db.q("SELECT tag,start,end,val,filed,doc FROM doc_fact WHERE cik=? AND metric=?", cik, metric))
    return out


def _known(vs, day):
    """The value on file on a given day, from [(filed, value)] in filing order."""
    out = None
    for f, v in vs:
        if f > day and out is not None:
            break
        out = v
    return out


def _minus(whole, parts):
    """A longer period less the shorter ones inside it, using figures from the same time. After a spin-off or a change of method,
    companies restate the year but not its quarters; taking one from the other would invent a wild final quarter."""
    f0, v0 = whole[0]
    p0 = sum(_known(p, f0) for p in parts)
    for f, v in reversed(whole):
        p = sum(_known(p, f) for p in parts)
        if f == f0 or abs(v - v0) <= .005 * abs(v0) or abs(p - p0) > .005 * abs(p0):
            return v - p, f
    return v0 - p0, f0


def _quarters_one(rows):
    """{quarter end: (value, accn, day filed)} for one tag. Quarters not filed directly are derived from year-to-date totals."""
    spans, by_start, days = {}, {}, {}
    for _, s, e, v, f, a in rows:       # rows are in filing order, so restatements come later
        k = (s, e)
        if k not in spans:
            spans[k] = ([], a)
            days[s], days[e] = D(s).toordinal(), D(e).toordinal()
            by_start.setdefault(s, []).append(e)
        spans[k][0].append((f, v))
        spans[k] = (spans[k][0], a)
    q, derived = {}, {}
    for s, ends in by_start.items():
        prev = None
        for e in sorted(ends):
            vs, a = spans[s, e]
            if (length := days[e] - days[s]) <= 380:
                if prev is None:
                    if 75 <= length + 1 <= 125:
                        q[e] = (vs[-1][1], a, vs[-1][0])
                elif 75 <= days[e] - days[prev] <= 125:
                    v, f = _minus(vs, [spans[s, prev][0]])
                    derived[e] = (v, a, f)
            prev = e
    # Annual total minus three filed quarters
    direct = {e: spans[s, e][0] for s, ends in by_start.items() for e in ends if e in q and 75 <= days[e] - days[s] + 1 <= 125}
    for (s, e), (vs, a) in spans.items():
        if 350 <= days[e] - days[s] <= 380 and e not in q and e not in derived:
            inside = [direct[k] for k in direct if s < k < e]
            if len(inside) == 3:
                v, f = _minus(vs, inside)
                derived[e] = (v, a, f)
    # A half year less its second quarter gives a first quarter that was not filed under this label
    for (s, e), (vs, a) in spans.items():
        if 170 <= days[e] - days[s] <= 195:
            for s2 in (s2 for s2, e2 in spans if e2 == e and 75 <= days[e] - days[s2] + 1 <= 125 and s2 > s):
                end = dt.date.fromordinal(days[s2] - 1).isoformat()
                if end not in q and end not in derived and 75 <= days[s2] - days[s] <= 125:
                    v, f = _minus(vs, [spans[s2, e][0]])
                    derived[end] = (v, a, f)
    for e, x in derived.items():
        q.setdefault(e, x)
    return q


def _years_one(rows):
    return {e: (v, a, f) for _, s, e, v, f, a in rows if 350 <= (D(e) - D(s)).days <= 380}


def annuals(rows, metric, asof=None):
    """Yearly series, for companies that do not file quarterly results."""
    return quarters(rows, metric, asof, _years_one)


def reshaped(rows, metric, asof=None):
    """The quarterly series on the company's present shape. When it sells or splits off a business, only some past quarters are
    restated; the others are scaled by the same ratio so that they can be compared. Returns (series, ratio or None)."""
    rows = _asof(rows, asof)
    qs = quarters(rows, metric, dated=True)
    plain = [x[:3] for x in qs]
    if len(qs) < 6:
        return plain, None
    recent, seen = {e for e, *_ in qs[-9:]}, {}
    for t, s, e, v, f, _ in rows:
        if e in recent and 75 <= (D(e) - D(s)).days + 1 <= 125:
            seen.setdefault((t, e), []).append((f, v))
    cur = {e: v for e, v, *_ in qs}
    moved = {}
    for (t, e), vs in seen.items():
        new, old = vs[-1][1], vs[0][1]
        if old > 0 and new > 0 and new == cur[e] and abs(new / old - 1) > .1:
            moved[e] = (new / old, next(f for f, v in vs if abs(v / old - 1) > .1))
    if not moved:
        return plain, None
    rs = sorted(x for x, _ in moved.values())
    ratio = rs[len(rs) // 2]
    if rs[-1] > 1.35 * rs[0] or not .15 < ratio < 4:
        return plain, None
    first = min(f for _, f in moved.values())
    return [(e, v if f >= first or e in moved else v * ratio, a) for e, v, a, f in qs], ratio


def quarters(rows, metric, asof=None, one=_quarters_one, dated=False):
    """Quarterly series [(end, value, accn)] using only filings made on or before `asof`."""
    rows = _asof(rows, asof)
    by_tag = {}
    for r in rows:
        by_tag.setdefault(r[0], []).append(r)
    series = {t: s for t, rs in by_tag.items() if (s := one(rs))}
    if not series:
        return []
    newest = max(max(s) for s in series.values())
    order = _order(rows, metric)
    order = [*order, *(t for t in series if t not in order)]          # a rarer label, used when the usual ones stopped
    cur = [t for t in order if t in series and (D(newest) - D(max(series[t]))).days <= 45]
    main = cur[0]
    out = dict(series[main])
    for t in order:
        if t == main or t not in series:
            continue
        s = series[t]
        both = [e for e in s if e in out and out[e][0]]
        if both and sorted(abs(s[e][0] / out[e][0] - 1) for e in both)[len(both) // 2] > .02:
            continue    # a different definition: do not mix
        for e in s:
            out.setdefault(e, s[e])
    return [(e, *out[e]) if dated else (e, *out[e][:2]) for e in sorted(out)]


def annual(rows, metric, end):
    """Value for the fiscal year ending on `end`, as latest filed."""
    best = {}
    for t, s, e, v, _, _ in rows:
        if e == end and 350 <= (D(e) - D(s)).days <= 380:
            best[t] = v
    return next((best[t] for t in _order(rows, metric) if t in best), None)


def contiguous_tail(qs, lo=70, hi=125):
    """Longest unbroken run of quarters ending at the newest one."""
    i = len(qs) - 1
    while i > 0 and lo <= (D(qs[i][0]) - D(qs[i - 1][0])).days <= hi:
        i -= 1
    return qs[max(i, 0):]


def frame(tag, period, tax="us-gaap", unit="USD"):
    try:
        return net.fetch("SEC company data", f"https://data.sec.gov/api/xbrl/frames/{tax}/{tag}/{unit}/{period}.json", ttl=7 * 86400)["data"]
    except net.SourceError:
        return []


def filing_url(cik, accn):
    return f"https://www.sec.gov/Archives/edgar/data/{cik}/{accn.replace('-', '')}/{accn}-index.htm"


def link_predecessor(cik, name, ticker):
    """Reorganised companies get a new SEC ID. Join the old history only if overlapping figures match exactly."""
    ends = db.one("SELECT count(DISTINCT end) n FROM fact WHERE cik=? AND metric IN('revenue','operating_cash')", cik)["n"]
    if ends >= 12 or not name:
        return None
    word = name.split()[0]
    key = lambda r: (r["tag"], r["start"], r["end"])
    mine = {}
    for r in db.q("SELECT * FROM fact WHERE cik=?", cik):
        mine.setdefault(key(r), set()).add(r["val"])
    squash = lambda s: "".join(ch for ch in s.lower() if ch.isalnum())
    seen = set()
    for query in (word, word[:5]):
        for c in lookup(query, 20):
            old = c["cik"]
            if old == cik or old in seen or c["ticker"] or not squash(c["name"]).startswith(squash(word)[:5]):
                continue
            seen.add(old)
            try:
                load_facts(old)
            except net.SourceError:
                continue
            rows = db.q("SELECT * FROM fact WHERE cik=?", old)
            theirs = {}
            for r in rows:
                theirs.setdefault(key(r), set()).add(r["val"])
            same = [bool(v & mine[k]) for k, v in theirs.items() if k in mine]
            if len(same) >= 4 and sum(same) / len(same) > .9:
                with db.write_lock:
                    db.run("INSERT OR IGNORE INTO fact SELECT ?,metric,start,end,val,filed,tag,accn,form FROM fact WHERE cik=?", cik, old)
                db.log_change("company link", f"Joined {name} with its earlier SEC record {c['name']}",
                              {"matching_figures": sum(same), "compared": len(same), "old_id": old}, status="done")
                return old
    return None


def named_before(text):
    """The company a "successor issuer" notice says it took over from."""
    m = re.search(r"\bsuccessor (?:issuer|registrant)s? (?:to|of) ([A-Z][\w&.,' -]{2,80}?)(?:,? (?:pursuant|under|for|in accordance|and|\()|[(“\"])", re.sub(r"\s+", " ", text))
    return m[1].strip(" ,") if m else None


def before(cik):
    """A company that has just moved under a new holding company has filed no results of its own. Until it does, use the record its own notice (form 8-K12B) says it follows."""
    if not config.load()["contact_email"]:
        return None
    try:
        r = net.fetch("SEC company data", f"https://data.sec.gov/submissions/CIK{cik:010d}.json", ttl=7 * 86400)["filings"]["recent"]
        if any(f in PERIODIC for f in r["form"]) or "8-K12B" not in r["form"]:
            return None
        i = r["form"].index("8-K12B")
        x = net.fetch("SEC filings", archive(cik, r["accessionNumber"][i], r["primaryDocument"][i]), as_json=False, ttl=365 * 86400, timeout=60)
        name = named_before(html.unescape(re.sub(r"<[^>]+>", " ", x)))
        if not name:
            return None
        plain = lambda s: re.sub(r"\b(?:corporation|corp|incorporated|inc|company|co|limited|ltd|the|plc|llc)\b|[^a-z0-9]", "", s.lower())
        for c in lookup(name, 20) + lookup(name.split()[0], 20):
            if c["cik"] != cik and plain(re.sub(r"\s*\(.*", "", c["name"])) == plain(name) and recent_reports(c["cik"], profile(c["cik"])["filings"]):
                return c["cik"]
    except (net.SourceError, KeyError):
        pass
    return None


FULL = 45       # days, plus up to 59, after which a company's whole history is read again, to pick up later corrections


def changed(since):
    """SEC IDs that filed a results report after a day, from the SEC's daily lists. None if that cannot be told."""
    today = dt.date.today()
    if not config.load()["contact_email"] or (today - D(since)).days > 25:
        return None
    out, first, d = set(), D(since) - dt.timedelta(days=1), today
    try:
        for y, q in sorted({(x.year, (x.month + 2) // 3) for x in (first + dt.timedelta(days=i) for i in range((d - first).days + 1))}):
            base = f"https://www.sec.gov/Archives/edgar/daily-index/{y}/QTR{q}/"
            for f in net.fetch("SEC daily list", base + "index.json", ttl=3600)["directory"]["item"]:
                m = re.fullmatch(r"form\.(\d{8})\.idx", f["name"])
                if m and m[1] >= first.strftime("%Y%m%d"):
                    for l in net.fetch("SEC daily list", base + f["name"], ttl=30 * 86400, as_json=False).splitlines():
                        if re.match(r"(?:10-[QK]|20-F|40-F|6-K)(?:/A)?\s", l) and (c := re.search(r"\s(\d{1,10})\s+\d{8}\s+edgar/", l)):
                            out.add(int(c[1]))
    except (net.SourceError, KeyError, TypeError):
        return None
    return out


def prepare(cik, ttl=86400, quiet=None):
    """Bring one company up to date. `quiet` is the day of the last check if the SEC lists show nothing new since."""
    r = db.one("SELECT * FROM company WHERE cik=?", cik)
    fresh = r and r["loaded"] and (dt.date.today() - D(r["loaded"][:10])).days < FULL + cik % 60        # spread out, so they never all fall due at once
    if fresh and quiet:
        return {**dict(r), "sic_name": "", "filings": []}
    p = profile(cik, 7 * 86400 if ttl > 86400 else 6 * 3600)
    newest = next((f["accn"] for f in p["filings"] if f["form"] in PERIODIC or f["form"] == "6-K"), "")
    if not (fresh and newest and r["seen"] == newest):
        raw = raw_facts(cik, ttl)
        load_facts(cik, raw=raw)
        from . import improve
        if improve.repair_tags(cik, raw):            # a label changed: read again with the one just learned
            load_facts(cik, raw=raw)
        del raw
        link_predecessor(cik, p["name"], p["ticker"])
        fill_late(cik, p["filings"])
        quality.check(cik)
        db.run("UPDATE company SET seen=?, loaded=? WHERE cik=?", newest, db.now(), cik)
    return p


def stamp(cik):
    """Changes whenever the company's stored figures may have changed."""
    r = db.one("SELECT loaded, seen, currency FROM company WHERE cik=?", cik)
    n = db.one("SELECT count(*) n FROM fact WHERE cik=?", cik)["n"]
    p = ",".join(x["tag"] for x in db.q("SELECT tag FROM pick WHERE cik=? AND tag<>'' ORDER BY metric", cik))
    return f"{r and r['loaded']}|{r and r['seen']}|{r and r['currency']}|{n}|{db.get_state('tag_map')[0]}" + ("|" + p if p else "")
