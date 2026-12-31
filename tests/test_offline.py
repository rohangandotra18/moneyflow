"""Tests that need no internet."""
import datetime as dt, json, sqlite3, time
import pytest
from moneyflow import analysis as an, config, db, engine, export, forecast as fc, improve, llm, net, sec, server, sources


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("MONEYFLOW_HOME", str(tmp_path))
    monkeypatch.setattr(net, "GAP", {}); monkeypatch.setattr(net, "_last", {}); monkeypatch.setattr(net.time, "sleep", lambda s: None)
    db.close(); db.init()
    yield tmp_path
    db.close()


class Resp:
    def __init__(s, code=200, body=b"{}", headers=None): s.status_code, s.body, s.headers = code, body, headers or {}
    def __enter__(s): return s
    def __exit__(s, *a): pass
    def iter_content(s, n): yield s.body


def web(monkeypatch, fn):
    calls = []
    def req(self, method, url, **k):
        calls.append((url, k)); r = fn(len(calls), url)
        if isinstance(r, Exception): raise r
        return r
    monkeypatch.setattr(net.requests.Session, "request", req)
    return calls


def facts(cik=1, tag="Revenues", metric="revenue", n=40, start=100.0, g=.02, fy_only_q4=True):
    """Quarters filed the way companies do: Q1-Q3 directly, Q4 only inside the annual total."""
    rows, d, vals = [], dt.date(2015, 1, 1), []
    for i in range(n):
        y, q = 2015 + i // 4, i % 4
        s, e = dt.date(y, 1 + 3 * q, 1), (dt.date(y + (q == 3), (4 + 3 * q - 1) % 12 + 1, 1) - dt.timedelta(days=1))
        v = start * (1 + g) ** i; vals.append((e.isoformat(), v))
        filed = (e + dt.timedelta(days=35)).isoformat()
        if q < 3: rows.append((cik, metric, s.isoformat(), e.isoformat(), v, filed, tag, f"a{i}", "10-Q"))
        else: rows.append((cik, metric, dt.date(y, 1, 1).isoformat(), e.isoformat(), sum(x for _, x in vals[-4:]), filed, tag, f"a{i}", "10-K"))
    db.many("INSERT OR REPLACE INTO fact(cik,metric,start,end,val,filed,tag,accn,form) VALUES(?,?,?,?,?,?,?,?,?)", rows)
    return vals


def test_fourth_quarter_is_derived():
    vals = facts()
    q = sec.quarters(sec.fact_rows(1, "revenue"), "revenue")
    assert [e for e, *_ in q] == [e for e, _ in vals]
    assert all(abs(a[1] - b[1]) < 1e-6 for a, b in zip(q, vals))


def test_year_to_date_cash_flow_is_split():
    db.many("INSERT INTO fact(cik,metric,start,end,val,filed,tag,accn,form) VALUES(1,'capex','2024-01-01',?,?,'2024-12-01','PaymentsToAcquirePropertyPlantAndEquipment',?,'10-Q')", [("2024-03-31", 10, "a"), ("2024-06-30", 25, "b"), ("2024-09-30", 45, "c")])
    assert [v for _, v, _ in sec.quarters(sec.fact_rows(1, "capex"), "capex")] == [10, 15, 20]


def test_past_view_never_sees_later_filings():
    facts()
    rows = sec.fact_rows(1, "revenue")
    for asof in ("2018-01-15", "2020-06-01"):
        assert max(e for e, *_ in sec.quarters(rows, "revenue", asof)) < asof


def test_different_definitions_are_not_mixed():
    facts(tag="Revenues", n=40)
    facts(tag="SalesRevenueNet", n=44, start=80)      # newer but 20% smaller
    q = sec.quarters(sec.fact_rows(1, "revenue"), "revenue")
    assert abs(q[0][1] - 80) < 1e-6 or abs(q[0][1] - 100) < 1e-6
    ratio = [b[1] / a[1] for a, b in zip(q, q[1:])]
    assert max(ratio) < 1.05 and min(ratio) > .95


