"""Refresh coach prose on saved reviews without touching the engine.

Every sentence the coach writes is derived from facts already stored in the
review (FENs, move squares, the engine's pick, the refutation, the loss), so a
wording improvement can be applied retroactively: no re-analysis, no waiting.

The first time a sentence is rewritten, its previous wording is kept in
prose_backup.json, so `--restore` puts the saved reviews back exactly as they
were before the rewrite.

Usage:
    py tools/refresh_prose.py            # rewrite, keeping a backup
    py tools/refresh_prose.py --dry      # report only
    py tools/refresh_prose.py --restore  # put the backed-up wording back
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))

import chess  # noqa: E402
import coach  # noqa: E402
import store  # noqa: E402

BACKUP = os.path.join(ROOT, "prose_backup.json")


def load_backup():
    try:
        with open(BACKUP, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def save_backup(data):
    with open(BACKUP, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1, ensure_ascii=False)


def refresh(report, backup, game_id):
    """Re-run the coach over one stored report. Returns how many texts changed."""
    opening = (report.get("opening") or {}).get("name") or ""
    saved = backup.setdefault(game_id, {})
    changed = 0
    for entry in report.get("moves") or []:
        stored = (entry.get("coach") or {}).get("text") or ""
        try:
            before = chess.Board(entry["fenBefore"])
            after = chess.Board(entry["fenAfter"])
            move = chess.Move.from_uci(entry["uci"])
            best = chess.Move.from_uci(entry["bestUci"]) if entry.get("bestUci") else None
            punish = None
            if entry.get("punishSan"):
                try:
                    punish = after.parse_san(entry["punishSan"])
                except ValueError:
                    punish = None
        except (KeyError, ValueError):
            continue
        fresh = coach.explain(entry, before, after, move, best, punish, opening,
                              pv=None)
        text = fresh.get("text") or ""
        if text and text != stored:
            # Keep the earliest wording we ever saw: repeated runs never
            # overwrite the original with an intermediate version.
            saved.setdefault(str(entry.get("ply")), stored)
            entry.setdefault("coach", {})["text"] = text
            changed += 1
    return changed


def restore(backup):
    """Put the backed-up wording back on every review that has one."""
    store.init()
    conn = store.connect()
    rows = conn.execute("SELECT game_id, depth, payload FROM analyses").fetchall()
    put_back = 0
    for row in rows:
        texts = backup.get(row["game_id"])
        if not texts:
            continue
        report = json.loads(row["payload"])
        touched = 0
        for entry in report.get("moves") or []:
            old = texts.get(str(entry.get("ply")))
            if old is None:
                continue
            coach_obj = entry.setdefault("coach", {})
            if coach_obj.get("text") != old:
                coach_obj["text"] = old
                touched += 1
        if touched:
            store.save_analysis(row["game_id"], report, row["depth"])
            put_back += touched
            print("%s: %d texts restored" % (row["game_id"][-12:], touched))
    print("total texts restored:", put_back, "from", BACKUP)


def main():
    store.init()
    backup = load_backup()
    if "--restore" in sys.argv:
        restore(backup)
        return

    dry = "--dry" in sys.argv
    conn = store.connect()
    rows = conn.execute("SELECT game_id, depth, payload FROM analyses").fetchall()
    total = 0
    for row in rows:
        report = json.loads(row["payload"])
        changed = refresh(report, backup, row["game_id"])
        total += changed
        print("%s: %d/%d texts rewritten" % (row["game_id"][-12:], changed,
                                             len(report.get("moves") or [])))
        if changed and not dry:
            store.save_analysis(row["game_id"], report, row["depth"])
    if not dry and total:
        save_backup(backup)
    print("total texts rewritten:", total, "(dry run)" if dry else "")
    if not dry:
        print("backup of previous wording:", BACKUP)


if __name__ == "__main__":
    main()
