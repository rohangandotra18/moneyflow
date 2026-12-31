"""Paths and user settings. Everything lives in one folder on this computer."""
import json, os, sys
from pathlib import Path


def data_dir() -> Path:
    p = os.environ.get("MONEYFLOW_HOME")
    base = Path(os.environ.get("LOCALAPPDATA", Path.home())) if sys.platform == "win32" else Path.home() / "Library" / "Application Support"
    d = Path(p) if p else base / "MoneyFlow"
    d.mkdir(parents=True, exist_ok=True)
    return d


def resource(*parts) -> Path:
    if getattr(sys, "frozen", False):       # inside the app: the AI files sit in Contents/Resources (Mac) or beside the program (Windows)
        here = Path(sys.executable).resolve().parent
        res = here if sys.platform == "win32" else here.parent / "Resources"
        if res.joinpath(*parts).exists():
            return res.joinpath(*parts)
        return Path(sys._MEIPASS).joinpath(*parts)
    return Path(__file__).resolve().parent.parent.joinpath(*parts)


DEFAULTS = {
    "made_by": 4,              # settings version
    "contact_email": "",       # sent only to sec.gov, which asks automated tools to identify themselves
    "universe_size": 1000,     # companies analysed in a whole-market run
    "refresh_hours": 24,
    "raw_cache_mb": 1500,
    "use_ai": True,
    "theme": "auto",           # auto, light or dark
    "notify": True,            # system notifications for watched companies
    "watch_trade": 1_000_000,  # smallest insider trade, in dollars, worth an alert
    "x_key": "",               # optional extra: the user's own X API key, sent only to X, which charges for each post read
    "x_posts": 50,             # most posts to buy from X for one report
    "economy_posts": False,    # also judge public posts about industries, technologies and the economy: slow, and wrong too often to be on by default
    "bls_key": "",             # optional free key for a larger allowance of pay figures
}


def load() -> dict:
    f = data_dir() / "settings.json"
    try:
        saved = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    if saved.get("universe_size") == 200 and saved.get("made_by", 2) < 3:
        saved["universe_size"] = DEFAULTS["universe_size"]       # 200 was only the old default
    if saved.get("universe_size") == 500 and saved.get("made_by", 2) < 4:
        saved["universe_size"] = DEFAULTS["universe_size"]       # so was 500
    saved["made_by"] = 4
    return {**DEFAULTS, **{k: v for k, v in saved.items() if k in DEFAULTS}}


def save(changes: dict) -> dict:
    cur = load()
    for k, v in changes.items():
        if k in DEFAULTS and isinstance(v, type(DEFAULTS[k])):
            cur[k] = v
    cur["universe_size"] = max(20, min(3000, cur["universe_size"]))
    cur["x_posts"] = max(10, min(100, cur["x_posts"]))
    cur["theme"] = cur["theme"] if cur["theme"] in ("auto", "light", "dark") else "auto"
    cur["watch_trade"] = max(10_000, cur["watch_trade"])
    cur["refresh_hours"] = max(1, cur["refresh_hours"])
    cur["raw_cache_mb"] = max(100, cur["raw_cache_mb"])
    f = data_dir() / "settings.json"
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(cur, indent=1), encoding="utf-8")
    tmp.replace(f)
    return cur
