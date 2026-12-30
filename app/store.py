"""SQLite persistence for ChessReview."""
import json
import os
import sqlite3
import threading

from labels import ANALYZER_VERSION

_LOCK = threading.Lock()
_READY = False

SCHEMA = """
CREATE TABLE IF NOT EXISTS games (
    id          TEXT PRIMARY KEY,
    site        TEXT NOT NULL,
    site_game_id TEXT,
    url         TEXT,
    white       TEXT,
    black       TEXT,
    white_elo   INTEGER,
    black_elo   INTEGER,
    result      TEXT,
    time_class  TEXT,
    time_control TEXT,
    played_at   INTEGER,
    pgn         TEXT,
    eco         TEXT,
    opening     TEXT,
    user_color  TEXT
);
CREATE INDEX IF NOT EXISTS idx_games_site ON games(site, played_at DESC);

CREATE TABLE IF NOT EXISTS analyses (
    game_id    TEXT PRIMARY KEY,
    depth      INTEGER,
    created_at INTEGER,
    payload    TEXT
);

CREATE TABLE IF NOT EXISTS partials (
    game_id    TEXT PRIMARY KEY,
    depth      INTEGER,
    pgn_key    TEXT,
    updated_at INTEGER,
    payload    TEXT
);

CREATE TABLE IF NOT EXISTS players (
    site      TEXT PRIMARY KEY,
    username  TEXT,
    last_sync INTEGER
);

CREATE TABLE IF NOT EXISTS settings (
    k TEXT PRIMARY KEY,
    v TEXT
);
"""


def data_dir():
    base = os.environ.get("CHESSREVIEW_HOME")
    if not base:
        base = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "ChessReview")
    os.makedirs(base, exist_ok=True)
    return base


def db_path():
    return os.path.join(data_dir(), "chessreview.db")


def connect():
    conn = sqlite3.connect(db_path(), check_same_thread=False, timeout=20)
    conn.row_factory = sqlite3.Row
    return conn


def init():
    global _READY
    with _LOCK:
        if _READY:
            return
        conn = connect()
        try:
            conn.executescript(SCHEMA)
            conn.commit()
        finally:
            conn.close()
        _READY = True


# ---------------------------------------------------------------- games

GAME_FIELDS = [
    "id", "site", "site_game_id", "url", "white", "black", "white_elo", "black_elo",
    "result", "time_class", "time_control", "played_at", "pgn", "eco", "opening", "user_color",
]

_REVIEWED_SQL = ("(a.game_id IS NOT NULL AND "
                 "COALESCE(json_extract(a.payload, '$.version'), 0) >= ?)")


def upsert_games(games):
    if not games:
        return 0
    init()
    conn = connect()
    added = 0
    try:
        for g in games:
            row = [g.get(f) for f in GAME_FIELDS]
            exists = conn.execute("SELECT 1 FROM games WHERE id=?", (g["id"],)).fetchone()
            if exists:
                # keep the analysis, refresh metadata + pgn
                conn.execute(
                    "UPDATE games SET site=?, site_game_id=?, url=?, white=?, black=?, white_elo=?,"
                    " black_elo=?, result=?, time_class=?, time_control=?, played_at=?, pgn=?,"
                    " eco=?, opening=?, user_color=? WHERE id=?",
                    row[1:] + [g["id"]],
                )
            else:
                conn.execute(
                    "INSERT INTO games (%s) VALUES (%s)"
                    % (",".join(GAME_FIELDS), ",".join("?" * len(GAME_FIELDS))),
                    row,
                )
                added += 1
        conn.commit()
    finally:
        conn.close()
    return added


def _game_filter_sql(site=None, query=None, result=None, color=None,
                     time_class=None, reviewed=None):
    where, args = [], []
    if site and site != "all":
        where.append("g.site = ?")
        args.append(site)
    if query:
        where.append("(lower(g.white) LIKE ? OR lower(g.black) LIKE ? OR lower(g.opening) LIKE ?)")
        q = "%" + query.lower() + "%"
        args += [q, q, q]
    if result in ("win", "loss", "draw"):
        color_sql = "COALESCE(g.user_color, 'white')"
        if result == "draw":
            where.append("g.result = '1/2-1/2'")
        else:
            won = ("(%s = 'black' AND g.result = '0-1') OR (%s != 'black' AND g.result = '1-0')"
                   % (color_sql, color_sql))
            if result == "win":
                where.append("(" + won + ")")
            else:
                where.append("NOT (" + won + ") AND g.result IN ('1-0', '0-1')")
    if color in ("white", "black"):
        if color == "white":
            where.append("COALESCE(g.user_color, 'white') != 'black'")
        else:
            where.append("g.user_color = 'black'")
    if time_class:
        where.append("g.time_class = ?")
        args.append(time_class)
    if reviewed == "yes":
        where.append(_REVIEWED_SQL)
        args.append(ANALYZER_VERSION)
    elif reviewed == "no":
        where.append("NOT " + _REVIEWED_SQL)
        args.append(ANALYZER_VERSION)
    return where, args


