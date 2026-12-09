"""Consolidated unit tests for ``src.tools._diff_gate`` (pre-resolve, TTL expiry, concurrency)."""

from __future__ import annotations

import random
import threading
import time

from src.tools import _diff_gate as diff_gate


def test_pre_resolve_then_register_rejected():
    """Pre-resolving as rejected must be immediately observed by a later registrant."""
    key = "pre-resolve-test"
    diff_gate.reset_preview_gate()
    try:
        diff_gate.resolve_preview_gate(key, approved=False)
        ev = diff_gate.register_preview_gate(key)
        assert ev.is_set()
        assert diff_gate.is_preview_rejected(key)
    finally:
        diff_gate.reset_preview_gate()


def test_pre_resolve_then_register_approved():
    """Pre-resolving as approved must set the event without marking a rejection."""
    key = "pre-resolve-test-approved"
    diff_gate.reset_preview_gate()
    try:
        diff_gate.resolve_preview_gate(key, approved=True)
        ev = diff_gate.register_preview_gate(key)
        assert ev.is_set()
        assert not diff_gate.is_preview_rejected(key)
    finally:
        diff_gate.reset_preview_gate()


def test_pre_resolve_ttl_expires():
    """Pre-resolved results expire after TTL and restore global TTL cleanly."""
    key = "ttl-expiry-test"
    diff_gate.reset_preview_gate()
    orig_ttl = getattr(diff_gate, "_PREVIEW_RESULT_TTL", 60.0)
    try:
        diff_gate.set_preview_result_ttl(0.02)
        diff_gate.resolve_preview_gate(key, approved=False)
        time.sleep(0.05)
        ev = diff_gate.register_preview_gate(key)
        assert not ev.is_set()
        assert not diff_gate.is_preview_rejected(key)
    finally:
        diff_gate.set_preview_result_ttl(orig_ttl)
        diff_gate.reset_preview_gate()


def test_register_resolve_concurrent():
    """Stress-test concurrent register/resolve without KeyError or deadlocks."""
    diff_gate.reset_preview_gate()
    try:
        n = 50
        keys = [f"concurrent-test-{i}" for i in range(n)]
        results: dict[str, bool] = {}

        def registrant(k: str) -> None:
            ev = diff_gate.register_preview_gate(k)
            results[k] = bool(ev.wait(timeout=10.0))

        reg_threads = [threading.Thread(target=registrant, args=(k,)) for k in keys]
        for t in reg_threads:
            t.start()

        time.sleep(0.05)

        order = list(range(n))
        random.shuffle(order)

        def make_resolver(idx: int, k: str):
            def _resolver() -> None:
                time.sleep(random.random() * 0.02)
                diff_gate.resolve_preview_gate(k, approved=(idx % 2 == 0))

            return _resolver

        res_threads = []
        for i in order:
            t = threading.Thread(target=make_resolver(i, keys[i]))
            res_threads.append(t)
            t.start()

        for t in res_threads:
            t.join(timeout=5.0)
        for t in reg_threads:
            t.join(timeout=12.0)

        assert len(results) == n
        assert all(results.values())
        assert not diff_gate.has_pending_previews()
        assert diff_gate.get_preview_rejected_count() == sum(1 for i in range(n) if i % 2 == 1)
    finally:
        diff_gate.reset_preview_gate()
