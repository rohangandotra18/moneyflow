"""Older data is flagged, companies are compared on the same quarter, and chances are honest."""
import datetime as dt, math, random
import pytest
from moneyflow import analysis, db, forecast as fc, periods, predict, story


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("MONEYFLOW_HOME", str(tmp_path))
    db.close() if hasattr(db, "close") else None
    db.init()


def test_quarter_of_groups_fiscal_years():
    assert periods.quarter_of("2026-08-31") == periods.quarter_of("2026-10-31") == periods.quarter_of("2026-09-26") == "2026-09-30"
    assert periods.quarter_of("2026-11-30") == periods.quarter_of("2027-01-31") == "2026-12-31"
    assert periods.before("2026-03-31") == "2025-12-31"
    assert periods.behind("2025-12-31", "2026-09-30") == 3 and periods.behind("2026-10-31", "2026-09-30") == 0


@pytest.mark.parametrize("text,end", [("2025 vs 2024", "2025-12-31"), ("2026-Q3 vs 2025-Q3", "2026-09-30"), ("2026-10 vs 2025-10", "2026-10-31"), ("2026, 3 quarters", "2026-09-30"), ("fiscal year 2026", "2026-09-30"),
                                      ("last 12 months", None), ("2026 so far vs all of 2025", None), ("now vs 90 days ago", None), ("2025-10-02 to 2026-10-01", "2026-10-01"), ("", None), (None, None)])
def test_period_end(text, end):
    assert periods.ends_by(text) == end


def test_old_measures_are_flagged():
    rs = periods.flag([{"period": "2025 vs 2024"}, {"period": "2026-08 vs 2025-08"}, {"period": "last 12 months"}], "2026-09-30")
    assert [bool(r.get("old")) for r in rs] == [True, False, False]


def _company(cik, name, last, growth=1.02):
    db.run("INSERT INTO company(cik,ticker,name,sector,currency) VALUES(?,?,?,?,?)", cik, name[:4].upper(), name, "Energy", "USD")
    e, v, rows = dt.date.fromisoformat(last), 1000.0, []
    ends = [last]
    for _ in range(11):
        ends.append(periods.before(ends[-1]))
    for i, x in enumerate(reversed(ends)):
        s = (dt.date.fromisoformat(x) - dt.timedelta(days=90)).isoformat()
        for m, t, k in (("revenue", "Revenues", 1), ("capex", "PaymentsToAcquirePropertyPlantAndEquipment", .1), ("operating_cash", "NetCashProvidedByUsedInOperatingActivities", .2)):
            rows.append((cik, m, s, x, v * k * growth ** i, (dt.date.fromisoformat(x) + dt.timedelta(days=35)).isoformat(), t, f"{cik}-{i}", "10-Q"))
            if i > 3:
                y0 = (dt.date.fromisoformat(x) - dt.timedelta(days=364)).isoformat()
                rows.append((cik, m, y0, x, sum(v * k * growth ** j for j in range(i - 3, i + 1)), rows[-1][5], t, f"{cik}-{i}", "10-K"))
    db.many("INSERT INTO fact(cik,metric,start,end,val,filed,tag,accn,form) VALUES(?,?,?,?,?,?,?,?,?)", rows)


def test_totals_use_one_quarter():
    q = periods.before(periods.quarter_of(dt.date.today().isoformat()))
    prev = periods.before(q)
    for i in range(30):
        _company(i + 1, f"Current {i}", q)
    _company(99, "Behind Inc", prev)
    assert periods.shared() == q
    assert analysis.end_in(99, q) is None and analysis.end_in(99, prev) == prev and analysis.end_in(1, prev) == prev
    old = analysis.older(analysis.known_companies(), q)
    assert [(x["name"], x["quarters"]) for x in old] == [("Behind Inc", 1)]
    a, b = analysis.company_flows(1, q), analysis.company_flows(1, prev)
    assert a["end"] == q and b["end"] == prev and a["flows"]["revenue"]["now"] > b["flows"]["revenue"]["now"]
    line = story.older_line({"kind": "company", "name": "Behind Inc", "ticker": "", "quarter": q, "older": old})
    assert line.startswith("Older data:") and "1 quarter before" in line


def test_model_learns_and_is_calibrated():
    random.seed(4)
    rows = []
    for _ in range(4000):
        x = random.gauss(0, 1)
        rows.append(([1.0, x], int(random.random() < 1 / (1 + math.exp(-(.5 + 1.2 * x))))))
    w = predict.fit(rows)
    assert abs(w[0] - .5) < .15 and abs(w[1] - 1.2) < .15


def test_grading_never_sees_the_future():
    """The link between input and result flips in the last year; an honest test must do badly there."""
    random.seed(1)
    al = []
    for y in range(2018, 2026):
        for i in range(400):
            x = random.choice((-1, 1))
            al.append((f"{y}-{1 + i % 12:02d}-10", [1.0, float(x)], (x if y < 2025 else -x) * .1))
    g = predict.grade(al, 0.0)
    assert g["by_year"][2024] > .8 and g["by_year"][2025] < 0


def test_useless_question_gets_no_chance(monkeypatch):
    random.seed(2)
    al = [(f"{y}-{1 + i % 12:02d}-10", [1.0, random.gauss(0, 1)], random.choice((-.1, .1))) for y in range(2018, 2026) for i in range(300)]
    monkeypatch.setattr(predict, "_cases", lambda m, s: al)
    predict._model.cache_clear()
    m = predict.model("revenue", .017)
    assert not m["good"]
    a = predict.answer(1, "revenue", .017, {"x": [1.0, 0.0], "end": "2026-09-30", "last": 1, "changes": [.1, -.1]})
    assert "chance" not in a and a["own"] == {"times": 1, "of": 2}
    predict._model.cache_clear()


def test_shown_chance_stays_inside_what_was_tested():
    m = {"bins": [{"from": .2, "happened": .31, "said": .3, "n": 900}, {"from": .8, "happened": .79, "said": .9, "n": 900}, {"from": 0, "happened": .9, "said": .1, "n": 60}]}
    assert predict.shown(.02, m) == .3 and predict.shown(.99, m) == .8 and predict.shown(.52, m) == .5


def test_past_chances_are_graded():
    q = periods.before(periods.quarter_of(dt.date.today().isoformat()))
    _company(7, "Grower", q)
    db.run("INSERT INTO guess(cik,event,last_end,made,chance,usual) VALUES(7,'revenue_up',?,?,.8,.7)", periods.before(q, 4), db.now())
    db.run("INSERT INTO guess(cik,event,last_end,made,chance,usual) VALUES(7,'revenue_up10',?,?,.8,.7)", q, db.now())
    assert predict.score_due() == 1 and predict.live()["graded"] == 1


def test_what_if():
    h = [{"end": f"e{i}", "val": 100.0 + i} for i in range(12)]
    y = {"years": [{"low": 1, "base": 2, "high": 3}]}
    r = predict.what_if({"forecasts": {"revenue": {"history": h, **y}, "operating_income": {"history": [{"end": x["end"], "val": x["val"] / 5} for x in h], **y}}}, 10, 25)
    last = sum(x["val"] for x in h[-4:])
    assert r["sales"] == pytest.approx(last * 1.1) and r["profit"] == pytest.approx(last * 1.1 * .25) and r["margin"] == pytest.approx(20)
    with pytest.raises(ValueError):
        predict.what_if({"forecasts": {}}, 1, 1)
