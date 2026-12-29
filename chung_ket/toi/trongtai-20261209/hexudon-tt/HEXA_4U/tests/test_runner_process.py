"""Process-tree cleanup checks for solver subprocesses."""

from __future__ import annotations

import os
import signal
import sys
import time
import ctypes
from ctypes import wintypes
from pathlib import Path

import pytest

from hexudon_cli.runner.process import ProcessFailure, run_process


def _alive(pid: int) -> bool:
    if os.name == "nt":
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel32.GetExitCodeProcess.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.get_last_error() == 5  # Access denied means the process exists.
        try:
            exit_code = wintypes.DWORD()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return False
            return exit_code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    if os.name != "nt":
        stat_path = Path(f"/proc/{pid}/stat")
        try:
            if stat_path.read_text(encoding="ascii").split()[2] == "Z":
                return False
        except (OSError, IndexError):
            pass
    return True


def _wait_gone(pid: int) -> bool:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if not _alive(pid):
            return True
        time.sleep(0.05)
    return not _alive(pid)


@pytest.mark.parametrize("mode", ["parent-exit", "timeout"])
def test_run_process_terminates_grandchild_after_parent_exit_or_timeout(tmp_path: Path, mode: str):
    pid_file = tmp_path / "grandchild.pid"
    child_code = "import time; time.sleep(60)"
    parent_code = (
        "import subprocess,sys,time\n"
        "child=subprocess.Popen([sys.executable,'-c',sys.argv[1]])\n"
        "open(sys.argv[2],'w').write(str(child.pid))\n"
        + ("time.sleep(60)\n" if mode == "timeout" else "print('parent done',flush=True)\n")
    )
    kwargs = dict(cwd=tmp_path, env=os.environ.copy(), input_bytes=b"", timeout=0.7 if mode == "timeout" else 8,
                  stdout_limit=4096, stderr_limit=4096)
    pid = None
    try:
        if mode == "timeout":
            with pytest.raises(ProcessFailure) as timed_out:
                run_process([sys.executable, "-c", parent_code, child_code, str(pid_file)], **kwargs)
            assert timed_out.value.kind == "timeout"
        else:
            code, stdout, stderr = run_process(
                [sys.executable, "-c", parent_code, child_code, str(pid_file)], **kwargs,
            )
            assert code == 0
            assert b"parent done" in stdout
            assert not stderr
        assert pid_file.exists(), "grandchild never reached its PID checkpoint"
        pid = int(pid_file.read_text(encoding="ascii"))
        assert _wait_gone(pid), f"solver grandchild {pid} survived {mode} cleanup"
    finally:
        if pid is not None and _alive(pid):
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
