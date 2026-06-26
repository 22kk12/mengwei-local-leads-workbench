from __future__ import annotations

import pytest

from app.runtime_lock import RuntimeFileLock, RuntimeLockError


def test_runtime_file_lock_blocks_second_owner(workspace_tmp_path) -> None:
    lock_path = workspace_tmp_path / "backend.lock"
    first = RuntimeFileLock(lock_path)
    second = RuntimeFileLock(lock_path)

    first.acquire()
    try:
        with pytest.raises(RuntimeLockError):
            second.acquire()
    finally:
        first.release()


def test_runtime_file_lock_can_reacquire_after_release(workspace_tmp_path) -> None:
    lock_path = workspace_tmp_path / "backend.lock"
    first = RuntimeFileLock(lock_path)
    second = RuntimeFileLock(lock_path)

    first.acquire()
    first.release()

    second.acquire()
    second.release()
