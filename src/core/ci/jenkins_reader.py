"""Read one Jenkins build over the remote access API (CI-4, day ticket D3).

The settings are the user's, never the project's: address, user name and
API token, stored with the key store (TUI-8) or taken from the
environment.  The token travels in the ``Authorization`` header, never in
the address, and it goes only to the saved server — also after a
redirect: every hop is checked against the saved scheme, host and port
before the header is added.  Certificate checking is on for every hop; a
certificate file can be set for a private CA, and checking is never
turned off.

There is no Jenkins here, so the tests run against a small server that
plays Jenkins (tests/unit/test_ci_jenkins_reader.py).  The shapes were
taken from the public documentation of the remote access API and of the
Allure plugin; the anonymous example the server serves lists what must be
confirmed on a real server (docs/plans/day/REPORT.md, D3):

* ``GET <build>/api/json`` — ``number``, ``result``, ``duration`` (ms),
  ``timestamp``, ``actions`` (a ParametersAction whose ``parameters``
  carry ``_class``, ``name`` and ``value``), ``changeSets`` and
  ``artifacts`` with ``relativePath``.
* ``GET <build>/consoleText`` — the plain console log.
* ``GET <build>/artifact/<relativePath>`` — the artifact bytes.
* ``GET <build>/wfapi/describe`` — the pipeline stages (the plugin may
  not be installed: 404 is answered as "stages unknown", not an error).
* ``GET /whoAmI/api/json`` — the signed-in name.
* ``GET /api/json`` — the job list; a server may forbid it with 403.

Only the report files CI-1 reads are kept from the artifacts (junit*.xml,
TEST-*.xml, *-result.json and zips), in the data folder of the user, by
build; a finished build is loaded once.  GET only — no other method
leaves the program.
"""

from __future__ import annotations

import base64
import fnmatch
import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote, urljoin, urlparse

import requests

from src.core.ci.overview import build_overview
from src.core.ci.report_files import read_report
from src.core.paths import get_data_dir
from src.core.security.redaction import redact_secrets
from src.core.user_prefs import UserPrefs

#: A redirect chain longer than this is too long, and says so.
_MAX_REDIRECTS = 6
#: Seconds per request (connect and read); the limit names itself.
_REQUEST_TIMEOUT = 30.0
#: The end of the console log is kept up to this many bytes, and says so.
_MAX_LOG_BYTES = 65_536
#: One artifact is downloaded up to this many bytes, and says so.
_MAX_ARTIFACT_BYTES = 20 * 1024 * 1024
#: All artifacts of one build together stay below this many bytes.
_MAX_ARTIFACT_TOTAL_BYTES = 100 * 1024 * 1024
#: At most this many names are listed in one "left out" message.
_MAX_NAMES_LISTED = 5
#: The artifact names CI-1 reads (day ticket D1).
_REPORT_ARTIFACT_PATTERNS: Tuple[str, ...] = (
    "junit*.xml",
    "test-*.xml",
    "*-result.json",
    "*-container.json",
    "*.zip",
)
#: A parameter whose name or class holds one of these words is a secret:
#: its name and its value are left out of the answer.
_SECRET_NAME_WORDS: Tuple[str, ...] = (
    "token",
    "key",
    "secret",
    "password",
    "passwd",
    "credential",
    "auth",
)


@dataclass
class JenkinsSettings:
    """The settings of the user for one Jenkins server (CI-4 item 1).

    ``address`` and ``user`` are plain; ``token`` is the API token (asked
    for without showing it, or from ``CODINGAGENT_JENKINS_TOKEN``) and is
    stored through the key store.  ``ca_file`` names a certificate bundle
    for a server with its own certificate; checking is never turned off.
    """

    address: str = ""
    user: str = ""
    token: str = ""
    ca_file: Optional[str] = None


def _error(message: str) -> Dict[str, Any]:
    return {"status": "error", "error": message}


