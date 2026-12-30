"""Fetch one chess.com game straight from a link.

The monthly archive is the only place chess.com publishes a PGN, and a game
finished seconds ago may not be in it yet. The callback the chess.com site
itself uses carries the whole move list in TCN, a compact chess.com format;
decoding that lets a review open immediately. The archive remains the fallback
for anything the callback cannot give us.
"""
import datetime
import gzip
import io
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
SCHEME = "chessreview"

GAME_URL = re.compile(
    r"^https?://(?:www\.)?chess\.com/(?:game|analysis/game)/(live|daily)/(\d{1,20})(?:[/?#].*)?$",
    re.I,
)
LICHESS_URL = re.compile(
    r"^https?://(?:www\.)?lichess\.org/([A-Za-z0-9]{8})(?:/(?:white|black))?/?(?:[?#].*)?$",
    re.I,
)
# Eight-letter words that are lichess pages, not games.
LICHESS_PAGES = {
    "analysis", "training", "practice", "learn", "play", "broadcast", "study", "forum",
    "video", "streamer", "paste", "editor", "games", "features", "mobile", "donate",
    "account", "login", "signup", "inbox", "tournament", "simul", "swiss", "support",
    "contact", "privacy", "changelog", "development", "patron", "appeal", "security",
}

# The two-character alphabet used by TCN. One character is a square (a1 is 0),
# and the extra characters encode promotions and drops.
TCN = ("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
       "!?{~}(^)[_]@#$,./&-*++=")
ROLES = ["pawn", "knight", "bishop", "rook", "queen", "king"]
PIECE_CHARS = [4, 1, 3, 2, 5, 0]  # TCN promotion order -> ROLES index
PROMO = {"queen": "q", "rook": "r", "bishop": "b", "knight": "n"}


class LinkError(ValueError):
    """A link or game that cannot become a review, with a readable reason."""


# ---------------------------------------------------------------- links

def parse(text):
    """Validate a chessreview: or chess.com game link and return its parts.

    Only a chess.com game URL with a numeric id is ever accepted: the value
    reaches this function from another program (a browser protocol launch), so
    it must not be able to steer a request anywhere else.
    """
    raw = (text or "").strip()
    if not raw:
        raise LinkError("That link was empty.")
    parts = urllib.parse.urlsplit(raw)
    if parts.scheme.lower() == SCHEME:
        if parts.netloc.lower() not in ("open", "game"):
            raise LinkError("That isn't a ChessReview open link.")
        query = urllib.parse.parse_qs(parts.query)
        inner = (query.get("url") or query.get("u") or [""])[0]
        if not inner:
            raise LinkError("That ChessReview link has no game in it.")
        return parse(inner)

    match = GAME_URL.match(raw)
    if match:
        kind = match.group(1).lower()
        game_id = match.group(2)
        return {
            "site": "chesscom",
            "kind": kind,
            "id": game_id,
            # Rebuilt from the validated pieces rather than using the input, so a
            # query string can never tag along into a request.
            "url": "https://www.chess.com/game/%s/%s" % (kind, game_id),
        }
    match = LICHESS_URL.match(raw)
    if match and match.group(1).lower() not in LICHESS_PAGES:
        game_id = match.group(1)
        return {
            "site": "lichess",
            "kind": "game",
            "id": game_id,
            "url": "https://lichess.org/%s" % game_id,
        }
    raise LinkError("That link is not a chess.com or lichess game.")


# ---------------------------------------------------------------- http

def _get(url, accept="*/*", timeout=12, referer=None, site="chess.com", allow_404=False):
    headers = {"User-Agent": UA, "Accept": accept}
    if referer:
        headers["Referer"] = referer
    last = None
    for attempt in range(2):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as res:
                body = res.read()
                if (res.headers.get("Content-Encoding") or "").lower() == "gzip":
                    body = gzip.decompress(body)
            return body.decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                if allow_404:
                    return ""
                return ""
            last = "%s returned HTTP %s" % (site, exc.code)
            if exc.code not in (403, 429, 500, 502, 503, 504):
                break
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last = "could not reach %s (%s)" % (site, getattr(exc, "reason", exc))
        if attempt == 0:
            time.sleep(0.8)
    raise LinkError((last or "%s did not answer" % site) + ". Try again in a moment.")


def _get_json(url, timeout=12, referer=None):
    try:
        return json.loads(_get(url, timeout=timeout, referer=referer) or "{}")
    except ValueError:
        raise LinkError("chess.com returned something that wasn't a game.")


