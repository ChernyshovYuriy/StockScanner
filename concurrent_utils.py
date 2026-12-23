import fcntl
import os
import time
from pathlib import Path

from config import LOCKS_PATH


def acquire_lock(service: str) -> tuple[Path, object]:
    LOCKS_PATH.mkdir(parents=True, exist_ok=True)
    lock_path = LOCKS_PATH / f"{service}.lock"
    lock_file = open(lock_path, "w", encoding="utf-8")
    try:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lock_file.close()
        raise
    lock_file.write(str(os.getpid()))
    lock_file.flush()
    return lock_path, lock_file


def wait_for_service(service: str, timeout: float, poll: float = 2.0) -> None:
    """Block until no other process holds `service`'s lock; TimeoutError after `timeout` seconds.

    Only probes: the lock is released at once, so the service itself is never
    kept from starting."""
    lock_path = LOCKS_PATH / f"{service}.lock"
    deadline = time.monotonic() + timeout
    while lock_path.exists():
        with open(lock_path, "r", encoding="utf-8") as lock_file:
            try:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_SH | fcntl.LOCK_NB)
                return
            except BlockingIOError:
                pass
        if time.monotonic() >= deadline:
            raise TimeoutError(f"{service} still running after {timeout:.0f}s")
        time.sleep(poll)