def test_twelve_month_total():
    vals = facts(n=38)
    end = vals[-1][0]
    # year-to-date rows are needed mid-year
    db.run("INSERT INTO fact(cik,metric,start,end,val,filed,tag,accn,form) VALUES(1,'revenue','2024-01-01',?,?,'2024-08-01','Revenues','y','10-Q')", end, sum(v for _, v in vals[-2:]))
    db.run("INSERT INTO fact(cik,metric,start,end,val,filed,tag,accn,form) VALUES(1,'revenue','2023-01-01','2023-06-30',?,'2023-08-01','Revenues','z','10-Q')", sum(v for _, v in vals[-6:-4]))
    assert abs(an.ttm(sec.fact_rows(1, "revenue"), "revenue", end) - sum(v for _, v in vals[-4:])) < 1e-6


def test_blend_only_used_when_it_beats_plain():
    facts(g=.03)
    f = fc.company_forecast(1, "revenue")
    assert f["use"] == "blend" and f["error"] < f["plain_error"]
    assert all(p["low"] <= p["base"] <= p["high"] for p in f["quarters"] + f["years"])


def test_forecasts_are_permanent_and_scored():
    facts(n=36)
    f = fc.company_forecast(1, "revenue")
    assert fc.record(1, f, 0) == 8 and fc.record(1, f, 0) == 0
    for sql in ("UPDATE forecast SET base=1", "DELETE FROM forecast"):
        with pytest.raises(sqlite3.DatabaseError): db.run(sql)
    facts(n=40)
    assert fc.score_due() == 4
    assert db.one("SELECT avg(rel_error) e FROM score")["e"] < .1


def test_damaged_database_is_restored(home):
    db.run("INSERT INTO company(cik,ticker,name,sic,sector,updated) VALUES(7,'T','Test',1,'Other',0)")
    db.backup(); db.close()
    for x in home.glob("moneyflow.db*"): x.write_bytes(b"garbage" * 1000)
    assert db.init() == "restored"
    assert db.one("SELECT name FROM company WHERE cik=7")["name"] == "Test"
    assert list(home.glob("damaged-*"))          # the damaged file is kept


def test_damaged_without_backup_starts_clean(home):
    db.close(); (home / "moneyflow.db").write_bytes(b"x" * 5000)
    assert db.init() == "rebuilt"


def test_stale_copy_used_when_source_is_down(monkeypatch):
    calls = web(monkeypatch, lambda n, u: Resp(body=b'{"v":1}') if n == 1 else net.requests.ConnectionError("down"))
    assert net.fetch("X", "https://x.test/a", ttl=0) == {"v": 1}
    assert net.fetch("X", "https://x.test/a", ttl=0) == {"v": 1}
    assert db.one("SELECT streak FROM health WHERE source='X'")["streak"] == 1


def test_failing_source_is_paused_then_recovers(monkeypatch):
    calls = web(monkeypatch, lambda n, u: Resp(500))
    for i in range(6):
        with pytest.raises(net.SourceError): net.fetch("Y", f"https://y.test/{i}", tries=1)
    assert len(calls) == 4                        # paused: no more requests are sent
    db.run("UPDATE health SET paused_until=0")
    web(monkeypatch, lambda n, u: Resp(body=b"{}"))
    net.fetch("Y", "https://y.test/z")
    assert db.one("SELECT streak s FROM health WHERE source='Y'")["s"] == 0


def test_email_goes_only_to_the_sec(monkeypatch):
    config.save({"contact_email": "me@example.com"})
    calls = web(monkeypatch, lambda n, u: Resp())
    for h in ("data.sec.gov", "api.usaspending.gov", "evilsec.gov.test", "notsec.gov"): net.fetch(h, f"https://{h}/a")
    sent = [u for u, k in calls if "me@example.com" in k["headers"]["User-Agent"]]
    assert sent == ["https://data.sec.gov/a"]


