"""Summarise sweep.json: where our stored labels disagree with a deeper search.

Usage: py tools/sweep_report.py [--examples N]
"""
import collections
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ORDER = ["brilliant", "great", "best", "excellent", "good", "book",
         "inaccuracy", "mistake", "miss", "blunder"]


def main():
    examples = 12
    if "--examples" in sys.argv:
        examples = int(sys.argv[sys.argv.index("--examples") + 1])
    data = json.load(open(os.path.join(ROOT, "sweep.json"), encoding="utf-8"))

    total = same = 0
    confusion = collections.Counter()
    per_game = []
    for game in data:
        pairs = game["pairs"]
        agree = sum(1 for p in pairs if p["stored"] == p["fresh"])
        total += len(pairs)
        same += agree
        for p in pairs:
            if p["stored"] != p["fresh"]:
                confusion[(p["stored"], p["fresh"])] += 1
        per_game.append((game["id"], game.get("storedDepth"), len(pairs), agree,
                         100.0 * agree / max(1, len(pairs)),
                         game.get("storedAcc"), game.get("freshAcc")))

    print("games %d  moves %d  agreement %.1f%%" % (len(data), total, 100.0 * same / max(1, total)))
    print()
    print("%-40s %5s %5s %6s %8s %8s" % ("game", "depth", "moves", "agree", "acc", "refAcc"))
    for gid, depth, n, agree, pct, acc, racc in per_game:
        acc_s = "%.1f" % acc.get("black", 0) if isinstance(acc, dict) else "-"
        ref = "%.1f" % racc.get("black", 0) if isinstance(racc, dict) else "-"
        print("%-40s %5s %5d %5d %7.1f%% %8s %8s" % (gid[-12:], depth, n, agree, pct, acc_s, ref))
    print()
    print("disagreements (stored -> deeper):")
    for (a, b), n in confusion.most_common(15):
        print("  %-11s -> %-11s %3d" % (a, b, n))

    worst = []
    for game in data:
        for p in game["pairs"]:
            if p["stored"] != p["fresh"]:
                worst.append((abs((p["cpFresh"] or 0) - (p["cpStored"] or 0)), p, game["id"]))
    worst.sort(key=lambda item: item[0], reverse=True)
    print()
    print("largest eval disagreements:")
    for _, p, gid in worst[:examples]:
        print("  %s ply %-3s %-8s stored %-10s (cp %s)  deeper %-10s (cp %s)" % (
            gid[-8:], p["ply"], p["san"], p["stored"], p["cpStored"], p["fresh"], p["cpFresh"]))


if __name__ == "__main__":
    main()
