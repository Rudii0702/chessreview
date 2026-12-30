"""Checks for the browser-side helpers and the page wiring.

Run from the project root:

    py tools/test_ui.py

Uses bun to run the pure progress and review-summary helpers, and to parse
every browser script. Also checks that every id app.js reaches for exists in
index.html and that no id appears twice.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

RUNNER = r"""
const fs = require('fs');
const root = process.argv[2];
globalThis.window = {};
for (const file of ['progress.js', 'reviewtools.js']) {
  new Function(fs.readFileSync(root + '/app/assets/js/' + file, 'utf8'))();
}
const P = window.ChessProgress;
const T = window.ChessReviewTools;
function eq(got, want, name) {
  if (got !== want) {
    console.error('FAIL ' + name + ': ' + JSON.stringify(got) + ' != ' + JSON.stringify(want));
    process.exit(1);
  }
}
eq(P.formatTimeLeft(0.4), 'finishing\u2026', 'finishing');
eq(P.formatTimeLeft(5), 'less than 10s left', 'under10');
eq(P.formatTimeLeft(42), 'about 40s left', '42s');
eq(P.formatTimeLeft(75), 'about 1 min left', '75s');
eq(P.formatTimeLeft(3700), 'about 1h left', 'hour');
eq(P.formatTimeLeft(NaN), '', 'nan');
eq(P.progressLabel({done: 7, total: 300, note: ''}, 'about 10s left'),
   'Analyzing position 7 of 300 \u00b7 about 10s left', 'label');
eq(P.progressLabel({done: 0, total: 0, note: ''}, ''), 'Starting engine\u2026', 'start');
eq(P.progressLabel({done: 300, total: 300, note: ''}, ''),
   'Analyzing position 300 of 300 \u00b7 finishing\u2026', 'finishing label');
eq(P.progressLabel({done: 5, total: 300, note: ''}, ''),
   'Analyzing position 5 of 300 \u00b7 estimating time\u2026', 'estimating');
eq(P.progressLabel({done: 0, total: 0, note: 'Preparing Stockfish\u2026'}, ''), 'Preparing Stockfish\u2026', 'note');
eq(P.estimateTimeLeft([{t: 0, done: 0}, {t: 2000, done: 2}], 10, 2000), 'less than 10s left', 'eta8');
eq(P.estimateTimeLeft([{t: 0, done: 0}, {t: 500, done: 1}], 10, 500), '', 'eta early');
eq(P.estimateTimeLeft([{t: 0, done: 0}, {t: 10000, done: 10}, {t: 20000, done: 12}], 100, 20000),
   'about 7 min left', 'recent window');
eq(P.estimateTimeLeft([{t: 0, done: 0}, {t: 3000, done: 2}, {t: 20000, done: 2}], 4, 20000),
   'about 20s left', 'slow window fallback');
eq(P.estimateTimeLeft([{t: 0, done: 0}, {t: 2000, done: 10}], 10, 2000), 'finishing\u2026', 'done');