def gaap(names, n0=0, n1=44):
    vals = [(f"{2015 + i // 4}-{['01-01', '04-01', '07-01', '10-01'][i % 4]}", f"{2015 + i // 4}-{['03-31', '06-30', '09-30', '12-31'][i % 4]}", 1e6 + i * 1e4) for i in range(44)]
    row = lambda a, b: [{"start": s, "end": e, "val": v, "filed": e, "accn": "x", "form": "10-Q"} for s, e, v in vals[a:b]]
    return {"facts": {"us-gaap": {t: {"units": {"USD": row(a, b) if f == 1 else [{**r, "val": r["val"] * f} for r in row(a, b)]}} for t, (a, b, f) in names.items()}}}


def test_renamed_label_is_repaired_and_can_be_undone():
    raw = gaap({"Revenues": (0, 36, 1), "RevenueFromSellingThings": (30, 44, 1), "RevenueDecoy": (30, 44, 1.1), "NetIncomeLoss": (0, 44, .1)})
    assert improve.repair_tags(1, raw) == [("revenue", "RevenueFromSellingThings")]
    assert "RevenueFromSellingThings" in sec.tag_map()["revenue"]
    assert db.undo(db.one("SELECT max(id) i FROM change_log")["i"])
    assert "RevenueFromSellingThings" not in sec.tag_map()["revenue"]


def test_wrong_label_is_rejected():
    raw = gaap({"Revenues": (0, 36, 1), "RevenueDecoy": (30, 44, 1.1), "CostOfSomething": (30, 44, 1), "NetIncomeLoss": (0, 44, .1)})
    assert improve.repair_tags(1, raw) == []


def _setup_versions():
    db.set_state("forecast_weights", {"v": "good"}, "first", {}); db.set_state("forecast_weights", {"v": "planted bad"}, "second", {})
    for v, err in ((1, .05), (2, .4)):
        rows = [("2020", c, "revenue", "2021-03-31", h, "blend", 0, 1, 2, v, json.dumps({"accn": "a"})) for c in range(10) for h in range(1, 6)]
        db.many("INSERT INTO forecast(made,cik,metric,period_end,h,method,low,base,high,model_version,inputs) VALUES(?,?,?,?,?,?,?,?,?,?,?)", rows)
        db.run("INSERT INTO score SELECT id,1,?,1,'x' FROM forecast WHERE model_version=?", err, v)


def test_bad_change_is_rolled_back_on_real_results():
    _setup_versions()
    assert improve.check_live() == 2
    assert db.get_state("forecast_weights") == (1, {"v": "good"})
    assert db.one("SELECT 1 FROM change_log WHERE kind='rollback'")


def test_weights_are_not_changed_without_a_gain(monkeypatch):
    for c in range(1, 6):
        facts(cik=c, g=.01 * c); db.run("INSERT INTO company(cik,ticker,name,sic,sector,updated) VALUES(?,?,?,1,'Other',0)", c, f"T{c}", f"C{c}")
    monkeypatch.setattr(improve, "known_companies", lambda: [dict(cik=c, sector="Other") for c in range(1, 6)])
    monkeypatch.setattr(fc, "learn_weights", lambda s: {m: float(m == fc.PLAIN) for m in fc.METHODS})      # planted: always the worst method
    db.set_state("forecast_weights", {m: {"all": {k: float(k == "yearly_growth") for k in fc.METHODS}} for m in fc.METRICS}, "start", {})
    assert improve.tune_weights() is None


def test_interrupted_job_resumes(monkeypatch):
    ran = []
    s = engine._stepper("j")
    s("a", lambda: ran.append("a"))
    s2 = engine._stepper("j")                     # as after a restart
    s2("a", lambda: ran.append("a again")); s2("b", lambda: ran.append("b"))
    assert ran == ["a", "b"]


