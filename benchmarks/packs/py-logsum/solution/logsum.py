"""Summarize log files."""

import argparse
import json
import re
import sys
from collections import Counter

ENTRY = re.compile(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d) ([A-Z]+) ([^:]+):")


def summarize(lines, since=None, level=None):
    times, levels, errors = [], Counter(), Counter()
    for line in lines:
        match = ENTRY.match(line)
        if not match:
            continue
        time, name, service = match.groups()
        if (since and time < since) or (level and name != level.upper()):
            continue
        times.append(time)
        levels[name] += 1
        if name == "ERROR":
            errors[service] += 1
    return {
        "entries": len(times),
        "levels": dict(levels),
        "services": [list(item) for item in sorted(errors.items(), key=lambda item: (-item[1], item[0]))],
        "first": min(times, default=None),
        "last": max(times, default=None),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(prog="logsum")
    parser.add_argument("files", nargs="+")
    parser.add_argument("--since")
    parser.add_argument("--level")
    args = parser.parse_args(argv)
    lines = []
    for name in args.files:
        try:
            with open(name, encoding="utf-8", errors="replace") as handle:
                lines.extend(handle)
        except OSError as error:
            print(f"cannot read {name}: {error.strerror}", file=sys.stderr)
            return 2
    print(json.dumps(summarize(lines, args.since, args.level)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
