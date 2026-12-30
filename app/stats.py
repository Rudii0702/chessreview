"""Progress summary, opening drills and mistake puzzles built from saved reviews."""
import io
import time

from labels import ANALYZER_VERSION

SEVERITY = {"blunder": 0, "miss": 1, "mistake": 2}
TIME_GROUPS = ("bullet", "blitz", "rapid", "classical", "daily")
SLIP_CLASSES = ("blunder", "miss", "mistake")


def _user_color(game):
    return "black" if (game.get("user_color") == "black") else "white"


def _result(game, color):
    result = str(game.get("result") or "").strip()
    if result == "1/2-1/2":
        return "draw"
    if result not in ("1-0", "0-1"):
        return "unknown"
    white_won = result == "1-0"
    won = white_won == (color == "white")
    return "win" if won else "loss"


def _opening(game, analysis):
    name = str(game.get("opening") or "").strip()
    if not name:
        name = str(((analysis or {}).get("opening") or {}).get("name") or "").strip()
    return name or "Unknown opening"


def _short_opening(name):
    return name.split(":")[0].strip() or name


def _tally(games):
    wins = sum(1 for g in games if g["result"] == "win")
    draws = sum(1 for g in games if g["result"] == "draw")
    losses = sum(1 for g in games if g["result"] == "loss")
    known = wins + draws + losses
    return {
        "games": len(games), "wins": wins, "draws": draws, "losses": losses,
        "score": round(100.0 * (wins + 0.5 * draws) / known, 1) if known else 0.0,
    }


def progress_entry(row):
    """A small summary of one reviewed game, or None when it has no accuracy."""
    analysis = row.get("analysis") or {}
    color = _user_color(row)
    acc = (analysis.get("accuracy") or {}).get(color)
    if acc is None:
        return None
    counts = ((analysis.get("counts") or {}).get(color)) or {}
    moves = sum(int(v or 0) for v in counts.values())
    blunders = int(counts.get("blunder") or 0) + int(counts.get("miss") or 0)
    severe = blunders + int(counts.get("mistake") or 0)
    opening = _opening(row, analysis)
    return {
        "id": row.get("id"),
        "version": int(analysis.get("version") or 0),
        "played_at": int(row.get("played_at") or 0),
        "white": row.get("white") or "",
        "black": row.get("black") or "",
        "color": color,
        "opponent": (row.get("white") if color == "black" else row.get("black")) or "",
        "result": _result(row, color),
        "accuracy": round(float(acc), 1),
        "acpl": int((analysis.get("acpl") or {}).get(color) or 0),
        "moves": moves,
        "blunders": blunders,
        "severe": severe,
        "blunder_rate": round(100.0 * blunders / moves, 1) if moves else 0.0,
        "opening": opening,
        "opening_short": _short_opening(opening),
        "time_class": row.get("time_class") or "unknown",
        "site": row.get("site") or "",
    }


def _slice_stats(group):
    if not group:
        return None
    moves = sum(g["moves"] for g in group)
    blunders = sum(g["blunders"] for g in group)
    tally = _tally(group)
    return {
        "games": len(group),
        "accuracy": round(sum(g["accuracy"] for g in group) / len(group), 1),
        "acpl": int(round(sum(g["acpl"] for g in group) / len(group))),
        "blunder_rate": round(100.0 * blunders / moves, 1) if moves else 0.0,
        "score": tally["score"],
    }


