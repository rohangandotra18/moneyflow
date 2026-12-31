import re
import datetime as dt
from moneyflow import analysis as a, config, db, engine, llm, net, predict, sec, story


class Jan(dt.date):
    @classmethod
    def today(cls): return cls(2027, 1, 5)


def test_new_year_still_uses_a_year_companies_have_filed(monkeypatch):
    asked = []
    monkeypatch.setattr(a.dt, "date", Jan)
    monkeypatch.setattr(sec, "frame", lambda t, p, *k: asked.append(p) or [])
    assert a.full_year() == 2025
    a.universe()
    assert set(asked) == {"CY2025"}


def test_smaller_companies_are_added_up_without_funds_or_followed_ones(monkeypatch):
    config.save({"contact_email": "a@b.co"})
    monkeypatch.setattr(net, "fetch", lambda *k, **w: {str(i): {"cik_str": i, "title": f"Co {i}", "ticker": f"T{i}"} for i in range(1, 202)})
    def frame(tag, p, *k):
        v = 2 if p.endswith(str(a.full_year())) else 1
        if tag == sec.TAGS["revenue"][0]:
            return [{"cik": i, "val": v} for i in range(1, 201)] + [{"cik": 999, "val": 5000}]
        return [{"cik": 201, "val": 1e9}, {"cik": 5, "val": v}] if tag == sec.TAGS["buybacks"][0] else []
    monkeypatch.setattr(sec, "frame", frame)
    r = a.smaller([{"cik": 1}])
    assert r["companies"] == 199 and r["sales"] == [398, 199] and r["buybacks"] == [2, 1]       # not the followed one, the unlisted one or the fund (201)
    config.save({"contact_email": ""})
    assert a.smaller([]) is None


def test_a_fitted_model_is_kept_until_the_next_market_run(monkeypatch):
    db.init()
    n = []
    monkeypatch.setattr(predict, "_model", lambda *k: n.append(1) or {"weights": [1.0], "good": True})
    db.keep_state("last_check", "2026-12-30")
    predict.model("revenue", .031); predict.model("revenue", .031)
    assert len(n) == 1
    db.keep_state("last_check", "2026-12-31")
    predict.model("revenue", .031)
    assert len(n) == 2


def test_only_company_posts_are_read_by_default():
    db.init()
    T = lambda k: type("T", (), {"kind": k, "topic": "x:" + k})()
    assert engine._read_posts(T("company")) and not engine._read_posts(T("sector")) and not engine._read_posts(T("technology")) and not engine._read_posts(None)


def test_one_customers_figure_is_not_given_to_several():
    from moneyflow import llm
    p = [{"body": "Total net sales to our largest customer amounted to\n€7,796.7 million , or 23.9% of sales in 2025 . In 2025 ,\n38.0% of total net sales were made to our two largest customers. The rest."}]
    n, line = llm._one_for_many("These customers accounted for €7,796.7 million (23.9%) in 2025.", p)
    assert n == 1 and line.startswith("Total net sales to our largest customer")
    assert llm._one_for_many("One customer made up 38.0% of sales.", p)
    assert not llm._one_for_many("Its largest customer accounted for 23.9% of sales.", p)
    assert not llm._one_for_many("Its two largest customers accounted for 38.0% of sales.", p)
    assert not llm._one_for_many("Sales rose 9%.", p)


def test_an_answer_must_come_from_a_passage_about_the_thing_asked():
    from moneyflow import llm, passages
    p = [{"body": "Mark is a trustee of a university in Texas."}, {"body": "We had 43,267 payroll employees."}]
    assert llm._not_named("Who is ASML's landlord in Texas?", "It is Mark [1].", p)
    assert not llm._not_named("How many employees does ASML have?", "It has 43,267 [2].", p)
    assert not llm._not_named("How much did it spend?", "$5 [1].", p)
    long = "nothing here " * 60 + "Total net sales to our largest customer amounted to 23.9% " + "more words " * 60
    assert "23.9%" in passages.focus(long, "share of sales from the largest customer") and len(passages.focus(long, "x")) <= 620


def test_last_years_figure_is_not_given_as_another_customers():
    from moneyflow import llm
    p = [{"body": "Total net sales to our largest customer amounted to\n€7,796.7 million , or 23.9% of total net sales in 2025 , compared\nwith €4,682.4 million , or 16.6% of total net sales in 2024 . More."}]
    assert llm._years_apart("The largest took €7,796.7 million, while the second largest took €4,682.4 million.", p)
    assert llm._years_apart("In 2025 the second customer made up 16.6% of sales.", p)
    assert not llm._years_apart("It was €7,796.7 million in 2025, up from €4,682.4 million in 2024.", p)
    assert not llm._years_apart("Its largest customer made up 23.9% of sales.", p)
    assert llm.FILLER.match("The figure is derived from the 10-K filed 2026-07-29.") and not llm.FILLER.match("The figure is 5% of sales.")


def test_other_languages_with_words_english_shares_are_dropped():
    from moneyflow import posts
    assert not posts.english("Da cassiera di Starbucks a milionaria a 23 anni: a 18 anni è arrivata in Canada con pochi spiccioli in tasca e no me")
    assert posts.english("Starbucks updated their mobile app and removed the one option I used")


def test_a_company_is_found_when_the_sec_search_returns_only_its_subsidiaries(monkeypatch):
    db.init()
    db.run("INSERT OR REPLACE INTO company(cik,name,ticker,sector) VALUES(72971,'WELLS FARGO & COMPANY','WFC','Banks & lenders')")
    monkeypatch.setattr(sec, "lookup", lambda *k: [{"cik": 1, "name": "WELLS FARGO BANK NA", "ticker": ""}])
    monkeypatch.setattr(sec, "profile", lambda c, **k: {"name": "WELLS FARGO & COMPANY", "ticker": "WFC", "sector": "Banks & lenders"})
    assert a.resolve("Wells Fargo", "company").cik == a.resolve("wells fargo", "auto").cik == 72971
    db.run("INSERT OR REPLACE INTO company(cik,name,ticker,sector) VALUES(40545,'Goldman Sachs BDC, Inc.','GSBD','Banks & lenders'),(886982,'GOLDMAN SACHS GROUP INC','GS','Banks & lenders'),(19617,'JPMORGAN CHASE & CO','JPM','Banks & lenders')")
    db.run("INSERT INTO fact(cik,metric,start,end,val,filed,tag,accn,form) VALUES(886982,'revenue','a','b',6e10,'c','t','x','10-K'),(40545,'revenue','a','b',4e8,'c','t','x','10-K')")
    assert a.listed("Goldman Sachs")["ticker"] == "GS" and a.listed("JP Morgan")["ticker"] == "JPM"
    assert a.listed("Wells Fargo & Co") is None or a.listed("Wells Fargo & Co")["cik"] == 72971
    assert a.listed("solar power") is None