# --------------------------------------------------------------------------
# The saved settings of the user.
# --------------------------------------------------------------------------


def load_jenkins_settings() -> JenkinsSettings:
    """The saved settings, with the environment in front of them.

    Every field: the environment wins when set and not empty
    (``CODINGAGENT_JENKINS_ADDRESS``, ``CODINGAGENT_JENKINS_USER``,
    ``CODINGAGENT_JENKINS_TOKEN``, ``CODINGAGENT_JENKINS_CA_FILE``),
    else the saved value.  The token is revealed from the key store.
    """
    stored = UserPrefs.load().get_jenkins_settings()

    def pick(env_name: str, key: str) -> str:
        value = os.environ.get(env_name, "").strip()
        if value:
            return value
        raw = stored.get(key)
        return raw.strip() if isinstance(raw, str) else ""

    return JenkinsSettings(
        address=pick("CODINGAGENT_JENKINS_ADDRESS", "address"),
        user=pick("CODINGAGENT_JENKINS_USER", "user"),
        token=pick("CODINGAGENT_JENKINS_TOKEN", "token"),
        ca_file=pick("CODINGAGENT_JENKINS_CA_FILE", "ca_file") or None,
    )


def save_jenkins_settings(
    address: str, user: str, token: str, ca_file: Optional[str] = None
) -> None:
    """Save the settings of the user; the token goes through the key store."""
    UserPrefs.load().set_jenkins_settings(
        address.strip(), user.strip(), token.strip(), ca_file
    )


def clear_jenkins_settings() -> None:
    """Forget the saved Jenkins settings: address, user name and token."""
    UserPrefs.load().clear_jenkins_settings()


# --------------------------------------------------------------------------
# The server: one GET at a time, the token only to the saved server.
# --------------------------------------------------------------------------


def _basic_header(user: str, token: str) -> str:
    raw = f"{user}:{token}".encode("utf-8")
    return "Basic " + base64.b64encode(raw).decode("ascii")


def _hop_carries_token(saved: str, hop: str) -> bool:
    """True when *hop* is the saved server: same scheme, host and port.

    The token travels only to the server the user saved, whatever the
    server answers: a redirect to another host, to another port, or to
    http instead of https does not carry the token.  A port is compared
    as it is written: ``https://host`` and ``https://host:443`` are
    different hops, and the token follows the saved form.
    """
    saved_url = urlparse((saved or "").strip())
    hop_url = urlparse((hop or "").strip())
    if not saved_url.scheme or not saved_url.hostname:
        return False
    if saved_url.scheme.lower() != hop_url.scheme.lower():
        return False
    if (saved_url.hostname or "").lower() != (hop_url.hostname or "").lower():
        return False
    return saved_url.port == hop_url.port


def _fetch(
    url: str, settings: JenkinsSettings, stream: bool = False
) -> Tuple[Any, str, Optional[Dict[str, Any]]]:
    """GET *url*, following redirects by hand, one hop at a time.

    Returns ``(response, final_url, failure)`` — exactly one of
    ``response`` and ``failure`` is None.  Every hop is checked against
    the saved address before the Authorization header is added;
    certificate checking is on for every hop (``settings.ca_file`` names
    a bundle for a private CA, and checking is never turned off).
    """
    current = url.strip()
    verify: Any = settings.ca_file if settings.ca_file else True
    for _hop in range(_MAX_REDIRECTS + 1):
        parsed = urlparse(current)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return None, current, _error(
                f"'{current}' is not an http or https address. Check the "
                "address of the Jenkins server: codingagent ci add ADDRESS"
            )
        headers: Dict[str, str] = {}
        if settings.token and _hop_carries_token(settings.address, current):
            headers["Authorization"] = _basic_header(settings.user, settings.token)
        try:
            response = requests.get(
                current,
                headers=headers,
                allow_redirects=False,
                timeout=_REQUEST_TIMEOUT,
                verify=verify,
                stream=stream,
            )
        except requests.RequestException as exc:
            return None, current, _error(
                f"The server at {current} could not be reached: {exc}. Check "
                "the address and the network, or set CODINGAGENT_JENKINS_CA_FILE "
                "when the server has its own certificate."
            )
        if response.status_code in (301, 302, 303, 307, 308):
            location = (response.headers.get("Location") or "").strip()
            response.close()
            if not location:
                return None, current, _error(
                    f"The server at {current} answered a redirect without a "
                    "destination."
                )
            current = urljoin(current, location)
            continue
        return response, current, None
    return None, current, _error(
        f"The address {current} redirected more than {_MAX_REDIRECTS} times; "
        "the redirect chain is too long."
    )