def list_games(site=None, limit=100, query=None, offset=0, result=None, color=None,
               time_class=None, reviewed=None):
    init()
    conn = connect()
    try:
        sql = (
            "SELECT g.id, g.site, g.url, g.white, g.black, g.white_elo, g.black_elo, g.result,"
            " g.time_class, g.time_control, g.played_at, g.eco, g.opening, g.user_color,"
            " (a.game_id IS NOT NULL) AS analyzed,"
            " COALESCE(json_extract(a.payload, '$.version'), 0) AS ver,"
            " json_extract(COALESCE(a.payload,'{}'), '$.accuracy.white') AS acc_white,"
            " json_extract(COALESCE(a.payload,'{}'), '$.accuracy.black') AS acc_black,"
            " (p.game_id IS NOT NULL) AS partial"
            " FROM games g LEFT JOIN analyses a ON a.game_id = g.id"
            " LEFT JOIN partials p ON p.game_id = g.id"
        )
        where, args = _game_filter_sql(site, query, result, color, time_class, reviewed)
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY g.played_at DESC, g.id DESC LIMIT ? OFFSET ?"
        args += [int(limit), max(0, int(offset))]
        rows = [dict(r) for r in conn.execute(sql, args)]

        for r in rows:
            # A review from an older classifier is treated as missing, so the
            # sidebar badge matches what the report card will actually show.
            if (r.pop("ver", 0) or 0) < ANALYZER_VERSION:
                r["analyzed"] = 0
                r["acc_white"] = None
                r["acc_black"] = None
            else:
                r["analyzed"] = 1 if r["analyzed"] else 0
            r["partial"] = 1 if r.get("partial") else 0
        return rows
    finally:
        conn.close()


def count_games(site=None, query=None, result=None, color=None, time_class=None,
                reviewed=None):
    init()
    conn = connect()
    try:
        sql = "SELECT COUNT(*) AS n FROM games g LEFT JOIN analyses a ON a.game_id = g.id"
        where, args = _game_filter_sql(site, query, result, color, time_class, reviewed)
        if where:
            sql += " WHERE " + " AND ".join(where)
        return int(conn.execute(sql, args).fetchone()["n"])
    finally:
        conn.close()


def get_game(game_id):
    init()
    conn = connect()
    try:
        row = conn.execute("SELECT * FROM games WHERE id=?", (game_id,)).fetchone()
        if not row:
            return None
        game = dict(row)
        a = conn.execute("SELECT depth, created_at, payload FROM analyses WHERE game_id=?", (game_id,)).fetchone()
        if a:
            try:
                payload = json.loads(a["payload"])

                # Ignore reviews produced by an older classifier: showing them
                # would silently keep stale labels on screen.
                if payload.get("version", 0) >= ANALYZER_VERSION:
                    game["analysis"] = payload
                    game["analysis_depth"] = a["depth"]
                    game["analyzed_at"] = a["created_at"]
            except ValueError:
                pass
        p = conn.execute("SELECT 1 FROM partials WHERE game_id=?", (game_id,)).fetchone()
        game["resumable"] = bool(p)
        return game
    finally:
        conn.close()


def save_analysis(game_id, payload, depth):
    init()
    import time

    conn = connect()
    try:
        conn.execute(
            "INSERT INTO analyses (game_id, depth, created_at, payload) VALUES (?,?,?,?)"
            " ON CONFLICT(game_id) DO UPDATE SET depth=excluded.depth,"
            " created_at=excluded.created_at, payload=excluded.payload",
            (game_id, int(depth), int(time.time()), json.dumps(payload, separators=(",", ":"))),
        )
        conn.commit()
    finally:
        conn.close()


