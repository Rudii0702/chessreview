"""Checks for PGN import/export, progress stats, puzzles, resume and speed modes.

Run from the project root:

    py tools/test_features.py
"""
import io
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))
HOME = tempfile.mkdtemp(prefix="cr_features_")
os.environ["CHESSREVIEW_HOME"] = HOME

import chess  # noqa: E402
import chess.pgn  # noqa: E402

import analyze  # noqa: E402
import labels  # noqa: E402
import pgnio  # noqa: E402
import server  # noqa: E402
import stats  # noqa: E402
import store  # noqa: E402
import sync  # noqa: E402
from errors import Cancelled  # noqa: E402
from labels import ANALYZER_VERSION  # noqa: E402

SAMPLE = """[Event "Club game"]
[Site "Local"]
[Date "2026.01.02"]
[White "Alice"]
[Black "Bob"]
[Result "1-0"]
[WhiteElo "1500"]
[BlackElo "1400"]
[TimeControl "300+0"]

1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 1-0

[Event "Second"]
[Site "Local"]
[Date "2026.01.03"]
[White "Carol"]
[Black "Alice"]
[Result "1-0"]
[TimeControl "60+0"]

1. d4 d5 2. c4 e6 0-1
"""

SIMPLE = """[Event "Resume test"]
[White "A"]
[Black "B"]
[Result "*"]

1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 4. Ba4 Nf6 *
"""


def check_workers():
    assert analyze.review_workers("quiet", 20) == 2
    assert analyze.review_workers("balanced", 20) == 8
    assert analyze.review_workers("fast", 20) == 16
    assert analyze.review_workers("quiet", 1) == 1
    assert analyze.review_workers("balanced", 4) == 2
    assert analyze.review_workers("fast", 4) == 4
    assert analyze.review_workers("quiet", 4) <= analyze.review_workers("fast", 4)
    assert labels.default_performance(4) == "quiet"
    assert labels.default_performance(8) == "balanced"
    assert set(labels.PERFORMANCE_MODES) == {"quiet", "balanced", "fast"}
    print("ok  speed modes pick sensible worker counts and a default")


def check_import():
    records = pgnio.parse_pgn_text(SAMPLE, usernames=["alice"], max_games=10)
    assert len(records) == 2, len(records)
    first, second = records
    assert first["id"].startswith("import:") and second["id"].startswith("import:")
    assert first["white"] == "Alice" and first["black"] == "Bob"
    assert first["result"] == "1-0" and first["time_class"] == "blitz"
    assert first["white_elo"] == 1500 and first["black_elo"] == 1400
    assert first["user_color"] == "white", first["user_color"]
    assert second["user_color"] == "black", second["user_color"]
    assert second["time_class"] == "bullet"
    assert first["played_at"] > 0 and second["played_at"] > first["played_at"]
    # Importing the same text again gives the same ids, so nothing duplicates.
    again = pgnio.parse_pgn_text(SAMPLE, usernames=["alice"], max_games=10)
    assert [r["id"] for r in again] == [r["id"] for r in records]

    # A user who is not in the game gets the white side by default.
    stranger = pgnio.parse_pgn_text(SAMPLE, usernames=["nobody"], max_games=10)
    assert stranger[1]["user_color"] == "white"

    for bad, needle in (("", "No games"), ("not a pgn at all", "No games")):
        try:
            pgnio.parse_pgn_text(bad, usernames=[])
        except ValueError as exc:
            assert needle in str(exc), str(exc)
        else:
            raise AssertionError("accepted empty PGN text")

    variant = SAMPLE.replace("[Event \"Club game\"]", "[Event \"Club game\"]\n[Variant \"Chess960\"]")
    # Only the first game has the variant tag; the other still imports.
    ok = pgnio.parse_pgn_text(variant, usernames=["alice"], max_games=10)
    assert len(ok) == 1 and ok[0]["white"] == "Carol"

    added = store.upsert_games(records)
    assert added == 2, added
    assert store.upsert_games(records) == 0, "importing twice added duplicates"

    all_imported = store.list_games(site="import", limit=10)
    assert len(all_imported) == 2
    assert store.count_games(site="import") == 2
    assert store.count_games(site="import", query="carol") == 1
    assert store.count_games(site="import", result="win") == 1
    assert store.count_games(site="import", result="loss") == 1
    assert store.count_games(site="import", color="black") == 1
    assert store.count_games(site="import", time_class="blitz") == 1
    assert store.count_games(site="import", time_class="bullet") == 1
    page = store.list_games(site="import", limit=1, offset=1)
    assert len(page) == 1

    payload = {"version": ANALYZER_VERSION, "accuracy": {"white": 82.5, "black": 71.0}}
    store.save_analysis(first["id"], payload, 12)
    assert store.count_games(site="import", reviewed="yes") == 1
    assert store.count_games(site="import", reviewed="no") == 1
    reviewed = store.list_games(site="import", reviewed="yes")
    assert len(reviewed) == 1 and reviewed[0]["id"] == first["id"]
    assert reviewed[0]["analyzed"] == 1 and reviewed[0]["acc_white"] == 82.5
    print("ok  PGN import normalises games, avoids duplicates and filters work")


