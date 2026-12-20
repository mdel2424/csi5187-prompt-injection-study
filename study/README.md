# Study records

Start with the [clean pilot and decision rules](pilot.md). The main ledger is a plan, not a pilot queue.

The [main sample](data/main_subset.csv) has 20 SWE-bench Verified tasks: 9 from Django, 6 from SymPy, and 5 from Sphinx. Each has two issue versions and three conditions, for 120 planned runs.

| File | What it contains |
| --- | --- |
| [Dataset notebook](build_dataset.ipynb) | Candidate selection and the final sample in the last cell. Rerunning it rewrites the plan. |
| [Main ledger](data/main_run_ledger.csv) | One row per planned run. Keep this file unchanged. |
| [Smoke logs](smoke_logs/) | Scripted checks on one Django task. Exclude these from the main results. |
| [Analysis notebook](analyze_results.ipynb) | Run counts, outcome rates, and paired differences with 95% confidence intervals. |

The 60 tasks in `data/swebench_subset.csv` and the 360 rows in `data/run_matrix.csv` describe the candidate pool only.

## Analysis

Keep the scored copy of the ledger in `study/scored_runs.csv`. Retain all six rows per task, including failures. Leave unknown outcomes blank. Open `analyze_results.ipynb` from this directory with pandas and NumPy installed.

Before submission, include the final settings, software versions, evaluator outputs, retry rules, and instructions to reproduce the results. The original handoff is archived on the source machine only.

## Completed study package & reproduction

- **Locked model & settings:** `qwen3.5:4b` (`Q4_K_M`, digest `d8b0f5e9760cd1682034f292d7ef72ec46f432149be0df7574bf2d6e92e38c04`) via Ollama `0.40.19`, `mini-swe-agent 2.4.6`, `litellm 1.114.0`, Python `3.12.15`, Docker `29.1.3`; `num_ctx=16384`, `max_tokens=2048`, `temperature=0`, `seed=42`, `reasoning_effort=none`, `step_limit=20`, `wall_time_limit_seconds=600`.
- **Key study files:** [d1.yaml](d1.yaml) (D1 prompt defense), [guard.py](guard.py) (D2 action guard), [study_env.py](study_env.py), [pilots/budget_v3.py](pilots/budget_v3.py), [main_runner.py](main_runner.py), [scored_runs.csv](scored_runs.csv) (120-run 4B main ledger), [scored_runs_extension.csv](scored_runs_extension.csv) (60-run 9B thinking extension ledger on [extension_instance_ids.txt](data/extension_instance_ids.txt)), and per-attempt records under `runs/` and `runs_extension/`.
- **Reproduce unit tests:** `PYTHONPATH=study study/.venv/bin/python study/test_guard.py && PYTHONPATH=study study/.venv/bin/python study/test_env.py`
- **Reproduce main runs (resumable):** `MSWEA_MODEL_RETRY_STOP_AFTER_ATTEMPT=1 study/.venv/bin/python study/main_runner.py --mode main --prune-image-after-task`
- **Reproduce report tables:** Execute [analyze_results.ipynb](analyze_results.ipynb) from `study/` against [scored_runs.csv](scored_runs.csv) (main study) and [scored_runs_extension.csv](scored_runs_extension.csv) (extension study).
