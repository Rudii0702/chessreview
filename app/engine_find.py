"""Where the Stockfish binary lives, and how it gets there.

The one-file build writes every bundled file into a temp folder before Python
starts, so the raw 99 MB engine made the launch cost ~1.2 s on its own. The
engine now travels xz-compressed (71 MB: Stockfish's universal binary is
incompressible) and is decompressed once into the data folder the first time a
review needs it. Launch never touches it.

Split out of the review module so the server can report engine status without
importing chess, the engine client, the coach and the opening book.
"""
import hashlib
import os
import shutil
import subprocess
import sys

PAYLOAD_NAME = "stockfish.xz"
ENGINE_NAME = "stockfish.exe"
_CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
_VALID = {}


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


def is_stockfish(path, timeout=8):
    """True when the file answers UCI and names itself Stockfish.

    The result is cached per path, size and modification time, so a review can
    check the setting without launching the engine again. A file whose name
    does not mention Stockfish is rejected before it is started at all.
    """
    if not path or not os.path.isfile(path):
        return False
    if "stockfish" not in os.path.basename(path).lower():
        return False
    try:
        info = os.stat(path)
    except OSError:
        return False
    key = (os.path.abspath(path), info.st_size, info.st_mtime_ns)
    if key in _VALID:
        return _VALID[key]
    ok = False
    try:
        proc = subprocess.run(
            [path], input="uci\nquit\n", capture_output=True, text=True,
            timeout=timeout, creationflags=_CREATE_NO_WINDOW,
        )
        out = (proc.stdout or "").lower()
        ok = "uciok" in out and "id name" in out and "stockfish" in out
    except Exception:  # noqa: BLE001 - not a runnable engine
        ok = False
    _VALID[key] = ok
    return ok


def engine_error(path):
    """Why a custom engine path cannot be used, or "" for a real Stockfish."""
    text = str(path or "").strip().strip('"')
    if not text:
        return ""
    full = os.path.abspath(os.path.expandvars(text))
    if not os.path.isfile(full):
        return "That engine file was not found."
    if os.name == "nt" and not full.lower().endswith(".exe"):
        return "Choose a Stockfish .exe file."
    if "stockfish" not in os.path.basename(full).lower():
        return "Only a Stockfish engine can be used as the engine."
    if not is_stockfish(full):
        return "That file did not answer like Stockfish. Choose a real Stockfish engine."
    return ""


def _bundled_candidates():
    """Engine files that ship with the app or live in the source checkout."""
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.dirname(here)
    out = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        eng_dir = os.path.join(meipass, "engine")
        out.append(os.path.join(eng_dir, ENGINE_NAME))
        if os.path.isdir(eng_dir):
            for name in sorted(os.listdir(eng_dir)):
                if name.lower().endswith(".exe"):
                    out.append(os.path.join(eng_dir, name))
    for folder in (os.path.join(root, "vendor", "stockfish"), os.path.join(here, "engine")):
        if os.path.isdir(folder):
            for name in sorted(os.listdir(folder)):
                if name.lower().endswith(".exe"):
                    out.append(os.path.join(folder, name))
    return out


def find_engine(explicit=None):
    """A stockfish binary that exists on this machine, or "".

    A custom path (the setting or CHESSREVIEW_ENGINE) must prove it is really
    Stockfish: it is started with UCI commands and its id is checked, once per
    file. Bundled copies are trusted by their shipped location.
    """
    for c in (explicit, os.environ.get("CHESSREVIEW_ENGINE")):
        if c and os.path.isfile(c) and is_stockfish(c):
            return c
    for c in _bundled_candidates():
        if c and os.path.isfile(c) and "stockfish" in os.path.basename(c).lower():
            return c
    # The unpacked copy only counts when it came from the payload this build
    # ships; a different Stockfish is ignored so a caller can never quietly run
    # a stale engine.
    dest = data_engine_path()
    if _stamped(dest, payload_id()):
        return dest
    # Last resort: a stockfish on PATH, for a developer running from source.
    found = shutil.which("stockfish") or ""
    return found if found and is_stockfish(found) else ""


def _existing(explicit=None):
    """A path that exists, without starting the engine (fast startup status)."""
    for c in (explicit, os.environ.get("CHESSREVIEW_ENGINE")):
        if c and os.path.isfile(c) and "stockfish" in os.path.basename(c).lower():
            return c
    for c in _bundled_candidates():
        if c and os.path.isfile(c):
            return c
    dest = data_engine_path()
    if _stamped(dest, payload_id()):
        return dest
    return ""


def engine_status(explicit=None):
    """Path to report in the UI; does not unpack or start anything."""
    ready = _existing(explicit)
    if ready:
        return ready
    return data_engine_path() if payload_path() else ""


def payload_id():
    """What the packaged engine is: the archive's size and sha256.

    Keyed to the payload, not the app version: most releases ship the identical
    Stockfish, and re-unpacking 100 MB for a version bump is a cost with no
    benefit. build.spec writes the digest next to the archive.
    """
    payload = payload_path()
    if not payload:
        return ""
    size = os.path.getsize(payload)
    digest = ""
    try:
        with open(payload + ".id", encoding="utf-8") as fh:
            digest = fh.read().strip()
    except OSError:
        pass
    if not digest:
        # A build without the sidecar: hash both ends, which stays stable across
        # launches and costs far less than decompressing the archive.
        h = hashlib.sha256()
        with open(payload, "rb") as fh:
            h.update(fh.read(1 << 16))
            if size > (2 << 16):
                fh.seek(-(1 << 16), os.SEEK_END)
                h.update(fh.read(1 << 16))
        digest = h.hexdigest()
    return "%d-%s" % (size, digest[:16])


def _stamp_path():
    return os.path.join(os.path.dirname(data_engine_path()), "engine.id")


def _stamped(dest, ident):
    """True when the unpacked engine came from exactly this payload."""
    if not ident or not os.path.isfile(dest):
        return False
    try:
        with open(_stamp_path(), encoding="utf-8") as fh:
            return fh.read().strip() == ident
    except OSError:
        return False


def ensure_engine(explicit=None):
    """A runnable engine, decompressing the bundled copy the first time.

    The unpacked copy is stamped with the payload's identity, so a release that
    ships a newer Stockfish replaces it instead of silently using the old one,
    while a release that ships the same one keeps it. A saved engine path that
    no longer exists (for example one pointing at an old temp folder) falls back
    to the bundled engine rather than failing the review.
    """
    if explicit and os.path.isfile(explicit) and is_stockfish(explicit):
        return explicit
    dest = data_engine_path()
    ident = payload_id()
    if _stamped(dest, ident):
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
                               "set an engine path in Accounts & settings to use your own")
        # Another instance may have finished while this one was decompressing.
        if _stamped(dest, ident):
            os.remove(part)
            return dest
        try:
            os.replace(part, dest)
        except OSError:
            # Windows will not replace an exe another instance has open. If that
            # copy is this same payload it is fine to review with it.
            if not _stamped(dest, ident):
                raise
            os.remove(part)
            print("[chessreview] engine is open in another window; using it")
            return dest
        with open(_stamp_path(), "w", encoding="utf-8") as fh:
            fh.write(ident)
        try:
            os.remove(os.path.join(os.path.dirname(dest), "version.txt"))
        except OSError:
            pass  # no legacy stamp, or it is locked; harmless either way
    except BaseException:
        try:
            os.remove(part)
        except OSError:
            pass
        raise
    print("[chessreview] unpacked engine to", dest)
    return dest
