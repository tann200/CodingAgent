Build a small command line tool in this folder: `python -m logsum FILE [FILE ...]`. It summarizes log files. Look at `examples/` and `README.md` first. Python standard library only.

Rules:

- A log line looks like `2026-03-01T10:15:00 ERROR payment: card refused`: time, level, name of the service up to the first colon, message. Every other line belongs to the entry before it (a stack trace, for example) and is not counted. Lines before the first entry are ignored.
- The tool prints one JSON object with exactly these keys:
  - `entries`: number of log entries in all files together
  - `levels`: object with the number of entries for each level that occurs
  - `services`: list of `[service, number of ERROR entries]`, only services with at least one ERROR, the most errors first, equal numbers by name from A to Z
  - `first` and `last`: the earliest and the latest time of all entries, written as in the log, or `null` when there are no entries. The files may be given in any order.
- `--since TIME` counts only entries at or after TIME (`2026-03-01T10:15:00`). Lines that belong to an entry left out are left out with it.
- `--level LEVEL` counts only entries of this level. Upper or lower case does not matter. It can be combined with `--since`.
- The files are UTF-8. Bytes that are not valid UTF-8 must not stop the tool.
- If a file does not exist, print a message with its name to stderr, print nothing to stdout, and exit with code 2.

Add tests for the tool.
