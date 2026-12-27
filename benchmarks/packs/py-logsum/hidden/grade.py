import json
import subprocess
import sys
import tempfile
from pathlib import Path

HOME = Path(tempfile.mkdtemp())
A = HOME / "a.log"
B = HOME / "b.log"
EMPTY = HOME / "empty.log"
A.write_bytes(
    b"noise before\n2026-03-01T10:15:00 ERROR payment: card refused\nTraceback\n  2026-03-01T10:15:00 ERROR fake: x\n"
    b"2026-03-01T10:16:30 INFO shop: order 17: paid\n2026-03-01T10:17:00 WARNING stock: caf\xe9 \xff\n"
    b"2026-03-01T10:18:00 ERROR stock: gone\n2026-03-01T10:19:00 ERROR auth: no\n2026-03-01T10:20:00 ERROR auth: no\n"
)
B.write_text("2026-02-28T23:59:59 INFO shop: opened: é\n2026-03-02T00:00:00 ERROR cart: empty\n", encoding="utf-8")
EMPTY.write_text("nothing here\n", encoding="utf-8")


def run(*words):
    return subprocess.run([sys.executable, "-m", "logsum", *map(str, words)], capture_output=True, timeout=60)


def out(*words):
    return json.loads(run(*words).stdout)


def keys():
    return set(out(A)) == {"entries", "levels", "services", "first", "last"}


def entries():
    return out(A)["entries"] == 6


def levels():
    return out(A)["levels"] == {"ERROR": 4, "INFO": 1, "WARNING": 1}


def services():
    return out(A)["services"] == [["auth", 2], ["payment", 1], ["stock", 1]]


def files_in_any_order():
    x = out(A, B)
    return x["entries"] == 8 and (x["first"], x["last"]) == ("2026-02-28T23:59:59", "2026-03-02T00:00:00")


def nothing_found():
    x = out(EMPTY)
    return x["entries"] == 0 and x["first"] is None and x["last"] is None and x["levels"] == {} and x["services"] == []


def since():
    x = out(A, "--since", "2026-03-01T10:18:00")
    return x["entries"] == 3 and x["first"] == "2026-03-01T10:18:00"


def level():
    return out(A, "--level", "error")["entries"] == 4 and out(A, "--level", "INFO")["levels"] == {"INFO": 1}


def both():
    x = out("--since", "2026-03-01T10:19:00", "--level", "Error", A, B)
    return x["entries"] == 3 and x["services"] == [["auth", 2], ["cart", 1]]


def missing_file():
    x = run(A, HOME / "nope.log")
    return x.returncode == 2 and not x.stdout.strip() and b"nope.log" in x.stderr and b"Traceback" not in x.stderr


def has_tests():
    return any("logsum" in p.read_text(encoding="utf-8", errors="replace") for p in Path(".").rglob("*test*.py"))


for check in (keys, entries, levels, services, files_in_any_order, nothing_found, since, level, both, missing_file, has_tests):
    try:
        good = check()
    except Exception:
        good = False
    print("CHECK", check.__name__, "ok" if good else "fail")
