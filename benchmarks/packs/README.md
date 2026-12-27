# Tasks for several stacks

`scripts/bench_packs.py` gives the same tasks to CodingAgent and to OpenCode, with the same
model. It counts solved tasks and passed checks first, then turns and tokens:

| Column | Meaning |
| --- | --- |
| `turns` | Requests to the model, all helpers included |
| `read` | Tokens in all requests together |
| `new` | The part of `read` that was not in the cache of the server |
| `written` | Tokens that the model wrote, thoughts included |
| `seconds` | Depends on the computer; no measure of quality |

| Task | Stack | Kind |
| --- | --- | --- |
| `py-booking` | Python | repair |
| `py-logsum` | Python | new |
| `js-queue` | JavaScript | repair |
| `js-template` | JavaScript | new |
| `cs-combat` | C# | repair |
| `cs-inventory` | C# | new |
| `web-signup` | Web page | repair |
| `game-snake` | Game rules, JavaScript | new |

## A task

- `task.md`: what a user would write. It must decide everything that is checked.
- `start/`: the project before the change.
- `hidden/`: the grader. It is copied over the result only for grading, on a copy.
- `solution/`: the project after a correct change.
- `check.json`: `stack`, `kind`, `needs` (programs), `run` (the grader) and the number of `checks`.

The grader prints one line `CHECK name ok` or `CHECK name fail` for each check.
`python scripts/bench_packs.py --dry-run` proves that each start fails and each solution passes.

Do not tune CodingAgent to single checks here. A check that both agents always fail is
probably not decided by the text of the task: look at the task first.
