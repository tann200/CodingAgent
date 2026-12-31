"""S1: the ten rows of the change, read from added lines without a model.

Each row is a matcher: ``(code_line, language, path)`` in, reasons out.  The
line is the change's own added line with comments stripped and strings kept —
an identifier is what a row looks for, a string is what a request or a log
message is made of, and a comment is a mention, not a touch.  A row that
matches more than once on one line reports every reason; a line that matches
no row is not an area.

The rows are the ticket's table, in its order.  A06 Insecure Design cannot be
seen in lines and is no row here: it becomes a question for the owner in S4.
"""

from __future__ import annotations

import re
from typing import List, Optional, Tuple

#: The rows, in the ticket's order, with their OWASP Top 10:2025 category.
ROWS: Tuple[Tuple[str, str], ...] = (
    ("route", "A01 Broken Access Control"),
    ("request", "A01 Broken Access Control"),
    ("settings", "A02 Security Misconfiguration"),
    ("build", "A03 Software Supply Chain Failures"),
    ("crypto", "A04 Cryptographic Failures"),
    ("command", "A05 Injection"),
    ("auth", "A07 Authentication Failures"),
    ("integrity", "A08 Software or Data Integrity Failures"),
    ("logging", "A09 Security Logging and Alerting Failures"),
    ("errors", "A10 Mishandling of Exceptional Conditions"),
)
CATEGORY = {row: category for row, category in ROWS}

#: The files of row 4: a new package or build step lives in them.
_BUILD_FILE = re.compile(
    r"(?i)(^|/)package\.json$|(^|/)pom\.xml$|\.csproj$|(^|/)pyproject\.toml$|(^|/)go\.(mod|sum|work)$"
    r"|(^|/)\.github/workflows/[^/]+\.(yml|yaml)$|(^|/)\.gitlab-ci\.yml$|(^|/)Jenkinsfile$"
    r"|(^|/)azure-pipelines\.yml$|(^|/)(install|setup|bootstrap)[^/]*\.(sh|ps1|bat|cmd|py)$|(^|/)Makefile$"
)

_HASHES = re.compile(
    r"(?i)\bhashlib\b|\bmd5\b|\bsha1\b|\bsha256\b|\bsha512\b|\.hexdigest\s*\(|\bMessageDigest\b"
    r"|\bbcrypt\b|\bargon2\w*\b|\bpbkdf2\w*\b|\bCertificate\b|\bX509\w*\b|\bssl_?context\b|\bcert_?file\b"
)
_KEYS = re.compile(
    r"(?i)\bpassword\w*\b|\bpasswd\b|\bpwd\b|\bsecret\w*\b|\bapi_?keys?\b|\bprivate_?keys?\b"
    r"|\bcredential\w*\b|\bsalt\b"
)
_RANDOMS = re.compile(
    r"(?i)\brandom\.(?:random|randint|choice|shuffle|sample|uniform|getrandbits)\s*\("
    r"|\bMath\.random\s*\(|\brandomUUID\s*\(|\bcrypto\.random\w*\s*\(|\bnew\s+Random\s*\("
    r"|\bRandom\.Shared\b|\brand\.\w+\s*\(|\bGuid\.NewGuid\s*\(|\bsecrets\.\w+\s*\("
)
_CERTS = re.compile(r"(?i)\bcertificate\w*\b|\bcerts\b|\btrust_?store\b|\bkeystore\b|\bssl_?context\b|\bcert_?file\b")

