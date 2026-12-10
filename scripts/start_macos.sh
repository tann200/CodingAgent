#!/usr/bin/env bash
# CodingAgent macOS startup script.
#
# Bootstraps a Python 3.11+ virtualenv in <repo>/.venv (using `uv` if present,
# otherwise standard `python3 -m venv` + `pip`), keeps dependencies synced with
# pyproject.toml, and launches CodingAgent from the caller's working directory.
#
# Usage:
#   ./scripts/start_macos.sh                          # Launch interactive TUI
#   ./scripts/start_macos.sh --task "Inspect repo"    # Run headless task
#   ./scripts/start_macos.sh doctor                   # Run provider diagnostics
#   CODINGAGENT_REINSTALL=1 ./scripts/start_macos.sh  # Force dependency reinstall
#   CODINGAGENT_BOOTSTRAP_ONLY=1 ./scripts/start_macos.sh  # Setup venv without launching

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

if [ "$(uname -s)" != "Darwin" ]; then
  echo "[codingagent] warning: start_macos.sh is intended for macOS (detected $(uname -s)); continuing anyway." >&2
fi

# Ensure Homebrew paths are searched for Python 3.11+ on Apple Silicon and Intel Macs.
for _brew_bin in /opt/homebrew/bin /usr/local/bin; do
  if [ -d "$_brew_bin" ] && [[ ":$PATH:" != *":$_brew_bin:"* ]]; then
    PATH="$_brew_bin:$PATH"
  fi
done
export PATH

# Ensure UTF-8 locale so Textual TUI glyphs render cleanly.
if [ -z "${LANG:-}" ] && [ -z "${LC_ALL:-}" ]; then
  export LANG="en_US.UTF-8"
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
  shasum -a 256 "$REPO_ROOT/pyproject.toml" 2>/dev/null | awk '{print $1}'
}

_bootstrap_venv() {
  local py_bin
  if ! py_bin="$(_find_python)"; then
    cat >&2 <<'EOF'
[codingagent] error: Python 3.11 or newer is required on macOS.
Install via Homebrew or python.org:
  brew install python@3.12
Then re-run ./scripts/start_macos.sh
EOF
    exit 1
  fi

  local need_install=0
  if [ ! -x "$VENV_DIR/bin/python" ]; then
    echo "[codingagent] Creating virtual environment at $VENV_DIR using $py_bin ..." >&2
    if command -v uv >/dev/null 2>&1; then
      uv venv --python "$py_bin" "$VENV_DIR" >&2
    else
      "$py_bin" -m venv "$VENV_DIR" >&2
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

if [ ! -x /usr/bin/sandbox-exec ] && [ "${CODINGAGENT_SANDBOX_ALLOW_UNENFORCED:-0}" != "1" ]; then
  echo "[codingagent] note: /usr/bin/sandbox-exec not found; shell commands fail closed unless CODINGAGENT_SANDBOX_ALLOW_UNENFORCED=1." >&2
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