def test_a_subject_is_not_opened_as_a_small_company_of_that_name(monkeypatch):
    db.init()
    monkeypatch.setattr(sec, "lookup", lambda *k: [{"cik": 7, "name": "Lithium Corp", "ticker": "LTUM"}])
    monkeypatch.setattr(sec, "profile", lambda c, **k: {"name": "Lithium Corp", "ticker": "LTUM", "sector": "Mining"})
    assert a.resolve("Lithium").kind == "technology" and a.resolve("lithium", "company").kind == "company"


def test_a_table_row_keeps_its_heading_year_and_unit():
    from moneyflow import passages as p
    row = lambda *c: "<tr>" + "".join(f"<td>{x}</td>" for x in c) + "</tr>"
    h = "<p>Revenue, classified by the major geographic areas, was as follows:</p><table>" + row("(In millions)") + row("Year Ended June 30,", "2026", "2025") + row("United States (a)", "$", "170,794", "$", "144,546") + row("Other countries", "161,045", "137,178") + "</table><p>After.</p>"
    t = p.clean(h)
    assert "| Other countries | Year Ended June 30, 2026: 161,045 million | Year Ended June 30, 2025: 137,178 million" in t.replace("30, 2", "30, 2")
    big = p.split(p.clean(h.replace(row("Other countries", "161,045", "137,178"), "".join(row(f"Area {i} with a longer name", "1,0%02d" % i, "2,000") for i in range(40)))))
    assert len(big) > 1 and all("major geographic areas" in x for x in big if "| Area" in x)
    pct = p.clean("<table>" + row("(in millions, except stores)", "2026") + row("Margin", "42.9", "%") + row("Number of stores", "2,372") + row("Sales", "$", "9,000") + "</table>")
    assert "42.9%" in pct and "2,372 million" not in pct and "$9,000 million" in pct


def test_a_layout_table_is_plain_text():
    from moneyflow import passages as p
    assert p.clean("<table><tr><td>•</td><td>We opened stores.</td></tr></table>") == "• We opened stores."


def test_a_quarter_is_not_given_as_a_year():
    ps = [{"body": "Revenue was as follows:\n| United States | Three Months Ended September 30, 2026: $49,459 million | Three Months Ended September 30, 2025: $40,077 million"}]
    assert llm._years_apart("Microsoft made $49,459 million in the United States in 2026.", ps)
    assert not llm._years_apart("Microsoft made $49,459 million in the United States in the three months to September 2026.", ps)


def test_the_filing_is_quoted_when_the_answer_lacks_the_figure():
    ps = [{"body": "Demand creation:\n| Demand creation expense | FISCAL 2026: $4,754 million | FISCAL 2025: $4,689 million"}]
    q = "How much did Nike spend on advertising?"
    assert "$4,754 million" in llm._quote_line(q, ["Demand creation expense | FISCAL 2026: $4,754 million"], ps, "Nike")
    assert llm._quote_line(q, ["something it made up entirely"], ps, "Nike") is None


def test_a_name_in_the_question_must_be_in_the_cited_passage():
    ps = [{"body": "We recorded a $1.35 billion charge for 3SBio."}, {"body": "Remuneration from American Express was $8.2 billion."}]
    assert llm._not_named("What did Pfizer pay for its Mars office?", "It paid $1.35 billion [1].", ps, "PFIZER INC")
    assert not llm._not_named("How much does Delta get from American Express?", "It got $8.2 billion [2].", ps, "DELTA AIR LINES, INC.")


def test_a_missing_cell_does_not_shift_the_years():
    from moneyflow import passages as p
    h = ("<table><tr><td></td><td colspan=2>2025</td><td colspan=2>2024</td><td colspan=2>Change $</td></tr>"
         "<tr><td>Revenue (in millions)</td><td>$</td><td>9,100</td><td>$</td><td>8,000</td><td>$</td><td>1,100</td></tr>"
         "<tr><td>Daily volume (in thousands)</td><td style=\"x\"/><td>20,847</td><td></td><td>22,418</td><td></td><td></td></tr>"
         "<tr><td>Revenue per piece</td><td></td><td></td><td>$</td><td>13.60</td><td></td><td></td></tr></table>")
    t = p.clean(h)
    assert "2025: 84,600 thousand" in p.clean("<table><tr><td>(in millions)</td><td>2025</td></tr><tr><td>Total paid members (000s) (1)</td><td>84,600</td></tr><tr><td>Fees</td><td>1,412</td></tr></table>")
    assert "RevPAR, 2025: $185.78 |" in p.clean("<table><tr><td>(in millions)</td><td>RevPAR, 2025</td><td>Rate, 2025</td></tr><tr><td>Europe</td><td>$185.78</td><td>9%</td></tr><tr><td>Asia</td><td>$120.10</td><td>8%</td></tr></table>")
    assert "2025: $187.3 billion" in p.clean("<table><tr><td>(in millions)</td><td>2025</td></tr><tr><td>Revenue ($B)</td><td>$187.3</td></tr><tr><td>Cost</td><td>5,000</td></tr></table>")
    assert "2025: 20,847 thousand | 2024: 22,418 thousand" in t and "| Revenue per piece | 2024: $13.60" in t and "13.60 million" not in t


