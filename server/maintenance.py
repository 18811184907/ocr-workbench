"""Cross-process image maintenance guard, independent of SQLite write locks."""
from contextlib import contextmanager
from pathlib import Path
import time


@contextmanager
def maintenance_lock(data_dir, blocking=False):
    """Yield acquisition status; a live backup makes cleanup skip its round.

    An interrupted process may leave the marker behind. Fail closed until an
    administrator confirms no backup is running and removes the empty marker.
    """
    marker = Path(data_dir) / '.maintenance.lock'
    acquired = False
    while not acquired:
        try:
            marker.mkdir(mode=0o750)
            acquired = True
        except FileExistsError:
            if not blocking:
                break
            time.sleep(0.1)
    try:
        yield acquired
    finally:
        if acquired:
            marker.rmdir()