_SQL = re.compile(r"(?i)\b(?:SELECT\b.*\bFROM\b|INSERT\s+INTO\b|UPDATE\b.*\bSET\b|DELETE\s+FROM\b|CREATE\s+TABLE\b)\b")
_SHELL = re.compile(
    r"(?i)\bos\.system\s*\(|\bsubprocess\.(?:run|call|Popen|check_output|check_call)\s*\("
    r"|\bshell\s*=\s*True\b|\bchild_process\b|\bexec\s*\(|\beval\s*\(|\bProcessBuilder\b"
    r"|\bRuntime\.getRuntime\s*\(\s*\)\s*\.\s*exec\b|\bos\.exec\w*\s*\(|\bOpen3\.capture\w*\s*\("
)
_TEXT_COMMANDS = re.compile(r"(?i)\binnerHTML\b|\bouterHTML\b|\bdangerouslySetInnerHTML\b|\|\s*safe\b|\|\s*safe\s*\}")
_TEMPLATE = re.compile(r'''(?i)\brender_template_string\s*\(|\bTemplate\s*\(\s*(?!["'])|\bStringTemplate\b|\bMustache\b''')
_PATHS = re.compile(
    r'''(?i)\bopen\s*\(\s*(?:f["']|[^)]*(?:\{|\+|\brequest\b|\bparams?\b|\buser\b|\binput\b|\bargv\b))'''
    r'''|\bos\.path\.join\s*\([^)]*\b(?:request|params?|user|input)\b'''
    r'''|\bPath\s*\(\s*(?!["'])[^)]*\b(?:request|params?|user|input)\b|\bfs\.\w+\s*\([^)]*\breq\b'''
)
_REGEX = re.compile(
    r'''(?i)\bre\.compile\s*\(\s*f["']|\bre\.compile\s*\(\s*(?!["'rfb])\S|\bPattern\.compile\s*\(\s*(?!["'])\S'''
    r'''|\bnew\s+RegExp\s*\(\s*(?!["'])\S|\bregexp?\.compile\s*\(\s*(?!["'])\S'''
)

_LOG_CALL = re.compile(
    r"(?i)(?:\blogger\b|\blog\b|\blogging\b|\bconsole\b|\bself\.log\b|\bLog\b)\w*\s*\.\s*\w+\s*\("
    r"|\blogger?\.\w+\s*\(|\blogging\.\w+\s*\(|\bNLog\b|\bSerilog\b|\blogrus\b|\bslog\b"
)

#: A token of a model, not a token of a sign-in: this repository counts them
#: everywhere, so a bare ``token`` near a count or a model word is no auth.
_LLM_TOKEN = re.compile(
    r"(?i)(?:max|total|input|output|prompt|completion|context|messages?|notes?|grp|usage|num|count"
    r"|budget|cap|available|remaining|estimator?|text|content|model|review|history|chat|ledger|median|mean|average|avg)[\w]*tokens?\b"
    r"|\btokens?\s*=\s*(?:0\b|-?\d+\b|int\s*\(|len\s*\(|sum\s*\(|\w*(?:count|estimator|budget)\w*)"
    r"|\btokens?\s*\+=\s*\w"
    r"|\btokens\s*(?:[<>]=?|==|!=|\bis\b|:)"
)
_LOG_WORDS = re.compile(
    r"(?i)\blog(?:in|ged)\b|\blogging\s+(?:in|out)\b|\blogin\b|\blogout\b|\bsign\w*\b|\bsession\w*\b|\btoken\w*\b"
    r"|\bauth\w*\b|\bpassword\w*\b|\bcredential\w*\b|\bpayment\w*\b|\bpay\b|\bcharge\w*\b"
    r"|\binvoice\w*\b|\brefund\w*\b|\bpermission\w*\b|\brole\b|\bgrants?\b|\bdenied\b|\bdenie\w*\b"
    r"|\baccess\w*\b|\badmin\w*\b"
)

_DESERIALIZE = re.compile(
    r"(?i)\bjson\.loads\b|\bJSON\.parse\b|\bpickle\.loads?\b|\byaml\.load\b|\bunserialize\s*\(|\bdeserialize\b"
    r"|\bObjectMapper\b[^;]*\.readValue|\.readValue\s*\(|\bXmlSerializer\b|\bMarshal\.Load\b|\bBinaryFormatter\b"
    r"|\bfrom_json\b|\bjson_?decode\b|\bdecode_?object\b|\bjson\.Unmarshal\s*\(|\bjson\.NewDecoder\s*\("
    r"|\bXmlDocument\b[^;]*\.Load\b|\bDomParser\b|\bSAXParser\b"
)
_DML = re.compile(r"(?i)\bUPDATE\b[^;]*\bSET\b|\bINSERT\s+INTO\b|\bDELETE\s+FROM\b|\bsave\s*\(\s*\)|\.save\s*\(")
_WEBHOOKS = re.compile(
    r"(?i)\bwebhook\w*\b|\bstripe\.\w+|\bhmac\b|\bverify_?signature\b|\bsignature\b|\bx-?\w*-signature\b"
)