def test_a_tables_title_stays_with_its_rows():
    from moneyflow import passages as p
    t = p.clean("<table><tr><td>(Amounts in millions)</td></tr><tr><td>Sam's Club net sales by category</td><td>2026</td><td>2025</td></tr><tr><td>Grocery</td><td>$64,706</td><td>$61,253</td></tr></table>")
    assert "Sam's Club net sales" in t and "| Grocery | 2026: $64,706 million | 2025: $61,253 million" in t


def test_a_table_title_survives_when_the_paragraph_above_is_already_there():
    from moneyflow import passages as p
    h = ("<p>Of the total, approximately $35.8 billion related to eCommerce for the year.</p><table><tr><td>Sam's Club net sales by category</td><td>2026</td></tr>"
         "<tr><td>Grocery</td><td>$64,706</td></tr><tr><td>Fuel</td><td>$11,000</td></tr></table>")
    assert "Sam's Club" in p.split(p.clean(h))[0] and p.split(p.clean(h))[0].count("35.8 billion") == 1


def test_a_right_answer_is_kept_when_its_evidence_was_copied_badly():
    ps = [{"body": "Collectively, our three largest customers accounted for 43% of our net revenue in 2025."}]
    assert llm._borne_out("The three largest customers accounted for 43% of net revenue in 2025 [1].", ps)
    assert not llm._borne_out("The three largest customers accounted for 55% of net revenue in 2025 [1].", ps)
    assert not llm._not_named("How many people work at Boeing?", "Boeing had a total workforce of 182,000 [1].", [{"body": "Boeing's total workforce was approximately 182,000."}], "BOEING CO")


def test_three_rows_of_a_table_can_be_counted():
    ps = [{"body": "Our three largest customers:\n| McKesson, Inc. | 2025: 25%\n| Cencora, Inc. | 2025: 16%"}, {"body": "The rate was 25% lower."}]
    assert llm._count_ok("McKesson and Cencora are the two largest customers, with 25% and 16%.", ps)


def test_a_table_figure_keeps_its_own_row_period_and_title():
    ps = [{"body": "Revenue by geographic area was as follows:\n| Americas | Three Months, 2026: $3,974 million | Nine Months, 2026: $11,601 million\n| EMEA | Three Months, 2026: 1,852 million | Nine Months, 2026: 5,400 million"},
          {"body": "Sam's Club U.S. net sales by merchandise category\n| Grocery | Year Ended January 31, 2026: $64,706 million"}]
    assert "Americas" in llm._wrong_row("Adobe's revenue from outside the US is $11,601 million.", ps, "ADOBE INC.")[1]
    assert llm._wrong_row("Revenue in the Americas was $11,601 million in the three months to August.", ps, "ADOBE INC.")
    assert not llm._wrong_row("Revenue in the Americas was $11,601 million in the nine months to August.", ps, "ADOBE INC.")
    assert "Sam's Club" in llm._wrong_row("Walmart U.S. made $64,706 million from grocery.", ps, "Walmart Inc.")[2]
    assert not llm._wrong_row("Sam's Club sold $64,706 million of grocery.", ps, "Walmart Inc.")


def test_counting_the_figures_in_a_sentence_is_allowed():
    d = "McKesson, Inc. 25%\nCencora, Inc. 16%"
    assert llm.guard("McKesson, Inc. and Cencora, Inc. are the two largest, with 25% and 16%.", d)[1] == 0
    assert llm.guard("The three largest had 25% and 16%.", d)[1] == 1
    assert llm.guard("It gets 25% of sales from the U.S. Government.", d + " U.S. Government")[0].endswith("Government.")


def test_your_own_files_do_not_push_out_the_filing(monkeypatch):
    seen = []
    monkeypatch.setattr(llm, "_ask", lambda q, r, ps: (seen.append(len(ps)), (llm.NONE, 0, []))[1])
    mine, theirs = [{"form": "your file a.pdf", "body": "x"}] * 3, [{"form": "10-K", "body": "y"}] * 20
    llm.ask("How much did it sell?", {"kind": "company", "name": "A"}, mine + theirs)
    assert seen == [0, 8, 23]


def test_a_year_above_the_rows_is_put_on_every_figure():
    from moneyflow import passages as p
    row = lambda *c: "<tr>" + "".join(f"<td>{x}</td>" for x in c) + "</tr>"
    t = p.clean("<table>" + row("(In millions)", "Americas", "China") + row("2026") + row("Net sales", "$198,083", "$82,378") + row("2025") + row("Net sales", "$178,353", "$64,377") + "</table>")
    assert "2026, Americas: $198,083 million | 2026, China: $82,378 million" in t and "2025, China: $64,377 million" in t
    ps = [{"form": "10-K", "date": "2026-07-15", "body": "Inventories\n| Inventories | MAY 31, 2025, TOTAL: $7,489 million"}]
    assert "2025" in llm._wrong_row("Nike's inventory in 2026 was $7,489 million.", ps, "Nike")[1]


def test_one_year_does_not_include_another_and_quarters_are_not_invented(monkeypatch):
    ps = [{"form": "10-K", "date": "2026-02-20", "body": "Advertising expenses were $5.4 billion in 2025."}, {"form": "10-Q", "date": "2026-10-27", "body": "Advertising expenses were $1,777 million in the three months ended October 2, 2026."}]
    say = lambda t: monkeypatch.setattr(llm, "chat", lambda *k, **w: {"evidence": [p["body"] for p in ps], "found": True, "answer": t})
    rep = {"kind": "company", "name": "Coca-Cola", "at": "2026-12-31", "findings": []}
    say("Coca-Cola spent $5.4 billion on advertising in 2025 [1]. This includes $1,777 million for the three months ended October 2, 2026 [2].")
    assert llm._ask("How much did it spend on advertising?", rep, ps)[0] == "Coca-Cola spent $5.4 billion on advertising in 2025 [1]."
    say("Coca-Cola spent $5.4 billion on advertising in 2025 [1]. It spent $1,777 million in the third quarter of 2026 [2].")
    assert "third quarter" not in llm._ask("How much did it spend on advertising?", rep, ps)[0]


