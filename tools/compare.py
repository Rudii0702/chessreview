"""Compare this tool's verdicts against a stronger reference (and chess.com, if given).

The reference pass runs the same classifier at a much higher depth, which is the
closest thing to a ground truth available offline. Chess.com's own review data
sits behind a signed-in session (their API returns 401), so their numbers are
passed in by hand when known:

    py tools/compare.py <game_id> --cc-white 87.3 --cc-black 64.1

Usage:
    py tools/compare.py [game_id] [--mine 16] [--ref 20] [--cc-white N --cc-black N]
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "app"))

import analyze  # noqa: E402
import store  # noqa: E402


def arg(flag, default=None):
    if flag in sys.argv:
        return sys.argv[sys.argv.index(flag) + 1]
    return default


game_id = arg("--game") or next((a for a in sys.argv[1:] if not a.startswith("-")), None)
mine_depth = int(arg("--mine", 16))
ref_depth = int(arg("--ref", 20))
cc_white = arg("--cc-white")
cc_black = arg("--cc-black")

store.init()
if game_id:
    game = store.get_game(game_id)
else:
    rows = store.list_games(limit=1)
    game = store.get_game(rows[0]["id"]) if rows else None
if not game:
    raise SystemExit("no game found")

print("game:", game["id"], "|", game["white"], "vs", game["black"], "|", game["result"])
print("analysing at depth %d (mine) and %d (reference)..." % (mine_depth, ref_depth))

mine = analyze.review_game(game["pgn"], depth=mine_depth)
ref = analyze.review_game(game["pgn"], depth=ref_depth, verify=False)

print("\naccuracy   mine: W %.1f / B %.1f    reference: W %.1f / B %.1f" % (
    mine["accuracy"]["white"], mine["accuracy"]["black"],
    ref["accuracy"]["white"], ref["accuracy"]["black"]))
if cc_white and cc_black:
    print("           chess.com says: W %s / B %s" % (cc_white, cc_black))
    print("           difference:    W %+.1f / B %+.1f" % (
        mine["accuracy"]["white"] - float(cc_white),
        mine["accuracy"]["black"] - float(cc_black)))

print("acpl       mine: W %d / B %d" % (mine["acpl"]["white"], mine["acpl"]["black"]))
print("labels     mine:", {k: v for k, v in mine["counts"]["white"].items() if v},
      "/", {k: v for k, v in mine["counts"]["black"].items() if v})
print("           ref :", {k: v for k, v in ref["counts"]["white"].items() if v},
      "/", {k: v for k, v in ref["counts"]["black"].items() if v})

pairs = list(zip(mine["moves"], ref["moves"]))
agree = sum(1 for a, b in pairs if a["class"] == b["class"])
print("\nper-move agreement: %d/%d (%.1f%%)" % (agree, len(pairs), 100.0 * agree / max(1, len(pairs))))

mismatches = [(a, b) for a, b in pairs if a["class"] != b["class"]]
if mismatches:
    print("\ndisagreements (mine vs deeper reference):")
    for a, b in mismatches:
        print("  %2d%s %-8s mine=%-10s ref=%-10s  (my delta %.3f, ref delta %.3f)" % (
            a["num"], "." if a["color"] == "white" else "...", a["san"],
            a["class"], b["class"], a["delta"], b["delta"]))
