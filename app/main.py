"""ChessReview — desktop launcher.

Starts the local server and shows the UI in its own WebView2 window, so the app
is a single self-contained window rather than a browser page. If WebView2 is
missing it falls back to an Edge app window, where a UI heartbeat decides when
the app should close.
"""
import base64
import os
import shutil
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import install  # noqa: E402 - after the path fix so it imports from the bundle
import protocol  # noqa: E402
import timing  # noqa: E402
import update  # noqa: E402

FROZEN = bool(getattr(sys, "_MEIPASS", None))


def asset_dir():
    base = getattr(sys, "_MEIPASS", None) or HERE
    return os.path.join(base, "assets")


def setup_logging(force_console=False):
    if not FROZEN or force_console:
        return
    try:
        import store

        path = os.path.join(store.data_dir(), "chessreview.log")
        fh = open(path, "a", encoding="utf-8", buffering=1)
        sys.stdout = fh
        sys.stderr = fh
    except Exception:  # noqa: BLE001
        pass
    # A windowed build has no console. Every status print after this point must
    # not fail just because the log file could not be opened.
    if sys.stdout is None or sys.stderr is None:
        sink = open(os.devnull, "w", encoding="utf-8")
        sys.stdout = sys.stdout or sink
        sys.stderr = sys.stderr or sink


def find_edge():
    local = os.environ.get("LOCALAPPDATA") or ""
    pf86 = os.environ.get("PROGRAMFILES(X86)") or r"C:\Program Files (x86)"
    pf = os.environ.get("PROGRAMFILES") or r"C:\Program Files"
    candidates = [
        os.path.join(pf86, "Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join(pf, "Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join(local, "Microsoft", "Edge", "Application", "msedge.exe"),
        shutil.which("msedge") or "",
    ]
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    return None


def launch_app_window(url):
    """Open the UI in its own WebView2 window.

    Blocks until the window is closed. Returns False when pywebview or the
    WebView2 runtime is unavailable, so the caller can fall back to Edge.
    """
    timing.mark("window: webview import")
    try:
        import webview
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        return False

    import server

    window = None
    try:
        window = webview.create_window(
            "Chess Review", url,
            width=1500, height=960, min_size=(1120, 720),
            background_color="#ECEBE8",
        )

        def watch_quit():
            """Turn /api/quit into a window close, so it works in this mode too."""
            while not server.quit_requested():
                time.sleep(0.4)
            window.destroy()

        threading.Thread(target=watch_quit, daemon=True).start()
        timing.mark("window: created")
        webview.start()
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        try:
            if window is not None:
                window.destroy()
        except Exception:  # noqa: BLE001
            pass
        return False
    return True


def launch_edge_window(url):
    edge = find_edge()
    print("[chessreview] edge:", edge or "not found")
    if not edge:
        import webbrowser

        print("[chessreview] falling back to default browser")
        webbrowser.open(url)
        return None

    profile = os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), "profile") \
        if not FROZEN else os.path.join(_data_dir(), "window")
    args = [
        "--app=" + url,
        "--user-data-dir=" + profile,
        "--window-size=1500,960",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-features=msEdgeTranslate,Translate",
        "--disable-sync",
        "--no-service-autorun",
    ]
    print("[chessreview] launching window:", " ".join(args))
    try:
        proc = subprocess.Popen([edge] + args, close_fds=True)
        print("[chessreview] window pid:", proc.pid)
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        import webbrowser

        webbrowser.open(url)
        return None

    # NOTE: deliberately not waiting on the launcher process. Edge hands off to a
    # browser process and the launcher can exit while the window is still open, so
    # the UI heartbeat is the only reliable "is the window open?" signal.
    return proc


def _data_dir():
    import store

    return store.data_dir()