def test_a_badly_copied_quote_keeps_only_what_the_filing_says(monkeypatch):
    ps = [{"form": "10-K", "date": "2026-01-23", "body": "Collectively, our three largest customers accounted for 43% of our net revenue in 2025, 45% of our net revenue in 2024."}]
    said = "In 2025, the three largest customers accounted for 43% of Intel's net revenue. This is shown in the 'Concentration of Revenue' section of the 10-K filing [1]. Apple is the largest customer, with $12.8 billion [1]."
    monkeypatch.setattr(llm, "chat", lambda *k, **w: {"evidence": ["From the 10-K filed 2026-01-23: 1 See "], "found": True, "answer": said})
    a = llm._ask("How much of Intel's revenue comes from its three largest customers?", {"kind": "company", "name": "INTEL CORP", "at": "2026-12-31", "findings": []}, ps)[0]
    assert "43%" in a and "Apple" not in a and "section" not in a


def test_model_numbers_are_columns_and_double_percent_signs_are_one():
    from moneyflow import passages as p
    row = lambda *c: "<tr>" + "".join(f"<td>{x}</td>" for x in c) + "</tr>"
    t = p.clean("<table>" + row("", "737", "767", "Total") + row("2025", "", "", "") + row("Deliveries", "447", "30", "600") + row("Cumulative deliveries", "9,240", "1,351", "") + "</table>")
    assert "| Deliveries | 2025, 737: 447 | 2025, 767: 30 | 2025, Total: 600" in t
    t = p.clean("<table><tr><td></td><td>2025</td><td></td><td></td><td>2024</td><td></td><td></td></tr>" + row("Americas", "$14,120", "", "", "$12,891", "", "") + row("Percentage of total revenue", "59", "%", "%", "60", "%", "%") + row("EMEA", "6,289", "", "", "5,554", "", "") + "</table>")
    assert "| Percentage of total revenue | 2025: 59% | 2024: 60%" in t and "| EMEA | 2025: 6,289" in t


def test_search_knows_us_and_reads_the_title_of_a_table():
    from moneyflow import passages as p
    pad = [{"body": f"We operate stores and clubs and Walmart works on item {i} for customers.", "vec": None} for i in range(30)]
    rows = pad + [{"body": "Sam's Club U.S. net sales by merchandise category\n| Grocery | 2026: $64,706 million", "vec": None}, {"body": "Walmart U.S. net sales by merchandise category\n| Grocery | 2026: $285,482 million", "vec": None}]
    assert "285,482" in p.rank(rows, "How much did Walmart US make from grocery?", 3, "Walmart Inc.")[0]["body"]
    rows = pad + [{"body": "Changes in U.S. Government priorities could hurt sales to the U.S. Government.", "vec": None}, {"body": "We derived 72% of our sales from the U.S. Government in 2025.", "vec": None}]
    assert "72%" in p.rank(rows, "How much of Lockheed Martin's sales come from the US government?", 3, "LOCKHEED MARTIN CORP")[0]["body"]


def test_sales_split_only_by_region_are_given_whole():
    ps = [{"form": "10-K", "date": "2026-01-15", "body": "Geographical Information, revenue\n| Americas | 2025: $14,120 million | 2024: $12,891 million\n| EMEA | 2025: 6,289 million | 2024: 5,554 million\n| APAC | 2025: 3,360 million | 2024: 3,060 million\n| Total revenue | 2025: $23,769 million"}]
    q = "How much revenue does Adobe get from outside the US?"
    a = llm._regions(q, ps)[1]
    assert "Americas $14,120 million, EMEA $6,289 million, APAC $3,360 million" in a and "Americas includes the US" in a
    ps[0]["body"] += "\n| United States | 2025: $12,000 million"
    assert llm._regions(q, ps) is None


def test_all_time_totals_are_not_one_years():
    ps = [{"body": "Deliveries were as follows:\n| Cumulative deliveries | 2025, 737: 9,240\n| Deliveries | 2025, 737: 447 | 2025, Total: 600"}]
    assert llm._running_total("Boeing delivered 9,240 737 aircraft in 2025.", ps)
    assert not llm._running_total("Boeing has delivered 9,240 of the 737 since it began.", ps)
    assert not llm._running_total("Boeing delivered 600 airplanes in 2025.", ps)


def test_a_finished_year_is_looked_up_in_the_yearly_report():
    from moneyflow import passages as p
    rows = [{"form": "10-Q", "date": "2026-10-27", "body": f"Deliveries of airplanes during 2025 were {i} in part.", "vec": None} for i in range(9)] + [{"form": "10-K", "date": "2026-01-30", "body": "Deliveries of airplanes during 2025 were 600 in total.", "vec": None}]
    assert p.rank(rows, "How many airplanes did it deliver in 2025?", 1)[0]["form"] == "10-K"
    assert p.rank(rows, "How many airplanes did it deliver in the third quarter of 2025?", 1)[0]["form"] == "10-Q"


def test_the_apps_own_label_in_a_quote_does_not_spoil_it(monkeypatch):
    ps = [{"form": "10-K", "date": "2026-01-30", "body": "BCA deliveries, including intercompany deliveries, as of December 31 were as follows:\n| Cumulative deliveries | 2025, 737: 9,240\n| Deliveries | 2025, 737: 447 | 2025, Total: 600"}]
    monkeypatch.setattr(llm, "chat", lambda *k, **w: {"evidence": ["From the 10-K filed 2026-01-30: BCA deliveries, including intercompany deliveries, as of December 31 were as follows: | Deliveries | 2025, 737: 447 | 2025, Total: 600 [1]"], "found": True, "answer": "Boeing delivered 600 commercial airplanes in 2025."})
    assert "600" in llm._ask("How many airplanes did Boeing deliver in 2025?", {"kind": "company", "name": "BOEING CO", "at": "2026-12-31", "findings": []}, ps)[0]
    q = "How many airplanes did Boeing deliver in 2025?"
    assert not llm._not_named(q, "Boeing delivered 600 commercial airplanes in 2025 [1].", ps, "BOEING CO")
    assert llm._not_named("How many dogs did Boeing hire in 2025?", "Boeing hired 600 dogs in 2025 [1].", ps, "BOEING CO")


