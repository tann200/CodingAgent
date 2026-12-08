"""Windows native process-isolation backend using Win32 Job Objects.

Provides ``windows_sandbox_available()`` and ``run_windows_sandboxed()`` using
only Python's standard library ``ctypes`` + ``subprocess`` (zero third-party
dependencies, works for standard non-admin Windows users).

What this backend enforces on Windows:
- **Process-tree confinement & guaranteed cleanup:** assigns the child process
  (launched ``CREATE_SUSPENDED``) to a Win32 Job Object with
  ``JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`` and
  ``JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION`` *before* resuming execution,
  and terminates the entire job tree via ``TerminateJobObject`` on timeout.
- **UI & clipboard isolation:** applies ``JOB_OBJECT_UILIMIT_*`` restrictions
  blocking clipboard read/write, desktop switching, display/system parameter
  mutation, global atoms, and window-handle access across boundaries.
- **Optional fork/spawn cap:** in ``level == "full"`` sets
  ``JOB_OBJECT_LIMIT_ACTIVE_PROCESS`` (``ActiveProcessLimit = 1``).
- **Private temp directory & scrubbed environment:** isolates ``TEMP`` / ``TMP``
  to a per-call temporary directory removed on exit and scrubs secret env vars.

Honest boundary limitation:
- Unlike Linux ``bwrap`` (mount/network namespaces) or macOS ``sandbox-exec``
  (SBPL filesystem/network rules), non-admin Win32 Job Objects do **not**
  provide kernel filesystem write confinement to ``cwd`` or kernel outbound
  network blocking. For untrusted repositories on Windows, run inside WSL2
  (with ``bwrap``) or a container.
"""

from __future__ import annotations

import ctypes
import logging
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger(__name__)

# Win32 constants
_CREATE_SUSPENDED = 0x00000004
_CREATE_NEW_PROCESS_GROUP = 0x00000200

_JOB_OBJECT_INFO_BASIC_UI_RESTRICTIONS = 4
_JOB_OBJECT_INFO_EXTENDED_LIMIT = 9

_JOB_OBJECT_LIMIT_ACTIVE_PROCESS = 0x00000008
_JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION = 0x00000400
_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000

_JOB_OBJECT_UILIMIT_ALL = (
    0x00000001  # HANDLES
    | 0x00000002  # READCLIPBOARD
    | 0x00000004  # WRITECLIPBOARD
    | 0x00000008  # SYSTEMPARAMETERS
    | 0x00000010  # DISPLAYSETTINGS
    | 0x00000020  # GLOBALATOMS
    | 0x00000040  # DESKTOP
    | 0x00000080  # EXITWINDOWS
)

_WINDOWS_SANDBOX_AVAILABLE: Optional[bool] = None


def _build_win32_structs():
    """Define 32/64-bit-safe ctypes Win32 Job Object structures lazily."""
    from ctypes import wintypes

    class _IO_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("ReadOperationCount", ctypes.c_uint64),
            ("WriteOperationCount", ctypes.c_uint64),
            ("OtherOperationCount", ctypes.c_uint64),
            ("ReadTransferCount", ctypes.c_uint64),
            ("WriteTransferCount", ctypes.c_uint64),
            ("OtherTransferCount", ctypes.c_uint64),
        ]

    class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
            ("IoInfo", _IO_COUNTERS),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    class _JOBOBJECT_BASIC_UI_RESTRICTIONS(ctypes.Structure):
        _fields_ = [("UIRestrictionsClass", wintypes.DWORD)]

    return _JOBOBJECT_EXTENDED_LIMIT_INFORMATION, _JOBOBJECT_BASIC_UI_RESTRICTIONS


def _get_win32_apis():
    """Return configured (kernel32, ntdll) Win32 handles with explicit 64-bit types."""
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    ntdll = ctypes.WinDLL("ntdll", use_last_error=True)  # type: ignore[attr-defined]

    kernel32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE

    kernel32.SetInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        wintypes.LPVOID,
        wintypes.DWORD,
    ]
    kernel32.SetInformationJobObject.restype = wintypes.BOOL

    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel32.AssignProcessToJobObject.restype = wintypes.BOOL

    kernel32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel32.TerminateJobObject.restype = wintypes.BOOL

    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    ntdll.NtResumeProcess.argtypes = [wintypes.HANDLE]
    ntdll.NtResumeProcess.restype = ctypes.c_long

    return kernel32, ntdll


def windows_sandbox_available() -> bool:
    """Return True on Windows when Win32 Job Object creation succeeds."""
    global _WINDOWS_SANDBOX_AVAILABLE
    if platform.system() != "Windows":
        return False
    if _WINDOWS_SANDBOX_AVAILABLE is not None:
        return _WINDOWS_SANDBOX_AVAILABLE
    try:
        kernel32, _ = _get_win32_apis()
        job = kernel32.CreateJobObjectW(None, None)
        if not job:
            _WINDOWS_SANDBOX_AVAILABLE = False
            return False
        kernel32.CloseHandle(job)
        _WINDOWS_SANDBOX_AVAILABLE = True
        return True
    except Exception as exc:
        logger.debug("sandbox_windows: probe failed: %s", exc)
        _WINDOWS_SANDBOX_AVAILABLE = False
        return False


def _win_last_error() -> int:
    fn = getattr(ctypes, "get_last_error", None)
    return int(fn()) if callable(fn) else 0


