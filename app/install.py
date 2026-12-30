"""Put ChessReview in the per-user program folder, and start that copy.

An exe in Downloads or on the Desktop is a download: Windows Storage Sense can
remove it without asking. The standard home for a per-user app is
``%LOCALAPPDATA%\\Programs\\ChessReview``. This module copies a running exe there
on its first launch, starts the copy, and leaves exactly one exe behind.

The new copy removes the old download. A running exe cannot delete itself, so
the path is written to ``move-source.txt`` before the new copy starts. The
installed copy watches that file and removes the download once it is free. The
file also lets a later launch finish the job if the app was closed too quickly.
"""
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse

FOLDER = "ChessReview"
CLEANUP_FILE = "move-source.txt"
BROWSER_LOG_ENV = "CHESSREVIEW_BROWSER_LOG"
TESTING_ENV = "CHESSREVIEW_TESTING"
CREATE_NO_WINDOW = 0x08000000
DETACHED_PROCESS = 0x00000008


def install_dir():
    """The per-user folder for the exe. LOCALAPPDATA can differ per user."""
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, "Programs", FOLDER)


def installed_exe():
    return os.path.join(install_dir(), "ChessReview.exe")


def current_exe():
    return os.path.abspath(sys.executable)


def is_installed(exe=None):
    """True when this process already runs from the install folder."""
    here = os.path.abspath(exe or current_exe())
    return os.path.normcase(here) == os.path.normcase(installed_exe())


def setup_url(port, token=""):
    """The one first-run page, shared by the launch thread and the button."""
    url = "http://127.0.0.1:%d/chesscom.html?auto=1" % int(port)
    if token:
        url += "&token=" + urllib.parse.quote(str(token), safe="")
    return url


def _testing():
    return os.environ.get(TESTING_ENV) == "1"


def open_browser(url):
    """Open the default browser, with a file log that the tests can read."""
    log = os.environ.get(BROWSER_LOG_ENV) if _testing() else ""
    if log:
        try:
            with open(log, "a", encoding="utf-8") as fh:
                fh.write(url + "\n")
            return True
        except OSError:
            return False
    try:
        import webbrowser

        return bool(webbrowser.open(url))
    except Exception:  # noqa: BLE001 - no browser is not a crash
        return False


def _is_own_copy(path):
    """Only a download of this app, never some other file a variable names."""
    stem = os.path.splitext(os.path.basename(path))[0].lower()
    return stem == "chessreview" or re.fullmatch(r"chessreview \(\d+\)", stem) is not None


def _remove_quiet(path):
    try:
        os.remove(path)
    except OSError:
        pass


def _child_env():
    """This process's environment, ready for the installed copy.

    PyInstaller marks its own child processes with _PYI* variables. Passing them
    on would make the new exe reuse the old one's temporary unpack folder, which
    is deleted when this process exits.
    """
    env = dict(os.environ)
    for name in list(env):
        if name.startswith("_PYI") or name.startswith("_MEI"):
            env.pop(name, None)
    return env


def _probe_live():
    try:
        import json
        import urllib.request

        import store

        with open(os.path.join(store.data_dir(), "running.json"), encoding="utf-8") as fh:
            info = json.load(fh)
        port = int(info.get("port") or 0)
        if not 1 <= port <= 65535:
            return False
        headers = {}
        token = str(info.get("token") or "")
        if token:
            headers["X-ChessReview-Token"] = token
        req = urllib.request.Request("http://127.0.0.1:%d/api/bootstrap" % port,
                                     headers=headers)
        with urllib.request.urlopen(req, timeout=1.5) as res:
            answer = json.loads(res.read() or b"{}")
        # /api/bootstrap has these two keys; a stranger on the port will not.
        return bool(answer.get("version")) and "classOrder" in answer
    except Exception:  # noqa: BLE001 - no answer means no running app
        return False


