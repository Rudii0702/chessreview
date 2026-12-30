"""Local HTTP API + static asset server for ChessReview."""
import hashlib
import io
import json
import os
import posixpath
import re
import secrets
import sqlite3
import tempfile
import threading
import time
import traceback
import urllib.parse
import uuid
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# Only modules that are cheap to import live up here: everything the server
# needs at launch, and nothing it only needs once a game is reviewed or synced.
# `analyze` and `sync` pull in chess, the engine client and the opening book, so
# they are imported inside the handlers that use them instead.
import install
import labels
import protocol
import store
import timing
import update
import version
from engine_find import engine_error, engine_status, ensure_engine, find_engine, payload_path
from errors import Cancelled, SyncError

timing.mark("server imported")

ASSET_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")

MIME = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".woff2": "font/woff2",
    ".tsv": "text/tab-separated-values; charset=utf-8",
    ".ico": "image/x-icon",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
}

JOBS = {}
JOBS_LOCK = threading.Lock()
ACTIVE = {"job": None}
LAST_PING = {"t": None}
CANCEL = {"flag": False}
# A random per-launch code protects the local API from other websites. The app
# window gets it in its first URL; hand-offs read it from running.json.
SESSION = {"token": secrets.token_urlsafe(24)}


def set_asset_dir(path):
    global ASSET_DIR
    ASSET_DIR = path


# ---------------------------------------------------------------- helpers

BOARD_THEMES = {"green", "blue", "walnut", "purple", "ice", "contrast"}
CLOCK_RE = re.compile(r"\[%clk\s+([0-9]+(?::[0-9]+){1,2}(?:\.[0-9]+)?)\]")
CLASSIC_SET = "classic"
DEFAULT_PIECE_SET = "chessnut"
_SET_CACHE = {"root": None, "sets": None}


def piece_sets():
    """Every complete piece set under assets/pieces, plus the flat classic one.

    Discovered from disk, so adding a theme is just dropping its folder in:
    twelve <colour><piece>.svg files and it shows up in Settings.
    """
    root = os.path.join(ASSET_DIR, "pieces")
    if _SET_CACHE["root"] == root and _SET_CACHE["sets"] is not None:
        return _SET_CACHE["sets"]
    found = {CLASSIC_SET}
    try:
        for name in os.listdir(root):
            folder = os.path.join(root, name)
            if not os.path.isdir(folder):
                continue
            needed = [colour + piece + ".svg" for colour in "wb" for piece in "KQRBNP"]
            if all(os.path.isfile(os.path.join(folder, n)) for n in needed):
                found.add(name)
    except OSError:
        pass
    _SET_CACHE["root"] = root
    _SET_CACHE["sets"] = found
    return found
BACKDROPS = {"default", "felt", "slate", "wood", "mist"}

DEFAULT_DEPTH = 18
_MIGRATED = {"done": False}


def _migrate():
    """One-time bump of the old 14 default to the new deeper default.

    Anyone who deliberately picked 14 later will store 14 again and keep it.
    """
    if _MIGRATED["done"]:
        return
    _MIGRATED["done"] = True
    if not store.get_setting("depth.v2"):
        if (store.get_setting("depth") or "14") == "14":
            store.set_setting("depth", str(DEFAULT_DEPTH))
        store.set_setting("depth.v2", "1")


def _settings():
    _migrate()
    return {
        "chesscom": store.get_setting("player.chesscom", "") or "",
        "lichess": store.get_setting("player.lichess", "") or "",
        "depth": int(store.get_setting("depth", str(DEFAULT_DEPTH)) or DEFAULT_DEPTH),
        "theme": "dark" if store.get_setting("theme", "light") == "dark" else "light",
        "boardTheme": store.get_setting("boardTheme", "green") if store.get_setting(
            "boardTheme", "green") in BOARD_THEMES else "green",
        "pieceSet": store.get_setting("pieceSet", DEFAULT_PIECE_SET)
        if store.get_setting("pieceSet", DEFAULT_PIECE_SET) in piece_sets() else DEFAULT_PIECE_SET,
        "bg": store.get_setting("bg", "default") if store.get_setting(
            "bg", "default") in BACKDROPS else "default",
        "enginePath": store.get_setting("enginePath", "") or "",
        "performance": (store.get_setting("performance", "")
                        if store.get_setting("performance", "") in labels.PERFORMANCE_MODES
                        else labels.default_performance()),
        "chesscomOpen": store.get_setting(protocol.SETTING, "0") == "1",
        "chesscomLink": protocol.status(),
    }


def _clock_seconds(comment):
    """Seconds left from a PGN clock comment like [%clk 0:04:58.5], or None."""
    match = CLOCK_RE.search(comment or "")
    if not match:
        return None
    try:
        total = 0.0
        for part in match.group(1).split(":"):
            total = total * 60 + float(part)
        return round(total, 1)
    except ValueError:
        return None


def _game_moves(pgn_text):
    """SAN/UCI/FEN and clock left for every ply, so the board works before analysis."""
    import chess.pgn

    game = chess.pgn.read_game(io.StringIO(pgn_text or ""))
    if game is None:
        return {"startFen": "", "moves": []}
    board = game.board()
    start = board.fen()
    moves = []
    node = game
    while node.variations:
        node = node.variations[0]
        move = node.move
        try:
            san = board.san(move)
        except ValueError:
            break
        board.push(move)
        moves.append({"san": san, "uci": move.uci(), "fen": board.fen(),
                      "clock": _clock_seconds(node.comment)})
    return {"startFen": start, "moves": moves}


