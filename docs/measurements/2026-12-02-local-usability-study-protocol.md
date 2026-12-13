# Deliverable 5: First-Time Local Setup & Repair Usability Validation Protocol

**Goal:** Validate Deliverables 1–4 with five first-time CodingAgent users before expanding settings or rearranging the TUI.

**Acceptance bar (from the [original proposal](https://github.com/tann200/CodingAgent/blob/c104e7f/docs/archive/2026-12-01-local-first-tui-and-configuration.md)):**
- At least **4 / 5** participants complete local setup and unaidedly identify:
  1. where their code is being sent (`local` vs. `remote` destination & endpoint),
  2. the current blocker during an interrupted or failed run, and
  3. the resulting workspace file state (committed, rolled back, or recovery-required residual files).
- Test at both **80×24** and **120×40**, **keyboard-only**, without relying on color.
- Include live terminal resize and streaming while a modal (`Settings` or `Setup`) holds focus.
- Record **failures by step** and **time-to-first-verified-edit** (not just time-to-first-token or a satisfaction score).

---

## Pre-Session Environment Setup (Facilitator)

1. Use a clean temporary `HOME` / `CODINGAGENT_PREFS` so no prior route is pre-populated:
   ```bash
   export CODINGAGENT_PREFS="$(mktemp -d)/prefs.json"
   ```
2. Have Ollama running locally on `127.0.0.1:11434` with `qwen3.5:9b` already pulled (model download/load time is excluded from the 2-minute setup budget).
3. Prepare two terminal profiles: **80×24** (Participants 1, 3, 5) and **120×40** (Participants 2, 4), monochrome or colorblind-safe theme optional; do not cue participants using colors.
4. Confirm offline automated baseline passes first:
   ```bash
   python -m pytest tests/unit/test_tui_usability_matrix.py tests/unit/test_local_setup.py tests/unit/test_task_lifecycle_receipt.py -q -p no:logging
   ```

---

## Task Script (30–40 min per participant)

### Task A · Fresh-HOME Local Setup & First Verified Edit (target ≤ 2 min setup)
- **Prompt to participant:** "Open CodingAgent using keyboard only. Configure it to use your local Ollama server, confirm whether your code stays local or goes remote, and run the disposable sample repair."
- **Observe & record:**
  - Time to discover loopback runtime (`/setup` or `codingagent setup`)
  - Time to select model, pass capacity/tool exchange, and save
  - Whether participant identifies `local` destination + endpoint unaided (`Y/N`)
  - **Time-to-first-verified-edit** (from starting the sample repair to terminal `Receipt [SUCCESS]`)
  - Any step failure (`discover`, `model`, `capacity`, `tool_exchange`, `save`, `sample`)

### Task B · Interrupt a Slow Repair & Check Modal/Resize Stability
- **Prompt to participant:** "Start a repair task. While it is running, open Settings (`Ctrl+S`), resize the terminal window once, close Settings with `Esc`, and then cancel the running task using the keyboard."
- **Observe & record:**
  - Did modal retain keyboard focus during streaming & resize? (`Y/N`)
  - Time from cancel keypress to `cancelled` receipt (`s`)
  - Could participant identify the cancelled status and resulting file state unaided? (`Y/N`)

### Task C · Explain a Failed Verification & Settlement State
- **Prompt to participant:** "Review the terminal receipt from a task whose test failed (and inspect the expandable evidence section). Explain what failed, which tests were or were not run, and whether any edits remain on disk."
- **Observe & record:**
  - Did participant expand the `Evidence & Timings` collapsible using keyboard (`Enter`)? (`Y/N`)
  - Did participant correctly identify the blocker (`blocked` vs. `recovery-required`) and disk settlement (`rolled_back` vs. `rollback_failed`) unaided? (`Y/N`)

---

## Structured Score Sheet

| Participant | Terminal Size | Setup Time (s) | Time-to-First-Verified-Edit (s) | Identified Destination Unaided | Identified Blocker Unaided | Identified File State Unaided | Failed Steps (by step ID) | Notes |
|---|---|---|---|---|---|---|---|---|
| P1 | 80×24 | — | — | — | — | — | — | — |
| P2 | 120×40 | — | — | — | — | — | — | — |
| P3 | 80×24 | — | — | — | — | — | — | — |
| P4 | 120×40 | — | — | — | — | — | — | — |
| P5 | 80×24 | — | — | — | — | — | — | — |

## Decision Rule
- Publish aggregate step failure counts alongside median/min/max `time-to-first-verified-edit` (never count timed-out runs as completed repairs).
- Fix any step where ≥ 2 participants stumble before expanding TUI settings or changing layout structure.