_CATCH = re.compile(r"(?i)^\s*(?:\}\s*)?(?:catch\s*\(|except\b|rescue\b|onError\b|catch\s*\{|recover\b)")
_PERMISSIVE = re.compile(
    r"(?i)(?:except|catch|rescue)[^\n]*\b(?:pass|\.\.\.)\b|(?:except|catch|rescue)\s*[^{\n]*\{\s*\}"
    r"|\bdefault\w*\s*[:=]\s*(?:True|true)\b|\ballow\w*\s*[:=]\s*(?:True|true)\b"
    r"|\bstrict\w*\s*[:=]\s*(?:False|false)\b|\bfail_?open\b|\boptional\s*[:=]\s*(?:True|true)\b"
)
_NO_LIMIT_CALL = re.compile(
    r"(?i)\brequests\.(?:get|post|put|delete|head|request)\s*\(|\bhttpx\.(?:get|post|put|delete)\s*\("
    r"|\burlopen\s*\(|\bfetch\s*\(|\baxios\.\w+\s*\(|\bHttpClient\b[^;]*\.\s*(?:Get|Send|Post)Async?\s*\("
    r"|\bhttp\.(?:Get|Post|Do)\s*\(|\bclient\.(?:Get|Post|Do|GetAsync|PostAsync|Send)\s*\("
)
_UNBOUNDED_READ = re.compile(r"(?i)\.read\s*\(\s*\)|\.readAll\s*\(|\bread_all\s*\(|\bto_?string\s*\(\s*\)|\bReadAllText\s*\(")

#: The path placeholders of the frameworks in the ticket's row 1.
_PLACEHOLDER = re.compile(r"[\"'][^\"']*(?::\w+|\{\w+\}|<[^>]+>)[^\"']*[\"']")
_ROUTES_DECORATED = re.compile(
    r"(?i)@(?:\w+\.)*(?:route|get|post|put|delete|patch|head|options"
    r"|Get|Post|Put|Delete|Patch|Route|RequestMapping|GetMapping|PostMapping|PutMapping|DeleteMapping|PatchMapping)\b"
)
_ASPNET_ROUTE = re.compile(r"(?i)\[Http(?:Get|Post|Put|Delete|Patch|Options)\b")
_ROUTES_CALLED = re.compile(
    r"(?i)\.\s*(?:get|post|put|delete|patch|route)\s*\(\s*[\"'][^\"']*[\"']"
    r"|\bHandleFunc\s*\(|\bHandle\s*\(\s*[\"']|\bpath\s*\(\s*[\"']|\bre_path\s*\(|\burl\s*\(\s*[r\"']"
)
_HTTP_CLIENT_CALL = re.compile(
    r"(?i)\bfetch\s*\(|\baxios\.\w+\s*\(|\brequests\.(?:get|post|put|delete|head|request|Session)\b"
    r"|\burlopen\s*\(|\bhttpx\.\w+\s*\(|\baiohttp\.\w+\s*\(|\bHttpClient\b|\bWebClient\b|\bRestTemplate\b"
    r"|\bnew\s+URL\s*\(|\bhttp\.(?:Get|Post|Head|Do)\s*\(|\bclient\.(?:Get|Post|Do|GetAsync|PostAsync|Send|SendAsync)\s*\("
    r"|\bhttps?\.get\s*\(|\bXMLHttpRequest\b|\bcurl\w*\s*\("
)

#: Suffixes whose comments start with ``#``.
_HASH_COMMENT = frozenset({".py", ".toml", ".yaml", ".yml", ".sh", ".rb", ".ps1", ".cfg", ".ini", ".mk", ".env", ".conf", ".dockerfile"})
#: Suffixes whose comments start with ``//``.
_SLASH_COMMENT = frozenset({".js", ".jsx", ".ts", ".tsx", ".mjs", ".java", ".kt", ".cs", ".go", ".cpp", ".c", ".cc", ".h", ".hpp", ".swift", ".scala", ".gd"})
#: Suffixes whose comments are ``<!-- -->``.
_XML_COMMENT = frozenset({".xml", ".csproj", ".html", ".htm", ".svelte", ".vue"})

_LINE_COMMENT_SLASH = re.compile(r"(?<!:)//.*$")
_BLOCK_COMMENT = re.compile(r"/\*.*?\*/")
_XML_COMMENT_RE = re.compile(r"<!--.*?-->")
_HASH_COMMENT_RE = re.compile(r"(?<!#)#.*$")


