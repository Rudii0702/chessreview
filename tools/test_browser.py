"""Headless browser smoke test.

Run from the project root:

    py tools/test_browser.py

Starts the local server on a random port with a temporary data folder and a
few seeded games, opens the app in headless Edge or Chrome, and drives it over
the DevTools protocol with tools/browser_smoke.js. If no Chromium browser is
installed, the check is skipped with a message (exit 0).
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))
HOME = tempfile.mkdtemp(prefix="cr_browser_")
os.environ["CHESSREVIEW_HOME"] = HOME

import chess  # noqa: E402
import chess.pgn  # noqa: E402

import server  # noqa: E402
import store  # noqa: E402
from labels import ANALYZER_VERSION  # noqa: E402

TOKEN = "browser-smoke-token"
ALL_CLASSES = ("brilliant", "great", "best", "excellent", "good", "book",
               "inaccuracy", "mistake", "miss", "blunder")


def find_browser():
    env = os.environ.get("EDGE_PATH") or os.environ.get("CHROME_PATH")
    candidates = [env] if env else []
    candidates += [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    return None


def free_port():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def make_pgn(moves_san, clocks=None):
    game = chess.pgn.Game()
    game.headers.update({
        "Event": "Smoke test", "Site": "Local", "Date": "2026.01.02",
        "White": "White", "Black": "Black", "Result": "*",
    })
    board = chess.Board()
    node = game
    for i, san in enumerate(moves_san.split()):
        move = board.parse_san(san)
        node = node.add_variation(move)
        board.push(move)
        if clocks and i < len(clocks) and clocks[i]:
            node.comment = clocks[i]
    return str(game)


def make_record(gid, white, black, opening, played_at, pgn):
    return {
        "id": gid, "site": "import", "site_game_id": gid.split(":")[-1], "url": "",
        "white": white, "black": black, "white_elo": 1500, "black_elo": 1400,
        "result": "1-0", "time_class": "blitz", "time_control": "300+0",
        "played_at": played_at, "pgn": pgn, "eco": "B20", "opening": opening,
        "user_color": "white",
    }


def base_payload(white, black, opening, accuracy_white, accuracy_black,
                 counts_white=None, counts_black=None, moves=None, graph=None, version=None):
    return {
        "version": ANALYZER_VERSION if version is None else version,
        "headers": {"white": white, "black": black, "whiteElo": "1500",
                    "blackElo": "1400", "event": "Smoke test", "date": "2026.01.02",
                    "result": "1-0"},
        "accuracy": {"white": accuracy_white, "black": accuracy_black},
        "acpl": {"white": 24, "black": 31},
        "counts": {"white": counts_white or {k: 0 for k in ALL_CLASSES},
                   "black": counts_black or {k: 0 for k in ALL_CLASSES}},
        "opening": {"name": opening, "eco": "B20"},
        "engine": {"name": "SmokeFish", "depth": 18, "minDepth": 18, "nodeBudget": 1000000},
        "graph": graph or [{"cp": 20, "mate": None}],
        "moves": moves or [],
    }


def reviewed_game_payload(white, black, opening):
    sans = "e4 e5 Nc3 Nc6 Qh5 Nf6 Qxe5+ Qe7 Qxe7+ Bxe7 Bc4 O-O".split()
    classes = ["best", "good", "best", "good", "blunder", "excellent",
               "mistake", "best", "best", "best", "good", "best"]
    accs = {"best": 99, "excellent": 96, "good": 91, "mistake": 52, "blunder": 22}
    losses = {"blunder": 420, "mistake": 140, "good": 25, "best": 0, "excellent": 5}
    deltas = {"blunder": 0.42, "mistake": 0.14, "good": 0.025}
    bests = {4: ("g1f3", "Nf3"), 6: ("h5e2", "Qe2")}  # 0-based move indexes
    clocks = [500, 298, 292, 295, 12, 280, 9, 260, 260, 255, 270, 245]
    board = chess.Board()
    moves = []
    for i, san in enumerate(sans):
        move = board.parse_san(san)
        fen_before = board.fen()
        color = "white" if i % 2 == 0 else "black"
        cls = classes[i]
        best_uci, best_san = bests.get(i, (move.uci(), san))
        board.push(move)
        moves.append({
            "ply": i + 1, "num": i // 2 + 1, "color": color, "san": san,
            "uci": move.uci(), "class": cls, "accuracy": accs[cls],
            "cpLoss": losses[cls], "delta": deltas.get(cls, 0),
            "fenBefore": fen_before, "fenAfter": board.fen(),
            "whiteCpAfter": 20 + (i % 3) * 10, "mateWhiteAfter": None,
            "bestUci": best_uci, "bestSan": best_san,
            "pvSan": [best_san] if cls not in ("blunder", "mistake") else [best_san, "Nf6"],
            "coach": {
                "text": ("Qh5 loses time." if cls == "blunder" else
                         ("This lets the advantage slip." if cls == "mistake" else "A solid move.")),
                "notes": {"played": [], "line": []},
            },
        })
    counts_white = {k: 0 for k in ALL_CLASSES}
    counts_white.update({"best": 3, "good": 1, "mistake": 1, "blunder": 1})
    counts_black = {k: 0 for k in ALL_CLASSES}
    counts_black.update({"best": 3, "good": 2, "excellent": 1})
    pgn = make_pgn(" ".join(sans),
                   clocks=["[%%clk 0:%02d:%02d]" % (c // 60, c % 60) for c in clocks])
    payload = base_payload(white, black, opening, 77.0, 66.0,
                           counts_white=counts_white, counts_black=counts_black,
                           moves=moves,
                           graph=[{"cp": 20, "mate": None}] * (len(moves) + 1))
    return pgn, payload


def seed():
    games = []
    cur_pgn, cur_payload = reviewed_game_payload("Current Ace", "Rival One", "Sicilian Defense: Test")
    games.append((make_record("import:cur1", "Current Ace", "Rival One",
                              "Sicilian Defense: Test", 500, cur_pgn), cur_payload))
    najdorf = make_pgn("e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 a6 Be3 e5")
    closed = make_pgn("e4 c5 Nc3 Nc6 g3 g6 Bg2 Bg7")
    for gid, white, black, opening, played_at, pgn, acc in (
        ("import:sic3", "Najdorf Ace", "Rival Two", "Sicilian Defense: Najdorf", 400, najdorf, 62.0),
        ("import:sic2", "Closed Ace", "Rival Three", "Sicilian Defense: Closed", 300, closed, 66.0),
    ):
        games.append((make_record(gid, white, black, opening, played_at, pgn),
                      base_payload(white, black, opening, acc, 70.0)))
    old_pgn = make_pgn("e4 e5 Nf3 Nc6 Bb5 a6")
    old_payload = base_payload("Old Ace", "Rival Four", "Italian Game", 61.0, 70.0,
                               version=ANALYZER_VERSION - 1)
    games.append((make_record("import:old1", "Old Ace", "Rival Four",
                              "Italian Game", 200, old_pgn), old_payload))
    for record, payload in games:
        assert store.upsert_games([record]) == 1
        store.save_analysis(record["id"], payload, 18)


def wait_for_cdp(port, timeout=25):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen("http://127.0.0.1:%d/json/list" % port, timeout=2) as res:
                data = json.loads(res.read())
            if any(t.get("type") == "page" for t in data):
                return data
        except Exception:  # noqa: BLE001 - the browser is still starting
            time.sleep(0.25)
    return None


def main():
    browser = find_browser()
    if not browser:
        print("skip browser smoke: no Edge or Chrome found")
        return
    bun = shutil.which("bun") or os.environ.get("FREEBUFF_BUN")
    assert bun, "bun is needed for the browser smoke test"
    server.set_asset_dir(os.path.join(ROOT, "app", "assets"))
    seed()
    httpd = server.serve(port=0, token=TOKEN)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    port = httpd.server_address[1]
    profile = tempfile.mkdtemp(prefix="cr_edge_")
    debug_port = free_port()
    args = [
        browser, "--headless=new", "--disable-gpu", "--no-first-run",
        "--no-default-browser-check", "--disable-extensions", "--mute-audio",
        "--hide-scrollbars", "--remote-debugging-port=%d" % debug_port,
        "--user-data-dir=" + profile, "about:blank",
    ]
    proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        targets = wait_for_cdp(debug_port)
        assert targets, "the browser did not open its debugging port"
        env = dict(os.environ)
        env["CR_BROWSER_URL"] = "http://127.0.0.1:%d/?token=%s" % (port, TOKEN)
        env["CR_CDP_PORT"] = str(debug_port)
        res = subprocess.run([bun, os.path.join(ROOT, "tools", "browser_smoke.js")],
                             capture_output=True, text=True, timeout=120, env=env)
        if res.stdout.strip():
            print(res.stdout.rstrip())
        if res.stderr.strip():
            print(res.stderr.rstrip(), file=sys.stderr)
        assert res.returncode == 0, "browser smoke failed"
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except Exception:  # noqa: BLE001
            pass
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                           capture_output=True)
        httpd.shutdown()
        httpd.server_close()
        time.sleep(0.3)
        shutil.rmtree(profile, ignore_errors=True)
        shutil.rmtree(HOME, ignore_errors=True)


if __name__ == "__main__":
    main()
    print("browser smoke test passed")
