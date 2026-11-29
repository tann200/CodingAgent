"""Phase 4: default-off, confirmed, one-shot model escalation policy."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from src.cli.arg_parser import parse_args
from src.core.config_loader import UNTRUSTED_WORKSPACE_KEYS
from src.core.inference import model_escalation as me
from src.core.inference.provider_utils import resolve_provider_and_model


@pytest.fixture(autouse=True)
def _reset_escalation():
    me.reset_to_defaults()
    yield
    me.reset_to_defaults()


def test_escalation_disabled_by_default_even_with_credentials():
    orch = SimpleNamespace(provider="cloud-with-key", model="local-model")
    assert me.get_configured_policy() is None
    assert me.consume_escalation_budget(orch, "run-1", "session-1") is None
    provider, model = resolve_provider_and_model(orch)
    assert provider != "cloud-with-key"
    assert model == "local-model"


def test_escalation_requires_explicit_trusted_target_and_confirmation():
    assert me.validate_escalation_request(
        enabled=True, provider="cloud", model="big", confirmed=True, source="cli"
    ) is not None
    assert me.validate_escalation_request(
        enabled=True, provider="cloud", model="big", confirmed=False, source="cli"
    ) is None
    assert me.validate_escalation_request(
        enabled=True, provider="cloud", model="big", confirmed=True, source="workspace"
    ) is None
    assert me.validate_escalation_request(
        enabled=True, provider="", model="big", confirmed=True, source="cli"
    ) is None
    assert me.validate_escalation_request(
        enabled=True, provider="cloud", model="", confirmed=True, source="cli"
    ) is None


def test_escalation_cap_enforced_once_per_run():
    policy = me.validate_escalation_request(
        enabled=True,
        provider="cloud",
        model="big",
        confirmed=True,
        source="cli",
        reason="need stronger reasoning",
    )
    me.configure_policy(policy)
    orch = SimpleNamespace()

    first = me.consume_escalation_budget(orch, "run-1", "session-1")
    assert first is not None
    assert first["provider"] == "cloud"
    assert first["model"] == "big"
    assert me.consume_escalation_budget(orch, "run-1", "session-1") is None

    second_run = me.consume_escalation_budget(orch, "run-2", "session-1")
    assert second_run is not None


def test_escalation_digest_binds_run_session_and_target():
    base = dict(
        run_id="run-1",
        session_id="session-1",
        provider="cloud",
        model="big",
        reason="reason",
    )
    digest = me.build_escalation_digest(**base)
    assert digest == me.build_escalation_digest(**base)
    assert digest != me.build_escalation_digest(**{**base, "run_id": "run-2"})
    assert digest != me.build_escalation_digest(**{**base, "session_id": "session-2"})
    assert digest != me.build_escalation_digest(**{**base, "model": "other"})


def test_escalation_reason_is_redacted():
    policy = me.validate_escalation_request(
        enabled=True,
        provider="cloud",
        model="big",
        confirmed=True,
        source="cli",
        reason="token=sk-abcdefghijklmnopqrst reason",
    )
    assert policy is not None
    assert "sk-abcdefghijklmnopqrst" not in policy.reason
    assert "REDACTED" in policy.reason


def test_run_override_is_authoritative_for_model_resolution():
    orch = SimpleNamespace(
        model="local-model",
        _provider_name="local",
        _model_escalation_run_override={
            "provider": "cloud",
            "model": "escalated-model",
            "digest": "x",
        },
    )
    assert resolve_provider_and_model(orch) == ("cloud", "escalated-model")


def test_workspace_config_cannot_enable_escalation():
    for key in (
        "model_escalation",
        "escalation_enabled",
        "escalation_provider",
        "escalation_model",
        "escalationModel",
        "escalation_confirm",
    ):
        assert key in UNTRUSTED_WORKSPACE_KEYS


def test_cli_escalation_flags_are_default_off_and_require_confirmation():
    args = parse_args(["--task", "hello"])
    assert args.escalate_provider is None
    assert args.escalate_model is None
    assert args.confirm_escalation is False

    args = parse_args(
        [
            "--task",
            "hello",
            "--escalate-provider",
            "cloud",
            "--escalate-model",
            "big",
            "--confirm-escalation",
        ]
    )
    assert args.escalate_provider == "cloud"
    assert args.escalate_model == "big"
    assert args.confirm_escalation is True

    with pytest.raises(SystemExit):
        parse_args(
            ["--task", "hello", "--escalate-provider", "cloud", "--escalate-model", "big"]
        )
    with pytest.raises(SystemExit):
        parse_args(["--task", "hello", "--escalate-provider", "cloud", "--confirm-escalation"])
