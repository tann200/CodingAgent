"""The abliterated Qwen4 conf: the provider entry, the model profile and the
Basalt behaviour, taken from the OpenCode provider of the same name.

The reference (OpenCode, ``~/.config/opencode/opencode.jsonc``): provider
``basalt-qwen-abliterated``, OpenAI-compatible, ``http://127.0.0.1:8081/v1``,
model ``qwen4-35b-a3b-abliterated`` with context 300000, tool calls,
reasoning, pictures in — and the local Basalt software behind it (the
server's own ``/v1/models`` confirms context 300000, text+image, reasoning).
Every value here is the reference's, or the Basalt provider's, not a
judgement: the conf must stay a copy of what the reference says.
"""

from __future__ import annotations

from pathlib import Path

from src.core.inference.image_support import configured
from src.core.inference.model_capability_profile import Architecture, ThinkingMode, get_model_profile
from src.core.inference.provider_schema import load_providers_file
from src.core.inference.stream_choice import _LOCAL
from src.core.inference.thinking_utils import sends_thinking_back

BUNDLED = Path(__file__).resolve().parents[2] / "src" / "config" / "providers.json"
MODEL = "qwen4-35b-a3b-abliterated"
PROVIDER = "basalt_qwen_abliterated"
NAME = "Basalt Qwen4 Abliterated (local)"


def _entry() -> dict:
    """The flattened entry of the abliterated provider in the bundled conf."""
    for item in load_providers_file(BUNDLED):
        if MODEL in [str(m) for m in item.get("models") or []]:
            return item
    raise AssertionError("the bundled providers.json has no entry for the abliterated model")


def test_the_profile_carries_the_reference_values() -> None:
    # The reference's context (300000) and the base model's shape (MOE 35B/3B).
    profile = get_model_profile(MODEL)
    assert profile.name == MODEL
    assert profile.architecture == Architecture.MOE
    assert profile.params_total == 35.0
    assert profile.params_active == 3.0
    assert profile.max_context == 300000
    assert profile.thinking_mode == ThinkingMode.AUTO


def test_the_abliterated_name_wins_over_the_base() -> None:
    # "qwen4-35b-a3b" is a substring of the abliterated name; the longest
    # key must win, or the abliterated model would be sized for 262144.
    assert get_model_profile(MODEL).max_context == 300000
    assert get_model_profile("basalt/" + MODEL).name == MODEL


def test_the_base_profile_is_unchanged() -> None:
    base = get_model_profile("qwen4-35b-a3b")
    assert base.name == "qwen4-35b-a3b"
    assert base.max_context == 262144


def test_the_provider_entry_mirrors_the_reference() -> None:
    entry = _entry()
    assert entry.get("base_url") == "http://127.0.0.1:8081/v1"
    assert entry.get("type") == "openai_compat"
    assert MODEL in [str(m) for m in entry.get("models") or []]
    # The reference's context limit, pinned like the OpenCode conf pins it.
    assert (entry.get("model_context_limits") or {}).get(MODEL) == 300000
    # Pictures in, as the reference's modalities say: known without asking.
    assert MODEL in [str(m) for m in entry.get("image_models") or []]
    # Not the default provider: basalt stays the active local one.
    assert entry.get("active") is False


def test_the_pictures_are_known_without_asking() -> None:
    entry = _entry()
    assert configured(entry, MODEL) is True
    assert configured(entry, "some-other-model") is False


def test_the_basalt_thinking_behaviour_reaches_it() -> None:
    # The server is the Basalt software: earlier thinking goes back with each
    # request, as it does for basalt; keepThinking false turns it off.
    entry = {"name": NAME}
    assert sends_thinking_back(entry, {"policy_tier": "standard"}) is True
    assert sends_thinking_back({**entry, "keep_thinking": False}, {"policy_tier": "standard"}) is False
    # The base provider is not lost by the widening.
    assert sends_thinking_back({"name": "basalt"}, {"policy_tier": "standard"}) is True


def test_the_local_classes_include_the_provider() -> None:
    # Streaming and the local read window: the abliterated server is on this
    # computer, so it is in both local classes.
    assert PROVIDER in _LOCAL
    source = Path(__file__).resolve().parents[2] / "src" / "core" / "orchestration" / "graph" / "nodes" / "frontier_turn_helpers.py"
    assert f'"{PROVIDER}"' in source.read_text(encoding="utf-8")