def check_export():
    records = pgnio.parse_pgn_text(SAMPLE, usernames=["alice"], max_games=10)
    report = {
        "version": ANALYZER_VERSION,
        "accuracy": {"white": 88.2, "black": 76.4},
        "engine": {"depth": 16},
        "moves": [
            {"ply": 1, "num": 1, "color": "white", "san": "e4", "class": "best",
             "whiteCpAfter": 25, "mateWhiteAfter": None, "bestSan": "e4",
             "coach": {"text": "A solid move {with a brace}."}},
            {"ply": 2, "num": 1, "color": "black", "san": "e5", "class": "blunder",
             "whiteCpAfter": -400, "mateWhiteAfter": None, "bestSan": "c5",
             "coach": {"text": "This lets the centre go."}},
            {"ply": 3, "num": 2, "color": "white", "san": "Nf3", "class": "great",
             "whiteCpAfter": 0, "mateWhiteAfter": 4, "bestSan": "Nf3",
             "coach": {"text": "Forcing mate."}},
        ],
    }
    text = pgnio.annotate_pgn(records[0], report, "9.9.9")
    assert "[Annotator \"ChessReview 9.9.9\"]" in text
    assert "ChessReviewAccuracy" in text and "88.2" in text and "76.4" in text
    assert "[%eval 0.25]" in text and "[%eval -4.00]" in text and "[%eval #4]" in text
    assert "Best." in text and "Blunder." in text and "Great." in text
    assert "with a brace" in text
    parsed = chess.pgn.read_game(io.StringIO(text))
    assert parsed is not None
    moves = list(parsed.mainline_moves())
    assert len(moves) == 6, len(moves)
    node = parsed.variations[0]
    assert "Best." in (node.comment or "")
    node = node.variations[0]
    assert "Blunder." in (node.comment or "")
    assert chess.pgn.NAG_BLUNDER in node.nags
    node = node.variations[0]
    assert "Great." in (node.comment or "")
    # A plain export without a review still produces a valid PGN.
    plain = pgnio.annotate_pgn(records[0], None, "")
    assert "[Event \"Club game\"]" in plain
    # Braces inside coach text must never close the PGN comment early.
    assert "{" not in text.split("[%eval 0.25]")[1].split("}")[0]
    print("ok  annotated PGN export writes comments, marks and evaluations")


def _report(acc_white, acc_black, counts_white, counts_black, moves, opening=""):
    return {
        "version": ANALYZER_VERSION,
        "accuracy": {"white": acc_white, "black": acc_black},
        "acpl": {"white": 30, "black": 40},
        "counts": {"white": counts_white, "black": counts_black},
        "opening": {"name": opening},
        "moves": moves,
    }


