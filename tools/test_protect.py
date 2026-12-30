"""Checks for the local server lock, the engine path guard and update checksums.

Run from the project root:

    py tools/test_protect.py
"""
import hashlib
import http.client
import http.server
import json
import os
import shutil
import sys
import tempfile
import threading
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))
HOME = tempfile.mkdtemp(prefix="cr_protect_")
os.environ["CHESSREVIEW_HOME"] = HOME

import engine_find  # noqa: E402
import server  # noqa: E402
import update  # noqa: E402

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


def main():
    check_server_lock()
    check_engine_guard()
    check_update_checksum()


if __name__ == "__main__":
    try:
        main()
        print("all protection checks passed")
    finally:
        shutil.rmtree(HOME, ignore_errors=True)
