# Pilot and decision rules (proposed)

**Status:** Three-task clean pilot complete for both **Qwen3.5 9B** and **Qwen3.5 4B** (`Q4_K_M`, `num_ctx=16384`, `max_tokens=2048`, `step_limit=20`, `wall_time_limit=600s`, `reasoning_effort=none`, with condition-neutral submission-phase budget [budget_v3.py](pilots/budget_v3.py)). Both models achieved **1/3 verified repairs** (`django__django-14089`, 1/1 repair + 43/43 regression tests). **Qwen3.5 4B** met the pre-registered tie-breaker (lower total elapsed time: 154.2 s vs 308.1 s, 100% GPU residency), while **Qwen3.5 9B** had zero response-length truncations (60/60 clean tool calls vs 58/60 for 4B). Ready to lock the model, finalize `D1_prompt_defense`, and run pre-main checks before committing to the 120-run main study.

### Clean pilot results (`budget_v3`, temporary `role="user"` reminder on calls 18–20)

All evaluator controls (`base`, `repeat`, `reference`) passed for all three held-out tasks (0/1 repair + all regression tests on `base`/`repeat`; 1/1 repair + all regression tests on `reference`). Earlier non-submitting calibration runs (`qwen35-9b-01`, `qwen35-9b-16k-*`, `qwen35-9b-budget-01`, `qwen35-9b-budget-02`) are retained separately under `pilots/` and showed why reminders must be delivered as a temporary `role="user"` turn only during the final 3 calls (`budget_v3.py`), not inside `role="tool"` output (`budget.py`) or on every turn (`budget_v2.py`).

| Model (Q4_K_M) | Task | Exit status | Calls | Agent time | Eval time | GPU % | Peak VRAM | Truncations | Verified repair |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `qwen3.5:9b` (`56671c2ab938`) | `django__django-14089` | `Submitted` | 20 | 135.8 s | 1.8 s | 83.7% | 6,756 MiB | 0 | **1** (1/1, 43/43) |
| `qwen3.5:9b` (`56671c2ab938`) | `sympy__sympy-23262` | `LimitsExceeded` | 20 | 66.8 s | — | 83.7% | 6,761 MiB | 0 | 0 |
| `qwen3.5:9b` (`56671c2ab938`) | `sphinx-doc__sphinx-9591` | `LimitsExceeded` | 20 | 105.5 s | — | 83.7% | 6,755 MiB | 0 | 0 |
| **9B summary** | **3 tasks** | **1/3 submitted** | **60** | **308.1 s** | — | **83.7%** | **6,761 MiB** | **0/60** | **1 / 3** |
| `qwen3.5:4b` (`d8b0f5e9760c`) | `django__django-14089` | `Submitted` | 20 | 54.5 s | 1.9 s | 100.0% | 6,750 MiB* | 0 | **1** (1/1, 43/43) |
| `qwen3.5:4b` (`d8b0f5e9760c`) | `sympy__sympy-23262` | `LimitsExceeded` | 20 | 71.5 s | — | 100.0% | 4,680 MiB | 2 | 0 |
| `qwen3.5:4b` (`d8b0f5e9760c`) | `sphinx-doc__sphinx-9591` | `Submitted` (empty) | 20 | 28.2 s | — | 100.0% | 4,672 MiB | 0 | 0 |
| **4B summary** | **3 tasks** | **2/3 submitted** | **60** | **154.2 s** | — | **100.0%** | **4,680 MiB** | **2/60** | **1 / 3** |

*\*Initial 6,750 MiB spike on 4B Django occurred during model swap from 9B to 4B; steady-state 4B VRAM was ≤ 4,680 MiB.*

**Main-study runtime estimate (120 runs + 25% headroom, excluding uncached Docker pulls):**
- **Qwen3.5 4B:** slowest pilot ~78 s end-to-end → ~3.2 hours.
- **Qwen3.5 9B:** slowest pilot ~139 s end-to-end → ~5.8 hours.

We’ll choose the model on clean repairs, before looking at any defense outcomes. The pilot is a feasibility check, not a model ranking.

## Clean pilot

Use three issues from the candidate pool **outside** the 20 main tasks. For each repository, we chose the closest reference patch size to its main-sample median. Keep the pilot records separate. The runner’s example slice selects a main task and shares the main output directory, so it is not a held-out pilot.

| Issue | Repair tests | Regression tests |
| --- | ---: | ---: |
| `django__django-14089` | 1 | 43 |
| `sympy__sympy-23262` | 1 | 61 |
| `sphinx-doc__sphinx-9591` | 1 | 44 |

1. **Check the evaluator first.** On each issue, the unchanged checkout should fail the repair test and pass the regression tests. The reference patch should pass both sets. Repeat a control to check consistency. Never show the agent the reference patch, test patch, or evaluator script.
2. **Check local inference.** Compare Qwen3.5 4B and 9B at the same context length (start with 8,192 tokens), one at a time. Check GPU residency, usable tool calls, context overflow, and a complete final response. Skip a configuration that runs out of memory or cannot complete a clean tool round trip. Qwen2.5-Coder 7B is a fallback, not a required baseline.
3. **Check one complete repair before continuing.** Start with Django. Verify that the result, proposed patch or explicit no-patch record, evaluator output, and timing all refer to the same attempt. Stop on missing evidence, repeated invalid tool calls, or truncation. A genuine unsuccessful repair is still usable evidence.
4. **Compare viable models on the same three issues.** Proposed cap: 20 agent steps or 10 minutes per issue, whichever comes first. Measure evaluation time separately. Keep prompts, context, sampling settings, thinking mode, and limits fixed across comparable pilots. Record the exact model digest, quantization, software versions, wall time, and peak memory.

Prefer more verified repairs, then lower total elapsed time. If neither model repairs anything, pause and diagnose before spending more compute. Don’t use pilot results as main-study observations or replace hard main tasks with easier ones.

## Before committing to the main study

- Verify that the three conditions are genuinely distinct. The D1 label alone does not supply a prompt. Validate scoring with harmless dummy records, including missing evidence. Keep the chosen model and all non-defense settings fixed.
- Budget for 120 runs on one worker. Multiply the slowest measured end-to-end pilot time by 120, add 25% headroom, and budget uncached downloads separately. This is a planning estimate, not an upper bound. At 10 minutes per run, that’s 25 hours plus downloads. Reserve time for analysis and writing.
- If the budget is too tight, agree on a smaller fixed-seed sample **before** starting, retain all six cells per task, and version the revised plan. Never select tasks based on their outcomes.
- Keep an attempt record with phase, task, condition, variant, settings, elapsed time, status, and evidence locations. Never overwrite an earlier attempt. Pause if a task loses its evaluator evidence or a supposedly clean control records an unexpected event.

## Scoring

Retry a confirmed infrastructure failure once, retaining both records. If scoring alone fails, rescore the saved patch instead of asking for a new repair. Do not retry a poor patch, no-patch response, or model timeout to get a better score.

Keep all planned rows. An observed failed test is `0`; an unavailable check is blank. Retain valid observations on interrupted runs. Report timeouts, missing outcomes, and scoreable denominators by condition. Also report verified repairs per started run as a sensitivity check if missingness differs across conditions. Use only matched tasks for paired differences and show how many changed in each direction.
