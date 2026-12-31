"""Company figures that come with the app, so the first run only has to read what was filed since the app was made."""
import lzma, pathlib, shutil, sqlite3, threading
from . import config, db

PACK = pathlib.Path(__file__).parent / "data/starter.db.xz"
# Public filings and what the app worked out from them. Nothing about whoever built the app: no settings, reports, files, watchlist or holdings.
TABLES = ("company", "fact", "point", "doubt", "pick", "staff", "doc_fact", "doc_seen", "price", "holding", "insider", "done_file", "replay")
STATES = ("tag_map", "forecast_weights", "last_check", "covered")
_lock = threading.Lock()


def needed():
    """A database that has read few companies itself. Looking one up, or adding a file about one, must not cost the user the rest."""
    return PACK.exists() and not db.get_state("starter")[0] and db.one("SELECT count(*) n FROM company WHERE loaded IS NOT NULL")["n"] < 200


def load(say=lambda: None):
    """Add the packed figures without replacing any already here. All of it is stored, or none of it."""
    with _lock:
        if not needed():
            return False
        say()
        tmp = config.data_dir() / "starter.tmp"
        try:
            with lzma.open(PACK) as a, open(tmp, "wb") as b:
                shutil.copyfileobj(a, b, 1 << 20)
            with db.write_lock:
                c = db.conn()
                c.execute("ATTACH ? AS pack", (str(tmp),))
                try:
                    c.execute("BEGIN IMMEDIATE")
                    for t in TABLES:
                        cols = ",".join(r["name"] for r in c.execute(f"PRAGMA pack.table_info({t})"))
                        c.execute(f"INSERT OR IGNORE INTO main.{t}({cols}) SELECT {cols} FROM pack.{t}")
                    # a company that was only looked up has no figures yet: take the packed record
                    c.execute("UPDATE main.company SET (sic,sector,currency,seen,loaded)=(SELECT sic,sector,currency,seen,loaded FROM pack.company p WHERE p.cik=main.company.cik) WHERE loaded IS NULL AND cik IN (SELECT cik FROM pack.company)")
                    c.execute("INSERT INTO main.state SELECT * FROM pack.state WHERE kind NOT IN (SELECT kind FROM main.state)")
                    c.execute("COMMIT")
                except BaseException:
                    if c.in_transaction:
                        c.execute("ROLLBACK")
                    raise
                finally:
                    c.execute("DETACH pack")
        except (OSError, EOFError, lzma.LZMAError, sqlite3.Error) as e:         # the app then reads everything itself
            db.log_change("starter data", f"The figures that came with the app could not be used ({type(e).__name__})", {}, status="done")
            return False
        finally:
            tmp.unlink(missing_ok=True)
        db.keep_state("starter", 1)
        return True


def build(out=PACK):
    """Pack the current database's public figures. Used only when making the app."""
    raw = config.data_dir() / "pack.tmp"
    raw.unlink(missing_ok=True)
    c = db.conn()
    c.execute("ATTACH ? AS pack", (str(raw),))
    try:
        for t in TABLES:
            c.execute(f"CREATE TABLE pack.{t} AS SELECT * FROM main.{t}" + (" WHERE length(body)>0" if t == "replay" else ""))
        c.execute(f"CREATE TABLE pack.state AS SELECT * FROM main.state WHERE active=1 AND kind IN ({','.join('?' * len(STATES))})", STATES)
    finally:
        c.execute("DETACH pack")
    with open(raw, "rb") as a, lzma.open(out, "wb", preset=2) as b:
        shutil.copyfileobj(a, b, 1 << 20)
    size = raw.stat().st_size
    raw.unlink()
    return size, out.stat().st_size