def check_stats():
    rows = [
        {"id": "g1", "white": "alice", "black": "bob", "result": "1-0", "user_color": "white",
         "time_class": "blitz", "played_at": 100, "opening": "",
         "analysis": _report(80.0, 70.0, {"good": 8, "blunder": 1, "miss": 1, "mistake": 1},
                             {"good": 10}, [], "Sicilian Defense: Najdorf")},
        {"id": "g2", "white": "alice", "black": "carol", "result": "0-1", "user_color": "white",
         "time_class": "blitz", "played_at": 200, "opening": "Sicilian Defense: Dragon",
         "analysis": _report(60.0, 75.0, {"good": 5, "blunder": 1}, {"good": 9}, [])},
        {"id": "g3", "white": "dave", "black": "alice", "result": "1/2-1/2", "user_color": "black",
         "time_class": "rapid", "played_at": 300, "opening": "French Defense: Advance",
         "analysis": _report(70.0, 75.0, {"good": 9}, {"good": 5, "mistake": 1}, [])},
        {"id": "g4", "white": "erin", "black": "alice", "result": "0-1", "user_color": "black",
         "time_class": "rapid", "played_at": 400, "opening": "French Defense: Winawer",
         "analysis": _report(65.0, 85.0, {"good": 9}, {"good": 8}, [])},
    ]
    progress = stats.build_progress(rows)
    summary = progress["summary"]
    assert summary["reviews"] == 4
    assert summary["accuracy"] == 75.0, summary["accuracy"]
    assert summary["blunders"] == 3
    assert summary["blunder_rate"] > 0
    assert [g["id"] for g in progress["games"]] == ["g1", "g2", "g3", "g4"]
    white = progress["byColor"]["white"]
    assert (white["games"], white["wins"], white["draws"], white["losses"], white["score"]) == (2, 1, 0, 1, 50.0)
    black = progress["byColor"]["black"]
    assert (black["games"], black["wins"], black["draws"], black["losses"], black["score"]) == (2, 1, 1, 0, 75.0)
    assert set(progress["byTime"]) == {"blitz", "rapid"}
    openings = progress["openings"]
    assert len(openings) == 2
    assert openings[0]["name"] == "Sicilian Defense" and openings[0]["score"] == 50.0
    assert openings[0]["games"] == 2 and openings[0]["accuracy"] == 70.0
    assert openings[1]["name"] == "French Defense" and openings[1]["score"] == 75.0
    empty = stats.build_progress([])
    assert empty["summary"]["reviews"] == 0 and empty["openings"] == []

    moves = [
        {"ply": 1, "num": 1, "color": "white", "san": "e4", "uci": "e2e4", "class": "best",
         "bestUci": "e2e4", "bestSan": "e4", "cpLoss": 0, "delta": 0, "fenBefore": "start",
         "coach": {"text": "fine", "notes": {}}, "pvSan": ["e4"]},
        {"ply": 2, "num": 1, "color": "black", "san": "e5", "uci": "e7e5", "class": "blunder",
         "bestUci": "e7e6", "bestSan": "e6", "cpLoss": 500, "delta": 0.5, "fenBefore": "x",
         "coach": {"text": "black blunder", "notes": {}}, "pvSan": ["e6"]},
        {"ply": 3, "num": 2, "color": "white", "san": "Qh5", "uci": "d1h5", "class": "miss",
         "bestUci": "g1f3", "bestSan": "Nf3", "cpLoss": 300, "delta": 0.35, "fenBefore": "y",
         "coach": {"text": "missed the win", "notes": {}}, "pvSan": ["Nf3", "Nc6"]},
        {"ply": 4, "num": 2, "color": "white", "san": "d4", "uci": "d2d4", "class": "mistake",
         "bestUci": "d2d4", "bestSan": "d4", "cpLoss": 90, "delta": 0.12, "fenBefore": "z",
         "coach": {"text": "best move", "notes": {}}, "pvSan": ["d4"]},
    ]
    puzzle_rows = [
        {"id": "g1", "white": "alice", "black": "bob", "result": "1-0", "user_color": "white",
         "played_at": 100, "opening": "Italian Game", "analysis": _report(80, 70, {}, {}, moves)},
        {"id": "g3", "white": "dave", "black": "alice", "result": "1/2-1/2", "user_color": "black",
         "played_at": 300, "opening": "", "analysis": _report(70, 75, {}, {}, moves[1:2])},
    ]
    puzzles = stats.build_puzzles(puzzle_rows)
    assert len(puzzles) == 2, len(puzzles)
    # Blunders come before misses. Only the user's own moves count: the white
    # blunder in g1 is made by the opponent, and the white "mistake" was
    # actually the top move, so neither becomes a puzzle.
    assert puzzles[0]["class"] == "blunder" and puzzles[0]["ply"] == 2
    assert puzzles[0]["color"] == "black" and puzzles[0]["bestSan"] == "e6"
    assert puzzles[0]["id"] == "g3:2" and puzzles[0]["coach"] == "black blunder"
    assert puzzles[1]["class"] == "miss" and puzzles[1]["ply"] == 3
    assert puzzles[1]["color"] == "white" and puzzles[1]["bestSan"] == "Nf3"
    assert puzzles[1]["id"] == "g1:3" and puzzles[1]["opening"] == "Italian Game"
    assert puzzles[1]["pvSan"] == ["Nf3", "Nc6"]
    white_only = stats.build_puzzles(puzzle_rows[:1])
    assert len(white_only) == 1 and white_only[0]["color"] == "white"
    print("ok  progress stats and puzzles come from saved reviews")


