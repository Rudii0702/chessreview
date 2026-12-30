"""Read PGN files and text into game records, and write annotated PGN reviews."""
import datetime
import hashlib
import io
import re
import time

import chess
import chess.pgn

from labels import CLASS_LABEL

SITE = "import"
MAX_IMPORT_GAMES = 1000
MAX_PGN_CHARS = 40_000_000

# Standard PGN annotation glyphs for each label. Quiet good/book moves get none.
NAG = {
    "brilliant": 3, "great": 1, "best": 1, "excellent": 1,
    "inaccuracy": 6, "mistake": 2, "miss": 2, "blunder": 4,
}


# ---------------------------------------------------------------- import


def _clean_name(value, fallback):
    text = " ".join(str(value or "").split())
    return text or fallback


def _int(value):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return 0


def _time_class(time_control):
    base = str(time_control or "").split("+")[0].strip()
    if base == "-":
        return "daily"
    try:
        seconds = int(base)
    except ValueError:
        return "unknown"
    if seconds <= 0:
        return "unknown"
    if seconds < 180:
        return "bullet"
    if seconds < 600:
        return "blitz"
    if seconds < 1500:
        return "rapid"
    return "classical"


def _played_at(headers, fallback=None):
    date = str(headers.get("UTCDate") or headers.get("Date") or "").strip()
    date = date.replace(".", "-").replace("/", "-")
    clock = str(headers.get("UTCTime") or headers.get("Time") or "00:00:00").strip()
    for stamp, fmt in ((date + " " + clock, "%Y-%m-%d %H:%M:%S"), (date, "%Y-%m-%d")):
        try:
            dt = datetime.datetime.strptime(stamp, fmt)
            return int(dt.replace(tzinfo=datetime.timezone.utc).timestamp())
        except ValueError:
            continue
    return int(fallback or 0)


def _game_id(headers, moves):
    key = "|".join(str(headers.get(k) or "") for k in
                   ("White", "Black", "UTCDate", "Date", "UTCTime", "Result"))
    key += "\n" + " ".join(move.uci() for move in moves)
    return SITE + ":" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]


def parse_pgn_text(text, usernames=None, max_games=MAX_IMPORT_GAMES):
    """Every standard game in a PGN string, shaped like a synced game record.

    The same PGN imported twice produces the same ids, so store.upsert_games()
    refreshes the existing rows and keeps their saved reviews.
    """
    if not isinstance(text, str):
        raise ValueError("Could not read that PGN.")
    if len(text) > MAX_PGN_CHARS:
        raise ValueError("That PGN is too large to import.")
    names = {(str(u or "").strip().lower()) for u in (usernames or []) if str(u or "").strip()}
    stream = io.StringIO(text)
    records = []
    skipped = 0
    while len(records) < max_games:
        try:
            game = chess.pgn.read_game(stream)
        except Exception:  # noqa: BLE001 - keep the games read before the bad part
            break
        if game is None:
            break
        moves = list(game.mainline_moves())
        if not moves:
            continue
        headers = game.headers
        variant = str(headers.get("Variant") or "").strip().lower()
        if variant and variant not in ("standard", "chess", "from position", "standard chess"):
            skipped += 1
            continue

        white = _clean_name(headers.get("White"), "White")
        black = _clean_name(headers.get("Black"), "Black")
        result = str(headers.get("Result") or "*").strip()
        if result not in ("1-0", "0-1", "1/2-1/2"):
            result = "*"
        time_control = str(headers.get("TimeControl") or "").strip()
        played = _played_at(headers)
        if not played:
            played = int(time.time())
        low_white, low_black = white.lower(), black.lower()
        color = "black" if low_black in names and low_white not in names else "white"
        records.append({
            "id": _game_id(headers, moves),
            "site": SITE,
            "site_game_id": str(headers.get("GameId") or ""),
            "url": str(headers.get("Site") or ""),
            "white": white,
            "black": black,
            "white_elo": _int(headers.get("WhiteElo")),
            "black_elo": _int(headers.get("BlackElo")),
            "result": result,
            "time_class": _time_class(time_control),
            "time_control": time_control,
            "played_at": played,
            "pgn": str(game),
            "eco": str(headers.get("ECO") or ""),
            "opening": str(headers.get("Opening") or ""),
            "user_color": color,
        })
    if not records:
        if skipped:
            raise ValueError("Only standard chess games can be reviewed.")
        raise ValueError("No games found in that PGN.")
    return records


# ---------------------------------------------------------------- export


def _eval_text(mv):
    mate = mv.get("mateWhiteAfter")
    if mate is not None:
        try:
            mate = int(mate)
        except (TypeError, ValueError):
            mate = None
    if mate is not None:
        return "#%d" % mate if mate >= 0 else "-#%d" % abs(mate)
    try:
        return "%.2f" % (float(mv.get("whiteCpAfter") or 0) / 100.0)
    except (TypeError, ValueError):
        return "0.00"


def _comment(mv):
    cls = mv.get("class") or ""
    label = CLASS_LABEL.get(cls, cls.title() if cls else "")
    text = re.sub(r"\s+", " ", str((mv.get("coach") or {}).get("text") or "")).strip()
    # A PGN comment ends at the first closing brace.
    text = text.replace("{", "(").replace("}", ")")
    parts = ["[%%eval %s]" % _eval_text(mv)]
    if label:
        parts.append(label + ".")
    if text:
        parts.append(text)
    if (mv.get("bestSan") and cls not in ("best", "book", "")
            and mv.get("bestSan") != mv.get("san")):
        parts.append("Best was %s." % mv["bestSan"])
    return " ".join(parts)


def annotate_pgn(game, report=None, version=""):
    """The game's PGN with a comment and mark on every reviewed move."""
    pgn_text = game.get("pgn") if isinstance(game, dict) else ""
    base = chess.pgn.read_game(io.StringIO(pgn_text or ""))
    if base is None:
        raise ValueError("Could not read that PGN.")
    if report:
        node = base
        for mv in report.get("moves") or []:
            if not node.variations:
                break
            node = node.variations[0]
            comment = _comment(mv)
            if comment:
                node.comment = comment
            nag = NAG.get(mv.get("class"))
            if nag:
                node.nags.add(nag)
        acc = report.get("accuracy") or {}
        if isinstance(acc, dict) and acc.get("white") is not None and acc.get("black") is not None:
            try:
                base.headers["ChessReviewAccuracy"] = "White %.1f, Black %.1f" % (
                    float(acc["white"]), float(acc["black"]))
            except (TypeError, ValueError):
                pass
        depth = (report.get("engine") or {}).get("depth")
        if depth:
            base.headers["ChessReviewDepth"] = str(depth)
        base.headers["Annotator"] = "ChessReview" + (" " + version if version else "")
    return str(base)