def build_progress_from_entries(entries, last_n=0, site=None):
    """Progress over compact entries, with filters and a recent-form comparison."""
    games = []
    for entry in entries or []:
        if not isinstance(entry, dict) or entry.get("accuracy") is None:
            continue
        if site and site != "all" and (entry.get("site") or "") != site:
            continue
        games.append(dict(entry))
    games.sort(key=lambda g: (int(g.get("played_at") or 0), g.get("id") or ""))

    # Last 10 reviews against the 10 before them, for the same filter.
    last10, prev10 = _slice_stats(games[-10:]), _slice_stats(games[-20:-10])
    compare = {"last": last10, "prev": prev10} if last10 else None

    shown = games[-int(last_n):] if last_n and int(last_n) > 0 else games
    total_moves = sum(g["moves"] for g in shown)
    total_blunders = sum(g["blunders"] for g in shown)
    total_severe = sum(g["severe"] for g in shown)
    summary = {
        "reviews": len(shown),
        "matching": len(games),
        "accuracy": round(sum(g["accuracy"] for g in shown) / len(shown), 1) if shown else 0.0,
        "acpl": int(round(sum(g["acpl"] for g in shown) / len(shown))) if shown else 0,
        "blunder_rate": round(100.0 * total_blunders / total_moves, 1) if total_moves else 0.0,
        "severe_rate": round(100.0 * total_severe / total_moves, 1) if total_moves else 0.0,
        "blunders": total_blunders,
        "moves": total_moves,
        "older": sum(1 for g in shown if int(g.get("version") or 0) < ANALYZER_VERSION),
    }

    by_color = {}
    for color in ("white", "black"):
        group = [g for g in shown if g["color"] == color]
        if group:
            by_color[color] = _tally(group)

    by_time = {}
    for g in shown:
        key = g["time_class"] if g["time_class"] in TIME_GROUPS else "other"
        by_time.setdefault(key, []).append(g)
    time_stats = {key: _tally(group) for key, group in sorted(by_time.items())}

    opening_groups = {}
    for g in shown:
        opening_groups.setdefault(g["opening_short"], []).append(g)
    openings = []
    for name, group in opening_groups.items():
        if len(group) < 2:
            continue
        item = _tally(group)
        item["name"] = name
        item["accuracy"] = round(sum(g["accuracy"] for g in group) / len(group), 1)
        item["games_list"] = [
            {"id": g["id"], "opponent": g.get("opponent") or "", "color": g["color"],
             "result": g["result"], "accuracy": g["accuracy"],
             "played_at": g.get("played_at") or 0}
            for g in sorted(group, key=lambda x: -int(x.get("played_at") or 0))[:50]
        ]
        openings.append(item)
    openings.sort(key=lambda item: (item["score"], -item["games"], item["accuracy"]))

    return {
        "games": shown[-100:],
        "summary": summary,
        "byColor": by_color,
        "byTime": time_stats,
        "openings": openings[:6],
        "compare": compare,
        "filters": {"last": int(last_n or 0), "site": site or "all"},
    }


def build_progress(rows, last_n=0, site=None):
    """Progress from full review rows (used by older callers and tests)."""
    entries = []
    for row in rows or []:
        entry = progress_entry(row)
        if entry:
            entries.append(entry)
    return build_progress_from_entries(entries, last_n=last_n, site=site)


# ---------------------------------------------------------------- puzzles

def puzzles_for_row(row):
    """Every puzzle position from one saved review of the user's own mistakes."""
    analysis = row.get("analysis") or {}
    color = _user_color(row)
    out = []
    for mv in analysis.get("moves") or []:
        cls = mv.get("class")
        if cls not in SEVERITY or mv.get("color") != color:
            continue
        best = str(mv.get("bestUci") or "").lower()
        fen = mv.get("fenBefore") or ""
        if not best or not fen:
            continue
        if str(mv.get("uci") or "").lower() == best:
            continue
        notes = (mv.get("coach") or {}).get("notes") or {}
        out.append({
            "id": "%s:%s" % (row.get("id"), mv.get("ply")),
            "kind": "mistake",
            "gameId": row.get("id"),
            "ply": int(mv.get("ply") or 0),
            "fen": fen,
            "color": color,
            "num": mv.get("num"),
            "san": mv.get("san") or "",
            "uci": mv.get("uci") or "",
            "class": cls,
            "bestUci": best,
            "bestSan": mv.get("bestSan") or "",
            "cpLoss": int(mv.get("cpLoss") or 0),
            "delta": mv.get("delta") or 0,
            "coach": (mv.get("coach") or {}).get("text") or "",
            "pvSan": mv.get("pvSan") or [],
            "line": notes.get("line") or [],
            "opening": _opening(row, analysis),
            "white": row.get("white") or "",
            "black": row.get("black") or "",
            "played_at": int(row.get("played_at") or 0),
        })
    return out


def build_puzzles_from_items(items, results=None, now=None, limit=100):
    """Order puzzles: due reviews first, then new ones, then recent answers."""
    results = results or {}
    now = int(now if now is not None else time.time())
    decorated = []
    for item in items or []:
        p = dict(item)
        rec = results.get(p.get("id")) or {}
        p["practised"] = bool(rec)
        p["solvedBefore"] = bool(rec.get("solved"))
        due_at = int(rec.get("due_at") or 0)
        p["due"] = bool(rec and due_at and now >= due_at)
        decorated.append(p)

    def group(p):
        if p["practised"]:
            if p["due"]:
                return 0 if not p["solvedBefore"] else 1
            return 3 if not p["solvedBefore"] else 4
        return 2

    decorated.sort(key=lambda p: (
        group(p), SEVERITY.get(p.get("class"), 9),
        -int(p.get("cpLoss") or 0), -float(p.get("delta") or 0),
        -int(p.get("played_at") or 0)))
    return decorated[:limit]


def build_puzzles(rows, limit=100, results=None, now=None):
    """Puzzles from full review rows (used by older callers and tests)."""
    items = []
    for row in rows or []:
        items.extend(puzzles_for_row(row))
    return build_puzzles_from_items(items, results=results, now=now, limit=limit)