def test_invented_figures_are_removed():
    d = "Revenue, last 12 months: $5.2 billion (+10% from $4.7 billion)\nHiring: 40 jobs (-20% from before)"
    g = lambda t: llm.guard(t, d)[0]
    assert g("Revenue was $5.2 billion.") and g("Revenue rose to $5.2 billion.")
    for bad in ("Revenue was $6.1 billion.", "Revenue was $5.2 million.", "Revenue fell to $5.2 billion.", "Revenue tripled.", "Hiring increased to 40 jobs.", "Revenue increased."):
        assert not g(bad), bad


def test_form_d_amount():
    x = '<?xml version="1.0"?><edgarSubmission><offeringData><offeringSalesAmounts><totalOfferingAmount>9000000</totalOfferingAmount><totalAmountSold>2500000</totalAmountSold></offeringSalesAmounts></offeringData></edgarSubmission>'
    assert sources.form_d_amount(x) == 2500000
    assert sources.form_d_amount(x.replace("2500000", "Indefinite")) is None


def test_csv_cannot_run_formulas():
    rep = {"name": "x", "at": "2026-01-01", "findings": [], "readings": [dict(label="L", kind="signal", value=1, prev=None, unit="u", period="p", url="", items=[{"name": '=HYPERLINK("http://bad")'}])]}
    assert "'=HYPERLINK" in export.to_csv(rep).decode("utf-8-sig")
    assert export.to_pdf({**rep, "name": "Zoë “quoted” 电池"})[:4] == b"%PDF"


def test_server_refuses_strangers():
    import requests
    s, url = server.serve(); base = url.split("/?")[0]
    try:
        assert requests.get(base + "/api/overview").status_code == 403
        w = requests.Session(); assert w.get(url).status_code == 200
        assert w.get(base + "/api/overview").status_code == 200
        assert w.get(base + "/api/overview", headers={"Host": "evil.test"}).status_code == 403
        assert w.post(base + "/api/stop", json={}, headers={"Origin": "http://evil.test"}).status_code == 403
        assert w.get(base + "/api/report?key=_job").status_code == 404
        assert w.get(base + "/../config.py").status_code == 404
    finally: s.shutdown()


def test_backups_do_not_pile_up(home):
    for _ in range(5): db.backup()
    assert len(db.backups()) == 3


def test_profit_estimate_cannot_exceed_sales():
    facts(g=.05)
    facts(tag="OperatingIncomeLoss", metric="operating_income", start=10, g=.09)      # margin rising fast
    f = an.forecasts(1, "Other", ["revenue", "operating_income"])
    for a, b in zip(f["operating_income"]["quarters"] + f["operating_income"]["years"], f["revenue"]["quarters"] + f["revenue"]["years"]):
        assert a["low"] <= a["base"] <= a["high"] <= b["high"] * 1.05


def test_server_start_does_not_look_up_network_names(monkeypatch):
    import socket
    from moneyflow import server
    def no(*a):
        raise AssertionError("looked up a network name")
    monkeypatch.setattr(socket, "getfqdn", no)
    monkeypatch.setattr(socket, "gethostbyaddr", no)
    srv, url = server.serve(0)
    assert url.startswith("http://127.0.0.1:")
    srv.shutdown()


# ---------- added in 0.2 ----------
from moneyflow import autostart, discover, market, passages


def test_receipt_ratio():
    f = market.read_ratio
    assert f("American Depositary Shares, each representing five common shares. Each ADS represents 5 common shares.") == 5
    assert f("Each American Depositary Share represents two ordinary shares.") == 2
    assert f("We have common stock.") == 1
    assert f("Our ADSs are listed in New York.") is None          # unclear: no valuation rather than a wrong one


