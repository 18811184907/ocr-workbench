"""Cross-process image maintenance guard, independent of SQLite write locks."""
from contextlib import contextmanager
from pathlib import Path
import time
import os
import json
import logging
import uuid
import threading

HEARTBEAT_SECONDS = 60
STALE_SECONDS = 600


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
        owner_path = marker / 'owner.json'
        heartbeat_stat = owner_path.stat() if owner_path.exists() else stat
        stale = time.time() - heartbeat_stat.st_mtime > STALE_SECONDS
        if owner:
            stale = stale or not pid_exists(owner['pid'])
        if not stale:
            return False
        # Recheck identity before removal; never recursively delete unknown files.
        if marker.stat() != stat:
            return False
        if owner_path.exists() and owner_path.stat() != heartbeat_stat:
            return False
        (marker / 'owner.json').unlink(missing_ok=True)
        marker.rmdir()
        logging.getLogger('ocr.maintenance').warning('removed_stale_maintenance_lock')
        return True
    except (OSError, ValueError, KeyError, TypeError):
        return False


# 上传、重试等普通操作之间可以并行，只与备份/清理互斥：
# 普通操作在进程内计数（共享），维护任务持有跨进程的目录锁（独占），
# 并在取得目录锁后等待本进程内进行中的普通操作结束。
_ops_cond = threading.Condition()
_ops = {}
DRAIN_SECONDS = 30


def _key(data_dir):
    return str(Path(data_dir).resolve())


@contextmanager
def operation_guard(data_dir):
    """Yield False while maintenance is active; otherwise register a shared operation."""
    marker = Path(data_dir) / '.maintenance.lock'
    key = _key(data_dir)
    with _ops_cond:
        busy = marker.exists() and not clear_stale(marker)
        if not busy:
            _ops[key] = _ops.get(key, 0) + 1
    if busy:
        yield False
        return
    try:
        yield True
    finally:
        with _ops_cond:
            _ops[key] -= 1
            _ops_cond.notify_all()


def _drain(data_dir, timeout=None):
    key = _key(data_dir)
    with _ops_cond:
        return _ops_cond.wait_for(lambda: _ops.get(key, 0) == 0, DRAIN_SECONDS if timeout is None else timeout)


@contextmanager
def maintenance_lock(data_dir, blocking=False):
    """Yield acquisition status; a live backup makes cleanup skip its round.

    Recover expired markers or markers whose owner process has exited.
    """
    marker = Path(data_dir) / '.maintenance.lock'
    acquired = False
    token = uuid.uuid4().hex
    heartbeat_stop = threading.Event()
    heartbeat_thread = None
    while not acquired:
        try:
            marker.mkdir(mode=0o750)
            try:
                (marker / 'owner.json').write_text(json.dumps({'pid': os.getpid(), 'time': time.time(), 'token': token}), encoding='utf-8')
            except Exception:
                # Remove only our incomplete marker; never leave an ownerless lock.
                try:
                    (marker / 'owner.json').unlink(missing_ok=True)
                    marker.rmdir()
                except OSError:
                    pass
                raise
            acquired = True
        except FileExistsError:
            if clear_stale(marker):
                continue
            if not blocking:
                break
            time.sleep(0.1)
    def heartbeat():
        while not heartbeat_stop.wait(HEARTBEAT_SECONDS):
            try:
                owner_path = marker / 'owner.json'
                owner = json.loads(owner_path.read_text(encoding='utf-8'))
                if owner.get('token') != token:
                    return
                owner_path.touch()
            except (OSError, ValueError):
                return
    if acquired and not _drain(data_dir):
        # 本进程仍有进行中的上传/重试，放弃本轮维护，避免删除正在写入的文件。
        try:
            (marker / 'owner.json').unlink(missing_ok=True)
            marker.rmdir()
        except OSError:
            pass
        acquired = False
    if acquired:
        heartbeat_thread = threading.Thread(target=heartbeat, name='maintenance-heartbeat', daemon=True)
        heartbeat_thread.start()
    try:
        yield acquired
    finally:
        heartbeat_stop.set()
        if heartbeat_thread:
            heartbeat_thread.join()
        if acquired:
            try:
                owner = json.loads((marker / 'owner.json').read_text(encoding='utf-8'))
                if owner.get('token') == token:
                    (marker / 'owner.json').unlink()
                    marker.rmdir()
            except (OSError, ValueError):
                pass
