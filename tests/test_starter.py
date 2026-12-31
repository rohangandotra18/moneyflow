import lzma
import pytest
from moneyflow import config, db, starter


@pytest.fixture
def homes(tmp_path, monkeypatch):
    def go(n):
        db.close()
        monkeypatch.setenv("MONEYFLOW_HOME", str(tmp_path / n))
        db.init()
    yield go
    db.close()


def _fill():
    db.run("INSERT INTO company(cik,ticker,name,sic,sector) VALUES(7,'T','Test','1','Other')")
    db.run("INSERT INTO fact VALUES(7,'revenue','2025-01-01','2025-12-31',5,'2026-02-01','Revenues','a','10-K')")
    db.run("INSERT INTO own(ticker,shares) VALUES('SECRET',5)")
    db.run("INSERT INTO report VALUES('private','x','private words')")
    db.keep_state("private_state", "x")


def test_only_public_figures_are_packed(homes, tmp_path, monkeypatch):
    pack = tmp_path / "p.xz"
    homes("a")
    _fill()
    config.save({"contact_email": "someone@example.com"})
    starter.build(pack)
    raw = lzma.open(pack).read()
    for word in (b"someone@example.com", b"SECRET", b"private words", b"private_state"):
        assert word not in raw
    monkeypatch.setattr(starter, "PACK", pack)
    homes("b")
    assert starter.load() is True and starter.load() is False
    assert db.one("SELECT val FROM fact WHERE cik=7")["val"] == 5


def test_existing_figures_are_never_replaced(homes, tmp_path, monkeypatch):
    monkeypatch.setattr(starter, "PACK", tmp_path / "p.xz")
    homes("a")
    _fill()
    starter.build(starter.PACK)
    homes("b")
    db.run("INSERT INTO company(cik,name,loaded) VALUES(9,'Mine','x')")
    db.run("INSERT INTO company(cik,ticker,name) VALUES(7,'T','Looked up')")
    db.run("INSERT INTO fact VALUES(7,'revenue','2025-01-01','2025-12-31',99,'2026-03-01','Revenues','a','10-K')")
    assert starter.load() is True                # a company looked up first must not cost the user the rest
    assert db.one("SELECT val FROM fact WHERE cik=7")["val"] == 99 and db.one("SELECT 1 FROM company WHERE cik=9")
    assert db.one("SELECT sector FROM company WHERE cik=7")["sector"] == "Other"


def test_a_database_with_its_own_figures_is_left_alone(homes, tmp_path, monkeypatch):
    monkeypatch.setattr(starter, "PACK", tmp_path / "p.xz")
    homes("a")
    _fill()
    starter.build(starter.PACK)
    homes("b")
    db.many("INSERT INTO company(cik,name,loaded) VALUES(?,'x','y')", [(i,) for i in range(1000, 1200)])
    assert starter.load() is False and not db.one("SELECT 1 FROM fact")


def test_a_damaged_pack_leaves_the_app_working(homes, tmp_path, monkeypatch):
    monkeypatch.setattr(starter, "PACK", tmp_path / "p.xz")
    starter.PACK.write_bytes(b"not a pack")
    homes("a")
    assert starter.load() is False and not db.one("SELECT 1 FROM company")
    db.run("INSERT INTO company(cik,name) VALUES(9,'Mine')")      # still writable