def _legal_payload(fen):
    """Every legal move from a position, for trying another move on the board."""
    import chess

    if not isinstance(fen, str) or not fen or len(fen) > 160:
        raise ValueError("That position was not valid.")
    try:
        board = chess.Board(fen)
    except ValueError:
        raise ValueError("That position was not valid.")
    if not board.is_valid():
        raise ValueError("That position is not a legal chess position.")
    promo = {chess.QUEEN: "q", chess.ROOK: "r", chess.BISHOP: "b", chess.KNIGHT: "n"}
    moves = []
    for move in board.legal_moves:
        moves.append({
            "uci": move.uci(),
            "from": chess.square_name(move.from_square),
            "to": chess.square_name(move.to_square),
            "san": board.san(move),
            "promotion": promo.get(move.promotion, ""),
            "capture": board.is_capture(move),
        })
    moves.sort(key=lambda item: item["uci"])
    return {"fen": board.fen(),
            "turn": "white" if board.turn == chess.WHITE else "black",
            "moves": moves}


def _engine_info():
    # engine_status never unpacks: the bundled engine is decompressed on the first
    # review, not while the window is opening.
    path = engine_status(_settings().get("enginePath") or None)
    return {"path": path or "", "found": bool(path)}


def _sync(site, max_games):
    import sync

    username = _settings().get(site) or ""
    if not username:
        raise SyncError("Add your %s username first." %
                        ("chess.com" if site == "chesscom" else "lichess"))
    games = sync.fetch(site, username, max_games=max_games)
    added = store.upsert_games(games)
    store.save_player(site, username)
    return {"added": added, "fetched": len(games)}


# Background sync, so a game finished while the app is open shows up without
# anyone pressing Sync. The UI watches `seq` on its existing heartbeat.
AUTOSYNC_INTERVAL = 60.0
AUTOSYNC = {"seq": 0, "added": 0, "at": 0.0, "error": ""}
AUTOSYNC_LOCK = threading.Lock()


def autosync_pass(max_games=32):
    """One quiet sweep over every configured site. Never raises."""
    if not AUTOSYNC_LOCK.acquire(blocking=False):
        return 0  # a pass is already running
    try:
        cfg = _settings()
        sites = [s for s in ("chesscom", "lichess") if (cfg.get(s) or "").strip()]
        if not sites:
            return 0
        added = 0
        for site in sites:
            try:
                added += _sync(site, max_games).get("added", 0)
            except Exception as exc:  # noqa: BLE001 - offline is normal, keep going
                AUTOSYNC["error"] = str(exc)[:160]
                print("[chessreview] auto-sync %s: %s" % (site, exc))
        AUTOSYNC["at"] = time.time()
        if added:
            AUTOSYNC["seq"] += 1
            AUTOSYNC["added"] = added
            print("[chessreview] auto-sync added %d game(s)" % added)
        return added
    finally:
        AUTOSYNC_LOCK.release()


def start_autosync(first=4.0, interval=AUTOSYNC_INTERVAL):
    """Sync once shortly after launch, then keep polling in the background."""
    def loop():
        time.sleep(first)
        # Runs until the process exits: this is a daemon thread, so it is killed
        # with the app rather than needing its own shutdown handshake.
        while True:
            wait = interval
            try:
                autosync_pass()
            except Exception:  # noqa: BLE001
                traceback.print_exc()
            if AUTOSYNC["error"]:
                # a site that just failed is not worth asking again in a minute
                wait = max(interval, 300.0)
                AUTOSYNC["error"] = ""
            time.sleep(wait)

    thread = threading.Thread(target=loop, daemon=True)
    thread.start()
    return thread


def _run_job(job_id, game_id, depth, engine_path, performance):
    import analyze

    job = JOBS[job_id]
    try:
        game = store.get_game(game_id)
        if not game:
            raise RuntimeError("Game not found.")
        # First review after an install or update unpacks the bundled engine
        # (~100 MB, a few seconds) instead of paying for it on every launch.
        # Say what is happening: otherwise the progress panel looks stuck.
        engine_path = engine_path or None
        if payload_path() and not find_engine(engine_path):
            job.update(note="Preparing Stockfish \u2014 one-time setup, about 100 MB\u2026")
        engine_path = ensure_engine(engine_path) or None
        job.update(note="")

        # A stopped review keeps the positions it finished. Resume only when
        # the depth and the game's PGN are still the same.
        pgn_key = hashlib.sha1((game.get("pgn") or "").encode("utf-8")).hexdigest()
        partial = store.get_partial(game_id, depth, pgn_key)
        saved = partial["raw"] if partial else None

        def keep_partial(raw):
            try:
                store.save_partial(game_id, depth, pgn_key, raw)
            except Exception:  # noqa: BLE001 - a checkpoint must not hide the stop
                traceback.print_exc()

        report = analyze.review_game(
            game["pgn"], depth=depth, engine_path=engine_path,
            workers=analyze.review_workers(performance),
            progress=lambda done, total: job.update(done=done, total=total),
            cancel=lambda: CANCEL["flag"],
            saved=saved, on_partial=keep_partial,
        )
        store.save_analysis(game_id, report, depth)
        store.delete_partial(game_id)
        job.update(status="done", report=report, done=job.get("total", 0))
    except Cancelled:
        job.update(status="cancelled")
    except Exception as exc:  # noqa: BLE001
        traceback.print_exc()
        job.update(status="error", error=str(exc) or exc.__class__.__name__)
    finally:
        with JOBS_LOCK:
            if ACTIVE["job"] == job_id:
                ACTIVE["job"] = None
        CANCEL["flag"] = False


