#!/usr/bin/env bash
# CodingAgent generic Linux startup script (Debian/Ubuntu, Fedora/RHEL, Arch, Alpine, WSL2).
#
# Bootstraps a Python 3.11+ virtualenv in <repo>/.venv (using `uv` if present,
# otherwise standard `python3 -m venv` + `pip`), keeps dependencies synced with
# pyproject.toml, and launches CodingAgent from the caller's working directory.
#
# Usage:
#   ./scripts/start_linux.sh                          # Launch interactive TUI
#   ./scripts/start_linux.sh --task "Inspect repo"    # Run headless task
#   ./scripts/start_linux.sh security all             # Run security scan
#   CODINGAGENT_REINSTALL=1 ./scripts/start_linux.sh  # Force dependency reinstall
#   CODINGAGENT_BOOTSTRAP_ONLY=1 ./scripts/start_linux.sh  # Setup venv without launching

set -euo pipefail

# Resolve repository root even when invoked via symlink or from another directory.
SCRIPT_SOURCE="${BASH_SOURCE[0]}"
while [ -L "$SCRIPT_SOURCE" ]; do
  SCRIPT_DIR="$(cd -P "$(dirname "$SCRIPT_SOURCE")" && pwd)"
  SCRIPT_SOURCE="$(readlink "$SCRIPT_SOURCE")"
  [[ "$SCRIPT_SOURCE" != /* ]] && SCRIPT_SOURCE="$SCRIPT_DIR/$SCRIPT_SOURCE"
done
SCRIPT_DIR="$(cd -P "$(dirname "$SCRIPT_SOURCE")" && pwd)"
REPO_ROOT="$(cd -P "$SCRIPT_DIR/.." && pwd)"
VENV_DIR="$REPO_ROOT/.venv"
STAMP_FILE="$VENV_DIR/.codingagent_deps_stamp"

if [ "$(uname -s)" != "Linux" ]; then
  echo "[codingagent] warning: start_linux.sh is intended for Linux (detected $(uname -s)); continuing anyway." >&2
fi

# Include standard user-local bin dirs (for uv, pipx, pyenv shims).
for _user_bin in "$HOME/.local/bin" "$HOME/.cargo/bin"; do
  if [ -d "$_user_bin" ] && [[ ":$PATH:" != *":$_user_bin:"* ]]; then
    PATH="$_user_bin:$PATH"
  fi
done
export PATH

# Ensure sane UTF-8 locale and color terminal defaults across generic Linux / SSH environments.
if [ -z "${LANG:-}" ] && [ -z "${LC_ALL:-}" ]; then
  export LANG="C.UTF-8"
fi
if [ -z "${TERM:-}" ] || [ "${TERM:-}" = "dumb" ]; then
  export TERM="xterm-256color"
fi
export PYTHONUTF8="${PYTHONUTF8:-1}"

_check_python_311() {
  local py="$1"
  command -v "$py" >/dev/null 2>&1 || return 1
  "$py" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)' >/dev/null 2>&1
}

_find_python() {
  if [ -n "${CODINGAGENT_PYTHON:-}" ]; then
    if _check_python_311 "$CODINGAGENT_PYTHON"; then
      printf '%s\n' "$CODINGAGENT_PYTHON"
      return 0
    fi
    echo "[codingagent] error: CODINGAGENT_PYTHON='$CODINGAGENT_PYTHON' is not a valid Python 3.11+ interpreter." >&2
    return 1
  fi
  local candidate
  for candidate in python3.13 python3.12 python3.11 python3; do
    if _check_python_311 "$candidate"; then
      command -v "$candidate"
      return 0
    fi
  done
  return 1
}

_pyproject_hash() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$REPO_ROOT/pyproject.toml" 2>/dev/null | awk '{print $1}'
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$REPO_ROOT/pyproject.toml" 2>/dev/null | awk '{print $1}'
  else
    "$VENV_DIR/bin/python" -c 'import hashlib, pathlib, sys; print(hashlib.sha256(pathlib.Path(sys.argv[1]).read_bytes()).hexdigest())' "$REPO_ROOT/pyproject.toml" 2>/dev/null || true
  fi
}

_bootstrap_venv() {
  local py_bin
  if ! py_bin="$(_find_python)"; then
    cat >&2 <<'EOF'
[codingagent] error: Python 3.11 or newer is required on Linux.
Install Python 3.11+ with your distribution package manager, for example:
  Debian/Ubuntu: sudo apt update && sudo apt install -y python3.12 python3.12-venv bubblewrap
  Fedora/RHEL:   sudo dnf install -y python3.12 bubblewrap
  Arch Linux:    sudo pacman -S python bubblewrap
  Alpine Linux:  sudo apk add python3 py3-pip bubblewrap
Then re-run ./scripts/start_linux.sh
EOF
    exit 1
  fi

  local need_install=0
  if [ ! -x "$VENV_DIR/bin/python" ]; then
    echo "[codingagent] Creating virtual environment at $VENV_DIR using $py_bin ..." >&2
    if command -v uv >/dev/null 2>&1; then
      uv venv --python "$py_bin" "$VENV_DIR" >&2
    else
      if ! "$py_bin" -m venv "$VENV_DIR" >&2; then
        echo "[codingagent] error: failed to create virtualenv. On Debian/Ubuntu install 'python3-venv' (e.g. sudo apt install python3-venv)." >&2
        rm -rf "$VENV_DIR"
        exit 1
      fi
    fi
    need_install=1
  fi

  local target_hash=""
  target_hash="$(_pyproject_hash || true)"
  local current_hash=""
  [ -f "$STAMP_FILE" ] && current_hash="$(cat "$STAMP_FILE" 2>/dev/null || true)"

  if [ "${CODINGAGENT_REINSTALL:-0}" = "1" ] || [ "$need_install" = "1" ] || [ ! -x "$VENV_DIR/bin/codingagent" ] || [ "$target_hash" != "$current_hash" ]; then
    echo "[codingagent] Installing CodingAgent dependencies from pyproject.toml ..." >&2
    if command -v uv >/dev/null 2>&1; then
      uv pip install --python "$VENV_DIR/bin/python" -e "$REPO_ROOT" >&2
    else
      "$VENV_DIR/bin/python" -m pip install --upgrade pip >/dev/null 2>&1 || true
      "$VENV_DIR/bin/python" -m pip install -e "$REPO_ROOT" >&2
    fi
    if [ -n "$target_hash" ]; then
      printf '%s\n' "$target_hash" >"$STAMP_FILE"
    fi
  fi
}

_bootstrap_venv

if ! command -v bwrap >/dev/null 2>&1 && [ "${CODINGAGENT_SANDBOX_ALLOW_UNENFORCED:-0}" != "1" ]; then
  echo "[codingagent] tip: 'bwrap' (bubblewrap) was not found on PATH; shell tools fail closed until bubblewrap is installed or CODINGAGENT_SANDBOX_ALLOW_UNENFORCED=1 is set." >&2
fi

if [ "${CODINGAGENT_BOOTSTRAP_ONLY:-0}" = "1" ]; then
  echo "[codingagent] Bootstrap complete: $VENV_DIR/bin/codingagent"
  exit 0
fi

# Preserve the caller's working directory and replace this shell for clean signal forwarding.
if [ -x "$VENV_DIR/bin/codingagent" ]; then
  exec "$VENV_DIR/bin/codingagent" "$@"
fi
export PYTHONPATH="$REPO_ROOT${PYTHONPATH:+:$PYTHONPATH}"
exec "$VENV_DIR/bin/python" -m src.main "$@"
