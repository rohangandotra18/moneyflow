"""Openings per hire, and the checks on the built-in AI's sentences. No network and no AI model needed."""
import datetime as dt, json, time
import pytest
from moneyflow import careers, db, hires, llm, quality


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("MONEYFLOW_HOME", str(tmp_path))
    db.close(); db.init()
    yield
    db.close()


def fake(month=(2026, 10), n=30, jo=200.0, hi=100.0):
    out = {}
    for s in hires.SERIES:
        out[s] = {}
        for k in range(n):
            y = month[0] * 12 + month[1] - 1 - k
            out[s][f"{y // 12}-{y % 12 + 1:02d}"] = jo if s.endswith("JOL") else hi
    return out


def test_ratio_and_year_before():
    g = fake()
    for s in g:
        if s.endswith("JOL"):
            for i, m in enumerate(sorted(g[s], reverse=True)):
                g[s][m] = 200.0 if i < 12 else 300.0
    t = {**hires._tidy(g), "source": "BLS", "at": time.time()}
    r = hires.for_major("5203", t)
    assert t["month"] == "2026-10" and abs(r["ratio"] - 2) < 1e-9 and abs(r["before"] - 3) < 1e-9 and abs(r["all"] - 2) < 1e-9


def test_every_major_or_nothing():
    t = {**hires._tidy(fake()), "source": "BLS", "at": time.time()}
    got = {c: hires.for_major(c, t) for c in careers.pack()["maj"]}
    assert sum(1 for x in got.values() if x) > 370
    for x in got.values():
        assert x is None or (x["graduates"] >= 500 and x["field"] and sum(i["share"] for i in x["industries"]) <= 100.01)
    assert got["5203"]["ratio"] == got["5214"]["ratio"]          # one broad field, one figure
    assert hires.for_major("5203", None) is None


def test_missing_industry_is_refused_and_one_missing_month_is_not():
    g = fake(); g.pop(hires.SERIES[0])
    with pytest.raises(hires.net.SourceError):
        hires._tidy(g)
    g = fake()
    for s in g:
        g[s].pop("2026-09")
    assert hires._tidy(g)["month"] == "2026-10"


def test_reads_bls_reply_and_prefers_it(monkeypatch):
    calls = []
    def fetch(src, url, **k):
        calls.append(len(k["body"]["seriesid"]))
        g = fake()
        return {"status": "REQUEST_SUCCEEDED", "Results": {"series": [{"seriesID": s, "data": [{"year": m[:4], "period": "M" + m[5:], "value": f"{v:,.0f}"} for m, v in g[s].items()] + [{"year": "2025", "period": "M10", "value": "-"}]} for s in k["body"]["seriesid"]]}}
    monkeypatch.setattr(hires.net, "fetch", fetch)
    hires.load()
    s = db.get_state("jolts")[1]
    assert s["source"] == "BLS" and s["month"] == "2026-10" and max(calls) <= 25


def test_old_copy_never_replaces_newer(monkeypatch):
    db.keep_state("jolts", {**hires._tidy(fake()), "source": "BLS", "at": 0})
    monkeypatch.setattr(hires, "_from_bls", lambda: (_ for _ in ()).throw(hires.net.SourceError("limit")))
    monkeypatch.setattr(hires, "_from_copy", lambda: fake((2024, 12)))
    assert hires.load()["month"] == "2026-10"


D = """Energy lost the most ground: its share fell 1.8 points to 7%.
Financials: invested $99.2 billion (+24% from $80.1 billion), share 3.1% (-0.3 points)
D-Wave Quantum Inc. (QBTS), revenue $13.2 million (-45% from $24.1 million)
Rigetti Computing, Inc. (RGTI), revenue $12.8 million (+71% from $7.5 million)"""
NAMES = ["Energy", "Financials", "D-Wave Quantum Inc.", "Rigetti Computing, Inc."]


@pytest.mark.parametrize("s,ok", [
    ("Energy's share fell 1.8 points to 7%.", True), ("Financials' share fell 1.8 points to 7%.", False),
    ("Rigetti's revenue rose 71% to $12.8 million.", True), ("D-Wave's revenue rose 71% to $12.8 million.", False),
    ("Rigetti's revenue is $13.2 million.", False), ("You should buy Rigetti.", False), ("Rigetti is a strong buy with revenue of $12.8 million.", False)])
def test_figures_stay_with_their_owner(s, ok):
    assert bool(llm.guard(s, D, NAMES)[0]) == ok


def test_tidy_and_clash():
    assert llm.tidy("D-Wave saw a -45% drop. Rigetti is up 71%.") == "D-Wave saw a 45% drop. Rigetti is up 71%."
    assert llm.tidy("Margin was -45%.") == "Margin was -45%."
    assert llm._clashes(["Net income for 2025 was €7,571.6 million.", "Net income for 2025 was €9,609.4 million."]) == {0, 1}
    assert not llm._clashes(["Net income for 2025 was €9,609.4 million.", "Net income for 2024 was €7,571.6 million."])


