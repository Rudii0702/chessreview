"""Fetch games from chess.com and lichess public APIs and normalise them."""
import gzip
import io
import json
import time
import urllib.error
import urllib.parse
import urllib.request

import chess
import chess.pgn

from errors import SyncError  # noqa: F401 - re-exported for existing callers

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"


def _get(url, accept=None, timeout=45, retries=3):
    headers = {"User-Agent": UA, "Accept": accept or "application/json"}
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                if (resp.headers.get("Content-Encoding") or "").lower() == "gzip":
                    raw = gzip.decompress(raw)
                return raw
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise SyncError("Not found — check the username.")
            if e.code == 429:
                last = SyncError("Rate limited by the site. Wait a minute and try again.")
                time.sleep(3 + attempt * 2)
                continue
            last = SyncError("HTTP %s from %s" % (e.code, urllib.parse.urlsplit(url).netloc))
            time.sleep(1 + attempt)
        except urllib.error.URLError as e:
            last = SyncError("Network error: %s" % (e.reason,))
            time.sleep(1 + attempt)
        except Exception as e:  # noqa: BLE001
            last = SyncError(str(e))
            time.sleep(1 + attempt)
    raise last or SyncError("Request failed")


def slot(pgn_text):
    """Read every game out of a multi-game PGN string."""
    out = []
    stream = io.StringIO(pgn_text)
    while True:
        game = chess.pgn.read_game(stream)
        if game is None:
            break
        out.append(game)
    return out


def _time_class(value, time_control):
    if value:
        return value
    tc = (time_control or "").split("+")[0]
    try:
        base = int(tc)
    except ValueError:
        return "unknown"
    if base < 180:
        return "bullet"
    if base < 600:
        return "blitz"
    if base < 1500:
        return "rapid"
    return "classical"


def _played_at(headers, fallback=None):
    if fallback:
        return int(fallback)
    try:
        date = headers.get("UTCDate") or headers.get("Date") or ""
        clock = headers.get("UTCTime") or "00:00:00"
        stamp = "%s %s" % (date.replace(".", "-"), clock)
        return int(time.mktime(time.strptime(stamp, "%Y-%m-%d %H:%M:%S")))
    except Exception:  # noqa: BLE001
        return 0


def _user_elo(header_elo, color, username, headers):
    try:
        return int(header_elo)
    except (TypeError, ValueError):
        pass
    key = "WhiteElo" if color == "white" else "BlackElo"
    try:
        return int(headers.get(key) or 0)
    except (TypeError, ValueError):
        return 0


# ---------------------------------------------------------------- chess.com