def strip_comment(line: str, suffix: str) -> str:
    """The line without its comment, strings kept: what a row reads."""
    if suffix in _HASH_COMMENT:
        return _HASH_COMMENT_RE.sub("", line)
    if suffix in _XML_COMMENT:
        return _XML_COMMENT_RE.sub(" ", line)
    if suffix in _SLASH_COMMENT:
        return _LINE_COMMENT_SLASH.sub("", _BLOCK_COMMENT.sub(" ", line))
    return line


def is_build_file(path: str) -> bool:
    """Whether *path* is a package, build, CI or install file (row 4)."""
    return bool(_BUILD_FILE.search(path.replace("\\", "/")))


def _quoted_path(text: str) -> Optional[str]:
    """The first quoted path on a line, or ``None``."""
    match = re.search(r"[\"']([^\"']*)[\"']", text)
    return match.group(1) if match else None


def _looks_like_route_path(path: Optional[str]) -> bool:
    """Whether *path* is a route address: it starts with ``/`` or carries a
    placeholder.  ``cache.get("user")`` is no route; ``app.get("/health")`` is."""
    if not path:
        return False
    return path.startswith("/") or bool(_PLACEHOLDER.search(f'"{path}"'))


def _route_reason(text: str) -> List[str]:
    """The reasons of row 1 on one code line.  A decorated route counts when
    its quoted address is a route address; ``@patch("calc.total")`` mocks code
    and is no route, ``cache.get("user")`` reads a map and is no route."""
    reasons: List[str] = []
    decorated = _ROUTES_DECORATED.search(text) or _ASPNET_ROUTE.search(text)
    if decorated:
        path = _quoted_path(text)
        if path is not None and _looks_like_route_path(path):
            if _PLACEHOLDER.search(f'"{path}"'):
                reasons.append(f"a route with an id in the address: `{decorated.group(0).strip()}`")
            else:
                reasons.append(f"a new or changed route: `{decorated.group(0).strip()}`")
        elif path is None and _PLACEHOLDER.search(text):
            reasons.append(f"a route with an id in the address: `{decorated.group(0).strip()}`")
        called = None
    else:
        called = _ROUTES_CALLED.search(text)
    if called:
        path = _quoted_path(text[called.start():])
        if _looks_like_route_path(path):
            reason = (
                f"a route with an id in the address: `{path}`"
                if path and _PLACEHOLDER.search(f'"{path}"')
                else f"a new or changed route: `{path}`"
            )
            reasons.append(reason)
    return reasons


def _first_argument(text: str, open_paren: int) -> str:
    """The first argument of the call whose ``(`` sits at *open_paren*: the
    text up to the first top-level comma or the matching close paren — the
    argument a request call sends."""
    depth = 0
    for index in range(open_paren, len(text)):
        char = text[index]
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
            if depth == 0:
                return text[open_paren + 1:index].strip()
        elif char == "," and depth == 1:
            return text[open_paren + 1:index].strip()
    return text[open_paren + 1:].strip()


def _is_pure_literal(argument: str) -> bool:
    """Whether *argument* is one plain string or number, with no variable and
    no interpolation: ``fetch("https://x")`` is a fixed address, ``fetch(url)``
    or ``fetch(`${base}/x`)`` is one that comes from outside."""
    argument = argument.strip()
    if not argument:
        return False
    if re.fullmatch(r"[-+]?[\d.]+", argument):
        return True
    if argument[0] in "\"'" and argument[-1] == argument[0] and len(argument) >= 2:
        return argument[1:-1].find(argument[0]) < 0 and "${" not in argument
    if argument.startswith("`") and argument.endswith("`"):
        return "${" not in argument
    return False


def _request_reasons(text: str) -> List[str]:
    """The reasons of row 2 on one code line: a request whose address is a
    variable, not a fixed literal."""
    reasons: List[str] = []
    for match in _HTTP_CLIENT_CALL.finditer(text):
        open_paren = text.find("(", match.start())
        if open_paren < 0:
            continue
        argument = _first_argument(text, open_paren)
        # ``requests.get("https://x", params=p)`` — the address is the first
        # argument; a keyword ``url=`` is read the same way.
        if argument.startswith(("url=", "uri=", "address=")):
            argument = argument.split("=", 1)[1].strip()
        if argument and not _is_pure_literal(argument):
            reasons.append(f"a request to an address that comes from outside: `{argument[:60]}`")
    return reasons


