"""Probe the classifier on known games: a real sacrificial brilliancy and a
plain queen trade that must NOT produce one.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "app"))

import analyze  # noqa: E402

OPERA = """[Event "Paris"]
[Site "Paris FRA"]
[Date "1858.??.??"]
[White "Morphy, Paul"]
[Black "Duke Karl / Count Isouard"]
[Result "1-0"]

1.e4 e5 2.Nf3 d6 3.d4 Bg4 4.dxe5 Bxf3 5.Qxf3 dxe5 6.Bc4 Nf6 7.Qb3 Qe7
8.Nc3 c6 9.Bg5 b5 10.Nxb5 cxb5 11.Bxb5+ Nbd7 12.O-O-O Rd8 13.Rxd7 Rxd7
14.Rd1 Qe6 15.Bxd7+ Nxd7 16.Qb8+ Nxb8 17.Rd8# 1-0
"""

TRADE = """[Event "Test"]
[Site "Test"]
[Date "2024.01.01"]
[White "A"]
[Black "B"]
[Result "*"]

1.e4 e5 2.Qh5 Nc6 3.Qxe5+ Qe7 4.Qxe7+ Bxe7 *
"""

depth = int(sys.argv[2]) if len(sys.argv) > 2 else 14

for name, pgn in (("OPERA (should show brilliants)", OPERA), ("QUEEN TRADE (must show none)", TRADE)):
    print("\n" + "=" * 70)
    print(name)
    print("=" * 70)
    report = analyze.review_game(pgn, depth=depth)
    print("accuracy:", report["accuracy"], "acpl:", report["acpl"])
    print("counts:", {k: v for k, v in report["counts"]["white"].items() if v},
          "/", {k: v for k, v in report["counts"]["black"].items() if v})
    for m in report["moves"]:
        flag = " <<<" if m["class"] in ("brilliant", "great", "miss", "blunder") else ""
        print("  %2d%s %-8s %-10s delta=%.3f sac=%.0f%s" % (
            m["num"], "." if m["color"] == "white" else "...", m["san"], m["class"],
            m["delta"], m["sacrifice"], flag))
        if flag:
            print("        ", m["coach"]["text"][:220])
