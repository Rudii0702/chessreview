"""Self-update from GitHub Releases.

Downloads the newest published .exe in the background, then swaps it in when the
app quits: Windows refuses to overwrite a running executable, so the swap is done
by a tiny detached script once the process is gone. Nothing is asked of the user
beyond closing the app as they normally would.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request

import store
import version

API = "https://api.github.com/repos/%s/releases/latest"
UA = "ChessReview-Updater"
CHECK_INTERVAL = 6 * 3600  # GitHub allows 60 anonymous calls an hour per IP

STATE = {"checked": 0.0, "latest": "", "available": False, "url": "", "size": 0,
         "digest": "", "notes": "", "downloaded": "", "downloading": False, "error": ""}
_lock = threading.Lock()


def _tuple(text):
    parts = []
    for piece in str(text).lstrip("vV").split("."):
        digits = "".join(ch for ch in piece if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def cleanup():
    """Remove the previous update script and any partial download."""
    folder = updates_dir()
    for name in os.listdir(folder):
        # Older updaters left an apply-update.cmd.old in this folder, so match
        # the prefix instead of one exact name.
        if name.startswith("apply-update.cmd") or name.endswith(".part"):
            try:
                os.remove(os.path.join(folder, name))
            except OSError:
                pass  # still running, or locked; next launch tries again


def updates_dir():
    path = os.path.join(store.data_dir(), "updates")
    os.makedirs(path, exist_ok=True)
    return path


def check(force=False):
    """Ask GitHub for the newest release. Cached for a few hours."""
    with _lock:
        fresh = time.time() - STATE["checked"] < CHECK_INTERVAL
        busy = STATE["downloading"]
        cached = dict(STATE)
    if not busy:
        cleanup()
    if not force and fresh and cached["checked"]:
        return cached
    repo = version.REPO
    result = dict(STATE)
    try:
        req = urllib.request.Request(API % repo, headers={
            "User-Agent": UA, "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=8) as res:
            data = json.load(res)
        tag = data.get("tag_name") or ""
        asset = next((a for a in data.get("assets", [])
                      if (a.get("name") or "").lower().endswith(".exe")), None)
        newer = bool(asset) and _tuple(tag) > _tuple(version.__version__)
        result.update({
            "checked": time.time(),
            "latest": str(tag).lstrip("vV"),
            "available": newer,
            "url": (asset or {}).get("browser_download_url", ""),
            "size": int((asset or {}).get("size") or 0),
            # GitHub reports "sha256:<hex>" for every uploaded release asset.
            "digest": str((asset or {}).get("digest") or ""),
            "notes": (data.get("body") or "")[:600],
            "error": "",
        })
    except Exception as exc:  # noqa: BLE001 - offline is normal
        result.update({"checked": time.time(), "error": str(exc)[:200],
                       "available": False})
    with _lock:
        STATE.update(result)
        return dict(STATE)


def _target_path(ver):
    return os.path.join(updates_dir(), "ChessReview-%s.exe" % (ver or "latest"))


def _wanted_sha(digest):
    """The hex sha256 from a GitHub asset digest, or "" for none.

    A digest that names another algorithm is refused instead of ignored: a
    checksum we cannot check is no checksum at all.
    """
    text = str(digest or "").strip().lower()
    if not text:
        return ""
    if not text.startswith("sha256:"):
        raise IOError("unsupported update checksum: %s" % text[:24])
    want = text.split(":", 1)[1]
    if not re.fullmatch(r"[0-9a-f]{64}", want):
        raise IOError("the update checksum was not valid")
    return want


def _file_sha(path):
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(1 << 20)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def download(url=None, size=0, digest=None):
    """Fetch the release exe. Safe to call twice; the second call is a no-op."""
    with _lock:
        if STATE["downloading"]:
            return dict(STATE)
        if STATE["downloaded"] and os.path.exists(STATE["downloaded"]):
            return dict(STATE)
        STATE["downloading"] = True
        dest = _target_path(STATE["latest"])
        url = url or STATE["url"]
        expected = size or STATE["size"]
        expected_digest = STATE["digest"] if digest is None else digest
    part = dest + ".part"
    try:
        want = _wanted_sha(expected_digest)
        hasher = hashlib.sha256()
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=60) as res, open(part, "wb") as fh:
            while True:
                chunk = res.read(1 << 20)
                if not chunk:
                    break
                hasher.update(chunk)
                fh.write(chunk)
        got = os.path.getsize(part)
        if expected and got != expected:
            raise IOError("download incomplete: %d of %d bytes" % (got, expected))
        if want and hasher.hexdigest() != want:
            raise IOError("update checksum mismatch; the download was discarded")
        os.replace(part, dest)
        with _lock:
            STATE.update({"downloaded": dest, "downloading": False, "error": ""})
    except Exception as exc:  # noqa: BLE001
        try:
            os.remove(part)
        except OSError:
            pass
        with _lock:
            STATE.update({"downloading": False, "error": str(exc)[:200]})
    return dict(STATE)


def start_download():
    threading.Thread(target=download, daemon=True).start()


def pending_update():
    """Path of a fully downloaded update, if one is waiting to be installed.

    The file is checked again before the swap: it must still have the expected
    size and, when GitHub gave one, the expected sha256 checksum.
    """
    path = STATE["downloaded"]
    if not path or not os.path.exists(path):
        return ""
    try:
        if STATE["size"] and os.path.getsize(path) != STATE["size"]:
            raise IOError("size changed after download")
        want = _wanted_sha(STATE.get("digest"))
        if want and _file_sha(path) != want:
            raise IOError("checksum changed after download")
    except Exception as exc:  # noqa: BLE001
        print("[chessreview] update rejected:", exc)
        try:
            os.remove(path)
        except OSError:
            pass
        with _lock:
            STATE.update({"downloaded": "", "error": str(exc)[:200]})
        return ""
    return path


def install_script(target, new_file, pid):
    """Write the detached swap script. Paths are baked in, so quoting is safe."""
    script = os.path.join(updates_dir(), "apply-update.cmd")
    body = [
        "@echo off",
        "setlocal",
        'set "TARGET=%s"' % target,
        'set "NEW=%s"' % new_file,
        # Wait for this exact process to exit. Backslashes are doubled so the
        # path inside the PowerShell string survives.
        'powershell -NoProfile -Command "while (Get-Process -Id %d -ErrorAction'
        ' SilentlyContinue) { Start-Sleep -Milliseconds 400 }"' % pid,
        # Copy beside the target first and only then move it into place: a disk
        # that fills up or a power cut mid-copy leaves the working exe untouched
        # and the good download intact, instead of a truncated app.
        'copy /y "%NEW%" "%TARGET%.new" >nul 2>&1',
        "if errorlevel 1 goto failed",
        'move /y "%TARGET%.new" "%TARGET%" >nul 2>&1',
        "if errorlevel 1 goto failed",
        'del "%NEW%" >nul 2>&1',
        "exit /b 0",
        ":failed",
        'del "%TARGET%.new" >nul 2>&1',
        "exit /b 1",
        # The script is not deleted from inside itself: cmd keeps reading the file
        # as it runs, and removing it makes cmd print "the batch file cannot be
        # found". It is overwritten by the next update and cleaned up on launch.
        "",
    ]
    with open(script, "w", encoding="utf-8", newline="\r\n") as fh:
        fh.write("\r\n".join(body))
    return script


def apply_on_exit():
    """Schedule the swap for when this process exits. Returns a short status."""
    new_file = pending_update()
    if not new_file:
        return "no update ready"
    if not getattr(sys, "frozen", False):
        return "development build; not replacing the running python"
    script = install_script(sys.executable, new_file, os.getpid())
    try:
        subprocess.Popen(
            ["cmd.exe", "/c", script],
            creationflags=0x08000000 | 0x00000008,  # CREATE_NO_WINDOW | DETACHED_PROCESS
            close_fds=True,
        )
    except Exception as exc:  # noqa: BLE001
        return "could not start updater: %s" % exc
    return "update queued: %s" % os.path.basename(new_file)