def test_an_increase_is_not_the_amount_itself():
    ps = [{"body": "We increased the accounting quantity by 800 units during the year ended December 31, 2025, due to orders and delivering airplanes. We employ 182,000 people."}]
    assert llm._change_as_level("Boeing delivered 800 units of airplanes in 2025.", ps)
    assert not llm._change_as_level("Boeing increased its accounting quantity by 800 units.", ps)
    assert not llm._change_as_level("Boeing employs 182,000 people.", ps)


def test_an_extract_of_a_long_table_keeps_its_total():
    from moneyflow import passages as p
    body = "Stores as of January 31, 2026\n" + "\n".join(f"| State {i} | Stores: {i} | Retail Square Feet (in thousands): {i}00 thousand" for i in range(10, 40)) + "\n| Total | Stores: 1,995 | Retail Square Feet (in thousands): 250,518 thousand"
    assert "1,995" in p.focus(body, "How many stores does Target have?")


def test_a_percentage_is_not_found_in_a_date():
    ps = [{"body": "BGS revenues consisted of the following: Revenue from contracts with customers:\n| Revenue from the U.S. government (1) | Years ended December 31, 2025: 31%"}, {"body": "In 2025, on December 31, we had orders."}]
    assert "BGS" in llm._wrong_row("In 2025, 31% of Boeing's revenue came from the U.S. government.", ps, "BOEING CO")[2]
    ps = [{"body": "As of year-end 2025, our system included 9,805 properties (1,779,936 rooms) in 145 countries."}]
    assert not llm._not_named("How many hotels does Marriott have?", "Marriott has 9,805 properties in its system [1].", ps, "MARRIOTT INTERNATIONAL INC")


def test_a_sentence_that_counts_the_thing_asked_for_comes_first():
    from moneyflow import passages as p
    pad = [{"body": f"Hotels are described in item {i} of our system.", "vec": None} for i in range(30)]
    rows = pad + [{"body": "Portfolio at year-end 2025\n| Marriott ® Hotels | Properties | Europe: 79 | Total: 619", "vec": None}, {"body": "As of year-end 2025, our system included 9,805 properties (1,779,936 rooms) in 145 countries and territories.", "vec": None}]
    assert any("9,805" in r["body"] for r in p.rank(rows, "How many hotels does Marriott have?", 3, "MARRIOTT INTERNATIONAL INC"))


def test_a_brand_with_the_companys_name_is_not_the_company():
    ps = [{"body": "Portfolio at year-end 2025\n| Marriott ® Hotels | Properties | Europe: 79 | Total: 619"}]
    assert llm._brand_as_company("Marriott has 619 properties at year-end 2025.", ps, "MARRIOTT INTERNATIONAL INC")
    assert not llm._brand_as_company("The Marriott Hotels brand has 619 properties.", ps, "MARRIOTT INTERNATIONAL INC")
    assert not llm._brand_as_company("Pfizer sold $7,961 million of Eliquis.", [{"body": "| Eliquis ® | 2025: $7,961 million"}], "PFIZER INC")


def test_what_it_paid_for_must_be_in_the_filing():
    ps = [{"body": "The Company agreed to pay $15 million and to cooperate as set forth in the settlement agreement."}]
    assert llm._not_named("How much did Southwest pay for its castle?", "Southwest paid $15 million in the settlement agreement [1].", ps, "SOUTHWEST AIRLINES CO")
    assert not llm._not_named("How much did Southwest pay for the settlement?", "Southwest paid $15 million in the settlement agreement [1].", ps, "SOUTHWEST AIRLINES CO")


def test_a_divisions_share_is_not_the_companys():
    q = "What share of Boeing's revenue comes from the US government?"
    assert llm._part_share(q, "In 2025, 91% of BDS revenues from contracts with customers came from the U.S. government.", "BOEING CO")
    assert llm._part_share(q, "The U.S. government accounted for 30% of BGS revenues in 2023.", "BOEING CO")
    for ok in ("The U.S. government represented 35% of consolidated revenues in 2025.", "35% of Boeing's revenues came from the U.S. government.", "35% of our total revenues in 2025."):
        assert not llm._part_share(q, ok, "BOEING CO")
    assert not llm._part_share("What share of BDS revenue is from the government?", "91% of BDS revenues came from the U.S. government.", "BOEING CO")


def test_what_it_also_had_is_not_included():
    ps = [{"body": "At year-end 2025, our system included 9,805 properties in 145 countries, and we also had approximately 4,100 properties in our development pipeline."}]
    assert llm._also_had("This includes 7,644 franchised and approximately 4,100 properties in development pipeline.", ps)
    assert not llm._also_had("This includes 7,644 franchised properties.", ps)
    assert not llm._also_had("Marriott also had approximately 4,100 planned properties.", ps)


def test_all_fuel_beats_jet_fuel():
    ps = [{"form": "10-K", "body": "Costs for jet fuel:\n| 2026 | Total Jet Fuel Costs (in millions): $3,050 million"},
          {"form": "10-K", "body": "Operating expenses:\n| Fuel | 2026: 4,052 million | 2025: 3,775 million | Percent Change: 7"},
          {"form": "10-K", "body": "Operating expenses:\n| Fuel | 2026: 3,565 million | 2025: 3,316 million"}]
    n, said = llm._whole_cost("How much did FedEx spend on fuel?", "FedEx spent $3,050 million on fuel in 2026 [1].", ps)
    assert n == 2 and "$4,052 million for 2026" in said
    assert not llm._whole_cost("How much did FedEx spend on jet fuel?", "FedEx spent $3,050 million on jet fuel in 2026 [1].", ps)
    assert not llm._whole_cost("How much did FedEx spend on fuel?", "FedEx spent $4,052 million on fuel in 2026 [2].", ps)


