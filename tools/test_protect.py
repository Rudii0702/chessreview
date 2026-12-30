"""Checks for the local server lock, the engine path guard and update checksums.

Run from the project root:

    py tools/test_protect.py
"""
import hashlib
import http.client
import http.server
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))
HOME = tempfile.mkdtemp(prefix="cr_protect_")
os.environ["CHESSREVIEW_HOME"] = HOME

import chess  # noqa: E402
import chess.pgn  # noqa: E402

import engine_find  # noqa: E402
import server  # noqa: E402
import store  # noqa: E402
import update  # noqa: E402
from labels import ANALYZER_VERSION  # noqa: E402

TOKEN = "test-session-code-123"
server.set_asset_dir(os.path.join(ROOT, "app", "assets"))


def check_server_lock():
    httpd = server.serve(port=0, token=TOKEN)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    port = httpd.server_address[1]
    base = "http://127.0.0.1:%d" % port

    def call(path, method="GET", body=None, headers=None):
        data = None if body is None else json.dumps(body).encode("utf-8")
        hdrs = dict(headers or {})
        if data is not None:
            hdrs.setdefault("Content-Type", "application/json")
        req = urllib.request.Request(base + path, data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=15) as res:
                return res.status, dict(res.headers), res.read()
        except urllib.error.HTTPError as exc:
            return exc.code, dict(exc.headers), exc.read()

    try:
        status, _, _ = call("/api/bootstrap")
        assert status == 403, status
        status, _, _ = call("/?token=wrong")
        assert status == 403, status
        status, _, _ = call("/api/bootstrap", headers={"X-ChessReview-Token": "wrong"})
        assert status == 403, status

        status, headers, body = call("/?token=" + TOKEN)
        assert status == 200, status
        assert b"ChessReview" in body
        cookie = headers.get("Set-Cookie", "")
        assert ("cr_session=" + TOKEN) in cookie, cookie
        pair = cookie.split(";")[0]

        status, _, body = call("/api/bootstrap", headers={"Cookie": pair})
        assert status == 200, status
        boot = json.loads(body)
        assert boot["version"] and "classOrder" in boot
        assert boot["settings"]["performance"] in ("quiet", "balanced", "fast")
        assert isinstance(boot["games"], list) and boot["gamesTotal"] >= 0

        status, _, body = call("/api/games?limit=5", headers={"X-ChessReview-Token": TOKEN})
        assert status == 200, status
        assert set(json.loads(body)) >= {"games", "total", "hasMore"}

        # A request from another website, even with the code, is refused.
        status, _, _ = call("/api/bootstrap", headers={
            "X-ChessReview-Token": TOKEN, "Origin": "https://evil.example"})
        assert status == 403, status
        status, _, _ = call("/api/settings", "POST", {"performance": "quiet"}, headers={
            "X-ChessReview-Token": TOKEN, "Origin": "https://evil.example"})
        assert status == 403, status
        # The app's own origin works.
        own = "http://127.0.0.1:%d" % port
        status, _, _ = call("/api/bootstrap", headers={
            "X-ChessReview-Token": TOKEN, "Origin": own})
        assert status == 200, status

        # A rebound host name is refused before the token is even checked.
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        try:
            conn.request("GET", "/api/bootstrap", headers={
                "Host": "evil.example", "X-ChessReview-Token": TOKEN})
            res = conn.getresponse()
            res.read()
            assert res.status == 403, res.status
        finally:
            conn.close()

        # Saving settings needs the code, and the save really reaches the server.
        status, _, _ = call("/api/settings", "POST", {"performance": "quiet"})
        assert status == 403, status
        status, _, body = call("/api/settings", "POST", {"performance": "quiet"}, headers={
            "X-ChessReview-Token": TOKEN})
        assert status == 200, status
        assert json.loads(body)["settings"]["performance"] == "quiet"
        call("/api/settings", "POST", {"performance": "balanced"},
             headers={"X-ChessReview-Token": TOKEN})

        # The setup page opens with a token and sends it on its own API calls.
        status, _, body = call("/chesscom.html?auto=1&token=" + TOKEN)
        assert status == 200, status
        assert b"X-ChessReview-Token" in body
        status, _, _ = call("/chesscom.html")
        assert status == 403, status

        status, _, _ = call("/js/app.js")
        assert status == 200, status
        status, _, _ = call("/js/progress.js")
        assert status == 200, status
        status, _, _ = call("/js/reviewtools.js")
        assert status == 200, status

        # Import, filtered list, progress, puzzles and the export guard.
        tok = {"X-ChessReview-Token": TOKEN}
        pgn = "[Event \"t\"]\n[White \"A\"]\n[Black \"B\"]\n[Result \"1-0\"]\n\n1. e4 e5 1-0\n"
        status, _, body = call("/api/import", "POST", {"pgn": pgn}, headers=tok)
        assert status == 200, (status, body)
        imported = json.loads(body)
        assert imported["added"] == 1 and imported["id"].startswith("import:"), imported
        status, _, body = call("/api/games?site=import&result=win&limit=10", headers=tok)
        assert status == 200, status
        listed = json.loads(body)
        assert listed["total"] == 1 and listed["games"][0]["id"] == imported["id"], listed
        status, _, body = call("/api/games?site=import&result=loss", headers=tok)
        assert status == 200 and json.loads(body)["total"] == 0
        status, _, body = call("/api/stats", headers=tok)
        assert status == 200 and json.loads(body)["summary"]["reviews"] == 0
        status, _, body = call("/api/puzzles", headers=tok)
        assert status == 200 and json.loads(body)["puzzles"] == []
        status, _, body = call("/api/export?id=" + imported["id"], headers=tok)
        assert status == 400 and "Analyze" in json.loads(body)["error"], (status, body)
        status, _, body = call("/api/import", "POST", {"pgn": "not a game"}, headers=tok)
        assert status == 400, (status, body)
        status, _, _ = call("/api/import", "POST", {"pgn": pgn})
        assert status == 403, status
    finally:
        httpd.shutdown()
        httpd.server_close()
    print("ok  local API needs the session code, a loopback origin and a loopback Host")


