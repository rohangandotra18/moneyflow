"""Public posts, insider trades and the sentences of a summary. No network and no AI needed."""
import io, json, zipfile
import pytest
from moneyflow import analysis, config, db, documents, insiders, llm, net, posts, sec, sources, story
from moneyflow.sources import Target


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("MONEYFLOW_HOME", str(tmp_path)); db.close(); db.init()
    yield tmp_path
    db.close()


P = lambda text, who="a", source="Bluesky", **k: {"source": source, "text": text, "who": who, "date": "2026-12-29", "url": "", **k}


@pytest.mark.parametrize("text,word,wrong", [
    ("I need a work visa before March", "Visa", True), ("Visa raised its fees on shops again", "Visa", False),
    ("Playing Delta Green tonight", "Delta", True), ("Delta lost my bag twice", "Delta", False), ("Delta Air Lines lost my bag", "Delta", False), ("of Delta Delta Delta and proud", "Delta", True),
    ("Doug Ford must resign", "Ford", True), ("My Ford Bronco was recalled", "Ford", False),
    ("Russia is a nuclear power", "nuclear power", True), ("A nuclear power plant opened", "nuclear power", False)])
def test_shared_names(text, word, wrong):
    assert posts.wrong_sense(text, word) == wrong


def test_clean_drops_noise():
    keep = P("The Target near me finally fixed its checkout lines and it is great")
    got = posts.clean([keep, dict(keep, who="b"), P("They target the poor and it is a shame for all of us"), P("Back in stock at Target, usually gone within the hour"),
                       P("#target #a #b #c #d #e #f #g is on now"), P("Target megjelent a boltokban egy új termék és mindenki örül neki")], ["Target"])
    assert [g["text"] for g in got] == [keep["text"]]
    many = [P(f"Target is on my list for item number {w} and it is fine", who="same") for w in ("one", "red", "blue", "green")]
    assert len(posts.clean(many, ["Target"])) == 2                 # one person cannot fill the sample
    assert all("who" not in g for g in posts.clean(many, ["Target"]))       # who posted is never kept


def test_names_that_are_ordinary_words_use_the_stock_tag():
    n = lambda name, t: posts._names(Target("company", name, ticker=t))
    assert n("AES CORP", "AES") == ["$AES"] and n("NIKE, Inc.", "NKE") == ["Nike"] and n("GENERAL MOTORS CO", "GM") == ["General Motors"]


def test_companies_are_searched_by_the_names_people_use():
    n = lambda name, t: posts._names(Target("company", name, ticker=t))
    assert n("Alphabet Inc.", "GOOGL") == ["Google"] and n("COSTCO WHOLESALE CORP /NEW", "COST") == ["Costco"] and n("Spotify Technology S.A.", "SPOT") == ["Spotify"]
    assert n("JD.com, Inc.", "JD") == ["JD.com"] and n("TotalEnergies SE", "TTE") == ["TotalEnergies"] and n("Vodafone Group Public Ltd Co", "VOD") == ["Vodafone"]
    d = lambda name, t: posts.describe(Target("company", name, ticker=t))
    assert d("Alphabet Inc.", "GOOGL").startswith("Google, the company (Alphabet Inc.") and d("HP INC", "HPQ").startswith("Hp, the")


def test_offers_and_adverts_are_not_opinions():
    made = lambda t: posts.clean([{"source": "Bluesky", "text": t, "who": t, "date": "2026-12-30"}], ["Nike"])
    assert not made("Free $100 Nike Gift Card offer is live! Do not wait, claim yours here while supplies last")
    assert not made("Get into the holiday spirit with the latest Nike Christmas Lookbook, perfect for gifting")
    assert made("I have been really digging these Nike shoes. They make the feet happy.")


