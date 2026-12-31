"""Optional: open MoneyFlow when the user logs in. Off unless switched on in Settings."""
import os, plistlib, subprocess, sys
from pathlib import Path

LABEL = "local.moneyflow.app"


def _app():
    """The installed app, or None when running from source or straight from the installer image."""
    if not getattr(sys, "frozen", False):
        return None
    p = Path(sys.executable).resolve()
    if sys.platform == "darwin":
        p = next((x for x in p.parents if x.suffix == ".app"), None)
        if p and (str(p).startswith("/Volumes/") or "AppTranslocation" in str(p)):
            return None
    return p


def _plist():
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"


def enabled():
    if sys.platform == "darwin":
        return _plist().exists()
    if sys.platform == "win32":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN) as k:
                return bool(winreg.QueryValueEx(k, "MoneyFlow")[0])
        except OSError:
            return False
    return False


def set_enabled(on):
    app = _app()
    if on and not app:
        raise ValueError("Move MoneyFlow to the Applications folder and open it from there first.")
    if sys.platform == "darwin":
        f = _plist()
        if on:
            f.parent.mkdir(parents=True, exist_ok=True)
            tmp = f.with_suffix(".tmp")
            tmp.write_bytes(plistlib.dumps({"Label": LABEL, "ProgramArguments": ["/usr/bin/open", "-g", str(app)], "RunAtLoad": True, "ProcessType": "Interactive"}))
            tmp.replace(f)           # macOS reads this folder at the next login
        elif f.exists():
            f.unlink()
    elif sys.platform == "win32":
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN) as k:
            if on:
                winreg.SetValueEx(k, "MoneyFlow", 0, winreg.REG_SZ, f'"{app}"')
            else:
                try:
                    winreg.DeleteValue(k, "MoneyFlow")
                except OSError:
                    pass
    else:
        raise ValueError("Opening at login is not supported on this system.")