# ---------------------------------------------------------------- opening drills

def _book_name_matches(book_name, short):
    def norm(text):
        clean = str(text or "").lower().replace("defence", "defense").replace("'", "")
        clean = clean.replace("-", " ")
        return " ".join(clean.split())
    a, b = norm(book_name), norm(short)
    if not a or not b:
        return False
    return a == b or a.startswith(b + ":") or a.startswith(b + " ") or a.startswith(b + ",")


def build_opening_drills(rows, limit=40, per_opening=4):
    """Book-move quizzes from the openings where you score worst.

    Positions come from your own games in that opening. Any book move is
    accepted; the answer shows the other book moves too.
    """
    import chess
    import chess.pgn
    import openings

    by_short = {}
    for row in rows or []:
        entry = progress_entry(row)
        if not entry:
            continue
        short = entry["opening_short"]
        if not short or short == "Unknown opening":
            continue
        by_short.setdefault(short, []).append((row, entry))

    cands = []
    for short, pairs in by_short.items():
        if len(pairs) < 2:
            continue
        entries = [e for _, e in pairs]
        tally = _tally(entries)
        tally["name"] = short
        tally["accuracy"] = round(sum(e["accuracy"] for e in entries) / len(entries), 1)
        colors = [e["color"] for e in entries]
        tally["color"] = "black" if colors.count("black") > colors.count("white") else "white"
        cands.append(tally)
    cands.sort(key=lambda item: (item["score"], -item["games"], item["accuracy"]))

    drills = []
    seen = set()
    for op in cands[:4]:
        short = op["name"]
        color = op["color"]
        made = 0
        pairs = sorted(by_short[short], key=lambda pair: -int(pair[1].get("played_at") or 0))
        for row, entry in pairs:
            if made >= per_opening:
                break
            if entry["color"] != color:
                continue
            try:
                game = chess.pgn.read_game(io.StringIO(row.get("pgn") or ""))
                moves = list(game.mainline_moves()) if game is not None else []
            except Exception:  # noqa: BLE001 - a bad PGN only skips this game
                continue
            if not moves:
                continue
            board = game.board()
            user_white = color == "white"
            for ply, move in enumerate(moves[:14], start=1):
                if made >= per_opening:
                    break
                try:
                    san = board.san(move)
                except ValueError:
                    break
                if (board.turn == chess.WHITE) == user_white:
                    legal_books = []
                    for uci in openings.book_moves(board):
                        try:
                            bm = chess.Move.from_uci(uci)
                        except ValueError:
                            continue
                        if bm in board.legal_moves:
                            legal_books.append(bm)
                    if legal_books:
                        after = board.copy(stack=False)
                        after.push(move)
                        hit_before = openings.lookup(board)
                        hit_after = openings.lookup(after)
                        name_before = hit_before[1] if hit_before else ""
                        name_after = hit_after[1] if hit_after else ""
                        in_opening = (_book_name_matches(name_before, short)
                                      or _book_name_matches(name_after, short))
                        if in_opening:
                            accepted, seen_uci = [], set()
                            for bm in legal_books:
                                if bm.uci() in seen_uci:
                                    continue
                                seen_uci.add(bm.uci())
                                accepted.append({"uci": bm.uci(), "san": board.san(bm)})
                                if len(accepted) >= 4:
                                    break
                            fen = board.fen()
                            key = (short, fen)
                            if accepted and key not in seen:
                                seen.add(key)
                                drills.append({
                                    "id": "%s:%d" % (row.get("id"), ply),
                                    "kind": "opening",
                                    "gameId": row.get("id"),
                                    "ply": ply,
                                    "fen": fen,
                                    "color": color,
                                    "num": board.fullmove_number,
                                    "san": san,
                                    "uci": move.uci(),
                                    "class": "book",
                                    "bestUci": accepted[0]["uci"],
                                    "bestSan": accepted[0]["san"],
                                    "accepted": accepted,
                                    "cpLoss": 0,
                                    "delta": 0,
                                    "coach": "",
                                    "pvSan": [a["san"] for a in accepted],
                                    "opening": entry["opening"],
                                    "openingShort": short,
                                    "white": row.get("white") or "",
                                    "black": row.get("black") or "",
                                    "played_at": int(row.get("played_at") or 0),
                                })
                                made += 1
                board.push(move)

    counts = {}
    for d in drills:
        counts[d["openingShort"]] = counts.get(d["openingShort"], 0) + 1
    opening_list = []
    for op in cands:
        n = counts.get(op["name"], 0)
        if n:
            opening_list.append({
                "name": op["name"], "games": op["games"], "score": op["score"],
                "accuracy": op["accuracy"], "color": op["color"], "drills": n,
            })
    return {"drills": drills[:limit], "openings": opening_list}