def test_picture_says_when_there_is_too_little():
    ps = [P(str(i)) for i in range(30)]
    few = posts.picture(ps, ["positive"] * 5 + ["other"] * 25)
    assert "share" not in few and few["tone"].startswith("too few") and few["about"] == 5
    mixed = posts.picture(ps, ["positive"] * 13 + ["negative"] * 11 + ["neutral"] * 6)
    assert mixed["tone"] == "mixed" and mixed["low"] < 50 < mixed["high"]
    assert posts.picture(ps, ["negative"] * 24 + ["positive"] * 2 + ["advert"] * 4)["tone"] == "mostly negative"


def test_pick_shares_the_sample_between_sites():
    got = posts.pick([P(str(i)) for i in range(500)] + [P(str(i), source="Mastodon") for i in range(4)] + [P(str(i), source="Hacker News") for i in range(300)], 48)
    n = {s: sum(g["source"] == s for g in got) for s in ("Bluesky", "Mastodon", "Hacker News")}
    assert n == {"Bluesky": 22, "Mastodon": 4, "Hacker News": 22}


def test_x_is_an_extra_that_is_off_by_default(home, monkeypatch):
    calls = []
    def fetch(source, url, **k):
        calls.append((url, k)); return {"data": [{"id": "1", "text": "hello there"}]}
    monkeypatch.setattr(net, "fetch", fetch)
    assert posts.x_posts("Nike") == [] and not calls
    config.save({"x_key": "sekret", "x_posts": 5000}); posts.x_posts("Nike")
    assert calls[0][0].startswith("https://api.x.com/") and "max_results=100" in calls[0][0] and "sekret" not in calls[0][0] and calls[0][1]["bearer"] == "sekret"


def test_nothing_needs_a_paid_or_metered_service(home):
    import pathlib
    src = "".join(p.read_text() for p in pathlib.Path(posts.__file__).parent.glob("*.py"))
    assert not any(h in src for h in ("openalex", "api.openai.com", "api.anthropic.com", "googleapis.com"))
    assert [k for k in config.load() if k.endswith("_key")] == ["x_key", "bls_key"] and not config.load()["x_key"] and not config.load()["bls_key"]      # both optional, both empty


def test_pay_is_collected_a_little_each_day_and_kept(home, monkeypatch):
    from moneyflow import careers
    asked = []
    def fetch(source, url, body=None, **k):
        asked.append(body); return {"status": "REQUEST_SUCCEEDED", "Results": {"series": [{"seriesID": i, "data": [{"value": "50000", "year": "2025"}]} for i in body["seriesid"]]}}
    monkeypatch.setattr(net, "fetch", fetch)
    assert careers.fill(most=3) == 75 and len(asked) == 3 and all(len(b["seriesid"]) == 25 and "registrationkey" not in b for b in asked)
    assert careers.fill(most=3) == 0 and len(asked) == 3                     # the day's share is spent, even after a restart
    db.keep_state("bls_fill", {"day": "2020-01-01", "n": 3})
    careers.fill(most=1); assert not set(asked[3]["seriesid"]) & {i for b in asked[:3] for i in b["seriesid"]}       # carries on where it stopped
    n = len(asked); first = asked[0]["seriesid"][0][-8:-2]
    assert careers.pay([first[:2] + "-" + first[2:]])[first[:2] + "-" + first[2:]]["pay"] == 50000 and len(asked) <= n + 1


def test_no_linkedin_or_other_closed_site_is_ever_read():
    src = "".join(open(m.__file__).read() for m in (posts, sources, net))
    assert not any(h in src for h in ("https://www.linkedin.com", "https://x.com/search", "stocktwits.com", "reddit.com"))


def test_saved_posts(home, monkeypatch):
    monkeypatch.setattr(llm, "can_embed", lambda: False)
    monkeypatch.setattr(analysis, "resolve", lambda t, *a: Target("company", "NIKE, Inc.", cik=9, ticker="NKE"))
    d = documents.add("p.txt", b"Nike shoes fell apart in a week.\n\nReally happy with my new trainers today.\n\nshort one", "NKE", posts=True)
    assert d["kind"] == "posts" and d["note"].startswith("2 posts")
    assert [p["text"] for p in posts.saved("company:9")] == ["Nike shoes fell apart in a week.", "Really happy with my new trainers today."]
    assert len(posts.clean(posts.saved("company:9"), ["Nike"])) == 2       # saved posts count even without the name in them
    assert documents.search("company:9", "shoes") == []                    # opinions are never used as facts in answers
    c = documents.add("s.csv", b"Date,ShareCommentary\n2026-12-01,Great quarter for the whole team here\n", "", posts=True)
    assert "the market" in c["note"] and len(posts.saved("")) == 1
    with pytest.raises(documents.Unreadable):
        documents.add("bad.csv", b"a,b\n1,2\n", "", posts=True)


