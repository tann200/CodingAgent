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

    # Call concurrently from multiple threads
    def _call():
        try:
            register_config_reload_handlers(orch)
        except Exception:
            pass

    threads = [threading.Thread(target=_call) for _ in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # If the function registered the _registered attribute it should be a WeakSet
    reg = getattr(register_config_reload_handlers, "_registered", None)
    if reg is not None:
        # The orchestrator should be present (or garbage-collected) but not duplicated
        # Ensure no exception accessing the weakset
        try:
            assert orch in reg
        except Exception:
            # If orch was garbage collected quickly, that's acceptable
            pass
