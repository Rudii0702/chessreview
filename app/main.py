"""ChessReview — desktop launcher.

Starts the local server and shows the UI in its own WebView2 window, so the app
is a single self-contained window rather than a browser page. If WebView2 is
missing it falls back to an Edge app window, where a UI heartbeat decides when
the app should close.
"""
import os
import shutil
import subprocess
import sys
import threading
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import protocol  # noqa: E402 - after the path fix so it imports from the bundle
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
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden",
             "-Command", script],
            capture_output=True, timeout=25, creationflags=0x08000000, check=True,
        )
        with open(marker, "w", encoding="utf-8") as fh:
            fh.write(exe)
        print("[chessreview] start menu shortcut:", lnk)
    except Exception:  # noqa: BLE001 - a missing shortcut must not stop the app
        traceback.print_exc()


def _background_setup():
    """Start-menu shortcut and the chess.com link, away from startup."""
    _start_menu_shortcut()
    try:
        print("[chessreview] chess.com link:", protocol.apply())
    except Exception:  # noqa: BLE001 - a broken link must not stop the app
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
    url = "http://127.0.0.1:%d/" % port
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    timing.mark("listening")
    print("[chessreview] listening on", url)
    protocol.write_running(port)

    threading.Thread(target=_auto_update, daemon=True).start()
    threading.Thread(target=_background_setup, daemon=True).start()
    if link:
        server.start_open(link)
    # Pull games in on launch, then keep watching for games finished while the
    # app is open so they can be reviewed straight away.
    server.start_autosync()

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
