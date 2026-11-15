"""Opening book: ECO names plus the theory moves that follow each position."""
import json
import os
import threading

import chess

_LOCK = threading.Lock()
_TABLE = None


def pos_key(board):
    ep = chess.square_name(board.ep_square) if board.ep_square is not None else "-"
    return "%s|%s|%s|%s" % (board.board_fen(), "w" if board.turn else "b", board.castling_xfen(), ep)


def _candidate_paths():
    here = os.path.dirname(os.path.abspath(__file__))
    paths = [os.path.join(here, "assets", "data", "openings.json")]
    try:
        import sys

        if getattr(sys, "_MEIPASS", None):
            paths.insert(0, os.path.join(sys._MEIPASS, "assets", "data", "openings.json"))
    except Exception:  # noqa: BLE001
        pass
    return paths


def _load():
    global _TABLE
    with _LOCK:
        if _TABLE is not None:
            return _TABLE
        table = {}
        for path in _candidate_paths():
            if os.path.exists(path):
                try:
                    with open(path, "r", encoding="utf-8") as fh:
                        table = json.load(fh)
                    break
                except (ValueError, OSError):
                    continue
        _TABLE = table
        return _TABLE


def build_from_tsvs(directory):
    """a.tsv..e.tsv -> {position: [eco, name, [book moves]]}.

    Book moves are ordered by how many named lines share them, so the main line
    comes first and obscure variations trail at the end.
    """
    table = {}  # position -> [eco, name, {uci: how many named lines use it}]
    for letter in "abcde":
        path = os.path.join(directory, letter + ".tsv")
        if not os.path.exists(path):
            continue
        with open(path, "r", encoding="utf-8") as fh:
            next(fh, None)  # header
            for row in fh:
                parts = row.rstrip("\n").split("\t")
                if len(parts) < 3:
                    continue
                eco, name, pgn = parts[0], parts[1], parts[2]
                board = chess.Board()
                for token in pgn.split():
                    if token.endswith("."):
                        continue
                    try:
                        move = board.parse_san(token)
                    except ValueError:
                        break
                    counts = table.setdefault(pos_key(board), ["", "", {}])[2]
                    counts[move.uci()] = counts.get(move.uci(), 0) + 1
                    board.push(move)
                else:
                    # The whole line parsed, so this position closes a named opening.
                    entry = table.setdefault(pos_key(board), ["", "", {}])
                    entry[0], entry[1] = eco, name

    for entry in table.values():
        entry[2] = [uci for uci, _ in sorted(entry[2].items(), key=lambda kv: -kv[1])]
    return table


def lookup(board):
    """(eco, name) for this exact position if it closes a known opening."""
    entry = _load().get(pos_key(board))
    if not entry or not entry[1]:
        return None
    return entry[0], entry[1]


def book_moves(board):
    """UCI continuations that are known theory from this position, in book order."""
    entry = _load().get(pos_key(board))
    if not entry or not entry[2]:
        return []
    return list(entry[2])


def book_move_sans(board, limit=3):
    """The theory continuations from this position as readable SAN."""
    out = []
    for uci in book_moves(board):
        try:
            move = chess.Move.from_uci(uci)
        except ValueError:
            continue
        if move not in board.legal_moves:
            continue
        out.append(board.san(move))
        if len(out) >= limit:
            break
    return out
