import threading

from src.core.orchestration.orchestrator_bootstrap import (
    register_config_reload_handlers,
)


def test_register_config_reload_handlers_thread_safety():
    """Call register_config_reload_handlers concurrently from multiple threads.

    The function should be best-effort and not raise; after concurrent calls the
    internal weakset should contain the orchestrator at most once.
    """

    class FakeOrch:
        pass

    orch = FakeOrch()

    errors: list[Exception] = []

    # Call concurrently from multiple threads
    def _call():
        try:
            register_config_reload_handlers(orch)
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=_call) for _ in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == [], f"Unexpected thread errors: {errors}"

    # The internal WeakSet must contain the live orchestrator exactly once.
    reg = getattr(register_config_reload_handlers, "_registered", None)
    assert reg is not None
    assert orch in reg