def test_a_post_counts_when_both_questions_lean_the_same_way(monkeypatch):
    def fake(claim, a, b=None):
        it = iter([({"claim": claim, "view": ""}, dict(zip(("good", "bad", "none"), a)))] + ([({"reaction": ""}, dict(zip(("glad", "upset", "neither"), b)))] if b else []))
        monkeypatch.setattr(llm, "_sure", lambda *x: next(it))
        return llm.tones([{"text": "Just picked up new Nike shoes, can't wait"}], "Nike")[0]
    assert fake("pleased with its shoes", (.9, 0, .1), (.4, 0, .6)) == "positive"       # mild praise counts too
    assert fake("shoes fell apart", (0, .8, .2), (0, .9, .1)) == "negative"
    assert fake("shoes fell apart", (0, .6, .4), (0, .2, .8)) == "neutral"
    assert fake("nothing", (0, .9, .1)) == "neutral"                # it says itself that the post is not about Nike
    assert fake("moved office", (0, .01, .99)) == "neutral"         # plainly no opinion, so the second question is not asked


def test_upbeat_adverts_and_launch_news_are_not_praise(monkeypatch):
    def sure(kind):
        def f(prompt, schema, field, options, n):
            return {"view": ({"claim": "praised"}, {"good": 1, "bad": 0, "none": 0}), "reaction": ({}, {"glad": 1, "upset": 0, "neither": 0}),
                    "kind": ({}, {k: float(k == kind) for k in options})}[field]
        return f
    monkeypatch.setattr(llm, "_sure", sure("advert"))
    assert llm._lean("7 best kettles for small kitchens, Acme on top", "Acme") == "neutral"
    assert llm._lean("I love this Acme kettle", "Acme") == "positive"                   # a person speaking is not asked about
    monkeypatch.setattr(llm, "_sure", sure("good news"))
    assert llm._lean("Acme came first in the reliability survey", "Acme") == "positive"


def test_people_and_peppers_are_not_companies():
    for t, w in (("Steve Marriott sang on a great song", "Marriott"), ("I love seeing Trixie Mattel learning things", "Mattel"), ("Derek Lowe's pieces are of high quality", "Lowe's"),
                 ("Chipotle bacon cooks crisp with smoky heat", "Chipotle"), ("bought a chipotle and honey sausage roll", "Chipotle")):
        assert posts.wrong_sense(t, w), t
    for t, w in (("Think I met a Gen Z at Chipotle today", "Chipotle"), ("Chipotle sounds like a great choice", "Chipotle"), ("Biggie was not a Chipotle guy", "Chipotle"), ("Chipotle and General Mills too", "Chipotle"), ("Lowe's staff talk to you like people", "Lowe's"), ("Staying at a Marriott next week", "Marriott")):
        assert not posts.wrong_sense(t, w), t


def test_who_speaks_for_themselves():
    for t in ("I love it", "i use it daily", "I’ve had mine for years", "Just picked up some Acme shoes", "Thank you Acme"):
        assert llm.VOICE.search(t), t
    for t in ("Our new range is here", "Tell us what you think", "Acme AI wins", "World War I. Acme", "Some time ago", "Acme I.T. team"):
        assert not llm.VOICE.search(t), t


def test_one_answer_cut_short_does_not_stop_the_reading(monkeypatch):
    def lean(text, subject):
        if "bad" in text:
            raise ValueError("cut short")
        return "positive"
    monkeypatch.setattr(llm, "_lean", lean)
    assert llm.tones([{"text": "fine"}, {"text": "bad"}, {"text": "fine"}], "Acme") == ["positive", "neutral", "positive"]


