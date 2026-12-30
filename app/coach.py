"""Coach: turn engine facts into an explanation a human would actually give.

Nothing here invents chess. Every clause comes from a checked fact: what the move
captured, what it hangs, what the opponent's best reply does, what the engine's
preferred move achieved, and how the evaluation moved.
"""
import chess

from chessmath import PIECE_NAME, PIECE_PLURAL, PIECE_VALUE, capture_gain, exchange_value

TITLES = {
    "brilliant": "Brilliant move!",
    "great": "Great find",
    "best": "Best move",
    "excellent": "Excellent move",
    "good": "Good move",
    "book": "Book move",
    "inaccuracy": "Inaccuracy",
    "mistake": "Mistake",
    "miss": "Missed chance",
    "blunder": "Blunder",
}


def pick(options, seed):
    return options[seed % len(options)]


# ---------------------------------------------------------------- facts

def _captured_name(board, move):
    if not board.is_capture(move):
        return None
    if board.is_en_passant(move):
        return "pawn"
    victim = board.piece_at(move.to_square)
    return PIECE_NAME[victim.piece_type] if victim else None


def _fork_targets(board, move, mover_color):
    """Enemy pieces the moved piece attacks after landing (worth >= 3)."""
    probe = board.copy(stack=False)
    probe.push(move)
    attacked = probe.attacks(move.to_square)
    targets = []
    for square in attacked:
        piece = probe.piece_at(square)
        if piece is None or piece.color == mover_color:
            continue
        if piece.piece_type == chess.KING:
            continue
        if PIECE_VALUE[piece.piece_type] >= 3:
            targets.append(piece)
    return targets


_DIAGONALS = ((1, 1), (1, -1), (-1, 1), (-1, -1))
_ORTHOGONALS = ((1, 0), (-1, 0), (0, 1), (0, -1))


def _step(square, direction):
    file = chess.square_file(square) + direction[0]
    rank = chess.square_rank(square) + direction[1]
    if 0 <= file < 8 and 0 <= rank < 8:
        return chess.square(file, rank)
    return None


def _pin(board, move):
    """(what is pinned, what it is pinned to) for a slider move, or None."""
    mover = board.piece_at(move.from_square)
    if mover is None:
        return None
    if mover.piece_type == chess.BISHOP:
        rays = _DIAGONALS
    elif mover.piece_type == chess.ROOK:
        rays = _ORTHOGONALS
    elif mover.piece_type == chess.QUEEN:
        rays = _DIAGONALS + _ORTHOGONALS
    else:
        return None

    probe = board.copy(stack=False)
    probe.push(move)
    for direction in rays:
        pinned = None
        square = move.to_square
        while True:
            square = _step(square, direction)
            if square is None:
                break
            piece = probe.piece_at(square)
            if piece is None:
                continue
            if piece.color == mover.color:
                break
            if pinned is None:
                if piece.piece_type == chess.KING:
                    break
                pinned = piece
                continue
            to_king = piece.piece_type == chess.KING
            behind = to_king or PIECE_VALUE[piece.piece_type] > PIECE_VALUE[pinned.piece_type]
            # Pinning a pawn to a knight means nothing; only pins that freeze a
            # real piece (or the king) are worth telling the player about.
            if behind and (to_king or PIECE_VALUE[pinned.piece_type] >= 3):
                return PIECE_NAME[pinned.piece_type], PIECE_NAME[piece.piece_type]
            break
    return None


def describe_move(board, move, limit=3):
    """Concrete, checkable things this move does, most telling first.

    Every phrase is a fact about the position after the move; nothing is guessed.
    """
    probe = board.copy(stack=False)
    probe.push(move)
    if probe.is_checkmate():
        return ["checkmate"]

    notes = []
    victim = _captured_name(board, move)
    captured, recaptured = capture_gain(board, move)
    if victim and captured - recaptured > 0:
        notes.append("wins a pawn" if victim == "pawn" else "wins the %s" % victim)
    elif victim:
        notes.append("takes the %s" % victim)
    if move.promotion is not None:
        notes.append("promotes to a %s" % PIECE_NAME[move.promotion])
    forks = _fork_targets(board, move, board.turn)
    if len(forks) >= 2:
        forks.sort(key=lambda p: -PIECE_VALUE[p.piece_type])
        notes.append("forks the %s and %s" % (PIECE_NAME[forks[0].piece_type],
                                              PIECE_NAME[forks[1].piece_type]))
    pin = _pin(board, move)
    if pin:
        notes.append("pins the %s to the %s" % pin)
    if board.is_castling(move):
        notes.append("tucks the king away")
    elif board.gives_check(move):
        notes.append("comes with check")

    mover = board.piece_at(move.from_square)
    if mover is not None:
        for square in probe.attacks(move.to_square):
            piece = probe.piece_at(square)
            if piece is None or piece.color == mover.color:
                continue
            if PIECE_VALUE[piece.piece_type] > PIECE_VALUE[mover.piece_type] + 1:
                notes.append("attacks the %s" % PIECE_NAME[piece.piece_type])
                break

    if not notes and mover is not None:
        target = chess.square_name(move.to_square)
        if mover.piece_type in (chess.KNIGHT, chess.BISHOP) and \
                chess.square_rank(move.from_square) in (0, 7):
            notes.append("develops the %s to %s" % (PIECE_NAME[mover.piece_type], target))
        elif mover.piece_type == chess.PAWN and target in ("d4", "e4", "d5", "e5"):
            notes.append("takes the centre")
    return notes[:limit]


