"""Offline tests for imported files, career insights, data checks and settings."""
import csv, io, json, time, zipfile
import pytest
from moneyflow import careers, config, db, documents, export, forecast as fc, improve, llm, market, net, quality, sec, server, sources
from test_offline import home, web, Resp


@pytest.fixture(autouse=True)
def no_ai(monkeypatch):
    monkeypatch.setattr(llm, "can_embed", lambda: False)


def table(*rows):
    b = io.StringIO(); csv.writer(b).writerows(rows); return b.getvalue().encode()


def docx(text):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>' + "".join(f"<w:p><w:r><w:t>{t}</w:t></w:r></w:p>" for t in text.split("\n")) + "</w:body></w:document>")
    return b.getvalue()


CV = "EDUCATION\nBachelor of Science in Computer Science, May 2024\n\nEXPERIENCE\nSoftware Engineer, Acme, Jun 2024 - Present\n- Built 4 services in Python\n\nSKILLS\nPython, SQL, Docker\n"


# ---------- files ----------
def test_text_file_is_searchable_and_removable():
    d = documents.add("a.txt", b"Solar installations should reach 48 gigawatts in 2027.")
    assert documents.search("", "solar installations 2027")[0]["body"].startswith("Solar")
    with pytest.raises(documents.Unreadable):
        documents.add("copy.txt", b"Solar installations should reach 48 gigawatts in 2027.")
    documents.remove(d["id"])
    assert not documents.listing() and not documents.search("", "solar")


def test_word_file():
    assert "52 million" in documents.read("n.docx", docx("Orders rose to 52 million units."))[0][0]


@pytest.mark.parametrize("name,b", [("x.pdf", b"%PDF-1.4 junk"), ("x.docx", b"junk"), ("x.xlsx", b"junk"), ("x.png", b"\x89PNG"), ("x.txt", b"  ")])
def test_bad_files_are_refused_and_leave_nothing(name, b):
    with pytest.raises(documents.Unreadable):
        documents.add(name, b)
    assert db.one("SELECT count(*) n FROM doc")["n"] == 0


def test_price_file_needs_a_company_and_must_match_the_sec():
    f = table(["Date", "Close"], ["2026-12-01", "100"], ["2026-12-02", "101"], ["2026-12-03", "102"])
    with pytest.raises(documents.Unreadable):
        documents.add("p.csv", f)
    db.many("INSERT INTO price(symbol,date,price,cusip) VALUES(?,?,?,?)", [("ZZZ", f"2026-12-0{i}", 50.0, "1") for i in (1, 2, 3)])
    with pytest.raises(documents.Unreadable):
        documents.check_prices("ZZZ", [("2026-12-01", 100.0), ("2026-12-02", 101.0), ("2026-12-03", 102.0)])


def test_newer_price_from_a_file_wins():
    db.run("INSERT INTO price(symbol,date,price,cusip) VALUES('ZZZ','2026-12-01',50,'1')")
    db.run("INSERT INTO own_price VALUES('ZZZ','2026-11-01',40,1)")
    assert market.price("ZZZ")["price"] == 50
    db.run("INSERT INTO own_price VALUES('ZZZ','2026-12-20',60,1)")
    p = market.price("ZZZ")
    assert (p["price"], p["source"]) == (60, "your file")


def test_unclear_dates_are_refused():
    assert not documents.dates(["05/06/2026", "05/06/2026"])
    assert documents.dates(["12/28/2026", "12/29/2026"])


# ---------- careers ----------
def test_resume_parsing():
    p = careers.parse(CV)
    assert p["level"] == "ba" and p["majors"][0] == "1107" and "15-1252" in p["jobs"][0]["occ"] and "Python" in p["software"]


def test_software_engineer_fits_first():
    assert careers.fit(careers.parse(CV))[0]["code"] == "15-1252"


@pytest.mark.parametrize("title,code", [("Third Grade Teacher, Lincoln", "25-2021"), ("7th Grade Math Teacher", "25-2022"), ("Human Resources Generalist", "13-1071"), ("Finance Intern", "13-2051"), ("Machine Learning Engineer", "15-2051")])
def test_common_titles(title, code):
    assert code in careers.match_title(title)


def test_ordinary_words_are_not_tools():
    assert not careers.find_software("Cut reporting time and handled scheduling by email")


