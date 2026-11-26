# Third-party notices

The released `ChessReview.exe` bundles the components below. Their licences are
not the project's MIT licence, and they keep their own terms.

## Stockfish — GPLv3

<https://github.com/official-stockfish/Stockfish>

Stockfish is distributed under the GNU General Public License v3. The app runs it
as a separate process over the UCI protocol and ships a copy of the official
Windows binary inside the exe, so distributions of this app are also
distributions of Stockfish.

- Licence text: <https://www.gnu.org/licenses/gpl-3.0.txt>
- Corresponding source: <https://github.com/official-stockfish/Stockfish>
- The build workflow asks GitHub for the latest Stockfish release and takes its
  x86-64 Windows archive, so the exact version used is the one the CI run
  downloaded (it prints the release tag in the build log).

## Piece sets

- **Classic** (`app/assets/pieces/*.svg`) — the bundled two-tone set.
- **Cburnett** (`app/assets/pieces/cburnett/`) — Colin M.L. Burnett, GPLv2+.
- **Chessnut** (`app/assets/pieces/chessnut/`, the default) — Alexis Luengas,
  Apache 2.0. <https://github.com/LexLuengas/chessnut-pieces>
- **Merida** (`app/assets/pieces/merida/`) — Armando Hernandez Marroquin, CC BY 3.0.

The alternate sets were obtained from the Lichess piece-set collection
(<https://github.com/lichess-org/lila/tree/master/public/piece>).

## Move sounds

`app/assets/sounds/move.mp3` and `capture.mp3` come from Lichess's "standard"
sound set; `check.mp3` from its "woodland" set. They are part of the Lichess
project (lila), distributed under AGPLv3+, and are included unmodified.

- Source: <https://github.com/lichess-org/lila/tree/master/public/sound>
- Licence text: <https://www.gnu.org/licenses/agpl-3.0.txt>

`app/assets/sounds/checkmate.wav` was synthesised for this project and is
covered by the same MIT licence as the rest of the app.

## Python libraries

- `python-chess` — GPLv3.
- `pywebview` — BSD 3-Clause.
- `pythonnet` — MIT.