# A game opened from a chessreview: link. The UI sees the sequence number on
# its next heartbeat and loads the game; an error travels the same way so a
# bad link says why instead of silently doing nothing.
OPEN = {"seq": 0, "id": "", "error": ""}
OPEN_LOCK = threading.Lock()

# When the Setup button opens the page, the first-launch thread must not open a
# second tab. Both run in this process, so a timestamp is enough.
SETUP_OPENED = {"t": 0.0}


def _bump_open(game_id="", error=""):
    with OPEN_LOCK:
        OPEN["seq"] += 1
        OPEN["id"] = game_id
        OPEN["error"] = error


def _open_state():
    with OPEN_LOCK:
        return dict(OPEN)


def _open_worker(link, sample=False):
    import opener

    # The browser started this hand-off, so the window can come forward while
    # the game is still being fetched.
    protocol.focus()
    try:
        target = opener.parse(link)
        site = target.get("site") or "chesscom"
        game = opener.fetch(target, username=_settings().get(site) or "")
        store.upsert_games([game])
        # A real game from the browser proves the button or bookmark works, so
        # the setup page does not need its one reminder. The setup page's own
        # sample game proves the link, not the button, so it does not count.
        if not sample:
            store.set_setting("setup.done", "1")
        _bump_open(game["id"])
        print("[chessreview] opened from link:", game["id"])
    except Exception as exc:  # noqa: BLE001 - the UI shows the reason
        traceback.print_exc()
        _bump_open("", str(exc) or exc.__class__.__name__)
        print("[chessreview] link open failed:", exc)


def start_open(link):
    """Queue a game from a link: validate now, fetch in the background."""
    import opener

    try:
        target = opener.parse(link)
    except Exception as exc:  # noqa: BLE001
        _bump_open("", str(exc))
        return False, str(exc)
    # The setup page's Test the link button opens game 42. It proves the
    # Windows link, not that the button is installed, so it must not cancel
    # the one setup reminder.
    sample = target.get("site") == "chesscom" and target.get("id") == "42"
    threading.Thread(target=_open_worker, args=(link, sample), daemon=True).start()
    return True, ""


# A queue of games to review one after another in the background. It reuses
# the normal job machinery, so cancel/resume and saved partials keep working.
QUEUE_LOCK = threading.RLock()
QUEUE = {"running": False, "paused": False, "stop": False, "ids": [], "depth": DEFAULT_DEPTH,
         "total": 0, "done": 0, "current": "", "last": "", "lastStatus": "",
         "error": "", "seq": 0, "mode": "unreviewed"}


def _queue_state():
    with QUEUE_LOCK:
        state = {key: QUEUE[key] for key in ("running", "paused", "total", "done", "current",
                                             "last", "lastStatus", "error", "seq", "mode")}
        state["paused"] = bool(QUEUE["paused"] and (QUEUE["ids"] or QUEUE["running"]))
        state["remaining"] = len(QUEUE["ids"]) + (1 if QUEUE["running"] and QUEUE["current"] else 0)
    try:
        state["unreviewed"] = store.count_games(reviewed="no")
        state["old"] = store.count_games(reviewed="old")
    except Exception:  # noqa: BLE001 - counts are only labels
        state["unreviewed"] = 0
        state["old"] = 0
    return state


def _queue_worker(depth):
    while True:
        with QUEUE_LOCK:
            if QUEUE["stop"] or QUEUE["paused"] or not QUEUE["ids"]:
                QUEUE["running"] = False
                QUEUE["current"] = ""
                if QUEUE["stop"]:
                    QUEUE["ids"] = []
                return
            game_id = QUEUE["ids"].pop(0)
            QUEUE["current"] = game_id
        # A manual review may still be winding down; wait for it first.
        for _ in range(240):
            with JOBS_LOCK:
                active = ACTIVE["job"]
                busy = bool(active and (JOBS.get(active) or {}).get("status") == "running")
            if not busy:
                break
            time.sleep(0.25)
        try:
            job_id = _analyse({"id": game_id, "depth": depth}, from_queue=True)["job"]
        except Exception as exc:  # noqa: BLE001 - keep the queue alive
            with QUEUE_LOCK:
                QUEUE.update({"done": QUEUE["done"] + 1, "last": game_id,
                              "lastStatus": "error", "error": str(exc)[:200],
                              "seq": QUEUE["seq"] + 1})
            continue
        status, error = "error", ""
        while True:
            time.sleep(0.25)
            job = JOBS.get(job_id) or {}
            if job.get("status") != "running":
                status = job.get("status") or "error"
                error = str(job.get("error") or "")
                break
        with QUEUE_LOCK:
            QUEUE.update({"done": QUEUE["done"] + 1, "last": game_id,
                          "lastStatus": status, "seq": QUEUE["seq"] + 1})
            if status == "error":
                QUEUE["error"] = error[:200] or "Review failed."
            if status == "cancelled":
                QUEUE.update({"paused": True, "running": False, "current": ""})
                return
            if not QUEUE["ids"]:
                QUEUE.update({"running": False, "current": ""})
                return