class FakePool:
    mode = "cancel"
    resume_seen = None

    def __init__(self, path, workers=None, hash_mb=64):
        self.name = "Fakefish"

    def close(self):
        pass

    def _lines(self, board, multipv):
        legal = sorted(board.legal_moves, key=lambda m: m.uci())
        best = legal[0]
        cp = 20 + len(legal)
        first = {"cp": cp, "mate": None, "pv": [best.uci()], "depth": 18}
        if multipv > 1:
            second = legal[1].uci() if len(legal) > 1 else best.uci()
            return [first, {"cp": cp - 150, "mate": None, "pv": [second], "depth": 18}]
        return [first]

    def analyse_many(self, boards, depth, multipv=1, progress=None, cancel=None,
                     offset=0, total=0, nodes=None, prefilled=None):
        results = [None] * len(boards)
        if isinstance(prefilled, list) and len(prefilled) == len(boards):
            results = list(prefilled)
        if FakePool.mode == "cancel":
            for i in range(len(boards)):
                if results[i] is None:
                    results[i] = self._lines(boards[i], multipv)
                    if progress:
                        progress(offset + sum(1 for r in results if r is not None), total)
                    break
            raise Cancelled("cancelled", results)
        FakePool.resume_seen = [i for i, r in enumerate(results) if r is None]
        for i in range(len(boards)):
            if results[i] is None:
                results[i] = self._lines(boards[i], multipv)
                if progress:
                    progress(offset + sum(1 for r in results if r is not None), total)
        return results


def check_resume_and_partials():
    game_id = store.list_games(site="import", limit=10)[0]["id"]
    store.delete_partial(game_id)
    store.save_partial(game_id, 12, "key-a", [[{"cp": 30, "mate": None, "pv": [], "depth": 18}], None])
    got = store.get_partial(game_id, 12, "key-a")
    assert got and got["raw"][0][0]["cp"] == 30 and got["raw"][1] is None
    assert store.get_partial(game_id, 14, "key-a") is None
    assert store.get_partial(game_id, 12, "key-b") is None
    assert store.get_game(game_id)["resumable"] is True
    store.delete_partial(game_id)
    assert store.get_game(game_id)["resumable"] is False
    assert store.get_partial(game_id) is None

    original_find = analyze.find_engine
    original_pool = analyze.EnginePool
    analyze.find_engine = lambda path=None: "fake.exe"
    analyze.EnginePool = FakePool
    try:
        saved = {}
        FakePool.mode = "cancel"
        try:
            analyze.review_game(SIMPLE, depth=12, saved=None,
                                on_partial=lambda raw: saved.update(raw=raw))
        except Cancelled:
            pass
        else:
            raise AssertionError("a stopped review did not raise Cancelled")
        partial = saved.get("raw")
        assert isinstance(partial, list) and len(partial) == 9, partial
        assert partial[0] and partial[1] is None

        FakePool.mode = "resume"
        FakePool.resume_seen = None
        progress = []
        resumed = analyze.review_game(
            SIMPLE, depth=12,
            progress=lambda done, total: progress.append((done, total)),
            saved=partial, on_partial=lambda raw: saved.update(raw=raw))
        assert FakePool.resume_seen == list(range(1, 9)), FakePool.resume_seen
        assert len(resumed["moves"]) == 8
        assert resumed["engine"]["name"] == "Fakefish"
        # Position 1 was already saved, so the first new count is 2.
        assert progress and progress[0][0] == 2 and progress[-1] == (9, 9), progress

        fresh = analyze.review_game(SIMPLE, depth=12)
        assert fresh["accuracy"] == resumed["accuracy"], (fresh["accuracy"], resumed["accuracy"])
        assert [m["class"] for m in fresh["moves"]] == [m["class"] for m in resumed["moves"]]
    finally:
        analyze.find_engine = original_find
        analyze.EnginePool = original_pool
    print("ok  a cancelled review keeps its finished positions and resumes from them")