def test_connection(settings: JenkinsSettings) -> Dict[str, Any]:
    """Who is signed in, and whether jobs can be read (CI-4 item 1).

    "Test" says who is signed in and whether jobs can be read; a wrong
    token is named as such.  Never raises: every failure is a message.
    """
    address = (settings.address or "").strip()
    if not address:
        return {
            "status": "error",
            "message": "No Jenkins server is saved. Run: codingagent ci add ADDRESS",
            "signed_in_as": None,
            "jobs_readable": False,
            "jobs_message": "not checked — no server is saved",
        }
    root = address.rstrip("/")
    response, final, failure = _fetch(f"{root}/whoAmI/api/json", settings)
    if failure is not None:
        return {
            "status": "error",
            "message": failure["error"],
            "signed_in_as": None,
            "jobs_readable": False,
            "jobs_message": "not checked — the server could not be reached",
        }
    if response.status_code == 401:
        response.close()
        return {
            "status": "error",
            "message": (
                f"The server at {final} refused the sign-in (401). The address "
                "or the token is wrong. Run: codingagent ci add ADDRESS to save "
                "the right ones."
            ),
            "signed_in_as": None,
            "jobs_readable": False,
            "jobs_message": "not checked — the sign-in failed",
        }
    if response.status_code != 200:
        code = response.status_code
        response.close()
        return {
            "status": "error",
            "message": (
                f"The server answered HTTP {code} for the sign-in check at "
                f"{final}. It is not a Jenkins this program can read, or the "
                "address is wrong."
            ),
            "signed_in_as": None,
            "jobs_readable": False,
            "jobs_message": "not checked — the sign-in check failed",
        }
    try:
        who = json.loads(response.text)
    except ValueError:
        who = {}
    response.close()
    signed_in_as: Optional[str] = None
    if isinstance(who, dict):
        raw_name = who.get("name") or who.get("fullName")
        signed_in_as = str(raw_name) if raw_name else None

    jobs_response, _jobs_final, jobs_failure = _fetch(f"{root}/api/json", settings)
    jobs_readable = False
    jobs_message = ""
    if jobs_failure is not None:
        jobs_message = jobs_failure["error"]
    elif jobs_response.status_code == 403:
        jobs_response.close()
        jobs_message = (
            "the server refused the job list (403); reading one build by its "
            "address still works"
        )
    elif jobs_response.status_code == 200:
        jobs_readable = True
        jobs_response.close()
    else:
        code = jobs_response.status_code
        jobs_response.close()
        jobs_message = f"the job list answered HTTP {code}"
    return {
        "status": "ok",
        "signed_in_as": signed_in_as,
        "jobs_readable": jobs_readable,
        "jobs_message": jobs_message,
        "message": f"Signed in as {signed_in_as} at {final}.",
    }


# --------------------------------------------------------------------------
# One build: the answer a person and the tool need.
# --------------------------------------------------------------------------


def _cache_key(build_url: str) -> str:
    return hashlib.sha256(build_url.encode("utf-8")).hexdigest()[:16]


