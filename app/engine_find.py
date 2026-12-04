"""Where the Stockfish binary lives, and how it gets there.

The one-file build writes every bundled file into a temp folder before Python
starts, so the raw 99 MB engine made the launch cost ~1.2 s on its own. The
engine now travels xz-compressed (71 MB: Stockfish's universal binary is
incompressible) and is decompressed once into the data folder the first time a
review needs it. Launch never touches it.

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


def _candidates(explicit=None):
    candidates = []
    if explicit:
        candidates.append(explicit)
    env = os.environ.get("CHESSREVIEW_ENGINE")
    if env:
        candidates.append(env)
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
    return candidates


def find_engine(explicit=None):
    """A stockfish binary that exists on this machine, or ""."""
    for c in _candidates(explicit):
        if c and os.path.isfile(c):
            return c
    # The unpacked copy only counts for the version that produced it; anything
    # older is ignored so a caller can never quietly run a stale engine.
    dest = data_engine_path()
    if _stamped(dest, _app_version()):
        return dest
    # Last resort: a stockfish on PATH, for a developer running from source.
    return shutil.which("stockfish") or ""


def engine_status(explicit=None):
    """Path to report in the UI; does not unpack anything."""
    ready = find_engine(explicit)
    if ready:
        return ready
    return data_engine_path() if payload_path() else ""


def _app_version():
    import version

    return version.__version__


def _stamp_path():
    return os.path.join(os.path.dirname(data_engine_path()), "version.txt")


def _stamped(dest, app_version):
    """True when this unpacked engine belongs to the running app version."""
    if not os.path.isfile(dest):
        return False
    try:
        with open(_stamp_path(), encoding="utf-8") as fh:
            return fh.read().strip() == app_version
    except OSError:
        return False


def ensure_engine(explicit=None):
    """A runnable engine, decompressing the bundled copy the first time.

    The unpacked copy is stamped with the app version, so a release that bundles
    a newer Stockfish replaces it instead of silently using the old one. A saved
    engine path that no longer exists (for example one pointing at an old temp
    folder) falls back to the bundled engine rather than failing the review.
    """
    if explicit and os.path.isfile(explicit):
        return explicit
    app_version = _app_version()
    dest = data_engine_path()
    if _stamped(dest, app_version):
        return dest
    payload = payload_path()
    if not payload:
        return find_engine(None) or ""
    import lzma

    os.makedirs(os.path.dirname(dest), exist_ok=True)
    # A pid-unique temp name: two instances must never write the same part file.
    part = "%s.%d.part" % (dest, os.getpid())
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
            fh.write(app_version)
    except BaseException:
        try:
            os.remove(part)
        except OSError:
            pass
        raise
    print("[chessreview] unpacked engine to", dest)
    return dest
