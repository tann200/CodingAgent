"""Universal Secret Detection and Redaction.

Detects and redacts credentials, API keys, private keys, authentication tokens,
passwords, and database connection strings before they reach prompts, traces,
logs, session stores, events, or client responses.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, List, Optional, Set, Union

REDACTED_PLACEHOLDER = "[REDACTED]"

# Specific known provider token patterns
_PROVIDER_SECRET_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    # OpenAI, Anthropic, OpenRouter & generic sk- tokens
    (re.compile(r"\bsk-proj-[a-zA-Z0-9_\-]{30,}\b"), "openai_proj_api_key"),
    (re.compile(r"\bsk-ant-[a-zA-Z0-9_\-]{30,}\b"), "anthropic_api_key"),
    (re.compile(r"\bsk-or-v1-[a-zA-Z0-9_\-]{20,}\b"), "openrouter_api_key"),
    (re.compile(r"\bsk-svcacct-[a-zA-Z0-9_\-]{20,}\b"), "openai_svcacct_key"),
    (re.compile(r"\bsk-[a-zA-Z0-9]{20,}\b"), "openai_api_key"),
    # NVIDIA NIM, Groq, HuggingFace, GitLab, NPM, PyPI, Perplexity
    (re.compile(r"\bnvapi-[A-Za-z0-9_\-]{20,}\b"), "nvidia_api_key"),
    (re.compile(r"\bgsk_[A-Za-z0-9]{20,}\b"), "groq_api_key"),
    (re.compile(r"\bhf_[A-Za-z0-9]{20,}\b"), "huggingface_token"),
    (re.compile(r"\bglpat-[A-Za-z0-9_\-]{20,}\b"), "gitlab_token"),
    (re.compile(r"\bnpm_[A-Za-z0-9]{20,}\b"), "npm_token"),
    (re.compile(r"\bpypi-[A-Za-z0-9_\-]{30,}\b"), "pypi_token"),
    (re.compile(r"\bpplx-[A-Za-z0-9]{20,}\b"), "perplexity_api_key"),
    # Google API Key
    (re.compile(r"\bAIza[0-9A-Za-z_-]{32,45}\b"), "google_api_key"),
    # GitHub Personal Access Tokens and other GitHub tokens
    (re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9_]{36,}\b"), "github_token"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{60,}\b"), "github_pat"),
    # AWS Access Key ID
    (re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), "aws_access_key"),
    # Slack tokens (including multi-segment xoxb-...-...-...)
    (re.compile(r"\bxox[baprs]-[0-9a-zA-Z\-]{10,128}\b"), "slack_token"),
    # Stripe keys
    (re.compile(r"\b(?:sk|pk)_(?:live|test)_[0-9a-zA-Z]{24,}\b"), "stripe_key"),
    # Standalone JWTs (header.payload.signature)
    (re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b"), "jwt_token"),
    # Bearer & Basic auth tokens (including standard base64 +, /, =)
    (re.compile(r"(?i)(\bBearer\s+)[a-zA-Z0-9_\-\.\+/=]{20,}"), "bearer_token"),
    # Base64 of "user:password" always mixes in capitals, digits or signs; "basic interpolation" does not.
    (re.compile(r"((?i:\bBasic\s+))(?=[a-zA-Z0-9+/]+[A-Z0-9+/=])[a-zA-Z0-9\+/=]{12,}"), "basic_auth"),
]

# Multi-line Private Keys (RSA, DSA, EC, OPENSSH, PGP — including truncated header-only blocks)
_PRIVATE_KEY_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(
            r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----[\s\S]*?(?:-----END (?:[A-Z0-9 ]+ )?PRIVATE KEY-----|\Z)"
        ),
        "private_key",
    ),
    (
        re.compile(
            r"-----BEGIN OPENSSH PRIVATE KEY-----[\s\S]*?(?:-----END OPENSSH PRIVATE KEY-----|\Z)"
        ),
        "openssh_private_key",
    ),
    (
        re.compile(
            r"-----BEGIN PGP PRIVATE KEY BLOCK-----[\s\S]*?(?:-----END PGP PRIVATE KEY BLOCK-----|\Z)"
        ),
        "pgp_private_key",
    ),
]

# Database / Protocol URI with embedded credentials (e.g. postgres://user:password@host)
# Bounded scheme prefix length {0,31} prevents catastrophic backtracking (ReDoS) on large payloads.
_URI_PASSWORD_PATTERN = re.compile(
    r"([a-zA-Z][a-zA-Z0-9+.-]{0,31}://[^:\s@]*)?:([^@\s]+)@([^\s/]+)"
)

#: ``path/file.py:12:`` before an ``@`` is a search hit in code, not ``user:password@host``.
_SEARCH_HIT = re.compile(r"(?:[^@\s:]*[\\/][^@\s:]*\.\w{1,8}[:-])?\d{1,7}[:-]")
_ENDS_WITH_FILE = re.compile(r"\.\w{1,8}$")

# Key-Value assignments in environment files, config files, JSON, YAML
# Matches: API_KEY="xyz", "api_key": "xyz", password: 'xyz', token = xyz
_KV_SECRET_PATTERN = re.compile(
    r"(?i)(['\"]?)\b([a-z0-9_-]*?(?:api[_-]?key|secret[_-]?key|secret|password|passwd|pwd|token|auth[_-]?token|access[_-]?token|access[_-]?key|client[_-]?secret|private[_-]?key|signing[_-]?key|encryption[_-]?key))\b\1"
    r"(\s*[:=]\s*)"
    r"(['\"]?)([^\s'\",}\]]{8,})\4"
)

# Sensitive dictionary/mapping key names whose string values should always be redacted
SENSITIVE_KEY_NAMES: Set[str] = {
    "password",
    "passwd",
    "pwd",
    "secret",
    "api_key",
    "apikey",
    "access_token",
    "auth_token",
    "client_secret",
    "private_key",
    "refresh_token",
    "id_token",
    "token",
    "authorization",
    "proxy_authorization",
    "x_api_key",
    "cookie",
    "set_cookie",
    "credential",
    "credentials",
    "jwt",
    "bearer",
}

_SENSITIVE_KEY_SUFFIXES: tuple[str, ...] = (
    "_api_key",
    "_apikey",
    "_secret",
    "_secret_key",
    "_password",
    "_passwd",
    "_token",
    "_private_key",
    "_access_key",
    "_signing_key",
    "_encryption_key",
    "_authorization",
)


def _is_sensitive_key_name(k_norm: str) -> bool:
    if not k_norm:
        return False
    if k_norm in SENSITIVE_KEY_NAMES:
        return True
    return k_norm.endswith(_SENSITIVE_KEY_SUFFIXES)

# Protected secret directory names
SECRET_DIR_NAMES: Set[str] = {
    ".ssh",
    ".aws",
    ".gnupg",
    ".kube",
    ".docker",
    ".azure",
    ".claude",
    ".codex",
}

# Explicit doc/public allowlist that must stay readable
_SAFE_DOC_VARIANTS: Set[str] = {
    ".env.example",
    ".env.sample",
    ".env.template",
}

# Protected secret file names
SECRET_FILE_NAMES: Set[str] = {
    ".env",
    ".netrc",
    ".pgpass",
    ".pypirc",
    ".npmrc",
    ".my.cnf",
    ".git-credentials",
    ".bash_history",
    ".zsh_history",
    ".psql_history",
    ".python_history",
    ".node_repl_history",
    "fish_history",
    "id_rsa",
    "id_ed25519",
    "id_ecdsa",
    "id_dsa",
    "authorized_keys",
    "known_hosts",
    "credentials.json",
    "service-account.json",
    "client_secret.json",
    "token.json",
    "logins.json",
    "key4.db",
    "cert9.db",
}

# Protected secret file extensions
SECRET_EXTENSIONS: Set[str] = {
    ".pem",
    ".key",
    ".pkcs12",
    ".p12",
    ".pfx",
    ".jks",
    ".keystore",
}

# Browser profile directory markers paired with credential stores
_BROWSER_PROFILE_MARKERS: Set[str] = {
    "google/chrome",
    "chromium",
    "firefox/profiles",
    "arc/user data",
    "brave-browser",
    "microsoft edge",
}
_BROWSER_SECRET_FILES: Set[str] = {
    "cookies",
    "login data",
    "web data",
    "local state",
    "logins.json",
    "key4.db",
    "cert9.db",
}

# Negated glob patterns appended after model globs in grep/ripgrep searches
SECRET_SEARCH_EXCLUDE_GLOBS: tuple[str, ...] = (
    ".env",
    ".env.local",
    ".env.production",
    ".env.staging",
    ".env.development",
    ".env.secret",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "*.jks",
    "*.keystore",
    ".netrc",
    ".pgpass",
    ".pypirc",
    ".npmrc",
    ".my.cnf",
    ".git-credentials",
    ".bash_history",
    ".zsh_history",
    ".psql_history",
    ".python_history",
    ".node_repl_history",
    "fish_history",
    "id_rsa",
    "id_ed25519",
    "id_ecdsa",
    "id_dsa",
    "*-service-account*.json",
    "firebase-adminsdk-*.json",
    "client_secret*.json",
)

SECRET_SEARCH_EXCLUDE_DIRS: tuple[str, ...] = (
    ".ssh",
    ".aws",
    ".gnupg",
    ".kube",
    ".docker",
    ".azure",
    ".claude",
    ".codex",
    ".git",
)


def is_git_internals_path(
    path: Union[str, Path, None],
    *,
    for_write: bool = False,
) -> bool:
    """Return True if *path* targets protected git internal files/directories.

    - ``for_write=True``: blocks ALL mutations under ``.git/**`` (or ``.git`` file).
    - ``for_write=False``: blocks reads of ``.git/config``, ``.git/credentials``,
      ``.git/hooks/**``, ``.git/modules/**/config``, and ``.git-credentials``.
    """
    if not path:
        return False
    p = Path(path)
    parts_low = [part.lower() for part in p.parts]
    name_low = p.name.lower()

    if name_low == ".git-credentials":
        return True

    if ".git" not in parts_low:
        return False

    git_idx = parts_low.index(".git")
    subparts = parts_low[git_idx + 1 :]
    if for_write:
        return True
    if not subparts:
        return False
    first = subparts[0]
    if first in ("config", "credentials", "hooks"):
        return True
    if first == "modules" and subparts[-1] == "config":
        return True
    if first == "worktrees" and subparts[-1] in ("config", "credentials"):
        return True
    return False


def is_secret_path(path: Union[str, Path, None]) -> bool:
    """Determine whether a given path points to a secret-bearing file or credential."""
    if not path:
        return False
    path_obj = Path(path)
    name = path_obj.name.lower()
    norm_str = str(path_obj).replace("\\", "/").lower()

    # 0. Explicit doc-variant & public-key allowlist (never secret unless inside a secret dir for non-pub)
    if name in _SAFE_DOC_VARIANTS:
        return False
    if name.endswith(".pub") and not any(
        d in {part.lower() for part in path_obj.parts}
        for d in (".aws", ".gnupg", ".kube", ".docker", ".azure")
    ):
        return False

    # 0b. Block internal rollback snapshot storage (may contain unredacted snapshots)
    parts_low = [part.lower() for part in path_obj.parts]
    for idx in range(len(parts_low) - 1):
        if parts_low[idx] == ".codingagent" and parts_low[idx + 1] == "snapshots":
            return True

    # 1. Exact secret filenames
    if name in SECRET_FILE_NAMES or path_obj.name in SECRET_FILE_NAMES:
        return True

    # 2. .env files (.env, .env.local, .env.production, etc., except allowlisted doc variants)
    if name.startswith(".env") and name not in _SAFE_DOC_VARIANTS:
        return True

    # 3. Secret extensions (.pem, .key, etc.)
    if path_obj.suffix.lower() in SECRET_EXTENSIONS:
        return True

    # 4. Check directory components (.ssh/, .aws/, .claude/, .codex/, etc.)
    parts = {part.lower() for part in path_obj.parts}
    if any(secret_dir in parts for secret_dir in SECRET_DIR_NAMES):
        return True

    # 5. Browser credential stores
    if name in _BROWSER_SECRET_FILES and any(m in norm_str for m in _BROWSER_PROFILE_MARKERS):
        return True

    # 6. Sensitive token/credential/key patterns
    # Extension-less id_* private keys (e.g. id_rsa, id_ed25519, id_work)
    if name.startswith("id_") and "." not in name:
        return True
    if (
        name.startswith("id_rsa")
        or name.startswith("id_ed25519")
        or "client_secret" in name
        or "service_account" in name
        or "service-account" in name
        or name.startswith("firebase-adminsdk-")
    ):
        return True

    return False


#: ``email:ann@example.com`` is an address, not ``user:password@host``.
_MAIL_KEY = re.compile(r"(?i)\b(?:e?mail\w*|mailto|from|to|cc|bcc|sips?)$")
_CALL_OR_ITEM = re.compile(r"[A-Za-z_$][\w$.]*[(\[<].*")
_MEMBER = re.compile(r"[A-Za-z_$][A-Za-z_$]*(?:\??\.[A-Za-z_$#][A-Za-z_$]*)+")
_SECRET_WORD = re.compile(r"(?i)key|secret|password|passwd|pwd|token")
_PLAIN_NAME = re.compile(r"[A-Za-z_$][A-Za-z_$]*")


def _is_no_uri(match: "re.Match[str]") -> bool:
    """Without a scheme, text with quotes or brackets before an ``@`` is code or JSON."""
    if match.group(1):
        return False
    before = match.string[max(0, match.start() - 20) : match.start()]
    return _is_search_hit(match) or bool(re.search(r"[\"'`,;(){}<>]", match.group(2))) or bool(_MAIL_KEY.search(before))


def _is_code(match: "re.Match[str]") -> bool:
    """``password = values.password`` and ``token: newToken,`` name a value, they hold none."""
    key, sign, mark, value = match.group(2, 3, 4, 5)
    if mark or (sign == "=" and key.isupper()):  # in quotes, or a line of an environment file
        return False
    after = match.string[match.end() : match.end() + 1]
    value = value.rstrip(";)")
    if _CALL_OR_ITEM.fullmatch(match.group(5)):
        return True
    ends = after in (",", "}") or value != match.group(5)
    if _MEMBER.fullmatch(value):
        return ends or "=" in sign or bool(_SECRET_WORD.search(value))
    return bool(_PLAIN_NAME.fullmatch(value)) and (ends or sign in (" = ", " := ", " == ", " === "))


def _hide_value(match: "re.Match[str]", replacement: str) -> str:
    if _is_code(match):
        return match.group(0)
    quote, key, sign, mark = match.group(1), match.group(2), match.group(3), match.group(4)
    return f"{quote}{key}{quote}{sign}{mark}{replacement}{mark}"


def _is_search_hit(match: "re.Match[str]") -> bool:
    """True when a scheme-less URI match is ``<file>:<line>:`` from a search."""
    if match.group(1) or not _SEARCH_HIT.fullmatch(match.group(2)):
        return False
    before = match.string[max(0, match.start() - 40) : match.start()]
    # Either the path is inside the match (after ``C:``) or it ends right before it.
    return bool(_ENDS_WITH_FILE.search(before)) or bool(
        re.search(r"(?:^|[^A-Za-z0-9])[A-Za-z]$", before) and re.search(r"[\\/]", match.group(2))
    )


def _redact_json_text(text: str, replacement: str) -> Optional[str]:
    """Redact inside the values of a JSON document; None when *text* is not one.

    In JSON text a line break is the two characters ``\\n``.  The patterns took
    them for part of a value and removed the following lines of code (FA26-37).
    """
    if text[:1] not in "{[" or "\n" in text:  # a formatted file keeps its layout
        return None
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        return None

    def walk(value: Any, key: str = "") -> Any:
        if isinstance(value, dict):
            return {redact_secrets(k, replacement): walk(v, k) for k, v in value.items()}
        if isinstance(value, list):
            return [walk(item, key) for item in value]
        if value is None or isinstance(value, bool):
            return value
        plain = str(value)
        if plain.strip() and isinstance(value, str) and _is_sensitive_key_name(key.lower().replace("-", "_").strip()):
            return replacement
        if key and _KV_SECRET_PATTERN.match(f"{key}={plain}"):
            return replacement
        return redact_secrets(value, replacement) if isinstance(value, str) else value

    try:
        clean = walk(data)
        return text if clean == data else json.dumps(clean, ensure_ascii=False)
    except (ValueError, RecursionError):
        return None


def detect_secrets(text: str) -> List[str]:
    """Return a list of detected secret types in text."""
    if not text or not isinstance(text, str):
        return []
    findings: List[str] = []
    for pattern, label in _PRIVATE_KEY_PATTERNS:
        if pattern.search(text):
            findings.append(label)
    if "@" in text and ":" in text and any(
        not _is_no_uri(m) for m in _URI_PASSWORD_PATTERN.finditer(text)
    ):
        findings.append("uri_password")
    for pattern, label in _PROVIDER_SECRET_PATTERNS:
        if pattern.search(text):
            findings.append(label)
    if any(not _is_code(m) for m in _KV_SECRET_PATTERN.finditer(text)):
        findings.append("kv_secret")
    return findings


def contains_secrets(text: str) -> bool:
    """Return True if any secret pattern is found in text."""
    return bool(detect_secrets(text))


def redact_secrets(text: str, replacement: str = REDACTED_PLACEHOLDER) -> str:
    """Scrub sensitive credentials, API keys, private keys, and passwords from text."""
    if not text or not isinstance(text, str):
        return text

    redacted = text

    # 1. Private keys (run before single-line regexes)
    for pattern, _ in _PRIVATE_KEY_PATTERNS:
        redacted = pattern.sub(replacement, redacted)

    # 2. URI passwords: preserve scheme, user, and host, redact password
    if "@" in redacted and ":" in redacted:
        redacted = _URI_PASSWORD_PATTERN.sub(
            lambda m: m.group(0) if _is_no_uri(m) else f"{m.group(1) or ''}:{replacement}@{m.group(3)}",
            redacted,
        )

    # 3. Specific provider tokens
    for pattern, _ in _PROVIDER_SECRET_PATTERNS:
        if pattern.groups > 0:
            redacted = pattern.sub(rf"\1{replacement}", redacted)
        else:
            redacted = pattern.sub(replacement, redacted)

    # 4. Key-value assignments (API_KEY=..., "api_key": "...", password: ...)
    redacted = _KV_SECRET_PATTERN.sub(lambda m: _hide_value(m, replacement), redacted)

    if redacted != text:
        precise = _redact_json_text(text, replacement)
        if precise is not None:
            return precise
    return redacted


def redact_data(
    data: Any,
    replacement: str = REDACTED_PLACEHOLDER,
    visited: Optional[Set[int]] = None,
) -> Any:
    """Recursively scrub secrets from arbitrarily nested data structures.

    Handles dicts, lists, tuples, sets, and strings safely, preventing infinite
    loops with cyclic references.
    """
    if data is None or isinstance(data, (int, float, bool)):
        return data

    if isinstance(data, str):
        return redact_secrets(data, replacement=replacement)

    if isinstance(data, (bytes, bytearray)):
        try:
            decoded = bytes(data).decode("utf-8", errors="replace")
            redacted = redact_secrets(decoded, replacement=replacement)
            if redacted != decoded:
                out_b = redacted.encode("utf-8")
                return bytearray(out_b) if isinstance(data, bytearray) else out_b
        except Exception:
            pass
        return data

    if visited is None:
        visited = set()

    obj_id = id(data)
    if obj_id in visited:
        return data

    if isinstance(data, dict):
        visited.add(obj_id)
        result_dict: dict[Any, Any] = {}
        for k, v in data.items():
            k_redacted = (
                redact_secrets(k, replacement=replacement)
                if isinstance(k, str)
                else k
            )
            k_norm = (
                str(k).lower().replace("-", "_").strip()
                if isinstance(k, str)
                else ""
            )
            if _is_sensitive_key_name(k_norm) and isinstance(v, str) and v.strip():
                result_dict[k_redacted] = replacement
            else:
                result_dict[k_redacted] = redact_data(
                    v, replacement=replacement, visited=visited
                )
        return result_dict

    if isinstance(data, list):
        visited.add(obj_id)
        return [
            redact_data(item, replacement=replacement, visited=visited)
            for item in data
        ]

    if isinstance(data, tuple):
        visited.add(obj_id)
        return tuple(
            redact_data(item, replacement=replacement, visited=visited)
            for item in data
        )

    if isinstance(data, set):
        visited.add(obj_id)
        return {
            redact_data(item, replacement=replacement, visited=visited)
            for item in data
        }

    return data
