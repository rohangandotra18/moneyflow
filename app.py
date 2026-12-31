"""MoneyFlow: open the app, click Start."""
import os, signal, sys, time
from moneyflow import config, db, engine, llm, server


def hold(f):
    """Only one copy runs at a time. The system releases the lock when the app ends, however it ends."""
    if sys.platform == "win32":
        import msvcrt
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)


def main():
    lock = open(config.data_dir() / "app.lock", "w")
    try:
        hold(lock)
    except OSError:
        print("MoneyFlow is already open.")
        return
    db.init()
    _, url = server.serve(int(os.environ.get("MONEYFLOW_PORT", "0")))
    engine.begin()
    if "--no-window" in sys.argv:
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        print(url, flush=True)
        while True:
            time.sleep(3600)
    import webview
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
    win = webview.create_window("MoneyFlow", url, width=1440, height=920, min_size=(760, 560), text_select=True)

    def check():      # self-test: confirm the window really loaded and drew the dashboard, then quit
        for _ in range(60):
            if "/api/overview" in server.SEEN:
                break
            time.sleep(.5)
        print("window drew the dashboard" if "/api/overview" in server.SEEN else "window did not load", flush=True)
        win.destroy()
    webview.start(check if "--check-window" in sys.argv else None)
    llm.stop()


if __name__ == "__main__":
    main()