def test_a_divisions_table_row_is_not_quoted_for_the_company():
    q = "What share of Boeing's revenue comes from the US government?"
    row = "| Revenue from the U.S. government (1) | Nine months ended September 30, 2026: 93%"
    ps = [{"form": "10-K", "body": "BDS revenues consisted of the following: Revenue from contracts with customers:\n" + row}]
    assert llm._quote_line(q, [row], ps, "BOEING CO") is None
    assert llm._quote_line(q, [row], [{"form": "10-K", "body": "Revenues by customer:\n" + row}], "BOEING CO")


def test_a_name_with_an_apostrophe_is_still_the_company():
    ps = [{"body": "Advertising expenses were $ 978 million, $ 921 million, and $ 831 million in 2025, 2024, and 2023, respectively."}]
    assert not llm._not_named("How much did Lowe's spend on advertising?", "Lowe's spent $978 million on advertising in 2025 [1].", ps, "LOWES COMPANIES INC")


def test_a_circus_is_not_a_circumstance():
    ps = [{"body": "Under the circumstances, we purchased an annuity contract for $ 673 million."}]
    assert llm._not_named("What did General Dynamics pay for its circus?", "The payment was made using plan assets.", ps, "GENERAL DYNAMICS CORP")


def test_units_are_not_millions():
    from moneyflow import passages as p
    html = "<p>Dollars in millions</p><table><tr><td></td><td>2025</td><td>2024</td></tr><tr><td>Revenue</td><td>$13,110</td><td>$11,249</td></tr><tr><td>Gulfstream aircraft deliveries (in units)</td><td>158</td><td>136</td></tr></table>"
    out = p.clean(html)
    assert "deliveries (in units) | 2025: 158 |" in out and "13,110 million" in out


def test_what_is_added_after_the_figure_must_be_the_filings():
    ps = [{"body": "Deliveries during 2025 were as follows:\n| Deliveries | 737: 447 | 767: 30 (7) | 777: 35 (15) | 787: 88 | Total: 600"}, {"body": "We employed 415,000 people. We have over 400,000 team members."},
          {"body": "| Advertising | Years Ended, January 30, 2026: 973 million\nAdvertising expenses were $ 978 million in 2025."}]
    cut = lambda q, *k: llm._extras(q, list(k), ps)
    assert len(cut("How many airplanes did Boeing deliver in 2025?", "Boeing delivered 600 airplanes in 2025 [1].", "7 767 and 15 777 were not delivered [1].")) == 1
    assert len(cut("How many people work at Target?", "Target employs 415,000 people [2].", "It also has over 400,000 team members, which is likely a more recent figure [2].")) == 1
    assert len(cut("How much did Lowe's spend on advertising?", "Lowe's spent $978 million on advertising in 2025 [3].", "The 2026 advertising expenses were $973 million [3].")) == 1
    assert len(cut("How many hotels are there?", "It has 9,805 hotels [1].", "The total is 9,805 [1].")) == 1
    assert len(cut("How many airplanes did Boeing deliver in 2025?", "Boeing delivered 600 airplanes in 2025 [1].", "That includes 447 of the 737 [1].")) == 2


def test_a_quarters_end_is_not_the_years_end():
    ps = [{"body": "Of the total backlog at the end of the third quarter of 2026, $32.6 billion was not expected to be filled in the following twelve months."}]
    assert "end of the third quarter of 2026" in llm._date_of("At the end of 2026, $32.6 billion of the backlog was not expected to be filled.", ps)
    assert llm._date_of("At the end of 2025, it was $9 billion.", ps) == "At the end of 2025, it was $9 billion."


def test_invisible_cells_are_empty():
    from moneyflow import passages as p
    z = "<td>&#8203;</td>"
    html = f"<p>All amounts are in millions</p><table><tr><td></td>{z}<td>2026</td>{z}<td>2025</td></tr><tr><td>Research and development expenses</td>{z}<td>$2,360</td>{z}<td>$2,311</td></tr><tr><td>Other</td>{z}<td>$12</td>{z}<td>$11</td></tr></table>"
    out = p.clean(html)
    assert "| Research and development expenses | 2026: $2,360 million | 2025: $2,311 million" in out and "\u200b" not in out


def test_a_percentage_column_stays_one():
    from moneyflow import passages as p
    html = "<p>(in millions)</p><table><tr><td>Revenue</td><td>2025</td><td>2024</td><td>Change</td></tr><tr><td>Broadband</td><td>$25,837</td><td>$25,660</td><td>0.7%</td></tr><tr><td>Wireless</td><td>4,967</td><td>4,273</td><td>16.3</td></tr><tr><td>Video</td><td>1,099</td><td>1,404</td><td>(21.7)</td></tr></table>"
    out = p.clean(html)
    assert "4,967 million" in out and "Change: 16.3%" in out and "Change: (21.7%)" in out


def test_the_filings_own_scale_is_used():
    from moneyflow import passages as p
    tag = lambda v, s: f'$ <ix:nonFraction name="us-gaap:X" scale="{s}">{v}</ix:nonFraction>'
    out = p.clean(f"<p>Advertising costs totaled {tag('1,180', 6)} in 2025 and {tag('10.2', 9)} billion before; a share cost {tag('4.15', 0)}.</p>")
    assert "1,180 million in 2025" in out and "billion billion" not in out and re.search(r"4\.15\s*\.", out)


def test_what_is_owed_is_not_what_was_paid():
    q = "How much did Visa pay in client incentives?"
    ps = [{"body": "Liabilities\n| Accounts payable | June 30, 2026: 400 million\n| Client incentives | June 30, 2026: 5,884 million"}, {"body": "| Client incentives | For the Years Ended September 30, 2026: (18,317) million"}]
    assert llm._owed_as_paid(q, "Visa paid $5,884 million in client incentives [1].", ps)
    assert not llm._owed_as_paid(q, "Visa paid $18,317 million in client incentives [2].", ps)