def test_how_sure_the_ai_is_is_read_from_its_answer(monkeypatch):
    tok = lambda t, **k: {"token": t, "top_logprobs": [{"token": a, "logprob": llm.math.log(v)} for a, v in k.items()]}
    out = {"choices": [{"message": {"content": '{"view": "good"}'}, "logprobs": {"content": [tok('{"'), tok("view"), tok('": "'), tok("good", good=.6, bad=.1, none=.1, The=.2), tok('"}')]}}]}
    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(llm.writer, "post", lambda *a, **k: out)
    said, p = llm._sure("", {}, "view", ["good", "bad", "none"], 9)
    assert said["view"] == "good" and round(p["good"], 2) == .75 and round(sum(p.values()), 6) == 1


def test_posts_about_the_economy_need_quoted_words(monkeypatch):
    def fake(*answers, see="bad"):
        it = iter([view(see), *answers]); monkeypatch.setattr(llm, "chat", lambda *a, **k: next(it))
        return llm.tones([{"text": "Nike moved its office. Prices are awful."}], "the US economy", market=True)[0]
    bad, none = ({"refers_to": "Nike", "about": "yes", "says": "", "tone": t} for t in ("bad", "none"))
    worse = lambda q: {"quote": q, "target": "Nike", "effect": "worse"}
    look = lambda w, same: {"words": w, "aimed_at": "Nike" if same else "Adidas", "same": same}
    view = lambda v: {"topic": "prices", "claim": "expensive", "view": v}
    assert fake(bad, worse("Prices are awful")) == "negative"                    # all three agree
    assert fake(see="none") == "neutral"                    # no claim about Nike itself: one question settles it
    assert fake(bad, worse("I hate them")) == "neutral"                          # not in the post
    assert fake(bad, {"quote": "", "target": "", "effect": "same"}) == "neutral"        # only the first sees an opinion
    assert fake(none, worse("Prices are awful"), look("Prices are awful", True)) == "negative"
    assert fake(none, worse("Prices are awful"), look("I hate them", True)) == "neutral"
    assert fake(none, worse("Prices are awful"), look("Prices are awful", False)) == "neutral"
    assert fake(bad, {"quote": "Prices are awful", "target": "Nike", "effect": "better"}) == "neutral"       # they disagree
    assert llm.tones([], "Nike") == []


# ---------- insider trades ----------
def _zip():
    b = io.BytesIO(); z = zipfile.ZipFile(b, "w"); T = lambda *r: "\n".join("\t".join(x) for x in r)
    z.writestr("SUBMISSION.tsv", T(("ACCESSION_NUMBER", "DOCUMENT_TYPE", "ISSUERTRADINGSYMBOL", "AFF10B5ONE"), ("1", "4", "NKE", "0"), ("2", "4", "NKE", "1"), ("3", "4", "NKE", "0"), ("4", "4/A", "NKE", "0"), ("5", "4", "NKE", "0")))
    z.writestr("REPORTINGOWNER.tsv", T(("ACCESSION_NUMBER", "RPTOWNERNAME", "RPTOWNER_RELATIONSHIP", "RPTOWNER_TITLE"), ("1", "A", "Director", ""), ("2", "B", "Officer", "CFO"), ("3", "Fund", "TenPercentOwner", ""), ("4", "A", "Director", ""), ("5", "A2", "Director", "")))
    h = ("ACCESSION_NUMBER", "TRANS_CODE", "TRANS_DATE", "TRANS_SHARES", "TRANS_PRICEPERSHARE", "SHRS_OWND_FOLWNG_TRANS")
    z.writestr("NONDERIV_TRANS.tsv", T(h, ("1", "P", "d", "100", "40", "500"), ("1", "M", "d", "900", "40", "500"), ("2", "S", "d", "10", "40", "5"), ("3", "S", "d", "9999", "40", "5"), ("4", "P", "d", "100", "40", "1"),
                                       ("5", "P", "d", "100", "40", "500"), ("1", "P", "e", "100", "4000", "500")))
    z.close(); b.seek(0); return b


