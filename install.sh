#!/bin/sh
# Installs CodingAgent for this user, or updates it. No admin rights.
#
#   curl -LsSf https://raw.githubusercontent.com/tann200/CodingAgent/main/install.sh | sh
#
# It uses uv (https://docs.astral.sh/uv/), which also brings the right Python.
# With a file it installs that package:  CODINGAGENT_PACKAGE=./codingagent-0.1.0-py3-none-any.whl sh install.sh
set -eu

say() { printf '%s\n' "$*"; }
stop() { printf 'CodingAgent was not installed: %s\n' "$*" >&2; exit 1; }

sum_of() {
    if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1" | cut -d' ' -f1
    elif command -v shasum >/dev/null 2>&1; then shasum -a 256 "$1" | cut -d' ' -f1
    else stop "sha256sum and shasum are both missing, so the package cannot be checked"; fi
}

main() {
    repository=https://github.com/tann200/CodingAgent
    command -v curl >/dev/null 2>&1 || stop "curl is missing"
    PATH="${XDG_BIN_HOME:-$HOME/.local/bin}:$HOME/.local/bin:$HOME/.cargo/bin:$PATH"; export PATH

    folder=$(mktemp -d)
    trap 'rm -rf "$folder"' EXIT

    package=${CODINGAGENT_PACKAGE:-}
    if [ -z "$package" ]; then
        # Without a release this leads to the list of releases.
        latest=$(curl -fsSLI -o /dev/null -w '%{url_effective}' "$repository/releases/latest") || stop "github.com does not answer"
        case "$latest" in
            */releases/tag/v[0-9]*)
                version=${latest##*/v}
                name="codingagent-$version-py3-none-any.whl"
                say "Installing CodingAgent $version for this user."
                curl -fsSL -o "$folder/$name" "$repository/releases/download/v$version/$name" || stop "the package could not be downloaded"
                curl -fsSL -o "$folder/sums" "$repository/releases/download/v$version/SHA256SUMS" || stop "the list of sums could not be downloaded"
                wanted=$(awk -v name="$name" '{ sub(/^\*/, "", $2); if ($2 == name) print $1 }' "$folder/sums")
                [ -n "$wanted" ] && [ "$(sum_of "$folder/$name")" = "$wanted" ] || stop "the package is not the one that was published"
                package="$folder/$name" ;;
            *)
                say "There is no release yet: installing the current state of the main branch for this user."
                package="$repository/archive/refs/heads/main.zip" ;;
        esac
    fi

    if ! command -v uv >/dev/null 2>&1; then
        say "uv is missing. Getting it from its makers, https://astral.sh/uv"
        curl -LsSf -o "$folder/uv.sh" https://astral.sh/uv/install.sh || stop "uv could not be downloaded"
        sh "$folder/uv.sh" || stop "uv could not be installed"
        command -v uv >/dev/null 2>&1 || stop "uv was installed, but it is not found. Open a new terminal and try again"
    fi

    uv tool install --force "$package" || stop "uv says why above"
    program="$(uv tool dir --bin)/codingagent"
    "$program" --version || stop "it does not start"
    uv tool update-shell >/dev/null 2>&1 || true
    say ""
    say "Done. Open a new terminal, go to your project, and type: codingagent"
    say "Update: codingagent upgrade    Remove: uv tool uninstall codingagent"
}

main "$@"
