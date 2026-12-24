"""FU23-M11: collect_providers_payload must honor its documented contract.

The TUI system-settings publish hook promises "an empty list when the
catalog is unavailable" -- but parsed the bundled file with raw
``json.loads(read_text(...))``, which RAISED on malformed/undecodable
catalogs instead.  The fix routes through the canonical schema boundary
(``load_providers_file``), which degrades to ``[]`` on every failure mode.
"""

from pathlib import Path

from tui.tui_src.ui import _provider_payload as pp


def test_malformed_catalog_returns_empty_list(
    tmp_path: Path, monkeypatch
) -> None:
    bad = tmp_path / "providers.json"
    bad.write_text("{ this is not json", encoding="utf-8")
    monkeypatch.setattr(pp, "_find_providers_config", lambda: bad)

    # Before FU23-M11 this raised out of the hook; the contract is [].
    assert pp.collect_providers_payload() == []


def test_valid_nested_catalog_normalizes_to_payload_shape(
    tmp_path: Path, monkeypatch
) -> None:
    good = tmp_path / "providers.json"
    good.write_text(
        """{
          "providers": {
            "demo": {
              "options": {"type": "demo", "name": "Demo",
                          "baseURL": "http://127.0.0.1:9/v1"},
              "models": {"m1": {}}
            }
          }
        }""",
        encoding="utf-8",
    )
    monkeypatch.setattr(pp, "_find_providers_config", lambda: good)

    payload = pp.collect_providers_payload()
    assert payload == [
        {
            "name": "Demo",
            "type": "demo",
            "models": ["m1"],
            "active": False,
            "base_url": "http://127.0.0.1:9/v1",
        }
    ]