def test_every_major_gives_a_result(monkeypatch):
    monkeypatch.setattr(careers, "hiring", lambda: {}); monkeypatch.setattr(careers, "majors_live", lambda: {}); monkeypatch.setattr(careers, "pay", lambda c: {})
    for m in careers.pack()["maj"]:
        r = careers.report("", m)
        assert r["bets"] and r["findings"], m


def test_resume_never_leaves_or_is_stored(monkeypatch, home):
    calls = web(monkeypatch, lambda n, url: Resp(500))
    monkeypatch.setattr(net, "GAP", {})
    careers.report(CV.replace("Acme", "Zyxcorp"), "")
    careers.openings(["15-1252"], 2, False)
    assert calls and "zyxcorp" not in json.dumps(calls, default=str).lower()
    db.conn().execute("PRAGMA wal_checkpoint(TRUNCATE)")
    assert all(b"zyxcorp" not in f.read_bytes().lower() for f in home.rglob("*") if f.is_file())


def test_empty_resume_is_refused():
    with pytest.raises(ValueError):
        careers.report("hello", "")


def test_pay_limit_is_remembered(monkeypatch):
    db.run("INSERT INTO occ_stat VALUES('00-0000','asked',1,'BLS',NULL)")
    calls = web(monkeypatch, lambda n, url: Resp(body=json.dumps({"status": "REQUEST_NOT_PROCESSED", "message": ["the daily threshold has been reached"], "Results": {}}).encode()))
    careers.pay(["27-2011"]); careers.pay(["27-2011"])
    assert len(calls) == 1


def test_your_pay_file_wins():
    db.many("INSERT INTO occ_stat VALUES(?,?,?,?,?)", [("15-1252", "asked", time.time(), "BLS", None), ("15-1252", "pay", 1.0, "BLS", None), ("15-1252", "pay", 2.0, "your BLS file", 1)])
    db.keep_state("bls_wait", time.time() + 999)
    assert careers.pay(["15-1252"])["15-1252"]["pay"] == 2.0


def test_career_report_saves(monkeypatch):
    monkeypatch.setattr(careers, "hiring", lambda: {}); monkeypatch.setattr(careers, "majors_live", lambda: {}); monkeypatch.setattr(careers, "pay", lambda c: {})
    r = careers.report(CV, "")
    assert export.to_pdf(r)[:4] == b"%PDF" and b"Software Developers" in export.to_csv(r)


# ---------- accuracy ----------
def test_window_and_average():
    assert fc.average({"two_year_average": 99, **{m: 2 for m in fc.METHODS if m != "two_year_average"}}) == 2


def test_old_default_size_moves_up_but_a_choice_stays(home):
    f = home / "settings.json"
    f.write_text('{"universe_size": 200}'); assert config.load()["universe_size"] == 1000
    f.write_text('{"universe_size": 500, "made_by": 3}'); assert config.load()["universe_size"] == 1000
    f.write_text('{"universe_size": 500, "made_by": 4}'); assert config.load()["universe_size"] == 500
    config.save({"universe_size": 200}); assert config.load()["universe_size"] == 200


def test_technology_report_survives_a_search_outage(monkeypatch):
    from moneyflow import analysis
    def down(*a, **k): raise net.SourceError("busy (500)")
    monkeypatch.setattr(sources, "exposed_companies", down); monkeypatch.setattr(sources, "gather", lambda t, p: ([], []))
    r = analysis.target_report(analysis.resolve("fusion power", "technology"))
    assert "did not answer" in r["coverage"]


# ---------- upload door ----------
def test_upload_needs_cookie_and_header():
    import requests
    srv, url = server.serve(0)
    try:
        base = url.split("/?")[0]; s = requests.Session()
        assert s.post(base + "/api/upload?kind=doc", data=b"x", headers={"X-File-Name": "a.txt"}).status_code == 403
        s.get(url)
        assert s.post(base + "/api/upload?kind=doc", data=b"x").status_code == 403
        assert s.post(base + "/api/upload?kind=doc", data=b"x", headers={"X-File-Name": "a.txt", "Origin": "https://evil.example"}).status_code == 403
        assert s.post(base + "/api/upload?kind=doc", data=b"Chip prices rose 12 percent.", headers={"X-File-Name": "a.txt"}).json()["kind"] == "text"
    finally:
        srv.shutdown()