def _is_secret_name(name: str, class_name: str) -> bool:
    lowered = name.lower()
    if any(word in lowered for word in _SECRET_NAME_WORDS):
        return True
    class_lowered = (class_name or "").lower()
    return any(word in class_lowered for word in ("password", "secret", "credential"))


def _build_of(data: Dict[str, Any]) -> Dict[str, Any]:
    """The build page as the answer, with parameters without secrets."""
    parameters: List[Dict[str, Any]] = []
    actions = data.get("actions")
    if isinstance(actions, list):
        for action in actions:
            if not isinstance(action, dict):
                continue
            raw_params = action.get("parameters")
            if not isinstance(raw_params, list):
                continue
            for param in raw_params:
                if not isinstance(param, dict):
                    continue
                name = str(param.get("name") or "")
                if not name:
                    continue
                if _is_secret_name(name, str(param.get("_class") or "")):
                    continue
                value = param.get("value")
                if isinstance(value, str):
                    text = redact_secrets(value)
                elif value is None:
                    text = ""
                else:
                    text = redact_secrets(
                        json.dumps(value, ensure_ascii=False, default=str)
                    )
                parameters.append({"name": name, "value": text})

    changes: List[Dict[str, Any]] = []
    change_sets = data.get("changeSets")
    if isinstance(change_sets, list):
        for change_set in change_sets:
            if not isinstance(change_set, dict):
                continue
            items = change_set.get("items")
            if not isinstance(items, list):
                continue
            for item in items:
                if not isinstance(item, dict):
                    continue
                author = item.get("author")
                changes.append(
                    {
                        "msg": item.get("msg"),
                        "author": (
                            author.get("fullName") if isinstance(author, dict) else None
                        ),
                        "commit_id": item.get("commitId"),
                        "date": item.get("date"),
                    }
                )

    artifacts: List[str] = []
    raw_artifacts = data.get("artifacts")
    if isinstance(raw_artifacts, list):
        for artifact in raw_artifacts:
            if isinstance(artifact, dict) and artifact.get("relativePath"):
                artifacts.append(str(artifact["relativePath"]))

    return {
        "number": data.get("number"),
        "result": data.get("result"),
        "duration_ms": data.get("duration"),
        "timestamp": data.get("timestamp"),
        "url": data.get("url"),
        "parameters": parameters,
        "changes": changes,
        "stages": [],
        "artifacts": artifacts,
    }


def _stages_of(
    build_url: str, settings: JenkinsSettings
) -> Tuple[List[Dict[str, Any]], str]:
    """The pipeline stages, or "unknown" — a missing plugin is not an error."""
    response, _final, failure = _fetch(build_url + "wfapi/describe", settings)
    if failure is not None or response.status_code != 200:
        if failure is None:
            response.close()
        return [], (
            "the stage information was not available (the pipeline plugin did "
            "not answer); the stages of the build are unknown"
        )
    try:
        data = json.loads(response.text)
    except ValueError:
        data = {}
    response.close()
    stages: List[Dict[str, Any]] = []
    items = data.get("stages") if isinstance(data, dict) else None
    for item in items if isinstance(items, list) else []:
        if isinstance(item, dict):
            stages.append(
                {
                    "name": item.get("name"),
                    "status": item.get("status"),
                    "duration_ms": item.get("durationMillis"),
                }
            )
    return stages, ""


def _log_tail(
    build_url: str, settings: JenkinsSettings, max_log_bytes: int
) -> Tuple[str, List[str]]:
    """The end of the console log, capped, with secrets redacted.

    A log that does not fit keeps its last ``max_log_bytes`` bytes behind
    a line that says what was left out; the answer names it too.
    """
    response, _final, failure = _fetch(build_url + "consoleText", settings)
    if failure is not None:
        return "", [failure["error"]]
    if response.status_code != 200:
        code = response.status_code
        response.close()
        return "", [f"the console log could not be read (HTTP {code})"]
    data = response.content
    if len(data) <= max_log_bytes:
        return redact_secrets(data.decode("utf-8", "replace")), []
    prefix = f"(the last {max_log_bytes} bytes of {len(data)}; the beginning was left out)\n"
    prefix_bytes = prefix.encode("utf-8")
    tail = data[-max(1, max_log_bytes - len(prefix_bytes)) :]
    note = (
        f"console log: the last {max_log_bytes} bytes of {len(data)} were kept; "
        "the beginning was left out"
    )
    return redact_secrets(prefix + tail.decode("utf-8", "replace")), [note]


