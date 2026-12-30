"""The chessreview:// link: registration, hand-off, and window focus.

A chess.com page cannot call the app directly (the local server picks a random
port, and a browser will not let a public page talk to localhost that way). A
per-user URL protocol is the reliable bridge: the page opens
``chessreview://open?url=...``, Windows starts the app with that link, and the
app either hands it to the window that is already open or starts and shows the
game itself.

Everything is under HKCU, so registering it needs no administrator rights.
"""
import ctypes
import json
import os
import sys
import urllib.request
import winreg

import store

SCHEME = "chessreview"
KEY = r"Software\Classes\chessreview"
SETTING = "chesscom.open"


def _key():
    """The association key. A test can move it under its own HKCU subtree."""
    root = ""
    if os.environ.get("CHESSREVIEW_TESTING") == "1":
        root = (os.environ.get("CHESSREVIEW_REG_ROOT") or "").strip("\\")
    return root + "\\" + KEY if root else KEY


def link_from_argv(argv):
    """The chessreview: link Windows passed us, if any."""
    for arg in argv or ():
        if arg.lower().startswith(SCHEME + ":"):
            return arg
    return None


# ---------------------------------------------------------------- hand-off

def _running_path():
    return os.path.join(store.data_dir(), "running.json")


def write_running(port, token=""):
    """Record where this instance listens and its session code for a hand-off."""
    path = _running_path()
    try:
        info = {"pid": os.getpid(), "port": int(port)}
        if token:
            info["token"] = str(token)
        with open(path + ".new", "w", encoding="utf-8") as fh:
            json.dump(info, fh)
        os.replace(path + ".new", path)
    except OSError:
        pass  # a missing hand-off file only costs one extra launch


def clear_running():
    """Remove the file only if it still belongs to this process."""
    path = _running_path()
    try:
        with open(path, encoding="utf-8") as fh:
            info = json.load(fh)
        if int(info.get("pid") or 0) == os.getpid():
            os.remove(path)
    except (OSError, ValueError, TypeError):
        pass


def handoff(link, timeout=4.0):
    """Ask an already-running ChessReview to open `link`.

    True means it accepted it and this process can exit. A stale file (the app
    was killed) or an older build without /api/open simply returns False, and
    the caller starts normally with the game loaded.
    """
    token = ""
    try:
        with open(_running_path(), encoding="utf-8") as fh:
            info = json.load(fh)
        port = int(info["port"])
        pid = int(info.get("pid") or 0)
        token = str(info.get("token") or "")
        if not 1 <= port <= 65535:
            return False
    except (OSError, ValueError, TypeError, KeyError):
        return False

    # Windows only lets a process pull itself to the front with the consent of
    # the process that launched it. This is the process the browser started, so
    # it can give that consent to the window that is about to focus itself.
    if pid:
        try:
            ctypes.windll.user32.AllowSetForegroundWindow(pid)
        except Exception:  # noqa: BLE001
            pass

    body = json.dumps({"url": link}).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-ChessReview-Token"] = token
    req = urllib.request.Request(
        "http://127.0.0.1:%d/api/open" % port, data=body,
        headers=headers, method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            if not 200 <= res.status < 300:
                return False
            answer = json.loads(res.read() or b"{}")
    except Exception:  # noqa: BLE001 - no app is a normal answer here
        return False
    # Only this app answers with a queued link. An unrelated program that has
    # since taken the stale port must not make this launch exit.
    return isinstance(answer, dict) and bool(answer.get("queued"))


def focus():
    """Bring the ChessReview window to the front if it is open.

    Deliberately matches only the app's own two window titles. A browser window
    can also be titled "ChessReview setup", and pulling that forward instead of
    the app would be worse than doing nothing.
    """
    if sys.platform != "win32":
        return
    try:
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        user32.GetWindowTextLengthW.restype = ctypes.c_int
        user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        user32.GetWindowTextW.restype = ctypes.c_int
        user32.GetForegroundWindow.restype = wintypes.HWND
        user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND,
                                                    ctypes.POINTER(wintypes.DWORD)]
        user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
        user32.AttachThreadInput.restype = wintypes.BOOL
        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.BringWindowToTop.argtypes = [wintypes.HWND]
        user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        kernel32.GetCurrentThreadId.restype = wintypes.DWORD
        found = []

        @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
        def each(hwnd, _param):
            length = user32.GetWindowTextLengthW(hwnd)
            if length:
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                if buf.value.strip() in ("Chess Review", "ChessReview"):
                    found.append(hwnd)
            return True

        user32.EnumWindows(each, 0)
        if not found:
            return
        hwnd = found[0]
        foreground = user32.GetForegroundWindow()
        foreground_thread = (user32.GetWindowThreadProcessId(foreground, None)
                             if foreground else 0)
        this_thread = kernel32.GetCurrentThreadId()
        attached = False
        if foreground_thread and foreground_thread != this_thread:
            attached = bool(user32.AttachThreadInput(
                this_thread, foreground_thread, True))
        try:
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
        finally:
            if attached:
                user32.AttachThreadInput(this_thread, foreground_thread, False)
    except Exception:  # noqa: BLE001 - focus is a nicety, never a failure
        pass


