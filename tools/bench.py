"""Timing probe: find the cheapest thread/depth combination that is still deep.

Usage: py tools/bench.py [game_id]
"""
import io
import sys
import time

import chess
import chess.engine
import chess.pgn

sys.path.insert(0, "app")
import analyze  # noqa: E402
import store  # noqa: E402

store.init()
gid = sys.argv[1] if len(sys.argv) > 1 else store.list_games(limit=1)[0]["id"]
game = store.get_game(gid)

parsed = chess.pgn.read_game(io.StringIO(game["pgn"]))
board = parsed.board()
positions = [board.copy()]
for mv in parsed.mainline_moves():
    board.push(mv)
    positions.append(board.copy())

sample = positions[12:12 + 8]
path = analyze.find_engine()


def run(threads, depth, multipv, n):
    eng = chess.engine.SimpleEngine.popen_uci(path)
    eng.configure({"Threads": threads, "Hash": 256})
    t0 = time.time()
    for pos in sample[:n]:
        eng.analyse(pos, chess.engine.Limit(depth=depth), multipv=multipv)
    dt = (time.time() - t0) / n
    eng.quit()
    return dt


print("engine:", path)
print("%-8s %-6s %-4s %s" % ("threads", "depth", "pv", "sec/position"))
for threads in (1, 2, 4, 8, 16):
    print("%-8d %-6d %-4d %.3f" % (threads, 18, 1, run(threads, 18, 1, 6)))

for threads in (1, 4, 8):
    print("%-8d %-6d %-4d %.3f" % (threads, 20, 2, run(threads, 20, 2, 3)))
    print("%-8d %-6d %-4d %.3f" % (threads, 22, 2, run(threads, 22, 2, 2)))