def _is_report_file(name: str) -> bool:
    lowered = name.lower()
    return any(fnmatch.fnmatch(lowered, pattern) for pattern in _REPORT_ARTIFACT_PATTERNS)


def _download_artifacts(
    build_url: str,
    build: Dict[str, Any],
    cache_dir,
    settings: JenkinsSettings,
    max_artifact_bytes: int,
    omitted: List[str],
) -> None:
    """Keep the report artifacts (CI-1 files) in the cache folder.

    Only the files CI-1 reads are downloaded; everything else is named as
    left out.  An artifact over the per-artifact limit is named as left
    out, and the download stops at the total limit.
    """
    cache = Path(cache_dir)
    total = 0
    skipped: List[str] = []
    failed: List[str] = []
    for relative in build.get("artifacts") or []:
        name = str(relative).replace("\\", "/")
        parts = [part for part in name.split("/") if part not in ("", ".")]
        if not parts or ".." in parts or name.startswith("/"):
            skipped.append(name)
            continue
        if not _is_report_file(parts[-1]):
            skipped.append(name)
            continue
        if total >= _MAX_ARTIFACT_TOTAL_BYTES:
            skipped.append(name)
            continue
        response, _final, failure = _fetch(
            build_url + "artifact/" + quote(name, safe="/"), settings, stream=True
        )
        if failure is not None:
            failed.append(name)
            continue
        if response.status_code != 200:
            code = response.status_code
            response.close()
            failed.append(f"{name} (HTTP {code})")
            continue
        chunks: List[bytes] = []
        size = 0
        too_big = False
        try:
            for chunk in response.iter_content(chunk_size=65_536):
                chunks.append(chunk)
                size += len(chunk)
                if size > max_artifact_bytes:
                    too_big = True
                    break
        finally:
            response.close()
        if too_big:
            omitted.append(
                f"artifact {name} is over the limit of {max_artifact_bytes} "
                "bytes; it was left out"
            )
            continue
        target = cache.joinpath(*parts)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"".join(chunks))
        except OSError:
            failed.append(name)
            continue
        total += size

    if skipped:
        omitted.append(
            f"{len(skipped)} artifact(s) are not test reports and were not "
            "downloaded: " + ", ".join(skipped[:_MAX_NAMES_LISTED])
        )
    if failed:
        omitted.append(
            f"{len(failed)} artifact(s) could not be downloaded: "
            + ", ".join(failed[:_MAX_NAMES_LISTED])
        )


def _write_cache(
    cache_dir, build: Dict[str, Any], log_tail: str, omitted: List[str]
) -> None:
    """Write the marker last: a build whose download broke is read again."""
    cache = Path(cache_dir)
    cache.mkdir(parents=True, exist_ok=True)
    payload = {"build": build, "omitted": omitted}
    try:
        (cache / "jenkins-build.json").write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )
        (cache / "jenkins-log-tail.txt").write_text(log_tail, encoding="utf-8")
    except OSError:
        pass  # a cache that cannot be written only costs the next read a fetch