def check_engine_guard():
    missing = os.path.join(HOME, "no-such-stockfish.exe")
    assert "not found" in engine_find.engine_error(missing).lower()
    not_stockfish = sys.executable
    message = engine_find.engine_error(not_stockfish)
    assert "Stockfish" in message, message
    assert not engine_find.is_stockfish(not_stockfish)
    assert not engine_find.is_stockfish(missing)

    # Real engine path validation through the settings endpoint.
    httpd = server.serve(port=0, token=TOKEN)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    port = httpd.server_address[1]
    req = urllib.request.Request(
        "http://127.0.0.1:%d/api/settings" % port,
        data=json.dumps({"enginePath": not_stockfish}).encode("utf-8"),
        headers={"Content-Type": "application/json", "X-ChessReview-Token": TOKEN},
        method="POST")
    try:
        with urllib.request.urlopen(req, timeout=15) as res:
            raise AssertionError("accepted a non-Stockfish engine path: %d" % res.status)
    except urllib.error.HTTPError as exc:
        assert exc.code == 400, exc.code
        data = json.loads(exc.read())
        assert "Stockfish" in data["error"], data
    finally:
        httpd.shutdown()
        httpd.server_close()

    vendor = os.path.join(ROOT, "vendor", "stockfish")
    real = None
    if os.path.isdir(vendor):
        for name in sorted(os.listdir(vendor)):
            if name.lower().endswith(".exe") and "stockfish" in name.lower():
                real = os.path.join(vendor, name)
                break
    if real and os.environ.get("CHESSREVIEW_SKIP_ENGINE_PROBE") != "1":
        assert engine_find.engine_error(real) == "", engine_find.engine_error(real)
        assert engine_find.is_stockfish(real)
        print("ok  a real Stockfish passes the engine check")
    else:
        print("ok  a non-Stockfish program is refused (real engine not present; skipped probe)")
    print("ok  custom engine paths must be a real Stockfish program")


class PayloadHandler(http.server.BaseHTTPRequestHandler):
    payload = b"MZ" + b"update-bytes" * 500

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(self.payload)))
        self.end_headers()
        self.wfile.write(self.payload)

    def log_message(self, *args):
        pass


