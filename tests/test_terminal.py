"""The strip along the top, the theme setting and the map must show the same figures as the report."""
import json

import pytest

from moneyflow import config, db, server


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    db.close()
    monkeypatch.setenv("MONEYFLOW_HOME", str(tmp_path))
    db.init()
    yield
    db.close()


def test_tape_lists_each_company_once():
    assert server.tape() is None
    m = lambda t, metric, now, before: {"ticker": t, "metric": metric, "label": metric, "now": now, "before": before}
    body = {"quarter": "2026-09-30", "companies": 3, "movers": [m("A", "capex", 9, 1), m("A", "rnd", 5, 2), m("B", "debt_issued", 9, 1), m("C", "buybacks", 1, 0), m("D", "buybacks", 1, 4)]}
    db.run("INSERT OR REPLACE INTO report VALUES('market','x',?)", json.dumps(body))
    assert [i["ticker"] for i in server.tape()["items"]] == ["A", "D"]


def test_unknown_theme_falls_back():
    config.save({"theme": "pink"})
    assert config.load()["theme"] == "auto"
    config.save({"theme": "dark"})
    assert config.load()["theme"] == "dark"