def test_price_from_an_insider_report(home, monkeypatch):
    from moneyflow import market, net, config, db
    import datetime as dt
    d = lambda n: (dt.date.today() - dt.timedelta(days=n)).isoformat()
    def form(code, price, day, cik=7):
        return f"<o><issuer><issuerCik>{cik}</issuerCik></issuer><nonDerivativeTransaction><transactionDate><value>{day}</value></transactionDate><transactionCoding><transactionCode>{code}</transactionCode></transactionCoding><transactionAmounts><transactionPricePerShare><value>{price}</value></transactionPricePerShare></transactionAmounts></nonDerivativeTransaction></o>".encode()
    assert market.paid(form("A", 0, d(3)), 7) == {} and market.paid(form("S", 90, d(3), cik=8), 7) == {} and market.paid(form("F", 90, d(3)), 7) == {d(3): [90.0]}
    config.save({"contact_email": "a@b.co"}); db.run("INSERT INTO price VALUES('ZZZ',?,'C',100)", d(30))
    docs = {}
    def fetch(src, url, **k):
        if "submissions" in url:
            n = len(docs); return {"filings": {"recent": {"form": ["4"] * n, "filingDate": [d(1)] * n, "accessionNumber": list(docs), "primaryDocument": ["x/f.xml"] * n}}}
        return docs[next(a for a in docs if a.replace("-", "") in url)]
    monkeypatch.setattr(net, "fetch", fetch)
    docs["1-1"] = form("S", 60.5, d(3))
    assert not market.freshen(7, "ZZZ") and market.price("ZZZ")["price"] == 100        # a big move seen only once is not believed
    docs["1-2"] = form("S", 61, d(2))
    assert market.freshen(7, "ZZZ") and market.price("ZZZ")["price"] == 61 and market.price("ZZZ")["source"] == "insider report" and market.price("ZZZ")["cusip"] == "C"


# ---------- which of two figures is the total (statement.py) ----------
def _two(home, a, b):
    from moneyflow import db
    for tag, v in (("Revenues", a), ("RevenueFromContractWithCustomerExcludingAssessedTax", b)):
        for i, (s, e) in enumerate((("2026-01-01", "2026-03-31"), ("2026-04-01", "2026-06-30"), ("2026-07-01", "2026-09-30"))):
            db.run("INSERT INTO fact(cik,metric,start,end,val,filed,tag,accn,form) VALUES(9,'revenue',?,?,?,?,?,?,'10-Q')", s, e, v + i, f"2026-1{i}-01", tag, f"a{i}")


def test_the_figure_on_the_income_statement_is_used(home, monkeypatch):
    from moneyflow import db, sec, statement
    db.init(); _two(home, 5200e6, 4500e6)
    assert sec.quarters(sec.fact_rows(9, "revenue"), "revenue")[-1][1] > 5e9
    seen = []
    def pages(cik, accn):
        seen.append(accn)
        yield "CONSOLIDATED BALANCE SHEETS (Unaudited)", ["Revenues"]
        yield "Segment Information - Income (Details)", ["Revenues"]
        yield "CONSOLIDATED STATEMENTS OF INCOME (Unaudited)", ["RevenueFromContractWithCustomerExcludingAssessedTax", "OperatingIncomeLoss"]
    monkeypatch.setattr(statement, "pages", pages)
    old = sec.stamp(9)
    assert statement.settle(9) == ["revenue"] and statement.settle(9) == [] and len(seen) == 1       # looked up once per filing
    rows = sec.fact_rows(9, "revenue")
    assert sec.quarters(rows, "revenue")[-1][1] < 4.6e9 and sec.quarters(rows, "revenue", "2026-11-15")[-1][1] < 4.6e9 and sec.stamp(9) != old


def test_total_revenue_wins_over_a_part_of_it():
    from moneyflow.statement import TAXED, total
    assert total([TAXED[0], "Revenues"], {}, "revenue") == "Revenues"
    assert total(list(TAXED), {TAXED[0]: 9727, TAXED[1]: 8374}, "revenue") == TAXED[1]             # after excise tax
    assert total(["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireOtherProductiveAssets"], {}, "capex") is None     # two lines, neither the total


def test_a_first_quarter_comes_from_the_half_year():
    from moneyflow import sec
    r = [("t", "2026-04-01", "2026-06-30", 30., "2026-08-01", "a"), ("t", "2026-01-01", "2026-06-30", 50., "2026-08-01", "a")]
    assert {e: v[0] for e, v in sec._quarters_one(r).items()} == {"2026-06-30": 30., "2026-03-31": 20.}


