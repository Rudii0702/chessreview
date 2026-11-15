"""Stockfish-driven game review, following Chess.com's Classification V2 rules.

Classification V2 scores a move by how many "expected points" (win probability)
it gives away:

    Best        0.00
    Excellent   0.00 - 0.02
    Good        0.02 - 0.05
    Inaccuracy  0.05 - 0.10
    Mistake     0.10 - 0.20
    Blunder     0.20 +

Brilliant / Great / Miss / Book are rule based on top of that, using the
definitions Chess.com publishes:
  - Brilliant: a sound piece sacrifice that is (nearly) the best move, that you
    were not forced into, in a position you were not already completely winning.
  - Great: a move that changed the course of the game (or the only good move).
  - Miss: you failed to take a winning opportunity.
  - Blunder additionally requires losing material or allowing mate.
"""
import io
import math
import os
import queue
import subprocess
import sys
import threading

import chess
import chess.engine
import chess.pgn

import coach as coach_mod
import openings
from chessmath import PIECE_VALUE, exchange_value, material, material_from, sacrifice_amount

# This build has no console of its own, and Windows gives every console subprocess
# a console window: without this flag each engine in the pool flashes up a black
# terminal (a new Windows Terminal tab on Windows 11) — ten per review.
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0

# Bump whenever classification or scoring changes, so saved reviews from an older
# engine are not shown as if they were current.
ANALYZER_VERSION = 6

# Stockfish's own limit is depth 245, but past roughly 30 the search is deep
# enough that extra plies buy nothing a human review can use while the time per
# position keeps doubling. 30 is the deepest level the app offers.
MAX_DEPTH = 30
DEEP_DEPTH = 24  # from here the pool widens and the verify pass stops paying off
# Pure depth stops being usable past 26 (a 57-move game took 84s at 26 and would
# take minutes at 28+), so the top level asks for depth 30 and stops each
# position after this many nodes. This engine does about 1.1 million nodes per
# second per thread, so the budget puts a hard ceiling on the wait while still
# letting quiet positions reach depth 30.
NODE_BUDGET = {30: 6_000_000}

MATE_CP = 10000
CLASS_ORDER = [
    "brilliant", "great", "best", "excellent", "good", "book",
    "inaccuracy", "mistake", "miss", "blunder",
]
CLASS_LABEL = {
    "brilliant": "Brilliant", "great": "Great", "best": "Best", "excellent": "Excellent",
    "good": "Good", "book": "Book", "inaccuracy": "Inaccuracy", "mistake": "Mistake",
    "miss": "Miss", "blunder": "Blunder", "forced": "Forced",
}

# Chess.com's Classification V2 expected-points bands. A band is only entered if
# the move also moves real centipawns: the EP curve is far more sensitive near
# 50% than a human eye, so raw EP alone flags eval wobble as an error.
EP_EXCELLENT = 0.02
EP_GOOD = 0.05
EP_INACCURACY = 0.10
EP_MISTAKE = 0.20
INACCURACY_CP = 35
MISTAKE_CP = 70


# ---------------------------------------------------------------- engine

def find_engine(explicit=None):
    candidates = []
    if explicit:
        candidates.append(explicit)
    env = os.environ.get("CHESSREVIEW_ENGINE")
    if env:
        candidates.append(env)
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.dirname(here)
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        eng_dir = os.path.join(meipass, "engine")
        candidates.append(os.path.join(eng_dir, "stockfish.exe"))
        if os.path.isdir(eng_dir):
            for name in sorted(os.listdir(eng_dir)):
                if name.lower().endswith(".exe"):
                    candidates.append(os.path.join(eng_dir, name))
    for folder in (os.path.join(root, "vendor", "stockfish"), os.path.join(here, "engine")):
        if os.path.isdir(folder):
            for name in sorted(os.listdir(folder)):
                if name.lower().endswith(".exe"):
                    candidates.append(os.path.join(folder, name))
    candidates += ["stockfish", "stockfish.exe"]
    for c in candidates:
        if c in ("stockfish", "stockfish.exe") or os.path.exists(c):
            return c
    return None