def _from_cache(cache_dir, build_url: str) -> Dict[str, Any]:
    """Answer from the data folder of the user: a finished build, loaded once."""
    cache = Path(cache_dir)
    meta: Any = {}
    try:
        meta = json.loads((cache / "jenkins-build.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        meta = {}
    if not isinstance(meta, dict):
        meta = {}
    build = meta.get("build") if isinstance(meta.get("build"), dict) else {}
    raw_omitted = meta.get("omitted")
    omitted = (
        [str(item) for item in raw_omitted if isinstance(item, str)]
        if isinstance(raw_omitted, list)
        else []
    )
    log_tail = ""
    try:
        log_path = cache / "jenkins-log-tail.txt"
        if log_path.is_file():
            log_tail = log_path.read_text(encoding="utf-8")
    except OSError:
        log_tail = ""
    report = read_report(cache)
    return {
        "status": "ok",
        "cache_dir": str(cache),
        "build": build,
        "overview": build_overview(report, build_url),
        "log_tail": log_tail,
        "omitted": omitted,
        "cached": True,
    }


def read_build(
    url: str,
    settings: JenkinsSettings,
    max_log_bytes: int = _MAX_LOG_BYTES,
    max_artifact_bytes: int = _MAX_ARTIFACT_BYTES,
) -> Dict[str, Any]:
    """Read one Jenkins build (CI-4): the same overview as its report.

    The build page, the console log and the report artifacts are read over
    the remote access API; only the files CI-1 reads are kept, in the data
    folder of the user, by build.  A finished build is loaded once: the
    second read answers from the data folder without touching the server.
    The answer names what was left out (log tail, artifacts, stages).
    """
    if not (settings.address or "").strip():
        return _error(
            "No Jenkins server is saved. Run: codingagent ci add ADDRESS, or set "
            "CODINGAGENT_JENKINS_ADDRESS, CODINGAGENT_JENKINS_USER and "
            "CODINGAGENT_JENKINS_TOKEN in the environment."
        )
    build_url = (url or "").strip()
    if not build_url:
        return _error(
            "No build address given. Point at one build of a Jenkins job, for "
            "example http://jenkins.example.com/job/shop/12/"
        )
    if not build_url.endswith("/"):
        build_url += "/"
    cache_dir = Path(get_data_dir()) / "ci" / "jenkins" / _cache_key(build_url)
    if (cache_dir / "jenkins-build.json").is_file():
        return _from_cache(cache_dir, build_url)

    response, final, failure = _fetch(build_url + "api/json", settings)
    if failure is not None:
        return failure
    if response.status_code == 401:
        response.close()
        return _error(
            f"The server at {final} refused the sign-in (401). The address or "
            "the token is wrong. Run: codingagent ci add ADDRESS to save the "
            "right ones."
        )
    if response.status_code != 200:
        code = response.status_code
        response.close()
        return _error(
            f"The server answered HTTP {code} for the build at {final}. Check "
            "that the address is one build of a Jenkins job."
        )
    try:
        data = json.loads(response.text)
    except ValueError:
        response.close()
        return _error(
            f"The build at {final} did not answer with JSON. Point the address "
            "at the build itself (it ends with the build number and a slash)."
        )
    response.close()
    if not isinstance(data, dict):
        return _error(f"The build at {final} answered with unexpected data.")

    build = _build_of(data)
    omitted: List[str] = []

    stages, note = _stages_of(build_url, settings)
    build["stages"] = stages
    if note:
        omitted.append(note)

    log_tail, notes = _log_tail(build_url, settings, max_log_bytes)
    omitted.extend(notes)

    _download_artifacts(build_url, build, cache_dir, settings, max_artifact_bytes, omitted)

    cache_dir.mkdir(parents=True, exist_ok=True)
    report = read_report(cache_dir)
    if not report.cases and report.total_files == 0:
        omitted.append(
            "the build's artifacts hold no test report; the report files are "
            "junit*.xml, TEST-*.xml, *-result.json and zips among the artifacts"
        )

    overview = build_overview(report, build_url)
    _write_cache(cache_dir, build, log_tail, omitted)
    return {
        "status": "ok",
        "cache_dir": str(cache_dir),
        "build": build,
        "overview": overview,
        "log_tail": log_tail,
        "omitted": omitted,
        "cached": False,
    }
