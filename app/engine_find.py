"""Where the Stockfish binary lives, and how it gets there.

The one-file build writes every bundled file into a temp folder before Python
starts, so a 99 MB engine made the launch cost ~1.2 s on its own. The engine now
travels xz-compressed (~30 MB) and is decompressed once into the data folder the
first time a review needs it. Launch never touches it.

Split out of the review module so the server can report engine status without
importing chess, the engine client, the coach and the opening book.
"""
import os
import shutil
import sys

PAYLOAD_NAME = "stockfish.xz"
ENGINE_NAME = "stockfish.exe"


def payload_path():
    """The compressed engine inside the bundle, if this build has one."""
    base = getattr(sys, "_MEIPASS", None)
    folder = os.path.join(base, "engine") if base else os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "engine")
    path = os.path.join(folder, PAYLOAD_NAME)
    return path if os.path.isfile(path) else ""


def data_engine_path():
    """Where the engine is unpacked for this user, once and for all."""
    import store

    return os.path.join(store.data_dir(), "engine", ENGINE_NAME)


def find_engine(explicit=None):
    candidates = []
    if explicit:
        candidates.append(explicit)
    env = os.environ.get("CHESSREVIEW_ENGINE")
    if env:
        candidates.append(env)
    candidates.append(data_engine_path())
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.dirname(here)
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        eng_dir = os.path.join(meipass, "engine")
        candidates.append(os.path.join(eng_dir, ENGINE_NAME))
        if os.path.isdir(eng_dir):
            for name in sorted(os.listdir(eng_dir)):
                if name.lower().endswith(".exe"):
                    candidates.append(os.path.join(eng_dir, name))
    for folder in (os.path.join(root, "vendor", "stockfish"), os.path.join(here, "engine")):
        if os.path.isdir(folder):
            for name in sorted(os.listdir(folder)):
                if name.lower().endswith(".exe"):
                    candidates.append(os.path.join(folder, name))
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    # Last resort: a stockfish on PATH, for a developer running from source.
    return shutil.which("stockfish") or ""


def engine_status(explicit=None):
    """Path to report in the UI; does not unpack anything."""
    ready = find_engine(explicit)
    if ready:
        return ready
    if explicit or os.environ.get("CHESSREVIEW_ENGINE"):
        return ""  # asked for a specific engine and it is not there
    return data_engine_path() if payload_path() else ""


def _stamp_path():
    return os.path.join(os.path.dirname(data_engine_path()), "version.txt")


def ensure_engine(explicit=None):
    """A runnable engine, decompressing the bundled copy the first time.

    The unpacked copy is stamped with the app version, so a release that bundles
    a newer Stockfish replaces it instead of silently using the old one.
    """
    if explicit:
        return find_engine(explicit) or ""
    if os.environ.get("CHESSREVIEW_ENGINE"):
        return find_engine(None) or ""
    import version

    dest = data_engine_path()
    if os.path.isfile(dest):
        try:
            with open(_stamp_path(), encoding="utf-8") as fh:
                built = fh.read().strip()
        except OSError:
            built = ""
        if built == version.__version__:
            return dest
    payload = payload_path()
    if not payload:
        return dest if os.path.isfile(dest) else (find_engine(None) or "")
    import lzma

    os.makedirs(os.path.dirname(dest), exist_ok=True)
    part = dest + ".part"
    try:
        with lzma.open(payload, "rb") as src, open(part, "wb") as out:
            shutil.copyfileobj(src, out, 1 << 20)
        with open(part, "rb") as fh:
            magic = fh.read(2)
        if magic != b"MZ" or os.path.getsize(part) < (20 << 20):
            raise RuntimeError("the bundled engine unpacked damaged; "
                               "set an engine path in Settings to use your own")
        os.replace(part, dest)
        with open(_stamp_path(), "w", encoding="utf-8") as fh:
            fh.write(version.__version__)
    except BaseException:
        try:
            os.remove(part)
        except OSError:
            pass
        raise
    print("[chessreview] unpacked engine to", dest)
    return dest
