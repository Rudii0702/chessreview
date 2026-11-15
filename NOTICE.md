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
- The build workflow downloads the official release archive; the exact version
  used for a given build is the one the CI run fetched from
  `releases/latest/download/stockfish-windows-x86-64-avx2.zip`.

## Piece sets

- **Classic** (`app/assets/pieces/*.svg`) — the bundled two-tone set.
- **Cburnett** (`app/assets/pieces/cburnett/`) — Colin M.L. Burnett, GPLv2+.
- **Merida** (`app/assets/pieces/merida/`) — Armando Hernandez Marroquin, CC BY 3.0.

Both alternate sets were obtained from the Lichess piece-set collection
(<https://github.com/lichess-org/lila/tree/master/public/piece>).

## Python libraries

- `python-chess` — GPLv3.
- `pywebview` — BSD 3-Clause.
- `pythonnet` — MIT.
