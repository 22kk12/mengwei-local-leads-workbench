from __future__ import annotations

import errno
import os
from pathlib import Path


class RuntimeLockError(RuntimeError):
    """Raised when another backend process already owns the runtime lock."""


class RuntimeFileLock:
    """Cross-process lock that prevents multiple local backends sharing profiles."""

    def __init__(self, lock_path: str | Path) -> None:
        self.lock_path = Path(lock_path)
        self._handle: object | None = None

    def acquire(self) -> None:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        if os.name == "nt":
            self._acquire_windows()
        else:
            self._acquire_posix()
        self._write_owner_marker()

    def release(self) -> None:
        if self._handle is None:
            return
        if os.name == "nt":
            self._release_windows()
        else:
            self._release_posix()
        self._handle = None

    def __enter__(self) -> "RuntimeFileLock":
        self.acquire()
        return self

    def __exit__(self, *_: object) -> None:
        self.release()

    def _acquire_windows(self) -> None:
        import msvcrt

        handle = self.lock_path.open("a+b")
        try:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            handle.close()
            if exc.errno in {errno.EACCES, errno.EDEADLK, errno.EINVAL}:
                raise RuntimeLockError(self._format_lock_error()) from exc
            raise
        self._handle = handle

    def _release_windows(self) -> None:
        import msvcrt

        handle = self._handle
        if handle is None:
            return
        handle.seek(0)
        with open(os.devnull, "wb"):
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        handle.close()

    def _acquire_posix(self) -> None:
        import fcntl

        handle = self.lock_path.open("a+")
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            handle.close()
            raise RuntimeLockError(self._format_lock_error()) from exc
        self._handle = handle

    def _release_posix(self) -> None:
        import fcntl

        handle = self._handle
        if handle is None:
            return
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        handle.close()

    def _write_owner_marker(self) -> None:
        handle = self._handle
        if handle is None:
            return
        marker = f"pid={os.getpid()}\n"
        handle.seek(0)
        handle.truncate()
        handle.write(marker.encode("utf-8") if "b" in getattr(handle, "mode", "") else marker)
        handle.flush()

    def _format_lock_error(self) -> str:
        return (
            "检测到本地后端已经在运行。请先关闭重复启动的窗口或旧进程，"
            f"再重新启动。lock={self.lock_path}"
        )