def delete_analysis(game_id):
    init()
    conn = connect()
    try:
        conn.execute("DELETE FROM analyses WHERE game_id=?", (game_id,))
        conn.commit()
    finally:
        conn.close()


def list_review_rows():
    """Every current review with its game row, for the progress and puzzle views."""
    init()
    conn = connect()
    try:
        rows = conn.execute(
            "SELECT g.id, g.site, g.url, g.white, g.black, g.white_elo, g.black_elo, g.result,"
            " g.time_class, g.time_control, g.played_at, g.eco, g.opening, g.user_color,"
            " a.payload"
            " FROM games g JOIN analyses a ON a.game_id = g.id"
            " ORDER BY g.played_at DESC, g.id DESC"
        ).fetchall()
        out = []
        for row in rows:
            item = dict(row)
            try:
                payload = json.loads(item.pop("payload") or "{}")
            except ValueError:
                continue
            if payload.get("version", 0) < ANALYZER_VERSION:
                continue
            item["analysis"] = payload
            out.append(item)
        return out
    finally:
        conn.close()


# ---------------------------------------------------------------- partial reviews

def save_partial(game_id, depth, pgn_key, raw):
    """Keep the engine results finished so far, so a stopped review can resume."""
    init()
    import time

    conn = connect()
    try:
        conn.execute(
            "INSERT INTO partials (game_id, depth, pgn_key, updated_at, payload) VALUES (?,?,?,?,?)"
            " ON CONFLICT(game_id) DO UPDATE SET depth=excluded.depth, pgn_key=excluded.pgn_key,"
            " updated_at=excluded.updated_at, payload=excluded.payload",
            (game_id, int(depth), str(pgn_key or ""), int(time.time()),
             json.dumps(raw, separators=(",", ":"))),
        )
        conn.commit()
    finally:
        conn.close()


def get_partial(game_id, depth=None, pgn_key=None):
    """Saved partial results for this game, when depth and PGN still match."""
    init()
    conn = connect()
    try:
        row = conn.execute(
            "SELECT depth, pgn_key, payload FROM partials WHERE game_id=?", (game_id,)
        ).fetchone()
        if not row:
            return None
        if depth is not None and int(row["depth"]) != int(depth):
            return None
        if pgn_key is not None and str(row["pgn_key"]) != str(pgn_key):
            return None
        try:
            raw = json.loads(row["payload"])
        except ValueError:
            return None
        if not isinstance(raw, list):
            return None
        return {"depth": int(row["depth"]), "pgn_key": row["pgn_key"], "raw": raw}
    finally:
        conn.close()


def delete_partial(game_id):
    init()
    conn = connect()
    try:
        conn.execute("DELETE FROM partials WHERE game_id=?", (game_id,))
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------- players / settings

def save_player(site, username):
    import time

    init()
    conn = connect()
    try:
        conn.execute(
            "INSERT INTO players (site, username, last_sync) VALUES (?,?,?)"
            " ON CONFLICT(site) DO UPDATE SET username=excluded.username, last_sync=excluded.last_sync",
            (site, username, int(time.time())),
        )
        conn.execute(
            "INSERT INTO settings (k, v) VALUES (?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
            ("player." + site, username),
        )
        conn.commit()
    finally:
        conn.close()


def get_players():
    init()
    conn = connect()
    try:
        return {r["site"]: {"username": r["username"], "last_sync": r["last_sync"]}
                for r in conn.execute("SELECT * FROM players")}
    finally:
        conn.close()


def get_setting(key, default=None):
    init()
    conn = connect()
    try:
        row = conn.execute("SELECT v FROM settings WHERE k=?", (key,)).fetchone()
        return row["v"] if row else default
    finally:
        conn.close()


def set_setting(key, value):
    init()
    conn = connect()
    try:
        conn.execute(
            "INSERT INTO settings (k, v) VALUES (?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
            (key, str(value)),
        )
        conn.commit()
    finally:
        conn.close()


def claim_setting(key, value="1"):
    """Set a setting only when it is empty. True when this call set it.

    Two launches can start together. The UPDATE is one statement, so only one
    of them wins the claim and only one opens the setup page.
    """
    init()
    conn = connect()
    try:
        cur = conn.execute(
            "UPDATE settings SET v=? WHERE k=? AND (v IS NULL OR v='')",
            (str(value), key))
        if cur.rowcount == 0:
            cur = conn.execute(
                "INSERT OR IGNORE INTO settings (k, v) VALUES (?,?)",
                (key, str(value)))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()