def _q(own, cus="C1", names=None):
    import array
    m = list(own)
    return names or {i: f"Fund {i}" for i in m}, [cus], (array.array("i", [0] * len(m)), array.array("q", m), array.array("d", own.values())), set(m)


def test_split_is_not_buying():
    was, now = {i: 100.0 for i in range(20)}, {i: 200.0 for i in range(20)}
    market.store_holdings(("2026-09-30", *_q(now)), ("2026-06-30", *_q(was)), {"C1": "AAA"})
    assert abs(market.holdings("AAA")["change"]) < 1


def test_new_share_id_and_late_corrections():
    was, now = {i: 100.0 for i in range(20)}, {i: 100.0 for i in range(20)}
    now[99] = 5000.0
    known = {"OLD": "AAA", "NEW": "AAA"}
    old = _q({**was, 98: 1.0}, "OLD")
    old[2][1][-1] = 99; old[2][2][-1] = 0.0              # manager 99 reported, but left this holding out
    a = ("2026-09-30", *_q(now, "NEW"))
    market.store_holdings(a, ("2026-06-30", *old), known)
    assert market.holdings("AAA")["change"] == 5000
    late = ("2026-06-30", *_q({99: 5000.0}, "OLD")[:3], set())      # it later added the holding
    market.store_holdings(a, ("2026-06-30", *old), known, late)
    assert market.holdings("AAA")["change"] == 0


def test_merger_gives_no_fund_flow():
    was, now = {i: 100.0 for i in range(10)}, {i: 100.0 for i in range(100)}
    market.store_holdings(("2026-09-30", *_q(now)), ("2026-06-30", *_q(was)), {"C1": "AAA"})
    assert market.holdings("AAA")["change"] is None


def test_implied_growth():
    assert market.implied_growth(100, -5) is None
    lo, hi = market.implied_growth(1000, 60), market.implied_growth(3000, 60)
    assert lo < hi


def test_yearly_and_partial_revenue():
    it = lambda t, y, v, f="20-F": (t, "EUR", f"{y}-01-01", f"{y}-12-31", v, f"{y + 1}-03-01", f"a{y}", f)
    db.run("INSERT INTO company(cik,ticker,name,sector) VALUES(5,'EU','Eu Bank','Financials')")
    rows = [x for y in range(2018, 2026) for x in (it("Revenue", y, 100.0 + y), it("RevenueFromContractsWithCustomers", y, 9.0))]
    sec._store(5, rows)
    assert {r["tag"] for r in db.q("SELECT tag FROM fact WHERE cik=5 AND metric='revenue'")} == {"Revenue"}
    assert db.one("SELECT currency FROM company WHERE cik=5")["currency"] == "EUR"
    assert an.last_end(5) == "2025-12-31" and an.last_form(5) == "20-F" and an.max_age(5) == 500


def test_level_is_not_a_change():
    d = "Capital spending, last 12 months: $215 billion (+79% from $120 billion)"
    assert llm.guard("Capital spending rose to $215 billion.", d)[0]
    assert not llm.guard("Capital spending rose $215 billion.", d)[0]
    assert llm.guard("Sales increased $4 billion.", d + "\n» Sales increased $4 billion in the year.")[0]


