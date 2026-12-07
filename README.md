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
through again. It works in Chrome, Edge, Firefox, Brave, Opera and Vivaldi
&mdash; and there is a bookmark that works in any browser with no extension.

1. Open **Accounts & settings**, fill in your chess.com username, then click
   **Set up the chess.com button**. This saves your username and turns the
   Windows `chessreview:` link on in one step. The line under **Set up** shows
   whether Windows can open ChessReview. Do this in the browser you actually
   play chess.com in &mdash; the setup page opens in your default browser.
2. The setup page opens in your browser. Either:
   - **Automatic button (recommended):** install the free Tampermonkey
     extension and the ChessReview script. In Chrome, Edge, Brave, Opera and
     Vivaldi, also turn on **Allow User Scripts** for Tampermonkey on its
     details page (open your browser's extensions page: `chrome://extensions`,
     `edge://extensions` in Edge, `opera://extensions` in Opera,
     `vivaldi://extensions` in Vivaldi); without it the script installs but
     never runs. Firefox needs nothing extra.
   - **No extension:** drag the **Open in ChessReview** bookmark to your
     bookmarks bar, then click it on a finished chess.com game.
3. Reload chess.com. The button (or the bookmark) opens the game in ChessReview.
   The first time, your browser asks whether to open ChessReview &mdash; choose
   **Open** (or **Always allow**).

If ChessReview is already running, the game is handed to that window; otherwise
the app starts and shows it. The link is registered per user under HKCU (no
administrator rights) and is removed again when the setting is turned off. If
you delete the app, turn that setting off first, or the `chessreview:` link
stays registered and opens nothing. Only standard chess games can be reviewed,
and the game has to be finished.

### If the chess.com button doesn't work

- **No button on chess.com.** The userscript is not running. Open your
  browser's extensions page (`chrome://extensions`, `edge://extensions` in Edge,
  `opera://extensions` in Opera, `vivaldi://extensions` in Vivaldi), click
  **Details** on Tampermonkey and turn on **Allow User Scripts** (older Chrome:
  **Developer mode**). Firefox needs nothing extra. Make sure the
  ChessReview script is enabled in Tampermonkey's dashboard, then reload the
  chess.com tab. Also make sure you set it up in the browser you play in, not
  just your default browser. If you would rather not use an extension, use the
  bookmark on the setup page instead.
- **The button appears but nothing opens.** The Windows link is off or broken.
  Open **Accounts & settings**: the line under **Let chess.com open games in
  ChessReview** says whether the link is on. Click **Set up the chess.com
  button**; it repairs the link and reopens the setup page. Then click **Test
  the link** there &mdash; it opens a sample game. If the browser asks, choose
  **Open**.
- **Nothing happens after "Open".** Let ChessReview finish starting (a cold
  start can take a few seconds), then click again. Opening a game also needs an
  internet connection, because it is fetched from chess.com.
- **Still stuck.** [Open an issue](https://github.com/Rudii0702/chessreview/issues/new)
  with your Windows version, browser and version, the app version, what you
  clicked and what happened (a screenshot helps), and the log from
  `%LOCALAPPDATA%\ChessReview\chessreview.log`. The setup page's **Open an
  issue** button fills in the app and browser details for you.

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
4. If the release has user-facing notes, add `.github/release-notes/vX.Y.Z.md`;
   the workflow puts it on the release page above the generated changelog.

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