def _start_menu_shortcut():
    """Put ChessReview in the Start menu so Windows search can find it.

    A bare exe is invisible to Start-menu search: Windows only indexes shortcuts
    and apps it was told about. The marker below means it is only rewritten when
    the exe path changes, which also repairs it after someone moves the exe.
    The marker is only trusted when it is newer than the shortcut itself: a run
    can be killed after saving the shortcut but before recording the path, and
    a stale marker would otherwise leave the link pointing at a dead exe.
    """
    if not FROZEN:
        return
    programs = os.path.join(os.environ.get("APPDATA", ""),
                            "Microsoft", "Windows", "Start Menu", "Programs")
    if not os.path.isdir(programs):
        return
    exe = os.path.abspath(sys.executable)
    lnk = os.path.join(programs, "ChessReview.lnk")
    marker = os.path.join(_data_dir(), "shortcut.txt")
    try:
        with open(marker, encoding="utf-8") as fh:
            done = fh.read().strip()
        fresh = done == exe and os.path.getmtime(marker) >= os.path.getmtime(lnk)
    except OSError:
        fresh = False
    if fresh:
        # Already pointing at this exe; a PowerShell launch per start is just
        # wasted work in the middle of startup. Rewritten when the exe moves.
        return
    quote = lambda p: p.replace("'", "''")  # noqa: E731 - PowerShell literals
    script = (
        "$s = (New-Object -ComObject WScript.Shell).CreateShortcut('%s');"
        "$s.TargetPath = '%s';"
        "$s.WorkingDirectory = '%s';"
        "$s.IconLocation = '%s,0';"
        "$s.Description = 'ChessReview - chess.com and lichess game review';"
        "$s.Save()"
    ) % (quote(lnk), quote(exe), quote(os.path.dirname(exe)), quote(exe))
    # -EncodedCommand passes the script as UTF-16. A -Command argument goes
    # through the console code page, which turns a name like "Rudrá" in the
    # user's folder into different characters and leaves a broken shortcut.
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden",
             "-EncodedCommand", encoded],
            capture_output=True, timeout=25, creationflags=0x08000000, check=True,
        )
        with open(marker, "w", encoding="utf-8") as fh:
            fh.write(exe)
        print("[chessreview] start menu shortcut:", lnk)
    except Exception:  # noqa: BLE001 - a missing shortcut must not stop the app
        traceback.print_exc()


def _background_setup():
    """Start-menu shortcut and the chess.com link, away from startup."""
    if FROZEN and not install.is_installed():
        # A download that could not replace a running installed copy must not
        # take the shortcut and the link away from the copy already in place.
        print("[chessreview] not the installed copy; leaving the link alone")
        return
    _start_menu_shortcut()
    try:
        print("[chessreview] chess.com link:", protocol.apply())
    except Exception:  # noqa: BLE001 - a broken link must not stop the app
        traceback.print_exc()


def _first_run_browser(port, pending=False, reminder=False, token=""):
    """Open the one-time browser setup after a fresh install.

    The app can turn the Windows link on and open this page, but a browser will
    not let a page install an extension for you: the last Add and Install clicks
    belong to the person using the browser. Doing everything else here leaves
    one short, guided page instead of a hunt through settings.

    A page closed before the button was installed comes back once, on a later
    launch. `reminder` marks that second and final open.
    """
    if not pending:
        return
    try:
        import server
        import store

        # The setting was turned on before the other setup thread started, so
        # this launch cannot race a remove of the link.
        protocol.apply()
        started = time.time()
        time.sleep(2.5)  # let the app window appear first
        # The Setup button can be pressed during the sleep. It opens the page
        # itself, so a second tab would only be noise.
        if server.SETUP_OPENED["t"] >= started:
            return
        # A game opened from a link during the sleep proves the browser side.
        if store.get_setting("setup.done"):
            return
        # Claim the one open in the database. Two launches that start together
        # both get here; only the claim that wins opens a tab.
        claim = "setup.reminder" if reminder else "setup.browser"
        if not store.claim_setting(claim):
            return
        if install.open_browser(install.setup_url(port, token)):
            if reminder:
                print("[chessreview] opened the browser setup page again")
            else:
                print("[chessreview] opened the browser setup page")
        else:
            # No browser opened: give the claim back, so a later launch tries.
            store.set_setting(claim, "")
    except Exception:  # noqa: BLE001 - setup must never stop the app
        traceback.print_exc()


def _auto_update():
    """Check for a newer release and fetch it quietly in the background."""
    time.sleep(6)  # let the window and the game list load first
    try:
        info = update.check()
        if info.get("available"):
            print("[chessreview] update %s available; downloading" % info.get("latest"))
            update.download()
            print("[chessreview] update ready to install on exit")
    except Exception:  # noqa: BLE001 - an update check must never break startup
        traceback.print_exc()