const moves = [
  {ply: 1, num: 1, color: 'white', san: 'e4', class: 'book', accuracy: 100, cpLoss: 0, delta: 0,
   fenBefore: 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1'},
  {ply: 2, num: 1, color: 'black', san: 'e5', class: 'good', accuracy: 96, cpLoss: 10, delta: 0.01,
   fenBefore: 'rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq e3 0 1'},
  {ply: 21, num: 11, color: 'white', san: 'Qh5', class: 'blunder', accuracy: 20, cpLoss: 450, delta: 0.42,
   fenBefore: 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1'},
  {ply: 22, num: 11, color: 'black', san: 'Nf6', class: 'great', accuracy: 99, cpLoss: 0, delta: 0,
   fenBefore: 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR b KQkq - 0 1'},
  {ply: 70, num: 35, color: 'white', san: 'Kf2', class: 'mistake', accuracy: 55, cpLoss: 120, delta: 0.15,
   fenBefore: '8/8/8/8/8/8/4K3/4k3 w - - 0 35'},
  {ply: 71, num: 35, color: 'black', san: 'Ke7', class: 'good', accuracy: 97, cpLoss: 5, delta: 0,
   fenBefore: '8/8/8/8/8/8/4K3/4k3 b - - 0 35'},
];
const s = T.summarize({moves});
eq(s.phases.map((p) => p.name).join(','), 'Opening,Middlegame,Endgame', 'phases');
eq(s.phases[0].white, 100, 'opening white');
eq(s.phases[0].black, 96, 'opening black');
eq(s.phases[1].white, 20, 'middlegame white');
eq(s.phases[1].black, 99, 'middlegame black');
eq(s.phases[2].white, 55, 'endgame white');
eq(s.phases[2].black, 97, 'endgame black');
eq(T.harmonic([20, 55]), 29.3, 'harmonic');
eq(T.harmonic([]), null, 'harmonic empty');
eq(s.moments.length, 3, 'moments count');
eq(s.moments.map((m) => m.ply).join(','), '21,22,70', 'moments order');
eq(s.moments[0].class, 'blunder', 'first moment');
eq(s.moments[2].class, 'mistake', 'last moment');
eq(T.summarize(null).moments.length, 0, 'empty report');

function has(hay, needle, name) {
  if (hay.indexOf(needle) < 0) {
    console.error('FAIL ' + name + ': ' + hay);
    process.exit(1);
  }
}
const fullReport = {
  headers: {white: 'Alice', black: 'Bob', whiteElo: '1500', blackElo: '1400'},
  accuracy: {white: 77.0, black: 66.0},
  counts: {white: {blunder: 1, miss: 0, mistake: 1}, black: {blunder: 1}},
  opening: {name: 'Sicilian Defense: Najdorf'},
  moves: moves,
};
const st = T.story(fullReport, {you: 'white'});
has(st, 'Sicilian Defense: Najdorf', 'story opening');
has(st, '77.0% accuracy', 'story accuracy');
has(st, '11. Qh5', 'story turning point');
has(st, 'blunder', 'story blunder');
has(st, 'middlegame was weakest', 'story weak phase');
has(st, 'Next: practise 2 slips in Practice mistakes.', 'story next');
const stB = T.story(fullReport, {you: 'black'});
has(stB, 'best moment was 11... Nf6 (great)', 'story black best');
has(stB, 'practise your Sicilian Defense opening', 'story black next');
eq(T.story(null, {you: 'white'}), '', 'story empty');
const clockMoves = [
  {san: 'e4', clock: 300}, {san: 'e5', clock: 290}, {san: 'Qh5', clock: 12},
  {san: 'Nf6', clock: 20}, {san: 'Kf2', clock: 5}, {san: 'Ke7', clock: null},
];
const tcW = T.timeCheck({moves}, clockMoves, 'white');
eq(tcW.hasData, true, 'tc has data');
eq(tcW.moves, 3, 'tc timed moves');
eq(tcW.lowMoves, 2, 'tc low moves');
eq(tcW.lowSlips, 2, 'tc low slips');
eq(tcW.lowBlunders, 1, 'tc low blunders');
eq(tcW.minClock, 5, 'tc min clock');
eq(tcW.lowList.map((m) => m.ply).join(','), '21,70', 'tc low list');
const tcB = T.timeCheck({moves}, clockMoves, 'black');
eq(tcB.moves, 2, 'tc black moves');
eq(tcB.lowMoves, 1, 'tc black low');
eq(tcB.lowSlips, 0, 'tc black low slips');
eq(T.timeCheck({moves}, [{san: 'e4'}, {san: 'e5'}], 'white').hasData, false, 'tc no clocks');
console.log('UI_HELPERS_OK');
"""


def find_bun():
    bun = shutil.which("bun") or os.environ.get("FREEBUFF_BUN")
    assert bun, "bun is needed to run the UI helper checks"
    return bun


def check_html_and_ids():
    html = open(os.path.join(ROOT, "app", "assets", "index.html"), encoding="utf-8").read()
    js = open(os.path.join(ROOT, "app", "assets", "js", "app.js"), encoding="utf-8").read()
    ids = re.findall(r'\bid="([^"]+)"', html)
    duplicates = sorted({name for name in ids if ids.count(name) > 1})
    assert not duplicates, "duplicate ids: %r" % duplicates
    refs = set(re.findall(r"\$\('#([A-Za-z0-9_-]+)'\)", js))
    missing = sorted(refs - set(ids))
    assert not missing, "app.js looks for missing elements: %r" % missing
    for script in ("/js/progress.js", "/js/reviewtools.js", "/js/app.js"):
        assert script in html, "index.html does not load %s" % script
        path = os.path.join(ROOT, "app", "assets", script.lstrip("/"))
        assert os.path.isfile(path), "missing script %s" % script
    for needle in ('id="importBtn"', 'id="puzzlesBtn"', 'id="progressBtn"',
                   'id="filterResult"', 'id="loadMoreBtn"', 'id="cancelAnalyzeBtn"',
                   'id="exportPgnBtn"', 'id="keyMoments"', 'id="setPerformance"',
                   'id="queueBtn"', 'id="queueOldBtn"', 'id="queueStatus"', 'id="queueText"',
                   'id="queuePauseBtn"', 'id="queueStopBtn"', 'id="oldReviewNote"',
                   'id="refreshOldBtn"', 'id="gameStory"', 'id="timeCheck"', 'id="retryBtn"',
                   'id="openingsBtn"', 'id="openingsModal"', 'id="closeOpenings"', 'id="openingsBody"',
                   'id="puzzleTag"', 'id="progressRange"', 'id="progressSite"',
                   'id="backupBtn"', 'id="restoreBtn"', 'id="restoreFile"', 'id="cleanupBtn"',
                   'id="importFiles"', 'id="importFolderBtn"', 'id="importFolder"',
                   'id="importDrop"', 'id="importProgress"', 'id="kbCursor"', 'id="srStatus"',
                   'value="contrast"', 'tabindex="0"', 'role="group"', 'aria-label=',
                   'aria-live="polite"', 'id="importFiles" accept=".pgn,application/x-chess-pgn,text/plain" multiple',
                   'id="importFolder" webkitdirectory hidden'):
        assert needle in html, "index.html has no %s" % needle
    print("ok  every app.js element exists once in index.html")


def check_scripts():
    folder = tempfile.mkdtemp(prefix="cr_ui_")
    try:
        runner = os.path.join(folder, "runner.js")
        with open(runner, "w", encoding="utf-8") as fh:
            fh.write(RUNNER)
        out = subprocess.run([find_bun(), runner, ROOT], capture_output=True, text=True, timeout=60)
        assert out.returncode == 0, (out.stdout + out.stderr)[-1200:]
        assert "UI_HELPERS_OK" in out.stdout, out.stdout + out.stderr

        parse = os.path.join(folder, "parse.js")
        with open(parse, "w", encoding="utf-8") as fh:
            fh.write(
                "const fs=require('fs');const root=process.argv[2];"
                "for (const rel of ['app/assets/js/app.js','app/assets/js/progress.js',"
                "'app/assets/js/reviewtools.js','app/assets/chessreview.user.js']) {"
                "new Function(fs.readFileSync(root + '/' + rel,'utf8'));}"
                "console.log('PARSE_OK');"
            )
        out = subprocess.run([find_bun(), parse, ROOT], capture_output=True, text=True, timeout=60)
        assert out.returncode == 0, (out.stdout + out.stderr)[-1200:]
        assert "PARSE_OK" in out.stdout, out.stdout + out.stderr
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    print("ok  progress helpers, review summary helpers and all scripts parse and pass")


if __name__ == "__main__":
    try:
        check_html_and_ids()
        check_scripts()
        print("all UI checks passed")
    except AssertionError as exc:
        print("FAILED:", exc)
        sys.exit(1)
