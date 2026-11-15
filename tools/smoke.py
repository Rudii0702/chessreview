"""Dev smoke test: sync + analyse one game, print the report."""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(os.path.dirname(HERE), "app")
sys.path.insert(0, APP)
os.environ.setdefault("CHESSREVIEW_HOME", os.path.join(os.path.dirname(HERE), "tmp", "home"))

import analyze  # noqa: E402
import openings  # noqa: E402
import sync  # noqa: E402

user = sys.argv[1] if len(sys.argv) > 1 else "thibault"
site = sys.argv[2] if len(sys.argv) > 2 else "lichess"
depth = int(sys.argv[3]) if len(sys.argv) > 3 else 10

t0 = time.time()
games = sync.fetch(site, user, max_games=5, progress=lambda m: print("  sync:", m))
print("fetched %d games in %.1fs" % (len(games), time.time() - t0))
if not games:
    raise SystemExit("no games")
g = games[0]
print("game:", g["white"], "vs", g["black"], g["result"], g["time_class"], g["played_at"])

t0 = time.time()
report = analyze.review_game(g["pgn"], depth=depth, progress=None)
print("analysed in %.1fs at depth %d using %s" % (time.time() - t0, depth, report["engine"]["name"]))
print("opening:", report["opening"])
print("accuracy:", report["accuracy"], "acpl:", report["acpl"])
print("counts white:", {k: v for k, v in report["counts"]["white"].items() if v})
print("counts black:", {k: v for k, v in report["counts"]["black"].items() if v})
print("graph points:", len(report["graph"]))
print("--- first 6 moves ---")
for m in report["moves"][:6]:
    print("%2d. %-6s %-12s loss=%4d  acc=%5.1f  best=%s" %
          (m["num"], m["san"], m["class"], m["loss"], m["accuracy"], m["bestSan"]))
    print("      coach:", m["coach"]["title"], "-", m["coach"]["text"][:160])
worst = sorted(report["moves"], key=lambda m: -m["loss"])[:2]
print("--- worst moves ---")
for m in worst:
    print("%2d. %-6s %-12s loss=%4d punish=%s" % (m["num"], m["san"], m["class"], m["loss"], m["punishSan"]))
    print("      coach:", m["coach"]["text"][:250])
    print("      detail:", m["coach"]["detail"][:160])
with open(os.path.join(os.path.dirname(HERE), "tmp", "smoke_out.json"), "w", encoding="utf-8") as fh:
    json.dump(report, fh, indent=1)
print("total %.1fs" % (time.time() - t0))
