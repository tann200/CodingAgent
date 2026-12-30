"""macOS ``sandbox-exec`` (SBPL) profile generation and enforcement probe.

Extracted from ``src/tools/sandbox.py`` to keep OS-specific sandbox backends
modular (mirroring ``src/tools/_sandbox_windows.py``). Public wrappers and
re-exports remain on ``src.tools.sandbox``.
"""

from __future__ import annotations

import logging
import os
import platform
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable, List, Optional, Sequence, Tuple

from src.tools import git_folder

logger = logging.getLogger(__name__)


def sbpl_escape(p: str) -> str:
    """Escape backslashes and double quotes for SBPL string literals."""
    return p.replace("\\", "\\\\").replace('"', '\\"')


def probe_sandbox_exec_enforced(
    sandbox_exec_path: Optional[str],
    *,
    available: bool,
) -> bool:
    """Verify whether ``sandbox-exec`` actually enforces write restrictions on this macOS host."""
    if not available or not sandbox_exec_path:
        return False
    if platform.system() != "Darwin":
        return False
    try:
        with tempfile.TemporaryDirectory(prefix="codingagent-probe-") as probe_dir:
            probe_path = Path(probe_dir).resolve()
            target_inside = probe_path / "inside_ok.txt"
            target_outside = probe_path.parent / f"codingagent_probe_canary_{os.getpid()}.txt"

            escaped_probe = sbpl_escape(str(probe_path))
            profile = (
                "(version 1)\n"
                "(allow default)\n"
                f'(deny file-write* (require-not (subpath "{escaped_probe}")))\n'
            )
            _fd, profile_path = tempfile.mkstemp(suffix=".sb", prefix="codingagent-probe-")
            try:
                with os.fdopen(_fd, "w") as f:
                    f.write(profile)

                # Probe A: Write inside probe_dir must succeed
                cmd_inside = [
                    str(sandbox_exec_path),
                    "-f",
                    profile_path,
                    "sh",
                    "-c",
                    f'echo ok > "{target_inside}"',
                ]
                res_inside = subprocess.run(
                    cmd_inside, capture_output=True, text=True, timeout=5
                )
                if res_inside.returncode != 0 or not target_inside.exists():
                    logger.debug(
                        "sandbox-exec Probe A (inside write) failed: code %d, stderr: %s",
                        res_inside.returncode,
                        res_inside.stderr,
                    )
                    return False

                # Probe B: Write outside probe_dir must fail / be denied
                cmd_outside = [
                    str(sandbox_exec_path),
                    "-f",
                    profile_path,
                    "sh",
                    "-c",
                    f'echo canary > "{target_outside}" 2>/dev/null',
                ]
                subprocess.run(cmd_outside, capture_output=True, text=True, timeout=5)
                if target_outside.exists():
                    try:
                        target_outside.unlink()
                    except Exception:
                        pass
                    logger.debug(
                        "sandbox-exec Probe B failed: canary file was created outside sandbox"
                    )
                    return False

                return True
            finally:
                try:
                    os.unlink(profile_path)
                except Exception:
                    pass
                if target_outside.exists():
                    try:
                        target_outside.unlink()
                    except Exception:
                        pass
    except Exception as exc:
        logger.debug("sandbox-exec enforcement probe error: %s", exc)
        return False