def test_bank_revenue_is_interest_plus_fees_only_without_a_filed_total(home):
    from moneyflow import db, sec, statement
    db.init(); db.run("INSERT INTO company(cik,ticker,name,sector,currency) VALUES(7,'BNK','Bank','Banks & lenders','USD')")
    f = lambda v: {"units": {"USD": [{"start": s, "end": e, "val": v, "filed": "2026-11-01", "accn": "a1", "form": "10-Q"} for s, e in (("2026-04-01", "2026-06-30"), ("2026-07-01", "2026-09-30"))]}}
    g = {"InterestIncomeExpenseNet": f(1800), "NoninterestIncome": f(700), "RevenueFromContractWithCustomerExcludingAssessedTax": f(438)}
    sec.load_facts(7, raw={"facts": {"us-gaap": g}})
    assert [q[1] for q in sec.quarters(sec.fact_rows(7, "revenue"), "revenue")] == [2500, 2500]
    assert statement.settle(7) == []                                   # nothing to look up: the sum stands
    db.run("DELETE FROM fact"); sec.load_facts(7, raw={"facts": {"us-gaap": {**g, "Revenues": f(2600)}}})
    assert sec.quarters(sec.fact_rows(7, "revenue"), "revenue")[-1][1] == 2600


def test_twelve_month_total_uses_the_same_label_as_the_quarters(home):
    from moneyflow import analysis, db, sec
    db.init()
    spans = [("2025-01-01", "2025-09-30", 3), ("2025-01-01", "2025-12-31", 4), ("2026-01-01", "2026-09-30", 3), ("2025-10-01", "2025-12-31", 1), ("2026-01-01", "2026-03-31", 1), ("2026-04-01", "2026-06-30", 1), ("2026-07-01", "2026-09-30", 1)]
    for tag, v in (("RevenueFromContractWithCustomerExcludingAssessedTax", 11e9), ("RevenuesNetOfInterestExpense", 20e9)):
        for i, (s, e, n) in enumerate(spans):
            db.run("INSERT INTO fact(cik,metric,start,end,val,filed,tag,accn,form) VALUES(9,'revenue',?,?,?,'2026-11-01',?,'a','10-Q')", s, e, v * n, tag)
    get = lambda: analysis.ttm(sec.fact_rows(9, "revenue", docs=True), "revenue", "2026-09-30")
    assert get() == 44e9
    db.run("INSERT INTO pick VALUES(9,'revenue','RevenuesNetOfInterestExpense','a')")
    assert get() == 80e9
    db.run("DELETE FROM fact WHERE tag='RevenuesNetOfInterestExpense' AND end='2025-12-31' AND start='2025-01-01'")
    assert get() == 80e9                                   # no full year under that label: the four quarters add up to it


def test_figures_filed_under_the_wrong_period_are_left_out():
    from moneyflow import quality
    R = lambda s, e, v, form="10-Q", filed="2026-02-11", accn="k": {"cik": 1, "metric": "revenue", "tag": "Revenues", "start": s, "end": e, "val": v, "form": form, "filed": filed, "accn": accn}
    nine = R("2025-01-01", "2025-09-30", 4636, filed="2025-10-29", accn="q3"); one = R("2025-01-01", "2025-03-31", 1831, filed="2025-04-20", accn="q1")
    year, slip = R("2025-01-01", "2025-12-31", 6523, "10-K"), R("2025-10-01", "2025-12-31", 6523, "10-K")
    assert [r for r, _ in quality.mislabeled([one, nine, year, slip])] == [slip]
    assert quality.mislabeled([R("2025-01-01", "2025-09-30", 0), year, slip]) == []                       # all of it really came in the last quarter
    typo = R("2025-01-01", "2025-12-31", 1831, "10-Q", "2026-04-23", "x")
    assert [r for r, _ in quality.mislabeled([one, nine, year, typo])] == [typo]
    merged, same = R("2025-01-01", "2025-12-31", 13000, "8-K", "2026-03-25", "m"), R("2025-01-01", "2025-09-30", 4636, filed="2026-10-28", accn="n")
    assert [r for r, _ in quality.mislabeled([one, nine, year, merged, same])] == [merged]
    recast = R("2025-01-01", "2025-09-30", 9200, filed="2026-10-28", accn="n")
    assert quality.mislabeled([one, nine, year, merged, recast]) == []                                    # later reports follow the new shape, so it is a real restatement