def _configure_job_object(kernel32: Any, job: Any, *, level: str) -> None:
    """Apply kill-on-close, UI isolation, and optional active-process cap."""
    ext_cls, ui_cls = _build_win32_structs()

    ext_info = ext_cls()
    flags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | _JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION
    if level == "full":
        flags |= _JOB_OBJECT_LIMIT_ACTIVE_PROCESS
        ext_info.BasicLimitInformation.ActiveProcessLimit = 1
    ext_info.BasicLimitInformation.LimitFlags = flags

    if not kernel32.SetInformationJobObject(
        job,
        _JOB_OBJECT_INFO_EXTENDED_LIMIT,
        ctypes.byref(ext_info),
        ctypes.sizeof(ext_info),
    ):
        raise OSError(f"SetInformationJobObject(ExtendedLimit) failed: {_win_last_error()}")

    ui_info = ui_cls()
    ui_info.UIRestrictionsClass = _JOB_OBJECT_UILIMIT_ALL
    if not kernel32.SetInformationJobObject(
        job,
        _JOB_OBJECT_INFO_BASIC_UI_RESTRICTIONS,
        ctypes.byref(ui_info),
        ctypes.sizeof(ui_info),
    ):
        raise OSError(
            f"SetInformationJobObject(BasicUIRestrictions) failed: {_win_last_error()}"
        )


def run_windows_sandboxed(
    cmd: List[str],
    cwd: Path,
    timeout: float,
    level: str,
    *,
    scrub_env_fn: Callable[[Any], Dict[str, str]],
    **kwargs: Any,
) -> subprocess.CompletedProcess:
    """Run *cmd* inside a Win32 Job Object with private TEMP/TMP and scrubbed env."""
    kernel32, ntdll = _get_win32_apis()
    private_tmp = Path(tempfile.mkdtemp(prefix="codingagent-sandbox-tmp-"))
    job = None
    proc = None
    try:
        job = kernel32.CreateJobObjectW(None, None)
        if not job:
            raise OSError(f"CreateJobObjectW failed: {_win_last_error()}")
        _configure_job_object(kernel32, job, level=level)

        exec_kwargs = dict(kwargs)
        if "env" in exec_kwargs and exec_kwargs["env"] is not None:
            run_env = scrub_env_fn(exec_kwargs["env"])
        else:
            run_env = scrub_env_fn(os.environ)
        run_env["TEMP"] = str(private_tmp)
        run_env["TMP"] = str(private_tmp)
        py_bin_dir = str(Path(sys.executable).resolve().parent)
        cur_path = run_env.get("PATH", "")
        if py_bin_dir and py_bin_dir not in cur_path.split(os.pathsep):
            run_env["PATH"] = f"{py_bin_dir}{os.pathsep}{cur_path}" if cur_path else py_bin_dir
        exec_kwargs["env"] = run_env

        capture_output = bool(exec_kwargs.pop("capture_output", False))
        check = bool(exec_kwargs.pop("check", False))
        proc_input = exec_kwargs.pop("input", None)
        if capture_output:
            exec_kwargs.setdefault("stdout", subprocess.PIPE)
            exec_kwargs.setdefault("stderr", subprocess.PIPE)
        if proc_input is not None:
            exec_kwargs.setdefault("stdin", subprocess.PIPE)

        prev_flags = int(exec_kwargs.get("creationflags", 0) or 0)
        exec_kwargs["creationflags"] = prev_flags | _CREATE_SUSPENDED | _CREATE_NEW_PROCESS_GROUP

        proc = subprocess.Popen(cmd, cwd=str(cwd), **exec_kwargs)
        try:
            from src.core.orchestration.tool_execution_pipeline import (
                register_current_tool_process,
            )

            register_current_tool_process(proc)
        except Exception:
            pass
        proc_handle = int(getattr(proc, "_handle"))
        if not kernel32.AssignProcessToJobObject(job, proc_handle):
            err_code = _win_last_error()
            try:
                proc.kill()
            except Exception:
                pass
            raise OSError(f"AssignProcessToJobObject failed: {err_code}")

        status = ntdll.NtResumeProcess(proc_handle)
        if status != 0:
            kernel32.TerminateJobObject(job, 1)
            raise OSError(f"NtResumeProcess failed with NTSTATUS 0x{status & 0xFFFFFFFF:08x}")

        try:
            stdout, stderr = proc.communicate(input=proc_input, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            kernel32.TerminateJobObject(job, 1)
            try:
                proc.wait(timeout=2.0)
            except Exception:
                pass
            raise exc

        retcode = proc.poll() or 0
        if check and retcode != 0:
            raise subprocess.CalledProcessError(retcode, proc.args, output=stdout, stderr=stderr)
        result = subprocess.CompletedProcess(proc.args, retcode, stdout, stderr)
        setattr(result, "sandbox_enforced", True)
        setattr(result, "sandbox_backend", "windows_job_object")
        return result
    finally:
        if proc is not None:
            try:
                from src.core.orchestration.tool_execution_pipeline import (
                    unregister_current_tool_process,
                )

                unregister_current_tool_process(proc)
            except Exception:
                pass
        if job:
            try:
                kernel32.CloseHandle(job)
            except Exception:
                pass
        shutil.rmtree(private_tmp, ignore_errors=True)