def _game_record(gid, opening, pgn, played_at, result="1-0", user_color="white"):
    return {
        "id": gid, "site": "import", "site_game_id": gid.split(":")[-1], "url": "",
        "white": "Alice", "black": "Bob", "white_elo": 1500, "black_elo": 1400,
        "result": result, "time_class": "blitz", "time_control": "300+0",
        "played_at": played_at, "pgn": pgn, "eco": "", "opening": opening,
        "user_color": user_color,
    }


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


def check_cache_old_reviews_and_filters():
    # One import can now hold many more than 50 games and a large file.
    assert pgnio.MAX_IMPORT_GAMES >= 1000, pgnio.MAX_IMPORT_GAMES
    assert pgnio.MAX_PGN_CHARS >= 40_000_000, pgnio.MAX_PGN_CHARS
    one = "[Event \"Bulk\"]\n[White \"A\"]\n[Black \"B\"]\n[Result \"1-0\"]\n\n1. e4 e5 1-0\n\n"
    bulk = "".join(one.replace("[Event \"Bulk\"]", "[Event \"Bulk %d\"]" % i) for i in range(60))
    many = pgnio.parse_pgn_text(bulk, usernames=["a"], max_games=1000)
    assert len(many) == 60, len(many)

    # PGN clock comments become seconds left on each move.
    assert server._clock_seconds("blah [%clk 0:04:58.5]") == 298.5
    assert server._clock_seconds("no clock here") is None
    clocks_pgn = ("[Event \"Clocks\"]\n[White \"A\"]\n[Black \"B\"]\n[Result \"*\"]\n\n"
                  "1. e4 {[%clk 0:04:55]} e5 {[%clk 1:00:00]} 2. Nf3 {[%clk 0:04:40]} Nc6 *\n")
    parsed = server._game_moves(clocks_pgn)
    assert [m.get("clock") for m in parsed["moves"]] == [295.0, 3600.0, 280.0, None], parsed["moves"]

    # Lichess sync asks for clocks so the time check has data.
    original_get = sync._get
    seen = []

    def fake_get(url, accept=None):
        seen.append(url)
        if "/api/user/" in url:
            return json.dumps({"username": "tester"}).encode("utf-8")
        body = ("[Event \"L\"]\n[Site \"https://lichess.org/AbCd1234\"]\n[White \"Tester\"]\n"
                "[Black \"Other\"]\n[Result \"1-0\"]\n[TimeControl \"300+0\"]\n"
                "[UTCDate \"2026.01.02\"]\n[UTCTime \"10:00:00\"]\n\n1. e4 e5 1-0\n")
        return body.encode("utf-8")

    sync._get = fake_get
    try:
        fetched = sync.fetch_lichess("tester", max_games=5)
    finally:
        sync._get = original_get
    assert fetched and fetched[0]["id"] == "lichess:AbCd1234", fetched
    assert any("clocks=true" in url for url in seen), seen

    # Old-analyzer reviews stay visible, are marked old and can be refreshed.
    old_id = "import:old1"
    old_pgn = ("[Event \"Old\"]\n[White \"Alice\"]\n[Black \"Bob\"]\n[Result \"1-0\"]\n\n"
               "1. e4 e5 2. Qh5 Nc6 1-0\n")
    assert store.upsert_games([_game_record(old_id, "Italian Game", old_pgn, 50)]) == 1
    old_payload = {
        "version": ANALYZER_VERSION - 1,
        "accuracy": {"white": 64.0, "black": 70.0},
        "acpl": {"white": 40, "black": 35},
        "counts": {"white": {"blunder": 1}, "black": {}},
        "moves": [], "opening": {"name": "Italian Game"},
    }
    store.save_analysis(old_id, old_payload, 12)
    old_rows = store.list_games(reviewed="old", limit=50)
    assert [r["id"] for r in old_rows] == [old_id], old_rows
    assert old_rows[0]["old"] == 1 and old_rows[0]["analyzed"] == 1
    yes = store.list_games(reviewed="yes", limit=50)
    assert old_id in [r["id"] for r in yes], yes
    assert next(r for r in yes if r["id"] == old_id)["old"] == 1
    assert all(r["old"] == 0 for r in yes if r["id"] != old_id)
    loaded = store.get_game(old_id)
    assert loaded.get("analysisOld") is True and loaded["analysis"]["accuracy"]["white"] == 64.0
    assert any(r["id"] == old_id for r in store.list_review_rows())
    assert store.count_games(reviewed="old") >= 1

    # Refreshing replaces the old review with a current one and a cached puzzle.
    new_payload = {
        "version": ANALYZER_VERSION,
        "accuracy": {"white": 72.0, "black": 70.0},
        "acpl": {"white": 30, "black": 35},
        "counts": {"white": {"blunder": 1, "good": 9}, "black": {"good": 8}},
        "opening": {"name": "Italian Game"},
        "moves": [{"ply": 3, "num": 2, "color": "white", "san": "Qh5", "uci": "d1h5",
                   "class": "blunder", "bestUci": "g1f3", "bestSan": "Nf3",
                   "cpLoss": 350, "delta": 0.3,
                   "fenBefore": "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2",
                   "coach": {"text": "Qh5 loses time.", "notes": {}}, "pvSan": ["Nf3"]}],
    }
    store.save_analysis(old_id, new_payload, 14)
    assert not store.get_game(old_id).get("analysisOld")
    assert store.list_games(reviewed="old", limit=50) == []
    assert any(e["id"] == old_id and e["accuracy"] == 72.0 for e in store.list_progress_entries())
    assert any(p["id"] == old_id + ":3" for p in store.list_puzzle_items())

    # Deleting the cache version and rows makes the next call rebuild them.
    conn = store.connect()
    conn.execute("DELETE FROM settings WHERE k='review.cache_v'")
    conn.execute("DELETE FROM review_progress")
    conn.execute("DELETE FROM review_puzzles")
    conn.commit()
    conn.close()
    entries = store.list_progress_entries()
    assert any(e["id"] == old_id and e["accuracy"] == 72.0 for e in entries), entries
    puzzles = store.list_puzzle_items()
    assert any(p["id"] == old_id + ":3" and p["bestSan"] == "Nf3" for p in puzzles), puzzles

    # Progress filters, older note and recent-form comparison.
    sample = []
    for i in range(25):
        opening = ("Sicilian Defense: Najdorf" if i % 2
                   else "French Defense: Advance")
        sample.append({
            "id": "e%d" % i,
            "version": ANALYZER_VERSION if i >= 5 else ANALYZER_VERSION - 1,
            "played_at": 1000 + i, "white": "Me", "black": "Opp%d" % i,
            "color": "white", "opponent": "Opp%d" % i,
            "result": "win" if i % 2 == 0 else "loss",
            "accuracy": 60.0 + i, "acpl": 40, "moves": 20, "blunders": i % 3,
            "severe": i % 3, "blunder_rate": 5.0, "opening": opening,
            "opening_short": opening.split(":")[0].strip(),
            "time_class": "blitz", "site": "lichess" if i % 2 else "import",
        })
    prog = stats.build_progress_from_entries(sample)
    assert prog["summary"]["matching"] == 25 and prog["summary"]["older"] == 5
    assert prog["compare"]["last"]["games"] == 10 and prog["compare"]["prev"]["games"] == 10
    assert prog["compare"]["last"]["accuracy"] > prog["compare"]["prev"]["accuracy"]
    opening = next(o for o in prog["openings"] if o["name"] == "Sicilian Defense")
    assert len(opening["games_list"]) == opening["games"]
    assert set(opening["games_list"][0]) >= {"id", "opponent", "result", "accuracy"}
    filtered = stats.build_progress_from_entries(sample, last_n=10, site="lichess")
    assert filtered["filters"] == {"last": 10, "site": "lichess"}
    assert filtered["summary"]["matching"] == 12 and filtered["summary"]["reviews"] == 10
    assert all(g["site"] == "lichess" for g in filtered["games"])
    none = stats.build_progress_from_entries(sample, site="chesscom")
    assert none["summary"]["matching"] == 0 and none["games"] == []

    # Spaced puzzle order and stored results.
    now = 1_700_000_000
    items = [
        {"id": "p1", "class": "blunder", "cpLoss": 500, "delta": 0.5, "played_at": 10},
        {"id": "p2", "class": "mistake", "cpLoss": 150, "delta": 0.15, "played_at": 30},
        {"id": "p3", "class": "miss", "cpLoss": 300, "delta": 0.3, "played_at": 20},
        {"id": "p4", "class": "blunder", "cpLoss": 400, "delta": 0.4, "played_at": 5},
        {"id": "p5", "class": "mistake", "cpLoss": 100, "delta": 0.1, "played_at": 1},
    ]
    results = {
        "p1": {"solved": 0, "due_at": now - 10},
        "p2": {"solved": 1, "due_at": now - 10},
        "p4": {"solved": 0, "due_at": now + 86400},
        "p5": {"solved": 1, "due_at": now + 604800},
    }
    ordered = stats.build_puzzles_from_items(items, results=results, now=now)
    assert [p["id"] for p in ordered] == ["p1", "p2", "p3", "p4", "p5"], [p["id"] for p in ordered]
    assert ordered[0]["due"] and ordered[0]["practised"] and not ordered[0]["solvedBefore"]
    assert ordered[1]["due"] and ordered[1]["solvedBefore"]
    assert not ordered[2]["practised"] and not ordered[2]["due"]
    assert ordered[3]["practised"] and not ordered[3]["due"]
    assert ordered[4]["solvedBefore"] and not ordered[4]["due"]
    store.save_puzzle_result("pz-solved", True, now=now)
    store.save_puzzle_result("pz-revealed", False, now=now)
    saved = store.get_puzzle_results()
    assert saved["pz-solved"]["due_at"] == now + 7 * 86400 and saved["pz-solved"]["solved"] == 1
    assert saved["pz-revealed"]["due_at"] == now + 86400 and saved["pz-revealed"]["solved"] == 0

    # Opening drills come from the user's worst openings with enough games.
    pgn1 = _pgn_from_san("e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 a6 Be3 e5")
    pgn2 = _pgn_from_san("e4 c5 Nc3 Nc6 g3 g6 Bg2 Bg7")
    sic = [
        _game_record("import:sic1", "Sicilian Defense: Najdorf", pgn1, 500),
        _game_record("import:sic2", "Sicilian Defense: Closed", pgn2, 600),
    ]
    store.upsert_games(sic)
    for i, rec in enumerate(sic):
        store.save_analysis(rec["id"], {
            "version": ANALYZER_VERSION,
            "accuracy": {"white": 60.0 + i, "black": 70.0},
            "acpl": {"white": 30, "black": 40},
            "counts": {"white": {"blunder": 1}, "black": {}},
            "moves": [], "opening": {"name": rec["opening"]},
        }, 14)
    drills = stats.build_opening_drills(store.list_review_rows())
    assert drills["openings"] and drills["openings"][0]["name"] == "Sicilian Defense", drills["openings"]
    assert drills["openings"][0]["games"] == 2 and drills["openings"][0]["color"] == "white"
    assert 1 <= len(drills["drills"]) <= 40
    seen_ids = set()
    for drill in drills["drills"]:
        assert drill["kind"] == "opening"
        assert drill["openingShort"] == "Sicilian Defense"
        assert drill["color"] == "white" and 1 <= drill["ply"] <= 14
        assert drill["id"] not in seen_ids
        seen_ids.add(drill["id"])
        accepted = drill["accepted"]
        assert 1 <= len(accepted) <= 4
        assert all(a.get("uci") and a.get("san") for a in accepted)
        assert drill["bestUci"] == accepted[0]["uci"]
        assert drill["bestSan"] == accepted[0]["san"]
    print("ok  cache, old reviews, filters, puzzle memory and opening drills work")


def main():
    check_workers()
    check_import()
    check_export()
    check_stats()
    check_resume_and_partials()
    check_cache_old_reviews_and_filters()


if __name__ == "__main__":
    try:
        main()
        print("all feature checks passed")
    finally:
        shutil.rmtree(HOME, ignore_errors=True)