def _queue_start(mode="unreviewed", depth=None):
    with JOBS_LOCK:
        active = ACTIVE["job"]
        if active and (JOBS.get(active) or {}).get("status") == "running":
            raise RuntimeError("A review is already running. Wait for it to finish or cancel it first.")
    mode = "old" if mode == "old" else "unreviewed"
    settings = _settings()
    try:
        depth = int(depth or settings["depth"])
    except (TypeError, ValueError):
        depth = int(settings["depth"])
    depth = max(6, min(labels.MAX_DEPTH, depth))
    with QUEUE_LOCK:
        if QUEUE["running"]:
            raise RuntimeError("The review queue is already running.")
        if QUEUE["paused"] and QUEUE["ids"]:
            QUEUE.update({"paused": False, "stop": False, "error": "", "running": True,
                          "depth": depth})
        else:
            rows = store.list_games(reviewed=("old" if mode == "old" else "no"), limit=1000)
            game_ids = [row["id"] for row in rows]
            QUEUE.update({"paused": False, "stop": False, "ids": game_ids,
                          "total": len(game_ids), "done": 0, "current": "", "last": "",
                          "lastStatus": "", "error": "", "mode": mode, "depth": depth})
            if not game_ids:
                QUEUE["running"] = False
                return {"started": False, **_queue_state()}
            QUEUE.update({"running": True, "seq": QUEUE["seq"] + 1})
    threading.Thread(target=_queue_worker, args=(depth,), daemon=True).start()
    return {"started": True, **_queue_state()}


def _queue_pause(paused):
    paused = bool(paused)
    start_worker, depth = False, QUEUE["depth"]
    with QUEUE_LOCK:
        if not QUEUE["running"] and not QUEUE["ids"]:
            return _queue_state()
        if paused:
            QUEUE["paused"] = True
        else:
            QUEUE["paused"] = False
            QUEUE["stop"] = False
            if not QUEUE["running"] and QUEUE["ids"]:
                QUEUE["running"] = True
                start_worker = True
                depth = QUEUE["depth"]
    if start_worker:
        threading.Thread(target=_queue_worker, args=(depth,), daemon=True).start()
    return _queue_state()


def _queue_stop():
    with QUEUE_LOCK:
        QUEUE.update({"stop": True, "paused": False, "ids": [], "running": False, "current": ""})
    CANCEL["flag"] = True
    with JOBS_LOCK:
        active = ACTIVE["job"]
        busy = bool(active and (JOBS.get(active) or {}).get("status") == "running")
    if not busy:
        CANCEL["flag"] = False
        with QUEUE_LOCK:
            QUEUE["stop"] = False
    return _queue_state()


def _analyse(body, from_queue=False):
    game_id = body.get("id")
    if not game_id:
        raise ValueError("missing id")
    with QUEUE_LOCK:
        queue_running = QUEUE["running"] and not from_queue
    if queue_running:
        raise RuntimeError("The review queue is running. Pause or stop it first.")
    with JOBS_LOCK:
        if ACTIVE["job"]:
            other = JOBS.get(ACTIVE["job"], {})
            if other.get("status") == "running":
                raise RuntimeError("An analysis is already running. Wait for it to finish.")
        job_id = uuid.uuid4().hex
        depth = int(body.get("depth") or _settings()["depth"])
        depth = max(6, min(labels.MAX_DEPTH, depth))
        JOBS[job_id] = {"status": "running", "done": 0, "total": 0, "gameId": game_id,
                        "depth": depth, "error": None}
        ACTIVE["job"] = job_id
    CANCEL["flag"] = False
    settings = _settings()
    thread = threading.Thread(
        target=_run_job,
        args=(job_id, game_id, depth, settings.get("enginePath"),
              settings.get("performance")),
        daemon=True,
    )
    thread.start()
    return {"job": job_id}


# ---------------------------------------------------------------- handler