def _reset_update(url, size, digest):
    update.STATE.update({
        "checked": 0.0, "latest": "9.9.9", "available": True, "url": url,
        "size": size, "digest": digest, "notes": "", "downloaded": "",
        "downloading": False, "error": "",
    })


def check_update_checksum():
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), PayloadHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    url = "http://127.0.0.1:%d/ChessReview.exe" % httpd.server_address[1]
    payload = PayloadHandler.payload
    good = "sha256:" + hashlib.sha256(payload).hexdigest()
    try:
        _reset_update(url, len(payload), "sha256:" + "0" * 64)
        res = update.download()
        assert res["error"] and "checksum" in res["error"], res
        assert not res["downloaded"], res
        assert not update.pending_update()

        _reset_update(url, len(payload), "md5:not-supported")
        res = update.download()
        assert res["error"] and "checksum" in res["error"], res
        assert not res["downloaded"]

        _reset_update(url, len(payload), good)
        res = update.download()
        assert not res["error"] and res["downloaded"], res
        path = update.pending_update()
        assert path and os.path.isfile(path), path
        with open(path, "rb") as fh:
            assert fh.read() == payload

        # A changed file is refused at apply time too.
        update.STATE["digest"] = "sha256:" + "f" * 64
        assert update.pending_update() == ""
        assert not os.path.exists(path), "a bad update file was left behind"

        _reset_update(url, len(payload), good)
        res = update.download()
        assert res["downloaded"], res
        path = res["downloaded"]
        with open(path, "ab") as fh:
            fh.write(b"tamper")
        assert update.pending_update() == ""
        assert not os.path.exists(path)
    finally:
        httpd.shutdown()
        httpd.server_close()
    print("ok  updates must match the published sha256, before and before install")


def _pgn_from_san(moves_san):
    game = chess.pgn.Game()
    game.headers.update({"Event": "Test", "Site": "Local", "Date": "2026.01.02",
                         "White": "Alice", "Black": "Bob", "Result": "1-0"})
    node = game
    board = chess.Board()
    for san in moves_san.split():
        move = board.parse_san(san)
        board.push(move)
        node = node.add_variation(move)
    return str(game)


def _wipe_store():
    store.init()
    conn = store.connect()
    for table in ("puzzle_results", "review_puzzles", "review_progress",
                  "analyses", "partials", "games"):
        conn.execute("DELETE FROM " + table)
    conn.execute("DELETE FROM settings WHERE k='review.cache_v'")
    conn.commit()
    conn.close()


