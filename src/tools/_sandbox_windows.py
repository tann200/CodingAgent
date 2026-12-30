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
  network blocking. For untrusted repositories on Windows, enable optional
  WSL2 ``bwrap`` delegation via ``CODINGAGENT_WINDOWS_WSL_SANDBOX=1`` (requires
  WSL2 with ``bubblewrap`` installed) or run directly inside WSL2/a container.
"""

from __future__ import annotations

import ctypes
import logging
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from src.tools import git_folder
from src.tools.windows_programs import windows_program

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

        proc = subprocess.Popen(windows_program(list(cmd), run_env), cwd=str(cwd), **exec_kwargs)
        try:
            from src.core.orchestration.tool_execution_pipeline import (
                register_current_tool_process,
            )

            register_current_tool_process(proc)
        except Exception:
            pass
        proc_handle = int(getattr(proc, "_handle"))  # noqa: B009 -- Popen._handle not in typeshed (runtime attribute)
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
        # AU-13/SEC23-H1: Win32 job objects confine process lifetime/tree cleanup only;
        # they do NOT enforce filesystem or network isolation. Report isolation
        # honestly so downstream verification receipts never claim enforced confinement.
        setattr(result, "process_isolated", True)  # noqa: B010 -- dynamic receipt stamp on stdlib CompletedProcess
        setattr(result, "sandbox_enforced", False)  # noqa: B010 -- dynamic receipt stamp on stdlib CompletedProcess
        setattr(result, "sandbox_backend", "windows_job_object")  # noqa: B010 -- dynamic receipt stamp on stdlib CompletedProcess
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


# ---------------------------------------------------------------------------
# Background spawn support (SEC23-M1): Job Object confinement for detached tasks
# ---------------------------------------------------------------------------

# pid -> (job_handle, kernel32, private_tmp) for background tasks started via
# ``spawn_windows_background``.  The job handle MUST stay open for the child's
# lifetime: ``JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`` terminates the whole job
# tree the moment the last handle closes.  ``release_windows_background(pid)``
# closes the handle (killing any leftover process tree) and removes the private
# TEMP directory when the task is reaped.
_BACKGROUND_JOBS: Dict[int, tuple] = {}


def spawn_windows_background(
    cmd: List[str],
    cwd: Path,
    level: str,
    *,
    scrub_env_fn: Callable[[Any], Dict[str, str]],
) -> subprocess.Popen:
    """Spawn *cmd* detached inside a Win32 Job Object (background task support).

    Mirrors ``run_windows_sandboxed``'s env/private-TEMP/PATH setup and the
    suspended-spawn → job-assign → resume pattern, but never waits for the
    child.  The job handle is registered in ``_BACKGROUND_JOBS`` and kept open
    for the child's lifetime (closing it earlier would trip
    ``KILL_ON_JOB_CLOSE`` and kill the child immediately).  Call
    ``release_windows_background(pid)`` once the task is reaped.

    Raises after cleaning up partially acquired resources (child process, job
    handle, private TEMP) on any failure.
    """
    kernel32, ntdll = _get_win32_apis()
    private_tmp = Path(tempfile.mkdtemp(prefix="codingagent-sandbox-tmp-"))
    job = None
    proc = None
    try:
        job = kernel32.CreateJobObjectW(None, None)
        if not job:
            raise OSError(f"CreateJobObjectW failed: {_win_last_error()}")
        _configure_job_object(kernel32, job, level=level)

        run_env = scrub_env_fn(os.environ)
        run_env["TEMP"] = str(private_tmp)
        run_env["TMP"] = str(private_tmp)
        py_bin_dir = str(Path(sys.executable).resolve().parent)
        cur_path = run_env.get("PATH", "")
        if py_bin_dir and py_bin_dir not in cur_path.split(os.pathsep):
            run_env["PATH"] = f"{py_bin_dir}{os.pathsep}{cur_path}" if cur_path else py_bin_dir

        proc = subprocess.Popen(
            windows_program(list(cmd), run_env),
            cwd=str(cwd),
            env=run_env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            # start_new_session is a no-op on Windows; a new process group
            # keeps console Ctrl-C events from reaching the detached child.
            creationflags=_CREATE_SUSPENDED | _CREATE_NEW_PROCESS_GROUP,
        )
        proc_handle = int(getattr(proc, "_handle"))  # noqa: B009 -- Popen._handle not in typeshed (runtime attribute)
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

        _BACKGROUND_JOBS[proc.pid] = (job, kernel32, private_tmp)
        return proc
    except Exception:
        if proc is not None:
            try:
                proc.kill()
            except Exception:
                pass
        if job:
            try:
                kernel32.CloseHandle(job)
            except Exception:
                pass
        shutil.rmtree(private_tmp, ignore_errors=True)
        raise


def release_windows_background(pid: int) -> None:
    """Release the Job Object and private TEMP dir of a reaped background task.

    Closing the job handle trips ``JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE``,
    terminating any child/grandchild processes still in the job (the audit's
    "grandchildren survive" gap).  No-op when *pid* was not spawned via
    ``spawn_windows_background`` in this process.
    """
    entry = _BACKGROUND_JOBS.pop(pid, None)
    if entry is None:
        return
    job, kernel32, private_tmp = entry
    try:
        kernel32.CloseHandle(job)
    except Exception:
        pass
    shutil.rmtree(private_tmp, ignore_errors=True)


# ---------------------------------------------------------------------------
# Optional Windows WSL2 + bubblewrap (bwrap) kernel isolation delegation
# ---------------------------------------------------------------------------

_WINDOWS_WSL_BWRAP_AVAILABLE: Optional[bool] = None
_WIN_DRIVE_RE = re.compile(r"^([A-Za-z]):[\\/](.*)$")
_WSL_MNT_RE = re.compile(r"^/mnt/([a-z])(?:/(.*))?$")
_WSL_DISTRO_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def windows_wsl_sandbox_requested() -> bool:
    """Return True when the operator opted into Windows WSL2 ``bwrap`` delegation."""
    from src.tools.sandbox_setting import sandbox_choice

    said = os.environ.get("CODINGAGENT_WINDOWS_WSL_SANDBOX", "").strip().lower()
    return said in ("1", "true", "yes") if said else sandbox_choice() == "wsl"


def _configured_wsl_distro() -> Optional[str]:
    """Return validated optional ``CODINGAGENT_WINDOWS_WSL_DISTRO`` override."""
    raw = os.environ.get("CODINGAGENT_WINDOWS_WSL_DISTRO", "").strip()
    if not raw:
        return None
    if not _WSL_DISTRO_RE.match(raw):
        raise ValueError(f"Invalid CODINGAGENT_WINDOWS_WSL_DISTRO value: {raw!r}")
    return raw


def windows_path_to_wsl(path: str | Path) -> str:
    """Convert a Windows absolute drive path to its ``/mnt/<drive>/...`` WSL path.

    Rejects relative paths, UNC network shares (``\\\\server\\share``), control
    characters, and parent-traversal segments (``..``) so ``bwrap --bind`` never
    receives an ambiguous or escaping mount path.
    """
    raw = str(path).strip()
    if not raw or any(ord(ch) < 32 for ch in raw):
        raise ValueError(f"Invalid Windows path for WSL sandbox: {path!r}")
    if raw.startswith("\\\\") or raw.startswith("//"):
        raise ValueError(f"UNC paths are not supported in WSL sandbox: {path!r}")

    m_wsl = _WSL_MNT_RE.match(raw)
    if m_wsl:
        drive = m_wsl.group(1)
        rest = m_wsl.group(2) or ""
        parts = [p for p in rest.split("/") if p]
        if any(p in (".", "..") for p in parts):
            raise ValueError(f"Path traversal not permitted in WSL sandbox path: {path!r}")
        return f"/mnt/{drive}" + (f"/{'/'.join(parts)}" if parts else "")

    m_win = _WIN_DRIVE_RE.match(raw)
    if not m_win:
        raise ValueError(f"Expected absolute Windows drive path (e.g. C:\\repo), got: {path!r}")
    drive = m_win.group(1).lower()
    rest = m_win.group(2).replace("\\", "/")
    parts = [p for p in rest.split("/") if p]
    if any(p in (".", "..") for p in parts):
        raise ValueError(f"Path traversal not permitted in WSL sandbox path: {path!r}")
    return f"/mnt/{drive}" + (f"/{'/'.join(parts)}" if parts else "")


def _wsl_executable() -> Optional[str]:
    return shutil.which("wsl.exe") or shutil.which("wsl")


def windows_wsl_bwrap_available() -> bool:
    """Return True on Windows when ``wsl.exe`` can execute ``bwrap --version``.

    This is only a capability probe (binary present and invokable). It does not
    prove Linux namespace/userns policy parity with a native Linux bwrap host.
    """
    global _WINDOWS_WSL_BWRAP_AVAILABLE
    if platform.system() != "Windows":
        return False
    if _WINDOWS_WSL_BWRAP_AVAILABLE is not None:
        return _WINDOWS_WSL_BWRAP_AVAILABLE
    wsl_bin = _wsl_executable()
    if not wsl_bin:
        _WINDOWS_WSL_BWRAP_AVAILABLE = False
        return False
    try:
        distro = _configured_wsl_distro()
        probe_cmd = [wsl_bin]
        if distro:
            probe_cmd.extend(["-d", distro])
        probe_cmd.extend(["--exec", "bwrap", "--version"])
        res = subprocess.run(
            probe_cmd,
            capture_output=True,
            text=True,
            timeout=5.0,
            check=False,
        )
        _WINDOWS_WSL_BWRAP_AVAILABLE = res.returncode == 0
        return _WINDOWS_WSL_BWRAP_AVAILABLE
    except Exception as exc:
        logger.debug("sandbox_windows: WSL bwrap probe failed: %s", exc)
        _WINDOWS_WSL_BWRAP_AVAILABLE = False
        return False


def build_windows_wsl_bwrap_cmd(
    cmd: List[str],
    cwd: str | Path,
    *,
    network: bool = False,
    level: str = "workspace",
    wsl_path: str = "wsl.exe",
    distro: Optional[str] = None,
) -> List[str]:
    """Construct the ``wsl.exe --exec bwrap ... -- <cmd>`` argv list."""
    wsl_cwd = windows_path_to_wsl(cwd)
    if distro is not None and not _WSL_DISTRO_RE.match(distro):
        raise ValueError(f"Invalid WSL distro name: {distro!r}")

    argv: List[str] = [wsl_path]
    if distro:
        argv.extend(["-d", distro])
    argv.extend(["--exec", "bwrap", "--unshare-all"])
    if network and level != "full":
        argv.append("--share-net")
    argv.extend(
        [
            "--die-with-parent",
            "--new-session",
            "--ro-bind",
            "/",
            "/",
            "--dev",
            "/dev",
            "--proc",
            "/proc",
            "--tmpfs",
            "/tmp",  # noqa: S108 -- bwrap tmpfs mount argument
            "--bind",
            wsl_cwd,
            wsl_cwd,
            *(["--ro-bind", f"{wsl_cwd}/.git", f"{wsl_cwd}/.git"] if git_folder.protected(cwd) else []),
            "--chdir",
            wsl_cwd,
            "--",
        ]
    )
    argv.extend(cmd)
    return argv


def run_windows_wsl_bwrap(
    cmd: List[str],
    cwd: Path,
    timeout: float,
    level: str,
    *,
    network: bool = False,
    scrub_env_fn: Callable[[Any], Dict[str, str]],
    **kwargs: Any,
) -> subprocess.CompletedProcess:
    """Execute *cmd* inside WSL2 ``bwrap`` with mount/PID/IPC/network namespace isolation."""
    wsl_bin = _wsl_executable()
    if not wsl_bin:
        raise FileNotFoundError("wsl.exe not found on PATH")
    distro = _configured_wsl_distro()
    full_cmd = build_windows_wsl_bwrap_cmd(
        cmd,
        cwd,
        network=network,
        level=level,
        wsl_path=wsl_bin,
        distro=distro,
    )
    exec_kwargs = dict(kwargs)
    if "env" in exec_kwargs and exec_kwargs["env"] is not None:
        run_env = scrub_env_fn(exec_kwargs["env"])
    else:
        run_env = scrub_env_fn(os.environ)
    # Clear WSLENV so host Windows secrets are never propagated across the WSL boundary.
    run_env["WSLENV"] = ""
    exec_kwargs["env"] = run_env

    result = subprocess.run(
        full_cmd,
        cwd=str(cwd),
        timeout=timeout,
        **exec_kwargs,
    )
    setattr(result, "sandbox_enforced", True)  # noqa: B010 -- dynamic receipt stamp on stdlib CompletedProcess
    setattr(result, "sandbox_backend", "windows_wsl_bwrap")  # noqa: B010 -- dynamic receipt stamp on stdlib CompletedProcess
    return result


def try_run_windows_sandbox(
    cmd: List[str],
    cwd: Path,
    timeout: float,
    level: str,
    *,
    network: bool,
    scrub_env_fn: Callable[[Any], Dict[str, str]],
    enforcement_required: bool,
    **kwargs: Any,
) -> Optional[subprocess.CompletedProcess]:
    """Dispatch Windows sandbox execution: optional WSL2 ``bwrap`` first, then Win32 Job Objects."""
    if windows_wsl_sandbox_requested():
        try:
            if windows_wsl_bwrap_available():
                return run_windows_wsl_bwrap(
                    cmd,
                    cwd=cwd,
                    timeout=timeout,
                    level=level,
                    network=network,
                    scrub_env_fn=scrub_env_fn,
                    **kwargs,
                )
            if enforcement_required:
                raise RuntimeError(
                    "sandbox: CODINGAGENT_WINDOWS_WSL_SANDBOX=1 or \"sandbox\": \"wsl\" was requested, "
                    "but wsl.exe with bubblewrap (bwrap) is unavailable. "
                    "Install WSL2 and run `sudo apt install bubblewrap` inside WSL2, "
                    "or unset CODINGAGENT_WINDOWS_WSL_SANDBOX to use Win32 Job Objects."
                )
        except (RuntimeError, subprocess.TimeoutExpired, subprocess.CalledProcessError):
            raise
        except Exception as exc:
            logger.warning("sandbox: Windows WSL2 bwrap backend failed (%s)", exc)
            if enforcement_required:
                raise RuntimeError(f"sandbox: Windows WSL2 bwrap backend failed: {exc}") from exc

    try:
        if windows_sandbox_available():
            return run_windows_sandboxed(
                cmd,
                cwd=cwd,
                timeout=timeout,
                level=level,
                scrub_env_fn=scrub_env_fn,
                **kwargs,
            )
    except (subprocess.TimeoutExpired, subprocess.CalledProcessError):
        raise
    except Exception as exc:
        logger.warning("sandbox: Windows Job Object backend failed (%s)", exc)
        if enforcement_required:
            raise RuntimeError(f"sandbox: Windows Job Object backend failed: {exc}") from exc
    return None
