"""Opt-in launch timing.

Set CHESSREVIEW_TIMING=1 to print a checkpoint line per stage of startup. Set
CHESSREVIEW_T0 to the launcher's wall clock and the first line also shows how
long the one-file bootloader spent unpacking before Python even started.

Off by default, and a mark is one comparison when it is off.
"""
import os
import time

_ENABLED = os.environ.get("CHESSREVIEW_TIMING") == "1"
try:
    _ORIGIN = float(os.environ.get("CHESSREVIEW_T0") or time.time())
except ValueError:
    _ORIGIN = time.time()


def mark(label):
    if not _ENABLED:
        return
    print("[timing] %-22s %5.0f ms" % (label, (time.time() - _ORIGIN) * 1000), flush=True)
