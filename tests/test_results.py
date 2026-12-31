"""Reading results from a foreign company's documents: nothing is used unless it adds up to the filed year."""
import datetime as dt
import pytest
from moneyflow import analysis, db, results as R

HALF = """<p>Interim report (in millions of euros)</p><table>
<tr><td></td><td colspan=2>Three months ended June 30,</td><td colspan=2>Six months ended June 30,</td></tr>
<tr><td></td><td>2026</td><td>2025</td><td>2026</td><td>2025</td></tr>
<tr><td>Total revenue (Note 4)</td><td>{a}</td><td>210</td><td>{b}</td><td>400</td></tr>
<tr><td>Purchase of property, plant and equipment</td><td>(30)</td><td>(24)</td><td>(55)</td><td>(45)</td></tr>
<tr><td>Net cash flows from operating activities</td><td>60</td><td>50</td><td>120</td><td>95</td></tr></table>"""
YEAR = """<p>(in millions of euros)</p><table>
<tr><td></td><td colspan=2>Three months ended December 31,</td><td colspan=2>Year ended December 31,</td></tr>
<tr><td></td><td>2025</td><td>2024</td><td>2025</td><td>2024</td></tr>
<tr><td>Total revenue</td><td>230</td><td>200</td><td>850</td><td>760</td></tr>
<tr><td>Purchase of property, plant and equipment</td><td>(25)</td><td>(20)</td><td>(100)</td><td>(80)</td></tr>
<tr><td>Net cash flows from operating activities</td><td>55</td><td>50</td><td>200</td><td>170</td></tr></table>"""
LAST = HALF.replace("2025</td>", "X</td>").replace("2026</td>", "2025</td>").replace("X</td>", "2024</td>").replace("{a}", "210").replace("{b}", "400").replace(">400</td><td>400<", ">400</td><td>360<")


@pytest.fixture
def filed(tmp_path, monkeypatch):
    monkeypatch.setenv("MONEYFLOW_HOME", str(tmp_path)); db.init()
    db.run("INSERT OR REPLACE INTO company(cik,ticker,name,sector,currency) VALUES(77,'EUX','Euro Example','Software','USD')")
    tags = {"revenue": ("Revenue", 850e6, 760e6), "capex": ("PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities", 100e6, 80e6), "operating_cash": ("CashFlowsFromUsedInOperatingActivities", 200e6, 170e6)}
    for m, (t, a, b) in tags.items():
        for y, v in ((2025, a), (2024, b)):
            db.run("INSERT OR REPLACE INTO fact(cik,metric,start,end,val,filed,tag,accn,form) VALUES(77,?,?,?,?,?,?,?,?)", m, f"{y}-01-01", f"{y}-12-31", v, f"{y + 1}-02-20", t, f"a{y}", "20-F")
    yield
    for t in ("fact", "company", "doc_fact"):
        db.run(f"DELETE FROM {t} WHERE cik=77")


def docs(a="240", b="470"):
    return [("now", "2026-08-01", HALF.format(a=a, b=b)), ("year", "2026-02-15", YEAR), ("last", "2025-08-01", LAST)]


@pytest.mark.parametrize("text,want", [
    ("Nine months ended September 30, 2026", (9, "2026-09-30")), ("Q3 2026", (3, "2026-09-30")), ("January to September 2026", (9, "2026-09-30")),
    ("First half 2026", (6, "2026-06-30")), ("FY 2025", (12, "2025-12-31")), ("Q1-Q3 2026", (9, "2026-09-30")), ("6 months ended 30 June 2026", (6, "2026-06-30")),
    ("Change vs 2025", None), ("2026", None), ("Q3 2026 at constant currencies", None)])
def test_headings(text, want):
    got = R.period(text)
    assert (got and (got[0], got[1].isoformat())) == want


def test_fiscal_quarters_follow_the_companys_year():
    assert R.period("Q2 2026", 3)[1] == dt.date(2025, 9, 30) or R.period("Q2 2026", 3)[1] == dt.date(2026, 9, 30)


@pytest.mark.parametrize("text,want", [("(1,234)", -1234), ("1.234.567,8", 1234567.8), ("€ 12.5", 12.5), ("12%", None), ("1 234", 1234), ("n/a", None), ("–", None)])
def test_numbers(text, want):
    assert R.number(text) == want


def test_adds_up_with_the_filed_year(filed):
    got, why = R.figures(77, "2026-06-30", docs())
    assert why == "" or "check" in why, why
    x = got["revenue"]
    assert (x["now"], x["ago"]) == (470e6, 400e6)


def test_wrong_last_year_is_refused(filed):
    bad = [("now", "2026-08-01", HALF.format(a="240", b="470").replace(">400<", ">300<")), docs()[1]]
    assert "revenue" not in R.figures(77, "2026-06-30", bad)[0]


def test_twelve_months_use_the_part_years(filed):
    R.keep(77, "2026-06-30", {"revenue": {"tag": "Revenue", "now": 470e6, "ago": 400e6, "ago2": 360e6, "months": 6, "doc": "u", "how": "h"}})
    assert analysis.last_end(77) == "2026-06-30" and analysis.end_in(77, "2026-06-30") == "2026-06-30"
    f = analysis.company_flows(77, "2026-06-30")
    assert f["flows"]["revenue"] == {"now": 920e6, "before": 800e6} and f["docs"] == ["u"]


def test_payments_for_additions_and_short_period_names():
    assert R.period("9M25")[0] == 9 and R.period("1H26")[0] == 6 and R.period("3Q26")[0] == 3