class Engine:
    def __init__(self, path, threads=None, hash_mb=64):
        self.path = path
        self.engine = chess.engine.SimpleEngine.popen_uci(path, creationflags=CREATE_NO_WINDOW)
        try:
            cpus = os.cpu_count() or 4
            # Measured on this build: one thread is 4x faster per position than
            # 16 (Lazy SMP overhead dominates at these depths), so parallel speed
            # comes from EnginePool running many single-threaded engines.
            threads = int(threads or max(1, min(4, cpus // 4)))
            try:
                self.engine.configure({"Threads": threads, "Hash": hash_mb})
            except chess.engine.EngineError:
                pass
            self.name = getattr(self.engine, "id", {}).get("name", "Stockfish")
        except BaseException:
            # Never leave a Stockfish process behind if setup fails halfway.
            self.close()
            raise

    def analyse(self, board, depth, multipv=1, nodes=None):
        limit = chess.engine.Limit(depth=int(depth), nodes=nodes)
        infos = self.engine.analyse(board, limit, multipv=multipv)
        if isinstance(infos, dict):
            infos = [infos]
        lines = []
        for info in infos:
            score = info.get("score")
            if score is None:
                continue
            white = score.white()
            if white.is_mate():
                mate = white.mate()
                if mate == 0:
                    # mate 0 means the side to move is checkmated, and that sign is
                    # lost in the PovScore flip: white only wins if black is to move.
                    mate = 1 if board.turn == chess.BLACK else -1
                capped = max(-90, min(90, mate))
                cp = (MATE_CP - 100 * abs(capped)) * (1 if mate > 0 else -1)
            else:
                cp, mate = white.score(), None
            lines.append({"cp": cp, "mate": mate, "pv": [m.uci() for m in info.get("pv", [])]})
        # python-chess returns MultiPV lines best-first for the side to move.
        # Never re-sort by White's score: for a black-to-move position that would
        # reverse the ranking and pick White's favourite move as "best".
        if len(lines) > 1:
            if board.turn == chess.WHITE:
                lines.sort(key=lambda x: x["cp"], reverse=True)
            else:
                lines.sort(key=lambda x: x["cp"])
        return lines

    def close(self):
        try:
            self.engine.quit()
        except Exception:  # noqa: BLE001
            pass


# ---------------------------------------------------------------- math

def expected_points(cp, mate=None):
    """Win probability in [0, 1] for the side the score is from."""
    if mate is not None and mate != 0:
        return 1.0 if mate > 0 else 0.0
    cp = max(-3000, min(3000, cp))
    return 1.0 / (1.0 + math.exp(-0.00368208 * cp))


def ep_to_cp(ep):
    """Inverse of expected_points: map a win probability back onto a cp scale."""
    ep = min(max(ep, 0.002), 0.998)
    return math.log(ep / (1 - ep)) / 0.00368208


def move_accuracy(ep_before, ep_after):
    """Per-move accuracy, in the same family as the lichess/chess.com models."""
    drop = max(0.0, ep_before - ep_after) * 100.0
    acc = 103.1668 * math.exp(-0.04354 * drop) - 3.1669
    return max(0.0, min(100.0, acc))


def pv_material_loss(board_before, pv, mover_color, plies=10):
    """Material the mover ends up down after the engine's continuation."""
    board = board_before.copy()
    start = material_from(board, mover_color)
    for uci in pv[:plies]:
        try:
            move = chess.Move.from_uci(uci)
        except ValueError:
            break
        if move not in board.legal_moves:
            break
        board.push(move)
    return start - material_from(board, mover_color)


def san_line(board, pv_ucis, limit=8):
    b = board.copy()
    out = []
    for uci in pv_ucis[:limit]:
        try:
            move = chess.Move.from_uci(uci)
        except ValueError:
            break
        if move not in b.legal_moves:
            break
        out.append(b.san(move))
        b.push(move)
    return out


def accuracy_of(values, weights):
    """Volatility-weighted harmonic mean (outliers hurt, like chess.com's score)."""
    if not values:
        return 0.0
    total_weight = sum(weights)
    if total_weight <= 0:
        return sum(values) / len(values)
    denom = sum(w / max(v, 0.5) for v, w in zip(values, weights))
    return max(0.0, min(100.0, total_weight / denom))


def volatility_weights(eps):
    weights = []
    for i in range(len(eps)):
        window = eps[max(0, i - 2):i + 3]
        mean = sum(window) / len(window)
        variance = sum((x - mean) ** 2 for x in window) / len(window)
        weights.append(1.0 + 4.0 * math.sqrt(variance))
    return weights


# ---------------------------------------------------------------- classification

def _severity(cp_swing):
    """Inaccuracy or mistake, but only once the eval drop is real centipawns."""
    if cp_swing >= MISTAKE_CP:
        return "mistake"
    if cp_swing >= INACCURACY_CP:
        return "inaccuracy"
    return "good"


def classify(delta, is_top, book, sac, only_move, ep_before, ep_after, ep_second,
             ep_best, material_loss, mate_allowed, endgame=False, cp_swing=0):
    # Book: theory that isn't clearly bad.
    if book and delta <= EP_INACCURACY:
        return "book"

    # Brilliant: a real sacrifice, best, you weren't forced and weren't already
    # winning, and a sound alternative existed (brilliance requires a choice).
    # chess.com advises: in the endgame a brilliant sac must be the only good
    # move; in the opening/middlegame it may be one of several good options.
    if (sac >= 1.0 and is_top and delta <= 0.02 and ep_after >= 0.40
            and ep_before <= 0.90 and not only_move
            and (not endgame or ep_second <= ep_after - 0.10)):
        return "brilliant"

    # Great: the move that changed the game. Theory is never "great": you did
    # not find the move, the book did.
    if is_top and not book and delta <= 0.01 and ep_before < 0.92:
        turned_around = ep_before <= 0.45 and ep_after >= 0.55
        took_the_win = ep_before < 0.85 <= ep_after
        only_good_move = ep_second <= 0.45 and ep_after >= 0.55
        if turned_around or took_the_win or only_good_move:
            return "great"

    # Miss: you had the win and let it go.
    if (ep_best >= 0.90 and ep_after <= 0.80 and delta >= 0.08 and not is_top):
        return "miss"

    # Chess.com's table puts Best at exactly 0.00 expected points lost: only the
    # engine's own top move qualifies. Near-equal alternatives are Excellent, not
    # Best (labelling them Best was inflating the count). A book move is never
    # "Best" either - the coach must never credit the engine for theory.
    if is_top and not book:
        return "best"

    if delta <= EP_EXCELLENT:
        return "excellent"
    if delta <= EP_GOOD:
        return "good"
    if delta <= EP_INACCURACY:
        # This band tops out at Inaccuracy whatever the centipawn loss says.
        return "inaccuracy" if cp_swing >= INACCURACY_CP else "good"
    if delta <= EP_MISTAKE:
        return _severity(cp_swing)
    # Blunder territory: chess.com also requires real material or a forced mate.
    if material_loss >= 1.5 or mate_allowed:
        return "blunder"
    return _severity(cp_swing)


# ---------------------------------------------------------------- review

def backfill_line_squares(report, pgn_text):
    """Add from/to squares to engine lines saved before they were recorded.

    Older reviews kept the engine line as SAN only. Replaying it on the position
    it belongs to recovers the squares without touching the engine, so a saved
    review keeps working instead of being invalidated for a display detail.
    """
    moves = report.get("moves") or []
    pending = []
    for entry in moves:
        line = ((entry.get("coach") or {}).get("notes") or {}).get("line") or []
        if line and any("uci" not in step for step in line):
            pending.append(entry)
    if not pending:
        return False

    game = chess.pgn.read_game(io.StringIO(pgn_text or ""))
    if game is None:
        return False
    board = game.board()
    positions = [board.copy()]
    for move in game.mainline_moves():
        board.push(move)
        positions.append(board.copy())

    for entry in pending:
        try:
            ply = int(entry.get("ply") or 0)
        except (TypeError, ValueError):
            continue
        if not 1 <= ply < len(positions):
            continue
        probe = positions[ply - 1].copy()
        for step in entry["coach"]["notes"]["line"]:
            if "uci" in step:
                move = chess.Move.from_uci(step["uci"])
            else:
                try:
                    move = probe.parse_san(step["san"])
                except ValueError:
                    break
                step["uci"] = move.uci()
            probe.push(move)
    return True


def _pack_lines(lines):
    if not lines:
        lines = [{"cp": 0, "mate": None, "pv": []}]
    return {
        "best": lines[0]["pv"][0] if lines[0]["pv"] else None,
        "cp": lines[0]["cp"],
        "mate": lines[0]["mate"],
        "pv": lines[0]["pv"],
        "lines": lines,
    }


class EnginePool:
    """A set of single-threaded engines chewing through positions in parallel.

    One engine per worker thread (python-chess engines are not thread-safe), each
    pinned to one thread: that combination is roughly an order of magnitude
    faster on a multi-core machine than one heavily-threaded engine here.
    """

    def __init__(self, path, workers=None, hash_mb=64):
        cpus = os.cpu_count() or 4
        count = int(workers or max(2, min(10, cpus - 2)))
        self.engines = []
        try:
            for _ in range(count):
                self.engines.append(Engine(path, threads=1, hash_mb=hash_mb))
        except BaseException:
            self.close()
            raise
        self.name = self.engines[0].name if self.engines else "Stockfish"

    def analyse_many(self, boards, depth, multipv=1, progress=None, cancel=None,
                     offset=0, total=0, nodes=None):
        results = [None] * len(boards)
        tasks = queue.Queue()
        for i in range(len(boards)):
            tasks.put(i)
        done = [0]
        lock = threading.Lock()
        errors = []

        def work(eng):
            while True:
                try:
                    i = tasks.get_nowait()
                except queue.Empty:
                    return
                if cancel is not None and cancel():
                    return
                try:
                    lines = eng.analyse(boards[i], depth, multipv=multipv, nodes=nodes)
                except Exception as exc:  # noqa: BLE001
                    errors.append(exc)
                    return
                results[i] = lines
                with lock:
                    done[0] += 1
                    if progress:
                        progress(offset + done[0], total)

        threads = [threading.Thread(target=work, args=(e,), daemon=True)
                   for e in self.engines]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        if errors:
            raise errors[0]
        if cancel is not None and cancel():
            raise RuntimeError("cancelled")
        missing = [i for i, r in enumerate(results) if r is None]
        if missing:
            # Every task index is consumed exactly once, so this can only happen
            # if a worker died without recording an error. Never hand back a
            # half-filled list: the caller would score Nones as real evals.
            raise RuntimeError("analysis incomplete: %d of %d positions returned nothing"
                               % (len(missing), len(results)))
        return results

    def close(self):
        for eng in self.engines:
            eng.close()
        self.engines = []


def review_game(pgn_text, depth=18, engine_path=None, workers=None, progress=None,
                cancel=None, verify=True):
    game = chess.pgn.read_game(io.StringIO(pgn_text))
    if game is None:
        raise ValueError("Could not read that PGN.")

    moves = list(game.mainline_moves())
    if not moves:
        raise ValueError("That game has no moves.")

    board = game.board()
    positions = [board.copy()]
    for move in moves:
        board.push(move)
        positions.append(board.copy())

    path = find_engine(engine_path)
    if not path:
        raise RuntimeError("Stockfish was not found. Put stockfish.exe in the engine folder "
                           "or set the engine path in Settings.")

    depth = max(6, min(MAX_DEPTH, int(depth)))
    budget = NODE_BUDGET.get(depth)
    # The verify pass re-checks borderline moves at depth + 4. Past depth 22 that
    # would be no deeper than the main pass, so it is pure extra wait.
    verify = verify and depth < 22
    verify_depth = min(depth + 4, 22)
    verify_cap = 12

    # A pool of single-threaded engines: one position per engine, in parallel.
    # Deep searches are slow per position, so widen the pool to every free core
    # and give each engine a bigger hash to avoid re-searching.
    if workers is None and depth >= DEEP_DEPTH:
        workers = max(2, min(os.cpu_count() or 4, 18) - 2)
    pool = EnginePool(path, workers=workers,
                      hash_mb=128 if depth >= DEEP_DEPTH else 64)
    engine_name = pool.name
    try:
        # Pass 1: every position, single best line.
        raw = pool.analyse_many(positions, depth, multipv=1, progress=progress, cancel=cancel,
                                total=len(positions) + (verify_cap if verify else 0),
                                nodes=budget)
        evals = [_pack_lines(lines) for lines in raw]

        # Pass 2: re-check only the positions that are actually close, deeper and
        # with two lines, which is what the Great/only-move rules need.
        if verify:
            need = set()
            for i in range(1, len(positions)):
                sign = 1 if positions[i - 1].turn == chess.WHITE else -1
                before = evals[i - 1]
                after = evals[i]
                ep_before = expected_points(
                    sign * before["cp"],
                    sign * before["mate"] if before["mate"] is not None else None)
                ep_after = expected_points(
                    sign * after["cp"],
                    sign * after["mate"] if after["mate"] is not None else None)
                delta = max(0.0, ep_before - ep_after)
                # Below 0.02 the label is settled (Best/Excellent); above 0.35 it is
                # a blunder whatever the exact number is.
                if 0.02 < delta < 0.35:
                    need.add(i - 1)
                    need.add(i)
            indices = sorted(need)[:verify_cap]
            if indices:
                refined = pool.analyse_many(
                    [positions[i] for i in indices], verify_depth, multipv=2,
                    progress=progress, cancel=cancel,
                    offset=len(positions), total=len(positions) + len(indices),
                )
                for idx, lines in zip(indices, refined):
                    evals[idx] = _pack_lines(lines)
    finally:
        pool.close()

    headers = game.headers
    opening_eco, opening_name = headers.get("ECO") or "", headers.get("Opening") or ""
    for pos in positions[:30]:
        hit = openings.lookup(pos)
        if hit:
            opening_eco, opening_name = hit

    entries = []
    accuracies = {"white": [], "black": []}
    weights = {"white": [], "black": []}
    ep_series = []
    losses = {"white": [], "black": []}
    counts = {"white": {c: 0 for c in CLASS_ORDER}, "black": {c: 0 for c in CLASS_ORDER}}

    for i in range(len(positions)):
        sign = 1 if positions[i].turn == chess.WHITE else -1
        cp = evals[i]["cp"] * sign
        mate = evals[i]["mate"] * sign if evals[i]["mate"] is not None else None
        ep_series.append(expected_points(cp, mate))

    for i, move in enumerate(moves):
        before, after = positions[i], positions[i + 1]
        color = "white" if before.turn == chess.WHITE else "black"
        sign = 1 if before.turn == chess.WHITE else -1

        e_before, e_after = evals[i], evals[i + 1]
        cp_before = sign * e_before["cp"]
        cp_after = sign * e_after["cp"]
        mate_before = e_before["mate"] * sign if e_before["mate"] is not None else None
        mate_after = e_after["mate"] * sign if e_after["mate"] is not None else None

        ep_before = expected_points(cp_before, mate_before)
        ep_after = expected_points(cp_after, mate_after)
        delta = max(0.0, ep_before - ep_after)

        second = e_before["lines"][1] if len(e_before["lines"]) > 1 else None
        if second:
            ep_second = expected_points(sign * second["cp"],
                                        sign * second["mate"] if second["mate"] is not None else None)
        else:
            ep_second = max(0.0, ep_before - 0.30)

        best_uci = e_before["best"]
        is_top = bool(best_uci) and move.uci() == best_uci
        ep_best = ep_before

        only_move = before.legal_moves.count() == 1
        # Book: the move is a recorded continuation of this position, or it lands
        # us on a position that is itself inside a named line (covers the last
        # move of a variation and simple transpositions). No ply cutoff: theory
        # runs as deep as the table does.
        book_hit = openings.lookup(before)
        book_after = openings.lookup(after)
        theory = move.uci() in openings.book_moves(before)
        if not theory and book_after is not None and not book_hit:
            theory = True
        named = book_hit or book_after
        opening_here = named[1] if named else opening_name
        sac = sacrifice_amount(before, move)
        pv_loss = pv_material_loss(before, e_after["pv"], before.turn)
        mate_allowed = bool(mate_after is not None and mate_after < 0)
        material_loss = max(sac, pv_loss)

        non_pawn = 0
        for square in chess.SQUARES:
            piece = before.piece_at(square)
            if piece is not None and piece.piece_type not in (chess.PAWN, chess.KING):
                non_pawn += 1

        # Clamp both evals: mate scores and +9.9 -> +9.8 must not count as huge loss.
        cp_loss = max(0.0, max(-1000.0, min(1000.0, cp_before))
                      - max(-1000.0, min(1000.0, cp_after)))

        cls = classify(delta, is_top, theory, sac, only_move, ep_before, ep_after,
                       ep_second, ep_best, material_loss, mate_allowed,
                       endgame=non_pawn <= 6, cp_swing=cp_loss)

        acc = move_accuracy(ep_before, ep_after)

        best_move = chess.Move.from_uci(best_uci) if best_uci else None
        if best_move is not None and best_move not in before.legal_moves:
            best_move = None
        best_san = before.san(best_move) if best_move else ""

        punish = None
        if cls in ("inaccuracy", "mistake", "blunder", "miss"):
            for uci in e_after["pv"][:1]:
                try:
                    candidate = chess.Move.from_uci(uci)
                except ValueError:
                    candidate = None
                if candidate is not None and candidate in after.legal_moves:
                    punish = candidate
                break

        entry = {
            "ply": i + 1,
            "num": i // 2 + 1,
            "color": color,
            "san": before.san(move),
            "uci": move.uci(),
            "fenBefore": before.fen(),
            "fenAfter": after.fen(),
            "cpBefore": cp_before,
            "mateBefore": mate_before,
            "cpAfter": cp_after,
            "mateAfter": mate_after,
            "whiteCpAfter": e_after["cp"],
            "mateWhiteAfter": e_after["mate"],
            "bestUci": best_uci or "",
            "bestSan": best_san,
            "pvSan": san_line(before, e_before["pv"]),
            "class": cls,
            "isBest": is_top,
            "book": theory,
            # One extra so the coach can drop the move actually played and still
            # offer three alternatives.
            "bookMoves": openings.book_move_sans(before, 4) if theory else [],
            "openingName": opening_here,
            "sacrifice": sac,
            "materialLoss": round(material_loss, 1),
            "epBefore": round(ep_before, 4),
            "epAfter": round(ep_after, 4),
            "epSecond": round(ep_second, 4),
            "delta": round(delta, 4),
            "cpLoss": int(round(cp_loss)),
            "accuracy": round(acc, 1),
            "punishSan": after.san(punish) if punish else "",
            "materialAfter": material(after) * sign,
        }
        entry["coach"] = coach_mod.explain(entry, before, after, move, best_move, punish,
                                           opening_here, pv=e_before["pv"])

        counts[color][cls] = counts[color].get(cls, 0) + 1
        accuracies[color].append(acc)
        losses[color].append(cp_loss)
        entries.append(entry)

    for color in ("white", "black"):
        series = ep_series[0::2] if color == "white" else ep_series[1::2]
        weights[color] = volatility_weights(series)[:len(accuracies[color])]
        if len(weights[color]) < len(accuracies[color]):
            weights[color] += [1.0] * (len(accuracies[color]) - len(weights[color]))

    acc = {c: round(accuracy_of(accuracies[c], weights[c]), 1) for c in ("white", "black")}
    acpl = {c: (int(round(sum(losses[c]) / len(losses[c]))) if losses[c] else 0)
            for c in ("white", "black")}

    return {
        "version": ANALYZER_VERSION,
        "engine": {"name": engine_name, "depth": depth,
                   "verifyDepth": verify_depth if verify else None,
                   "nodeBudget": budget},
        "headers": {
            "white": headers.get("White") or "",
            "black": headers.get("Black") or "",
            "whiteElo": headers.get("WhiteElo") or "",
            "blackElo": headers.get("BlackElo") or "",
            "result": headers.get("Result") or "*",
            "date": headers.get("UTCDate") or headers.get("Date") or "",
            "event": headers.get("Event") or "",
            "timeControl": headers.get("TimeControl") or "",
            "termination": headers.get("Termination") or "",
        },
        "accuracy": acc,
        "acpl": acpl,
        "counts": counts,
        "opening": {"eco": opening_eco, "name": opening_name},
        "moves": entries,
        "graph": [{"ply": i, "cp": e["cp"], "mate": e["mate"]} for i, e in enumerate(evals)],
    }
