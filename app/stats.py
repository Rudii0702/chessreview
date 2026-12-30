"""Progress summary and mistake puzzles built from saved reviews."""
SEVERITY = {"blunder": 0, "miss": 1, "mistake": 2}
TIME_GROUPS = ("bullet", "blitz", "rapid", "classical", "daily")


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


def build_progress(rows):
    """Accuracy trend, blunder rate, results and opening leaks for saved reviews."""
    games = []
    for row in rows:
        analysis = row.get("analysis") or {}
        color = _user_color(row)
        acc = (analysis.get("accuracy") or {}).get(color)
        if acc is None:
            continue
        counts = ((analysis.get("counts") or {}).get(color)) or {}
        moves = sum(int(v or 0) for v in counts.values())
        blunders = int(counts.get("blunder") or 0) + int(counts.get("miss") or 0)
        severe = blunders + int(counts.get("mistake") or 0)
        opening = _opening(row, analysis)
        games.append({
            "id": row.get("id"),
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
        })
    games.sort(key=lambda g: (g["played_at"], g["id"] or ""))

    total_moves = sum(g["moves"] for g in games)
    total_blunders = sum(g["blunders"] for g in games)
    total_severe = sum(g["severe"] for g in games)
    summary = {
        "reviews": len(games),
        "accuracy": round(sum(g["accuracy"] for g in games) / len(games), 1) if games else 0.0,
        "acpl": int(round(sum(g["acpl"] for g in games) / len(games))) if games else 0,
        "blunder_rate": round(100.0 * total_blunders / total_moves, 1) if total_moves else 0.0,
        "severe_rate": round(100.0 * total_severe / total_moves, 1) if total_moves else 0.0,
        "blunders": total_blunders,
        "moves": total_moves,
    }

    by_color = {}
    for color in ("white", "black"):
        group = [g for g in games if g["color"] == color]
        if group:
            by_color[color] = _tally(group)

    by_time = {}
    for g in games:
        key = g["time_class"] if g["time_class"] in TIME_GROUPS else "other"
        by_time.setdefault(key, []).append(g)
    time_stats = {key: _tally(group) for key, group in sorted(by_time.items())}

    opening_groups = {}
    for g in games:
        opening_groups.setdefault(g["opening_short"], []).append(g)
    openings = []
    for name, group in opening_groups.items():
        if len(group) < 2:
            continue
        item = _tally(group)
        item["name"] = name
        item["accuracy"] = round(sum(g["accuracy"] for g in group) / len(group), 1)
        openings.append(item)
    openings.sort(key=lambda item: (item["score"], -item["games"], item["accuracy"]))

    return {
        "games": games[-100:],
        "summary": summary,
        "byColor": by_color,
        "byTime": time_stats,
        "openings": openings[:6],
    }


def build_puzzles(rows, limit=100):
    """The user's blunders, misses and mistakes as 'find the best move' puzzles."""
    out = []
    for row in rows:
        analysis = row.get("analysis") or {}
        color = _user_color(row)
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
    out.sort(key=lambda p: (SEVERITY.get(p["class"], 9), -p["cpLoss"],
                            -float(p["delta"] or 0), -p["played_at"]))
    return out[:limit]
