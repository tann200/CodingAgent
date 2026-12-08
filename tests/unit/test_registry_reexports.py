def test_registry_uses_file_tools_edit_file_atomic():
    from src.core.orchestration.registry_builder import example_registry
    from src.tools import file_tools

    reg = example_registry()
    entry = reg.get("edit_file_atomic")
    assert entry is not None, "edit_file_atomic should be registered in example_registry"
    assert entry["fn"] is file_tools.edit_file_atomic
    assert reg.get("edit_by_line_range")["fn"] is file_tools.edit_file_atomic
