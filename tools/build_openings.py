"""Build the opening book from the lichess ECO tables.

Source: https://github.com/lichess-org/chess-openings (public domain, updated
continuously). a.tsv..e.tsv hold every named opening line; each prefix position
of a line records the continuation moves that theory allows.

Outputs:
  app/assets/data/openings.json   position -> [eco, name, [book moves]]
  openings-catalog.md             human-readable list of every line
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
APP = os.path.join(ROOT, "app")
sys.path.insert(0, APP)

import chess  # noqa: E402
import openings  # noqa: E402

data_dir = os.path.join(APP, "assets", "data")
table = openings.build_from_tsvs(data_dir)

out = os.path.join(data_dir, "openings.json")
with open(out, "w", encoding="utf-8") as fh:
    json.dump(table, fh, separators=(",", ":"))

# ---------------------------------------------------------------- catalogue

lines = []
for letter in "abcde":
    path = os.path.join(data_dir, letter + ".tsv")
    if not os.path.exists(path):
        continue
    with open(path, "r", encoding="utf-8") as fh:
        next(fh, None)
        for row in fh:
            parts = row.rstrip("\n").split("\t")
            if len(parts) >= 3:
                lines.append((parts[0], parts[1], parts[2]))

lines.sort(key=lambda x: (x[0], x[1]))

with_moves = sum(1 for v in table.values() if v[2])
named = sum(1 for v in table.values() if v[1])

catalog = os.path.join(ROOT, "openings-catalog.md")
with open(catalog, "w", encoding="utf-8") as fh:
    fh.write("# Opening book\n\n")
    fh.write("Source: lichess-org/chess-openings (public domain ECO tables).\n\n")
    fh.write("- Named lines: **%d**\n" % len(lines))
    fh.write("- Positions in the book: **%d**\n" % len(table))
    fh.write("- Positions with continuation moves: **%d**\n" % with_moves)
    fh.write("- Positions carrying an opening name: **%d**\n\n" % named)
    current = None
    for eco, name, pgn in lines:
        letter = eco[0]
        if letter != current:
            current = letter
            fh.write("\n## %s\n\n" % letter)
            fh.write("| ECO | Opening | Line |\n|---|---|---|\n")
        fh.write("| %s | %s | %s |\n" % (eco, name.replace("|", "/"), pgn))

print("lines:", len(lines))
print("positions:", len(table), "with moves:", with_moves, "named:", named)
print("book    ->", out, os.path.getsize(out), "bytes")
print("catalog ->", catalog, os.path.getsize(catalog), "bytes")

# Sanity check a few common openings.
checks = {
    "1.e4 e5 2.Nf3 Nc6 3.Bb5": "Ruy Lopez",
    "1.d4 d5 2.c4": "Queen's Gambit",
    "1.e4 c5": "Sicilian",
}
for seq, expected in checks.items():
    board = chess.Board()
    ok = True
    for token in seq.replace(".", ". ").split():
        if token.endswith("."):
            continue
        try:
            board.push_san(token)
        except ValueError:
            ok = False
            break
    if not ok:
        print("check failed to parse:", seq)
        continue
    hit = openings.lookup(board)
    moves = openings.book_move_sans(board, 4)
    print("%-28s -> %s | book: %s" % (seq, hit[1] if hit else None, ", ".join(moves) or "-"))