def test_the_row_named_for_what_was_asked_wins():
    ps = [{"form": "10-K", "body": "Consolidated Balance Sheets: receivables from pharmacy sales were $ 631 million."},
          {"form": "10-K", "body": "The following table presents sales revenue by type of product:\n| Pharmacy | 2025, Amount: 18,171 million | 2025, % of total: 12.3% | 2024 (3), Amount: 15,691 million\n| Other | 2025, Amount: 1,129 million"},
          {"form": "10-K", "body": "Segment results\n| Revenue:\n| Studios | 2025: 11,286 million | 2024: 11,092 million\n| Adjusted EBITDA:\n| Studios | 2025: 99,099 million"},
          {"form": "10-K", "body": "Net revenue\n| Client incentives | For the Years Ended September 30, 2026: (18,317) million"}]
    row = lambda q, a: llm._own_row(q, a, ps)
    assert "$18,171 million for 2025 [2]" in row("How much does Kroger make from its pharmacies?", "Receivables were $631 million [1].")[1]
    assert "$11,286 million for 2025 [3]" in row("How much did Comcast's studios make?", "Studios made $8,308 million in 2023 [1].")[1]
    assert "$18,317 million for 2026 [4]" in row("How much did Visa pay in client incentives?", "Visa owed $12.2 billion [1].")[1]
    assert row("How much did Comcast's studios make?", "Studios made $11.3 billion in 2025 [3].") is None
    assert row("How much did Kroger pay for its spaceship?", llm.NONE) is None


def test_a_filing_that_says_all_amounts_are_in_millions():
    from moneyflow import passages as p
    html = "<p>All amounts are presented in millions of U.S. dollars unless otherwise specified.</p><p>" + "Plain words about the business. " * 9 + "</p><table><tr><td></td><td>2026</td><td>2025</td></tr><tr><td>Research and development expenses</td><td>2,360</td><td>2,311</td></tr><tr><td>Tractors shipped</td><td>4,000</td><td>3,900</td></tr></table>"
    out = p.clean(html)
    assert "2026: 2,360 million" in out and "4,000 million" not in out


def test_advertising_sold_is_not_advertising_paid_for():
    ps = [{"form": "10-K", "body": "Advertising expense for fiscal 2026 and 2025 was $ 6.8 billion and $ 6.5 billion."}, {"form": "10-K", "body": "Revenues by source:\n| Advertising | 2026: 11,529 million | 2025: 11,000 million"}]
    for a in ("Disney spent $6.8 billion on advertising in fiscal 2026 [1].", llm.NONE):
        assert llm._own_row("How much did Disney spend on advertising?", a, ps) is None


def test_a_hyphen_in_the_name_is_still_the_company():
    ps = [{"body": "Our Company expenses advertising costs, which were $ 5.4 billion in 2025."}]
    assert not llm._not_named("How much did Coca-Cola spend on advertising?", "It spent $5.4 billion on advertising in 2025 [1].", ps, "COCA COLA CO")


def test_a_count_in_plain_words_is_quoted_when_the_ai_finds_nothing():
    ps = [{"form": "10-K", "body": "Starbucks is the premier roaster of coffee in the world, operating in 91 markets. We have 5,000 patents."}]
    assert "91 markets" in llm._count_line("How many countries does Starbucks operate in?", ps, "STARBUCKS CORP")[1]
    assert llm._count_line("How many patents does Starbucks' dog own?", ps, "STARBUCKS CORP") is None


def test_the_usual_average_price_wins():
    ps = [{"form": "10-K", "body": "| Fuel purchase cost | Average Price Per Gallon, Year Ended December 31, 2025: $2.34"}, {"form": "10-K", "body": "| Total fuel expense | Average Price Per Gallon, 2025: $2.30"}, {"form": "10-K", "body": "| 2025 | Average Price Per Gallon: $2.30"}]
    q = "How much did Delta pay per gallon of fuel?"
    assert "$2.30 per gallon for 2025" in llm._usual_price(q, "Delta paid $2.34 per gallon of fuel in 2025 [1].", ps)[1]
    assert llm._usual_price(q, "Delta paid $2.30 per gallon of fuel in 2025 [2].", ps) is None


def test_rows_that_open_with_it_and_part_years():
    ps = [{"form": "10-K", "body": "Freight revenues Millions\n| Coal & renewables | 2025: 1,786 million | 2024: 1,483 million"},
          {"form": "10-K", "body": "Provisionally priced sales\n| Copper | Provisionally Priced Sales 2025: 66 million"}, {"form": "10-K", "body": "Sales:\n| Copper | Year Ended December 31, 2025: $1,438 million"},
          {"form": "10-Q", "body": "Table 1\n| Net interest income | Quarter ended Sep 30, 2026: $12,517 million | Nine months ended Sep 30, 2026: $36,930 million | % Change: 5%"}]
    assert "“Coal & renewables” at $1,786 million for 2025" in llm._own_row("How much did Union Pacific make from coal?", "Freight revenues were $23.2 billion [1].", ps)[1]
    assert "$1,438 million" in llm._own_row("How much did Newmont make from copper?", "It made $66 million [2].", ps)[1]
    assert "$36,930 million for the nine months ended Sep 30, 2026" in llm._own_row("How much net interest income did Wells Fargo earn?", "The losses were (71) million [4].", ps)[1]


def test_a_cell_that_says_only_millions():
    from moneyflow import passages as p
    out = p.clean("<p>x</p><table><tr><td>Millions</td><td>2025</td><td>2024</td></tr><tr><td>Coal</td><td>1,786</td><td>1,483</td></tr><tr><td>Grain</td><td>3,926</td><td>3,828</td></tr></table>")
    assert "| Coal | 2025: 1,786 million" in out


def test_a_note_under_one_table_does_not_set_the_unit_of_all():
    from moneyflow import passages as p
    tag = lambda v: f'<ix:nonFraction unitRef="usd" scale="6" name="x">{v}</ix:nonFraction>'
    rows = "".join(f"<tr><td>Item {i}</td><td>${tag(f'{i + 100}')}</td><td>${tag(f'{i + 90}')}</td></tr>" for i in range(30))
    head = "<tr><td></td><td>2025</td><td>2024</td></tr>"
    out = p.clean(f"<p>All amounts are reported in thousands of ounces.</p><table>{head}{rows}</table><p>Sales are set forth below by metal and by the mine they come from.</p><table>{head}<tr><td>Copper</td><td>$1,438</td><td>$1,327</td></tr></table>")
    assert "| Copper | 2025: $1,438 million" in out and "thousand" not in out.split("Copper")[1]


