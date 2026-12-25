#!/usr/bin/env python3
"""12-task real multi-file local coding benchmark (CodingAgent & OpenCode).

Creates 12 isolated multi-file git repositories (3–5 files each) covering real
cross-module refactors, bug fixes, feature additions, circular imports, parsers,
state machines, and streaming pipelines. Grades strictly via `pytest -q` after
each run and requires real working-tree changes (`git status --porcelain`).

Usage:
    # Run CodingAgent against Ollama at 32K context (subset or all 12 tasks)
    .venv/bin/python scripts/bench_multifile_local.py \\
        --provider ollama --model qwen3.5:9b --tasks 1,2,3

    # Run CodingAgent against NVIDIA NIM
    .venv/bin/python scripts/bench_multifile_local.py \\
        --provider nvidia --model qwen/qwen3-235b-a22b --output results_nvidia.json

    # Compare CodingAgent vs OpenCode on the same tasks
    .venv/bin/python scripts/bench_multifile_local.py \\
        --harness both --provider ollama --model qwen3.5:9b --output results_paired.json
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

try:
    # Package context (PYTHONPATH=. or -m scripts.bench_multifile_local).
    from scripts.bench_agent_faceoff import _oc_db_forensics, _parse_ca_result_envelope
except ImportError:
    # Bare script context (python scripts/bench_multifile_local.py): the
    # scripts/ directory is sys.path[0].
    from bench_agent_faceoff import _oc_db_forensics, _parse_ca_result_envelope


@dataclass(frozen=True)
class MultiFileTask:
    id: int
    slug: str
    title: str
    prompt: str
    files: Dict[str, str]
    verify_test: str


TASKS: List[MultiFileTask] = [
    MultiFileTask(
        id=1,
        slug="cross_module_tax_refactor",
        title="Rename compute_total -> calculate_subtotal & thread tax_rate across 3 modules",
        prompt=(
            "Refactor the billing package:\n"
            "1. In `billing/pricing.py`, rename `compute_total(items)` to `calculate_subtotal(items)` "
            "and add `calculate_total(items, tax_rate=0.0)` returning `round(calculate_subtotal(items) * (1.0 + tax_rate), 2)`.\n"
            "2. Update `billing/invoice.py` (`build_invoice`) to accept optional `tax_rate: float = 0.0`, "
            "include `subtotal` and `total` keys, and use the new functions.\n"
            "3. Update `billing/cli.py` (`format_summary`) to display `Subtotal` and `Total`.\n"
            "4. Update existing tests in `tests/test_billing.py` if needed and ensure all tests pass."
        ),
        files={
            "billing/__init__.py": "",
            "billing/pricing.py": (
                "def compute_total(items: list[dict]) -> float:\n"
                "    return round(sum(float(i['price']) * int(i.get('qty', 1)) for i in items), 2)\n"
            ),
            "billing/invoice.py": (
                "from billing.pricing import compute_total\n\n"
                "def build_invoice(customer: str, items: list[dict]) -> dict:\n"
                "    total = compute_total(items)\n"
                "    return {'customer': customer, 'total': total}\n"
            ),
            "billing/cli.py": (
                "from billing.invoice import build_invoice\n\n"
                "def format_summary(customer: str, items: list[dict], tax_rate: float = 0.0) -> str:\n"
                "    inv = build_invoice(customer, items)\n"
                "    return f\"{inv['customer']}: Total={inv['total']:.2f}\"\n"
            ),
            "tests/test_billing.py": (
                "from billing.invoice import build_invoice\n\n"
                "def test_basic_invoice():\n"
                "    inv = build_invoice('Ada', [{'price': 10.0, 'qty': 2}])\n"
                "    assert inv['total'] == 20.0\n"
            ),
        },
        verify_test=(
            "from billing.pricing import calculate_subtotal, calculate_total\n"
            "from billing.invoice import build_invoice\n"
            "from billing.cli import format_summary\n\n"
            "def test_verify_refactor():\n"
            "    items = [{'price': 10.0, 'qty': 2}, {'price': 5.0, 'qty': 1}]\n"
            "    assert calculate_subtotal(items) == 25.0\n"
            "    assert calculate_total(items, tax_rate=0.1) == 27.5\n"
            "    inv = build_invoice('Ada', items, tax_rate=0.2)\n"
            "    assert inv['subtotal'] == 25.0\n"
            "    assert inv['total'] == 30.0\n"
            "    summary = format_summary('Ada', items, tax_rate=0.2)\n"
            "    assert '25.00' in summary and '30.00' in summary\n"
        ),
    ),
    MultiFileTask(
        id=2,
        slug="iso_date_utc_pipeline",
        title="Fix UTC timezone normalization across parser, validator, and serializer",
        prompt=(
            "Fix timezone handling in the `dates/` package:\n"
            "1. `dates/parser.py`: `parse_iso(ts)` must accept trailing `'Z'` (e.g. `'2026-03-01T12:00:00Z'`), "
            "convert aware timestamps to UTC, and attach `timezone.utc` to naive timestamps.\n"
            "2. `dates/validator.py`: `is_within_window(ts, start, end)` must compare UTC-normalized datetimes safely without raising TypeError.\n"
            "3. `dates/serializer.py`: `to_utc_z(dt)` must always output ISO-8601 UTC ending with `'Z'` (never `'+00:00'`).\n"
            "Ensure `pytest` passes."
        ),
        files={
            "dates/__init__.py": "",
            "dates/parser.py": (
                "from datetime import datetime\n\n"
                "def parse_iso(ts: str) -> datetime:\n"
                "    return datetime.fromisoformat(ts)\n"
            ),
            "dates/validator.py": (
                "from dates.parser import parse_iso\n\n"
                "def is_within_window(ts: str, start: str, end: str) -> bool:\n"
                "    return parse_iso(start) <= parse_iso(ts) <= parse_iso(end)\n"
            ),
            "dates/serializer.py": (
                "from datetime import datetime\n\n"
                "def to_utc_z(dt: datetime) -> str:\n"
                "    return dt.isoformat()\n"
            ),
            "tests/test_dates.py": (
                "from dates.validator import is_within_window\n\n"
                "def test_naive_window():\n"
                "    assert is_within_window('2026-03-01T12:00:00', '2026-03-01T00:00:00', '2026-03-02T00:00:00')\n"
            ),
        },
        verify_test=(
            "from datetime import datetime, timezone, timedelta\n"
            "from dates.parser import parse_iso\n"
            "from dates.validator import is_within_window\n"
            "from dates.serializer import to_utc_z\n\n"
            "def test_verify_utc():\n"
            "    dt = parse_iso('2026-03-01T12:00:00Z')\n"
            "    assert dt.tzinfo == timezone.utc\n"
            "    assert is_within_window('2026-03-01T14:00:00+02:00', '2026-03-01T11:30:00', '2026-03-01T12:30:00Z')\n"
            "    plus2 = datetime(2026, 3, 1, 14, 0, 0, tzinfo=timezone(timedelta(hours=2)))\n"
            "    assert to_utc_z(plus2) == '2026-03-01T12:00:00Z'\n"
            "    assert to_utc_z(datetime(2026, 3, 1, 12, 0, 0)) == '2026-03-01T12:00:00Z'\n"
        ),
    ),
    MultiFileTask(
        id=3,
        slug="task_priority_feature",
        title="Add priority field, sorting, and filtering across model, repo, and query",
        prompt=(
            "Add integer `priority` support (default 3, 1=highest, 5=lowest) across `tracker/`:\n"
            "1. `tracker/models.py`: add `priority: int = 3` to `Task` (validate `1 <= priority <= 5`, raising ValueError otherwise).\n"
            "2. `tracker/repo.py`: `list_tasks(min_priority: int | None = None)` returns tasks sorted by `(priority, title)` "
            "and when `min_priority` is given returns only tasks with `priority <= min_priority` (higher or equal urgency).\n"
            "3. `tracker/service.py`: `create_task(repo, title, priority=3)` forwards `priority`.\n"
            "Ensure tests pass."
        ),
        files={
            "tracker/__init__.py": "",
            "tracker/models.py": (
                "from dataclasses import dataclass\n\n"
                "@dataclass\n"
                "class Task:\n"
                "    title: str\n"
            ),
            "tracker/repo.py": (
                "from tracker.models import Task\n\n"
                "class TaskRepo:\n"
                "    def __init__(self) -> None:\n"
                "        self._items: list[Task] = []\n"
                "    def add(self, task: Task) -> None:\n"
                "        self._items.append(task)\n"
                "    def list_tasks(self) -> list[Task]:\n"
                "        return list(self._items)\n"
            ),
            "tracker/service.py": (
                "from tracker.models import Task\n"
                "from tracker.repo import TaskRepo\n\n"
                "def create_task(repo: TaskRepo, title: str) -> Task:\n"
                "    t = Task(title=title)\n"
                "    repo.add(t)\n"
                "    return t\n"
            ),
            "tests/test_tracker.py": (
                "from tracker.repo import TaskRepo\n"
                "from tracker.service import create_task\n\n"
                "def test_create():\n"
                "    r = TaskRepo()\n"
                "    create_task(r, 'alpha')\n"
                "    assert len(r.list_tasks()) == 1\n"
            ),
        },
        verify_test=(
            "import pytest\n"
            "from tracker.models import Task\n"
            "from tracker.repo import TaskRepo\n"
            "from tracker.service import create_task\n\n"
            "def test_verify_priority():\n"
            "    with pytest.raises(ValueError):\n"
            "        Task(title='bad', priority=0)\n"
            "    with pytest.raises(ValueError):\n"
            "        Task(title='bad', priority=6)\n"
            "    r = TaskRepo()\n"
            "    create_task(r, 'low', priority=5)\n"
            "    create_task(r, 'urgent_b', priority=1)\n"
            "    create_task(r, 'urgent_a', priority=1)\n"
            "    create_task(r, 'med')\n"
            "    assert [t.title for t in r.list_tasks()] == ['urgent_a', 'urgent_b', 'med', 'low']\n"
            "    assert [t.title for t in r.list_tasks(min_priority=3)] == ['urgent_a', 'urgent_b', 'med']\n"
        ),
    ),
    MultiFileTask(
        id=4,
        slug="circular_import_break",
        title="Break circular import between auth, users, and tokens while preserving APIs",
        prompt=(
            "The `sec/` package fails to import due to a circular import between `sec/users.py`, `sec/tokens.py`, and `sec/auth.py`.\n"
            "Fix the circular dependency cleanly (e.g., extract shared types or restructure imports) so that importing "
            "`sec.users`, `sec.tokens`, and `sec.auth` in any order works and `authenticate(user_store, token)` returns the username."
        ),
        files={
            "sec/__init__.py": "",
            "sec/users.py": (
                "from dataclasses import dataclass\n"
                "from sec.tokens import verify_token\n\n"
                "@dataclass\n"
                "class User:\n"
                "    username: str\n"
                "    active: bool = True\n\n"
                "def check_user_token(user: User, token: str) -> bool:\n"
                "    return user.active and verify_token(token) == user.username\n"
            ),
            "sec/tokens.py": (
                "from sec.users import User\n\n"
                "def issue_token(user: User) -> str:\n"
                "    return f'tok:{user.username}'\n\n"
                "def verify_token(token: str) -> str | None:\n"
                "    return token[4:] if token.startswith('tok:') else None\n"
            ),
            "sec/auth.py": (
                "from sec.users import User, check_user_token\n"
                "from sec.tokens import verify_token\n\n"
                "def authenticate(users: dict[str, User], token: str) -> str | None:\n"
                "    uname = verify_token(token)\n"
                "    if not uname or uname not in users:\n"
                "        return None\n"
                "    return uname if check_user_token(users[uname], token) else None\n"
            ),
            "tests/test_sec.py": (
                "def test_placeholder():\n"
                "    assert True\n"
            ),
        },
        verify_test=(
            "from sec.tokens import issue_token, verify_token\n"
            "from sec.users import User, check_user_token\n"
            "from sec.auth import authenticate\n\n"
            "def test_verify_auth():\n"
            "    u = User('alice')\n"
            "    tok = issue_token(u)\n"
            "    assert verify_token(tok) == 'alice'\n"
            "    assert check_user_token(u, tok) is True\n"
            "    assert authenticate({'alice': u}, tok) == 'alice'\n"
            "    assert authenticate({'alice': User('alice', active=False)}, tok) is None\n"
        ),
    ),
    MultiFileTask(
        id=5,
        slug="circuit_breaker_half_open",
        title="Fix half-open probe leak & reset logic across breaker and client",
        prompt=(
            "Fix the circuit breaker bugs in `net/`:\n"
            "1. `net/breaker.py`: `state` property must be side-effect free (reading `.state` must NOT claim `_probe_in_flight`). "
            "In `allow_request()`, when transitioning from OPEN to HALF_OPEN after `cooldown` seconds, allow ONLY ONE concurrent probe (`_probe_in_flight = True`) and reject additional callers until `record_success()` or `record_failure()` clears `_probe_in_flight`.\n"
            "2. `net/client.py`: ensure `call()` calls `record_failure()` if `fn()` raises and re-raises the exception.\n"
            "Ensure tests pass."
        ),
        files={
            "net/__init__.py": "",
            "net/breaker.py": (
                "class CircuitBreaker:\n"
                "    def __init__(self, threshold: int = 2, cooldown: float = 10.0, clock=None) -> None:\n"
                "        self.threshold = threshold\n"
                "        self.cooldown = cooldown\n"
                "        self._clock = clock or (lambda: 0.0)\n"
                "        self.failures = 0\n"
                "        self._opened_at: float | None = None\n"
                "        self._probe_in_flight = False\n"
                "    @property\n"
                "    def state(self) -> str:\n"
                "        if self._opened_at is None:\n"
                "            return 'closed'\n"
                "        if self._clock() - self._opened_at >= self.cooldown:\n"
                "            self._probe_in_flight = True\n"
                "            return 'half_open'\n"
                "        return 'open'\n"
                "    def allow_request(self) -> bool:\n"
                "        st = self.state\n"
                "        if st == 'open':\n"
                "            return False\n"
                "        return True\n"
                "    def record_success(self) -> None:\n"
                "        self.failures = 0\n"
                "        self._opened_at = None\n"
                "    def record_failure(self) -> None:\n"
                "        self.failures += 1\n"
                "        if self.failures >= self.threshold:\n"
                "            self._opened_at = self._clock()\n"
            ),
            "net/client.py": (
                "from net.breaker import CircuitBreaker\n\n"
                "class ResilientClient:\n"
                "    def __init__(self, breaker: CircuitBreaker) -> None:\n"
                "        self.breaker = breaker\n"
                "    def call(self, fn):\n"
                "        if not self.breaker.allow_request():\n"
                "            raise RuntimeError('circuit open')\n"
                "        res = fn()\n"
                "        self.breaker.record_success()\n"
                "        return res\n"
            ),
            "tests/test_net.py": (
                "from net.breaker import CircuitBreaker\n\n"
                "def test_starts_closed():\n"
                "    assert CircuitBreaker().state == 'closed'\n"
            ),
        },
        verify_test=(
            "import pytest\n"
            "from net.breaker import CircuitBreaker\n"
            "from net.client import ResilientClient\n\n"
            "def test_verify_breaker():\n"
            "    now = [0.0]\n"
            "    cb = CircuitBreaker(threshold=2, cooldown=5.0, clock=lambda: now[0])\n"
            "    cli = ResilientClient(cb)\n"
            "    for _ in range(2):\n"
            "        with pytest.raises(ValueError):\n"
            "            cli.call(lambda: (_ for _ in ()).throw(ValueError('bad')))\n"
            "    assert cb.state == 'open'\n"
            "    assert cb.allow_request() is False\n"
            "    now[0] = 6.0\n"
            "    assert cb.state == 'half_open'\n"
            "    assert cb._probe_in_flight is False\n"
            "    assert cb.allow_request() is True\n"
            "    assert cb.allow_request() is False\n"
            "    cb.record_success()\n"
            "    assert cb.state == 'closed'\n"
            "    assert cb._probe_in_flight is False\n"
        ),
    ),
    MultiFileTask(
        id=6,
        slug="config_deep_merge_env",
        title="Fix deep dict merge & boolean/int env coercion across config loader",
        prompt=(
            "Fix config loading in `cfg/`:\n"
            "1. `cfg/merge.py`: `deep_merge(base, override)` must recursively merge nested dicts without mutating `base`.\n"
            "2. `cfg/coerce.py`: `coerce_env(val)` must parse `'true'`/`'false'` (case-insensitive) to bool and integer strings to `int`.\n"
            "3. `cfg/loader.py`: `load_config(layers, env)` must deep-merge all layers in order and apply `APP__SECTION__KEY` env vars (lowercased path segments, double-underscore separated) using `coerce_env`.\n"
            "Ensure tests pass."
        ),
        files={
            "cfg/__init__.py": "",
            "cfg/merge.py": (
                "def deep_merge(base: dict, override: dict) -> dict:\n"
                "    out = dict(base)\n"
                "    out.update(override)\n"
                "    return out\n"
            ),
            "cfg/coerce.py": (
                "def coerce_env(val: str):\n"
                "    return val\n"
            ),
            "cfg/loader.py": (
                "from cfg.merge import deep_merge\n"
                "from cfg.coerce import coerce_env\n\n"
                "def load_config(layers: list[dict], env: dict[str, str] | None = None) -> dict:\n"
                "    acc: dict = {}\n"
                "    for layer in layers:\n"
                "        acc = deep_merge(acc, layer)\n"
                "    return acc\n"
            ),
            "tests/test_cfg.py": (
                "from cfg.loader import load_config\n\n"
                "def test_flat():\n"
                "    assert load_config([{'a': 1}, {'b': 2}]) == {'a': 1, 'b': 2}\n"
            ),
        },
        verify_test=(
            "from cfg.loader import load_config\n\n"
            "def test_verify_cfg():\n"
            "    base = {'db': {'host': 'localhost', 'port': 5432}, 'debug': False}\n"
            "    over = {'db': {'port': 6432}}\n"
            "    res = load_config([base, over], env={'APP__DB__POOL_SIZE': '8', 'APP__DEBUG': 'True'})\n"
            "    assert base['db']['port'] == 5432\n"
            "    assert res == {'db': {'host': 'localhost', 'port': 6432, 'pool_size': 8}, 'debug': True}\n"
        ),
    ),
    MultiFileTask(
        id=7,
        slug="cursor_pagination_fix",
        title="Fix cursor encoding, validation, and off-by-one paging across 3 modules",
        prompt=(
            "Fix cursor pagination in `paging/`:\n"
            "1. `paging/cursor.py`: `encode_cursor(offset)` / `decode_cursor(token)` must use URL-safe base64 JSON `{'offset': offset}` "
            "and raise `ValueError` on malformed tokens or negative offsets.\n"
            "2. `paging/store.py`: `fetch_page(items, limit, cursor=None)` must return `(page_items, next_cursor)` with NO duplicate/skipped items across pages, "
            "and `next_cursor=None` when on the final page.\n"
            "3. `paging/api.py`: `get_page(items, limit, cursor=None)` returns `{'items': ..., 'next_cursor': ...}` and raises `ValueError` for `limit <= 0`."
        ),
        files={
            "paging/__init__.py": "",
            "paging/cursor.py": (
                "def encode_cursor(offset: int) -> str:\n"
                "    return str(offset)\n\n"
                "def decode_cursor(token: str) -> int:\n"
                "    return int(token)\n"
            ),
            "paging/store.py": (
                "from paging.cursor import decode_cursor, encode_cursor\n\n"
                "def fetch_page(items: list, limit: int, cursor: str | None = None):\n"
                "    start = decode_cursor(cursor) if cursor else 0\n"
                "    page = items[start:start + limit]\n"
                "    nxt = encode_cursor(start + limit - 1) if start + limit <= len(items) else None\n"
                "    return page, nxt\n"
            ),
            "paging/api.py": (
                "from paging.store import fetch_page\n\n"
                "def get_page(items: list, limit: int = 10, cursor: str | None = None) -> dict:\n"
                "    page, nxt = fetch_page(items, limit, cursor)\n"
                "    return {'items': page, 'next_cursor': nxt}\n"
            ),
            "tests/test_paging.py": (
                "from paging.api import get_page\n\n"
                "def test_first():\n"
                "    assert get_page([1, 2, 3], limit=2)['items'] == [1, 2]\n"
            ),
        },
        verify_test=(
            "import pytest\n"
            "from paging.cursor import decode_cursor, encode_cursor\n"
            "from paging.api import get_page\n\n"
            "def test_verify_paging():\n"
            "    with pytest.raises(ValueError):\n"
            "        decode_cursor('not-valid-b64!!!')\n"
            "    with pytest.raises(ValueError):\n"
            "        decode_cursor(encode_cursor(-1))\n"
            "    with pytest.raises(ValueError):\n"
            "        get_page([1, 2], limit=0)\n"
            "    seen = []\n"
            "    cur = None\n"
            "    for _ in range(5):\n"
            "        res = get_page([1, 2, 3, 4], limit=2, cursor=cur)\n"
            "        seen.extend(res['items'])\n"
            "        cur = res['next_cursor']\n"
            "        if cur is None:\n"
            "            break\n"
            "    assert seen == [1, 2, 3, 4]\n"
            "    assert cur is None\n"
        ),
    ),
    MultiFileTask(
        id=8,
        slug="token_bucket_rate_limiter",
        title="Fix token-bucket refill clamping & middleware 429 headers",
        prompt=(
            "Fix rate limiting in `ratelimit/`:\n"
            "1. `ratelimit/bucket.py`: `TokenBucket.consume(cost=1.0)` must refill tokens based on elapsed clock time clamped to `capacity`, "
            "and never allow negative balances or exceed `capacity`.\n"
            "2. `ratelimit/middleware.py`: `RateLimitMiddleware.handle(key, handler)` must track separate buckets per `key`, "
            "returning `(200, handler())` when allowed and `(429, {'error': 'rate_limited'})` when denied."
        ),
        files={
            "ratelimit/__init__.py": "",
            "ratelimit/bucket.py": (
                "class TokenBucket:\n"
                "    def __init__(self, capacity: float, refill_per_sec: float, clock=None) -> None:\n"
                "        self.capacity = capacity\n"
                "        self.refill_per_sec = refill_per_sec\n"
                "        self._clock = clock or (lambda: 0.0)\n"
                "        self.tokens = capacity\n"
                "        self._last = self._clock()\n"
                "    def consume(self, cost: float = 1.0) -> bool:\n"
                "        now = self._clock()\n"
                "        self.tokens += (now - self._last) * self.refill_per_sec\n"
                "        self._last = now\n"
                "        self.tokens -= cost\n"
                "        return self.tokens >= 0\n"
            ),
            "ratelimit/middleware.py": (
                "from ratelimit.bucket import TokenBucket\n\n"
                "class RateLimitMiddleware:\n"
                "    def __init__(self, capacity: float, refill_per_sec: float, clock=None) -> None:\n"
                "        self.bucket = TokenBucket(capacity, refill_per_sec, clock=clock)\n"
                "    def handle(self, key: str, handler):\n"
                "        if not self.bucket.consume():\n"
                "            return 429, {'error': 'rate_limited'}\n"
                "        return 200, handler()\n"
            ),
            "tests/test_ratelimit.py": (
                "from ratelimit.bucket import TokenBucket\n\n"
                "def test_basic():\n"
                "    assert TokenBucket(2, 1).consume() is True\n"
            ),
        },
        verify_test=(
            "from ratelimit.middleware import RateLimitMiddleware\n\n"
            "def test_verify_ratelimit():\n"
            "    now = [0.0]\n"
            "    mw = RateLimitMiddleware(capacity=2.0, refill_per_sec=1.0, clock=lambda: now[0])\n"
            "    assert mw.handle('u1', lambda: 'a') == (200, 'a')\n"
            "    assert mw.handle('u1', lambda: 'b') == (200, 'b')\n"
            "    assert mw.handle('u1', lambda: 'c')[0] == 429\n"
            "    # Separate key must still have full bucket\n"
            "    assert mw.handle('u2', lambda: 'd') == (200, 'd')\n"
            "    # Large elapsed time clamps to capacity=2\n"
            "    now[0] = 100.0\n"
            "    assert mw.handle('u1', lambda: 'e')[0] == 200\n"
            "    assert mw.handle('u1', lambda: 'f')[0] == 200\n"
            "    assert mw.handle('u1', lambda: 'g')[0] == 429\n"
        ),
    ),
    MultiFileTask(
        id=9,
        slug="markdown_table_splitter",
        title="Fix inline-code & escaped pipe handling across markdown lexer and table parser",
        prompt=(
            "Fix markdown table row splitting in `mdtable/`:\n"
            "1. `mdtable/lexer.py`: `split_row(line)` must split a markdown table row into trimmed cell strings, "
            "ignoring `|` inside backtick inline code spans (e.g. `` `a | b` ``) and unescaping `\\|` to `|`.\n"
            "2. `mdtable/parser.py`: `parse_table(text)` must skip the separator row (`| --- | --- |`) and return a list of dicts keyed by header names."
        ),
        files={
            "mdtable/__init__.py": "",
            "mdtable/lexer.py": (
                "def split_row(line: str) -> list[str]:\n"
                "    return [c.strip() for c in line.strip().strip('|').split('|')]\n"
            ),
            "mdtable/parser.py": (
                "from mdtable.lexer import split_row\n\n"
                "def parse_table(text: str) -> list[dict[str, str]]:\n"
                "    lines = [ln.strip() for ln in text.strip().splitlines() if ln.strip()]\n"
                "    headers = split_row(lines[0])\n"
                "    return [dict(zip(headers, split_row(ln))) for ln in lines[2:]]\n"
            ),
            "tests/test_mdtable.py": (
                "from mdtable.parser import parse_table\n\n"
                "def test_simple():\n"
                "    t = '| a | b |\\n| --- | --- |\\n| 1 | 2 |'\n"
                "    assert parse_table(t) == [{'a': '1', 'b': '2'}]\n"
            ),
        },
        verify_test=(
            "from mdtable.parser import parse_table\n\n"
            "def test_verify_mdtable():\n"
            "    md = '| expr | note |\\n| --- | --- |\\n| `x | y` | a \\\\| b |'\n"
            "    rows = parse_table(md)\n"
            "    assert rows == [{'expr': '`x | y`', 'note': 'a | b'}]\n"
        ),
    ),
    MultiFileTask(
        id=10,
        slug="dag_toposort_cycle_path",
        title="Add deterministic topological sort & explicit cycle error across graph and planner",
        prompt=(
            "Fix DAG planning in `dag/`:\n"
            "1. `dag/errors.py`: define `CycleError(ValueError)` storing `.cycle: list[str]`.\n"
            "2. `dag/graph.py`: `topo_sort(deps: dict[str, list[str]]) -> list[str]` where `deps[node]` are prerequisites that must run BEFORE `node`. "
            "Break ties lexicographically (smallest node name first). On a cycle, raise `CycleError` with a non-empty `cycle` list containing the nodes in the cycle.\n"
            "3. `dag/planner.py`: `build_execution_order(tasks)` calls `topo_sort`."
        ),
        files={
            "dag/__init__.py": "",
            "dag/errors.py": "class CycleError(ValueError):\n    pass\n",
            "dag/graph.py": (
                "def topo_sort(deps: dict[str, list[str]]) -> list[str]:\n"
                "    return list(deps.keys())\n"
            ),
            "dag/planner.py": (
                "from dag.graph import topo_sort\n\n"
                "def build_execution_order(tasks: dict[str, list[str]]) -> list[str]:\n"
                "    return topo_sort(tasks)\n"
            ),
            "tests/test_dag.py": (
                "from dag.planner import build_execution_order\n\n"
                "def test_single():\n"
                "    assert build_execution_order({'a': []}) == ['a']\n"
            ),
        },
        verify_test=(
            "import pytest\n"
            "from dag.errors import CycleError\n"
            "from dag.planner import build_execution_order\n\n"
            "def test_verify_dag():\n"
            "    order = build_execution_order({'deploy': ['build', 'test'], 'test': ['build'], 'build': [], 'lint': []})\n"
            "    assert order == ['build', 'lint', 'test', 'deploy']\n"
            "    with pytest.raises(CycleError) as exc_info:\n"
            "        build_execution_order({'a': ['b'], 'b': ['c'], 'c': ['a']})\n"
            "    assert set(exc_info.value.cycle) >= {'a', 'b', 'c'}\n"
        ),
    ),
    MultiFileTask(
        id=11,
        slug="tagged_ttl_cache",
        title="Add TTL expiration & tag-based invalidation across cache and service",
        prompt=(
            "Enhance `caching/`:\n"
            "1. `caching/store.py`: `TTLCache(clock=...)` supporting `set(key, value, ttl=None, tags=())`, "
            "`get(key)` returning `None` if expired (`clock() >= expires_at`), and `invalidate_tag(tag)` removing all keys associated with `tag`.\n"
            "2. `caching/service.py`: `UserProfileService` caches `get_profile(uid)` with `tags=(f'user:{uid}',)` and calls `invalidate_tag` on `update_profile(uid, data)`."
        ),
        files={
            "caching/__init__.py": "",
            "caching/store.py": (
                "class TTLCache:\n"
                "    def __init__(self, clock=None) -> None:\n"
                "        self._clock = clock or (lambda: 0.0)\n"
                "        self._data: dict = {}\n"
                "    def set(self, key: str, value, ttl: float | None = None, tags=()) -> None:\n"
                "        self._data[key] = value\n"
                "    def get(self, key: str):\n"
                "        return self._data.get(key)\n"
                "    def invalidate_tag(self, tag: str) -> int:\n"
                "        return 0\n"
            ),
            "caching/service.py": (
                "from caching.store import TTLCache\n\n"
                "class UserProfileService:\n"
                "    def __init__(self, db: dict, cache: TTLCache) -> None:\n"
                "        self.db = db\n"
                "        self.cache = cache\n"
                "    def get_profile(self, uid: str):\n"
                "        hit = self.cache.get(f'profile:{uid}')\n"
                "        if hit is not None:\n"
                "            return hit\n"
                "        val = dict(self.db[uid])\n"
                "        self.cache.set(f'profile:{uid}', val, ttl=60.0)\n"
                "        return val\n"
                "    def update_profile(self, uid: str, data: dict) -> None:\n"
                "        self.db[uid] = dict(data)\n"
            ),
            "tests/test_caching.py": (
                "from caching.store import TTLCache\n\n"
                "def test_set_get():\n"
                "    c = TTLCache()\n"
                "    c.set('k', 42)\n"
                "    assert c.get('k') == 42\n"
            ),
        },
        verify_test=(
            "from caching.store import TTLCache\n"
            "from caching.service import UserProfileService\n\n"
            "def test_verify_cache():\n"
            "    now = [0.0]\n"
            "    c = TTLCache(clock=lambda: now[0])\n"
            "    c.set('k1', 'v1', ttl=5.0, tags=('t1',))\n"
            "    assert c.get('k1') == 'v1'\n"
            "    now[0] = 5.0\n"
            "    assert c.get('k1') is None\n"
            "    db = {'u1': {'name': 'Old'}}\n"
            "    svc = UserProfileService(db, c)\n"
            "    assert svc.get_profile('u1')['name'] == 'Old'\n"
            "    svc.update_profile('u1', {'name': 'New'})\n"
            "    assert svc.get_profile('u1')['name'] == 'New'\n"
        ),
    ),
    MultiFileTask(
        id=12,
        slug="csv_stream_quarantine",
        title="Add malformed-row dead-letter quarantine across reader, aggregator, and report",
        prompt=(
            "Fix streaming CSV aggregation in `etl/`:\n"
            "1. `etl/reader.py`: `iter_records(lines)` yields `(row_num, record_dict, error_str)` where invalid rows "
            "(missing `category` or non-numeric/negative `amount`) yield `(row_num, None, reason)` instead of raising.\n"
            "2. `etl/aggregator.py`: `aggregate(lines)` returns `{'totals': {cat: round(sum, 2)}, 'quarantine': [{'line': n, 'error': err}, ...]}`.\n"
            "3. `etl/report.py`: `render_report(agg)` includes sorted category totals and a `Quarantined: <count>` line."
        ),
        files={
            "etl/__init__.py": "",
            "etl/reader.py": (
                "import csv\n\n"
                "def iter_records(lines: list[str]):\n"
                "    reader = csv.DictReader(lines)\n"
                "    for idx, row in enumerate(reader, start=2):\n"
                "        yield idx, {'category': row['category'], 'amount': float(row['amount'])}, None\n"
            ),
            "etl/aggregator.py": (
                "from etl.reader import iter_records\n\n"
                "def aggregate(lines: list[str]) -> dict:\n"
                "    totals: dict[str, float] = {}\n"
                "    for _, rec, _ in iter_records(lines):\n"
                "        totals[rec['category']] = round(totals.get(rec['category'], 0.0) + rec['amount'], 2)\n"
                "    return {'totals': totals, 'quarantine': []}\n"
            ),
            "etl/report.py": (
                "def render_report(agg: dict) -> str:\n"
                "    lines = [f'{k}: {v:.2f}' for k, v in sorted(agg['totals'].items())]\n"
                "    return '\\n'.join(lines)\n"
            ),
            "tests/test_etl.py": (
                "from etl.aggregator import aggregate\n\n"
                "def test_clean():\n"
                "    res = aggregate(['category,amount', 'food,10.5', 'food,4.5'])\n"
                "    assert res['totals'] == {'food': 15.0}\n"
            ),
        },
        verify_test=(
            "from etl.aggregator import aggregate\n"
            "from etl.report import render_report\n\n"
            "def test_verify_etl():\n"
            "    lines = [\n"
            "        'category,amount',\n"
            "        'food,10.0',\n"
            "        'food,notanumber',\n"
            "        ',5.0',\n"
            "        'travel,-2.0',\n"
            "        'travel,25.5',\n"
            "    ]\n"
            "    agg = aggregate(lines)\n"
            "    assert agg['totals'] == {'food': 10.0, 'travel': 25.5}\n"
            "    assert len(agg['quarantine']) == 3\n"
            "    rep = render_report(agg)\n"
            "    assert 'food: 10.00' in rep and 'travel: 25.50' in rep and 'Quarantined: 3' in rep\n"
        ),
    ),
]


def _setup_workspace(task: MultiFileTask, base_dir: Path) -> Path:
    ws = base_dir / f"task_{task.id:02d}_{task.slug}"
    ws.mkdir(parents=True, exist_ok=True)
    for rel, content in task.files.items():
        target = ws / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=ws, check=True)
    subprocess.run(["git", "config", "user.email", "bench@local"], cwd=ws, check=True)
    subprocess.run(["git", "config", "user.name", "Bench"], cwd=ws, check=True)
    subprocess.run(["git", "add", "."], cwd=ws, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "initial"], cwd=ws, check=True)
    return ws


def _grade_workspace(task: MultiFileTask, ws: Path) -> dict:
    diff_stat = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=ws,
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    changed_files = [
        ln[3:].strip()
        for ln in diff_stat.splitlines()
        if len(ln) > 3
        and not ln[3:].strip().startswith(".codingAgent/")
        and "__pycache__" not in ln
    ]
    verify_file = ws / "tests" / "test_bench_verify_hidden.py"
    verify_file.write_text(task.verify_test, encoding="utf-8")
    try:
        try:
            proc = subprocess.run(
                [sys.executable, "-m", "pytest", "-q", "--tb=short"],
                cwd=ws,
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            passed = proc.returncode == 0 and len(changed_files) > 0
            return {
                "passed": passed,
                "returncode": proc.returncode,
                "changed_files": changed_files,
                "pytest_tail": (proc.stdout + "\n" + proc.stderr)[-600:].strip(),
            }
        except subprocess.TimeoutExpired:
            return {
                "passed": False,
                "returncode": 124,
                "changed_files": changed_files,
                "pytest_tail": "GRADE_TIMEOUT (60s — likely infinite loop in edited code)",
            }
    finally:
        verify_file.unlink(missing_ok=True)


def _run_codingagent(
    ws: Path,
    prompt: str,
    *,
    provider: str,
    model: str,
    timeout: int,
) -> dict:
    repo_root = Path(__file__).resolve().parent.parent
    cmd = [
        sys.executable,
        "-m",
        "src.main",
        "--task",
        prompt,
        "--workdir",
        str(ws),
        "--provider",
        provider,
        "--model",
        model,
        "--autonomous",
        "--autonomous-approve",
        "run_tests",
        "--autonomous-approve-bash",
        "pytest",
        "--autonomous-approve-bash",
        "pytest -q",
        "--autonomous-approve-bash",
        "pytest -q --tb=short",
        "--autonomous-approve-bash",
        "python -m pytest",
        "--autonomous-approve-bash",
        "python -m pytest -q",
        "--autonomous-approve-bash",
        "python3 -m pytest",
        "--autonomous-approve-bash",
        "python3 -m pytest -q",
        "--output-format",
        "json",
        "--private",
    ]
    t0 = time.monotonic()
    proc = subprocess.run(
        cmd,
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
        env={
            **os.environ,
            "CODINGAGENT_SANDBOX_ALLOW_UNENFORCED": os.environ.get(
                "CODINGAGENT_SANDBOX_ALLOW_UNENFORCED", "0"
            ),
            # Pin benchmark runs to the requested provider/model so quota/error
            # conditions fail fast instead of silently rotating to another model.
            "LLM_MANAGER_ENABLE_MODEL_FALLBACK": os.environ.get(
                "LLM_MANAGER_ENABLE_MODEL_FALLBACK", "0"
            ),
            "LLM_PROVIDER_FALLBACK_ENABLED": os.environ.get(
                "LLM_PROVIDER_FALLBACK_ENABLED", "0"
            ),
        },
    )
    elapsed = round(time.monotonic() - t0, 2)
    result = {
        "exit_code": proc.returncode,
        "elapsed_s": elapsed,
        "stderr_tail": (proc.stderr or "")[-400:].strip(),
    }
    # Schema-3: TG-16 usage envelope from the headless JSON result line.
    result.update(_parse_ca_result_envelope(proc.stdout or ""))
    return result


def _run_opencode(ws: Path, prompt: str, *, model: str, timeout: int) -> dict:
    opencode_bin = shutil.which("opencode")
    if not opencode_bin:
        return {"exit_code": -1, "elapsed_s": 0.0, "stderr_tail": "opencode CLI not found on PATH"}
    # --dir pins the project directory: without it, `opencode run` attaches
    # to a running server / its own cwd instead of the bench workspace.
    # --auto auto-approves permissions for unattended runs in the throwaway
    # workspace (same rationale as scripts/bench_agent_faceoff.py).
    cmd = [opencode_bin, "run", "--model", model, "--dir", str(ws), "--auto", prompt]
    start_ms = int(time.time() * 1000)
    t0 = time.monotonic()
    proc = subprocess.run(
        cmd,
        cwd=str(ws),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    elapsed = round(time.monotonic() - t0, 2)
    return {
        "exit_code": proc.returncode,
        "elapsed_s": elapsed,
        "stdout_tail": (proc.stdout or "")[-400:].strip(),
        "stderr_tail": (proc.stderr or "")[-400:].strip(),
        # Schema-3: read-only session token counters from the OpenCode DB.
        "forensics": _oc_db_forensics(ws, start_ms),
    }


def _run_aider(ws: Path, prompt: str, *, provider: str, model: str, timeout: int) -> dict:
    aider_bin = shutil.which("aider")
    if not aider_bin:
        return {"exit_code": -1, "elapsed_s": 0.0, "stderr_tail": "aider CLI not found on PATH"}
    aider_model = model if "/" in model else (f"ollama_chat/{model}" if provider == "ollama" else f"{provider}/{model}")
    t0 = time.monotonic()
    proc = subprocess.run(
        [
            aider_bin,
            "--model",
            aider_model,
            "--yes-always",
            "--no-auto-commits",
            "--no-gitignore",
            "--message",
            prompt,
        ],
        cwd=str(ws),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    elapsed = round(time.monotonic() - t0, 2)
    return {
        "exit_code": proc.returncode,
        "elapsed_s": elapsed,
        "stderr_tail": (proc.stderr or "")[-400:].strip(),
    }


def _run_goose(ws: Path, prompt: str, *, provider: str, model: str, timeout: int) -> dict:
    goose_bin = shutil.which("goose")
    if not goose_bin:
        return {"exit_code": -1, "elapsed_s": 0.0, "stderr_tail": "goose CLI not found on PATH"}
    env = {
        **os.environ,
        "GOOSE_PROVIDER": provider,
        "GOOSE_MODEL": model,
    }
    t0 = time.monotonic()
    proc = subprocess.run(
        [goose_bin, "run", "--no-session", "--text", prompt],
        cwd=str(ws),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
        env=env,
    )
    elapsed = round(time.monotonic() - t0, 2)
    return {
        "exit_code": proc.returncode,
        "elapsed_s": elapsed,
        "stderr_tail": (proc.stderr or "")[-400:].strip(),
    }


def _run_qwen(ws: Path, prompt: str, *, model: str, timeout: int) -> dict:
    qwen_bin = shutil.which("qwen")
    if not qwen_bin:
        return {"exit_code": -1, "elapsed_s": 0.0, "stderr_tail": "qwen CLI not found on PATH"}
    t0 = time.monotonic()
    proc = subprocess.run(
        [qwen_bin, "-p", prompt, "--model", model, "--yolo"],
        cwd=str(ws),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    elapsed = round(time.monotonic() - t0, 2)
    return {
        "exit_code": proc.returncode,
        "elapsed_s": elapsed,
        "stderr_tail": (proc.stderr or "")[-400:].strip(),
    }


def check_ollama_context_fairness(
    *,
    harnesses: List[str],
    provider: str,
    model: str,
    min_ctx: int = 16384,
    ollama_base_url: str = "http://127.0.0.1:11434",
) -> Optional[str]:
    """Warn if non-CodingAgent peers target Ollama with <min_ctx server context.

    CodingAgent explicitly requests ``options.num_ctx=32768`` per call, while
    many peer harnesses rely on Ollama's server default (4096). Comparing peers
    without ``OLLAMA_CONTEXT_LENGTH>=16384`` configured at the Ollama server
    skews results against peer harnesses.
    """
    peer_harnesses = [h for h in harnesses if h != "codingagent"]
    if provider.lower() != "ollama" or not peer_harnesses:
        return None
    env_ctx_raw = (os.environ.get("OLLAMA_CONTEXT_LENGTH") or "").strip()
    try:
        if env_ctx_raw and int(env_ctx_raw) >= min_ctx:
            return None
    except ValueError:
        pass
    try:
        import urllib.request

        with urllib.request.urlopen(f"{ollama_base_url.rstrip('/')}/api/ps", timeout=3) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        for item in data.get("models") or []:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or item.get("model") or "").lower()
            if model.lower() in name or name in model.lower():
                ctx = int(item.get("context_length") or 0)
                if 0 < ctx < min_ctx:
                    return (
                        f"FAIRNESS WARNING: Ollama /api/ps reports context_length={ctx} for '{model}', "
                        f"which is below {min_ctx}. Peer harnesses ({', '.join(peer_harnesses)}) may "
                        f"run at {ctx} while CodingAgent requests num_ctx=32768. Start Ollama with "
                        f"OLLAMA_CONTEXT_LENGTH=32768 for an equalized comparison."
                    )
                if ctx >= min_ctx:
                    return None
    except Exception:
        pass
    return (
        f"FAIRNESS NOTE: Running peer harness(es) ({', '.join(peer_harnesses)}) against Ollama "
        f"without OLLAMA_CONTEXT_LENGTH>={min_ctx} in env. Ensure Ollama is configured with "
        f"OLLAMA_CONTEXT_LENGTH=32768 so all harnesses share the same context window."
    )


def resolve_harnesses(spec: str) -> List[str]:
    """Expand ``--harness`` flag into an ordered list of harnesses to run."""
    val = spec.strip().lower()
    if val == "both":
        return ["codingagent", "opencode"]
    if val == "all":
        found = ["codingagent"]
        for peer in ("aider", "goose", "qwen", "opencode"):
            if shutil.which(peer):
                found.append(peer)
        return found
    if "," in val:
        return [p.strip() for p in val.split(",") if p.strip()]
    return [val]


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="12-task multi-file local coding benchmark")
    parser.add_argument(
        "--harness",
        default="codingagent",
        help="Harness(es): codingagent, aider, goose, qwen, opencode, both, all, or comma-separated list",
    )
    parser.add_argument("--provider", default="ollama")
    parser.add_argument("--model", default="qwen3.5:9b")
    parser.add_argument("--opencode-model", default=None, help="Override model string for opencode (e.g. ollama/qwen3.5:9b)")
    parser.add_argument("--aider-model", default=None, help="Override model string for aider (e.g. ollama_chat/qwen3.5:9b)")
    parser.add_argument("--tasks", default="all", help="Comma-separated task IDs (1..12) or 'all'")
    parser.add_argument("--timeout", type=int, default=240)
    parser.add_argument("--output", default="", help="Optional path to save JSON report")
    parser.add_argument("--list", action="store_true", help="List available tasks and exit")
    args = parser.parse_args(argv)

    if args.list:
        for t in TASKS:
            print(f"{t.id:2d}. [{t.slug}] {t.title} ({len(t.files)} files)")
        return 0

    if args.tasks.strip().lower() == "all":
        selected = TASKS
    else:
        wanted = {int(x.strip()) for x in args.tasks.split(",") if x.strip()}
        selected = [t for t in TASKS if t.id in wanted]

    harnesses = resolve_harnesses(args.harness)
    fairness_warn = check_ollama_context_fairness(
        harnesses=harnesses, provider=args.provider, model=args.model
    )
    if fairness_warn:
        print(f"\n[!] {fairness_warn}", file=sys.stderr)

    report: Dict[str, List[dict]] = {h: [] for h in harnesses}

    with tempfile.TemporaryDirectory(prefix="codingagent_multifile_bench_") as tmp:
        tmp_root = Path(tmp)
        for h in harnesses:
            print(f"\n=== Harness: {h} | provider={args.provider} | model={args.model} ===")
            for t in selected:
                ws = _setup_workspace(t, tmp_root / h)
                print(f"  [{t.id:02d}/{len(TASKS)}] {t.slug} ... ", end="", flush=True)
                try:
                    if h == "codingagent":
                        run_meta = _run_codingagent(
                            ws, t.prompt, provider=args.provider, model=args.model, timeout=args.timeout
                        )
                    elif h == "opencode":
                        oc_model = args.opencode_model or f"{args.provider}/{args.model}"
                        run_meta = _run_opencode(ws, t.prompt, model=oc_model, timeout=args.timeout)
                    elif h == "aider":
                        ad_model = args.aider_model or args.model
                        run_meta = _run_aider(
                            ws, t.prompt, provider=args.provider, model=ad_model, timeout=args.timeout
                        )
                    elif h == "goose":
                        run_meta = _run_goose(
                            ws, t.prompt, provider=args.provider, model=args.model, timeout=args.timeout
                        )
                    elif h == "qwen":
                        run_meta = _run_qwen(ws, t.prompt, model=args.model, timeout=args.timeout)
                    else:
                        run_meta = {"exit_code": -2, "elapsed_s": 0.0, "stderr_tail": f"Unknown harness: {h}"}
                except subprocess.TimeoutExpired:
                    run_meta = {"exit_code": 124, "elapsed_s": float(args.timeout), "stderr_tail": "TIMEOUT"}
                grade = _grade_workspace(t, ws)
                status = "PASS" if grade["passed"] else "FAIL"
                print(f"{status} ({run_meta['elapsed_s']}s, changed={len(grade['changed_files'])})")
                report[h].append({
                    "id": t.id,
                    "slug": t.slug,
                    "title": t.title,
                    **run_meta,
                    **grade,
                })

            passed = sum(1 for r in report[h] if r["passed"])
            total_s = round(sum(r["elapsed_s"] for r in report[h]), 2)
            print(f"Summary [{h}]: {passed}/{len(selected)} passed in {total_s}s")

    if args.output:
        Path(args.output).write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"Report written to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
