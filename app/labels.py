"""Classification labels and review limits.

Deliberately free of chess and engine imports: the server hands these to the UI
on every launch, and pulling in the review module just for two tables cost the
window a few hundred milliseconds at exactly the wrong moment.
"""

# Stockfish's own limit is depth 245, but past roughly 30 the search is deep
# enough that extra plies buy nothing a human review can use while the time per
# position keeps doubling. 30 is the deepest level the app offers.
MAX_DEPTH = 30

# Bump whenever classification or scoring changes, so saved reviews from an older
# engine are not shown as if they were current. It lives here because the game
# list needs it on every launch, and importing analyze for one integer pulled
# chess, the engine client and the opening book into the window's first paint.
ANALYZER_VERSION = 6

CLASS_ORDER = [
    "brilliant", "great", "best", "excellent", "good", "book",
    "inaccuracy", "mistake", "miss", "blunder",
]
CLASS_LABEL = {
    "brilliant": "Brilliant", "great": "Great", "best": "Best", "excellent": "Excellent",
    "good": "Good", "book": "Book", "inaccuracy": "Inaccuracy", "mistake": "Mistake",
    "miss": "Miss", "blunder": "Blunder", "forced": "Forced",
}
