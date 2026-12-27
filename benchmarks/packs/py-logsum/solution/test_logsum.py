from logsum import summarize


def test_counts():
    assert summarize(["2026-03-01T10:15:00 ERROR payment: x", "more"])["services"] == [["payment", 1]]