def test_a_real_jump_in_sales_is_kept_and_a_lone_slip_is_not():
    from moneyflow import quality
    R = lambda s, e, v, accn: {"cik": 1, "metric": "revenue", "tag": "Revenues", "start": s, "end": e, "val": v, "form": "10-Q", "filed": e, "accn": accn}
    qs = [("01-01", "03-31"), ("04-01", "06-30"), ("07-01", "09-30")]
    old = [R(f"{y}-{a}", f"{y}-{b}", 20_000, f"{y}{a}") for y in (2023, 2024) for a, b in qs]
    new = [R(f"2025-{a}", f"2025-{b}", 25e6, f"n{a}") for a, b in qs[1:]]
    assert not quality.doubts(old + new)
    assert [r["accn"] for r, _ in quality.doubts(old + new[:1])] == ["n04-01"]


def test_fund_income_counts_as_revenue_only_without_a_usual_total(home):
    from moneyflow import db, sec
    db.init(); db.run("INSERT INTO company(cik,ticker,name,sector,currency) VALUES(8,'','Fund','Other','USD')")
    f = lambda v: {"units": {"USD": [{"start": "2026-07-01", "end": "2026-09-30", "val": v, "filed": "2026-11-01", "accn": "a", "form": "10-Q"}]}}
    total = lambda: sec.quarters(sec.fact_rows(8, "revenue"), "revenue")[-1][1]
    g = {"GrossInvestmentIncomeOperating": f(500), "NetIncomeLoss": f(9)}
    sec.load_facts(8, raw={"facts": {"us-gaap": g}}); assert total() == 500
    late = [("GrossInvestmentIncomeOperating", "USD", "2026-10-01", "2026-12-31", 510, "2027-02-01", "b", "10-K")]
    sec._store(8, late, "USD"); assert total() == 510                                       # a late filing read on its own
    db.run("DELETE FROM fact"); sec.load_facts(8, raw={"facts": {"us-gaap": {**g, "Revenues": f(700)}}}); assert total() == 700


def test_every_sector_asks_for_contracts_with_codes_the_site_accepts(home, monkeypatch):
    from moneyflow import net, sources
    sent = []
    def fetch(name, url, body=None, **k):
        sent.append(body["filters"]["naics_codes"]["require"])
        return {"results": [{"aggregated_amount": -5, "name": "A", "amount": 1}]}
    monkeypatch.setattr(net, "fetch", fetch)
    for n in sources.SECTOR_INFO:
        r = sources.usaspending(sources.Target("sector", n))
        assert r[0]["prev"] is None                                  # money taken back is no base for a percentage
    assert sent and all(len(c) in (2, 4, 6) for cs in sent for c in cs)


def test_second_largest_is_never_named_without_the_largest():
    from moneyflow import story
    L = [("X took in $9.", 1), ("X's largest investment was research: $5.", 1), ("X's second-largest investment was equipment: $2.", -1), ("X paid $1.", 1)]
    assert story.choose(L, [2, 3]) == [L[0][0], L[1][0], L[3][0]] or L[1][0] in story.choose(L, [2, 3])
    got = story.choose(L, [2]); assert "second-largest" not in " ".join(got) or got.index(L[1][0]) < got.index(L[2][0])
    got = story.choose(L, [1, 2]); assert got.index(L[1][0]) < got.index(L[2][0])


def test_a_listed_subsidiary_is_not_counted_twice(home):
    from moneyflow import analysis, db
    db.init()
    for c, t in ((1, "INTC"), (2, "MBLY"), (3, "AAPL")):
        db.run("INSERT INTO company(cik,ticker,name,sector,loaded) VALUES(?,?,?,'Autos','2026-11-01')", c, t, t)
    cos = [dict(r) for r in db.q("SELECT * FROM company")]
    assert analysis.inside(cos, "2026-09-30") == []                      # the parent has no figures for the quarter, so the subsidiary counts
    db.run("INSERT INTO fact(cik,metric,start,end,val,filed,tag,accn,form) VALUES(1,'revenue','2026-07-01','2026-09-26',5,'2026-10-30','Revenues','a','10-Q')")
    assert [(x["ticker"], x["parent"]) for x in analysis.inside(cos, "2026-09-30")] == [("MBLY", "INTC")]