def narrate_line(board, ucis, limit=6):
    """The engine's continuation as (move, why) pairs, stopping at the first
    move that cannot be played on this board."""
    out = []
    probe = board.copy(stack=False)
    for uci in ucis:
        if len(out) >= limit:
            break
        try:
            move = chess.Move.from_uci(uci)
        except ValueError:
            break
        if move not in probe.legal_moves:
            break
        notes = describe_move(probe, move)
        out.append({"san": probe.san(move), "uci": move.uci(),
                    "why": notes[0] if notes else _quiet_hint(probe, move)})
        probe.push(move)
    return out


def _quiet_hint(board, move):
    """Something true to say about a move with no tactical content."""
    piece = board.piece_at(move.from_square)
    if piece is None:
        return ""
    if piece.piece_type == chess.PAWN:
        return "a quiet pawn move"
    return "repositions the %s" % PIECE_NAME[piece.piece_type]


def _hanging(board):
    """Pieces of the side that is NOT to move which lose material if captured.

    `board` must have the opponent to move (i.e. the position right after a move).
    """
    victim_color = not board.turn
    out = []
    for square in chess.SQUARES:
        piece = board.piece_at(square)
        if piece is None or piece.color != victim_color or piece.piece_type == chess.KING:
            continue
        if not board.attackers(board.turn, square):
            continue
        if exchange_value(board, square, 4) > 0:
            out.append(piece)
    return out


def _state(cp, mate):
    """A short clause about the position, from the mover's point of view."""
    if mate is not None:
        return ("you have forced mate in %d" % mate) if mate > 0 else ("you are getting mated in %d" % abs(mate))
    if cp >= 600:
        return "you are completely winning"
    if cp >= 300:
        return "you are winning"
    if cp >= 130:
        return "you are clearly better"
    if cp >= 45:
        return "you are a little better"
    if cp > -45:
        return "the game is balanced"
    if cp > -130:
        return "you are slightly worse"
    if cp > -300:
        return "you are clearly worse"
    if cp > -600:
        return "you are losing"
    return "you are lost"


def _state_np(cp, mate):
    """Noun phrase for the position, e.g. 'completely winning' / 'level'."""
    if mate is not None:
        return "winning by force" if mate > 0 else "getting mated"
    if cp >= 600:
        return "completely winning"
    if cp >= 300:
        return "winning"
    if cp >= 130:
        return "clearly better"
    if cp >= 45:
        return "a little better"
    if cp > -45:
        return "level"
    if cp > -130:
        return "slightly worse"
    if cp > -300:
        return "clearly worse"
    if cp > -600:
        return "losing"
    return "lost"


def _swing(entry):
    before = _state_np(entry.get("cpBefore", 0), entry.get("mateBefore"))
    after = _state_np(entry.get("cpAfter", 0), entry.get("mateAfter"))
    if before == after:
        return ""
    return "You were %s — now you are %s." % (before, after)


def _why_good(board, move, mate_after, mover_color):
    """A concrete reason this move is good, or None."""
    if mate_after is not None and mate_after > 0:
        return "it forces mate in %d" % mate_after
    captured, recaptured = capture_gain(board, move)
    if captured - recaptured > 0:
        name = _captured_name(board, move)
        return "it wins a %s" % name if name else "it wins material"
    if move.promotion is not None:
        return "the pawn promotes"
    forks = _fork_targets(board, move, mover_color)
    if len(forks) >= 2:
        forks.sort(key=lambda p: -PIECE_VALUE[p.piece_type])
        return "it forks your %s and %s" % (PIECE_NAME[forks[0].piece_type],
                                           PIECE_NAME[forks[1].piece_type])
    if board.gives_check(move):
        return "it comes with check"
    return None


