"""Atomic file persistence and concurrency-safe repository lockfile."""

import os
import tempfile
import time


class LockTimeoutError(RuntimeError):
    """Raised when a repository lock cannot be acquired in time."""


def write_atomic(target_path: str, data: bytes | str, mode: str = "wb") -> None:
    """Atomically write data to target_path using a same-directory temp file + os.replace."""
    parent = os.path.dirname(os.path.abspath(target_path))
    os.makedirs(parent, exist_ok=True)
    is_binary = "b" in mode
    fd, tmp_path = tempfile.mkstemp(prefix=".tmp_", dir=parent)
    try:
        if is_binary:
            with os.fdopen(fd, "wb") as f:
                f.write(data if isinstance(data, (bytes, bytearray)) else data.encode("utf-8"))
                f.flush()
                os.fsync(f.fileno())
        else:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
                f.write(data if isinstance(data, str) else data.decode("utf-8"))
                f.flush()
                os.fsync(f.fileno())
        os.replace(tmp_path, target_path)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


class RepoLock:
    """Exclusive lockfile (.tree/<name>.lock) safe for concurrent AI agents & processes."""

    def __init__(self, repo_root: str, name: str = "index", timeout: float = 5.0):
        self.lock_path = os.path.join(repo_root, ".tree", f"{name}.lock")
        self.timeout = timeout
        self.acquired = False

    def __enter__(self):
        os.makedirs(os.path.dirname(self.lock_path), exist_ok=True)
        deadline = time.monotonic() + self.timeout
        sleep_s = 0.01
        while True:
            try:
                fd = os.open(self.lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                try:
                    os.write(fd, f"{os.getpid()}\n{time.time()}\n".encode("utf-8"))
                finally:
                    os.close(fd)
                self.acquired = True
                return self
            except FileExistsError:
                # Reclaim stale lock if owning PID died and lock is >2s old
                try:
                    st = os.stat(self.lock_path)
                    if time.time() - st.st_mtime > 2.0:
                        with open(self.lock_path, "r", encoding="utf-8") as f:
                            first = f.readline().strip()
                        if first.isdigit() and not _pid_alive(int(first)):
                            os.remove(self.lock_path)
                            continue
                except OSError:
                    pass

                if time.monotonic() >= deadline:
                    raise LockTimeoutError(
                        f"Unable to create '{self.lock_path}': Another TreeVCS process holds the lock."
                    )
                time.sleep(sleep_s)
                sleep_s = min(sleep_s * 1.5, 0.1)

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self.acquired and os.path.exists(self.lock_path):
            try:
                os.remove(self.lock_path)
            except OSError:
                pass
        self.acquired = False