def test_freight_revenues_millions():
    from moneyflow import passages as p
    out = p.clean("<p>x</p><table><tr><td>Freight revenues Millions</td><td>2025</td><td>2024</td><td>% Change 2025 v 2024</td></tr><tr><td>Coal</td><td>1,786</td><td>1,483</td><td>20</td></tr></table>")
    assert "2025: 1,786 million" in out and "20 million" not in out


def test_share_awards_do_not_become_millions():
    from moneyflow import passages as p
    tag = lambda v: f'<ix:nonFraction unitRef="usd" scale="6" name="x">{v}</ix:nonFraction>'
    out = p.clean(f"<p>x</p><table><tr><td></td><td>Shares (thous.)</td><td>Weighted-Average Grant-Date Fair Value</td></tr><tr><td>Forfeited RSUs</td><td>(87)</td><td>219.28</td></tr><tr><td>Total intrinsic value</td><td>${tag('10')}</td><td></td></tr><tr><td>Tax</td><td>${tag('11')}</td><td></td></tr><tr><td>Cost</td><td>${tag('12')}</td><td></td></tr></table>")
    assert "(87) million" not in out and "219.28 million" not in out


def test_a_unit_that_changes_partway_down():
    from moneyflow import passages as p
    row = lambda *c: "<tr>" + "".join(f"<td>{x}</td>" for x in c) + "</tr>"
    out = p.clean("<p>x</p><table>" + row("", "2025", "2024") + row("Average Daily Package Volume (in thousands):") + row("Ground", "15,119", "16,452") + row("Average Revenue Per Piece:") + row("Ground", "$11.60", "$10.89") + row("Revenue (in millions):") + row("Next Day Air", "$9,652", "$9,703") + "</table>")
    assert "| Ground | 2025: 15,119 thousand" in out and "| Ground | 2025: $11.60 |" in out and "| Next Day Air | 2025: $9,652 million" in out


def test_each_tagged_figure_keeps_its_own_size():
    from moneyflow import passages as p
    tag = lambda v, s, u="usd": f'<ix:nonFraction unitRef="{u}" scale="{s}" name="x">{v}</ix:nonFraction>'
    out = p.clean(f"<p>x</p><table><tr><td></td><td>RSUs (in thousands)</td><td>Aggregate Intrinsic Value</td></tr><tr><td>Outstanding</td><td>{tag('5,109', 3, 'shares')}</td><td>${tag('734,635', 3)}</td></tr></table>")
    assert "5,109 thousand" in out and "$734,635 thousand" in out


def test_a_plain_heading_ends_the_unit_before_it():
    from moneyflow import passages as p
    row = lambda *c: "<tr>" + "".join(f"<td>{x}</td>" for x in c) + "</tr>"
    out = p.clean("<p>x</p><table>" + row("($ in millions, unless otherwise noted)", "2026", "2025") + row("Net interest income", "$950", "851") + row("Client assets ($ in billions, period-end):") + row("Advisory assets", "$1,230", "1,104") + row("Selected Balance Sheet Data (average)") + row("Total loans", "$95,371", "82,330") + "</table>")
    assert "$1,230 billion" in out and "$95,371 million" in out


def test_dollars_per_car_are_not_millions():
    from moneyflow import passages as p
    tag = '<ix:nonFraction unitRef="usd" scale="6" name="x">5</ix:nonFraction>' * 60
    out = p.clean(f"<p>{tag}</p><table><tr><td>Average revenue per car</td><td>2025</td><td>2024</td></tr><tr><td>Grain</td><td>$4,462</td><td>$4,503</td></tr><tr><td>Coal</td><td>2,241</td><td>2,113</td></tr></table>")
    assert "2025: 2,241 | 2024: 2,113" in out


def test_a_wider_row_does_not_overrule_the_part_that_was_asked_about():
    ps = [{"form": "10-K", "body": "Construction & Forestry Operations\n| Net sales | 2026: $13,871 million"}, {"form": "10-K", "body": "Revenues outside the US\n| Construction and forestry | 2026: $1,031 million"}]
    assert llm._own_row("How much did Deere make from construction equipment?", "Deere made $13,871 million from construction equipment in 2026 [1].", ps) is None


def test_two_prices_in_one_answer():
    ps = [{"form": "10-K", "body": "| Fuel purchase cost | Average Price Per Gallon, 2025: $2.34"}, {"form": "10-K", "body": "| Total fuel expense | Average Price Per Gallon, 2025: $2.30"}, {"form": "10-K", "body": "| 2025 | Average Price Per Gallon: $2.30"}]
    assert "$2.30" in llm._usual_price("How much did Delta pay per gallon of fuel?", "Delta paid $2.34 per gallon in 2025 [1]. The average price per gallon was $2.30 [1].", ps)[1]


def test_a_new_holding_company_names_the_one_before_it():
    from moneyflow import sec
    assert sec.named_before("This report establishes Sysco Holdings as the successor issuer to Sysco Corporation pursuant to Rule 12g-3(a) under the Act") == "Sysco Corporation"
    assert sec.named_before("The Company may be harmed if a successor is not found.") is None


def test_staff_count_and_a_row_under_a_part_of_the_report():
    ps = [{"form": "10-K", "body": "As of the end of fiscal year 2026, we had approximately 42,000 employees in 38 countries."}]
    assert "42,000 employees" in llm._count_line("How many people work at NVIDIA?", ps, "NVIDIA CORP")[1]
    assert llm._count_line("How many penguins work at NVIDIA?", ps, "NVIDIA CORP") is None
    ps = [{"form": "10-K", "body": "The table below provides detail by sales category.\n| Medical Devices —:\n| Diabetes Care | 2025: 7,998 million | 2024: 6,805 million"}]
    assert "$7,998 million" in llm._own_row("How much did Abbott make from diabetes care?", "Abbott made $7.6 billion from diabetes care in 2025 [1].", ps)[1]
