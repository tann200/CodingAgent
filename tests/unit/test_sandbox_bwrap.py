import subprocess


from src.tools import sandbox


def test_build_bwrap_args_basic(tmp_path, monkeypatch):
    # Ensure predictable bwrap binary path for the test
    monkeypatch.setattr(sandbox, "_BWRAP_PATH", "/usr/bin/bwrap", raising=False)

    cwd = tmp_path
    extra = str(tmp_path / "extra")
    args = sandbox._build_bwrap_args(cwd, "workspace", extra_writable_dirs=[extra])

    # first element should be the bwrap path we set
    assert args[0] == "/usr/bin/bwrap"
    # ensure die-with-parent present
    assert "--die-with-parent" in args
    # working directory should be mounted and chdir present
    cwd_str = str(cwd.resolve())
    assert "--bind" in args or "--ro-bind" in args
    assert cwd_str in args
    assert "--chdir" in args
    assert args[args.index("--chdir") + 1] == cwd_str


def test_run_sandboxed_network_flag(monkeypatch, tmp_path):
    # Simulate that bwrap is available
    monkeypatch.setattr(sandbox, "_BWRAP_AVAILABLE", True, raising=False)
    monkeypatch.setattr(sandbox, "_BWRAP_PATH", "/usr/bin/bwrap", raising=False)

    captured = {}

    def fake_run(cmd, cwd=None, timeout=None, **kwargs):
        captured["cmd"] = cmd
        return subprocess.CompletedProcess(cmd, 0)

    # Patch subprocess.run used inside the sandbox module
    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)

    # network disabled: expect --unshare-net in the bwrap prefix
    sandbox.run_sandboxed(["/bin/true"], tmp_path, network=False)
    assert any(x == "--unshare-net" for x in captured["cmd"])

    # network enabled: expect --unshare-net removed from prefix
    sandbox.run_sandboxed(["/bin/true"], tmp_path, network=True)
    assert not any(x == "--unshare-net" for x in captured["cmd"])


def test_bwrap_mounts_private_tmpfs_tmp(monkeypatch, tmp_path):
    monkeypatch.setattr(sandbox, "_BWRAP_PATH", "/usr/bin/bwrap", raising=False)
    args = sandbox._build_bwrap_args(tmp_path, "workspace")
    assert "--tmpfs" in args
    idx = args.index("--tmpfs")
    assert args[idx + 1] == "/tmp"
    # Writable host /tmp bind mount must NOT be used
    for i, a in enumerate(args[:-1]):
        if a == "--bind" and args[i + 1] == "/tmp":
            assert False, "Found --bind /tmp, must use private --tmpfs /tmp"


def test_run_sandboxed_refuses_when_bwrap_missing_by_default(monkeypatch, tmp_path):
    # Simulate bwrap, sandbox-exec, and Windows Job Object not available, no opt-out set
    monkeypatch.setattr(sandbox, "_BWRAP_AVAILABLE", False, raising=False)
    monkeypatch.setattr(sandbox, "_bwrap_available", lambda: False)
    monkeypatch.setattr(sandbox, "_sandbox_exec_available", lambda: False)
    monkeypatch.setattr("src.tools._sandbox_windows.windows_sandbox_available", lambda: False)
    monkeypatch.setattr(sandbox, "_allow_unenforced", lambda: False)

    import pytest
    with pytest.raises(RuntimeError, match="no sandbox backend is available"):
        sandbox.run_sandboxed(["echo", "hi"], tmp_path)


def test_run_sandboxed_fallback_when_bwrap_missing(monkeypatch, tmp_path):
    # Simulate no sandbox backend available, explicit opt-out is set
    monkeypatch.setattr(sandbox, "_BWRAP_AVAILABLE", False, raising=False)
    monkeypatch.setattr(sandbox, "_bwrap_available", lambda: False)
    monkeypatch.setattr(sandbox, "_sandbox_exec_available", lambda: False)
    monkeypatch.setattr("src.tools._sandbox_windows.windows_sandbox_available", lambda: False)
    monkeypatch.setenv("CODINGAGENT_SANDBOX_ALLOW_UNENFORCED", "1")
    monkeypatch.setattr(sandbox, "_allow_unenforced", lambda: True)

    captured = {}

    def fake_run(cmd, cwd=None, timeout=None, **kwargs):
        captured["cmd"] = cmd
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)

    # When explicit opt-out is set, run_sandboxed calls subprocess.run with the
    # original command (not prefixed with bwrap args)
    sandbox.run_sandboxed(["echo", "hi"], tmp_path)
    assert captured["cmd"] == ["echo", "hi"]