def test_insiders_count_only_real_market_trades():
    d = insiders.read(_zip(), {"NKE": 38.0})["NKE"]
    assert d["bought"] == 4000 and d["sold"] == 400 and d["planned"] == 400       # no pay, big holders, corrections, repeats or wrong currency


# ---------- sentences ----------
def test_names_read_well():
    N = story.nice
    assert [N("AMAZON COM INC", "AMZN"), N("AT&T INC.", "T"), N("BANK OF AMERICA CORP /DE/", "BAC"), N("Enterprise Products Partners L.P.", "EPD"), N("Novo Nordisk A/S", "NVO"), N("Meta Platforms, Inc.", "META")] == ["Amazon", "AT&T", "Bank of America", "Enterprise Products Partners", "Novo Nordisk", "Meta Platforms"]


SECT = lambda n, now, old, sh, ch: {"sector": n, "companies": 5, "invest": now, "invest_before": old, "share": sh, "share_change": ch, "flows": {}}
REP = {"kind": "market", "companies": 20, "sectors": [SECT("Software & internet", 9e11, 5e11, 60, 5), SECT("Energy", 3e11, 2.9e11, 20, -4)], "movers": [], "channels": [],
       "funds": {"before": "2026-06-30", "period": "2026-09-30", "sectors": [{"sector": "Energy", "net": 5e9, "held": 1}, {"sector": "Autos", "net": -2e9, "held": 1}]}}


def test_every_sentence_stands_alone():
    t = [x for x, _ in story.market(REP)]
    assert not any(x.split()[0] in ("It", "Its", "They", "Their", "This", "These") and "app" not in x for x in t)
    share = next(x for x in t if "Of all the investment" in x)
    assert "companies in this report" in share and "market" not in share          # never a share of "the market"
    assert "still invested more than the year before" in next(x for x in t if "energy" in x and "fell the most" in x)       # a falling share is not a falling amount
    assert any("fund managers together sold $2.0 billion more of autos shares than they bought" in x for x in t)


def test_choice_is_fair_and_word_for_word(monkeypatch):
    lines = [("a up", 1), ("b", 0), ("c up", 1), ("d", 0), ("e up", 1), ("f down", -1)]
    assert story.choose(lines, [4, 2, 2, 99, 1, 3]) == ["a up", "e up", "c up", "b", "f down"]
    monkeypatch.setattr(llm, "chat", lambda *a, **k: {"facts": [3, 1, 2, 4]})
    s, t = llm.explain(REP), [x for x, _ in story.market(REP)]
    left = s
    for x in t:
        left = left.replace(x, "")
    assert s.startswith(t[0]) and not left.strip()                # nothing in the summary was written by the AI


def test_new_sectors_and_old_databases(home):
    assert [sec.sector_of(x) for x in (6021, 6331, 6211, 6798, 5812, 1040, 1531, 2080, 4210, 6324)] == ["Banks & lenders", "Insurance", "Investment firms", "Real estate", "Travel, dining & leisure", "Mining & metals", "Construction & homebuilding", "Food, drink & tobacco", "Transport", "Health care"]
    assert {s for *_, s in sec.SECTORS} == set(sources.SECTOR_INFO)
    db.run("INSERT INTO company(cik,ticker,name,sic,sector) VALUES(1,'B','Bank',6021,'Financials')"); db.keep_state("sector_rules", 1); db.init()
    assert db.one("SELECT sector FROM company WHERE cik=1")["sector"] == "Banks & lenders"
    assert all(v in sources.SECTOR_INFO for v in analysis.ALIAS.values())


