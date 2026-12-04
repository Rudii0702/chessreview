"""Shared exceptions.

The server wants to answer a failed sync with a 400 and the sync message, but it
must not import the sync module at launch: that module pulls in chess and the
HTTP stack. Keeping the exception here lets both sides agree on the type without
either importing the other.
"""


class SyncError(Exception):
    """A game sync failed with a message worth showing the user."""