def test_feeds_and_addresses(monkeypatch):
    rss = '<rss><channel><item><title>New plant</title><link>https://x.com/a</link><pubDate>Mon, 28 Dec 2026 10:00:00 GMT</pubDate></item></channel></rss>'
    assert discover.parse_feed(rss) == [("2026-12-28", "New plant", "https://x.com/a")]
    assert discover.parse_feed('<!DOCTYPE a [<!ENTITY x "y">]>' + rss) == []
    addr = lambda ip: monkeypatch.setattr(discover.socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", (ip, 443))])
    addr("93.184.216.34"); assert discover._public("https://example.com/rss")
    assert not discover._public("http://example.com/rss") and not discover._public("https://example.com:8443/")
    for ip in ("127.0.0.1", "192.168.1.4", "169.254.169.254", "::1"):
        addr(ip); assert not discover._public("https://example.com/rss"), ip


def test_series_checks():
    y = dt.date.today().year
    m = [f"{y - 3 + i // 12}-{i % 12 + 1:02d}" for i in range(36)]
    rows = [(d, 100.0 + i) for i, d in enumerate(m)]
    old = [(f"{int(d[:4]) - 3}{d[4:]}", v) for d, v in rows]
    assert discover.usable(rows)[0] == ((dt.date.today() - dt.date(y - 1, 12, 1)).days <= 150)
    assert not discover.usable(old)[0] and not discover.usable(rows[:10])[0]


def test_found_source_trial(monkeypatch):
    discover._add("series", "ABC12345", "Jobs: chips", "sector:x", {})
    for _ in range(3):
        db.run("UPDATE found_source SET seen='2020-01-01'"); discover.note("series", "ABC12345", True)
    assert db.one("SELECT status FROM found_source")["status"] == "kept"
    for _ in range(3): discover.note("series", "ABC12345", False)
    assert db.one("SELECT status FROM found_source")["status"] == "dropped"


def test_passage_search(monkeypatch):
    t = passages.clean("<script>bad()</script><p>We employ 42,000 people.</p><p>Export controls limit sales to China.</p>")
    assert "bad" not in t and "42,000" in t
    assert all(len(p) <= 1300 for p in passages.split("word " * 3000))
    monkeypatch.setattr(llm, "can_embed", lambda: False)
    db.many("INSERT INTO passage VALUES(?,?,?,?,?,?,?,?)", [(7, "a", i, "10-K", "2026-01-01", "u", b, None) for i, b in enumerate(["We employ 42,000 people in 38 countries.", "Export controls limit sales to China.", "Our offices are leased."])])
    assert "China" in passages.search(7, "What about export controls to China?")[0]["body"]


def test_open_at_login(tmp_path, monkeypatch):
    monkeypatch.setattr(autostart.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(autostart.sys, "platform", "darwin")
    with pytest.raises(ValueError): autostart.set_enabled(True)          # not an installed app
    monkeypatch.setattr(autostart, "_app", lambda: "/Applications/MoneyFlow.app")
    autostart.set_enabled(True); assert autostart.enabled()
    import plistlib
    assert plistlib.loads(autostart._plist().read_bytes())["ProgramArguments"][-1] == "/Applications/MoneyFlow.app"
    autostart.set_enabled(False); assert not autostart.enabled()


def test_rewritten_report_is_not_compared():
    base = {i: 100.0 for i in range(20)}
    new, old = ("2026-09-30", *_q(base)), ("2026-06-30", *_q(base))
    late = ("2026-06-30", {3: "Bank"}, ["C1", "C2"], _q({3: 100.0})[2], {3})
    import array
    late = (late[0], late[1], late[2], (array.array("i", [0, 0, 1]), array.array("q", [3, 3, 3]), array.array("d", [100.0, 100.0, 50.0])), {3})
    market.store_holdings(new, old, {"C1": "AAA", "C2": "BBB"}, late)
    assert market.holdings("AAA")["change"] == 0


def test_stated_error_belongs_to_the_method_used(monkeypatch):
    s = [(f"{2008 + i // 4}-{i % 4 * 3 + 1:02d}-15", h, 100.0, {m: (100.0 if m == fc.PLAIN else 300.0) for m in fc.ONLY_PLAIN | {"drift": 0}} , 101.0) for i in range(60) for h in range(4)]
    monkeypatch.setattr(fc, "learn_weights", lambda t, *a: {"drift": 1.0})
    monkeypatch.setattr(fc, "mix", lambda p, w, h=0, *a: sum(p[m] * v for m, v in w.items() if m in p))
    ev = fc.evaluate(s)
    assert ev["use"] == fc.PLAIN and ev["error"] == ev["plain_error"]
