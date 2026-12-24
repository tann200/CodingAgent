"""OpenAI cloud provider adapter (FU23-M12).

OpenAI's public API is the canonical OpenAI-compatible API, so the
bundled ``providers.json`` ``"type": "openai"`` entry loads the shared
adapter class.  Previously this type had no module at all:
``resolve_adapter_class`` could never import it and
``_build_adapter_for_provider`` silently returned ``None`` -- a
configured provider silently provided nothing.
"""

from src.core.inference.adapters.openai_compat_adapter import OpenAICompatibleAdapter

# resolve_adapter_class probes camelize("openai") + "Adapter" first, then
# a bare ``Adapter``; provide both names (the openrouter_adapter pattern).
OpenaiAdapter = OpenAICompatibleAdapter
Adapter = OpenAICompatibleAdapter