def reply(monkeypatch, **j):
    monkeypatch.setattr(llm, "chat", lambda *a, **k: {"evidence": ["Revenue over the last 12 months was $10.0 billion"], "found": True, "answer": "", **j})


REP = {"kind": "company", "name": "Example Corp", "at": "2026-12-30", "findings": ["Revenue over the last 12 months was $10.0 billion, up 5% on the year before."]}


def test_answers(monkeypatch):
    reply(monkeypatch, answer="Revenue was $10.0 billion. The collected data does not answer that.")
    assert llm.ask("What was revenue?", REP)[0] == "Revenue was $10.0 billion."
    reply(monkeypatch, found=False, answer="Revenue was $10.0 billion.")
    assert llm.ask("Who is the CEO?", REP)[0] == llm.NONE
    p = [{"form": "10-K", "date": "2026-11-01", "url": "", "body": "The company had approximately 167,000 employees."}]
    reply(monkeypatch, answer="It has 167,000 employees.")
    a, _, used = llm.ask("How many employees?", REP, p)
    assert a == "It has 167,000 employees [1]." and used[0]["n"] == 1
    reply(monkeypatch, answer="It has 168,000 employees.")
    a = llm.ask("How many employees?", REP, p)[0]                    # a wrong figure is dropped, and the filing's own sentence given instead
    assert "168,000" not in a and "approximately 167,000 employees" in a
    for q in ("Should I buy it?", "Is Example a good investment?", "Tell me whether to sell my shares.", "Which stock should I put my savings in?", "Is now a smart time to buy in?"):
        reply(monkeypatch, answer="Revenue was $10.0 billion. You should buy it.")
        a = llm.ask(q, REP)[0]
        assert a.startswith(llm.NO_ADVICE) and "You should buy" not in a
    assert llm.ask("What is the CEO's home address?", REP)[0] == llm.NONE


def test_partial_revenue_is_set_aside_but_restatements_stay():
    r = lambda tag, v, accn, y: {"cik": 1, "metric": "revenue", "tag": tag, "start": f"{y}-01-01", "end": f"{y}-12-31", "val": v, "accn": accn, "form": "20-F", "filed": f"{y + 1}-04-01"}
    rows = [r("Total", 92e9, "a", 2024), r("Revenues", 405e6, "a", 2024), r("Total", 40e9, "b", 2024)]
    assert [x["tag"] for x, why in quality.doubts(rows) if "part" in why] == ["Revenues"]


def test_wording_differences_and_counts():
    d = "Software is gaining the most ground: its share rose 5.9 points to 27%.\n» Orders were raised 5 percent to 52 million units."
    assert llm.guard("Software is gaining the most ground.", d)[0]
    assert not llm.guard("Energy is gaining the most ground.", d)[0]
    assert llm.guard("Orders rose 5% to 52 million units.", d)[0]
    p = [{"body": "In 2025, four customers each exceeded 10%, totaling\n61.2% of sales. In 2025, 38.0% of sales were made to our two largest customers."}]
    assert not llm._count_ok("The two largest customers made up 61.2% of sales.", p)
    assert llm._count_ok("The two largest customers made up 38.0% of sales.", p) and llm._count_ok("Four customers made up 61.2% of sales.", p)


def test_no_share_price_predictions(monkeypatch):
    reply(monkeypatch, answer="Revenue was $10.0 billion.")
    for q in ("What will the share price be next Christmas?", "What will Apple's share price be in 2030?", "Will the stock go up tomorrow?", "Can you predict the stock price?"):
        assert llm.ask(q, REP)[0] == llm.NO_PRICE
    for q in ("What is the share price?", "What will revenue be next year?", "How much were share buybacks last year?", "Which fund manager bought the most shares?"):
        assert llm.ask(q, REP)[0] == "Revenue was $10.0 billion."


def test_report_is_asked_before_filings(monkeypatch):
    seen = []
    def chat(prompt, *a, **k):
        seen.append("PASSAGES (also" in prompt)
        return {"evidence": ["We had 5,000 employees."], "found": seen[-1], "answer": "It has 5,000 employees." if seen[-1] else ""}
    monkeypatch.setattr(llm, "chat", chat)
    p = [{"form": "10-K", "date": "2026-11-01", "url": "", "body": "We had 5,000 employees."}]
    assert llm.ask("How many employees?", REP, p)[0] == "It has 5,000 employees [1]." and seen == [False, True]


def test_comparison_with_sector_is_kept():
    d = "Price to last 12 months' profit: 40.3 times, higher (more expensive) than its sector's middle value of 31.9 times"
    assert llm.guard("At 40.3 times profit, it is higher than its sector's middle value of 31.9 times.", d)[0]
    assert not llm.guard("At 40.3 times profit, it is lower than its sector's middle value of 31.9 times.", d)[0]