def _live_app(timeout=3.0):
    """True when the installed copy answers on its recorded port.

    A just-started installed copy holds its exe before the server is listening,
    so give it a few seconds instead of starting a second app.
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        if _probe_live():
            return True
        time.sleep(0.3)
    return False


def _route_to_running(argv):
    """Give a link to the open app and bring its window forward."""
    try:
        import protocol

        link = protocol.link_from_argv(argv)
        if link:
            protocol.handoff(link)
        protocol.focus()
    except Exception:  # noqa: BLE001 - focus and hand-off are niceties
        pass


def move_into_place(argv):
    """Copy this exe into the install folder and start the copy there.

    Returns True when the installed copy has this launch, so the caller must
    exit. Returns False in a source checkout, when this is already the installed
    copy, or when the move failed and this copy should carry on.
    """
    if not getattr(sys, "frozen", False):
        return False
    source = current_exe()
    target = installed_exe()
    if is_installed(source):
        return False

    path_ok = _is_own_copy(source)
    part = target + ".new"
    try:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        # copyfile, not copy2: a fresh data stream drops the "downloaded from
        # the internet" mark, so SmartScreen does not ask again for the copy.
        shutil.copyfile(source, part)
        if os.path.getsize(part) != os.path.getsize(source):
            raise IOError("the copied file is not the same size")
        os.replace(part, target)
    except PermissionError:
        # The installed exe is open and Windows will not replace it. Do not
        # start a second server: that would make two copies, and its running.json
        # would send later chess.com links to the wrong process.
        _remove_quiet(part)
        if path_ok and _live_app():
            print("[chessreview] install: the installed copy is already running")
            # The installed copy's watcher removes this download after exit.
            _remember_source(source)
            _route_to_running(argv)
            return True
        print("[chessreview] install: the installed exe is in use; staying here")
        return False
    except OSError as exc:
        print("[chessreview] install: could not move to %s: %s" % (target, exc))
        _remove_quiet(part)
        return False

    print("[chessreview] install: moved to", target)
    if path_ok:
        _remember_source(source)
    try:
        proc = subprocess.Popen(
            [target] + list(argv), env=_child_env(),
            close_fds=True, creationflags=DETACHED_PROCESS,
        )
    except OSError as exc:
        print("[chessreview] install: could not start the installed copy: %s" % exc)
        return False

    # A copy that dies at once is no use to anyone. Stay here, where the user
    # already has a working app, instead of exiting into nothing.
    time.sleep(2.0)
    code = proc.poll()
    if code not in (None, 0):
        print("[chessreview] install: the installed copy exited with %s" % code)
        return False
    return True


def _cleanup_file():
    try:
        import store

        return os.path.join(store.data_dir(), CLEANUP_FILE)
    except Exception:  # noqa: BLE001 - a missing data folder only costs a retry
        return ""


def _remember_source(path):
    file = _cleanup_file()
    if not file:
        return
    part = file + ".new"
    try:
        # Replace, so the watcher in the other process never reads half a path.
        with open(part, "w", encoding="utf-8") as fh:
            fh.write(path)
        os.replace(part, file)
    except OSError:
        _remove_quiet(part)


def _forget_source(expected):
    """Remove the marker, unless another process already replaced it."""
    file = _cleanup_file()
    if not file:
        return
    try:
        with open(file, encoding="utf-8") as fh:
            if fh.read().strip() != expected:
                return
    except OSError:
        return
    _remove_quiet(file)


def cleanup_once():
    """Try once to remove the download named by the move marker.

    Only a copy of this app that is not the installed exe is deleted, so a stray
    file cannot remove something else.
    """
    file = _cleanup_file()
    if not file or not os.path.isfile(file):
        return
    try:
        with open(file, encoding="utf-8") as fh:
            source = fh.read().strip()
    except OSError:
        return
    path = os.path.abspath(source)
    if not _is_own_copy(path) or is_installed(path):
        _forget_source(source)
        return
    try:
        os.remove(path)
    except FileNotFoundError:
        _forget_source(source)
        return
    except OSError:
        # Still running, or a virus checker is reading it. The next poll tries
        # again; the file stays for a later launch if this process exits first.
        return
    print("[chessreview] install: removed the downloaded copy", path)
    _forget_source(source)


_WATCHER = {"started": False}


def start_cleanup_watcher(interval=2.0):
    """Keep checking the move marker for as long as the app is open.

    A second download cannot replace a running exe. It writes the marker and
    exits; this loop removes that download once Windows lets go of it. The same
    loop also finishes a normal move if the first copy closed very quickly.
    """
    if _WATCHER["started"]:
        return
    _WATCHER["started"] = True

    def loop():
        while True:
            cleanup_once()
            time.sleep(interval)

    threading.Thread(target=loop, daemon=True).start()
