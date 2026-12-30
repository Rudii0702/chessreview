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

-- Small per-game progress rows and puzzle positions, so Progress and puzzles
-- do not parse every full review on each request.
CREATE TABLE IF NOT EXISTS review_progress (
    game_id TEXT PRIMARY KEY,
    version INTEGER,
    data    TEXT
);

CREATE TABLE IF NOT EXISTS review_puzzles (
    puzzle_id TEXT PRIMARY KEY,
    game_id   TEXT,
    played_at INTEGER,
    data      TEXT
);

-- Solved/revealed puzzle results for spaced practice.
CREATE TABLE IF NOT EXISTS puzzle_results (
    puzzle_id TEXT PRIMARY KEY,
    solved    INTEGER,
    attempts  INTEGER,
    last_seen INTEGER,
    due_at    INTEGER
);
"""

# Bump when the cached progress/puzzle shape changes; cached rows are rebuilt
# once from the saved reviews on the next request.
CACHE_VERSION = 1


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


def after_restore():
    """Forget the open flag so the restored file gets any missing tables."""
    global _READY
    _READY = False
    init()


# ---------------------------------------------------------------- games

GAME_FIELDS = [
    "id", "site", "site_game_id", "url", "white", "black", "white_elo", "black_elo",
    "result", "time_class", "time_control", "played_at", "pgn", "eco", "opening", "user_color",
]

# Any saved review counts as reviewed, even an older-analyzer one: it stays
# visible and is marked as old instead of vanishing from history.
_REVIEWED_SQL = "(a.game_id IS NOT NULL)"
_OLD_SQL = ("(a.game_id IS NOT NULL AND "
            "COALESCE(json_extract(a.payload, '$.version'), 0) < ?)")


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
    elif reviewed == "no":
        where.append("NOT " + _REVIEWED_SQL)
    elif reviewed == "old":
        where.append(_OLD_SQL)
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
            r["analyzed"] = 1 if r["analyzed"] else 0
            ver = int(r.pop("ver", 0) or 0)
            # Older reviews still show, with a note that they are old.
            r["old"] = 1 if (r["analyzed"] and ver < ANALYZER_VERSION) else 0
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

                game["analysis"] = payload
                game["analysis_depth"] = a["depth"]
                game["analyzed_at"] = a["created_at"]
                # Old reviews stay visible, marked so the UI can say so.
                if payload.get("version", 0) < ANALYZER_VERSION:
                    game["analysisOld"] = True
            except ValueError:
                pass
        p = conn.execute("SELECT 1 FROM partials WHERE game_id=?", (game_id,)).fetchone()
        game["resumable"] = bool(p)
        return game
    finally:
        conn.close()


def _cache_game(conn, game_id, payload):
    """Write the compact progress and puzzle rows for one saved review."""
    import stats as stats_mod

    row = conn.execute(
        "SELECT id, site, url, white, black, white_elo, black_elo, result, time_class,"
        " time_control, played_at, eco, opening, user_color, pgn FROM games WHERE id=?",
        (game_id,),
    ).fetchone()
    conn.execute("DELETE FROM review_progress WHERE game_id=?", (game_id,))
    conn.execute("DELETE FROM review_puzzles WHERE game_id=?", (game_id,))
    if not row:
        return
    game = dict(row)
    game["analysis"] = payload
    entry = stats_mod.progress_entry(game)
    if entry:
        conn.execute(
            "INSERT INTO review_progress (game_id, version, data) VALUES (?,?,?)",
            (game_id, int(payload.get("version") or 0), json.dumps(entry, separators=(",", ":"))),
        )
    for puzzle in stats_mod.puzzles_for_row(game):
        conn.execute(
            "INSERT OR REPLACE INTO review_puzzles (puzzle_id, game_id, played_at, data)"
            " VALUES (?,?,?,?)",
            (puzzle["id"], game_id, int(puzzle.get("played_at") or 0),
             json.dumps(puzzle, separators=(",", ":"))),
        )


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
        _cache_game(conn, game_id, payload)
        conn.commit()
    finally:
        conn.close()


def delete_analysis(game_id):
    init()
    conn = connect()
    try:
        conn.execute("DELETE FROM analyses WHERE game_id=?", (game_id,))
        conn.execute("DELETE FROM review_progress WHERE game_id=?", (game_id,))
        conn.execute("DELETE FROM review_puzzles WHERE game_id=?", (game_id,))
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
            " g.time_class, g.time_control, g.played_at, g.eco, g.opening, g.user_color, g.pgn,"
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
            if not isinstance(payload, dict):
                continue
            item["analysis"] = payload
            out.append(item)
        return out
    finally:
        conn.close()


# ---------------------------------------------------------------- review cache

def ensure_review_cache():
    """Build the compact progress/puzzle cache once, or after a cache bump."""
    init()
    conn = connect()
    try:
        row = conn.execute("SELECT v FROM settings WHERE k='review.cache_v'").fetchone()
        if row and str(row["v"]) == str(CACHE_VERSION):
            return
        conn.execute("DELETE FROM review_progress")
        conn.execute("DELETE FROM review_puzzles")
        items = conn.execute(
            "SELECT g.id, g.site, g.url, g.white, g.black, g.white_elo, g.black_elo, g.result,"
            " g.time_class, g.time_control, g.played_at, g.eco, g.opening, g.user_color, g.pgn,"
            " a.payload FROM games g JOIN analyses a ON a.game_id = g.id"
        ).fetchall()
        for item in items:
            try:
                payload = json.loads(item["payload"] or "{}")
            except ValueError:
                continue
            if isinstance(payload, dict):
                _cache_game(conn, item["id"], payload)
        conn.execute(
            "INSERT INTO settings (k, v) VALUES ('review.cache_v', ?)"
            " ON CONFLICT(k) DO UPDATE SET v=excluded.v",
            (str(CACHE_VERSION),),
        )
        conn.commit()
    finally:
        conn.close()


def list_progress_entries():
    """Compact progress entries for every saved review (parsed from cache)."""
    ensure_review_cache()
    conn = connect()
    try:
        out = []
        for row in conn.execute("SELECT data FROM review_progress"):
            try:
                entry = json.loads(row["data"] or "{}")
            except ValueError:
                continue
            if isinstance(entry, dict):
                out.append(entry)
        return out
    finally:
        conn.close()


def list_puzzle_items():
    """Cached puzzle positions from every saved review."""
    ensure_review_cache()
    conn = connect()
    try:
        out = []
        for row in conn.execute("SELECT data FROM review_puzzles"):
            try:
                item = json.loads(row["data"] or "{}")
            except ValueError:
                continue
            if isinstance(item, dict):
                out.append(item)
        return out
    finally:
        conn.close()


def save_puzzle_result(puzzle_id, solved, now=None):
    """Remember a solved or revealed puzzle and when it comes back."""
    import time

    init()
    now = int(now if now is not None else time.time())
    solved = 1 if solved else 0
    # A solved puzzle returns after a week; a revealed one returns tomorrow.
    due = now + (7 * 86400 if solved else 86400)
    conn = connect()
    try:
        conn.execute(
            "INSERT INTO puzzle_results (puzzle_id, solved, attempts, last_seen, due_at)"
            " VALUES (?,?,1,?,?)"
            " ON CONFLICT(puzzle_id) DO UPDATE SET solved=excluded.solved,"
            " attempts=attempts+1, last_seen=excluded.last_seen, due_at=excluded.due_at",
            (str(puzzle_id), solved, now, due),
        )
        conn.commit()
    finally:
        conn.close()


def get_puzzle_results():
    init()
    conn = connect()
    try:
        return {row["puzzle_id"]: {"solved": int(row["solved"] or 0),
                                     "attempts": int(row["attempts"] or 0),
                                     "last_seen": int(row["last_seen"] or 0),
                                     "due_at": int(row["due_at"] or 0)}
                for row in conn.execute("SELECT * FROM puzzle_results")}
    finally:
        conn.close()


def cleanup_orphans():
    """Remove saved rows whose game is gone and compact the database file."""
    init()
    conn = connect()
    try:
        removed = 0
        statements = [
            "DELETE FROM analyses WHERE game_id NOT IN (SELECT id FROM games)",
            "DELETE FROM partials WHERE game_id NOT IN (SELECT id FROM games)",
            "DELETE FROM review_progress WHERE game_id NOT IN (SELECT id FROM games)",
            "DELETE FROM review_puzzles WHERE game_id NOT IN (SELECT id FROM games)",
            "DELETE FROM review_progress WHERE game_id NOT IN (SELECT game_id FROM analyses)",
            "DELETE FROM review_puzzles WHERE game_id NOT IN (SELECT game_id FROM analyses)",
        ]
        for sql in statements:
            cur = conn.execute(sql)
            removed += max(0, cur.rowcount)
        conn.commit()
        conn.execute("VACUUM")
        return removed
    finally:
        conn.close()


def backup_to(path):
    """Write a consistent copy of the database to `path`."""
    init()
    src = connect()
    dest = sqlite3.connect(path)
    try:
        src.backup(dest)
    finally:
        dest.close()
        src.close()


def restore_from(path):
    """Replace the live database with a validated backup file."""
    import shutil

    init()
    shutil.copyfile(path, db_path())
    after_restore()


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