def fetch_chesscom(username, max_games=50, progress=None):
    username = (username or "").strip()
    if not username:
        raise SyncError("No chess.com username set.")
    uname = username.lower()

    if progress:
        progress("Looking up chess.com player %s..." % username)
    raw = _get("https://api.chess.com/pub/player/%s" % urllib.parse.quote(uname))
    try:
        profile = json.loads(raw.decode("utf-8"))
    except ValueError:
        raise SyncError("chess.com returned an unexpected response.")
    if "code" in profile and profile.get("code") == 0:
        raise SyncError("chess.com user '%s' not found." % username)

    archives_raw = _get("https://api.chess.com/pub/player/%s/games/archives" % urllib.parse.quote(uname))
    archives = json.loads(archives_raw.decode("utf-8")).get("archives", [])
    if not archives:
        return []

    games = []
    for url in reversed(archives):
        if len(games) >= max_games:
            break
        if progress:
            progress("Downloading chess.com archive %s..." % url.rsplit("/", 2)[-2:][0])
        data = json.loads(_get(url).decode("utf-8")).get("games", [])
        data.sort(key=lambda g: g.get("end_time") or 0, reverse=True)
        for g in data:
            pgn = g.get("pgn")
            if not pgn:
                continue
            parsed = slot(pgn)
            if not parsed:
                continue
            game = parsed[0]
            h = game.headers
            white = (h.get("White") or (g.get("white") or {}).get("username") or "").lower()
            black = (h.get("Black") or (g.get("black") or {}).get("username") or "").lower()
            if uname not in (white, black):
                continue
            color = "white" if uname == white else "black"
            result = g.get("result") or h.get("Result") or "*"
            if "url" not in h and g.get("url"):
                h["Site"] = g["url"]
            games.append({
                "id": "chesscom:%s" % (g.get("uuid") or h.get("Link") or "%s-%s" % (white, g.get("end_time"))),
                "site": "chesscom",
                "site_game_id": g.get("uuid") or "",
                "url": g.get("url") or "",
                "white": white,
                "black": black,
                "white_elo": _user_elo((g.get("white") or {}).get("rating"), "white", white, h),
                "black_elo": _user_elo((g.get("black") or {}).get("rating"), "black", black, h),
                "result": result if result in ("1-0", "0-1", "1/2-1/2") else (h.get("Result") or "*"),
                "time_class": _time_class(g.get("time_class"), g.get("time_control")),
                "time_control": g.get("time_control") or h.get("TimeControl") or "",
                "played_at": _played_at(h, g.get("end_time")),
                "pgn": str(game),
                "eco": (h.get("ECO") or g.get("eco") or ""),
                "opening": h.get("Opening") or "",
                "user_color": color,
            })
            if len(games) >= max_games:
                break
    games.sort(key=lambda g: g["played_at"], reverse=True)
    return games


# ---------------------------------------------------------------- lichess

def fetch_lichess(username, max_games=50, progress=None):
    username = (username or "").strip()
    if not username:
        raise SyncError("No lichess username set.")
    if progress:
        progress("Looking up lichess player %s..." % username)
    raw = _get("https://lichess.org/api/user/%s" % urllib.parse.quote(username))
    try:
        profile = json.loads(raw.decode("utf-8"))
    except ValueError:
        raise SyncError("lichess returned an unexpected response.")
    if profile.get("error"):
        raise SyncError("lichess user '%s' not found." % username)

    if progress:
        progress("Downloading recent lichess games...")
    url = (
        "https://lichess.org/api/games/user/%s?max=%d&pgnInJson=false&clocks=false"
        "&evals=false&opening=true&moves=true&tags=true" % (urllib.parse.quote(username), int(max_games))
    )
    body = _get(url, accept="application/x-chess-pgn").decode("utf-8", "replace")
    uname = username.lower()

    games = []
    for game in slot(body):
        h = game.headers
        white = (h.get("White") or "").lower()
        black = (h.get("Black") or "").lower()
        if uname not in (white, black):
            continue
        color = "white" if uname == white else "black"
        game_id = h.get("GameId") or h.get("Site", "").rsplit("/", 1)[-1] or "%s-%s" % (white, h.get("UTCDate"))
        games.append({
            "id": "lichess:%s" % game_id,
            "site": "lichess",
            "site_game_id": game_id,
            "url": h.get("Site") or "https://lichess.org/%s" % game_id,
            "white": white,
            "black": black,
            "white_elo": _user_elo(None, "white", white, h),
            "black_elo": _user_elo(None, "black", black, h),
            "result": h.get("Result") or "*",
            "time_class": _time_class(None, h.get("TimeControl")),
            "time_control": h.get("TimeControl") or "",
            "played_at": _played_at(h),
            "pgn": str(game),
            "eco": h.get("ECO") or "",
            "opening": h.get("Opening") or "",
            "user_color": color,
        })
    games.sort(key=lambda g: g["played_at"], reverse=True)
    return games[:max_games]


def fetch(site, username, max_games=50, progress=None):
    if site == "chesscom":
        return fetch_chesscom(username, max_games=max_games, progress=progress)
    if site == "lichess":
        return fetch_lichess(username, max_games=max_games, progress=progress)
    raise SyncError("Unknown site: %s" % site)