def _reply(board, reply, mover_color):
    """Facts about the opponent's best answer to the move just played."""
    if reply is None:
        return None
    info = {
        "san": board.san(reply),
        "captures": _captured_name(board, reply),
        "check": board.gives_check(reply),
        "mate": False,
        "fork": None,
    }
    probe = board.copy(stack=False)
    probe.push(reply)
    info["mate"] = probe.is_checkmate()
    forks = _fork_targets(board, reply, board.turn)
    if len(forks) >= 2:
        forks.sort(key=lambda p: -PIECE_VALUE[p.piece_type])
        info["fork"] = (PIECE_NAME[forks[0].piece_type], PIECE_NAME[forks[1].piece_type])
    return info


def _gather(entry, before, after, move, best_move, punish):
    facts = {
        "san": entry["san"],
        "captured": _captured_name(before, move),
        "gives_check": before.gives_check(move),
        "castles": before.is_castling(move),
        "promotes": move.promotion is not None,
        "sac": entry.get("sacrifice", 0),
        "material_loss": entry.get("materialLoss", 0),
        "mate_allowed": entry.get("mateAfter") is not None and entry["mateAfter"] < 0,
        "mate_after": entry.get("mateAfter"),
        "cp_after": entry.get("cpAfter", 0),
        "cp_before": entry.get("cpBefore", 0),
        "delta": entry.get("delta", 0),
        "best_san": entry.get("bestSan") or "",
        "hanging": _hanging(after),
        "reply": _reply(after, punish, before.turn),
        "best_why": None,
        "best_forks": None,
    }

    captured, recaptured = capture_gain(before, move)
    facts["net_gain"] = captured - recaptured

    if best_move is not None:
        facts["best_why"] = _why_good(before, best_move, entry.get("mateBefore"),
                                      before.turn)
        fork = _fork_targets(before, best_move, before.turn)
        if len(fork) >= 2:
            fork.sort(key=lambda p: -PIECE_VALUE[p.piece_type])
            facts["best_forks"] = (PIECE_NAME[fork[0].piece_type],
                                   PIECE_NAME[fork[1].piece_type])
    return facts


# ---------------------------------------------------------------- phrasing

def _consequence(facts, seed):
    """What went wrong after a bad move."""
    reply = facts["reply"]
    if facts["mate_allowed"]:
        return pick(["You are getting mated.", "There is a forced mate against you now.",
                     "The king cannot be saved."], seed)
    # Name the concrete refutation first: "after Nxe4 you lose your pawn" says
    # far more than "it drops material".
    if reply:
        if reply["mate"]:
            return "After %s it is mate." % reply["san"]
        if reply["captures"]:
            return "After %s you lose your %s." % (reply["san"], reply["captures"])
        if reply["fork"]:
            return "After %s you get forked — the %s and %s are both attacked." % (
                reply["san"], reply["fork"][0], reply["fork"][1])
        if reply["check"]:
            return "%s comes with check and the initiative is his." % reply["san"]
    if facts["net_gain"] < 0:
        lost = abs(facts["net_gain"])
        return pick(["That trade leaves you about %s points down." % ("%.1f" % lost).rstrip("0").rstrip("."),
                     "It gives material away for nothing.",
                     "You come out of that exchange worse."], seed)
    hanging = facts["hanging"]
    if hanging:
        names = ", ".join(PIECE_NAME[p.piece_type] for p in hanging[:3])
        return "Your %s %s left hanging." % (names, "is" if len(hanging) == 1 else "are")
    return ""


def _best_line(facts, entry, seed):
    """Why the engine's move was better."""
    why = facts["best_why"]
    san = facts["best_san"]
    if why:
        return pick(["%s was stronger — %s." % (san, why),
                     "The engine wanted %s: %s." % (san, why),
                     "%s was the move, because %s." % (san, why)], seed)
    if san:
        holding = _num(entry.get("cpBefore", 0), entry.get("mateBefore"))
        return pick(["%s was the move — it holds you at %s." % (san, holding),
                     "The engine preferred %s, keeping the game at %s." % (san, holding),
                     "%s was stronger; it keeps you at %s instead." % (san, holding)], seed)
    return ""


def _capitalize(text):
    return text[:1].upper() + text[1:] if text else text


