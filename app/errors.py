"""Shared exceptions.

The server wants to answer a failed sync with a 400 and the sync message, but it
must not import the sync module at launch: that module pulls in chess and the
HTTP stack. Keeping the exception here lets both sides agree on the type without
either importing the other.
"""


class SyncError(Exception):
    """A game sync failed with a message worth showing the user."""


class Cancelled(RuntimeError):
    """A review or search was stopped by the user.

    `partial` holds the results that were finished before the stop, so the work
    can be saved and resumed later instead of starting over.
    """

    def __init__(self, message="cancelled", partial=None):
        super().__init__(message)
        self.partial = partial
