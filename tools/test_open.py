"""Checks for the chess.com link opener.

Run from the project root:

    py tools/test_open.py           # offline: parsing, TCN fixtures, hand-off
    py tools/test_open.py --live    # also fetches one real game and the archive

The TCN fixtures in tools/tcn_fixtures.json were taken from chess.com's own
game callback and checked against the monthly archive PGN for the same game.
"""
import hashlib
import http.server
import io
import json
import os
import sys
import tempfile
import threading

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))

import chess
import chess.pgn

import opener
import protocol

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, "tcn_fixtures.json"), encoding="utf-8") as fh:
    FIXTURES = json.load(fh)["games"]

HIKARU = next(g for g in FIXTURES if g["id"] == "188463846084")
HIKARU_UUID = "43735ca7-eda0-11f1-85e4-2495a101000f"


def uci_hash(pgn):
    game = chess.pgn.read_game(io.StringIO(pgn))
    if game is None:
        raise AssertionError("not a PGN")
    moves = [m.uci() for m in game.mainline_moves()]
    return len(moves), hashlib.sha256(" ".join(moves).encode()).hexdigest()


def check_parse():
    direct = opener.parse("https://www.chess.com/game/live/188463846084")
    assert direct == {"site": "chesscom", "kind": "live", "id": "188463846084",
                      "url": "https://www.chess.com/game/live/188463846084"}, direct

    daily = opener.parse("https://www.chess.com/game/daily/1077775058?foo=1")
    assert (daily["kind"], daily["id"]) == ("daily", "1077775058"), daily

    analysis = opener.parse(
        "https://www.chess.com/analysis/game/live/188463846084?tab=review")
    assert analysis["url"] == "https://www.chess.com/game/live/188463846084", analysis

    inner = opener.urllib.parse.quote(
        "https://www.chess.com/game/live/188463846084", safe="")
    # Windows rewrites a registered link with a slash before the query string,
    # so both spellings have to work.
    assert opener.parse("chessreview://open?url=" + inner) == direct
    assert opener.parse("chessreview://open/?url=" + inner) == direct

    for bad in ("", "javascript:alert(1)", "https://example.com/game/live/1",
                "https://www.chess.com/game/live/notanid", "chessreview://open",
                "chessreview://other?url=https://www.chess.com/game/live/1",
                "file:///C:/Windows/notepad.exe"):
        try:
            opener.parse(bad)
        except opener.LinkError:
            continue
        raise AssertionError("accepted a bad link: %r" % bad)
    print("ok  link parsing (and the URLs it refuses)")


def check_tcn():
    for game in FIXTURES:
        moves = opener.decode_tcn(game["tcn"])
        assert len(moves) == game["plies"], (game["name"], len(moves))
        pgn = opener.pgn_from_moves(moves, game["headers"], game["url"])
        plies, digest = uci_hash(pgn)
        assert plies == game["plies"], (game["name"], plies)
        assert digest == game["uci_sha256"], "%s does not match the archive" % game["name"]
        print("ok  %-42s %3d plies, matches the archive" % (game["name"], plies))

    check = opener.decode_tcn(HIKARU["tcn"])
    assert check[0] == "c2c4" and check[-1] == "d6e4", (check[0], check[-1])

    # Corrupt input must be refused, never half-imported. A syntactically valid
    # but illegal move is caught when the PGN is built, not by the decoder.
    for bad in ("abc", HIKARU["tcn"][:-1]):
        try:
            opener.decode_tcn(bad)
        except ValueError:
            continue
        raise AssertionError("accepted bad TCN: %r" % bad)
    try:
        opener.pgn_from_moves(["c2c2"], HIKARU["headers"], HIKARU["url"])
    except ValueError:
        pass
    else:
        raise AssertionError("built a PGN with an illegal move")
    print("ok  broken move lists are refused")


def check_records():
    game = {
        "uuid": HIKARU_UUID, "endTime": 1796141297, "type": "chess",
        "isFinished": True, "moveList": HIKARU["tcn"], "plyCount": HIKARU["plies"],
        "pgnHeaders": HIKARU["headers"],
    }
    record = opener._from_callback(
        opener.parse(HIKARU["url"]), game, "hikaru")
    assert record["id"] == "chesscom:" + HIKARU_UUID
    assert record["time_class"] == "blitz" and record["result"] == "1-0"
    assert record["user_color"] == "white", record["user_color"]
    assert record["white"] == "hikaru" and record["black"] == "petrgnojek"
    assert record["white_elo"] == 3440 and len(record["pgn"]) > 500
    print("ok  callback record is shaped like a synced game")

    try:
        opener._check_game({"type": "chess960", "typeName": "Chess960"})
    except opener.LinkError as exc:
        assert "standard" in str(exc)
    else:
        raise AssertionError("accepted a Chess960 game")
    try:
        opener._check_game({"type": "chess", "isFinished": False})
    except opener.LinkError as exc:
        assert "still in progress" in str(exc)
    else:
        raise AssertionError("accepted a game still being played")
    print("ok  variants and unfinished games are refused with a reason")

    assert protocol.command_for(r"C:\Program Files\ChessReview.exe") == \
        '"C:\\Program Files\\ChessReview.exe" "%1"'
    print("ok  registry command quotes the exe and passes the whole URI")