def _clause(text):
    """A finished sentence, folded into the middle of another one."""
    body = (text or "").rstrip(".")
    return (body[:1].lower() + body[1:]) if body else body


def _or_list(items):
    if len(items) <= 2:
        return " or ".join(items)
    return "%s or %s" % (", ".join(items[:-1]), items[-1])


def explain(entry, before, after, move, best_move, punish, opening_name, pv=None):
    cls = entry["class"]
    san = entry["san"]
    seed = entry["ply"]
    facts = _gather(entry, before, after, move, best_move, punish)
    state = _state(facts["cp_after"], facts.get("mate_after"))
    best_line = _best_line(facts, entry, seed)
    consequence = _consequence(facts, seed)
    parts = []

    if cls == "book":
        # Theory, not an engine pick: a book move is never called "best".
        named = (" (%s)" % opening_name) if opening_name else ""
        alts = [c for c in (entry.get("bookMoves") or []) if c != san][:3]
        follows = (" Theory also allows %s." % _or_list(alts)) if alts else ""
        parts.append(pick([
            "%s is a book move%s.%s Nothing to calculate yet — this is known theory."
            % (san, named, follows),
            "%s is standard theory%s.%s Play the plans that go with this structure."
            % (san, named, follows),
            "Book: %s%s.%s You are still inside the opening book here."
            % (san, named, follows),
        ], seed))

    elif cls == "best":
        why = _why_good(before, move, facts["mate_after"], before.turn)
        head = pick(["%s was the best move" % san,
                     "%s is the engine's top choice" % san,
                     "Best move: %s" % san], seed)
        if why:
            parts.append("%s — %s." % (head, why))
        else:
            parts.append(head + ".")
        if facts["net_gain"] > 0:
            parts.append("You are a %s up for nothing." % facts["captured"] if facts["captured"]
                         else "You come out of it a pawn up.")
        parts.append(_capitalize(state) + ".")

    elif cls == "excellent":
        parts.append(pick([
            "%s is practically the best move — %s was the engine's pick but there is nothing in it."
            % (san, facts["best_san"] or "its first choice"),
            "%s is excellent. Almost any other move would have been a step down." % san,
            "%s is right up there with the best — no real loss." % san,
        ], seed))
        if facts["net_gain"] > 0 and facts["captured"]:
            parts.append("It wins a %s." % facts["captured"])
        parts.append(_capitalize(state) + ".")

    elif cls == "good":
        parts.append(pick([
            "%s is a good move, though %s was a touch more accurate." % (san, facts["best_san"] or "the engine's pick"),
            "%s is fine. It keeps your position together without being the sharpest choice." % san,
            "%s is solid. The engine's %s was slightly better." % (san, facts["best_san"] or "alternative"),
        ], seed))
        if facts["best_why"]:
            parts.append("The difference: %s." % facts["best_why"])
        parts.append(_capitalize(state) + ".")

    elif cls == "great":
        ep_second = entry.get("epSecond", 0.0)
        ep_after = entry.get("epAfter", 0.5)
        if ep_second < 0.45 <= ep_after:
            parts.append(pick([
                "%s was the only move that holds it together — everything else hands the advantage over."
                % san,
                "%s is the one move that works here. Any alternative gives the game away." % san,
            ], seed))
        else:
            parts.append(pick([
                "%s was the move that mattered — the alternatives are clearly weaker." % san,
                "%s is the critical move here; nothing else keeps your position on the rails." % san,
            ], seed))
        parts.append(_capitalize(state) + " now.")

    elif cls == "brilliant":
        amount = "material"
        if facts["sac"] >= 8:
            amount = "your queen"
        elif facts["sac"] >= 4.5:
            amount = "a rook"
        elif facts["sac"] >= 2.5:
            amount = "a piece"
        elif facts["sac"] >= 1.5:
            amount = "the exchange"
        else:
            amount = "a pawn"
        parts.append(pick([
            "%s!! You give up %s and it is completely sound — the engine agrees it is the best move."
            % (san, amount),
            "%s is brilliant. Sacrificing %s here is the strongest move on the board." % (san, amount),
        ], seed))
        parts.append(_capitalize(state) + ".")

    elif cls == "miss":
        best_why = facts["best_why"] or "it was the winning move"
        parts.append(pick([
            "%s was there — %s — and %s lets the chance go." % (
                facts["best_san"] or "The winning move", best_why, san),
            "You had %s (%s) and played %s instead." % (
                facts["best_san"] or "a winner", best_why, san),
        ], seed))
        if consequence:
            parts.append(consequence)
        swing = _swing(entry)
        parts.append(swing if swing else _capitalize(state) + " now.")

    elif cls == "inaccuracy":
        ep_before = entry.get("epBefore", 0.5)
        if ep_before >= 0.55:
            parts.append(pick([
                "%s is an inaccuracy — it lets some of your edge slip." % san,
                "%s gives back part of your advantage." % san,
            ], seed))
        elif ep_before <= 0.45:
            parts.append(pick([
                "%s is an inaccuracy — it makes a hard position harder to hold." % san,
                "%s is the wrong idea in a position where you needed to be precise." % san,
            ], seed))
        else:
            parts.append(pick([
                "%s is slightly off. You had better." % san,
                "%s loosens your position a little." % san,
            ], seed))
        if consequence:
            parts.append(consequence)
        if best_line:
            parts.append(best_line)
        parts.append(_capitalize(state) + ".")

    elif cls == "mistake":
        # Lead with the concrete refutation when there is one: "cxd4 is a
        # mistake - after Nxe4 you lose your pawn" beats a generic label plus
        # the same sentence repeated underneath.
        if consequence:
            parts.append(pick([
                "%s is a mistake \u2014 %s." % (san, _clause(consequence)),
                "%s goes wrong here: %s." % (san, _clause(consequence)),
                "%s is where it slips \u2014 %s." % (san, _clause(consequence)),
            ], seed))
        else:
            parts.append(pick([
                "%s is a mistake." % san,
                "%s is where it starts to go wrong." % san,
                "%s hands the initiative over." % san,
            ], seed))
        if best_line:
            parts.append(best_line)
        swing = _swing(entry)
        parts.append(swing if swing else _capitalize(state) + ".")

    else:  # blunder
        if consequence:
            parts.append(pick([
                "%s is a blunder — %s." % (san, _clause(consequence)),
                "%s is the move that decides it: %s." % (san, _clause(consequence)),
                "%s loses the game on the spot — %s." % (san, _clause(consequence)),
            ], seed))
        else:
            parts.append(pick([
                "%s is a blunder." % san,
                "%s is a blunder — this is the move that decides the game." % san,
                "%s loses the game on the spot." % san,
            ], seed))
        if best_line:
            parts.append(best_line)
        swing = _swing(entry)
        parts.append(swing if swing else _capitalize(state) + ".")

    text = " ".join(p.strip() for p in parts if p and p.strip())
    text = text.replace("  ", " ").replace(" .", ".")
    # The engine's continuation. A book move has none: theory is not an engine
    # pick, so there is no "best move" to show (and never an arrow to one).
    line = [] if cls == "book" else narrate_line(before, pv or [], limit=6)
    return {"title": TITLES.get(cls, cls.title()), "text": text,
            "detail": _detail(entry, facts, opening_name),
            "notes": {"played": describe_move(before, move), "line": line}}