def _callback(target):
    data = _get_json(
        "https://www.chess.com/callback/%s/game/%s" % (target["kind"], target["id"]),
        referer="https://www.chess.com/",
    )
    game = data.get("game") if isinstance(data, dict) else None
    return game if isinstance(game, dict) else None


# ---------------------------------------------------------------- TCN

def decode_tcn(move_list):
    """TCN -> UCI strings. Raises ValueError on anything unexpected."""
    text = move_list or ""
    if len(text) % 2:
        raise ValueError("odd TCN length")
    moves = []
    for index in range(0, len(text), 2):
        first = TCN.find(text[index])
        second = TCN.find(text[index + 1])
        if first < 0 or second < 0:
            raise ValueError("bad TCN character")
        if first >= 64:
            raise ValueError("drops are not standard chess")
        promotion = ""
        if second > 63:
            role = ROLES[PIECE_CHARS[(second - 64) // 3]]
            if role not in PROMO:
                raise ValueError("bad TCN promotion")
            promotion = PROMO[role]
            # Promotions encode the destination relative to the pawn, because
            # its file is all a promotion code has room for.
            second = first + (-8 if first < 16 else 8) + ((second - 1) % 3) - 1
            if not 0 <= second < 64:
                raise ValueError("bad TCN promotion square")
        moves.append(
            TCN[first % 8] + str(first // 8 + 1)
            + TCN[second % 8] + str(second // 8 + 1) + promotion
        )
    return moves


def pgn_from_moves(moves, headers, url, max_plies=600):
    """UCI moves + chess.com's PGN headers -> a normal PGN string."""
    import chess
    import chess.pgn

    if not moves:
        raise ValueError("no moves")
    if len(moves) > max_plies:
        raise ValueError("too many moves")

    fields = {str(k): str(v) for k, v in (headers or {}).items()}
    if "Result" not in fields:
        fields["Result"] = "*"
    # Same convention as sync.fetch_chesscom: Site points at the game itself.
    fields["Site"] = url

    game = chess.pgn.Game()
    game.headers.update(fields)
    board = chess.Board(fields.get("FEN") or chess.STARTING_FEN)
    node = game
    for uci in moves:
        encoded = chess.Move.from_uci(uci)
        move = encoded
        if move not in board.legal_moves:
            # A few sources write castling as king-takes-rook (chess.com's daily
            # TCN does). Accept the legal move with the same squares, or the
            # legal castling move on the side the rook square names.
            move = next((m for m in board.legal_moves
                         if m.from_square == encoded.from_square
                         and m.to_square == encoded.to_square), None)
            if (move is None
                    and encoded.from_square in (chess.E1, chess.E8)
                    and encoded.to_square in (chess.A1, chess.H1, chess.A8, chess.H8)):
                kingside = encoded.to_square in (chess.H1, chess.H8)
                ends = (chess.G1, chess.G8) if kingside else (chess.C1, chess.C8)
                move = next((m for m in board.legal_moves
                             if board.is_castling(m)
                             and m.from_square == encoded.from_square
                             and m.to_square in ends), None)
            if move is None:
                raise ValueError("illegal move %s" % uci)
        node = node.add_variation(move)
        board.push(move)
    return str(game)


# ---------------------------------------------------------------- records

def _int(value):
    try:
        return int(value or 0)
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
    if seconds < 180:
        return "bullet"
    if seconds < 600:
        return "blitz"
    if seconds < 1500:
        return "rapid"
    return "classical"


def _played_at(headers):
    date = str((headers or {}).get("UTCDate") or (headers or {}).get("Date") or "")
    clock = str((headers or {}).get("UTCTime") or "00:00:00")
    try:
        stamp = "%s %s" % (date.replace(".", "-"), clock)
        dt = datetime.datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S")
        return int(dt.replace(tzinfo=datetime.timezone.utc).timestamp())
    except ValueError:
        return 0


def _result(game, headers):
    value = str((headers or {}).get("Result") or "")
    if value in ("1-0", "0-1", "1/2-1/2"):
        return value
    winner = str((game or {}).get("colorOfWinner") or "").lower()
    if winner == "white":
        return "1-0"
    if winner == "black":
        return "0-1"
    return "1/2-1/2" if (game or {}).get("isFinished") else "*"


def _check_game(game):
    """Refuse anything ChessReview cannot review, with a readable reason."""
    if not game:
        return
    if game.get("isFinished") is False:
        raise LinkError(
            "That game is still in progress \u2014 finish it, then click the button again."
        )
    kind = str(game.get("type") or "").lower()
    name = str(game.get("typeName") or "").strip()
    if kind and kind not in ("chess", "standard"):
        raise LinkError(
            "That's a %s game — ChessReview only reviews standard chess."
            % (name or kind)
        )
    headers = game.get("pgnHeaders") or {}
    variant = str(headers.get("Variant") or "").strip()
    if variant and variant.lower() not in ("standard", "chess"):
        raise LinkError("That's a %s game — ChessReview only reviews standard chess." % variant)


def _record(target, *, pgn, uuid, white, black, elos, result,
            time_class, time_control, played_at, eco, opening, username):
    white = (white or "").strip().lower()
    black = (black or "").strip().lower()
    if not white or not black:
        raise LinkError("chess.com did not say who played that game.")
    me = (username or "").strip().lower()
    return {
        "id": "chesscom:%s" % (uuid or target["id"]),
        "site": "chesscom",
        "site_game_id": uuid or "",
        "url": target["url"],
        "white": white,
        "black": black,
        "white_elo": _int(elos[0]),
        "black_elo": _int(elos[1]),
        "result": result,
        "time_class": time_class,
        "time_control": time_control or "",
        "played_at": played_at,
        "pgn": pgn,
        "eco": eco or "",
        "opening": opening or "",
        "user_color": "black" if me and me == black else "white",
    }


def _from_callback(target, game, username):
    headers = game.get("pgnHeaders") or {}
    _check_game(game)
    moves = decode_tcn(game.get("moveList") or "")
    if game.get("plyCount") not in (None, "", 0) and len(moves) != int(game["plyCount"]):
        raise ValueError("move count does not match")
    pgn = pgn_from_moves(moves, headers, target["url"])
    time_control = str(headers.get("TimeControl") or "")
    return _record(
        target, pgn=pgn,
        uuid=str(game.get("uuid") or headers.get("Link") or ""),
        white=headers.get("White"), black=headers.get("Black"),
        elos=(headers.get("WhiteElo"), headers.get("BlackElo")),
        result=_result(game, headers),
        time_class="daily" if target["kind"] == "daily" else _time_class(time_control),
        time_control=time_control,
        played_at=_int(game.get("endTime")) or _played_at(headers),
        eco=headers.get("ECO"), opening=headers.get("Opening"),
        username=username,
    )


def _shift_month(year, month, delta):
    month += delta
    while month < 1:
        month += 12
        year -= 1
    while month > 12:
        month -= 12
        year += 1
    return year, month


def _months(game):
    """The archive months worth asking for, most likely first."""
    stamp = _int((game or {}).get("endTime"))
    if not stamp:
        stamp = _played_at((game or {}).get("pgnHeaders") or {})
    dates = []
    if stamp:
        when = datetime.datetime.fromtimestamp(stamp, datetime.timezone.utc)
        for delta in (0, -1, 1):
            dates.append(_shift_month(when.year, when.month, delta))
    else:
        now = datetime.datetime.now(datetime.timezone.utc)
        # Without a date, try a year of archives rather than only a few months.
        for delta in range(0, -12, -1):
            dates.append(_shift_month(now.year, now.month, delta))
    return dates


def _from_archive(target, game, username):
    import chess.pgn

    headers = (game or {}).get("pgnHeaders") or {}
    names = []
    for name in (username, headers.get("White"), headers.get("Black")):
        name = (name or "").strip().lower()
        if name and name not in names:
            names.append(name)
    if not names:
        raise LinkError(
            "chess.com didn't return that game. Add your chess.com username in "
            "Accounts & settings, then click the button again."
        )

    failure = None
    for name in names:
        for year, month in _months(game):
            try:
                data = _get_json(
                    "https://api.chess.com/pub/player/%s/games/%04d/%02d"
                    % (urllib.parse.quote(name), year, month),
                    referer="https://www.chess.com/",
                )
            except LinkError as exc:
                # Rate-limited or offline: another name/month will not help.
                failure = exc
                break
            for entry in data.get("games") or []:
                url = str(entry.get("url") or "")
                if not url.rstrip("/").lower().endswith(
                        "/%s/%s" % (target["kind"], target["id"])):
                    continue
                rules = str(entry.get("rules") or "").lower()
                if rules and rules != "chess":
                    raise LinkError(
                        "That's a %s game — ChessReview only reviews standard chess."
                        % rules
                    )
                pgn = entry.get("pgn") or ""
                if not pgn:
                    continue
                parsed = chess.pgn.read_game(io.StringIO(pgn))
                if parsed is None:
                    continue
                if next(iter(parsed.mainline_moves()), None) is None:
                    raise LinkError("That game has no moves to review.")
                parsed.headers["Site"] = target["url"]
                h = parsed.headers
                white = h.get("White") or (entry.get("white") or {}).get("username")
                black = h.get("Black") or (entry.get("black") or {}).get("username")
                time_control = (entry.get("time_control") or h.get("TimeControl") or "")
                return _record(
                    target, pgn=str(parsed),
                    uuid=str(entry.get("uuid") or ""),
                    white=white, black=black,
                    elos=((entry.get("white") or {}).get("rating") or h.get("WhiteElo"),
                          (entry.get("black") or {}).get("rating") or h.get("BlackElo")),
                    result=(entry.get("result") if entry.get("result") in
                            ("1-0", "0-1", "1/2-1/2") else h.get("Result") or "*"),
                    time_class=entry.get("time_class") or _time_class(time_control),
                    time_control=time_control,
                    played_at=_int(entry.get("end_time")) or _played_at(h),
                    eco=h.get("ECO") or entry.get("eco"), opening=h.get("Opening"),
                    username=username,
                )
        if failure:
            break
    if failure:
        raise failure
    raise LinkError(
        "Couldn't find that game on chess.com. If it just finished, wait a few "
        "seconds and try again; for an older game, sync your games instead."
    )


def _from_lichess_pgn(target, pgn_text, username):
    import chess.pgn

    parsed = chess.pgn.read_game(io.StringIO(pgn_text or ""))
    if parsed is None or next(iter(parsed.mainline_moves()), None) is None:
        raise LinkError("That game has no moves to review.")
    h = parsed.headers
    variant = str(h.get("Variant") or "").strip()
    if variant and variant.lower() not in ("standard", "chess", "from position"):
        raise LinkError("That's a %s game — ChessReview only reviews standard chess." % variant)
    result = str(h.get("Result") or "").strip()
    if result not in ("1-0", "0-1", "1/2-1/2"):
        raise LinkError(
            "That game is still in progress — finish it, then click the button again."
        )
    white = (h.get("White") or "").strip().lower()
    black = (h.get("Black") or "").strip().lower()
    if not white or not black:
        raise LinkError("lichess did not say who played that game.")
    h["Site"] = target["url"]
    time_control = str(h.get("TimeControl") or "")
    me = (username or "").strip().lower()
    return {
        "id": "lichess:%s" % target["id"],
        "site": "lichess",
        "site_game_id": target["id"],
        "url": target["url"],
        "white": white,
        "black": black,
        "white_elo": _int(h.get("WhiteElo")),
        "black_elo": _int(h.get("BlackElo")),
        "result": result,
        "time_class": _time_class(time_control),
        "time_control": time_control,
        "played_at": _played_at(h),
        "pgn": str(parsed),
        "eco": str(h.get("ECO") or ""),
        "opening": str(h.get("Opening") or ""),
        "user_color": "black" if me and me == black else "white",
    }


def _fetch_lichess(target, username):
    body = _get(
        "https://lichess.org/game/export/%s?clocks=false&evals=false&opening=true"
        % target["id"],
        accept="application/x-chess-pgn", referer="https://lichess.org/", site="lichess",
    )
    if not body.strip():
        raise LinkError(
            "Couldn't find that game on lichess. If it just finished, wait a few "
            "seconds and try again; for an older game, sync your games instead."
        )
    return _from_lichess_pgn(target, body, username)


def fetch(target, username=""):
    """A normalised game record, ready for store.upsert_games()."""
    if isinstance(target, str):
        target = parse(target)
    if target.get("site") == "lichess":
        return _fetch_lichess(target, username)
    game = None
    try:
        game = _callback(target)
    except LinkError:
        game = None
    if game:
        try:
            return _from_callback(target, game, username)
        except LinkError:
            raise
        except (ValueError, KeyError, IndexError, TypeError):
            pass  # a move list we cannot trust falls through to the archive
    return _from_archive(target, game, username)
