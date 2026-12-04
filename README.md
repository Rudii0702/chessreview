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

The exe is not code-signed, so the first launch shows Windows' "Windows
protected your PC" box. Click **More info**, then **Run anyway** &mdash; that is
SmartScreen being careful about a small unsigned app, not a warning about this
one, and the file comes straight from the releases here.

## Updates

The app checks this repository's releases shortly after it starts. If there is a
newer version it downloads it quietly, and installs it when you next close the app —
the next launch is the new version. Nothing to click, nothing to reinstall.

## Open chess.com games from chess.com

ChessReview can put an **Open in ChessReview** button on chess.com game pages,
so a finished game opens in the app ready to review instead of being clicked
through again.

1. Open **Accounts & settings**, fill in your chess.com username, and tick
   **Open chess.com games in ChessReview**.
2. With that dialog still open, click **Set up the chess.com button**. The page
   it opens walks through the one-time browser setup: install the free
   Tampermonkey extension, then the button script. In Chrome, Edge and Brave,
   turn on **Allow User Scripts** for Tampermonkey on its details page
   (`chrome://extensions`); without it the script installs but never runs.
   Firefox needs nothing extra.
3. Back in ChessReview, click **Save**. The app confirms with "chess.com link is
   on"; until then the button has nothing to open.
4. Reload chess.com, open a finished game and click **Open in ChessReview** next
   to the **Game Review** button (on pages without that panel, the button floats
   in the bottom-right corner). The browser asks once whether to open
   ChessReview &mdash; choose Open. Setup is per browser, so repeat steps 2&ndash;4
   in the browser you actually play in.

If ChessReview is already running, the game is handed to that window; otherwise
the app starts and shows it. The link is registered per user under HKCU (no
administrator rights) and is removed again when the setting is turned off. If
you delete the app, turn that setting off first, or the `chessreview:` link
stays registered and opens nothing. Only standard chess games can be reviewed,
and the game has to be finished.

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
