# CodingAgent invoice repair: Google Gemini and local Ollama

This is a live comparison of provider routes **within CodingAgent**. The
[six-harness local pilot](2026-11-30-local-peer-pilot.md) answers a different
question. Here, a timed success requires an independent 5/5, harness status
`complete`, and exit 0 before the deadline. Elapsed time until failure is useful
to the operator but is not time-to-repair.

## What was held constant

* macOS 27.0, Apple M1 Pro, Python 3.11.15. All timed processes ran the
  same archived CodingAgent source (`7d77092c2b57a5ea9606332e587625d821f9994b`).
  Every launch got a clean HOME, cache, working directory and the original
  invoice fixture (`cdc906effe62e6eda4cc29c6002ba6036fa542d4`).
* Same headless CLI, original prompt, autonomous workspace-write settings,
  exact test command approval and two editable implementation targets. The
  monotonic clock starts before spawning the process and stops after exit or
  process-group termination at 180 s. Preparation, Ollama preload and the
  external judge are excluded. This does not time the TUI.
* Sequential, rotating order: Flash → Flash-Lite → Qwen, Flash-Lite → Qwen →
  Flash, Qwen → Flash → Flash-Lite. Each round is a new attempt; none is a
  replacement for an earlier failure.
* A separate, network-denied pytest process receives only the two source
  files, original tests and [held-out patch](fixtures/invoice-v1-held-out.patch).
  Baseline calibration: 2/5 unchanged, 5/5 reference. The JSONL uses short
  node names (`units` means `test_invoice.py::test_units`).

## Results (completed 2026-12-01)

| Model · route | Sample | Elapsed | Process | Independent tree | Provider responses |
|---|---:|---:|---|---|---:|
| Gemini 3.6 Flash | 1 | 180.0 s, deadline | killed | 2/5, no edits | 6× HTTP 503 |
| Gemini 3.6 Flash | 2 | 129.5 s | exit 1, `failed` | 2/5, no edits | 9× HTTP 503 |
| Gemini 3.6 Flash | 3 | 95.5 s | exit 1, `failed` | 2/5, no edits | 3× HTTP 429 |
| Gemini 3.5 Flash-Lite | 1 | 55.4 s | exit 1, `failed` | 2/5, no edits | 16× HTTP 200 |
| Gemini 3.5 Flash-Lite | 2 | 50.9 s | exit 1, `failed` | 2/5, no edits | 12× HTTP 200 |
| Gemini 3.5 Flash-Lite | 3 | 46.9 s | exit 1, `failed` | 2/5, no edits | 12× HTTP 200 |
| Qwen 3.5 9B · Ollama | 1 | 180.0 s, deadline | killed | **5/5**, both files | direct loopback |
| Qwen 3.5 9B · Ollama | 2 | 180.0 s, deadline | killed | **5/5**, both files | direct loopback |
| Qwen 3.5 9B · Ollama | 3 | 180.0 s, deadline | killed | **5/5**, both files | direct loopback |

**No launch met the timed-success definition.** Every Gemini launch failed
before changing a file: Flash with repeated provider errors, and Flash-Lite
with successful HTTP responses and a `failed` harness status. The local route
reproduced the November result three times: correct files, no terminal result
before 180 s. "180.0 s" is the deadline, not a repair duration; the ~47–130 s
Gemini values are failure latencies.

This dataset therefore cannot rank speed. It does show that a model switch is
not the first lever for the local timeout: the hosted failures were not a
context-window or local-hardware problem, and the local process again reached
the deadline even with correct files on disk. The useful next measurement is
the phase clock in the [original proposal](https://github.com/tann200/CodingAgent/blob/c104e7f/docs/archive/2026-12-01-local-first-tui-and-configuration.md),
not a wider model sweep.

## What varied

`gemini-3.6-flash` and `gemini-3.5-flash-lite` were both listed by Google's
model endpoint. The sandbox connects to a per-launch loopback relay; only
the relay has the Google credential. It forwards catalog GETs and
Chat Completions POSTs for the selected model to Google's fixed HTTPS
endpoint without following redirects. Counts such as `POST_503` distinguish a
provider error from a successful HTTP response; HTTP 200 does not establish a
successful tool call, edit or repair. The local process connects to Ollama
directly. `qwen3.5:9b` was preloaded with a requested 16,384-token window before
each local sample; the resident window is sampled separately after each trial.

Hosted hardware, provider defaults, service load, reasoning budget and network
latency were not matched to local inference. Three samples of one task cannot
establish tokens/second, p95, general model ranking, or harness overhead. This
is a descriptive out-of-the-box observation, not the
[runtime-parity protocol gate](2026-11-30-swebench-comparison-protocol.md).

## Repeat

On macOS, with this repository's venv, a local `qwen3.5:9b` Ollama model and
a configured Gemini credential, run this opt-in command from the repo root:

```bash
PYTHONPATH=. .venv/bin/python scripts/bench_invoice_providers.py --rounds 3
```

Only allowlisted timings, outcomes, status codes, file names and test results
are emitted. [Per-launch records](2026-12-01-provider-trials.jsonl).

**Separate checks, not timed repairs:** The repository's 16-token
`test_live_gemini_generate_low_tokens` failed for Flash and passed for
Flash-Lite. A direct diagnostic on the same small prompt returned no successful
response for Flash and a nonempty response for Flash-Lite. Neither checks file
editing. The offline config precedence, TUI provider identity, system settings
and Textual Pilot suites passed (14 tests); they did not detect the failed-save
case documented in the [original proposal](https://github.com/tann200/CodingAgent/blob/c104e7f/docs/archive/2026-12-01-local-first-tui-and-configuration.md).