def _arg_value(argv, flag, default=None):
    if flag in argv:
        idx = argv.index(flag)
        if idx + 1 < len(argv):
            return argv[idx + 1]
    return default


def main(argv):
    force_console = "--console" in argv
    setup_logging(force_console)
    # Printed after logging exists (a windowed build has no stdout), but measured
    # from the launcher's clock, so this line shows the one-file unpack cost.
    timing.mark("python started")
    # A copy in Downloads is one cleanup away from vanishing. Move it into the
    # per-user program folder before anything else, then let that copy run.
    install.start_cleanup_watcher()
    if install.move_into_place(argv):
        print("[chessreview] the installed copy has this launch")
        return
    # If the previous quit installed an update, the new exe runs a watchdog.
    # The first UI heartbeat marks it healthy; without one, the old exe returns.
    update.start_rollback_watch()

    headless = "--no-window" in argv
    try:
        port = int(_arg_value(argv, "--port", 0))
    except (TypeError, ValueError):
        port = 0

    link = protocol.link_from_argv(argv)
    if link and protocol.handoff(link):
        # Another ChessReview is already open and accepted this game. Starting a
        # second server and window behind it would be wrong.
        print("[chessreview] handed the game to the running window")
        return

    import server
    import store

    server.set_asset_dir(asset_dir())
    store.init()
    timing.mark("store ready")

    httpd = server.serve(port=port)
    port = httpd.server_address[1]
    token = server.SESSION["token"]
    # The session code is in the first URL only; the page stores it as a cookie
    # and uses it as a header, so a random website cannot call the local API.
    url = "http://127.0.0.1:%d/?token=%s" % (port, urllib.parse.quote(token, safe=""))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    timing.mark("listening")
    print("[chessreview] listening on", "http://127.0.0.1:%d/" % port)
    protocol.write_running(port, token)

    # A game opened by a link proves the browser side already works; only a
    # plain launch asks for the one-time setup. Turn the link on here, before
    # the background thread that mirrors the setting, so neither can race the
    # other into leaving it off.
    setup_shown = store.get_setting("setup.browser")
    setup_pending = bool(
        FROZEN and install.is_installed() and not link
        and os.environ.get("CHESSREVIEW_NO_SETUP") != "1"
        and not store.get_setting("setup.done")
        # the first show, or the one reminder after a page closed too early
        and (not setup_shown or not store.get_setting("setup.reminder")))
    if setup_pending:
        store.set_setting(protocol.SETTING, "1")

    threading.Thread(target=_auto_update, daemon=True).start()
    threading.Thread(target=_background_setup, daemon=True).start()
    if link:
        server.start_open(link)
    # Pull games in on launch, then keep watching for games finished while the
    # app is open so they can be reviewed straight away.
    server.start_autosync()
    threading.Thread(target=_first_run_browser,
                     args=(port, setup_pending, bool(setup_shown), token),
                     daemon=True).start()

    if headless:
        print("[chessreview] headless mode: open the URL above. Ctrl+C to stop.")
        try:
            while not server.quit_requested():
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass
    elif launch_app_window(url):
        print("[chessreview] window closed; shutting down")
    else:
        print("[chessreview] WebView2 window unavailable; using an Edge app window")
        launch_edge_window(url)

        def fallback():
            """If nothing loaded the UI, make sure it opens somewhere."""
            import webbrowser

            time.sleep(18)
            if server.LAST_PING["t"] is None:
                print("[chessreview] UI never connected; opening default browser")
                try:
                    webbrowser.open(url)
                except Exception:  # noqa: BLE001
                    traceback.print_exc()

        threading.Thread(target=fallback, daemon=True).start()
        server.watch(grace=25.0)

    server.stop_jobs()
    protocol.clear_running()
    httpd.shutdown()  # background sync is a daemon thread and ends with the process
    # A downloaded update swaps itself in once this process is gone, so the next
    # launch is already the new version.
    print("[chessreview]", update.apply_on_exit())
    print("[chessreview] bye")


if __name__ == "__main__":
    status = 0
    try:
        main(sys.argv[1:])
    except KeyboardInterrupt:
        pass
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        status = 1
    # pywebview/pythonnet keep threads alive after the window is gone, which used
    # to leave a window-less process behind once the server had stopped. Leave
    # deliberately instead of waiting for every COM thread to notice.
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(status)
