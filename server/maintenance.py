"""Cross-process image maintenance guard, independent of SQLite write locks."""
from contextlib import contextmanager
from pathlib import Path
import time
import os
import json
import logging
import uuid


def pid_exists(pid):
    if type(pid) is not int or pid <= 0:
        return True  # Malformed ownership is not evidence of a dead process.
    if os.name == 'nt':
        import ctypes
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
        kernel.OpenProcess.restype = ctypes.c_void_p
        kernel.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = kernel.OpenProcess(0x1000, 0, pid)
        if handle:
            try:
                code = ctypes.c_ulong()
                return not kernel.GetExitCodeProcess(handle, ctypes.byref(code)) or code.value == 259
            finally:
                kernel.CloseHandle(handle)
        return ctypes.get_last_error() != 87  # Access denied does not prove exit.
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def clear_stale(marker):
    try:
        stat = marker.stat()
        try:
            owner = json.loads((marker / 'owner.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            owner = {}
        stale = time.time() - stat.st_mtime > 7200
        if owner:
            stale = stale or time.time() - float(owner['time']) > 7200 or not pid_exists(owner['pid'])
        if not stale:
            return False
        # Recheck identity before removal; never recursively delete unknown files.
        if marker.stat() != stat:
            return False
        (marker / 'owner.json').unlink(missing_ok=True)
        marker.rmdir()
        logging.getLogger('ocr.maintenance').warning('removed_stale_maintenance_lock')
        return True
    except (OSError, ValueError, KeyError, TypeError):
        return False


@contextmanager
def maintenance_lock(data_dir, blocking=False):
    """Yield acquisition status; a live backup makes cleanup skip its round.

    Recover expired markers or markers whose owner process has exited.
    """
    marker = Path(data_dir) / '.maintenance.lock'
    acquired = False
    token = uuid.uuid4().hex
    while not acquired:
        try:
            marker.mkdir(mode=0o750)
            (marker / 'owner.json').write_text(json.dumps({'pid': os.getpid(), 'time': time.time(), 'token': token}), encoding='utf-8')
            acquired = True
        except FileExistsError:
            if clear_stale(marker):
                continue
            if not blocking:
                break
            time.sleep(0.1)
    try:
        yield acquired
    finally:
        if acquired:
            try:
                owner = json.loads((marker / 'owner.json').read_text(encoding='utf-8'))
                if owner.get('token') == token:
                    (marker / 'owner.json').unlink()
                    marker.rmdir()
            except FileNotFoundError:
                pass
