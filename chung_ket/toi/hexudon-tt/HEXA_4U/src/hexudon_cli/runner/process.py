"""Bounded, cancellable subprocess execution for solver and CLI children."""
from __future__ import annotations

import ctypes
import os
import signal
import subprocess
import threading
import time
from ctypes import wintypes


class ProcessFailure(Exception):
    def __init__(self, kind: str, *, returncode: int | None = None):
        self.kind = kind
        self.returncode = returncode
        super().__init__(kind)


class _Capture:
    def __init__(self, stream, limit: int):
        self.stream = stream
        self.limit = limit
        self.data = bytearray()
        self.overflow = threading.Event()
        self.error = None

    def read(self):
        try:
            while True:
                block = self.stream.read(65536)
                if not block:
                    return
                room = self.limit - len(self.data)
                if room > 0:
                    self.data.extend(block[:room])
                if len(block) > room:
                    self.overflow.set()
        except Exception as exc:  # never forwarded to user-facing output
            self.error = type(exc).__name__


def _windows_job_and_resume(process):
    """Assign a CREATE_SUSPENDED process to a kill-on-close Job before resume."""
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
    JobObjectExtendedLimitInformation = 9
    TH32CS_SNAPTHREAD = 0x00000004
    THREAD_SUSPEND_RESUME = 0x0002

    class BASIC_LIMIT(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong),
                    ("PerJobUserTimeLimit", ctypes.c_longlong),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class IO_COUNTERS(ctypes.Structure):
        _fields_ = [(name, ctypes.c_ulonglong) for name in
                    ("ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                     "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

    class EXT_LIMIT(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", BASIC_LIMIT), ("IoInfo", IO_COUNTERS),
                    ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

    class THREADENTRY32(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                    ("th32ThreadID", wintypes.DWORD), ("th32OwnerProcessID", wintypes.DWORD),
                    ("tpBasePri", wintypes.LONG), ("tpDeltaPri", wintypes.LONG),
                    ("dwFlags", wintypes.DWORD)]

    k32.CreateJobObjectW.restype = wintypes.HANDLE
    k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL
    k32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    k32.TerminateJobObject.restype = wintypes.BOOL
    k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    k32.TerminateProcess.restype = wintypes.BOOL
    k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k32.Thread32First.argtypes = [wintypes.HANDLE, ctypes.POINTER(THREADENTRY32)]
    k32.Thread32Next.argtypes = [wintypes.HANDLE, ctypes.POINTER(THREADENTRY32)]
    k32.OpenThread.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.OpenThread.restype = wintypes.HANDLE
    k32.ResumeThread.argtypes = [wintypes.HANDLE]
    k32.ResumeThread.restype = wintypes.DWORD

    job = k32.CreateJobObjectW(None, None)
    if not job:
        raise OSError(ctypes.get_last_error(), "CreateJobObjectW failed")
    limits = EXT_LIMIT()
    limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not k32.SetInformationJobObject(job, JobObjectExtendedLimitInformation,
                                       ctypes.byref(limits), ctypes.sizeof(limits)):
        k32.CloseHandle(job)
        raise OSError(ctypes.get_last_error(), "SetInformationJobObject failed")
    if not k32.AssignProcessToJobObject(job, wintypes.HANDLE(int(process._handle))):
        k32.CloseHandle(job)
        raise OSError(ctypes.get_last_error(), "AssignProcessToJobObject failed")

    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD, 0)
    if snap == wintypes.HANDLE(-1).value:
        k32.CloseHandle(job)
        raise OSError(ctypes.get_last_error(), "CreateToolhelp32Snapshot failed")
    entry = THREADENTRY32()
    entry.dwSize = ctypes.sizeof(entry)
    thread_handle = None
    try:
        ok = k32.Thread32First(snap, ctypes.byref(entry))
        while ok:
            if entry.th32OwnerProcessID == process.pid:
                thread_handle = k32.OpenThread(THREAD_SUSPEND_RESUME, False, entry.th32ThreadID)
                if thread_handle:
                    break
            ok = k32.Thread32Next(snap, ctypes.byref(entry))
    finally:
        k32.CloseHandle(snap)
    if not thread_handle:
        k32.CloseHandle(job)
        raise OSError(ctypes.get_last_error(), "Could not open suspended child thread")
    try:
        if k32.ResumeThread(thread_handle) == 0xFFFFFFFF:
            k32.CloseHandle(job)
            raise OSError(ctypes.get_last_error(), "ResumeThread failed")
    finally:
        k32.CloseHandle(thread_handle)
    return job


def run_process(argv, *, cwd, env, input_bytes: bytes, timeout: float,
                stdout_limit: int, stderr_limit: int, cancel_file=None):
    """Run without a shell, bounded capture, and kill the entire process tree."""
    deadline = time.monotonic() + timeout
    process = job = None
    close_job = lambda: None
    terminate = None
    out = err = None
    threads = []
    writer = None
    write_error = []
    failure = None
    interrupted = None
    try:
        if os.name == "nt":
            flags = getattr(subprocess, "CREATE_SUSPENDED", 0x00000004) | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            process = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.PIPE,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                       creationflags=flags, shell=False)
            try:
                job = _windows_job_and_resume(process)
                k32 = ctypes.WinDLL("kernel32", use_last_error=True)
                k32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
                k32.TerminateJobObject.restype = wintypes.BOOL
                k32.CloseHandle.argtypes = [wintypes.HANDLE]
                k32.CloseHandle.restype = wintypes.BOOL
                k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
                k32.TerminateProcess.restype = wintypes.BOOL
                terminate = lambda: k32.TerminateJobObject(job, 1)
                close_job = lambda: k32.CloseHandle(job)
            except Exception as exc:
                k32 = ctypes.WinDLL("kernel32", use_last_error=True)
                k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
                k32.TerminateProcess.restype = wintypes.BOOL
                k32.TerminateProcess(wintypes.HANDLE(int(process._handle)), 1)
                process.wait(timeout=2)
                raise ProcessFailure("spawn") from exc
        else:
            process = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.PIPE,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                       start_new_session=True, shell=False)
            terminate = lambda: os.killpg(process.pid, signal.SIGKILL)

        out = _Capture(process.stdout, stdout_limit)
        err = _Capture(process.stderr, stderr_limit)
        threads = [threading.Thread(target=out.read, daemon=True), threading.Thread(target=err.read, daemon=True)]
        for thread in threads:
            thread.start()

        def write_input():
            try:
                process.stdin.write(input_bytes)
                process.stdin.flush()
            except (BrokenPipeError, OSError) as exc:
                write_error.append(type(exc).__name__)
            finally:
                try:
                    process.stdin.close()
                except OSError:
                    pass

        writer = threading.Thread(target=write_input, daemon=True)
        writer.start()
        while process.poll() is None:
            if out.overflow.is_set() or err.overflow.is_set():
                failure = "output_limit"
                break
            if cancel_file is not None and cancel_file.exists():
                failure = "canceled"
                break
            if time.monotonic() >= deadline:
                failure = "timeout"
                break
            time.sleep(0.025)
        if failure is None:
            if cancel_file is not None and cancel_file.exists():
                failure = "canceled"
            elif time.monotonic() >= deadline:
                failure = "timeout"
    except BaseException as exc:
        interrupted = exc
    finally:
        if process is not None:
            # Always end the process group/job, even when the root process exited
            # first and a descendant still owns one of the inherited pipes.
            try:
                if terminate is not None:
                    terminate()
            except OSError:
                pass
            try:
                process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                try:
                    process.kill()
                except OSError:
                    pass
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    interrupted = interrupted or ProcessFailure("cleanup")
            # Closing the kill-on-close job kills Windows descendants.
            close_job()
            for thread in threads:
                thread.join(timeout=2)
            if writer is not None:
                writer.join(timeout=2)
            if any(thread.is_alive() for thread in threads) or (writer is not None and writer.is_alive()):
                interrupted = interrupted or ProcessFailure("cleanup")
            else:
                for stream in (process.stdout, process.stderr):
                    try:
                        stream.close()
                    except OSError:
                        pass
    if interrupted is not None:
        if isinstance(interrupted, ProcessFailure):
            raise interrupted
        raise interrupted
    if out is not None and (out.overflow.is_set() or err.overflow.is_set()):
        failure = failure or "output_limit"
    if out is not None and (out.error or err.error or write_error):
        failure = failure or "io"
    if failure:
        raise ProcessFailure(failure, returncode=process.returncode)
    return process.returncode, bytes(out.data), bytes(err.data)
