from tui.tui_src.ui.slash_command_registry import resolve_simple_slash_handler


class _Dummy:
    async def _slash_doctor(self):
        return "doctor"

    async def _slash_security(self, args=""):
        return args

    async def _slash_skills(self, args=""):
        return args

    async def _slash_theme(self, args=""):
        return args

    async def _slash_queue(self, args=""):
        return args

    async def _slash_fast(self):
        return "fast"

    async def _slash_reasoning(self, args=""):
        return args

    async def _slash_provider(self, args=""):
        return args

    async def _slash_model(self, args=""):
        return args


def test_resolve_simple_slash_handler_maps_aliases() -> None:
    d = _Dummy()
    assert resolve_simple_slash_handler(d, "skill").handler == d._slash_skills
    assert resolve_simple_slash_handler(d, "effort").handler == d._slash_reasoning
    assert resolve_simple_slash_handler(d, "thinking").pass_args is True
    assert resolve_simple_slash_handler(d, "fast").pass_args is False
    assert resolve_simple_slash_handler(d, "unknown") is None