def _detail(entry, facts, opening_name):
    bits = []
    line = entry.get("pvSan") or []
    if entry.get("class") == "book":
        # Theory has no "engine's move": report the book instead.
        cont = entry.get("bookMoves") or []
        if cont:
            bits.append("Book moves here: " + ", ".join(cont) + ".")
        if opening_name:
            bits.append("Opening: %s." % opening_name)
        bits.append("Evaluation: %s -> %s (you)." % (
            _num(entry.get("cpBefore", 0), entry.get("mateBefore")),
            _num(entry.get("cpAfter", 0), entry.get("mateAfter"))))
        return "  ".join(bits)
    if line:
        bits.append("Engine's line: " + " ".join(line))
    if entry.get("bestSan") and entry["bestSan"] != entry["san"]:
        bits.append("You played %s. Engine's move: %s." % (entry["san"], entry["bestSan"]))
    if facts["sac"]:
        bits.append("Material given up: %.0f." % facts["sac"])
    if entry.get("book") and opening_name:
        bits.append("Opening: %s." % opening_name)
    bits.append("Evaluation: %s -> %s (you)." % (_num(entry.get("cpBefore", 0), entry.get("mateBefore")),
                                                _num(entry.get("cpAfter", 0), entry.get("mateAfter"))))
    bits.append("Expected points lost: %.3f." % entry.get("delta", 0))
    return "  ".join(bits)


def _num(cp, mate):
    if mate is not None:
        return "M%d" % mate if mate > 0 else "-M%d" % abs(mate)
    value = cp / 100.0
    return "%+.2f" % value if abs(value) < 10 else "%+.1f" % value
