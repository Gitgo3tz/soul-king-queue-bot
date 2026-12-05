"""Single-instance guard for Soul King Queue.

Two copies of the bot running at once (e.g. an old PowerShell window left
open next to a freshly launched one) both answer Discord events, which
shows up as duplicate pings. Holding an OS file lock for the life of the
process makes the second copy exit immediately with a clear message
instead. The lock is released automatically when the process ends, so a
crash never leaves a stale lock behind.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import BinaryIO

# Kept open for the life of the process; closing it would drop the lock.
_lock_handle: BinaryIO | None = None


def _try_lock(handle: BinaryIO) -> bool:
    """Take a non-blocking exclusive lock; return False if already held."""
    handle.seek(0)
    if sys.platform == "win32":
        import msvcrt

        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True

    import fcntl

    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def acquire_instance_lock(lock_path: Path) -> BinaryIO:
    """Lock ``lock_path`` or exit with instructions if another copy runs."""
    global _lock_handle

    lock_path.parent.mkdir(parents=True, exist_ok=True)
    handle = lock_path.open("a+b")
    if not _try_lock(handle):
        handle.close()
        raise SystemExit(
            "Another Soul King Queue is already running, so this copy is "
            "exiting instead of double-pinging. Close every other Soul "
            "King/PowerShell window, confirm he goes offline in Discord, "
            "then launch start-soul-king.bat once."
        )
    handle.seek(0)
    handle.truncate()
    handle.write(str(os.getpid()).encode())
    handle.flush()
    _lock_handle = handle
    return handle