def build_sandbox_exc_profile(
    cwd: Path,
    level: str,
    *,
    private_tmp: Optional[Path] = None,
    network: bool = False,
    sandbox_expose: Optional[List[str]] = None,
    resolve_masked_fn: Callable[..., Tuple[List[Path], List[Path]]],
    masked_home_files: Sequence[str],
) -> str:
    """Generate a macOS ``sandbox-exec`` SBPL profile string for *level*."""
    cwd_str = sbpl_escape(str(cwd.resolve()))
    lines = [
        "(version 1)",
        "(allow default)",
        "(deny file-write*)",
        "",
        ";; ---- writable working directory and dev nodes ----",
        "(allow file-write*",
        f'    (subpath "{cwd_str}")',
    ]
    if private_tmp is not None:
        lines.append(f'    (subpath "{sbpl_escape(str(private_tmp.resolve()))}")')
    lines += [
        '    (literal "/dev/null")',
        '    (literal "/dev/zero")',
        '    (literal "/dev/tty")',
        '    (literal "/dev/dtracehelper")',
        ")",
        "",
        ";; ---- isolate /tmp and macOS per-user $TMPDIR (/private/var/folders) reads ----",
        "(deny file-read*",
        '    (subpath "/tmp")',
        '    (subpath "/private/tmp")',
        '    (subpath "/var/folders")',
        '    (subpath "/private/var/folders")',
        ")",
        "(deny signal (target others))",
        "(deny appleevent-send)",
        "(deny mach-lookup",
        '    (global-name "com.apple.SecurityServer")',
        '    (global-name "com.apple.securityd")',
        '    (global-name "com.apple.pasteboard.1")',
        '    (global-name "com.apple.pboard")',
        '    (global-name "com.apple.coreservices.launchservicesd")',
        '    (global-name "com.apple.windowserver.active")',
        ")",
        "(allow file-read*",
        f'    (subpath "{cwd_str}")',
    ]
    if private_tmp is not None:
        lines.append(f'    (subpath "{sbpl_escape(str(private_tmp.resolve()))}")')
    lines.append(")")
    # Allow stat() metadata traversal along ancestor directories of cwd/private_tmp
    # when inside /private/var/folders or /private/tmp so tools like pytest can walk
    # upward without exposing sibling entries or directory listings of $TMPDIR.
    _tmp_ancestors: List[str] = []
    for _tbase in (cwd.resolve(), private_tmp.resolve() if private_tmp is not None else None):
        if _tbase is None:
            continue
        _cur = _tbase.parent
        while _cur != _cur.parent and any(
            str(_cur).startswith(p) for p in ("/private/var/folders", "/var/folders", "/private/tmp", "/tmp")  # noqa: S108 -- sandbox tmp-ancestor detection, not file creation
        ):
            _sc = str(_cur)
            if _sc not in _tmp_ancestors:
                _tmp_ancestors.append(_sc)
            _cur = _cur.parent
    if _tmp_ancestors:
        lines.append("(allow file-read-metadata")
        for _anc in _tmp_ancestors:
            lines.append(f'    (literal "{sbpl_escape(_anc)}")')
        lines.append(")")

    if not network:
        lines += [
            "",
            ";; ---- deny network ----",
            "(deny network*)",
        ]
    lines += [
        "",
        ";; ---- specific read-only dirs ----",
    ]
    for d in ("/usr", "/bin", "/sbin", "/System", "/Library"):
        if Path(d).exists():
            lines.append(f'(allow file-read* (subpath "{d}"))')

    # H-11: Deny reads of host $HOME by default so arbitrary personal files
    # are not exposed under `(allow default)`. Re-allow strictly ancestor
    # traversal metadata plus cwd, private_tmp, and active Python prefixes.
    home_dir = Path.home()
    try:
        home_res = home_dir.resolve()
    except Exception:
        home_res = home_dir
    cwd_res = cwd.resolve()
    if cwd_res != home_res:
        home_deny_paths: List[str] = [str(home_res)]
        if str(home_dir) != str(home_res):
            home_deny_paths.append(str(home_dir))
        lines += ["", ";; ---- deny host $HOME reads by default (H-11) ----"]
        lines.append("(deny file-read*")
        for hp in home_deny_paths:
            lines.append(f'    (subpath "{sbpl_escape(hp)}")')
        lines.append(")")

        meta_literals: List[str] = []
        read_subpaths: List[str] = [str(cwd_res)]
        if private_tmp is not None:
            read_subpaths.append(str(private_tmp.resolve()))
        for py_root in (
            sys.prefix,
            sys.base_prefix,
            sys.exec_prefix,
            str(Path(sys.executable).resolve().parent.parent),
            str(Path(__file__).resolve().parents[1] / "config" / "packs"),
        ):
            try:
                pr = Path(py_root).resolve()
                # S-H2: Never re-allow all of $HOME if Python lives at ~/bin/python3
                if pr.exists() and pr != home_res and pr.is_relative_to(home_res):
                    s_pr = str(pr)
                    if s_pr not in read_subpaths:
                        read_subpaths.append(s_pr)
            except Exception:
                continue

        for target_str in read_subpaths:
            try:
                tp = Path(target_str).resolve()
                if tp.is_relative_to(home_res):
                    cur = tp.parent
                    while True:
                        sc = str(cur)
                        if sc not in meta_literals:
                            meta_literals.append(sc)
                        if cur == home_res or cur == cur.parent:
                            break
                        cur = cur.parent
            except Exception:
                continue

        if meta_literals:
            lines.append("(allow file-read-metadata")
            for ml in meta_literals:
                lines.append(f'    (literal "{sbpl_escape(ml)}")')
            lines.append(")")
        lines.append("(allow file-read*")
        for rp in read_subpaths:
            lines.append(f'    (subpath "{sbpl_escape(rp)}")')
        lines.append(")")

    # TASK-31: SBPL uses last-match-wins — deny credential dirs AFTER broad allows,
    # and place explicit --sandbox-expose allows AFTER the deny block.
    masked_dirs, exposed_dirs = resolve_masked_fn(
        cwd, sandbox_expose=sandbox_expose, only_existing=False
    )
    masked_files = [home_dir / rel for rel in masked_home_files]
    if masked_dirs or masked_files:
        lines += ["", ";; ---- mask host credential directories & dotfiles (last-match-wins) ----"]
        lines.append("(deny file-read*")
        for mdir in masked_dirs:
            lines.append(f'    (subpath "{sbpl_escape(str(mdir))}")')
        for mfile in masked_files:
            lines.append(f'    (literal "{sbpl_escape(str(mfile))}")')
        lines.append(")")
    if exposed_dirs:
        lines += ["", ";; ---- explicit --sandbox-expose overrides ----"]
        lines.append("(allow file-read*")
        for edir in exposed_dirs:
            lines.append(f'    (subpath "{sbpl_escape(str(edir))}")')
        lines.append(")")

    if level == "full":
        lines += [
            "",
            ";; ---- full mode extras ----",
            "(deny process-fork)",
        ]
    git = git_folder.protected(cwd)
    if git is not None:  # the last rule wins
        lines += ["", ";; ---- the Git folder is read-only ----", f'(deny file-write* (subpath "{sbpl_escape(str(git))}"))']
    return "\n".join(lines)


def write_sandbox_exc_profile(profile_content: str) -> str:
    """Write a temporary ``.sb`` profile file and return its path."""
    fd, path = tempfile.mkstemp(suffix=".sb", prefix="codingagent-sandbox-")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(profile_content)
    except Exception:
        os.close(fd)
        raise
    return path