class Handler(BaseHTTPRequestHandler):
    server_version = "ChessReview"

    def log_message(self, fmt, *args):  # quieter log
        pass

    # -- plumbing --------------------------------------------------
    def _send(self, code, body, ctype="application/json; charset=utf-8", cache="no-store",
              headers=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode("utf-8")
        elif isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, code, payload):
        self._send(code, payload)

    def _drain(self):
        """Read and drop a refused request body so Windows does not reset it."""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return
        if 0 < length <= 10_000_000:
            try:
                self.rfile.read(length)
            except OSError:
                pass

    def _body(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return {}
        if length <= 0:
            return {}
        if length > 45_000_000:
            raise ValueError("That request was too large.")
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except ValueError:
            return {}

    def _raw_body(self, limit):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise ValueError("Bad request size.")
        if length <= 0:
            raise ValueError("That backup file was empty.")
        if length > limit:
            raise ValueError("That backup file is too large.")
        return self.rfile.read(length)

    # -- request safety --------------------------------------------
    def _client_ok(self):
        addr = self.client_address[0] if self.client_address else ""
        return addr in ("127.0.0.1", "::1", "::ffff:127.0.0.1")

    def _host_ok(self):
        """Reject DNS-rebinding Host names; only the loopback address is ours."""
        port = self.server.server_address[1]
        host = (self.headers.get("Host") or "").strip().lower()
        return host in ("127.0.0.1:%d" % port, "localhost:%d" % port, "[::1]:%d" % port)

    def _origin_ok(self):
        """A browser request must come from this app's own page, not another site."""
        port = self.server.server_address[1]
        origin = (self.headers.get("Origin") or "").strip().lower()
        if origin and origin not in ("http://127.0.0.1:%d" % port,
                                     "http://localhost:%d" % port):
            return False
        referer = (self.headers.get("Referer") or "").strip()
        if referer and not origin:
            parts = urllib.parse.urlsplit(referer)
            try:
                ref_port = parts.port
            except ValueError:
                ref_port = None
            if (parts.scheme != "http" or (parts.hostname or "").lower() not in ("127.0.0.1", "localhost")
                    or ref_port != port):
                return False
        site = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
        if site and site not in ("same-origin", "none"):
            return False
        return True

    def _authed(self):
        """True with this launch's session code, as a header or the page cookie."""
        token = SESSION["token"]
        given = self.headers.get("X-ChessReview-Token") or ""
        if given and secrets.compare_digest(given, token):
            return True
        cookie = self.headers.get("Cookie") or ""
        for part in cookie.split(";"):
            name, _, value = part.strip().partition("=")
            if name == "cr_session" and secrets.compare_digest(value, token):
                return True
        return False

    def _static(self, path, headers=None):
        if path in ("/", ""):
            path = "/index.html"
        rel = posixpath.normpath(urllib.parse.unquote(path)).lstrip("/")
        if rel.startswith(".."):
            self._send(403, "forbidden", "text/plain")
            return
        root = os.path.abspath(ASSET_DIR)
        full = os.path.abspath(os.path.join(root, rel.replace("/", os.sep)))
        # A request like /C:/Windows/win.ini joins to an absolute path outside
        # the assets folder, so confirm the resolved file is still inside it.
        try:
            inside = os.path.commonpath([root, full])
        except ValueError:  # different drives
            inside = ""
        if os.path.normcase(inside) != os.path.normcase(root):
            self._send(403, "forbidden", "text/plain")
            return
        if not os.path.isfile(full):
            self._send(404, "not found", "text/plain")
            return
        ext = os.path.splitext(full)[1].lower()
        with open(full, "rb") as fh:
            data = fh.read()
        self._send(200, data, MIME.get(ext, "application/octet-stream"),
                   cache="no-cache" if ext in (".html", ".js", ".css") else "max-age=86400",
                   headers=headers)

    # -- backup / restore -----------------------------------------
    def _backup(self):
        fd, tmp = tempfile.mkstemp(suffix=".db", prefix="cr_backup_")
        os.close(fd)
        try:
            store.backup_to(tmp)
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.write(tmp, "chessreview.db")
                zf.writestr("meta.json", json.dumps({
                    "version": version.__version__, "created_at": int(time.time())}))
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass
        stem = time.strftime("ChessReview-backup-%Y%m%d")
        return self._send(200, buf.getvalue(), "application/zip",
                          headers={"Content-Disposition": 'attachment; filename="%s.zip"' % stem})

    def _restore(self):
        with JOBS_LOCK:
            active = ACTIVE["job"]
            busy = bool(active and (JOBS.get(active) or {}).get("status") == "running")
        with QUEUE_LOCK:
            queue_busy = QUEUE["running"]
        if busy or queue_busy:
            self._drain()
            return self._json(400, {"error": "Wait for the running review to finish before restoring."})
        try:
            raw = self._raw_body(250_000_000)
            with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                try:
                    info = zf.getinfo("chessreview.db")
                except KeyError:
                    return self._json(400, {"error": "That zip does not contain a ChessReview backup."})
                if info.file_size > 250_000_000:
                    return self._json(400, {"error": "That backup is too large."})
                data = zf.read(info)
        except (zipfile.BadZipFile, ValueError, OSError) as exc:
            return self._json(400, {"error": str(exc) or "That backup could not be read."})
        fd, tmp = tempfile.mkstemp(suffix=".db", prefix="cr_restore_")
        os.close(fd)
        try:
            with open(tmp, "wb") as fh:
                fh.write(data)
            conn = sqlite3.connect(tmp)
            try:
                ok = conn.execute("PRAGMA integrity_check").fetchone()[0]
                tables = {r[0] for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'")}
            finally:
                conn.close()
            if ok != "ok" or not {"games", "analyses"} <= tables:
                return self._json(400, {"error": "That file is not a valid ChessReview backup."})
            try:
                store.backup_to(store.db_path() + ".before-restore")
            except Exception:  # noqa: BLE001 - the safety copy is best effort
                pass
            store.restore_from(tmp)
            return self._json(200, {"ok": True, "games": store.count_games()})
        except sqlite3.DatabaseError:
            return self._json(400, {"error": "That file is not a valid ChessReview backup."})
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass

    # -- routes ----------------------------------------------------
    def do_GET(self):
        parsed = urllib.parse.urlsplit(self.path)
        path, query = parsed.path, urllib.parse.parse_qs(parsed.query)
        try:
            if not self._client_ok() or not self._host_ok():
                return self._json(403, {"error": "Forbidden."})
            if path in ("/", "/index.html", "/chesscom.html"):
                page = "/index.html" if path in ("/", "") else path
                given = (query.get("token") or [""])[0]
                token = SESSION["token"]
                if given and secrets.compare_digest(given, token):
                    cookie = "cr_session=%s; Path=/; HttpOnly; SameSite=Strict" % token
                    return self._static(page, headers={"Set-Cookie": cookie})
                if self._authed():
                    return self._static(page)
                return self._send(403, "Open ChessReview from the app window.",
                                  "text/plain; charset=utf-8")
            if path.startswith("/api/"):
                if not self._authed() or not self._origin_ok():
                    return self._json(403, {"error": "Unauthorized. Open ChessReview from the app window."})
            if path == "/api/bootstrap":
                store.init()
                opened = _open_state()
                return self._json(200, {
                    "settings": _settings(),
                    "players": store.get_players(),
                    "games": store.list_games(limit=200),
                    "gamesTotal": store.count_games(),
                    "engine": _engine_info(),
                    "pieceSets": sorted(piece_sets()),
                    "classOrder": labels.CLASS_ORDER,
                    "classLabel": labels.CLASS_LABEL,
                    "version": version.__version__,
                    "syncSeq": AUTOSYNC["seq"],
                    "openSeq": opened["seq"],
                    "openGame": opened["id"],
                    "openError": opened["error"],
                    "queue": _queue_state(),
                })
            if path == "/api/games":
                def one(name):
                    return (query.get(name) or [""])[0]
                try:
                    limit = max(1, min(500, int(one("limit") or 100)))
                    offset = max(0, int(one("offset") or 0))
                except ValueError:
                    return self._json(400, {"error": "Bad page."})
                filters = {
                    "site": one("site") or None,
                    "query": one("q").strip() or None,
                    "result": one("result") or None,
                    "color": one("color") or None,
                    "time_class": one("time") or None,
                    "reviewed": one("reviewed") or None,
                }
                games = store.list_games(limit=limit, offset=offset, **filters)
                total = store.count_games(**filters)
                return self._json(200, {"games": games, "total": total,
                                        "hasMore": offset + len(games) < total})
            if path == "/api/stats":
                import stats

                try:
                    last_n = int(query.get("games", ["0"])[0] or 0)
                except ValueError:
                    last_n = 0
                if last_n not in (0, 10, 30, 100):
                    last_n = 0
                site = (query.get("site", ["all"])[0] or "all").strip()
                if site not in ("all", "chesscom", "lichess", "import"):
                    site = "all"
                return self._json(200, stats.build_progress_from_entries(
                    store.list_progress_entries(), last_n=last_n, site=site))
            if path == "/api/puzzles":
                import stats

                items = store.list_puzzle_items()
                results = store.get_puzzle_results()
                puzzles = stats.build_puzzles_from_items(items, results=results)
                return self._json(200, {
                    "puzzles": puzzles,
                    "due": sum(1 for p in puzzles if p.get("due")),
                    "practised": sum(1 for p in puzzles if p.get("practised")),
                })
            if path == "/api/practice/openings":
                import stats

                return self._json(200, stats.build_opening_drills(store.list_review_rows()))
            if path == "/api/backup":
                return self._backup()
            if path == "/api/queue/status":
                return self._json(200, _queue_state())
            if path == "/api/export":
                game = store.get_game(query.get("id", [""])[0])
                if not game:
                    return self._json(404, {"error": "Game not found."})
                if not game.get("analysis"):
                    return self._json(400, {"error": "Analyze the game first, then export it."})
                import pgnio

                try:
                    text = pgnio.annotate_pgn(game, game.get("analysis"), version.__version__)
                except ValueError as exc:
                    return self._json(400, {"error": str(exc)})
                stem = "%s vs %s" % (game.get("white") or "White", game.get("black") or "Black")
                stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("_-")[:80] or "game"
                return self._send(
                    200, text, "application/x-chess-pgn; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="%s.pgn"' % stem})
            if path == "/api/chesscom/status":
                return self._json(200, dict(
                    protocol.status(), version=version.__version__))
            if path == "/api/update":
                return self._json(200, update.check(force="force=1" in self.path))
            if path == "/api/update/download":
                update.start_download()
                return self._json(200, update.STATE)
            if path == "/api/game":
                game = store.get_game(query.get("id", [""])[0])
                if not game:
                    return self._json(404, {"error": "Game not found."})
                if game.get("analysis"):
                    # Reviews saved before engine lines recorded their squares still
                    # work: the arrows are recovered from the PGN on load.
                    import analyze

                    analyze.backfill_line_squares(game["analysis"], game.get("pgn") or "")
                game.update(_game_moves(game.get("pgn")))
                return self._json(200, game)
            if path == "/api/line":
                game = store.get_game(query.get("id", [""])[0])
                if not game:
                    return self._json(404, {"error": "Game not found."})
                try:
                    ply = int(query.get("ply", ["0"])[0])
                except ValueError:
                    return self._json(400, {"error": "Bad ply."})
                analysis = game.get("analysis") or {}
                if analysis:
                    import analyze

                    analyze.backfill_line_squares(analysis, game.get("pgn") or "")
                entries = analysis.get("moves") or []
                if not 1 <= ply <= len(entries):
                    return self._json(404, {"error": "No engine line here."})
                line = ((entries[ply - 1].get("coach") or {}).get("notes") or {}).get("line") or []
                if not line:
                    return self._json(404, {"error": "No engine line here."})
                import chess

                played = _game_moves(game.get("pgn"))
                positions = [played["startFen"]] + [m["fen"] for m in played["moves"]]
                if ply - 1 >= len(positions):
                    return self._json(404, {"error": "No engine line here."})
                board = chess.Board(positions[ply - 1])
                fens = [board.fen()]
                for step in line:
                    try:
                        board.push(chess.Move.from_uci(step["uci"]))
                    except (KeyError, ValueError, AssertionError):
                        break
                    fens.append(board.fen())
                return self._json(200, {"fens": fens})
            if path == "/api/legal":
                try:
                    return self._json(200, _legal_payload(query.get("fen", [""])[0]))
                except ValueError as exc:
                    return self._json(400, {"error": str(exc)})
            if path == "/api/job":
                job = JOBS.get(query.get("id", [""])[0])
                if not job:
                    return self._json(404, {"error": "Unknown job."})
                payload = {k: v for k, v in job.items() if k != "report"}
                if job.get("status") == "done" and job.get("report"):
                    payload["report"] = job["report"]
                return self._json(200, payload)
            if path.startswith("/api/"):
                return self._json(404, {"error": "Unknown endpoint."})
            return self._static(path)
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            return self._json(500, {"error": str(exc)})

    def do_POST(self):
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path
        try:
            if not self._client_ok() or not self._host_ok():
                self._drain()
                return self._json(403, {"error": "Forbidden."})
            if not self._authed() or not self._origin_ok():
                self._drain()
                return self._json(403, {"error": "Unauthorized. Open ChessReview from the app window."})
            if path == "/api/restore":
                return self._restore()
            body = self._body()
            if path == "/api/settings":
                if "enginePath" in body:
                    problem = engine_error(body.get("enginePath"))
                    if problem:
                        return self._json(400, {"error": problem})
                for key in ("chesscom", "lichess"):
                    if key in body:
                        value = (body.get(key) or "").strip()
                        if value:
                            store.save_player(key, value)
                        else:
                            store.set_setting("player." + key, "")
                if "depth" in body:
                    store.set_setting("depth", max(6, min(labels.MAX_DEPTH,
                                                          int(body["depth"] or DEFAULT_DEPTH))))
                if "theme" in body:
                    store.set_setting("theme", "dark" if body.get("theme") == "dark" else "light")
                if "boardTheme" in body and body.get("boardTheme") in BOARD_THEMES:
                    store.set_setting("boardTheme", body["boardTheme"])
                if "pieceSet" in body and body.get("pieceSet") in piece_sets():
                    store.set_setting("pieceSet", body["pieceSet"])
                if "bg" in body and body.get("bg") in BACKDROPS:
                    store.set_setting("bg", body["bg"])
                if "enginePath" in body:
                    store.set_setting("enginePath", (body.get("enginePath") or "").strip())
                if "performance" in body and body.get("performance") in labels.PERFORMANCE_MODES:
                    store.set_setting("performance", body["performance"])
                if "chesscomOpen" in body:
                    store.set_setting(protocol.SETTING,
                                      "1" if body.get("chesscomOpen") else "0")
                result = {"engine": _engine_info()}
                if "chesscomOpen" in body:
                    # Turning this on registers the per-user chessreview: link;
                    # turning it off removes it again. No installer, no admin.
                    result["link"] = protocol.apply()
                # Read this after apply(), so the returned state is the one the
                # link just moved to rather than the pre-registration state.
                result["settings"] = _settings()
                return self._json(200, result)
            if path == "/api/import":
                text = body.get("pgn")
                if not isinstance(text, str) or not text.strip():
                    return self._json(400, {"error": "Paste PGN text or choose a PGN file first."})
                import pgnio

                cfg = _settings()
                names = [cfg.get("chesscom") or "", cfg.get("lichess") or ""]
                records = pgnio.parse_pgn_text(text, usernames=names,
                                               max_games=pgnio.MAX_IMPORT_GAMES)
                added = store.upsert_games(records)
                return self._json(200, {"added": added, "imported": len(records),
                                        "id": records[0]["id"]})
            if path == "/api/open":
                link = (body.get("url") or "").strip()
                if not link:
                    return self._json(400, {"error": "That link was empty."})
                ok, error = start_open(link)
                return self._json(200 if ok else 400, {"queued": ok, "error": error})
            if path == "/api/chesscom/setup":
                # Clicking Setup is the request to make the button work, so the
                # link is turned on here: a missed checkbox or Save must not
                # leave the browser page with nothing behind it.
                store.set_setting(protocol.SETTING, "1")
                link = protocol.apply()
                # The app window is not a browser, so the one-time userscript
                # setup opens where the extension actually lives. A game link
                # proves this part is already done; open the short auto page.
                url = install.setup_url(self.server.server_address[1], SESSION["token"])
                opened = install.open_browser(url)
                if opened:
                    # Mark the page as shown, and tell the first-launch thread
                    # that a second tab would only be noise.
                    SETUP_OPENED["t"] = time.time()
                    store.set_setting("setup.browser", "1")
                return self._json(200, {"opened": opened, "url": url, "link": link})
            if path == "/api/sync":
                site = body.get("site")
                if site not in ("chesscom", "lichess"):
                    return self._json(400, {"error": "Unknown site."})
                max_games = max(1, min(200, int(body.get("max") or 50)))
                result = _sync(site, max_games)
                result["games"] = store.list_games(limit=200)
                return self._json(200, result)
            if path == "/api/evaluate":
                with JOBS_LOCK:
                    active = ACTIVE["job"]
                    busy = bool(active and (JOBS.get(active) or {}).get("status") == "running")
                if busy:
                    return self._json(400, {"error": "Wait for the game review to finish before trying other moves."})
                settings = _settings()
                engine_path = settings.get("enginePath") or None
                engine_path = ensure_engine(engine_path) or None
                depth = body.get("depth") or settings["depth"]
                try:
                    depth = int(depth)
                except (TypeError, ValueError):
                    depth = settings["depth"]
                nodes = body.get("nodes")
                if nodes is not None:
                    try:
                        nodes = int(nodes)
                    except (TypeError, ValueError):
                        nodes = None
                    if nodes is not None and nodes <= 0:
                        nodes = None
                import analyze

                try:
                    result = analyze.evaluate_move(body.get("fen"), body.get("uci"),
                                                   depth=depth, engine_path=engine_path or None,
                                                   nodes=nodes)
                except ValueError as exc:
                    return self._json(400, {"error": str(exc)})
                return self._json(200, result)
            if path == "/api/analyze":
                return self._json(200, _analyse(body))
            if path == "/api/queue/start":
                return self._json(200, _queue_start(body.get("mode"), body.get("depth")))
            if path == "/api/queue/pause":
                return self._json(200, _queue_pause(body.get("paused")))
            if path == "/api/queue/stop":
                return self._json(200, _queue_stop())
            if path == "/api/puzzles/result":
                puzzle_id = str(body.get("id") or "").strip()
                if not puzzle_id:
                    raise ValueError("Missing puzzle.")
                store.save_puzzle_result(puzzle_id, bool(body.get("solved")))
                return self._json(200, {"ok": True})
            if path == "/api/cleanup":
                with JOBS_LOCK:
                    active = ACTIVE["job"]
                    busy = bool(active and (JOBS.get(active) or {}).get("status") == "running")
                if busy:
                    raise RuntimeError("Wait for the running review to finish first.")
                return self._json(200, {"ok": True, "removed": store.cleanup_orphans()})
            if path == "/api/update/download":
                update.start_download()
                return self._json(200, dict(update.STATE))
            if path == "/api/update/apply":
                return self._json(200, {"result": update.apply_on_exit()})
            if path == "/api/cancel":
                CANCEL["flag"] = True
                return self._json(200, {"ok": True})
            if path == "/api/ping":
                if LAST_PING["t"] is None:
                    print("[chessreview] UI connected")
                LAST_PING["t"] = time.time()
                update.mark_healthy()
                timing.mark("ui ping")
                opened = _open_state()
                return self._json(200, {"ok": True, "syncSeq": AUTOSYNC["seq"],
                                       "newGames": AUTOSYNC["added"],
                                       "openSeq": opened["seq"],
                                       "openGame": opened["id"],
                                       "openError": opened["error"],
                                       "queue": _queue_state()})
            if path == "/api/quit":
                LAST_PING["t"] = 0
                return self._json(200, {"ok": True})
            return self._json(404, {"error": "Unknown endpoint."})
        except (SyncError, ValueError, RuntimeError) as exc:
            return self._json(400, {"error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            return self._json(500, {"error": str(exc)})


def serve(host="127.0.0.1", port=0, token=None):
    if token:
        SESSION["token"] = str(token)
    httpd = ThreadingHTTPServer((host, port), Handler)
    httpd.daemon_threads = True
    return httpd


def quit_requested():
    """True once /api/quit has been called."""
    return LAST_PING["t"] == 0


def stop_jobs(timeout=10.0):
    """Stop any running analysis and wait for it to release its engines.

    Exiting while a job is mid-search leaves its Stockfish children orphaned on
    Windows, so the job has to unwind (closing its pool) before we shut down.
    """
    with QUEUE_LOCK:
        QUEUE.update({"stop": True, "paused": False, "ids": [], "running": False, "current": ""})
    CANCEL["flag"] = True
    deadline = time.time() + timeout
    while time.time() < deadline:
        with JOBS_LOCK:
            if not ACTIVE["job"]:
                break
        time.sleep(0.1)
    # The try-a-move engines live between clicks; close them with the app so
    # no Stockfish child is left running after the window closes.
    import sys

    mod = sys.modules.get("analyze")
    if mod is not None and hasattr(mod, "close_eval_engines"):
        try:
            mod.close_eval_engines()
        except Exception:  # noqa: BLE001
            pass


def watch(interval=2.0, grace=25.0, first_ping_timeout=90.0):
    """Shut the server down once the UI window stops sending heartbeats."""
    started = time.time()
    while True:
        time.sleep(interval)
        last = LAST_PING["t"]
        if last is None:
            # no UI has connected yet: give the browser time to open, then give up
            if time.time() - started > first_ping_timeout:
                print("[chessreview] no UI ever connected; shutting down")
                return True
            continue
        if quit_requested():
            print("[chessreview] quit requested; shutting down")
            return True
        if time.time() - last > grace:
            print("[chessreview] UI went away; shutting down")
            return True