def check_v19_endpoints():
    _wipe_store()

    def rec(gid, opening, pgn, played_at):
        return {"id": gid, "site": "import", "site_game_id": gid.split(":")[-1], "url": "",
                "white": "Alice", "black": "Bob", "white_elo": 1500, "black_elo": 1400,
                "result": "1-0", "time_class": "blitz", "time_control": "300+0",
                "played_at": played_at, "pgn": pgn, "eco": "", "opening": opening,
                "user_color": "white"}

    simple = ("[Event \"A\"]\n[White \"Alice\"]\n[Black \"Bob\"]\n[Result \"1-0\"]\n\n"
              "1. e4 e5 2. Nf3 Nc6 1-0\n")
    games = [
        rec("import:api1", "Italian Game", simple, 100),
        rec("import:api2", "Sicilian Defense: Najdorf",
            _pgn_from_san("e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 a6 Be3 e5"), 200),
        rec("import:api3", "Sicilian Defense: Closed",
            _pgn_from_san("e4 c5 Nc3 Nc6 g3 g6 Bg2 Bg7"), 300),
        rec("import:api4", "", simple, 400),
    ]
    assert store.upsert_games(games) == 4

    def payload(version, acc, opening, with_move=False):
        data = {"version": version, "accuracy": {"white": acc, "black": 68.0},
                "acpl": {"white": 30, "black": 32},
                "counts": {"white": {"blunder": 1 if with_move else 0}, "black": {}},
                "opening": {"name": opening}, "moves": []}
        if with_move:
            data["moves"] = [{"ply": 4, "num": 2, "color": "white", "san": "Nf3", "uci": "g1f3",
                             "class": "blunder", "bestUci": "b1c3", "bestSan": "Nc3",
                             "cpLoss": 320, "delta": 0.3,
                             "fenBefore": "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2",
                             "coach": {"text": "Slow.", "notes": {}}, "pvSan": ["Nc3"]}]
        return data

    store.save_analysis("import:api1", payload(ANALYZER_VERSION - 1, 61.0, "Italian Game", True), 12)
    store.save_analysis("import:api2", payload(ANALYZER_VERSION, 68.0, "Sicilian Defense: Najdorf"), 14)
    store.save_analysis("import:api3", payload(ANALYZER_VERSION, 70.0, "Sicilian Defense: Closed"), 14)

    httpd = server.serve(port=0, token=TOKEN)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    port = httpd.server_address[1]
    base = "http://127.0.0.1:%d" % port
    tok = {"X-ChessReview-Token": TOKEN}

    def call(path, method="GET", body=None, headers=None, raw=None):
        if raw is not None:
            data = raw
        elif body is not None:
            data = json.dumps(body).encode("utf-8")
        else:
            data = None
        hdrs = dict(headers or {})
        if body is not None and raw is None:
            hdrs.setdefault("Content-Type", "application/json")
        req = urllib.request.Request(base + path, data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=20) as res:
                return res.status, dict(res.headers), res.read()
        except urllib.error.HTTPError as exc:
            return exc.code, dict(exc.headers), exc.read()

    original_analyse = server._analyse
    try:
        # Progress with filters and opening game links.
        status, _, body = call("/api/stats?games=0&site=import", headers=tok)
        data = json.loads(body)
        assert status == 200, (status, body)
        assert data["summary"]["matching"] == 3 and data["summary"]["older"] == 1, data["summary"]
        assert data["filters"] == {"last": 0, "site": "import"}
        opening = data["openings"][0]
        assert opening["name"] == "Sicilian Defense" and opening["games"] == 2
        assert len(opening["games_list"]) == 2
        status, _, body = call("/api/stats?games=10&site=import", headers=tok)
        data = json.loads(body)
        assert status == 200 and data["summary"]["reviews"] == 3
        assert data["summary"]["older"] == 1 and data["compare"]["last"]["games"] == 3
        assert data["compare"]["prev"] is None or not data["compare"]["prev"]

        # Puzzle list, result saving and spaced state.
        status, _, body = call("/api/puzzles", headers=tok)
        data = json.loads(body)
        assert status == 200 and len(data["puzzles"]) == 1, data
        item = data["puzzles"][0]
        assert item["id"] == "import:api1:4" and item["practised"] is False and item["due"] is False
        assert data["due"] == 0 and data["practised"] == 0
        status, _, body = call("/api/puzzles/result", "POST",
                               {"id": "import:api1:4", "solved": True}, headers=tok)
        assert status == 200, (status, body)
        status, _, body = call("/api/puzzles", headers=tok)
        data = json.loads(body)
        item = data["puzzles"][0]
        assert item["practised"] is True and item["solvedBefore"] is True and item["due"] is False
        assert data["practised"] == 1
        status, _, body = call("/api/puzzles/result", "POST", {"id": ""}, headers=tok)
        assert status == 400, (status, body)
        status, _, _ = call("/api/puzzles/result", "POST", {"id": "x", "solved": True})
        assert status == 403

        # Opening drills.
        status, _, body = call("/api/practice/openings", headers=tok)
        data = json.loads(body)
        assert status == 200 and data["openings"][0]["name"] == "Sicilian Defense"
        assert data["drills"] and all(d["kind"] == "opening" for d in data["drills"])

        # Cleanup works and needs the token.
        status, _, body = call("/api/cleanup", "POST", {}, headers=tok)
        assert status == 200 and json.loads(body)["removed"] == 0
        status, _, _ = call("/api/cleanup", "POST", {})
        assert status == 403

        # Backup is a zip with the database and metadata.
        status, headers, raw = call("/api/backup", headers=tok)
        assert status == 200, (status, raw[:200])
        assert "attachment" in headers.get("Content-Disposition", "").lower()
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            names = set(zf.namelist())
            assert {"chessreview.db", "meta.json"} <= names, names
            meta = json.loads(zf.read("meta.json"))
            assert "version" in meta and "created_at" in meta
        status, _, _ = call("/api/backup")
        assert status == 403

        # Restore rejects bad files and replaces the database with a good one.
        zid = dict(tok)
        zid["Content-Type"] = "application/zip"
        status, _, _ = call("/api/restore", "POST", raw=b"not a zip", headers=zid)
        assert status == 400, status
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("meta.json", "{}")
        status, _, body = call("/api/restore", "POST", raw=buf.getvalue(), headers=zid)
        assert status == 400 and b"backup" in body.lower(), (status, body)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("chessreview.db", b"this is not sqlite")
        status, _, body = call("/api/restore", "POST", raw=buf.getvalue(), headers=zid)
        assert status == 400, (status, body)
        buf = io.BytesIO()
        tmp_db = os.path.join(HOME, "empty_restore.db")
        if os.path.exists(tmp_db):
            os.remove(tmp_db)
        sqlite3.connect(tmp_db).close()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.write(tmp_db, "chessreview.db")
        status, _, body = call("/api/restore", "POST", raw=buf.getvalue(), headers=zid)
        assert status == 400, (status, body)
        assert store.count_games() == 4
        assert store.upsert_games([rec("import:extra", "Extra", simple, 900)]) == 1
        assert store.count_games() == 5
        status, _, body = call("/api/restore", "POST", raw=raw, headers=zid)
        assert status == 200, (status, body)
        assert json.loads(body)["games"] == 4
        assert store.count_games() == 4 and store.get_game("import:extra") is None
        assert os.path.isfile(store.db_path() + ".before-restore")
        status, _, _ = call("/api/restore", "POST", raw=raw, headers={"Content-Type": "application/zip"})
        assert status == 403

        # Background queue reviews unreviewed games one at a time.
        calls = []

        def fake_analyse(body, from_queue=False):
            calls.append((body.get("id"), from_queue, body.get("depth")))
            gid = body["id"]
            store.save_analysis(gid, {
                "version": ANALYZER_VERSION,
                "accuracy": {"white": 71.0, "black": 69.0},
                "acpl": {"white": 28, "black": 30},
                "counts": {"white": {"good": 10}, "black": {"good": 10}},
                "opening": {"name": "Italian Game"}, "moves": [],
            }, body.get("depth") or 12)
            job_id = "fakejob-%d" % len(calls)
            with server.JOBS_LOCK:
                server.JOBS[job_id] = {"status": "done", "game": gid}
            return {"job": job_id, "game": gid}

        server._analyse = fake_analyse
        status, _, body = call("/api/queue/start", "POST",
                               {"mode": "unreviewed", "depth": 12}, headers=tok)
        started = json.loads(body)
        assert status == 200 and started["started"] is True and started["total"] == 1, started
        q = started
        deadline = time.time() + 8
        while time.time() < deadline:
            status, _, body = call("/api/queue/status", headers=tok)
            q = json.loads(body)
            if not q["running"] and q["done"] == q["total"]:
                break
            time.sleep(0.1)
        assert not q["running"] and q["done"] == 1 and q["last"] == "import:api4", q
        assert q["lastStatus"] == "done" and q["old"] == 1, q
        assert calls == [("import:api4", True, 12)], calls
        assert store.get_game("import:api4")["analysis"]["accuracy"]["white"] == 71.0
        # Nothing unreviewed is left, so a new queue run does not start.
        status, _, body = call("/api/queue/start", "POST", {"mode": "unreviewed"}, headers=tok)
        again = json.loads(body)
        assert status == 200 and again["started"] is False and again["unreviewed"] == 0, again
        # A manual review is refused while the queue is running (call the
        # real function, since the endpoint currently uses the fake above).
        with server.QUEUE_LOCK:
            server.QUEUE["running"] = True
        try:
            try:
                original_analyse({"id": "import:api1"})
            except RuntimeError as exc:
                assert "queue" in str(exc).lower(), str(exc)
            else:
                raise AssertionError("a manual review started while the queue was running")
        finally:
            with server.QUEUE_LOCK:
                server.QUEUE["running"] = False
        status, _, body = call("/api/queue/pause", "POST", {"paused": True}, headers=tok)
        assert status == 200
        status, _, body = call("/api/queue/stop", "POST", {}, headers=tok)
        assert status == 200 and json.loads(body)["running"] is False
        status, _, _ = call("/api/queue/start", "POST", {"mode": "unreviewed"})
        assert status == 403
        status, _, body = call("/api/ping", "POST", {}, headers=tok)
        assert status == 200 and "queue" in json.loads(body)
    finally:
        server._analyse = original_analyse
        httpd.shutdown()
        httpd.server_close()
    print("ok  queue, stats filters, puzzles, openings, backup/restore and cleanup endpoints work")