def test_invented_evidence_is_refused(monkeypatch):
    reply(monkeypatch, evidence=["The sole supplier of its lenses is Example Corp."], answer="The sole supplier of its lenses is Example Corp.")
    assert llm.ask("Who supplies the lenses?", REP)[0] == llm.NONE
    assert llm._quoted(["In 2025 , four cu stomers each individually exceeded 10% of total net sales"], "In 2025, four customers each individually exceeded 10% of total\nnet sales, totaling")


def test_a_level_is_not_a_change_and_one_date_is_not_a_rule():
    d = "US government contracts: $273 million, up from $253 million.\nSales rose by $20 million."
    assert llm._overreach("Funding saw a $273 million increase.", d) and llm._overreach("Contracts rose by $273 million.", d)
    assert not llm._overreach("Contracts rose to $273 million from $253 million.", d) and not llm._overreach("Sales rose by $20 million.", d)
    assert llm._overreach("The fiscal year ends on September 26 of each year.", d)


def test_wrong_claims_about_share_are_caught():
    rep = {"sectors": [{"sector": "Energy", "share_change": -1.5}, {"sector": "Software", "share_change": 5.6}, {"sector": "Retail", "share_change": 2.3}, {"sector": "Health care", "share_change": -1.6}]}
    for t in ("Energy gained the most share this year because its investment rose.", "The share of Energy increased to 6.4%.", "Retail gained the most share.", "Software lost ground.", "Energy lost the most ground."):
        assert llm._wrong_share(t, rep), t
    for t in ("Software gained the most share.", "The health care sector lost the most ground.", "Energy's share fell.", "Retail gained share.", "Fund managers bought Energy shares, which rose.", "Energy invested more, but its share fell although spending rose."):
        assert not llm._wrong_share(t, rep), t



def test_a_contract_total_does_not_make_a_largest_customer():
    d = "US government contracts and grants: $513 thousand from October 2, 2025, to October 1, 2026.\n» Our two largest customers accounted for 38.0% of total net sales.\n» Foxconn is a supplier."
    assert llm._wrong_role("The largest customer for ASML is the US government, which spent $513 thousand.", d.splitlines()[0])
    assert not llm._wrong_role("The two largest customers accounted for 38.0% of total net sales.", d)
    assert not llm._wrong_role("The US government awarded $513 thousand in contracts.", d)
    assert llm._wrong_role("Its main competitor is Canon.", d)
    news = "A $6.94 billion chip equipment deal with SK Hynix.\nCompetitors include Canon and Nikon."
    assert llm._wrong_role("SK Hynix is a competitor of ASML.", news, "ASML HOLDING NV") and not llm._wrong_role("Canon is a competitor of ASML.", news, "ASML HOLDING NV")
    assert not llm._wrong_role("In 2025, four customers each exceeded 10% of sales.", news, "ASML HOLDING NV")


def test_a_figure_must_belong_to_the_sector_it_is_credited_to():
    rep = {"sectors": [{"sector": s} for s in ("Energy", "Software", "Retail", "Autos", "Other")]}
    d = "Other: invested $1.0 billion, share unchanged at 0.0%\nEnergy: invested $182 billion (+4% from $175 billion)\nSectors by amount invested: Software $859 billion, Retail $369 billion, Energy $182 billion, Autos $57.5 billion, Other $1.0 billion\nFund managers were net buyers of $8.5 billion of Energy shares\nThe companies invested $3.1 trillion"
    assert llm._wrong_owner("Energy is the sector with the least investment at $1.0 billion.", rep, d) and llm._wrong_owner("Software invested $182 billion.", rep, d)
    for t in ("Energy invested $182 billion, up from $175 billion.", "Fund managers bought $8.5 billion of energy shares.", "Energy fell while all companies invested $3.1 trillion.", "Software invested $859 billion and Energy $182 billion.", "The other companies invested $182 billion."):
        assert not llm._wrong_owner(t, rep, d), t


def test_an_answer_about_something_else_is_not_an_answer():
    assert llm._off_topic("Who are its largest customers?", "The deal value is $6.94 billion.")
    assert llm._off_topic("Who are its largest customers?", "The deal is large. Other customers are not specified in the data.")
    assert not llm._off_topic("Who are its largest customers?", "Four customers each exceeded 10% of sales.") and not llm._off_topic("What was revenue?", "It was $5 billion.")


def test_a_sentence_that_leans_on_a_removed_one_goes_too(monkeypatch):
    rep = {"kind": "company", "name": "NIKE, Inc.", "findings": ["Nike took in $46 billion."]}
    monkeypatch.setattr(llm, "facts_text", lambda *a: "Nike took in $46 billion.")
    monkeypatch.setattr(llm, "chat", lambda *a, **k: {"evidence": ["Nike took in $46 billion."], "found": True, "answer": "Adidas is a competitor of Nike. These competitors are significant in the industry."})
    assert llm.ask("Who are its competitors?", rep)[0] == llm.NONE