def check_lichess():
    direct = opener.parse("https://lichess.org/AbCd1234")
    assert direct == {"site": "lichess", "kind": "game", "id": "AbCd1234",
                      "url": "https://lichess.org/AbCd1234"}, direct
    coloured = opener.parse("https://lichess.org/AbCd1234/black?x=1")
    assert coloured["url"] == "https://lichess.org/AbCd1234" and coloured["id"] == "AbCd1234"
    inner = opener.urllib.parse.quote("https://lichess.org/AbCd1234/white", safe="")
    assert opener.parse("chessreview://open?url=" + inner)["site"] == "lichess"
    for bad in ("https://lichess.org/analysis", "https://lichess.org/training",
                "https://lichess.org/@/hikaru", "https://lichess.org/AbCd123",
                "https://lichess.org/AbCd12345"):
        try:
            opener.parse(bad)
        except opener.LinkError:
            continue
        raise AssertionError("accepted a bad lichess link: %r" % bad)

    pgn = """[Event "Rated blitz game"]
[Site "https://lichess.org/AbCd1234"]
[Date "2026.01.02"]
[UTCTime "10:20:30"]
[White "Alice"]
[Black "Bob"]
[Result "1-0"]
[WhiteElo "1600"]
[BlackElo "1500"]
[TimeControl "300+3"]
[ECO "C20"]
[Opening "King's Pawn Game"]
[Variant "Standard"]

1. e4 e5 2. Qh5 Nc6 3. Bc4 Nf6 4. Qxf7# 1-0
"""
    target = opener.parse("https://lichess.org/AbCd1234")
    record = opener._from_lichess_pgn(target, pgn, "alice")
    assert record["id"] == "lichess:AbCd1234" and record["site"] == "lichess"
    assert record["white"] == "alice" and record["black"] == "bob"
    assert record["user_color"] == "white"
    assert record["result"] == "1-0" and record["time_class"] == "blitz"
    assert record["time_control"] == "300+3" and record["white_elo"] == 1600
    assert record["opening"] == "King's Pawn Game" and record["played_at"] > 0
    assert record["url"] == "https://lichess.org/AbCd1234"
    assert uci_hash(record["pgn"])[0] == 7
    assert opener._from_lichess_pgn(target, pgn, "bob")["user_color"] == "black"
    assert opener._from_lichess_pgn(target, pgn, "")["user_color"] == "white"

    try:
        opener._from_lichess_pgn(target, pgn.replace('"Standard"', '"Antichess"'), "alice")
    except opener.LinkError as exc:
        assert "standard" in str(exc).lower(), str(exc)
    else:
        raise AssertionError("accepted an Antichess game")
    unfinished = pgn.replace('[Result "1-0"]', '[Result "*"]').replace(" 1-0", " *")
    try:
        opener._from_lichess_pgn(target, unfinished, "alice")
    except opener.LinkError as exc:
        assert "in progress" in str(exc), str(exc)
    else:
        raise AssertionError("accepted an unfinished lichess game")
    print("ok  lichess links parse and become normal game records")


def check_handoff():
    class Fake(http.server.BaseHTTPRequestHandler):
        body = b'{"queued": true}'

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(self.body)))
            self.end_headers()
            self.wfile.write(self.body)

        def log_message(self, *args):
            pass

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    old = os.environ.get("CHESSREVIEW_HOME")
    home = tempfile.mkdtemp(prefix="cr_handoff_")
    os.environ["CHESSREVIEW_HOME"] = home
    try:
        protocol.write_running(httpd.server_address[1])
        link = "chessreview://open?url=https%3A%2F%2Fwww.chess.com%2Fgame%2Flive%2F1"
        assert protocol.handoff(link) is True
        Fake.body = b"[]"  # a stale port now owned by something else
        assert protocol.handoff(link) is False
        Fake.body = b'{"queued": false}'
        assert protocol.handoff(link) is False
        protocol.clear_running()
        assert not os.path.exists(os.path.join(home, "running.json"))
    finally:
        httpd.shutdown()
        httpd.server_close()
        if old is None:
            os.environ.pop("CHESSREVIEW_HOME", None)
        else:
            os.environ["CHESSREVIEW_HOME"] = old
    print("ok  hand-off accepts only this app's queued answer")


def check_live():
    target = opener.parse(HIKARU["url"])
    record = opener.fetch(target, "hikaru")
    assert uci_hash(record["pgn"]) == (HIKARU["plies"], HIKARU["uci_sha256"])
    print("ok  live fetch: %s v %s, %d plies, %s" %
          (record["white"], record["black"], HIKARU["plies"], record["time_class"]))

    # Force the archive path: the callback is the fast path, but the fallback
    # has to produce the same game. Pin the fixture's month so this test does
    # not stop working when the game falls out of the last-12-months window.
    real = opener._callback
    real_months = opener._months
    opener._callback = lambda _target: None
    opener._months = lambda _game: [(2026, 12)]
    try:
        record = opener.fetch(target, "hikaru")
    finally:
        opener._callback = real
        opener._months = real_months
    assert uci_hash(record["pgn"]) == (HIKARU["plies"], HIKARU["uci_sha256"])
    print("ok  archive fallback finds the same game")


if __name__ == "__main__":
    check_parse()
    check_tcn()
    check_records()
    check_lichess()
    check_handoff()
    if "--live" in sys.argv:
        check_live()
    print("all checks passed")