def test_auctions_are_counted_back_from_the_newest_one(monkeypatch):
    last = sources.ago(60); import datetime as dt
    day = lambda n: (dt.date.fromisoformat(last) - dt.timedelta(days=n)).isoformat()
    monkeypatch.setattr(net, "fetch", lambda *a, **k: {"data": [{"auction_date": day(n), "security_type": "Bill", "total_accepted": "100"} for n in range(0, 182, 7)]})
    r = sources.treasury_borrowing()[0]
    assert r["value"] == r["prev"] == 1300 and last in r["period"]       # a late list must not look like a collapse


def test_ranges_with_a_poor_record_are_widened():
    from moneyflow import forecast as f
    b = [(-.1, .1)] * f.H
    assert f.stretch(b, [(0, .05)] * 12) == 1 and f.stretch(b, [(0, .5)] * 5) == 1       # a good record, or too few results to judge
    assert round(f.stretch(b, [(0, .25)] * 9 + [(0, -.05)] * 3), 2) == 2.5 and f.stretch(b, [(0, 9)] * 12) == 4
    assert "80%" not in story._range_note({"year_widened": 2, "year_coverage": .2}) and "wide" in story._range_note({"year_widened": 2})
    assert story._range_note({"coverage": .2}) == "" and "83%" in story._range_note({"year_coverage": .83})       # a quarter's record is never quoted for a year


def test_dates_and_crude_posts():
    assert story.days("2025-10-02 to 2026-10-01") == "October 2, 2025 to October 1, 2026" and story.quarter("2026 Q3") == "the third quarter of 2026"
    got = posts.picture([P("This is shit"), P("This is great")], ["negative", "positive"])
    assert got["negative"] == 1 and got["examples"]["negative"] == [] and len(got["examples"]["positive"]) == 1       # counted, not shown


def test_a_post_must_use_one_of_the_names_in_the_right_sense():
    m = posts.MARKET[0]
    assert posts.clean([P("Cupid shares crash 26% despite strong profits and more of it stock market today")], m) == []
    assert len(posts.clean([P("I am worried about the US economy and my job this year")], m)) == 1


def test_private_life_gossip_is_not_quoted():
    assert posts.CRUDE.search("The chief executive's affair with a supplier") and posts.CRUDE.search("CEO’s affair")
    assert not posts.CRUDE.search("The Department of Consumer Affairs fined the bank")


def test_a_second_batch_is_read_only_when_it_could_help(home, monkeypatch):
    many = [P(f"post {i}") for i in range(200)]
    monkeypatch.setattr(llm, "available", lambda: True); monkeypatch.setattr(posts, "collect", lambda *a: (many, []))
    def run(share):
        monkeypatch.setattr(llm, "tones", lambda ps, *a, **k: ["negative" if i < share else "neutral" for i in range(len(ps))])
        return posts.mood(["x"], "x", "x")
    assert run(12)["read"] == 96 and "share" in run(12) and run(3)["read"] == 48 and run(25)["read"] == 48


def test_measured_mood_lines_and_a_dead_source(monkeypatch):
    import datetime as dt
    from moneyflow import net, sources, story
    s = {"news": {"date": "2026-12-27", "now": .15, "above": 71.2, "since": "1980"}, "consumers": {"date": "2026-12-01", "now": 56.4, "month": 51.5, "year": 56.0}}
    a, b = story.tone_lines(s)
    assert "56.4 in December 2026, up from 51.5" in a[0] and "little changed from 56.0" in a[0] and a[1] == 1 and "71% of days since 1980" in b[0]
    assert story.tone_lines(None) == [] and len(story.tone_lines({"news": s["news"]})) == 1
    m = dt.date.today().replace(day=1)
    def fetch(src, url, **k):
        if "frbsf" in url:
            raise net.SourceError("down")
        return "x,,,INDEX OF CONSUMER SENTIMENT\n" + "\n".join(f"{(m - dt.timedelta(days=30 * i)):%B,%Y},,,{50 + i}.5,," for i in range(7, -1, -1))
    monkeypatch.setattr(net, "fetch", fetch); monkeypatch.setattr(net, "_note", lambda *a: None)
    got = sources.sentiment()
    assert list(got) == ["consumers"] and got["consumers"]["now"] == 50.5