def check_update_rollback():
    folder = tempfile.mkdtemp(prefix="cr_rollback_", dir=HOME)
    target = os.path.join(folder, "ChessReview.exe")
    old = target + ".old"
    ready = os.path.join(folder, "update-ready.flag")
    marker = os.path.join(folder, "update-rollback.flag")

    def reset(new_text="NEW"):
        with open(target, "w", encoding="utf-8") as fh:
            fh.write(new_text)
        with open(old, "w", encoding="utf-8") as fh:
            fh.write("OLD")
        with open(marker, "w", encoding="utf-8") as fh:
            fh.write("1")
        if os.path.exists(ready):
            os.remove(ready)

    script = update.rollback_script(target, old, ready, marker, 999999, wait_seconds=1, restart=False)

    # Healthy launch: the UI writes the ready file, so the new exe stays.
    reset()
    with open(ready, "w", encoding="utf-8") as fh:
        fh.write("ok")
    res = subprocess.run(["cmd.exe", "/c", script], capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, (res.stdout, res.stderr)
    assert open(target, encoding="utf-8").read() == "NEW"
    assert not os.path.exists(old) and not os.path.exists(marker) and not os.path.exists(ready)

    # Unhealthy launch: without a ready file the old exe is restored.
    reset()
    res = subprocess.run(["cmd.exe", "/c", script], capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, (res.stdout, res.stderr)
    assert open(target, encoding="utf-8").read() == "OLD"
    assert not os.path.exists(old) and not os.path.exists(marker) and not os.path.exists(ready)

    # Install script keeps a .old copy, writes the marker and clears ready.
    new_file = target + ".download"
    reset("NEW")
    with open(new_file, "w", encoding="utf-8") as fh:
        fh.write("NEWER")
    with open(ready, "w", encoding="utf-8") as fh:
        fh.write("old-ready")
    install = update.install_script(target, new_file, 999999, marker=marker, ready=ready)
    res = subprocess.run(["cmd.exe", "/c", install], capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, (res.stdout, res.stderr)
    assert open(target, encoding="utf-8").read() == "NEWER"
    assert open(old, encoding="utf-8").read() == "NEW"
    assert os.path.exists(marker) and not os.path.exists(ready) and not os.path.exists(new_file)

    # Healthy heartbeat writes the ready file when an update marker exists.
    files = update.rollback_paths()
    for path in (files["marker"], files["ready"]):
        if os.path.exists(path):
            os.remove(path)
    update.mark_healthy()
    assert not os.path.exists(files["ready"]), "wrote a ready file without an update marker"
    with open(files["marker"], "w", encoding="utf-8") as fh:
        fh.write("1")
    update.mark_healthy()
    assert os.path.exists(files["ready"])
    os.remove(files["marker"])
    os.remove(files["ready"])
    os.remove(old)
    print("ok  update install, health check and rollback script work")


def main():
    check_server_lock()
    check_engine_guard()
    check_update_checksum()
    check_v19_endpoints()
    check_update_rollback()


if __name__ == "__main__":
    try:
        main()
        print("all protection checks passed")
    finally:
        shutil.rmtree(HOME, ignore_errors=True)