def _settings_reasons(text: str) -> List[str]:
    """The reasons of row 3 on one code line."""
    reasons: List[str] = []
    checks: Tuple[Tuple[re.Pattern, str], ...] = (
        (re.compile(r"(?i)\bcors\b|Access-Control-Allow-Origin"), "a CORS setting"),
        (re.compile(r"(?i)\bdebug\s*[:=]\s*(?:True|true|1|yes)\b|\bDEBUG\s*[:=]\s*(?:True|true|1)\b"), "debug mode on"),
        (re.compile(r"(?i)\bset_?cookie\b|\bcookie_?parser\b|\.cookie\s*\(|Set-Cookie|\bHttpOnly\b"), "a cookie setting"),
        (re.compile(r"(?i)\bsetHeader\s*\(|\.header\s*\(\s*[\"']|\badd_header\b|\bheaders\s*[:=]\s*[\{\[]"), "a header setting"),
        (re.compile(r"(?i)^EXPOSE\s+\d+|\bport\s*:\s*\d+|0\.0\.0\.0"), "an open port"),
    )
    for pattern, reason in checks:
        if pattern.search(text):
            reasons.append(reason)
    # A default password is a short value; a sentence assigned to
    # ``errors.password`` is a message, not a password.
    password = re.search(r"(?i)(?<![,(])\bpassword\w*\s*[:=]\s*[\"']([^\"']+)[\"']", text)
    if password and len(password.group(1).split()) < 4:
        reasons.append("a default password")
    elif re.search(r"(?i)\bdefault_?password\b", text):
        reasons.append("a default password")
    return reasons


def _build_reasons(path: str, text: str) -> List[str]:
    """The reason of row 4 on one line of a build file: only build files have
    this row, so ``server.js`` is no package step however many lines it adds."""
    if not is_build_file(path):
        return []
    stripped = text.strip()
    if not stripped or stripped[0] in "#//" or stripped.startswith("<!--"):
        return []
    name = path.rsplit("/", 1)[-1]
    return [f"a new package or build step: `{name}`"]


def _crypto_reasons(text: str) -> List[str]:
    """The reasons of row 5 on one code line."""
    reasons: List[str] = []
    if _KEYS.search(text):
        reasons.append("a password, key or credential name")
    if _HASHES.search(text):
        reasons.append("a hash or certificate name")
    if _RANDOMS.search(text):
        reasons.append("a random number")
    if _CERTS.search(text):
        reasons.append("a certificate setting")
    return reasons


def _command_reasons(text: str) -> List[str]:
    """The reasons of row 6 on one code line: text that becomes a command."""
    reasons: List[str] = []
    if _SQL.search(text) and re.search(r"\{|\+\s*\w|\.format\s*\(|%\s*[\(%]|\bf[\"']", text):
        reasons.append("SQL built from text")
    shell_match = _SHELL.search(text)
    if shell_match:
        tail = text[shell_match.start():]
        paren = tail.find("(")
        argument = _first_argument(tail, paren) if paren >= 0 else ""
        # ``["ls", "-l"]`` is a fixed command; ``["ls", user_dir]`` is built
        # from text: every element must be a quoted literal or a number.
        list_literal = False
        if argument.startswith("[") and argument.endswith("]"):
            parts = [part.strip() for part in argument[1:-1].split(",") if part.strip()]
            list_literal = bool(parts) and all(
                (part[0] in "\"'" and part[-1] == part[0] and len(part) >= 2)
                or re.fullmatch(r"[-\d.]+", part)
                for part in parts
            )
        if (
            "shell=True" in re.sub(r"\s+", "", tail)
            or (argument and not list_literal and not _is_pure_literal(argument))
            or re.search(r"\{|\+\s*\w|\.format\s*\(|%\s*[\(%]|f[\"']", tail)
        ):
            reasons.append("a command built from text")
    if _TEXT_COMMANDS.search(text):
        reasons.append("text that becomes HTML")
    if _TEMPLATE.search(text):
        reasons.append("a template built from text")
    if _PATHS.search(text):
        reasons.append("a path built from outside text")
    if _REGEX.search(text):
        reasons.append("a regular expression built from text")
    prompt_match = re.search(r"(?i)\b(?:system_|user_)?prompt\w*[^\n=]{0,20}=(?!=)\s*(.+)$", text)
    if prompt_match and re.search(r"f[\"']|\{\w|\.format\s*\(|\+\s*\w", prompt_match.group(1)):
        reasons.append("a prompt built from text")
    return reasons


