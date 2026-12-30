"""Checks for the per-user install move. Run from the project root.

    py tools/test_install.py

The frozen exe is covered by tools/sim_machines.py; these checks cover the
decisions that are easy to get wrong without a build.
"""
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))

import install
import protocol


def with_env(name, value, fn):
    old = os.environ.get(name)
    if value is None:
        os.environ.pop(name, None)
    else:
        os.environ[name] = value
    try:
        return fn()
    finally:
        if old is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = old


def check_paths():
    home = tempfile.mkdtemp(prefix="cr_install_")
    try:
        def run():
            assert install.install_dir() == os.path.join(home, "Programs", "ChessReview"), \
                install.install_dir()
            exe = install.installed_exe()
            assert exe.endswith(os.sep + "ChessReview.exe"), exe
            assert install.is_installed(exe)
            assert install.is_installed(exe.upper())  # Windows paths are case-blind
            assert not install.is_installed(os.path.join(home, "Downloads", "ChessReview.exe"))
            return exe
        exe = with_env("LOCALAPPDATA", home, run)
        assert exe.startswith(home)
    finally:
        import shutil

        shutil.rmtree(home, ignore_errors=True)
    print("ok  install folder is LOCALAPPDATA\\Programs\\ChessReview")


def check_own_copy():
    for good in ("C:\\Users\\me\\Downloads\\ChessReview.exe",
                 "C:\\Users\\me\\Downloads\\ChessReview (1).exe"):
        assert install._is_own_copy(good), good
    for bad in ("win.ini", "ChessReview-old.exe", "ChessReviewSetup.exe",
                "notchessreview.exe", "ChessReview.exe.bak"):
        assert not install._is_own_copy(bad), bad
    print("ok  only this app's downloaded copies can be removed")


def check_dev_does_not_move():
    assert install.move_into_place([]) is False
    print("ok  a source checkout never moves itself")


def check_browser_log():
    path = os.path.join(tempfile.mkdtemp(prefix="cr_browser_"), "opens.txt")
    try:
        def run():
            assert install.open_browser("http://127.0.0.1:9/chesscom.html?auto=1") is True
            with open(path, encoding="utf-8") as fh:
                assert fh.read().strip() == "http://127.0.0.1:9/chesscom.html?auto=1"
        with_env("CHESSREVIEW_TESTING", "1",
                 lambda: with_env(install.BROWSER_LOG_ENV, path, run))
    finally:
        import shutil

        shutil.rmtree(os.path.dirname(path), ignore_errors=True)
    print("ok  the browser setup URL is recorded when a test asks for it")


def check_setup_url_token():
    assert install.setup_url(9) == "http://127.0.0.1:9/chesscom.html?auto=1"
    assert install.setup_url(9, "a b") == \
        "http://127.0.0.1:9/chesscom.html?auto=1&token=a%20b", install.setup_url(9, "a b")
    print("ok  the setup page URL carries the session code when given")


def check_cleanup_guard():
    folder = tempfile.mkdtemp(prefix="cr_clean_")
    home = tempfile.mkdtemp(prefix="cr_home_")
    keep = os.path.join(folder, "notes.txt")
    with open(keep, "w", encoding="utf-8") as fh:
        fh.write("keep me")
    with open(os.path.join(home, "move-source.txt"), "w", encoding="utf-8") as fh:
        fh.write(keep)
    try:
        with_env("CHESSREVIEW_HOME", home, install.cleanup_once)
        assert os.path.isfile(keep), "a non-ChessReview file was deleted"
        assert not os.path.exists(os.path.join(home, "move-source.txt")), \
            "a stale cleanup marker was left behind"
    finally:
        import shutil

        shutil.rmtree(folder, ignore_errors=True)
        shutil.rmtree(home, ignore_errors=True)
    print("ok  the cleanup file cannot delete an unrelated file")


def check_cleanup_positive():
    folder = tempfile.mkdtemp(prefix="cr_clean_")
    home = tempfile.mkdtemp(prefix="cr_home_")
    source = os.path.join(folder, "ChessReview.exe")
    with open(source, "wb") as fh:
        fh.write(b"old copy")
    with open(os.path.join(home, "move-source.txt"), "w", encoding="utf-8") as fh:
        fh.write(source)
    try:
        with_env("CHESSREVIEW_HOME", home, install.cleanup_once)
        assert not os.path.exists(source), "the marked download was not removed"
        assert not os.path.exists(os.path.join(home, "move-source.txt")), \
            "the marker was left behind"
    finally:
        import shutil

        shutil.rmtree(folder, ignore_errors=True)
        shutil.rmtree(home, ignore_errors=True)
    print("ok  a marked download is removed and the marker is cleared")


def check_registry_seam():
    def run():
        expected = (r"Software\ChessReview\Sim\unit" +
                    r"\Software\Classes\chessreview")
        assert protocol._key() == expected, protocol._key()

    with_env("CHESSREVIEW_TESTING", "1",
             lambda: with_env("CHESSREVIEW_REG_ROOT",
                              r"Software\ChessReview\Sim\unit", run))

    def stray():
        assert protocol._key() == r"Software\Classes\chessreview", protocol._key()

    with_env("CHESSREVIEW_TESTING", None,
             lambda: with_env("CHESSREVIEW_REG_ROOT",
                              r"Software\ChessReview\Sim\unit", stray))
    print("ok  a test can move the HKCU link, and a stray variable cannot")


def check_dev_protocol_status():
    home = tempfile.mkdtemp(prefix="cr_proto_")
    try:
        def run():
            state = protocol.status()
            assert state["enabled"] is False, state
            assert state["registered"] is False, state
            assert "installed app" in state["error"], state
            assert state["exe"].endswith("python.exe") or state["exe"], state
        with_env("CHESSREVIEW_HOME", home, run)
    finally:
        import shutil

        shutil.rmtree(home, ignore_errors=True)
    print("ok  the status reports the running exe even in a checkout")


if __name__ == "__main__":
    check_paths()
    check_own_copy()
    check_dev_does_not_move()
    check_browser_log()
    check_setup_url_token()
    check_cleanup_guard()
    check_cleanup_positive()
    check_registry_seam()
    check_dev_protocol_status()
    print("all install checks passed")