# ---------------------------------------------------------------- registry

def command_for(exe):
    """The shell command Windows runs for a link. %1 is the whole URI."""
    return '"%s" "%%1"' % exe


def _read_command():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            _key() + r"\shell\open\command") as key:
            return str(winreg.QueryValueEx(key, "")[0] or "")
    except OSError:
        return ""


def _notify_shell():
    try:
        # Tell Explorer an association changed, so a just-enabled link works
        # without waiting for a logon or a reboot.
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)
    except Exception:  # noqa: BLE001
        pass


def _install(exe):
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, _key(), 0, winreg.KEY_WRITE) as key:
        winreg.SetValueEx(key, "", 0, winreg.REG_SZ, "URL:ChessReview game")
        winreg.SetValueEx(key, "URL Protocol", 0, winreg.REG_SZ, "")
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, _key() + r"\shell\open\command",
                            0, winreg.KEY_WRITE) as key:
        winreg.SetValueEx(key, "", 0, winreg.REG_SZ, command_for(exe))
    _notify_shell()


def _delete_tree(path):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            subs = []
            index = 0
            while True:
                try:
                    subs.append(winreg.EnumKey(key, index))
                except OSError:
                    break
                index += 1
    except FileNotFoundError:
        return
    for sub in subs:
        _delete_tree(path + "\\" + sub)
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)
    except FileNotFoundError:
        pass


def _remove():
    _delete_tree(_key())
    _notify_shell()


def registered():
    """True when HKCU points at this exact exe."""
    if not getattr(sys, "frozen", False):
        return False
    return _read_command() == command_for(os.path.abspath(sys.executable))


def status():
    """The link's current state for the UI, without changing anything."""
    enabled = store.get_setting(SETTING, "0") == "1"
    exe = os.path.abspath(sys.executable)
    if not getattr(sys, "frozen", False):
        return {"enabled": enabled, "registered": False, "exe": exe,
                "error": "Only the installed app can register the chessreview: link."}
    return {"enabled": enabled, "registered": registered(), "exe": exe, "error": ""}


def apply():
    """Make HKCU match the saved setting. Returns a status dict for the UI.

    Reading the key and comparing is microseconds, so this runs on every launch
    and also repairs the link after the exe is moved or a registry cleaner
    removes it.
    """
    enabled = store.get_setting(SETTING, "0") == "1"
    exe = os.path.abspath(sys.executable)
    if not getattr(sys, "frozen", False):
        # Nothing to do while the setting is off; only warn when the user asks
        # for the link and this copy of the app cannot register it.
        return {"enabled": enabled, "registered": False, "exe": exe,
                "error": ("Only the installed app can register the chessreview: link."
                          if enabled else "")}
    try:
        current = _read_command()
        if enabled and current != command_for(exe):
            _install(exe)
        elif not enabled and current:
            _remove()
    except OSError as exc:
        return {"enabled": enabled, "registered": False, "exe": exe,
                "error": "Could not update the Windows link: %s" % exc}
    return {"enabled": enabled, "registered": registered(), "exe": exe, "error": ""}
