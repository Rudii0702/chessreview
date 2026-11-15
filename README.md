# ChessReview

A desktop game review for chess.com and lichess games. It runs Stockfish locally,
scores every move, and explains in plain English why each move earned its label —
accuracy, classifications, an evaluation graph, and a coach that walks the engine's
line move by move on the board.

Everything happens on your machine. Nothing is uploaded anywhere; the only network
traffic is fetching your public games from chess.com and lichess.

## Download

Grab `ChessReview.exe` from the [latest release](../../releases/latest) and run it.
No Python, no installer. Windows 10/11 with WebView2 (already present on Windows 11).

## Updates

The app checks this repository's releases shortly after it starts. If there is a
newer version it downloads it quietly, and installs it when you next close the app —
the next launch is the new version. Nothing to click, nothing to reinstall.

## Run from source

```bash
pip install -r requirements.txt
mkdir -p vendor/stockfish            # put a Stockfish binary here
py app/main.py
```

`vendor/stockfish/*.exe` is where the app looks for the engine. Any recent
[official Stockfish](https://github.com/official-stockfish/Stockfish/releases)
build works; the release workflow downloads the AVX2 Windows build automatically.

## Releasing an update

1. Bump `__version__` in `app/version.py`.
2. Commit, then `git tag v1.1.0 && git push origin v1.1.0`.
3. GitHub Actions builds the exe and attaches it to the release (about five
   minutes). The workflow refuses to publish if the tag and `version.py` disagree.

## Layout

- `app/` — the Python backend (local HTTP API, analysis, coach) and the UI in
  `app/assets/` (plain HTML/CSS/JS, no build step).
- `app/analyze.py` — the classifier and accuracy model.
- `app/coach.py` — turns engine facts into sentences.
- `tools/` — calibration and maintenance scripts (sweeps, prose refresh).

## Licences

The app's own code is MIT (see `LICENSE`). It bundles third-party work that is
not MIT; see `NOTICE.md` for the details, including Stockfish (GPLv3) and the
piece sets.
