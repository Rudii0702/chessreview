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

All sets come from the Lichess piece-set collection
(<https://github.com/lichess-org/lila/tree/master/public/piece>) and keep their
own licences. Chessnut is the default; “Classic” is this project's original
two-tone set, covered by the MIT licence.

| Set | Author | Licence |
| --- | --- | --- |
| `classic` | this project | MIT |
| `alpha` | Eric Bentzen | "free for personal non commercial use" (see [zip](http://www.enpassant.dk/chess/downl/alpha.zip)) |
| `anarcandy` | [caderek](https://github.com/caderek) | [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) |
| `caliente` | [avi](https://github.com/avi-0/caliente) | [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) |
| `california` | [Jerry S.](https://sites.google.com/view/jerrychess/home) | [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) |
| `cardinal` | sadsnake1 | [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) |
| `cburnett` | [Colin M.L. Burnett](https://en.wikipedia.org/wiki/User:Cburnett) | [GPLv2+](https://www.gnu.org/licenses/gpl-2.0.txt) |
| `celtic` | [Maurizio Monge](https://github.com/maurimo/chess-art) | [MIT](https://github.com/maurimo/chess-art/blob/main/LICENSE) |
| `chess7` | [Style-7](http://www.styleseven.com/) | "freeware" |
| `chessboart` | [Michał Fudalej / ChessboArt](https://chessboart.com) | [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) |
| `chessnut` | [Alexis Luengas](https://github.com/LexLuengas) | [Apache 2.0](https://github.com/LexLuengas/chessnut-pieces/blob/master/LICENSE.txt) |
| `companion` | David L. Brown | ["freeware"](http://www.enpassant.dk/chess/fonteng.htm#GC) |
| `cooke` | [fejfar](https://github.com/fejfar) | [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) |
| `dubrovny` | sadsnake1 | [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) |
| `fantasy` | [Maurizio Monge](https://github.com/maurimo/chess-art) | [MIT](https://github.com/maurimo/chess-art/blob/main/LICENSE) |
| `fresca` | sadsnake1 | [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) |
| `gioco` | sadsnake1 | [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) |
| `icpieces` | sadsnake1 | [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) |
| `kiwen-suwi` | [neverRare](https://github.com/neverRare) | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| `leipzig` | Armando Hernandez Marroquin | ["freeware"](http://www.enpassant.dk/chess/fonteng.htm#LEIPZIG) |
| `letter` | [usolando](https://lichess.org/@/usolando) | AGPLv3+ |
| `maestro` | sadsnake1 | [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) |
| `merida` | Armando Hernandez Marroquin | [GPLv2+](https://www.gnu.org/licenses/gpl-2.0.txt) |
| `minimal-warmth` | [blunder_reign](https://lichess.org/@/blunder_reign) | [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) |
| `mpchess` | [Maxime Chupin](https://github.com/chupinmaxime) | [GPL3v3+](https://www.gnu.org/licenses/quick-guide-gplv3.en.html) |
| `papercut` | [Nikolay Anzarov](https://nikoichu.itch.io/) | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| `pirouetti` | [pirouetti](https://lichess.org/@/pirouetti) | AGPLv3+ |
| `pixel` | therealqtpi | AGPLv3+ |
| `reillycraig` | [Reilly Craig](https://instagram.com/fader_) | — |
| `rhosgfx` | [RhosGFX](https://rhosgfx.itch.io/) | [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/) |
| `riohacha` | — | — |
| `shahi-ivory-brown` | Tamer Karatekin | Free for personal and commercial use, but non-derivative non-modify license (Şahî Chess & Shatranj Font License v1.0 – https://github.com/TamerKaratekin/shahi-chess-shatranj-font/blob/main/LICENSE.txt) |
| `shapes` | [flugsio](https://github.com/flugsio/chess_shapes) | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) |
| `spatial` | [Maurizio Monge](https://github.com/maurimo/chess-art) | [MIT](https://github.com/maurimo/chess-art/blob/main/LICENSE) |
| `staunty` | sadsnake1 | [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) |
| `tatiana` | sadsnake1 | [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) |
| `totoy` | [Kosal Sen](https://github.com/lichess-org/lila) | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| `xkcd` | [Randall Munroe](https://xkcd.com/about) | [CC BY-NC-SA 2.5](https://xkcd.com/license.html) |

## Move sounds

`app/assets/sounds/move.mp3` and `capture.mp3` come from Lichess's "standard"
sound set. They are part of the Lichess project (lila), distributed under
AGPLv3+, and are included unmodified.

- Source: <https://github.com/lichess-org/lila/tree/master/public/sound>
- Licence text: <https://www.gnu.org/licenses/agpl-3.0.txt>

`app/assets/sounds/check.wav` and `checkmate.wav` were synthesised for this
project and are covered by the same MIT licence as the rest of the app.

## TCN move decoding

`app/opener.py` reads the compact move list chess.com's own game page returns
(TCN). The decoder is a Python port of the MIT-licensed `chess-tcn` project
(<https://github.com/chess-tcn/chess-tcn-js>, also on PyPI as `chess-tcn`).

Copyright (c) 2021-2025 chess-tcn

Permission is hereby granted, free of charge, to any person obtaining a copy of
this software and associated documentation files (the "Software"), to deal in
the Software without restriction, including without limitation the rights to
use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of
the Software, and to permit persons to whom the Software is furnished to do so,
subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS
FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR
COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER
IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN
CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

## Python libraries

- `python-chess` — GPLv3.
- `pywebview` — BSD 3-Clause.
- `pythonnet` — MIT.