def _auth_reasons(text: str) -> List[str]:
    """The reasons of row 7 on one code line.  A token of a model is not a
    token of a sign-in: ``max_tokens``, ``grp_tokens`` and ``tokens = 0``
    count model tokens, and this repository is full of them.  A token of a
    path is not one either: ``normalize_windows_backslash_token`` and
    ``token.replace("\\\\", "/")`` move path parts, not credentials."""
    reasons: List[str] = []
    names = re.compile(
        r"(?i)\blog_?in\b|\bsign_?in\b|\bsign_?out\b|\blogout\b|\bauthenticate?\b|\bauth(?!ority)\w*\b"
        r"|\bjwt\b|\bbearer\b|\boauth\w*\b|\bpassport\b|\bPreAuthorize\b|\[Authorize\]|\bLoginManager\b"
        r"|\breset_?password\b|\bpassword_?reset\b|\bforgot\w*|\bchange_?password\b|\bsessions?\b"
        r"|\b(?:\w+_)?tokens?\b|\bcredential\w*\b|\bcookie_?session\b|\bSessionState\b"
    )
    for match in names.finditer(text):
        word = match.group(0)
        if re.fullmatch(r"(?i)(?:\w+_)?tokens?", word):
            if _LLM_TOKEN.search(word) or _LLM_TOKEN.search(text):
                continue  # a token of a model, not of a sign-in
            if re.search(r"(?i)backslash|slash|path|file|dir|sep|word|char", word):
                continue  # a token of a path, not of a sign-in
            if re.search(r"(?i)token\w*\s*\.\s*replace\s*\([^)]*\\", text):
                continue  # string surgery on a path token
        if re.fullmatch(r"(?i)sessions?", word):
            # ``FROM session`` is a table, not a sign-in session.
            if re.search(r"(?i)\b(?:from|join|into|update|table)\s+[\"']?\s*$", text[: match.start()]):
                continue
        reasons.append(f"sign-in, session or token code: `{word}`")
        break
    return reasons


def _integrity_reasons(text: str) -> List[str]:
    """The reasons of row 8 on one code line."""
    reasons: List[str] = []
    if _DESERIALIZE.search(text):
        reasons.append("foreign data that becomes an object")
    if _DML.search(text):
        reasons.append("an update of stored data")
    if _WEBHOOKS.search(text):
        reasons.append("a webhook or a signature check")
    return reasons


def _logging_reasons(text: str) -> List[str]:
    """The reasons of row 9 on one code line: a logger near sign-in,
    payment or rights."""
    if _LOG_CALL.search(text) and _LOG_WORDS.search(text):
        return ["a log line about sign-in, payment or rights"]
    return []


def _error_reasons(text: str) -> List[str]:
    """The reasons of row 10 on one code line."""
    reasons: List[str] = []
    if _CATCH.search(text):
        reasons.append("a new error handler")
    if _PERMISSIVE.search(text):
        reasons.append("a default that allows")
    if _NO_LIMIT_CALL.search(text) and not re.search(r"(?i)timeout|limit|max_?size|size\s*=|abort|signal", text):
        reasons.append("a call with no time or size limit")
    if _UNBOUNDED_READ.search(text) and not re.search(r"(?i)limit|size|max|buffer", text):
        reasons.append("a read with no size limit")
    return reasons


_MATCHERS = {
    "route": lambda text, language, path: _route_reason(text),
    "request": lambda text, language, path: _request_reasons(text),
    "settings": lambda text, language, path: _settings_reasons(text),
    "build": lambda text, language, path: _build_reasons(path, text),
    "crypto": lambda text, language, path: _crypto_reasons(text),
    "command": lambda text, language, path: _command_reasons(text),
    "auth": lambda text, language, path: _auth_reasons(text),
    "integrity": lambda text, language, path: _integrity_reasons(text),
    "logging": lambda text, language, path: _logging_reasons(text),
    "errors": lambda text, language, path: _error_reasons(text),
}


def reasons_for(row: str, text: str, language: str, path: str) -> List[str]:
    """The reasons of one row on one code line."""
    return _MATCHERS[row](text, language, path)


__all__ = ["CATEGORY", "ROWS", "is_build_file", "reasons_for", "strip_comment"]
