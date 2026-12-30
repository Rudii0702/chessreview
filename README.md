# ChessReview

A desktop game review for chess.com and lichess games. It runs Stockfish locally,
scores every move, and explains in plain English why each move earned its label —
accuracy, classifications, an evaluation graph, and a coach that walks the engine's
line move by move on the board.

Everything happens on your machine. Nothing is uploaded anywhere; the only network
traffic is fetching your public games from chess.com and lichess.

## Try another move during a review

After a game is analyzed, drag a piece on the board &mdash; or click it and then
click its destination &mdash; to play a different move for either player. Legal
squares are marked. ChessReview evaluates the move with Stockfish at the review's
depth, gives it the same label as the game's moves, and shows the evaluation, the
best reply and the engine's continuation. You can keep playing moves in the
variation, undo the last move, or press **Back to game**. Promotions ask which
piece you want.

Trying moves is temporary. It never changes the saved review, accuracy, graph or
move list.

## Review tools

- **Import and export PGN.** Import one or more `.pgn` files, a folder of PGNs,
  dropped files, or pasted text (up to 1000 games at a time). Export a reviewed
  game as an annotated PGN with labels, comments and evaluations.
- **Background queue.** Review all unreviewed games one after another in the
  background, or refresh reviews made by an older version. Pause, resume or
  stop the queue at any time.
- **Practice mistakes.** Re-play positions from your own blunders, misses and
  mistakes. Any book move is accepted in opening drills. Puzzles remember your
  answers and come back later, with due ones first.
- **Practise openings.** Drill book moves from the openings where you score
  worst, using positions from your own games.
- **Try this again.** Practise a single mistake or blunder on the board without
  leaving the game review.
- **Progress.** Filter by last 10, 30 or 100 reviews and by site, compare your
  recent form with earlier reviews, and open the games behind each opening.
- **Game story and time check.** Each review has a short plain-English summary,
  key moments, accuracy by phase, and a note about moves played with under 30
  seconds left (when the PGN has clocks).
- **Old reviews stay visible.** A review saved by an older version is marked
  as old and can be refreshed with one click.
- **Backup, restore and cleanup.** Save your games, reviews and settings as one
  zip file, restore from a backup, and remove unused cached data.
- **Keyboard and contrast.** Focus the board and use the arrow keys to move a
  cursor and Enter to select a square. Pick the high-contrast board colours in
  **Accounts & settings**.
- **Cancel and resume.** Stop a long review and pick it up again later, even
  after closing the app.
- **Review speed.** Choose Quiet, Balanced or Fast in **Accounts & settings**.

## Download

Grab `ChessReview.exe` from the [latest release](../../releases/latest) and run it.
No Python and no setup wizard. Windows 10/11 with WebView2 (already present on Windows 11).

The exe is not code-signed, so the first launch shows Windows' "Windows
protected your PC" box. Click **More info**, then **Run anyway** &mdash; that is
SmartScreen being careful about a small unsigned app, not a warning about this
one, and the file comes straight from the releases here.

On its first launch the app copies itself to

```
%LOCALAPPDATA%\Programs\ChessReview\ChessReview.exe
```

and starts that copy. The downloaded file is removed a moment later, so one
ChessReview stays. The folder belongs to your Windows user; Storage Sense and
"free up space" clean Downloads and Temp, but not this folder. The Start menu
shortcut and the `chessreview:` link always name the installed copy, and an
update replaces it in place.

That first launch also turns the Windows link on and opens the chess.com setup
page in your browser. It is a one-time setup, explained below.

## Updates

The app checks this repository's releases shortly after it starts. If there is a
newer version it downloads it quietly, and installs it when you next close the app —
the next launch is the new version. Nothing to click, nothing to reinstall. The
update replaces the exe in `%LOCALAPPDATA%\Programs\ChessReview`, so the Start
menu shortcut and the `chessreview:` link keep working without a change. The
previous exe is kept until the new one opens its window; if the new version does
not start, the previous version is restored automatically.

## Open chess.com or lichess games from the browser

ChessReview can put an **Open in ChessReview** button on chess.com and lichess
game pages, so a finished game opens in the app ready to review instead of being
clicked through again. It works in Chrome, Edge, Firefox, Brave, Opera and
Vivaldi &mdash; and there are bookmarks for both sites that work in any browser
with no extension.

1. On a new install the setup page opens by itself on the first launch. If you
   close it before you install the button, the next normal launch (not one
   started by a chess.com link) opens it one more time; that is the only
   reminder. Opening a game from chess.com, with the button or the bookmark,
   counts as finished and cancels it. After that, open it from **Accounts &
   settings**: fill in your chess.com username, then click **Set up the
   chess.com button**. This saves your username and turns the Windows
   `chessreview:` link on in one step. The line under **Set up** shows whether
   Windows can open ChessReview. Do this in the browser you actually play
   chess.com in &mdash; the setup page opens in your default browser.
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

### Why the browser still needs your clicks

No browser lets a program add an extension without the person saying yes. That
is a browser safety rule, not something ChessReview can turn off. So the setup
page does everything it can: it detects the browser you opened it in, opens the
right Tampermonkey store page for it, and gives you the ChessReview button to
install. You press **Add** once, come back to the tab, then press **Install**.
Both clicks are browser security, and they are needed once per browser. After
that, the chess.com button works without more setup.

If ChessReview is already running, the game is handed to that window; otherwise
the app starts and shows it. The link is registered per user under HKCU (no
administrator rights) and is removed again when the setting is turned off. If
you want to uninstall, turn that setting off first, then delete
`%LOCALAPPDATA%\Programs\ChessReview`. Otherwise the `chessreview:` link stays
registered and opens nothing. Only standard chess games can be reviewed, and the
game has to be finished.

### If the chess.com button doesn't work

- **Where is the app?** ChessReview runs from
  `%LOCALAPPDATA%\Programs\ChessReview\ChessReview.exe`, not from Downloads.
  The Start menu entry and the link use that path. If you cannot find it, paste
  `%LOCALAPPDATA%\Programs\ChessReview` into the address bar of File Explorer.
- **I ran a new download while the app was open.** The new copy hands the
  launch to the open app and removes itself. Close ChessReview, then run the
  download again if it was a newer version.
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
  Open **Accounts & settings**: the line under **Set up the chess.com button**
  says whether the link is on. Click that button; it repairs the link and
  reopens the setup page. Then click **Test the link** there &mdash; it opens a
  sample game. If the browser asks, choose **Open**.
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
build works; the release workflow downloads the latest x86-64 Windows build
automatically.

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
- `tools/` — calibration, maintenance and simulated-machine scripts (`sim_machines.py`).
- `app/install.py` — the per-user install move and the first-launch browser setup.

## Licences

The app's own code is MIT (see `LICENSE`). It bundles third-party work that is
not MIT; see `NOTICE.md` for the details, including Stockfish (GPLv3) and the
piece sets.
