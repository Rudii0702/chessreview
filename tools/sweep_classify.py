"""Compare stored move classifications against a fresh, deeper engine run.

The point is calibration: a deeper search is a decent stand-in for "what really
happened", so systematic disagreements point at threshold bugs rather than taste.

Usage:  py tools/sweep_classify.py [depth]
Writes sweep.json next to the project root.
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))

import analyze  # noqa: E402
import store  # noqa: E402


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    depth = int(args[0]) if args and args[0].isdigit() else 24
    dest = os.path.join(ROOT, "sweep.json")
    if "--out" in sys.argv:
        dest = os.path.join(ROOT, sys.argv[sys.argv.index("--out") + 1])
    ids = sys.argv[sys.argv.index("--ids") + 1].split(",") if "--ids" in sys.argv else None
    store.init()
    conn = store.connect()
    rows = conn.execute("SELECT game_id, payload FROM analyses").fetchall()
    if "--visible" in sys.argv:
        # Skip reviews written by older classifier versions: the app hides them,
        # so measuring them says nothing about what the user actually sees.
        rows = [r for r in rows
                if json.loads(r["payload"]).get("version", 0) >= analyze.ANALYZER_VERSION]
    if ids:
        rows = [r for r in rows if any(i in r["game_id"] for i in ids)]
    out = []
    for row in rows:
        game = store.get_game(row["game_id"])
        if not game or not game.get("pgn"):
            continue
        stored = json.loads(row["payload"])
        fresh = analyze.review_game(game["pgn"], depth=depth)
        pairs = []
        for a, b in zip(stored.get("moves", []), fresh.get("moves", [])):
            pairs.append({
                "ply": a["ply"],
                "san": a["san"],
                "stored": a["class"],
                "fresh": b["class"],
                "cpStored": a.get("cpLoss"),
                "cpFresh": b.get("cpLoss"),
            })
        out.append({
            "id": row["game_id"],
            "storedDepth": stored.get("engine", {}).get("depth"),
            "storedAcc": stored.get("accuracy"),
            "freshAcc": fresh.get("accuracy"),
            "pairs": pairs,
        })
        # Write after every game: these runs take minutes each and losing the
        # lot to a late error is not worth the risk.
        with open(dest, "w", encoding="utf-8") as fh:
            json.dump(out, fh)
        print("analysed", row["game_id"], "at depth", depth, flush=True)

    with open(dest, "w", encoding="utf-8") as fh:
        json.dump(out, fh)
    total = sum(len(g["pairs"]) for g in out)
    same = sum(1 for g in out for p in g["pairs"] if p["stored"] == p["fresh"])
    print("games", len(out), "moves", total, "agreement %.1f%%" % (100.0 * same / max(1, total)))
    sys.stdout.flush()


if __name__ == "__main__":
    main()
