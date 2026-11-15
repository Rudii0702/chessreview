"""Diagnostics: analyse stored games and report label mix + sample coach text.

Usage: py tools/report.py [limit] [depth] [--games id1,id2]
Reads the DB from CHESSREVIEW_HOME (defaults to the real app data dir).
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(os.path.dirname(HERE), "app")
sys.path.insert(0, APP)

import analyze  # noqa: E402
import store  # noqa: E402

limit = int(sys.argv[1]) if len(sys.argv) > 1 else 3
depth = int(sys.argv[2]) if len(sys.argv) > 2 else 12
only = None
if "--games" in sys.argv:
    only = sys.argv[sys.argv.index("--games") + 1].split(",")

store.init()
games = store.list_games(limit=200)
if only:
    games = [g for g in games if g["id"] in only]
games = games[:limit]
if not games:
    raise SystemExit("no games in %s" % store.db_path())

print("db:", store.db_path(), "| analysing %d games at depth %d" % (len(games), depth))

agg = {c: 0 for c in analyze.CLASS_ORDER}
total_moves = 0
samples = {}
t0 = time.time()

for g in games:
    full = store.get_game(g["id"])
    started = time.time()
    try:
        report = analyze.review_game(full["pgn"], depth=depth)
    except Exception as exc:  # noqa: BLE001
        print("  FAIL %s: %s" % (g["id"], exc))
        continue
    store.save_analysis(g["id"], report, depth)
    counts = {"white": report["counts"]["white"], "black": report["counts"]["black"]}
    flat = {}
    for side in ("white", "black"):
        for k, v in counts[side].items():
            flat[k] = flat.get(k, 0) + v
            agg[k] = agg.get(k, 0) + v
    total_moves += len(report["moves"])
    print("\n%s  %s vs %s  (%s, %s)  %.1fs" % (
        g["id"], report["headers"]["white"], report["headers"]["black"],
        report["headers"]["result"], g["time_clear"] if "time_clear" in g else g["time_class"],
        time.time() - started))
    print("  acc %s/%s  acpl %s/%s  opening: %s" % (
        report["accuracy"]["white"], report["accuracy"]["black"],
        report["acpl"]["white"], report["acpl"]["black"],
        report["opening"]["name"] or "-"))
    print("  labels:", {k: v for k, v in sorted(flat.items(), key=lambda kv: -kv[1]) if v})
    for m in report["moves"]:
        samples.setdefault(m["class"], []).append((g["id"], m))

elapsed = time.time() - t0
print("\n=== aggregate over %d games, %d moves, %.0fs ===" % (len(games), total_moves, elapsed))
for c in analyze.CLASS_ORDER:
    n = agg.get(c, 0)
    print("  %-11s %4d  (%5.1f%% of moves, %.2f per game)" % (
        c, n, 100.0 * n / max(1, total_moves), n / max(1, len(games))))

print("\n=== sample explanations ===")
for cls in ("brilliant", "great", "miss", "blunder", "mistake", "inaccuracy"):
    for gid, m in samples.get(cls, [])[:3]:
        print("\n[%s] %d%s %s  (loss %.3f EP, sac %.0f)" % (
            cls, m["num"], "." if m["color"] == "white" else "...", m["san"],
            m["delta"], m["sacrifice"]))
        print("   ", m["coach"]["text"])
        print("   detail:", m["coach"]["detail"][:150])

print("\n=== sample good moves ===")
for cls in ("best", "excellent", "good", "book"):
    for gid, m in samples.get(cls, [])[:2]:
        print("\n[%s] %d%s %s" % (cls, m["num"], "." if m["color"] == "white" else "...", m["san"]))
        print("   ", m["coach"]["text"])