def test_spending_under_a_rare_label_counts_only_without_the_usual_one(home):
    from moneyflow import db, sec
    db.init(); db.run("INSERT INTO company(cik,ticker,name,sector,currency) VALUES(8,'V','V','Media & telecom','USD')")
    f = lambda v: {"units": {"USD": [{"start": "2026-07-01", "end": "2026-09-30", "val": v, "filed": "2026-11-01", "accn": "a", "form": "10-Q"}]}}
    total = lambda: sec.quarters(sec.fact_rows(8, "capex"), "capex")[-1][1]
    g = {"PaymentsToAcquireOtherProductiveAssets": f(17), "PaymentsToDevelopRealEstateAssets": f(2), "NetIncomeLoss": f(9), "Revenues": f(90)}
    sec.load_facts(8, raw={"facts": {"us-gaap": g}}); assert total() == 17                   # the larger of the two
    db.run("DELETE FROM fact"); sec.load_facts(8, raw={"facts": {"us-gaap": {**g, "PaymentsToAcquirePropertyPlantAndEquipment": f(20)}}}); assert total() == 20


def test_headcount_is_the_whole_company():
    from moneyflow import staff
    for text, n, us in [("As of June 30, 2026, we employed approximately 223,000 people on a full-time basis, 121,000 in the U.S. and 102,000 internationally.", 223000, 121000),
                        ("Our Company had approximately 65,900 and 69,700 employees, respectively, of which approximately 8,900 were located in the United States.", 65900, 8900),
                        ("On September 13, 33,000 manufacturing employees went out on strike. As of December 31, 2025, our total workforce was approximately 182,000 with 13% outside the U.S.", 182000, 158340),
                        ("Over 1,500 employees were certified through that program. As of December 2025, we had 47,400 employees.", 47400, None),
                        ("Under the Employee Plan, 4,765, 4,419 and 5,000 shares were sold to employees in 2026, 2025 and 2024. 22% of total employees were 55 years old or older.", None, None),
                        ("As of December 31, 2025, we had approximately 83 thousand employees across 42 countries.", 83000, None),
                        ("As of December 2025, we had headcount of 47,400, offices in over 35 countries. The average tenure of our employees was approximately 6 years.", 47400, None),
                        ("over 29,000 employees globally advancing their careers. As of December 31, 2025, our employee headcount worldwide was 134,785.", 134785, None),
                        ("a fair value of $ 2.5 million to certain officers and employees of the target.", None, None)]:
        r = staff.read(text)
        assert (r and r[0]) == n and (not r or staff.at_home(r[1], r[0], text) == us)


def test_every_major_links_to_a_census_field_and_ranges_hold_the_estimate(home, monkeypatch):
    from moneyflow import careers, db, employers as e
    db.init()
    F, I = e.pack()["fod"], e.pack()["ind"]
    assert all(set(e.fields(m)) <= set(F) for m in careers.pack()["maj"])
    assert {i for *_, v in e.SIC for i in v.split()} <= set(I)
    rows = [{"ticker": f"T{k}", "name": f"Co {k}", "sector": s, "ind": [i], "sales": 1e9 + k, "end": "2026-09-30", "grow": k % 9 - 2, "people": 900 + 40 * k, "us": 800 + 40 * k, "us_known": True, "peers": None, "market_of": s, "parts": [(i, (800 + 40 * k) / I[i][1])], "how": "report", "market": 1.0}
            for k, (s, i) in enumerate([("Software & internet", "7380"), ("Banks & lenders", "6871"), ("Health care", "8191"), ("Travel, dining & leisure", "8680")] * 40)]
    monkeypatch.setattr(e, "companies", lambda: rows)
    cs, nurse = e.for_major("1107"), e.for_major("5138")
    assert len(cs["rows"]) >= 100 and len(nurse["rows"]) >= 100
    assert cs["rows"][0]["sector"] == "Software & internet" and nurse["rows"][0]["sector"] == "Health care"
    assert all(r["low"] <= r["n"] <= r["high"] for r in cs["rows"][:40]) and cs["sales"]["range"][0] <= cs["sales"]["now"] <= cs["sales"]["range"][1]
    assert cs == e.for_major("1107")                       # the same data always gives the same ranges


def test_quarters_when_only_a_rare_label_is_current(home):
    from moneyflow import sec
    old = [("PaymentsToAcquirePropertyPlantAndEquipment", "2024-01-01", "2024-03-31", 5, "2024-05-01", "a")]
    new = [("PaymentsToAcquireOtherProductiveAssets", "2026-01-01", "2026-03-31", 9, "2026-05-01", "b")]
    assert sec.quarters(old + new, "capex")[-1][1] == 9
