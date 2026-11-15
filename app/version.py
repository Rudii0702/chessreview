"""The version the app reports, and where updates come from.

Bump __version__ and push a matching tag (v1.2.0): the GitHub workflow builds the
exe and publishes it, and running copies pick it up on their next quit.
"""

__version__ = "1.0.0"

# owner/repo of the public GitHub repository holding the releases.
# Set this once and every installed copy knows where to look for updates.
REPO = "CHANGE-ME/chessreview"
