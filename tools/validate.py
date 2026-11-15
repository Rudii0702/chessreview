"""Is the calibration real, or engine noise? And is the book honest?

Part 1: analyse each game with the shipped pipeline (depth 18 + adaptive verify)
and again at a much higher depth (reference). Compare per-move labels. If the
Best/Inaccuracy counts and the labels themselves survive a 4-ply deeper search,
the calibration is stable; if they swing wildly, they were noise.

Part 2: audit every book move in those games - class must never be "best", and
no coach text may mention a best move.

Usage: py tools/validate.py [games] [depth] [ref_depth]
"""
import sys

sys.path.insert(0, "app")
import analyze  # noqa: E402
import store  # noqa: E402

n_games = int(sys.argv[1]) if len(sys.argv) > 1 else 3
depth = int(sys.argv[2]) if len(sys.argv) > 2 else 18
ref_depth = int(sys.argv[3]) if len(sys.argv) > 3 else 22

store.init()
games = store.list_games(limit=200)[:n_games]

BANDS = (0.02, 0.05, 0.10, 0.20)

tot = {"moves": 0, "agree": 0, "book": 0, "book_best": 0, "book_text_bad": 0,
       "best_mine": 0, "best_ref": 0, "inacc_mine": 0, "inacc_ref": 0,
       "mistake_blunder_mine": 0, "mistake_blunder_ref": 0, "fragile": 0,
       "worst_share": 0.0}

print("reference: %d games | shipped depth %d vs reference depth %d" % (n_games, depth, ref_depth))
print("=" * 78)

for g in games:
    full = store.get_game(g["id"])
    label = "%s vs %s" % (g["white"], g["black"])

    mine = analyze.review_game(full["pgn"], depth=depth)
    ref = analyze.review_game(full["pgn"], depth=ref_depth)

    agree = 0
    flips = []
    for a, b in zip(mine["moves"], ref["moves"]):
        if a["class"] == b["class"]:
            agree += 1
        else:
            flips.append((a, b))

    n = len(mine["moves"])
    tot["moves"] += n
    tot["agree"] += agree

    def count(report, cls):
        return sum(report["counts"][s].get(cls, 0) for s in ("white", "black"))

    best_m, best_r = count(mine, "best"), count(ref, "best")
    ina_m, ina_r = count(mine, "inaccuracy"), count(ref, "inaccuracy")
    ser_m = count(mine, "mistake") + count(mine, "blunder")
    ser_r = count(ref, "mistake") + count(ref, "blunder")
    tot["best_mine"] += best_m
    tot["best_ref"] += best_r
    tot["inacc_mine"] += ina_m
    tot["inacc_ref"] += ina_r
    tot["mistake_blunder_mine"] += ser_m
    tot["mistake_blunder_ref"] += ser_r

    fragile = sum(1 for m in mine["moves"]
                  if min(abs(m["delta"] - b) for b in BANDS) <= 0.01)
    tot["fragile"] += fragile

    print("\n%s  (%d moves)" % (label, n))
    print("  agreement: %d/%d (%.1f%%)" % (agree, n, 100.0 * agree / max(1, n)))
    print("  best       mine %2d  reference %2d   diff %+d" % (best_m, best_r, best_m - best_r))
    print("  inaccuracy mine %2d  reference %2d   diff %+d" % (ina_m, ina_r, ina_m - ina_r))
    print("  mistake+blunder mine %2d  reference %2d   diff %+d" % (ser_m, ser_r, ser_m - ser_r))
    print("  near a band edge: %d of %d moves (%.0f%%)" % (
        fragile, n, 100.0 * fragile / max(1, n)))

    if flips:
        print("  flips:")
        for a, b in flips[:10]:
            print("    %2d%s %-7s %-10s -> %-10s (delta %.3f vs %.3f)" % (
                a["num"], "." if a["color"] == "white" else "...", a["san"],
                a["class"], b["class"], a["delta"], b["delta"]))

    # ---------------------------------------------------------- book audit
    books = [m for m in mine["moves"] if m.get("book")]
    tot["book"] += len(books)
    for m in books:
        text = (m["coach"]["text"] + " " + m["coach"]["detail"]).lower()
        if m["class"] == "best":
            tot["book_best"] += 1
            print("    !! book move labelled best:", m["san"])
        if "best move" in text or "engine's move" in text:
            tot["book_text_bad"] += 1
            print("    !! book move text mentions a best move:", m["san"], "|", m["coach"]["text"][:90])
    titles = sorted({m["class"] for m in books})
    print("  book moves: %d  classes seen: %s" % (len(books), ", ".join(titles) or "-"))

print("\n" + "=" * 78)
print("AGGREGATE over %d games, %d moves" % (n_games, tot["moves"]))
print("  label agreement with depth %d: %.1f%%" % (
    ref_depth, 100.0 * tot["agree"] / max(1, tot["moves"])))
print("  best        shipped %3d (%.1f%%)   reference %3d (%.1f%%)   diff %+d" % (
    tot["best_mine"], 100.0 * tot["best_mine"] / max(1, tot["moves"]),
    tot["best_ref"], 100.0 * tot["best_ref"] / max(1, tot["moves"]),
    tot["best_mine"] - tot["best_ref"]))
print("  inaccuracy  shipped %3d (%.1f%%)   reference %3d (%.1f%%)   diff %+d" % (
    tot["inacc_mine"], 100.0 * tot["inacc_mine"] / max(1, tot["moves"]),
    tot["inacc_ref"], 100.0 * tot["inacc_ref"] / max(1, tot["moves"]),
    tot["inacc_mine"] - tot["inacc_ref"]))
print("  mistakes+blunders shipped %3d   reference %3d   diff %+d" % (
    tot["mistake_blunder_mine"], tot["mistake_blunder_ref"],
    tot["mistake_blunder_mine"] - tot["mistake_blunder_ref"]))
print("  moves within 0.01 of a band edge: %d (%.1f%%)" % (
    tot["fragile"], 100.0 * tot["fragile"] / max(1, tot["moves"])))

print("\nBOOK AUDIT")
print("  book moves found: %d" % tot["book"])
print("  labelled best: %d" % tot["book_best"])
print("  text mentioning a best move: %d" % tot["book_text_bad"])
print("  verdict:", "PASS" if tot["book_best"] == 0 and tot["book_text_bad"] == 0 else "FAIL")
