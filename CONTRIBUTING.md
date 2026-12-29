# How changes get into `main`

1. Start a branch from `main`: `feat/...`, `fix/...`, `docs/...` or `review/...`. One task per commit.
2. Before pushing: `python scripts/gates.py lint`, `python scripts/gates.py types` and the tests of what you changed.
   `python scripts/gates.py` runs everything.
3. Open a pull request to `main`. GitHub runs all checks; `ready` is green when every one of them is.
4. Merge when `ready` is green. Nobody pushes to `main` directly, and nobody rewrites it, agents included.

| Check | What it looks at |
|---|---|
| `quality` | Style, types, size of modules |
| `secret-scan` | Keys and passwords in all commits |
| `unit-tests` | Python 3.11 and 3.12, with a minimum of coverage |
| `platform-smoke` | Windows, macOS and Linux. The Mac does not block, because GitHub often has none free: look at it when it is red |
| `integration-*`, `e2e-mock`, `acceptance` | The parts together, without a real model |
| `ready` | All of the above; the only one that the rule of `main` names |
| `tui` | The window on Windows, macOS and Linux. It does not block, because Macs at GitHub can take long to start |

What you send in comes under the [Apache License 2.0](LICENSE) of the project. Send only what you may give away, and name the
source and the license of code from elsewhere.

## Turn the protection on

Only the owner of the repository can do this, once, after `ready` has run on `main`:
**Settings → Rules → Rulesets → New ruleset → Import a ruleset**, choose
[`.github/rulesets/main.json`](.github/rulesets/main.json), then **Create**.

The file is a copy: a change in it counts only after it is imported again. In an emergency the owner sets the rule to
*Disabled* there, and back to *Active* afterwards.
