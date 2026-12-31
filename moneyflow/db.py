"""SQLite storage, with backups and automatic restore."""
import datetime as dt, json, shutil, sqlite3, threading
from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS raw(key TEXT PRIMARY KEY, host TEXT, url TEXT, fetched REAL, body BLOB);
CREATE TABLE IF NOT EXISTS health(source TEXT PRIMARY KEY, ok INT DEFAULT 0, fail INT DEFAULT 0,
  streak INT DEFAULT 0, last_ok REAL, last_error TEXT, paused_until REAL DEFAULT 0);
CREATE TABLE IF NOT EXISTS company(cik INT PRIMARY KEY, ticker TEXT, name TEXT, sic INT, sector TEXT, updated REAL, currency TEXT, seen TEXT, loaded TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS replay(cik INT, metric TEXT, stamp TEXT, body BLOB, PRIMARY KEY(cik,metric)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS staff(cik INT PRIMARY KEY, people INT, home INT, line TEXT, accn TEXT, filed TEXT);
CREATE TABLE IF NOT EXISTS pick(cik INT, metric TEXT, tag TEXT, accn TEXT, PRIMARY KEY(cik,metric)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS doubt(cik INT, metric TEXT, start TEXT, end TEXT, tag TEXT, val REAL, accn TEXT, why TEXT, PRIMARY KEY(cik,metric,tag,start,end,accn)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS point(cik INT, item TEXT, tag TEXT, start TEXT, end TEXT, val REAL, filed TEXT, PRIMARY KEY(cik,item,tag,start,end)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS fact(cik INT, metric TEXT, start TEXT, end TEXT, val REAL, filed TEXT, tag TEXT, accn TEXT, form TEXT,
  PRIMARY KEY(cik,metric,tag,start,end,accn)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS event(id TEXT PRIMARY KEY, source TEXT, channel TEXT, kind TEXT, date TEXT, period TEXT,
  subject TEXT, amount REAL, unit TEXT, title TEXT, url TEXT, meta TEXT, topic TEXT, fetched REAL);
CREATE INDEX IF NOT EXISTS event_topic ON event(topic, source);
CREATE TABLE IF NOT EXISTS price(symbol TEXT, date TEXT, cusip TEXT, price REAL, PRIMARY KEY(symbol,date)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS filed_price(symbol TEXT, date TEXT, price REAL, url TEXT, PRIMARY KEY(symbol,date)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS insider(symbol TEXT, period TEXT, bought REAL, sold REAL, planned REAL, buyers INT, sellers INT, detail TEXT, PRIMARY KEY(symbol,period));
CREATE TABLE IF NOT EXISTS done_file(name TEXT PRIMARY KEY, at REAL);
CREATE TABLE IF NOT EXISTS holding(symbol TEXT, cusip TEXT PRIMARY KEY, period TEXT, before_period TEXT, shares REAL, before REAL, managers INT, managers_before INT, change REAL, detail TEXT);
CREATE INDEX IF NOT EXISTS holding_symbol ON holding(symbol);
CREATE TABLE IF NOT EXISTS forecast(id INTEGER PRIMARY KEY, made TEXT, cik INT, metric TEXT, period_end TEXT, h INT,
  method TEXT, low REAL, base REAL, high REAL, model_version INT, inputs TEXT,
  UNIQUE(cik,metric,period_end,h,method,model_version,made));
CREATE TRIGGER IF NOT EXISTS forecast_no_update BEFORE UPDATE ON forecast BEGIN SELECT RAISE(ABORT,'forecasts are permanent'); END;
CREATE TRIGGER IF NOT EXISTS forecast_no_delete BEFORE DELETE ON forecast BEGIN SELECT RAISE(ABORT,'forecasts are permanent'); END;
CREATE TABLE IF NOT EXISTS doc_fact(cik INT, metric TEXT, tag TEXT, start TEXT, end TEXT, val REAL, filed TEXT, doc TEXT, how TEXT, PRIMARY KEY(cik,metric,end));
CREATE TABLE IF NOT EXISTS doc_seen(cik INT, end TEXT, at TEXT, why TEXT, PRIMARY KEY(cik,end));
CREATE TABLE IF NOT EXISTS watch(cik INT PRIMARY KEY, added TEXT, known TEXT, estimate TEXT, stamp TEXT);
CREATE TABLE IF NOT EXISTS alert(id INTEGER PRIMARY KEY, key TEXT UNIQUE, at TEXT, cik INT, kind TEXT, title TEXT, url TEXT, seen INT DEFAULT 0);
CREATE TABLE IF NOT EXISTS own(ticker TEXT PRIMARY KEY, shares REAL, value REAL, cik INT, name TEXT, added TEXT);
CREATE TABLE IF NOT EXISTS guess(cik INT, event TEXT, last_end TEXT, made TEXT, chance REAL, usual REAL, happened INT, PRIMARY KEY(cik,event,last_end));
CREATE TABLE IF NOT EXISTS score(forecast_id INT PRIMARY KEY, actual REAL, rel_error REAL, in_range INT, scored TEXT);
CREATE TABLE IF NOT EXISTS state(kind TEXT, version INT, active INT, body TEXT, created TEXT, PRIMARY KEY(kind,version));
CREATE TABLE IF NOT EXISTS change_log(id INTEGER PRIMARY KEY, at TEXT, kind TEXT, summary TEXT, evidence TEXT,
  from_version INT, to_version INT, status TEXT);
CREATE TABLE IF NOT EXISTS correction(id INTEGER PRIMARY KEY, at TEXT, topic TEXT, subject TEXT, verdict TEXT, UNIQUE(topic,subject));
CREATE TABLE IF NOT EXISTS checkpoint(job TEXT, step TEXT, at REAL, PRIMARY KEY(job,step));
CREATE TABLE IF NOT EXISTS report(key TEXT PRIMARY KEY, at TEXT, body TEXT);
CREATE TABLE IF NOT EXISTS found_source(kind TEXT, token TEXT, name TEXT, status TEXT, ok INT DEFAULT 0, fail INT DEFAULT 0,
  added TEXT, seen TEXT, topic TEXT, PRIMARY KEY(kind,token));
CREATE TABLE IF NOT EXISTS doc(id INTEGER PRIMARY KEY, sha TEXT UNIQUE, name TEXT, kind TEXT, topic TEXT, label TEXT, added TEXT, pages INT, note TEXT);
CREATE TABLE IF NOT EXISTS doc_passage(doc INT, n INT, page INT, body TEXT, vec BLOB, PRIMARY KEY(doc,n));
CREATE TABLE IF NOT EXISTS own_price(symbol TEXT, date TEXT, price REAL, doc INT, PRIMARY KEY(symbol,date));
CREATE TABLE IF NOT EXISTS occ_stat(code TEXT, what TEXT, value REAL, source TEXT, doc INT, PRIMARY KEY(code,what,source));
CREATE TABLE IF NOT EXISTS passage(cik INT, accn TEXT, n INT, form TEXT, date TEXT, url TEXT, body TEXT, vec BLOB, PRIMARY KEY(cik,accn,n)) WITHOUT ROWID;
"""

_local = threading.local()
_gen = 0
write_lock = threading.RLock()


def path():
    return config.data_dir() / "moneyflow.db"


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def conn() -> sqlite3.Connection:
    p = str(path())
    c = getattr(_local, "c", None)
    if c is None or _local.key != (p, _gen):
        c = sqlite3.connect(p, timeout=30, isolation_level=None)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA synchronous=NORMAL")
        _local.c, _local.key = c, (p, _gen)
    return c


def q(sql, *a):
    return conn().execute(sql, a).fetchall()


def one(sql, *a):
    return conn().execute(sql, a).fetchone()


def run(sql, *a):
    with write_lock:
        return conn().execute(sql, a)


def many(sql, rows):
    with write_lock:
        c = conn()
        c.execute("BEGIN IMMEDIATE")
        try:
            c.executemany(sql, rows)
            c.execute("COMMIT")
        except BaseException:
            c.execute("ROLLBACK")
            raise


def close():
    global _gen
    c = getattr(_local, "c", None)
    if c is not None:
        c.close()
        _local.c = None
    _gen += 1


def _healthy(p) -> bool:
    try:
        c = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
        try:
            return c.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        finally:
            c.close()
    except sqlite3.DatabaseError:
        return False


def backups():
    return sorted((config.data_dir() / "backups").glob("*.db"), reverse=True)


def init() -> str:
    """Open the database; restore the newest good backup if it is damaged. Returns what happened."""
    p, result = path(), "ok"
    if p.exists() and not _healthy(p):
        close()
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        for suffix in ("", "-wal", "-shm"):
            f = p.with_name(p.name + suffix)
            if f.exists():
                f.rename(p.with_name(f"damaged-{stamp}.db{suffix}"))   # kept, never deleted
        result = "rebuilt"
        for b in backups():
            if _healthy(b):
                shutil.copy2(b, p)
                result = "restored"
                break
    conn().executescript(SCHEMA)
    if "currency" not in {r["name"] for r in q("PRAGMA table_info(company)")}:      # databases made by version 0.1
        run("ALTER TABLE company ADD COLUMN currency TEXT")
    for col in {"seen", "loaded", "note"} - {r["name"] for r in q("PRAGMA table_info(company)")}:      # before 0.3
        run(f"ALTER TABLE company ADD COLUMN {col} TEXT")
    if (get_state("reading_rules", 0)[1] or 0) < 3:        # better checks on filed figures: read every company once more
        run("UPDATE company SET seen=NULL, loaded=NULL")
        keep_state("reading_rules", 3)
    if (get_state("reading_rules", 0)[1] or 0) < 4:        # banks that file no total revenue: read those again
        run("UPDATE company SET seen=NULL, loaded=NULL WHERE cik NOT IN (SELECT cik FROM fact WHERE metric='revenue' AND end>date('now','-200 days')) OR sector='Banks & lenders' AND cik NOT IN (SELECT cik FROM fact WHERE metric='revenue' AND tag IN('Revenues','RevenuesNetOfInterestExpense') AND end>date('now','-200 days'))")
        run("DELETE FROM fact WHERE form LIKE '%14A' OR form LIKE '%14C'")
        keep_state("reading_rules", 4)
        keep_state("recheck", 1)
    if (get_state("reading_rules", 0)[1] or 0) < 5:        # equipment spending filed under rarer labels: read those companies again
        run("UPDATE company SET seen=NULL, loaded=NULL WHERE cik NOT IN (SELECT cik FROM fact WHERE metric='capex' AND end>date('now','-200 days'))")
        keep_state("reading_rules", 5)
    if (get_state("sector_rules", 0)[1] or 0) < 2:         # sectors were split more finely
        from . import sec
        for r in q("SELECT cik,sic FROM company"):
            run("UPDATE company SET sector=? WHERE cik=?", sec.sector_of(r["sic"]), r["cik"])
        keep_state("sector_rules", 2)
    for col in {"seen", "topic"} - {r["name"] for r in q("PRAGMA table_info(found_source)")}:
        run(f"ALTER TABLE found_source ADD COLUMN {col} TEXT")
    if result != "ok":
        log_change("repair", f"Database was damaged and has been {result}", {}, status="done")
    return result


def backup(keep=3):
    d = config.data_dir() / "backups"
    d.mkdir(exist_ok=True)
    f = d / (dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".db")
    tmp = f.with_suffix(".tmp")
    out = sqlite3.connect(tmp)
    try:
        conn().backup(out)
    finally:
        out.close()
    if _healthy(tmp):
        tmp.replace(f)
        for old in backups()[keep:]:
            old.unlink()
    else:
        tmp.unlink()
    return f


def log_change(kind, summary, evidence, frm=None, to=None, status="adopted"):
    return run("INSERT INTO change_log(at,kind,summary,evidence,from_version,to_version,status) VALUES(?,?,?,?,?,?,?)",
               now(), kind, summary, json.dumps(evidence), frm, to, status).lastrowid


# Versioned settings the app is allowed to learn (weights, mappings, search terms).
def get_state(kind, default=None):
    r = one("SELECT version, body FROM state WHERE kind=? AND active=1", kind)
    return (r["version"], json.loads(r["body"])) if r else (0, default)


def set_state(kind, body, summary, evidence):
    with write_lock:
        c = conn()
        old, _ = get_state(kind)
        new = (one("SELECT max(version) m FROM state WHERE kind=?", kind)["m"] or 0) + 1
        c.execute("BEGIN IMMEDIATE")
        try:
            c.execute("UPDATE state SET active=0 WHERE kind=?", (kind,))
            c.execute("INSERT INTO state VALUES(?,?,1,?,?)", (kind, new, json.dumps(body), now()))
            c.execute("COMMIT")
        except BaseException:
            c.execute("ROLLBACK")
            raise
        log_change(kind, summary, evidence, old, new)
    return new


def keep_state(kind, body):
    """Plain bookkeeping: replaced in place, with no history or undo."""
    run("INSERT OR REPLACE INTO state VALUES(?,1,1,?,?)", kind, json.dumps(body), now())


def undo(change_id) -> bool:
    with write_lock:
        r = one("SELECT * FROM change_log WHERE id=? AND status='adopted' AND to_version IS NOT NULL", change_id)
        if not r or get_state(r["kind"])[0] != r["to_version"]:
            return False
        run("UPDATE state SET active=0 WHERE kind=?", r["kind"])
        run("UPDATE state SET active=1 WHERE kind=? AND version=?", r["kind"], r["from_version"])
        run("UPDATE change_log SET status='undone' WHERE id=?", change_id)
    return True
