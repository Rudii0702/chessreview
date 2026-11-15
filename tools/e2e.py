"""End-to-end check against a running dev server."""
import json
import sys
import time
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:49614"
USER = sys.argv[2] if len(sys.argv) > 2 else "thibault"
DEPTH = int(sys.argv[3]) if len(sys.argv) > 3 else 12


def call(path, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(BASE + path, data=data,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        raw = r.read()
        ctype = r.headers.get("Content-Type")
        try:
            return json.loads(raw), ctype, r.status
        except ValueError:
            return raw, ctype, r.status


print("== settings ==")
res, _, _ = call("/api/settings", {"lichess": USER, "depth": DEPTH})
print("settings:", res["settings"], "engine:", res["engine"])

print("== sync ==")
res, _, _ = call("/api/sync", {"site": "lichess", "max": 20})
print("added:", res["added"], "fetched:", res["fetched"], "total cached:", len(res["games"]))

print("== game ==")
game_id = res["games"][0]["id"]
game, _, _ = call("/api/game?id=" + urllib.parse.quote(game_id))
print("id:", game_id)
print("white/black:", game["white"], game["black_elo"], "vs", game["black"], game["black_elo"],
      "| result", game["result"], "| user", game["user_color"])
print("moves:", len(game["moves"]), "startFen:", game["startFen"][:40])
print("first moves:", [m["san"] for m in game["moves"][:8]])

print("== analyze ==")
t0 = time.time()
job, _, _ = call("/api/analyze", {"id": game_id, "depth": DEPTH})
job_id = job["job"]
while True:
    j, _, _ = call("/api/job?id=" + job_id)
    if j["status"] == "running":
        print("  progress %s/%s" % (j["done"], j["total"]), end="\r")
        time.sleep(0.4)
        continue
    break
print()
if j["status"] != "done":
    raise SystemExit("analysis failed: " + str(j.get("error")))
report = j["report"]
print("done in %.1fs  engine=%s depth=%s" % (time.time() - t0, report["engine"]["name"],
                                             report["engine"]["depth"]))
print("accuracy:", report["accuracy"], "acpl:", report["acpl"])
print("opening:", report["opening"])
print("counts W:", {k: v for k, v in report["counts"]["white"].items() if v})
print("counts B:", {k: v for k, v in report["counts"]["black"].items() if v})
print("graph points:", len(report["graph"]), "moves:", len(report["moves"]))
print("class set:", sorted({m["class"] for m in report["moves"]}))
m = report["moves"][0]
print("move[0] keys ok:", all(k in m for k in
      ("fenBefore", "fenAfter", "uci", "san", "class", "bestSan", "coach", "accuracy")))
print("move[0] coach:", m["coach"]["text"][:120])

print("== reload from db ==")
again, _, _ = call("/api/game?id=" + urllib.parse.quote(game_id))
print("analysis cached:", bool(again.get("analysis")),
      "accuracy:", again.get("analysis", {}).get("accuracy"))

print("== static ==")
for path in ("/", "/css/app.css", "/js/app.js", "/assets/pieces/klt.svg",
             "/assets/data/openings.json"):
    try:
        raw, ctype, status = call(path)
        print("  %-32s %s %s %d bytes" % (path, status, ctype, len(raw if isinstance(raw, bytes) else str(raw))))
    except Exception as exc:  # noqa: BLE001
        print("  %-32s FAILED %s" % (path, exc))
