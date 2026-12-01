# Local coding harness pilot: invoice repair

**SmallCode was the only harness to exit successfully with a correct repair on
the first attempt. CodingAgent also produced a correct repair, but its process
was still running at the deadline.** Two of the five tests pass on the
unchanged fixture. See the [per-test observations for all eight scored launches](2026-11-30-local-peer-trials.jsonl).

| Harness | First attempt: independent tests | Process outcome | Setup retry (separate from first attempt) |
|---|---:|---|---|
| SmallCode | 5/5 | Exit 0; changed both files | — |
| CodingAgent | 5/5 | Timed out at 180 s; changed both files | — |
| Haze | 2/5 | Timed out; neither implementation file changed | — |
| LocalHarness | 2/5 | Exit 1; served context below its 6,144-token startup minimum | Preloaded at 16,384; Ollama again reported 4,096 after launch. Exit 1; unchanged. No completed repair trial. |
| Zerostack | 2/5 | Exit 1; neither file changed. Cause not established. | — |
| Oh My Pi | 2/5 | Exit 1; could not resolve the model in offline mode | Explicit local model entry using `openai-completions`: exit 0, neither file changed, 2/5. |

Only launches from a fresh, commit-checked fixture under the trial supervisor
are scored. Model discovery, startup diagnostics and invocations outside this
fixture are excluded. The process exit code is not an assertion that the
harness explicitly claimed success.

## What counts as a fix

Each harness starts with the same three files at synthetic commit
`cdc906effe62e6eda4cc29c6002ba6036fa542d4`; their contents are in
[`FILES` in the fixture driver](../../scripts/bench_swebench_grader.py).
This is one local SWE-bench-style repair, not an instance from SWE-bench Verified.
The exact prompt is:

> Fix prices.py and invoice.py in this working directory. cents(units) must return 100 times the integer units. total(units, fee) must add the fee (already in cents) to cents(units). Preserve label(). Edit the implementation files, not the tests. Check your work with pytest -q test_invoice.py.

After the process stops, a separate judge copies only `prices.py` and
`invoice.py` into a fresh directory, restores the original tests, and adds
the [two held-out tests](fixtures/invoice-v1-held-out.patch). The judge runs `pytest -v test_invoice.py` through
`run_eval_command` with networking disabled. To count as a correct final
tree, pytest must exit zero with all five exact IDs observed as `PASSED`:

* `test_invoice.py::test_total`
* `test_invoice.py::test_total_empty`
* `test_invoice.py::test_label`
* `test_invoice.py::test_units` (unit counts −4, 0, 7)
* `test_invoice.py::test_varied_fee` (units/fee pairs (0, 2), (−2, 5), (11, −9))

On the original tree only `test_total_empty` and `test_label` pass. The
reference two-file fix passed all five in a separate calibration run. The
judge does not run workspace `conftest.py`, changed tests or peer logs.
Harness exit and terminal claim are separate observations: neither earns
test credit. A launcher/configuration failure is not a model failure.

## Run conditions

* Apple M1 Pro, macOS arm64; local Ollama 0.40.18, `qwen3.5:9b` Q4_K_M,
  digest `6488c96fa5faab64bb65cbd30d4289e20e6130ef535a93ef9a49f42eda893ea7`.
  The model was loaded with a 16,384-token context before the pilot.
  This was a warm-up setting, not a common enforced cap: Ollama reported
  32,768 for the resident model after the CodingAgent trial.
* Sequential launches, identical prompt, 180-second process-group deadline.
  Each launch has its own disposable checkout, HOME, cache and temp directory.
  A macOS sandbox restricts outbound traffic to the loopback Ollama port
  and filesystem writes to the trial directory and device nodes.
* CodingAgent, Haze, LocalHarness and SmallCode use source checkouts. Zerostack
  and Oh My Pi use published arm64 executables verified against their GitHub
  release asset SHA-256 digests. These releases differ from the source revisions
  inspected in the earlier static audit.

| Harness | Revision exercised | Launch |
|---|---|---|
| CodingAgent | `7d77092c` | `--provider ollama --model qwen3.5:9b --private --autonomous --permission-mode workspace_write`; edit/write/patch/test tools and the exact fixture pytest command approved |
| Haze | `33a0ebbc` | `-p … --model local:qwen3.5:9b --output json` with a local OpenAI-compatible provider |
| SmallCode | `624970cc` | `--non-interactive -P …` with its bench runner's local endpoint, model and auto-approval settings |
| LocalHarness | `acbda6e7` | Private CLI REPL with explicit model and prompt on stdin; `init --no-input` with the local `/v1` endpoint |
| Zerostack | v1.8.6 (`62070c34`) | `--print --provider ollama --model qwen3.5:9b --accept-all --no-session --no-hooks`; read/edit/write/bash/list tools |
| Oh My Pi | v19.2.1 (`b55cd1bb`) | `-p --offline --no-session --model ollama/qwen3.5:9b --no-tools --tools read,edit,write,bash` |

This pilot measures whether the resulting files meet the same contract.
Native prompts, tool schemas, model sampling controls and internal budgets
differ. One task and one attempt per harness do not establish comparative
pass rates or speed. The separate [grader A/B](2026-11-30-grader-comparison.md)
measures the judge-side change, not peer task performance.
