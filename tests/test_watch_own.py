import json
import pytest
from moneyflow import analysis, compare, db, net, own, watch

FORM = """<ownershipDocument><issuer><issuerCik>0000000007</issuerCik></issuer><reportingOwner><reportingOwnerId><rptOwnerName>DOE JANE</rptOwnerName></reportingOwnerId>
<reportingOwnerRelationship><isDirector>1</isDirector><officerTitle></officerTitle></reportingOwnerRelationship></reportingOwner><nonDerivativeTable>%s</nonDerivativeTable></ownershipDocument>"""
ROW = "<nonDerivativeTransaction><transactionCoding><transactionCode>%s</transactionCode></transactionCoding><transactionAmounts><transactionShares><value>%s</value></transactionShares><transactionPricePerShare><value>%s</value></transactionPricePerShare></transactionAmounts></nonDerivativeTransaction>"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("MONEYFLOW_HOME", str(tmp_path))
    db.close()
    db.init()
    yield
    db.close()


def test_only_open_market_trades_count():
    x = FORM % (ROW % ("S", 100, 50) + ROW % ("G", 1000, 0) + ROW % ("M", 500, 9) + ROW % ("S", 10, 50))
    assert watch.trades(x, 7) == ("Doe Jane (director)", 0, 5500)
    assert watch.trades(x, 8) is None            # another company's report


def test_estimates_are_compared_for_the_same_quarters():
    assert watch.moved({"a": 100, "b": 100}, {"b": 110, "c": 500}) == pytest.approx(.1)
    assert watch.moved({"a": 100}, {"b": 110}) is None


def test_filings_in_plain_words():
    f = lambda form, items="": watch.describe({"form": form, "items": items})
    assert f("8-K", "2.02,9.01") == "Company news: results"
    assert f("10-Q/A") == "Quarterly report (corrected)"
    assert f("144") is None


def test_each_alert_comes_once(home, monkeypatch):
    db.run("INSERT INTO company(cik,ticker,name,sic,sector) VALUES(7,'T','Test','1','Other')")
    old = {"form": "8-K", "date": "2026-12-01", "accn": "a1", "doc": "", "items": ""}
    new = {"form": "8-K", "date": "2026-12-20", "accn": "a2", "doc": "", "items": "5.02"}
    db.run("INSERT INTO watch VALUES(7,'2026-12-10T00:00:00+00:00',?,?,?)", json.dumps(["a1"]), "{}", watch._stamp(7))
    monkeypatch.setattr(watch, "_filings", lambda *a: [new, old])
    sent = []
    monkeypatch.setattr(watch, "notify", lambda *a: sent.append(a))
    assert watch.check() == 1 and watch.check() == 0
    assert sent[0][0] == "Test" and "directors" in sent[0][1]
    assert watch.unseen() == 1


def test_a_source_that_is_down_loses_nothing(home, monkeypatch):
    db.run("INSERT INTO company(cik,ticker,name,sic,sector) VALUES(7,'T','Test','1','Other')")
    db.run("INSERT INTO watch VALUES(7,'2026-12-10T00:00:00+00:00','[]','{}','')")
    def down(*a):
        raise net.SourceError("down")
    monkeypatch.setattr(watch, "_filings", down)
    assert watch.check() == 0 and db.one("SELECT known FROM watch")["known"] == "[]"


def test_broker_export():
    rows = [["Account 123"], ["Symbol", "Description", "Quantity", "Last Price", "Current Value"], ["AAPL", "Apple", "1,000", "$1", "$1,000.50"], ["AAPL", "Apple", "5", "1", "10"], ["SPAXX**", "Money market", "", "", "$50"],
            ["-AAPL250117C200", "Call", "1", "1", "5"], ["Pending Activity", "", "", "", "$9"], ["BRK.B", "Berkshire", "2", "1", "n/a"], ["Date downloaded"]]
    got, skipped = own.read_table(rows)
    assert got == {"AAPL": [1005, 1010.5], "BRK.B": [2, None]} and skipped == ["-AAPL250117C200"]
    assert own.read_table([["a", "b"], ["c", "d"]]) is None


def test_typed_holdings():
    got, skipped = own.read_text("AAPL 10\nmsft $4,000\nBRK.B, 3 shares, $1,500\nhello there\n")
    assert got == {"AAPL": [10, None], "MSFT": [None, 4000], "BRK.B": [3, 1500]} and skipped == ["hello there"]


def test_nothing_is_replaced_by_an_unreadable_list(home):
    own.save(own.read_text("AAPL 10"))
    with pytest.raises(ValueError):
        own.save(own.read_text("nothing here"))
    assert db.one("SELECT count(*) n FROM own")["n"] == 1


def test_comparison_uses_a_quarter_they_all_have():
    have = {"2026-06-30": ["x", None], "2026-03-31": ["x", "y"]}
    assert compare.common(lambda q: have.get(q, [None, None]), "2026-09-30") == ("2026-03-31", ["x", "y"])
    assert compare.common(lambda q: [None, "y"], "2026-09-30") == (None, None)
