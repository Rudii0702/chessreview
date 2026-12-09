"""Put ChessReview in the per-user program folder, and start that copy.

An exe in Downloads or on the Desktop is a download: Windows Storage Sense can
remove it without asking. The standard home for a per-user app is
``%LOCALAPPDATA%\\Programs\\ChessReview``. This module copies a running exe there
on its first launch, starts the copy, and leaves exactly one exe behind.

The new copy deletes the old download. A running exe cannot delete itself, so the
path travels in an environment variable and the installed copy retries until the
old process has gone.
"""
import os
import re
import shutil
import subprocess
import sys
import threading
import time

FOLDER = "ChessReview"
CLEANUP_ENV = "CHESSREVIEW_CLEANUP"
CLEANUP_FILE = "move-source.txt"
BROWSER_LOG_ENV = "CHESSREVIEW_BROWSER_LOG"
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


def open_browser(url):
    """Open the default browser, with a file log that the tests can read."""
    log = os.environ.get(BROWSER_LOG_ENV)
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


def _child_env(source):
    """This process's environment, ready for the installed copy.

    PyInstaller marks its own child processes with _PYI* variables. Passing them
    on would make the new exe reuse the old one's temporary unpack folder, which
    is deleted when this process exits.
    """
    env = dict(os.environ)
    for name in list(env):
        if name.startswith("_PYI") or name.startswith("_MEI"):
            env.pop(name, None)
    env[CLEANUP_ENV] = source
    return env


def move_into_place(argv):
    """Copy this exe into the install folder and start the copy there.

    Returns True when the installed copy is running, so the caller must exit.
    Returns False in a source checkout, when this is already the installed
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
        # The installed copy is open and locks its exe. Keep this download as it
        # is; the installed app's own updater will move it forward.
        print("[chessreview] install: the installed copy is in use; staying here")
        _remove_quiet(part)
        return False
    except OSError as exc:
        print("[chessreview] install: could not move to %s: %s" % (target, exc))
        _remove_quiet(part)
        return False

    print("[chessreview] install: moved to", target)
    if path_ok:
        # Also remember it on disk: if the user closes the new copy before the
        # old download is free, the next launch finishes the job.
        _remember_source(source)
    try:
        proc = subprocess.Popen(
            [target] + list(argv), env=_child_env(source if path_ok else ""),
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
    try:
        with open(file, "w", encoding="utf-8") as fh:
            fh.write(path)
    except OSError:
        pass


def _forget_source():
    file = _cleanup_file()
    if file:
        _remove_quiet(file)


def consume_cleanup():
    """Start removing the downloaded copy this installed exe replaced.

    The path comes from the launcher, and from a small file written at move
    time. The file covers a user who closes the new copy before the old one has
    exited. Only a copy of this app that is not the installed exe is deleted, so
    a stray variable or file cannot remove something else.
    """
    source = os.environ.pop(CLEANUP_ENV, None)
    saved = ""
    file = _cleanup_file()
    if file and os.path.isfile(file):
        try:
            with open(file, encoding="utf-8") as fh:
                saved = fh.read().strip()
        except OSError:
            saved = ""
    paths = []
    for value in (source, saved):
        if not value:
            continue
        path = os.path.abspath(value)
        if not _is_own_copy(path):
            continue
        if is_installed(path) or not os.path.isfile(path):
            _forget_source()
            continue
        if path not in paths:
            paths.append(path)
    for path in paths:
        threading.Thread(target=_delete_when_free, args=(path,), daemon=True).start()


def _delete_when_free(path, seconds=60.0):
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            os.remove(path)
        except FileNotFoundError:
            _forget_source()
            return
        except OSError:
            # Still running, or a virus checker is reading it. Try again.
            time.sleep(0.5)
            continue
        print("[chessreview] install: removed the downloaded copy", path)
        _forget_source()
        return
    print("[chessreview] install: could not remove", path)
