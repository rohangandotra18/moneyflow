"""The whole-economy tables, on a small made-up copy of the Federal Reserve's file."""
import io, zipfile
import pytest
from moneyflow import economy, net

Q = [f"{y}:Q{q}" for y in (2025, 2026) for q in (1, 2, 3, 4)]


def blob(**change):
    """Every series is 1 a quarter in the first year and 2 in the second, in millions, unless changed."""
    T = {"D3_t": [(c, n) for c, n in economy.BORROW], "S1M_t_tu": [(c, "x") for c in ("FU156010001.Q", "FU156210005.Q", "FU156900005.Q", "FU156007015.Q", *(c for _, cs in economy.SAVED for c in cs))],
         "S11_1_t_tu": [("FU105019005.Q", "x")], "S11_2_t_tu": [("FU115019005.Q", "x")], "S1311_t_tu": [(c, "x") for c in ("FU316010105.Q", "FU316900005.Q", "FU316130001.Q")],
         "S2_t_tu": [(c, "x") for c in ("FU263064105.Q", "FU263063005.Q", "FU263061105.Q", "FU263092101.Q")], "F4_4_t_tu": [("FU893167205.Q", "x")]}
    for t, code in (("F3_2_t_tu", "30611"), ("F3_5_t_tu", "30630"), ("F51_1_t_tu", "30641")):
        T[t] = [("FU313161105.Q", "Federal government; liability"), (f"FU89{code}05.Q", "All sectors; asset"), (f"FU15{code}05.Q", "Households; asset"), (f"FU15{code}15.Q", "Households; bills, a part; asset"), (f"FU26{code}05.Q", "Rest of the world; asset")]
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for t, cols in T.items():
            val = lambda c, i: change.get(c[:9], 2 if "89306" in c and i < 4 else 4 if "89306" in c else 1 if i < 4 else 2)
            z.writestr(f"csv/{t}.csv", "\n".join([",".join(["date"] + [c for c, _ in cols])] + [",".join([q] + [str(val(c, i)) for c, _ in cols]) for i, q in enumerate(change.get(t, Q))]))
            z.writestr(f"data_dictionary/{t}.txt", "\n".join(f"{c}\t{n}\tLine 1" for c, n in cols))
    return b.getvalue()


def test_buyers_add_up_and_parts_are_not_counted_twice():
    x = economy.read(blob())
    m = x["markets"][0]
    assert x["end"] == "2026-12-31" and m["now"] == 16e6 and {r["name"]: r["now"] for r in m["buyers"]} == {"Households": 8e6, "Foreign investors": 8e6}


def test_yearly_rates_are_averaged_and_corporations_taken_out():
    owe = {r["name"]: r["now"] for r in economy.read(blob(FA1441040=5))["borrowers"]}
    assert owe["Households"] == 2e6 and owe["Unincorporated businesses"] == 3e6 and owe["US government"] == 8e6


@pytest.mark.parametrize("change", [{"FU1530611": 9}, {"D3_t": Q[:5] + ["2026:Q3", "2026:Q4", "2027:Q1"]}])
def test_wrong_tables_are_refused(change):
    with pytest.raises(net.SourceError):
        economy.read(blob(**change))


def test_sentences_and_facts():
    x = economy.read(blob())
    assert len(economy.lines(x)) >= 3 and all("$" in t for t, _ in economy.lines(x))
    assert any("Households" in f for f in economy.facts(x)) and economy.lines(None) == [] == economy.facts(None)


def test_country_questions_use_that_country_only(monkeypatch):
    from moneyflow import llm
    monkeypatch.setattr(llm, "chat", lambda *a, **k: pytest.fail("the AI must not write these"))
    rep = {"kind": "market", "at": "2026-12-31", "findings": [], "macro": [{"label": "Foreign holdings of US Treasuries", "value": 9e12, "prev": 9e12, "unit": "USD", "period": "x", "items": [
        {"name": "China, Mainland", "amount": -1, "say": "Mainland China held $5."}, {"name": "Hong Kong SAR, China", "amount": 1, "say": "Hong Kong held $7."}, {"name": "Japan", "amount": 1, "say": "Japan held $6."}]}]}
    assert llm._ask("How much US debt does China hold?", rep, ())[0] == "Mainland China held $5."
    assert llm._ask("What is Norway buying?", rep, ())[0] == llm.NONE


def test_answer_about_something_else_is_caught():
    from moneyflow.llm import _strayed
    e = ["Share buybacks, last 12 months: $21.0 billion", "Dividends, last 12 months: $27.0 billion"]
    assert _strayed("Which was bigger, buybacks or dividends?", e, "Equipment was bigger than research.")
    assert not _strayed("Which was bigger, buybacks or dividends?", e, "Dividends were bigger, at $27.0 billion.")
